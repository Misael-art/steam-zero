# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Apply one-shot KWin layouts only to Minecraft windows owned by this match."""

from __future__ import annotations

import importlib.resources
import json
import os
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import tempfile
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from itertools import islice
from pathlib import Path
from threading import Event
from urllib.parse import quote

from steamzero.adapters.desktop_kde import Runner, run_command
from steamzero.adapters.launcher_process import spawn_supervised, terminate_child
from steamzero.core import fs, paths

_POLL_INTERVAL = 2.0
_SETTLE_INTERVAL = 0.5
_RETRY_INTERVAL = 8.0
_MAX_TREE = 96
_MAX_TASKS = 48
_SERVICE = "org.kde.KWin"
_SCRIPTING = "org.kde.kwin.Scripting"
_NESTED_START_TIMEOUT = 5.0
_X11_SOCKET_DIR = Path("/tmp/.X11-unix")  # noqa: S108 - standard local X11 socket directory
# Keep the graphical session separate from the account and process environment.
DISPLAY_VARIABLES = frozenset(
    {
        "DISPLAY",
        "WAYLAND_DISPLAY",
        "XAUTHORITY",
        "DBUS_SESSION_BUS_ADDRESS",
        "XDG_CURRENT_DESKTOP",
        "XDG_SESSION_TYPE",
        "GAMESCOPE_WAYLAND_DISPLAY",
        "STEAMZERO_GAMEMODE_SESSION",
        "STEAM_GAME_DISPLAY_0",
        "ENABLE_GAMESCOPE_WSI",
        "QT_QPA_PLATFORM",
        "SDL_VIDEODRIVER",
        "GDK_BACKEND",
    }
)
_BUS_CONFIG = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <type>session</type>
  <listen>{address}</listen>
  <auth>EXTERNAL</auth>
  <policy context="default">
    <allow send_destination="*"/>
    <allow receive_sender="*"/>
    <allow own="*"/>
  </policy>
</busconfig>
"""
_DISPLAY_REPORT = """#!/bin/sh
printf '%s\\n' "$DISPLAY" "$XAUTHORITY" > "$0.display.new" || exit 1
mv -- "$0.display.new" "$0.display" || exit 1
exec /usr/bin/sleep infinity
"""


def _child_tree(root: int) -> tuple[int, ...]:
    """Read only the descendants of the supervised launcher, bounded per client."""
    if root < 2:
        return ()
    seen: set[int] = set()
    pending = deque([root])
    while pending and len(seen) < _MAX_TREE:
        pid = pending.popleft()
        if pid in seen:
            continue
        process = Path("/proc") / str(pid)
        try:
            if process.stat().st_uid != os.getuid():
                continue
            seen.add(pid)
            if (process / "comm").read_text(encoding="utf-8").strip() == "java":
                continue
            for task in islice((process / "task").iterdir(), _MAX_TASKS):
                try:
                    with (task / "children").open(encoding="ascii") as entries:
                        children = [
                            int(value) for value in entries.read(2_048).split() if value.isdecimal()
                        ]
                except OSError:
                    continue
                pending.extend(children[: max(0, _MAX_TREE - len(pending))])
        except (OSError, UnicodeError):
            continue
    return tuple(sorted(seen))


def _is_socket(path: Path) -> bool:
    try:
        return stat.S_ISSOCK(path.lstat().st_mode)
    except OSError:
        return False


def display_backend(environment: Mapping[str, str] | None = None) -> str | None:
    environment = os.environ if environment is None else environment
    desktop = environment.get("XDG_CURRENT_DESKTOP", "").casefold().split(":")
    wayland = environment.get("WAYLAND_DISPLAY")
    if (
        "gamescope" in desktop
        or environment.get("STEAMZERO_GAMEMODE_SESSION") == "1"
        or (wayland and wayland == environment.get("GAMESCOPE_WAYLAND_DISPLAY"))
    ):
        return "gamescope"
    if "kde" in desktop:
        if wayland:
            return "kwin-wayland"
        if environment.get("XDG_SESSION_TYPE", "").casefold() == "x11" and environment.get(
            "DISPLAY"
        ):
            return "kwin-x11"
    return None


class KWinTiling:
    """A scoped layout requester and a bounded reconciliation loop for game windows."""

    def __init__(
        self,
        *,
        enabled: bool,
        runner: Runner = run_command,
        display_environment: Mapping[str, str] | None = None,
        window_pattern: str | None = None,
    ) -> None:
        # Other games are matched by process tree and this application class pattern.
        self._window_pattern = window_pattern
        self._environment = os.environ.copy()
        self._explicit_display = display_environment is not None
        if display_environment is not None:
            for name in DISPLAY_VARIABLES | {"WAYLAND_SOCKET", "SESSION_MANAGER"}:
                self._environment.pop(name, None)
            self._environment.update(display_environment)
        self.backend = display_backend(self._environment)
        self._bus = (
            self._environment.get("DBUS_SESSION_BUS_ADDRESS") if self._explicit_display else None
        )
        self._command = (
            shutil.which("qdbus6")
            if enabled
            and self.backend in {"kwin-wayland", "kwin-x11"}
            and (not self._explicit_display or self._bus)
            else None
        )
        self._run = runner
        self._state = "waiting" if self._command else "unavailable" if enabled else "disabled"
        self._next = 0.0
        self._last_targets: tuple[tuple[int, ...], int | None, tuple[int, ...]] = ((), None, ())
        self._had_multiple = False
        self._last_players: tuple[int, int] | None = None
        self._scratch: tempfile.TemporaryDirectory[str] | None = None
        self._nested: list[subprocess.Popen[bytes]] = []
        self._client_display: dict[str, str] | None = None

    @property
    def state(self) -> str:
        return self._state

    @property
    def client_environment(self) -> dict[str, str] | None:
        if self._client_display is None:
            return self._environment.copy() if self._explicit_display else None
        environment = self._environment.copy()
        for name in (
            "WAYLAND_SOCKET",
            "XAUTHORITY",
            "GAMESCOPE_WAYLAND_DISPLAY",
            "STEAM_GAME_DISPLAY_0",
            "ENABLE_GAMESCOPE_WSI",
        ):
            environment.pop(name, None)
        environment.update(self._client_display)
        return environment

    @property
    def overlay_environment(self) -> dict[str, str] | None:
        if self._bus and (self._client_display or self.backend == "kwin-wayland"):
            return {
                **(self.client_environment or self._environment),
                "DBUS_SESSION_BUS_ADDRESS": self._bus,
            }
        return None

    @property
    def wayland(self) -> bool:
        return self._client_display is not None or bool(self._environment.get("WAYLAND_DISPLAY"))

    @property
    def lost(self) -> bool:
        return any(process.poll() is not None for process in self._nested)

    def prepare(self, stopping: Event) -> None:
        if self.backend != "gamescope" or self._state != "unavailable" or stopping.is_set():
            return
        runtime = paths.runtime_dir()
        parents = self._gamescope_parents(runtime.parent)
        if not parents:
            return
        compositor, bus, command = (
            shutil.which(binary) for binary in ("kwin_wayland", "dbus-daemon", "qdbus6")
        )
        if not (compositor and bus and command):
            return
        for parent in parents:
            self._prepare_nested(parent, runtime, compositor, bus, command, stopping)
            if self._client_display is not None or stopping.is_set():
                return

    def _gamescope_parents(self, runtime: Path) -> list[tuple[str, str]]:
        parents: list[tuple[str, str]] = []
        wayland = self._environment.get("GAMESCOPE_WAYLAND_DISPLAY", "")
        if not wayland or Path(wayland).name != wayland or not _is_socket(runtime / wayland):
            return parents
        if self._environment.get("WAYLAND_DISPLAY") == wayland:
            parents.append(("--wayland-display", wayland))
        # Gamescope publishes this socket even when xdg-shell is hidden. Check
        # its upstream naming before using the designated game X display.
        x11 = self._environment.get("STEAM_GAME_DISPLAY_0", "")
        if (
            re.fullmatch(r"gamescope-\d+", wayland)
            and re.fullmatch(r":\d+", x11)
            and _is_socket(_X11_SOCKET_DIR / f"X{x11[1:]}")
        ):
            parents.append(("--x11-display", x11))
        if len(parents) == 2 and (probe := shutil.which("wayland-info")):
            # Modern nested KWin requires subsurfaces. Some Gamescope
            # versions expose xdg-shell without advertising wl_subcompositor.
            result = self._run(
                (
                    "env",
                    "-u",
                    "WAYLAND_SOCKET",
                    "--",
                    f"XDG_RUNTIME_DIR={runtime}",
                    f"WAYLAND_DISPLAY={wayland}",
                    probe,
                    "-i",
                    "wl_subcompositor",
                ),
                1.0,
            )
            if result.returncode == 0 and "wl_subcompositor" not in result.stdout:
                parents.reverse()
        return parents

    def _prepare_nested(
        self,
        parent: tuple[str, str],
        runtime: Path,
        compositor: str,
        bus: str,
        command: str,
        stopping: Event,
    ) -> None:
        try:
            directory = fs.ensure_private_child(runtime.parent, runtime.name)
            self._scratch = tempfile.TemporaryDirectory(prefix="mc-kwin-", dir=directory)
            scratch = Path(self._scratch.name)
            address = f"unix:path={quote(str(scratch / 'bus'), safe='/')}"
            config = scratch / "bus.conf"
            fs.write_atomic_text(config, _BUS_CONFIG.format(address=address))
            self._nested.append(
                spawn_supervised(
                    (bus, "--nofork", f"--config-file={config}", f"--address={address}"),
                    stdout=subprocess.DEVNULL,
                )
            )
            if not self._ready(stopping, (scratch / "bus").is_socket):
                return
            self._start_compositor(compositor, parent, address, scratch, command, stopping)
        except (OSError, ValueError):
            pass
        finally:
            if self._client_display is None:
                self.close()

    def _start_compositor(
        self,
        compositor: str,
        parent: tuple[str, str],
        address: str,
        scratch: Path,
        command: str,
        stopping: Event,
    ) -> None:
        report = scratch / "session"
        fs.write_atomic_text(report, _DISPLAY_REPORT, mode=0o700)
        socket = f"steamzero-minecraft-{secrets.token_hex(8)}"
        environment = self._environment.copy()
        for name in (
            "DISPLAY",
            "XAUTHORITY",
            "WAYLAND_DISPLAY",
            "WAYLAND_SOCKET",
            "SESSION_MANAGER",
        ):
            environment.pop(name, None)
        backend, parent_display = parent
        if backend == "--x11-display":
            environment["DISPLAY"] = parent_display
            if authority := self._environment.get("XAUTHORITY"):
                environment["XAUTHORITY"] = authority
        else:
            environment["WAYLAND_DISPLAY"] = parent_display
        environment.update(
            DBUS_SESSION_BUS_ADDRESS=address,
            XDG_CONFIG_HOME=str(scratch / "config"),
            XDG_CACHE_HOME=str(scratch / "cache"),
            XDG_DATA_HOME=str(scratch / "data"),
        )
        self._nested.append(
            spawn_supervised(
                (
                    compositor,
                    *parent,
                    "--socket",
                    socket,
                    "--xwayland",
                    "--fullscreen",
                    "true",
                    "--no-lockscreen",
                    "--no-global-shortcuts",
                    "--no-kactivities",
                    "--exit-with-session",
                    shlex.quote(str(report)),
                ),
                env=environment,
                stdout=subprocess.DEVNULL,
            )
        )
        snapshot = report.with_suffix(".display")
        deadline = time.monotonic() + _NESTED_START_TIMEOUT
        if not self._ready(stopping, snapshot.is_file, deadline=deadline):
            return
        display, authority = snapshot.read_text(encoding="utf-8").splitlines()
        parent_x11 = self._environment.get("STEAM_GAME_DISPLAY_0")
        if not re.fullmatch(r":\d+", display) or display in (
            parent_x11,
            self._environment.get("DISPLAY"),
        ):
            return
        scripting = (command, "--bus", address, _SERVICE, "/Scripting")
        if not self._ready(
            stopping, lambda: self._run(scripting, 1.0).returncode == 0, deadline=deadline
        ):
            return
        if stopping.is_set() or self.lost:
            return
        self._client_display = {
            "DISPLAY": display,
            "WAYLAND_DISPLAY": socket,
            "XDG_SESSION_TYPE": "wayland",
        }
        if authority:
            self._client_display["XAUTHORITY"] = authority
        self._bus = address
        self._command = command
        self._state = "waiting"

    def _ready(
        self, stopping: Event, ready: Callable[[], bool], *, deadline: float | None = None
    ) -> bool:
        if deadline is None:
            deadline = time.monotonic() + _NESTED_START_TIMEOUT
        while not stopping.is_set() and not self.lost and time.monotonic() < deadline:
            if ready():
                return True
            stopping.wait(0.05)
        return False

    def close(self) -> None:
        for process in reversed(self._nested):
            terminate_child(process, grace_seconds=1)
        self._nested.clear()
        if self._scratch is not None:
            self._scratch.cleanup()
            self._scratch = None
        if self._command is not None and self.backend == "gamescope":
            self._command = self._bus = None
            self._client_display = None
            self._state = "unavailable"

    def sync(
        self,
        clients: Sequence[subprocess.Popen[bytes]],
        *,
        keyboard: subprocess.Popen[bytes] | None = None,
        gamepads: Sequence[subprocess.Popen[bytes]] = (),
    ) -> None:
        if self._command is None:
            return
        now = time.monotonic()
        client_pids = tuple(process.pid for process in clients if process.poll() is None)
        keyboard_pid = keyboard.pid if keyboard and keyboard.poll() is None else None
        gamepad_pids = (
            tuple(process.pid for process in gamepads if process.poll() is None)
            if keyboard_pid is not None
            else ()
        )
        targets = (client_pids, keyboard_pid if gamepad_pids else None, gamepad_pids)
        targets_changed = targets != self._last_targets
        if not targets_changed and now < self._next:
            return
        self._last_targets = targets
        self._next = now + (_SETTLE_INTERVAL if targets_changed else _POLL_INTERVAL)
        if len(client_pids) > 1:
            self._had_multiple = True
        panes = tuple(_child_tree(pid) for pid in client_pids) if self._had_multiple else ()
        keyboard_pids = (
            _child_tree(keyboard_pid) if keyboard_pid is not None and gamepad_pids else ()
        )
        gamepad_panes = tuple(_child_tree(pid) for pid in gamepad_pids) if keyboard_pids else ()
        if not any(panes) and not any(gamepad_panes):
            return
        try:
            requested = self._request(
                panes,
                expand_single=len(client_pids) == 1,
                keyboard=keyboard_pids,
                gamepads=gamepad_panes,
            )
        except (OSError, ValueError):
            requested = False
        if panes:
            self._state = "requested" if requested else "failed"
        if not requested:
            self._next = time.monotonic() + _RETRY_INTERVAL

    def sync_players(self, process: subprocess.Popen[bytes], count: int) -> None:
        """Tile the windows of one process that number their players in the title."""
        if self._command is None or self._window_pattern is None or process.poll() is not None:
            return
        now = time.monotonic()
        targets = (process.pid, count)
        changed = targets != self._last_players
        if not changed and now < self._next:
            return
        self._last_players = targets
        self._next = now + (_SETTLE_INTERVAL if changed else _POLL_INTERVAL)
        pids = json.dumps(_child_tree(process.pid))
        pattern = json.dumps(self._window_pattern)
        try:
            requested = self._evaluate(
                f"tilesPlayers(workspace, KWin.MaximizeArea, {pids}, {int(count)}, {pattern});\n"
            )
        except (OSError, ValueError):
            requested = False
        self._state = "requested" if requested else "failed"
        if not requested:
            self._next = time.monotonic() + _RETRY_INTERVAL

    def _request(
        self,
        panes: tuple[tuple[int, ...], ...],
        *,
        expand_single: bool,
        keyboard: tuple[int, ...],
        gamepads: tuple[tuple[int, ...], ...],
    ) -> bool:
        invocation = json.dumps([panes, expand_single], separators=(",", ":"))
        focus = ""
        if gamepads:
            focus = (
                f"keepMinecraftKeyboardFocus(workspace, {json.dumps(keyboard)}, "
                f"{json.dumps(gamepads)});\n"
            )
        if self._window_pattern is not None:
            pattern = json.dumps(self._window_pattern)
            return self._evaluate(
                f"const panes = {invocation};\n"
                f"tilesOwned(workspace, KWin.MaximizeArea, panes[0], panes[1], {pattern});\n"
            )
        return self._evaluate(
            f"const panes = {invocation};\n"
            "tilesMinecraft(workspace, KWin.MaximizeArea, panes[0], panes[1]);\n" + focus
        )

    def focus_game(self, clients: Sequence[subprocess.Popen[bytes]]) -> bool:
        if self._command is None:
            return False
        panes = tuple(_child_tree(client.pid) for client in clients if client.poll() is None)
        return self._focus("focusMinecraft", panes)

    def focus_launcher(self, process: subprocess.Popen[bytes]) -> bool:
        if self._command is None:
            return False
        return self._focus(
            "focusLauncher", _child_tree(process.pid) if process.poll() is None else ()
        )

    def _focus(self, operation: str, targets: Sequence[int] | Sequence[Sequence[int]]) -> bool:
        if not targets:
            return False
        try:
            return self._evaluate(
                f"{operation}(workspace, {json.dumps(list(targets))});", timeout=0.75
            )
        except (OSError, ValueError):
            return False

    def _evaluate(self, invocation: str, *, timeout: float = 1.5) -> bool:
        command = self._command
        if command is None:
            return False
        source = (
            importlib.resources.files("steamzero.ui")
            .joinpath("qml/launcher/MinecraftSplit.js")
            .read_text(encoding="utf-8")
        )
        source += f"\n{invocation}\n"
        runtime = paths.runtime_dir()
        directory = fs.ensure_private_child(runtime.parent, runtime.name)
        label = f"steamzero-minecraft-{secrets.token_hex(12)}"
        target = (command, "--bus", self._bus, _SERVICE) if self._bus else (command, _SERVICE)
        base = (*target, "/Scripting")
        with tempfile.TemporaryDirectory(prefix=f"{label}-", dir=directory) as scratch:
            script = Path(scratch) / "layout.js"
            fs.write_atomic_text(script, source)
            try:
                result = self._run((*base, f"{_SCRIPTING}.loadScript", str(script), label), timeout)
                if result.returncode != 0:
                    return False
                number = int(result.stdout.strip())
                if number < 0:
                    return False
                ran = self._run(
                    (*target, f"/Scripting/Script{number}", "org.kde.kwin.Script.run"),
                    timeout,
                )
                return ran.returncode == 0
            finally:
                self._run((*base, f"{_SCRIPTING}.unloadScript", label), timeout)
