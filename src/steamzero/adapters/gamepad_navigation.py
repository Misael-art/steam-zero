# SPDX-License-Identifier: GPL-3.0-or-later
"""Navigate the Launcher with any Linux gamepad, without configuration.

The Launcher already answers to arrows, Enter, Escape and a few shortcuts. A
private virtual keyboard turns gamepad presses into those keys, the same way
Steam Input's keyboard emulation does. Buttons follow the positional SDL
layout: bottom confirms, right goes back, top searches, Start opens the session
menu and Select the controller board. The D-pad, hat and left stick move.

Gamepads are opened read-only and only while the Launcher window is active and
no game session owns the screen. Nothing is grabbed, so other clients keep
their input; on the Steam Deck the kernel's mouse emulation returns as soon as
the Launcher stops reading. When Steam Input is running it already navigates,
so this service stays idle to avoid duplicated presses.
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import hashlib
import os
import re
import select
import struct
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
SYN_REPORT = 0
BTN_SOUTH, BTN_EAST, BTN_NORTH, BTN_WEST = 0x130, 0x131, 0x133, 0x134
BTN_SELECT, BTN_START = 0x13A, 0x13B
BTN_DPAD_UP, BTN_DPAD_DOWN, BTN_DPAD_LEFT, BTN_DPAD_RIGHT = 0x220, 0x221, 0x222, 0x223
ABS_X, ABS_Y, ABS_HAT0X, ABS_HAT0Y = 0x00, 0x01, 0x10, 0x11

KEY_ESC, KEY_ENTER, KEY_F, KEY_F2 = 1, 28, 33, 60
KEY_UP, KEY_LEFT, KEY_RIGHT, KEY_DOWN, KEY_COMPOSE = 103, 105, 106, 108, 127

BUTTON_KEYS = {
    BTN_SOUTH: KEY_ENTER,
    BTN_EAST: KEY_ESC,
    BTN_NORTH: KEY_F,
    BTN_START: KEY_COMPOSE,
    BTN_SELECT: KEY_F2,
}
DIRECTION_KEYS = {"up": KEY_UP, "down": KEY_DOWN, "left": KEY_LEFT, "right": KEY_RIGHT}
DPAD_BUTTONS = {
    BTN_DPAD_UP: "up",
    BTN_DPAD_DOWN: "down",
    BTN_DPAD_LEFT: "left",
    BTN_DPAD_RIGHT: "right",
}
KEYBOARD_NAME = "SteamZero navegacao por controle"
STEAM_VIRTUAL_GAMEPAD = (0x28DE, 0x11FF)
REPEAT_DELAY = 0.35
REPEAT_INTERVAL = 0.09
STICK_THRESHOLD = 0.6
HEARTBEAT_SECONDS = 1.5
RESCAN_SECONDS = 2.0
MAX_DEVICES = 16
_EVENT = struct.Struct("llHHi")
_ABSINFO = struct.Struct("6i")
_EVENT_NODE = re.compile(r"event[0-9]+\Z")


def _ioc(direction: int, kind: int, number: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (kind << 8) | number


def _eviocgabs(code: int) -> int:
    return _ioc(2, ord("E"), 0x40 + code, _ABSINFO.size)


UI_SET_EVBIT = _ioc(1, ord("U"), 100, 4)
UI_SET_KEYBIT = _ioc(1, ord("U"), 101, 4)
UI_DEV_SETUP = _ioc(1, ord("U"), 3, 92)
UI_DEV_CREATE = _ioc(0, ord("U"), 1, 0)
UI_DEV_DESTROY = _ioc(0, ord("U"), 2, 0)


def _read(path: Path, limit: int = 256) -> str:
    try:
        with path.open("rb") as handle:
            return handle.read(limit).decode("utf-8", "replace").strip()
    except OSError:
        return ""


def _hex(path: Path) -> int | None:
    try:
        return int(_read(path, 16), 16)
    except ValueError:
        return None


def _has_bit(bitmap: str, bit: int) -> bool:
    """Read a sysfs capability bitmap: space-separated longs, most significant first."""
    words = bitmap.split()
    try:
        values = [int(word, 16) for word in reversed(words)]
    except ValueError:
        return False
    bits = struct.calcsize("l") * 8
    index, offset = divmod(bit, bits)
    return index < len(values) and bool(values[index] >> offset & 1)


@dataclass(frozen=True)
class Gamepad:
    """One evdev gamepad node; ``identity`` matches the controller board."""

    identity: str
    name: str
    node: Path
    vendor: int | None
    product: int | None


def discover_gamepads(
    sys_class: Path = Path("/sys/class/input"), dev_input: Path = Path("/dev/input")
) -> tuple[list[Gamepad], bool]:
    """Gamepads by sysfs capability, without opening them; and whether Steam Input is present."""
    found: list[Gamepad] = []
    steam_input = False
    for entry in sorted(sys_class.glob("event[0-9]*"))[:256]:
        if not _EVENT_NODE.fullmatch(entry.name):
            continue
        device = entry / "device"
        name = _read(device / "name", 128)
        vendor, product = _hex(device / "id" / "vendor"), _hex(device / "id" / "product")
        if (vendor, product) == STEAM_VIRTUAL_GAMEPAD:
            steam_input = True
            continue
        lowered = name.casefold()
        if (
            not name
            or name == KEYBOARD_NAME
            or name.startswith("SteamZero ")
            or "motion sensor" in lowered
            or "touchpad" in lowered
            or not _has_bit(_read(device / "capabilities" / "key", 1024), BTN_SOUTH)
        ):
            continue
        location = _read(device / "uniq") or re.sub(r"/input\d+$", "", _read(device / "phys"))
        if not location:
            location = str(device.resolve().parent)
        identity = hashlib.sha256(f"{vendor}:{product}:{location}".encode()).hexdigest()[:24]
        found.append(Gamepad(identity, name[:120], dev_input / entry.name, vendor, product))
    return found[:MAX_DEVICES], steam_input


def steam_client_running(proc: Path = Path("/proc")) -> bool:
    for entry in proc.iterdir() if proc.is_dir() else ():
        if entry.name.isdigit() and _read(entry / "comm", 32) in {"steam", "steamwebhelper"}:
            return True
    return False


@dataclass
class _DeviceState:
    axes: dict[int, tuple[int, int]] = field(default_factory=dict)
    values: dict[int, int] = field(default_factory=dict)
    dpad: set[str] = field(default_factory=set)
    direction: str | None = None
    next_repeat: float = 0.0


class NavigationTranslator:
    """Pure translation of gamepad events into key presses; time is injected."""

    def __init__(
        self, *, repeat_delay: float = REPEAT_DELAY, repeat_interval: float = REPEAT_INTERVAL
    ) -> None:
        self._repeat_delay = repeat_delay
        self._repeat_interval = repeat_interval
        self._devices: dict[str, _DeviceState] = {}
        self._held: dict[tuple[str, int], int] = {}

    def attach(self, identity: str, axes: dict[int, tuple[int, int]]) -> None:
        self._devices[identity] = _DeviceState(axes=dict(axes))

    def detach(self, identity: str) -> list[tuple[int, int]]:
        self._devices.pop(identity, None)
        released = [(key, 0) for (device, _code), key in self._held.items() if device == identity]
        self._held = {slot: key for slot, key in self._held.items() if slot[0] != identity}
        return released

    def release_all(self) -> list[tuple[int, int]]:
        released = [(key, 0) for key in self._held.values()]
        self._held.clear()
        for state in self._devices.values():
            state.dpad.clear()
            state.values.clear()
            state.direction = None
        return released

    def _stick(self, state: _DeviceState, code: int) -> int:
        low, high = state.axes.get(code, (0, 0))
        if high <= low or code not in state.values:
            return 0
        middle, half = (low + high) / 2, (high - low) / 2
        position = (state.values[code] - middle) / half
        return 1 if position >= STICK_THRESHOLD else -1 if position <= -STICK_THRESHOLD else 0

    def _direction(self, state: _DeviceState) -> str | None:
        for name in ("up", "down", "left", "right"):
            if name in state.dpad:
                return name
        hat_x, hat_y = state.values.get(ABS_HAT0X, 0), state.values.get(ABS_HAT0Y, 0)
        if hat_y or hat_x:
            return "up" if hat_y < 0 else "down" if hat_y > 0 else "left" if hat_x < 0 else "right"
        x, y = self._stick(state, ABS_X), self._stick(state, ABS_Y)
        if y:
            return "up" if y < 0 else "down"
        if x:
            return "left" if x < 0 else "right"
        return None

    def event(
        self, identity: str, kind: int, code: int, value: int, now: float
    ) -> list[tuple[int, int]]:
        state = self._devices.get(identity)
        if state is None:
            return []
        out: list[tuple[int, int]] = []
        if kind == EV_KEY and code in BUTTON_KEYS:
            slot = (identity, code)
            if value and slot not in self._held:
                self._held[slot] = BUTTON_KEYS[code]
                out.append((BUTTON_KEYS[code], 1))
            elif not value and slot in self._held:
                out.append((self._held.pop(slot), 0))
            return out
        if kind == EV_KEY and code in DPAD_BUTTONS:
            (state.dpad.add if value else state.dpad.discard)(DPAD_BUTTONS[code])
        elif kind == EV_ABS and code in {ABS_X, ABS_Y, ABS_HAT0X, ABS_HAT0Y}:
            state.values[code] = value
        else:
            return out
        direction = self._direction(state)
        if direction != state.direction:
            state.direction = direction
            if direction is not None:
                key = DIRECTION_KEYS[direction]
                out.extend(((key, 1), (key, 0)))
                state.next_repeat = now + self._repeat_delay
        return out

    def tick(self, now: float) -> list[tuple[int, int]]:
        out: list[tuple[int, int]] = []
        for state in self._devices.values():
            if state.direction is not None and now >= state.next_repeat:
                key = DIRECTION_KEYS[state.direction]
                out.extend(((key, 1), (key, 0)))
                state.next_repeat = now + self._repeat_interval
        return out


class VirtualKeyboard:
    """A uinput keyboard limited to the keys the Launcher navigation uses."""

    KEYS = (*BUTTON_KEYS.values(), *DIRECTION_KEYS.values())

    def __init__(self, path: Path = Path("/dev/uinput")) -> None:
        self._fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            fcntl.ioctl(self._fd, UI_SET_EVBIT, EV_KEY)
            fcntl.ioctl(self._fd, UI_SET_EVBIT, EV_SYN)
            for key in self.KEYS:
                fcntl.ioctl(self._fd, UI_SET_KEYBIT, key)
            setup = struct.pack("4H80sI", 0x06, 0x5A00, 0x0001, 1, KEYBOARD_NAME.encode(), 0)
            fcntl.ioctl(self._fd, UI_DEV_SETUP, setup)
            fcntl.ioctl(self._fd, UI_DEV_CREATE)
        except OSError:
            os.close(self._fd)
            raise

    def emit(self, presses: Iterable[tuple[int, int]]) -> None:
        for key, value in presses:
            os.write(self._fd, _EVENT.pack(0, 0, EV_KEY, key, value))
            os.write(self._fd, _EVENT.pack(0, 0, EV_SYN, SYN_REPORT, 0))

    def close(self) -> None:
        try:
            fcntl.ioctl(self._fd, UI_DEV_DESTROY)
        finally:
            os.close(self._fd)


def _axis_ranges(fd: int) -> dict[int, tuple[int, int]]:
    ranges: dict[int, tuple[int, int]] = {}
    for code in (ABS_X, ABS_Y):
        buffer = bytearray(_ABSINFO.size)
        try:
            fcntl.ioctl(fd, _eviocgabs(code), buffer)
        except OSError:
            continue
        _value, low, high, *_rest = _ABSINFO.unpack(buffer)
        ranges[code] = (low, high)
    return ranges


class GamepadNavigator:
    """Owns the virtual keyboard and the gamepads while the Launcher is in front."""

    def __init__(
        self,
        *,
        discover: Callable[[], tuple[list[Gamepad], bool]] = discover_gamepads,
        steam_running: Callable[[], bool] = steam_client_running,
        keyboard_factory: Callable[[], Any] = VirtualKeyboard,
        open_device: Callable[[Path], int] = lambda node: os.open(
            node, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC
        ),
        axis_ranges: Callable[[int], dict[int, tuple[int, int]]] = _axis_ranges,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._discover = discover
        self._steam_running = steam_running
        self._keyboard_factory = keyboard_factory
        self._open_device = open_device
        self._axis_ranges = axis_ranges
        self._clock = clock
        self._translator = NavigationTranslator()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._active_until = 0.0
        self._blocked = False
        self._keyboard: Any | None = None
        self._open: dict[str, tuple[int, Gamepad]] = {}
        self._last_scan = -RESCAN_SECONDS
        self._state = "idle"
        self._reason = "A janela do Launcher não está em primeiro plano."
        self._last_used: str | None = None
        self._last_used_name = ""

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._run, name="gamepad-navigation", daemon=True
            )
            self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2)
        with self._lock:
            self._close_all()

    def heartbeat(self, active: bool, *, blocked: bool = False) -> None:
        with self._lock:
            self._active_until = self._clock() + HEARTBEAT_SECONDS if active else 0.0
            self._blocked = blocked

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "state": self._state,
                "reason": self._reason,
                "lastControllerId": self._last_used,
                "lastControllerName": self._last_used_name,
                "devices": len(self._open),
            }

    def _close_all(self) -> None:
        if self._keyboard is not None:
            with contextlib.suppress(OSError):
                self._keyboard.emit(self._translator.release_all())
        for identity, (fd, _pad) in list(self._open.items()):
            self._translator.detach(identity)
            os.close(fd)
        self._open.clear()
        if self._keyboard is not None:
            with contextlib.suppress(OSError):
                self._keyboard.close()
            self._keyboard = None

    def _idle(self, state: str, reason: str) -> None:
        if self._open or self._keyboard is not None:
            self._close_all()
        self._state, self._reason = state, reason

    def step(self, timeout: float = 0.03) -> bool:
        """One iteration: gate, rescan, read and emit; False when idle.

        Public for deterministic tests.
        """
        with self._lock:
            now = self._clock()
            if now >= self._active_until or self._blocked:
                self._idle(
                    "idle",
                    "Uma partida está em andamento."
                    if self._blocked
                    else "A janela do Launcher não está em primeiro plano.",
                )
                # Coming back to the front rescans at once.
                self._last_scan = -RESCAN_SECONDS
                return False
            if now - self._last_scan >= RESCAN_SECONDS:
                self._last_scan = now
                pads, steam_input = self._discover()
                if steam_input or self._steam_running():
                    self._idle("steam-input", "O Steam Input já controla a navegação.")
                    return False
                if pads and self._keyboard is None:
                    try:
                        self._keyboard = self._keyboard_factory()
                    except OSError as exc:
                        self._idle("unavailable", f"Teclado virtual indisponível: {exc.strerror}")
                        return False
                if self._keyboard is not None:
                    self._sync(pads)
            elif self._state in {"steam-input", "unavailable"}:
                return False
            self._state = "active" if self._open else "waiting"
            self._reason = "" if self._open else "Conecte um controle para navegar."
            fds = {fd: identity for identity, (fd, _pad) in self._open.items()}
        readable: list[int] = []
        if fds:
            try:
                readable, _w, _x = select.select(list(fds), [], [], timeout)
            except (OSError, ValueError):
                readable = []
        elif timeout:
            time.sleep(min(timeout, 0.2))
        with self._lock:
            if self._keyboard is None:
                return True
            for fd in readable:
                identity = fds.get(fd)
                if identity is not None and identity in self._open:
                    self._drain(identity, fd)
            try:
                self._keyboard.emit(self._translator.tick(self._clock()))
            except OSError:
                self._idle("unavailable", "O teclado virtual deixou de responder.")
        return True

    def _emit(self, presses: list[tuple[int, int]]) -> None:
        if self._keyboard is not None and presses:
            self._keyboard.emit(presses)

    def _sync(self, pads: list[Gamepad]) -> None:
        present = {pad.identity: pad for pad in pads}
        for identity in [key for key in self._open if key not in present]:
            fd, _pad = self._open.pop(identity)
            self._emit(self._translator.detach(identity))
            os.close(fd)
        for identity, pad in present.items():
            if identity in self._open:
                continue
            try:
                fd = self._open_device(pad.node)
            except OSError:
                continue
            self._open[identity] = (fd, pad)
            self._translator.attach(identity, self._axis_ranges(fd))

    def _drain(self, identity: str, fd: int) -> None:
        while True:
            try:
                data = os.read(fd, _EVENT.size * 64)
            except BlockingIOError:
                return
            except OSError as exc:
                if exc.errno in {errno.ENODEV, errno.EBADF}:
                    _fd, _pad = self._open.pop(identity)
                    self._emit(self._translator.detach(identity))
                    os.close(fd)
                return
            if not data:
                return
            now = self._clock()
            for offset in range(0, len(data) - _EVENT.size + 1, _EVENT.size):
                _sec, _usec, kind, code, value = _EVENT.unpack_from(data, offset)
                presses = self._translator.event(identity, kind, code, value, now)
                if presses:
                    self._last_used = identity
                    self._last_used_name = self._open[identity][1].name
                    self._emit(presses)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                if not self.step():
                    self._stop.wait(0.1)
            except Exception:  # the Launcher must outlive a bad device
                with self._lock:
                    self._idle("unavailable", "A leitura dos controles falhou e foi reiniciada.")
                self._stop.wait(0.5)
