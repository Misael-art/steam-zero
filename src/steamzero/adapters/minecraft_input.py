# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Discover physical input and scope Minecraft Flatpaks to their selected devices."""

from __future__ import annotations

import fcntl
import os
import re
import shutil
import stat
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from functools import partial
from itertools import islice
from pathlib import Path
from typing import Any, Self

from steamzero.adapters.controller_board import detect_controllers
from steamzero.adapters.input_devices import _read_small
from steamzero.adapters.launcher_menu_trigger import request_session_menu
from steamzero.adapters.minecraft_controller_relay import VIRTUAL_NAME, ControllerRelay
from steamzero.core import fs, paths
from steamzero.core.errors import SteamZeroError

_MODES = {"auto", "gamepad", "keyboard-mouse", "touch"}
_DEVICE_ID = re.compile(r"[0-9a-f]{24}\Z")
_NODE = re.compile(r"(?:event|js)[0-9]+\Z")
_UDEV_ID = re.compile(r"[0-9]{1,4}:[0-9]{1,7}\Z")
_BWRAP_HOST_MOUNTS = ("--bind", "/", "/", "--dev-bind", "/dev", "/dev")
_CLIENT_DEVICE_FLAGS = (
    "--nodevice=all",
    "--nodevice=input",
    "--nodevice=usb",
    "--nodevice=kvm",
    "--device=dri",
)
_GAMEPAD_FLAGS = ("--device=input", "--env=SDL_JOYSTICK_HIDAPI=0")
_WAYLAND_FLAGS = (
    "--socket=wayland",
    "--nosocket=x11",
    "--nosocket=fallback-x11",
    "--env=QT_QPA_PLATFORM=wayland",
    "--env=SDL_VIDEO_DRIVER=wayland",
    "--env=SDL_VIDEODRIVER=wayland",
    "--env=SDL_TOUCH_MOUSE_EVENTS=0",
    "--env=SDL_MOUSE_TOUCH_EVENTS=0",
)
_BEDROCK_FIXED_MODES = {"touch": "0", "keyboard-mouse": "1", "gamepad": "2"}


@dataclass(frozen=True)
class InputChoice:
    mode: str = "auto"
    device_id: str | None = None

    @classmethod
    def parse(cls, value: object) -> Self:
        if isinstance(value, dict) and set(value) == {"mode", "deviceId"}:
            mode, device = value["mode"], value["deviceId"]
            if isinstance(mode, str) and mode in _MODES:
                if device is None:
                    return cls(mode)
                if (
                    mode in {"auto", "gamepad", "keyboard-mouse"}
                    and isinstance(device, str)
                    and _DEVICE_ID.fullmatch(device)
                ):
                    return cls(mode, device)
        raise SteamZeroError(
            "E-API-SCHEMA", detail="Escolha um modo e um controle Minecraft válidos."
        )

    def public_view(self) -> dict[str, str | None]:
        return {"mode": self.mode, "deviceId": self.device_id}


@dataclass(frozen=True)
class PreparedInput:
    mode: str
    flatpak_flags: tuple[str, ...]
    wrapper: tuple[str, ...] = ()
    device_id: str | None = None
    flock: str | None = None
    touch_bridge: bool = False
    background_gamepad: bool = False
    frame_timing: bool = False
    desktop_isolation: bool = False
    alternate_gamepads: tuple[str, ...] = ()
    automatic_gamepad: bool = False
    automatic_touch_fallback: bool = False

    def public_view(self) -> dict[str, str | None]:
        return {"mode": self.mode, "deviceId": self.device_id}

    def with_touch_bridge(self, mods: tuple[str, ...]) -> PreparedInput:
        wayland = tuple(flag for flag in _WAYLAND_FLAGS if flag not in self.flatpak_flags)
        return replace(
            self, flatpak_flags=(*self.flatpak_flags, *wayland, *mods), touch_bridge=True
        )

    def for_bedrock(
        self, choice: InputChoice, *, live: bool, native_touch: bool = False
    ) -> PreparedInput:
        fixed_mode = _BEDROCK_FIXED_MODES.get(choice.mode)
        flags = (
            *self.flatpak_flags,
            "--env=SDL_APP_ID=io.mrarm.mcpelauncher-client",
            f"--env=STEAMZERO_BEDROCK_INPUT_MODE={fixed_mode or 'auto'}",
        )
        if live:
            if native_touch and self.mode != "touch":
                flags += _WAYLAND_FLAGS
            if self.device_id is not None:
                flags += (
                    "--env=SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS=1",
                    "--env=STEAMZERO_BEDROCK_BACKGROUND=1",
                )
        if fixed_mode is not None:
            flags += (
                "--unset-env=MCPELAUNCHER_CLIENT_RAW_INPUT",
                f"--env=MCPELAUNCHER_CLIENT_FORCED_INPUT_MODE={fixed_mode}",
            )
        else:
            flags += ("--unset-env=MCPELAUNCHER_CLIENT_FORCED_INPUT_MODE",)
        return replace(self, flatpak_flags=flags)

    def profile_wrapper(
        self, profile_id: str, *, app_runtime: Path | None = None
    ) -> tuple[str, ...]:
        wrapper = self.wrapper
        if app_runtime is not None:
            mount = ("--tmpfs", str(app_runtime), "--")
            if wrapper[-1:] == ("--",) and "--unshare-user" in wrapper:
                # A prepared gamepad already ends in a Bubblewrap command.
                wrapper = (*wrapper[:-1], *mount)
            else:
                wrapper = (*wrapper, "bwrap", *_BWRAP_HOST_MOUNTS, *mount)
        if self.flock is None:
            return wrapper
        return (*_lock_command(self.flock, "minecraft-profile-locks", profile_id), *wrapper)


def _lock_command(executable: str, directory_name: str, identity: str) -> tuple[str, ...]:
    lock_path = _lock_path(directory_name, identity)
    try:
        with _gamepad_reservation(lock_path, create=False):
            pass
    except FileNotFoundError:
        pass
    return (executable, "--nonblock", str(lock_path))


def _lock_path(directory_name: str, identity: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9]{24,26}", identity):
        raise SteamZeroError(
            "E-STATE-INTEGRITY", detail="Identidade de reserva Minecraft inválida."
        )
    directory = paths.state_home()
    if not directory.exists():
        fs.ensure_dir(directory)
    return fs.ensure_private_child(directory, directory_name) / f"{identity}.lock"


@contextmanager
def _gamepad_reservation(lock_path: Path, *, create: bool) -> Iterator[None]:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    fd = os.open(lock_path, flags | (os.O_CREAT if create else 0), 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise SteamZeroError("E-STATE-INTEGRITY", detail="Reserva de Minecraft inválida.")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SteamZeroError(
                "E-TX-LOCKED", detail="O perfil ou gamepad está em uso no Minecraft."
            ) from exc
        yield
    finally:
        os.close(fd)


class MinecraftInputs:
    def __init__(
        self,
        *,
        sys_class: Path = Path("/sys/class/input"),
        udev_data: Path = Path("/run/udev/data"),
        input_dir: Path = Path("/dev/input"),
        which: Callable[[str], str | None] = shutil.which,
    ) -> None:
        self._sys_class = sys_class
        self._udev_data = udev_data
        self._input_dir = input_dir
        self._which = which

    def _udev_properties(self, name: str) -> set[str]:
        device = _read_small(self._sys_class / name / "dev")
        if not _UDEV_ID.fullmatch(device):
            return set()
        try:
            with (self._udev_data / f"c{device}").open(
                encoding="utf-8", errors="replace"
            ) as entries:
                return {
                    line[2:-2]
                    for line in entries.read(16_384).splitlines()
                    if line.startswith("E:ID_INPUT_") and line.endswith("=1")
                }
        except OSError:
            return set()

    def _devices(self) -> list[dict[str, Any]]:
        evdev = (
            node
            for node in islice(self._sys_class.glob("event*"), 128)
            if _NODE.fullmatch(node.name) and self._is_gamepad(node.name)
        )
        return [
            row
            for row in detect_controllers(self._sys_class, include_nodes=True, evdev_gamepads=evdev)
            if not row["name"].startswith(VIRTUAL_NAME)
        ]

    def _is_gamepad(self, name: str) -> bool:
        flags = self._udev_properties(name)
        return "ID_INPUT_JOYSTICK" in flags and flags.isdisjoint(
            {"ID_INPUT_KEYBOARD", "ID_INPUT_MOUSE", "ID_INPUT_TOUCHSCREEN", "ID_INPUT_TOUCHPAD"}
        )

    def view(self) -> dict[str, Any]:
        facts: set[str] = set()
        for node in islice(self._sys_class.glob("event*"), 128):
            if _NODE.fullmatch(node.name):
                facts.update(self._udev_properties(node.name))
        return {
            "gamepads": [
                {"id": device["id"], "name": device["name"]} for device in self._devices()
            ],
            "gamepadIsolation": self._which("bwrap") is not None
            and self._which("flock") is not None,
            "keyboardDetected": "ID_INPUT_KEYBOARD" in facts,
            "pointerDetected": bool(facts & {"ID_INPUT_MOUSE", "ID_INPUT_TOUCHPAD"}),
            "touchDetected": "ID_INPUT_TOUCHSCREEN" in facts,
            "wayland": bool(os.environ.get("WAYLAND_DISPLAY")),
        }

    def prepare(
        self,
        choice: InputChoice,
        component_id: str,
        *,
        mods: frozenset[str] = frozenset(),
        standby_gamepad: bool = False,
        wayland: bool | None = None,
    ) -> PreparedInput:
        uses_touch = component_id == "minecraft-bedrock" or "touchcontroller" in mods
        uses_gamepad = component_id == "minecraft-bedrock" or "controlify" in mods
        touch_standby = (
            standby_gamepad
            and choice.mode == "touch"
            and uses_gamepad
            and (component_id == "minecraft-bedrock" or choice.device_id is not None)
        )
        if choice.mode == "touch":
            observed = self.view()
            if (
                not (observed["wayland"] if wayland is None else wayland)
                or not observed["touchDetected"]
            ):
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail="Toque exige uma tela detectada no Wayland."
                )
            if not uses_touch:
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED",
                    detail="Esta instância Java precisa de TouchController para usar o toque.",
                )
            if not touch_standby:
                return self._prepare_touch()

        if choice.mode == "gamepad" and not uses_gamepad:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail="Esta instância Java precisa de Controlify para usar o gamepad.",
            )
        automatic_assignment = choice.device_id is None and choice.mode in {"auto", "gamepad"}
        candidates = []
        if choice.device_id is not None and (choice.mode != "keyboard-mouse" or standby_gamepad):
            candidates = [row for row in self._devices() if row["id"] == choice.device_id]
        elif uses_gamepad and (automatic_assignment or touch_standby):
            pads = self._devices()
            if len(pads) == 1 or standby_gamepad or choice.mode == "gamepad":
                candidates = pads
        if choice.mode == "gamepad" and not candidates:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail="Conecte um gamepad para jogar."
                if automatic_assignment
                else "Reconecte o gamepad escolhido para este perfil.",
            )
        last_assignment_error = None
        if uses_gamepad:
            for pad in candidates:
                try:
                    prepared = self._prepare_gamepad(pad["id"], pad.get("nodes", ()))
                except SteamZeroError as exc:
                    if (
                        choice.mode not in {"auto", "keyboard-mouse"}
                        and not automatic_assignment
                        and not touch_standby
                    ):
                        raise
                    last_assignment_error = exc
                else:
                    if standby_gamepad and (automatic_assignment or touch_standby):
                        if touch_standby and component_id == "minecraft-java":
                            prepared = replace(
                                prepared, flatpak_flags=(*prepared.flatpak_flags, *_WAYLAND_FLAGS)
                            )
                        return replace(
                            prepared,
                            automatic_gamepad=choice.mode == "gamepad",
                            automatic_touch_fallback=(
                                choice.mode == "auto"
                                and uses_touch
                                and self._prefer_automatic_touch(wayland)
                            ),
                            alternate_gamepads=tuple(
                                other["id"] for other in candidates if other["id"] != pad["id"]
                            ),
                        )
                    return prepared
        if choice.mode == "gamepad" and last_assignment_error is not None:
            raise last_assignment_error
        if touch_standby:
            return self._prepare_touch()
        if (
            choice.mode == "auto"
            and choice.device_id is None
            and uses_touch
            and self._prefer_automatic_touch(wayland)
        ):
            return self._prepare_touch()
        return PreparedInput("keyboard-mouse", _CLIENT_DEVICE_FLAGS, flock=self._which("flock"))

    def _prefer_automatic_touch(self, wayland: bool | None) -> bool:
        observed = self.view()
        return bool(
            (observed["wayland"] if wayland is None else wayland)
            and observed["touchDetected"]
            and not (observed["keyboardDetected"] or observed["pointerDetected"])
        )

    def _prepare_touch(self) -> PreparedInput:
        return PreparedInput(
            "touch", (*_CLIENT_DEVICE_FLAGS, *_WAYLAND_FLAGS), flock=self._which("flock")
        )

    def can_attach_gamepad(self, preferred: str | None) -> bool:
        flock = self._which("flock")
        if flock is None or self._which("bwrap") is None:
            return False
        for pad in self._devices():
            if preferred is not None and pad["id"] != preferred:
                continue
            try:
                if len(self._relay_events(pad["nodes"])) != 1:
                    continue
                _lock_command(flock, "minecraft-gamepads", pad["id"])
            except (OSError, SteamZeroError):
                continue
            return True
        return False

    def isolated_gamepad(self, identity: str) -> PreparedInput:
        """Expose only this controller to a Flatpak client, reserved by a lock.

        The flags hide every input device; the wrapper then binds this
        controller's own nodes, so another player's pad never reaches it.
        """
        if not _DEVICE_ID.fullmatch(identity):
            raise SteamZeroError("E-API-SCHEMA", detail="Controle inválido.")
        device = next((row for row in self._devices() if row["id"] == identity), None)
        if device is None:
            raise SteamZeroError("E-COMPONENT-DEGRADED", detail="O controle não está conectado.")
        return self._prepare_gamepad(identity, device.get("nodes", ()))

    def _prepare_gamepad(self, identity: str, names: Sequence[str]) -> PreparedInput:
        bwrap, flock = self._which("bwrap"), self._which("flock")
        if bwrap is None or flock is None:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="O isolamento de gamepad requer Bubblewrap e flock."
            )
        nodes = self._admitted_nodes(names)
        events = [node for node in nodes if node.name.startswith("event")]
        if len(events) != 1:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail="Há mais de um gamepad com a mesma identidade. Escolha outro controle.",
            )
        event = events[0]
        nodes = tuple(
            node
            for node in nodes
            if node == event or (self._sys_class / node.name / "device" / event.name).exists()
        )
        reservation = _lock_command(flock, "minecraft-gamepads", identity)
        return PreparedInput(
            "gamepad",
            (*_CLIENT_DEVICE_FLAGS, *_GAMEPAD_FLAGS),
            (*reservation, *self._gamepad_wrapper(bwrap, nodes)),
            identity,
            flock,
        )

    def _gamepad_wrapper(self, bwrap: str, nodes: Sequence[Path]) -> tuple[str, ...]:
        bindings = tuple(part for node in nodes for part in ("--dev-bind", str(node), str(node)))
        return (
            bwrap,
            "--unshare-user",
            *_BWRAP_HOST_MOUNTS,
            "--tmpfs",
            str(self._input_dir),
            *bindings,
            "--",
        )

    @contextmanager
    def local_gamepad(
        self,
        controls: PreparedInput,
        session_id: str,
        *,
        profile_id: str | None = None,
        requested_mode: str = "gamepad",
    ) -> Iterator[tuple[PreparedInput, ControllerRelay | None]]:
        identity = controls.device_id
        if identity is None:
            yield controls, None
            return
        bwrap = self._which("bwrap")
        if bwrap is not None:
            can_select_alternative = requested_mode in {"auto", "touch"} or (
                requested_mode == "gamepad" and controls.automatic_gamepad
            )
            can_skip_reservation = can_select_alternative or requested_mode == "keyboard-mouse"
            candidates = (
                (identity, *controls.alternate_gamepads) if can_select_alternative else (identity,)
            )
            for candidate in candidates:
                lock_path = _lock_path("minecraft-gamepads", candidate)
                with ExitStack() as reservation:
                    try:
                        reservation.enter_context(_gamepad_reservation(lock_path, create=True))
                    except SteamZeroError as exc:
                        if exc.code != "E-TX-LOCKED" or not can_skip_reservation:
                            raise
                        continue
                    relay = ControllerRelay(
                        partial(self._relay_source, candidate),
                        lambda: request_session_menu(session_id, profile_id),
                    )
                    try:
                        node = relay.start()
                        if node is not None:
                            yield (
                                replace(
                                    controls,
                                    wrapper=self._gamepad_wrapper(bwrap, (node,)),
                                    device_id=candidate,
                                    alternate_gamepads=(),
                                    automatic_gamepad=False,
                                ),
                                relay,
                            )
                            return
                        if (
                            relay.source_changed
                            and requested_mode == "gamepad"
                            and not can_select_alternative
                        ):
                            raise SteamZeroError(
                                "E-COMPONENT-DEGRADED",
                                detail=(
                                    "O gamepad mudou antes de abrir. "
                                    "Reconecte o controle escolhido."
                                ),
                            )
                    finally:
                        relay.close()
        if requested_mode == "gamepad":
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail="Nenhum gamepad está disponível para este jogador."
                if controls.automatic_gamepad
                else "O gamepad virtual está indisponível. Escolha outro modo de controle.",
            )
        flags = tuple(flag for flag in controls.flatpak_flags if flag not in _GAMEPAD_FLAGS)
        fallback_touch = requested_mode == "touch" or (
            requested_mode == "auto" and controls.automatic_touch_fallback
        )
        if fallback_touch:
            flags += tuple(flag for flag in _WAYLAND_FLAGS if flag not in flags)
        yield (
            replace(
                controls,
                mode="touch" if fallback_touch else "keyboard-mouse",
                flatpak_flags=flags,
                wrapper=(),
                device_id=None,
                alternate_gamepads=(),
                automatic_gamepad=False,
                automatic_touch_fallback=False,
            ),
            None,
        )

    def _relay_source(self, identity: str) -> tuple[Path, int] | None:
        pad = next((row for row in self._devices() if row["id"] == identity), None)
        if pad is None:
            return None
        try:
            events = self._relay_events(pad["nodes"])
            if len(events) == 1:
                path = events[0]
                # Compare the opened fd with the sysfs device, even across a hotplug.
                number = _read_small(self._sys_class / path.name / "dev")
                if _UDEV_ID.fullmatch(number):
                    major, minor = map(int, number.split(":"))
                    return path, os.makedev(major, minor)
        except (OSError, SteamZeroError):
            pass
        return None

    def _relay_events(self, names: Sequence[str]) -> list[Path]:
        return [node for node in self._admitted_nodes(names) if node.name.startswith("event")]

    def _admitted_nodes(self, names: Sequence[str]) -> tuple[Path, ...]:
        result = []
        for name in sorted(set(names)):
            if not _NODE.fullmatch(name):
                continue
            if name.startswith("event") and not self._is_gamepad(name):
                continue
            path = self._input_dir / name
            try:
                info = path.lstat()
            except OSError:
                continue
            number = _read_small(self._sys_class / name / "dev")
            if (
                stat.S_ISCHR(info.st_mode)
                and number == f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}"
            ):
                result.append(path)
        if not any(path.name.startswith("event") for path in result):
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail="O nó evdev do gamepad escolhido não está disponível.",
            )
        return tuple(result)
