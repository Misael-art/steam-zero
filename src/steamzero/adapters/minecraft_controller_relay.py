# SPDX-License-Identifier: GPL-3.0-or-later
"""Forward one Linux gamepad to a Minecraft client and reserve its Guide button."""

from __future__ import annotations

import ctypes as c
import errno
import os
import re
import select
import stat
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path

VIRTUAL_NAME = "SteamZero Minecraft • "
_EV_SYN = 0
_EV_KEY = 1
_EV_ABS = 3
_SYN_REPORT = 0
_BTN_MODE = 0x13C
_READ_SYNC = 1
_READ_NORMAL = 2
_STATUS_SYNC = 1
_GRAB = 3
_UINPUT_MANAGED = -2
_ABS_MAX = 0x3F
_KEY_MAX = 0x2FF
_MENU_BUTTONS = {
    0x130: "accept",
    0x131: "back",
    0x220: "up",
    0x221: "down",
    0x222: "left",
    0x223: "right",
}
_MENU_HATS = {0x10: ("left", "right"), 0x11: ("up", "down")}
_MENU_QUEUE_SIZE = 12
_MENU_INPUT_AGE = 0.5


class _Event(c.Structure):
    _fields_ = [
        ("seconds", c.c_long),
        ("microseconds", c.c_long),
        ("type", c.c_ushort),
        ("code", c.c_ushort),
        ("value", c.c_int),
    ]


class _AbsInfo(c.Structure):
    _fields_ = [
        (name, c.c_int) for name in ("value", "minimum", "maximum", "fuzz", "flat", "resolution")
    ]


def _load() -> c.CDLL:
    lib = c.CDLL("libevdev.so.2")
    pointer = c.c_void_p
    for name, result, arguments in (
        ("new_from_fd", c.c_int, (c.c_int, c.POINTER(pointer))),
        ("free", None, (pointer,)),
        ("grab", c.c_int, (pointer, c.c_int)),
        ("get_name", c.c_char_p, (pointer,)),
        ("set_name", None, (pointer, c.c_char_p)),
        ("has_event_code", c.c_int, (pointer, c.c_uint, c.c_uint)),
        ("get_event_value", c.c_int, (pointer, c.c_uint, c.c_uint)),
        ("get_abs_info", c.POINTER(_AbsInfo), (pointer, c.c_uint)),
        ("set_abs_info", None, (pointer, c.c_uint, c.POINTER(_AbsInfo))),
        ("disable_event_type", c.c_int, (pointer, c.c_uint)),
        ("next_event", c.c_int, (pointer, c.c_uint, c.POINTER(_Event))),
        ("uinput_create_from_device", c.c_int, (pointer, c.c_int, c.POINTER(pointer))),
        ("uinput_get_devnode", c.c_char_p, (pointer,)),
        ("uinput_destroy", None, (pointer,)),
        ("uinput_write_event", c.c_int, (pointer, c.c_uint, c.c_uint, c.c_int)),
    ):
        function = getattr(lib, f"libevdev_{name}")
        function.restype = result
        function.argtypes = arguments
    return lib


def _checked(result: int) -> None:
    if result < 0:
        raise OSError(-result, os.strerror(-result))


@contextmanager
def _source(
    lib: c.CDLL,
    path: Path,
    device_number: int,
    *,
    selected_source: Callable[[], tuple[Path, int] | None],
) -> Iterator[tuple[int, c.c_void_p]]:
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOFOLLOW)
    device = c.c_void_p()
    try:
        info = os.fstat(fd)
        if not stat.S_ISCHR(info.st_mode) or info.st_rdev != device_number:
            raise OSError(errno.ENODEV, "Gamepad mudou durante a abertura")
        _checked(lib.libevdev_new_from_fd(fd, c.byref(device)))
        # A new controller can reuse the same event number. Recheck selection
        # through sysfs, then prove the opened descriptor is still that node.
        if selected_source() != (path, device_number) or not os.path.samestat(info, path.lstat()):
            raise OSError(errno.ENODEV, "A identidade do gamepad mudou durante a abertura")
        yield fd, device
    finally:
        if device:
            lib.libevdev_free(device)
        os.close(fd)


def _axes(lib: c.CDLL, source: c.c_void_p) -> dict[int, tuple[int, int]]:
    axes = {}
    for code in range(_ABS_MAX + 1):
        info = lib.libevdev_get_abs_info(source, code)
        if info:
            axes[code] = (info.contents.minimum, info.contents.maximum)
    return axes


def _keys(lib: c.CDLL, source: c.c_void_p) -> set[int]:
    return {
        code for code in range(_KEY_MAX + 1) if lib.libevdev_has_event_code(source, _EV_KEY, code)
    }


def _axis_rest(code: int, low: int, high: int) -> int:
    # ABS_Z and ABS_RZ are triggers in the standard Linux gamepad mapping.
    return low if code in (2, 5) and low >= 0 else (low + high + 1) // 2


class _Forwarder:
    def __init__(
        self,
        write: Callable[[int, int, int], None],
        menu: Callable[[], None],
        axes: dict[int, tuple[int, int]],
        navigate: Callable[[str], None] | None = None,
    ) -> None:
        self._write = write
        self._menu = menu
        self._axes = axes
        self._held: set[int] = set()
        self._axis_values: dict[int, int] = {}
        self._guide_down = False
        self._playing = True
        self._wait_keys: set[int] = set()
        self._wait_axes: set[int] = set()
        self._navigate = navigate
        self._menu_navigation = False
        self._menu_down: set[int] = set()
        self._menu_hats: dict[int, int] = {}
        self._menu_frame: list[str] = []

    def prime_source(self, lib: c.CDLL, source: c.c_void_p) -> None:
        """Require a fresh gesture for controls held when the source becomes ready."""
        keys = {
            code
            for code in range(_KEY_MAX + 1)
            if lib.libevdev_get_event_value(source, _EV_KEY, code)
        }
        axes = {code: lib.libevdev_get_event_value(source, _EV_ABS, code) for code in self._axes}
        self._wait_keys.update(keys - {_BTN_MODE})
        self._guide_down = _BTN_MODE in keys
        self._menu_down.update(keys & _MENU_BUTTONS.keys())
        self._menu_hats.update(
            (code, (value > 0) - (value < 0)) for code, value in axes.items() if code in _MENU_HATS
        )
        self._wait_axes.update(
            code for code, value in axes.items() if not self._centered(code, value)
        )

    def neutralize_initial_axes(self) -> None:
        # The cloned device can inherit the current physical axis values.
        for code in self._axes:
            self._write(_EV_ABS, code, self._resting(code))
        self._write(_EV_SYN, _SYN_REPORT, 0)

    def set_menu_navigation(self, enabled: bool) -> None:
        if self._menu_navigation != enabled:
            self._menu_frame.clear()
            self._menu_navigation = enabled

    def _navigation_event(self, kind: int, code: int, value: int) -> None:
        command = None
        if kind == _EV_KEY and code in _MENU_BUTTONS:
            if value == 1 and code not in self._menu_down:
                command = _MENU_BUTTONS[code]
            if value:
                self._menu_down.add(code)
            else:
                self._menu_down.discard(code)
        elif kind == _EV_ABS and code in _MENU_HATS:
            direction = (value > 0) - (value < 0)
            if (
                direction
                and code not in self._wait_axes
                and direction != self._menu_hats.get(code, 0)
            ):
                command = _MENU_HATS[code][int(direction > 0)]
            self._menu_hats[code] = direction
        elif kind == _EV_SYN and code == _SYN_REPORT:
            if self._navigate is not None:
                for action in self._menu_frame:
                    self._navigate(action)
            self._menu_frame.clear()
        if self._menu_navigation and command and command not in self._menu_frame:
            self._menu_frame.append(command)

    def set_gameplay(self, enabled: bool) -> None:
        if enabled == self._playing:
            return
        self._playing = enabled
        if not enabled:
            self._wait_keys.update(self._held)
            self._wait_axes.update(
                code for code, value in self._axis_values.items() if not self._centered(code, value)
            )
            self._release_gameplay()

    def event(self, kind: int, code: int, value: int) -> None:
        if kind == _EV_KEY and code == _BTN_MODE:
            if value == 1 and not self._guide_down:
                self._menu()
            self._guide_down = value != 0
            return
        self._navigation_event(kind, code, value)
        if kind == _EV_KEY:
            if not self._playing or code in self._wait_keys:
                if value:
                    self._wait_keys.add(code)
                else:
                    self._wait_keys.discard(code)
                return
            if value:
                self._held.add(code)
            else:
                self._held.discard(code)
        elif kind == _EV_ABS:
            if code not in self._axes:
                return
            if not self._playing or code in self._wait_axes:
                if self._centered(code, value):
                    self._wait_axes.discard(code)
                else:
                    self._wait_axes.add(code)
                return
            if value == self._resting(code):
                self._axis_values.pop(code, None)
            else:
                self._axis_values[code] = value
        elif not self._playing or kind != _EV_SYN or code != _SYN_REPORT:
            return
        self._write(kind, code, value)

    def reset(self) -> None:
        self._release_gameplay()
        self._wait_keys.clear()
        self._wait_axes.clear()
        self._guide_down = False
        self._menu_down.clear()
        self._menu_hats.clear()
        self._menu_frame.clear()

    def _resting(self, code: int) -> int:
        return _axis_rest(code, *self._axes[code])

    def _centered(self, code: int, value: int) -> bool:
        low, high = self._axes[code]
        return abs(value - self._resting(code)) <= (high - low) // 20

    def _release_gameplay(self) -> None:
        for code in self._held:
            self._write(_EV_KEY, code, 0)
        for code in self._axis_values:
            self._write(_EV_ABS, code, self._resting(code))
        self._write(_EV_SYN, _SYN_REPORT, 0)
        self._held.clear()
        self._axis_values.clear()


def _drain(lib: c.CDLL, source: c.c_void_p, forwarder: _Forwarder, stop: threading.Event) -> None:
    event = _Event()
    syncing = False
    while not stop.is_set():
        result = lib.libevdev_next_event(
            source, _READ_SYNC if syncing else _READ_NORMAL, c.byref(event)
        )
        if result == -errno.EAGAIN:
            if not syncing:
                return
            syncing = False
            forwarder.prime_source(lib, source)
            continue
        _checked(result)
        if not syncing and result == _STATUS_SYNC:
            # libevdev is rebuilding physical state after SYN_DROPPED.
            # Release the virtual controls and consume the delta only in libevdev.
            forwarder.reset()
            syncing = True
        if not syncing:
            forwarder.event(event.type, event.code, event.value)


class ControllerRelay:
    """Own a cloned gamepad for the lifetime of a single supervised client."""

    def __init__(
        self, source: Callable[[], tuple[Path, int] | None], request_menu: Callable[[], bool]
    ) -> None:
        self._find_source = source
        self._request_menu = request_menu
        self._stop = threading.Event()
        self._shortcut = threading.Event()
        self._ready = threading.Event()
        self._route_lock = threading.Lock()
        self._gameplay = True
        self._menu_until = 0.0
        self._menu_token: str | None = None
        self._menu_events: deque[tuple[float, str]] = deque(maxlen=_MENU_QUEUE_SIZE)
        self._forwarder: _Forwarder | None = None
        self.path: Path | None = None
        self.state = "unavailable"
        self.guide_supported = False
        self.source_changed = False
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._menu_worker = threading.Thread(target=self._open_menu, daemon=True)

    def start(self) -> Path | None:
        self._menu_worker.start()
        self._worker.start()
        self._ready.wait(2)
        with self._route_lock:
            return self.path if self.state in {"available", "disconnected"} else None

    def close(self) -> None:
        self._stop.set()
        self._shortcut.set()
        if self._worker.ident is not None:
            self._worker.join(timeout=2)

    def set_gameplay(self, enabled: bool) -> None:
        with self._route_lock:
            self._gameplay = enabled
            self._sync_route()

    def set_menu_until(self, deadline: float, *, navigation_token: str | None = None) -> None:
        with self._route_lock:
            if self._menu_token != navigation_token or time.monotonic() >= self._menu_until:
                self._menu_events.clear()
                if self._forwarder is not None:
                    self._forwarder.set_menu_navigation(False)
            self._menu_token = navigation_token
            self._menu_until = deadline
            self._sync_route()

    def read_menu(self, token: str) -> tuple[str, ...]:
        with self._route_lock:
            now = time.monotonic()
            if self._menu_token != token or now >= self._menu_until or self.state != "available":
                return ()
            commands = tuple(
                command
                for timestamp, command in self._menu_events
                if now - timestamp <= _MENU_INPUT_AGE
            )
            self._menu_events.clear()
            return commands

    def _navigate(self, action: str) -> None:
        self._menu_events.append((time.monotonic(), action))

    def _sync_route(self) -> None:
        if self._forwarder is not None:
            try:
                captured = time.monotonic() < self._menu_until
                self._forwarder.set_gameplay(self._gameplay and not captured)
                self._forwarder.set_menu_navigation(captured and self._menu_token is not None)
            except OSError:
                self.state = "unavailable"
                self._stop.set()

    def _open_menu(self) -> None:
        while not self._stop.is_set():
            self._shortcut.wait()
            self._shortcut.clear()
            if not self._stop.is_set():
                self._request_menu()

    def _run(self) -> None:
        try:
            initial = self._find_source()
            if initial is None:
                self.source_changed = True
                return
            self._serve(_load(), initial)
        except OSError as exc:
            self.source_changed = self.path is None and exc.errno in (errno.ENOENT, errno.ENODEV)
            self.state = "unavailable"
        except AttributeError:
            self.state = "unavailable"
        finally:
            self._ready.set()

    def _serve(self, lib: c.CDLL, initial: tuple[Path, int]) -> None:
        virtual = c.c_void_p()
        try:
            with _source(lib, *initial, selected_source=self._find_source) as (
                fd,
                source,
            ):
                axes = _axes(lib, source)
                keys = _keys(lib, source)
                self._create_virtual(lib, source, virtual, axes)
                _checked(lib.libevdev_grab(source, _GRAB))

                def write(kind: int, code: int, value: int) -> None:
                    _checked(lib.libevdev_uinput_write_event(virtual, kind, code, value))

                forwarder = _Forwarder(write, self._shortcut.set, axes, self._navigate)
                forwarder.neutralize_initial_axes()
                path = self._ready_node(lib, virtual)
                if path is None:
                    return
                with self._route_lock:
                    self._forwarder = forwarder
                    forwarder.prime_source(lib, source)
                    self._sync_route()
                    if self._stop.is_set():
                        return
                    self.path = path
                    self.guide_supported = _BTN_MODE in keys
                    self.state = "available"
                    self._ready.set()
                self._relay_source(lib, fd, source, forwarder)
            while not self._stop.wait(0.4):
                attached = self._find_source()
                if attached is None:
                    continue
                with ExitStack() as attachment:
                    try:
                        fd, source = attachment.enter_context(
                            _source(lib, *attached, selected_source=self._find_source)
                        )
                        if _axes(lib, source) != axes or _keys(lib, source) != keys:
                            continue
                        _checked(lib.libevdev_grab(source, _GRAB))
                    except OSError as exc:
                        if exc.errno in (
                            errno.ENOENT,
                            errno.ENODEV,
                            errno.EBUSY,
                            errno.EACCES,
                            errno.EIO,
                        ):
                            continue
                        raise
                    with self._route_lock:
                        if self._stop.is_set():
                            return
                        forwarder.prime_source(lib, source)
                        self.state = "available"
                    self._relay_source(lib, fd, source, forwarder)
        finally:
            with self._route_lock:
                self._forwarder = None
                self.path = None
                self.state = "unavailable"
                if virtual:
                    lib.libevdev_uinput_destroy(virtual)

    @staticmethod
    def _create_virtual(
        lib: c.CDLL, source: c.c_void_p, virtual: c.c_void_p, axes: dict[int, tuple[int, int]]
    ) -> None:
        # Clone the hardware identity for SDL, without advertising FF uploads we don't serve.
        name = lib.libevdev_get_name(source) or b"Gamepad"
        lib.libevdev_set_name(source, (VIRTUAL_NAME.encode() + name)[:127])
        lib.libevdev_disable_event_type(source, 0x15)  # EV_FF
        lib.libevdev_disable_event_type(source, 0x17)  # EV_FF_STATUS
        originals = {}
        try:
            for code, (low, high) in axes.items():
                info = lib.libevdev_get_abs_info(source, code).contents
                originals[code] = _AbsInfo.from_buffer_copy(info)
                neutral = _AbsInfo.from_buffer_copy(info)
                neutral.value = _axis_rest(code, low, high)
                lib.libevdev_set_abs_info(source, code, c.byref(neutral))
            _checked(
                lib.libevdev_uinput_create_from_device(source, _UINPUT_MANAGED, c.byref(virtual))
            )
        finally:
            for code, info in originals.items():
                lib.libevdev_set_abs_info(source, code, c.byref(info))

    def _ready_node(self, lib: c.CDLL, virtual: c.c_void_p) -> Path | None:
        raw = lib.libevdev_uinput_get_devnode(virtual)
        if raw is None or re.fullmatch(rb"/dev/input/event[0-9]+", raw) is None:
            return None
        path = Path(os.fsdecode(raw))
        deadline = time.monotonic() + 1
        while not self._stop.is_set() and time.monotonic() < deadline:
            try:
                number = path.stat().st_rdev
                udev = Path(f"/run/udev/data/c{os.major(number)}:{os.minor(number)}")
                if udev.is_file() and os.access(path, os.R_OK):
                    return path
            except OSError:
                pass
            self._stop.wait(0.04)
        return None

    def _relay_source(
        self, lib: c.CDLL, fd: int, source: c.c_void_p, forwarder: _Forwarder
    ) -> None:
        poll = select.poll()
        poll.register(fd, select.POLLIN)
        try:
            while not self._stop.is_set():
                events = poll.poll(100)
                with self._route_lock:
                    self._sync_route()
                    for _, signals in events:
                        if signals & (select.POLLHUP | select.POLLERR | select.POLLNVAL):
                            return
                        _drain(lib, source, forwarder, self._stop)
        except OSError as exc:
            if exc.errno not in (errno.ENODEV, errno.EIO):
                raise
        finally:
            with self._route_lock:
                if self.state != "unavailable":
                    self.state = "disconnected"
                self._menu_events.clear()
                forwarder.reset()
