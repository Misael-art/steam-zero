# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in kernel round trip: a virtual gamepad drives the Launcher keyboard.

Only the probe gamepad is discovered, so real controllers are never opened. The
navigation keyboard is grabbed before any key is written, so no key reaches the
desktop.
"""

import fcntl
import os
import struct
import time
from pathlib import Path

import pytest

from steamzero.adapters import gamepad_navigation as nav

PROBE_NAME = "Probe Navigation Gamepad"
EVIOCGRAB = nav._ioc(1, ord("E"), 0x90, 4)
UI_SET_ABSBIT = nav._ioc(1, ord("U"), 103, 4)
UI_ABS_SETUP = nav._ioc(1, ord("U"), 4, 28)


UI_SET_PHYS = nav._ioc(1, ord("U"), 108, 8)


def _create_probe_pad(phys: str = "") -> int:
    fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    if phys:
        # Identical virtual pads differ only by their physical location.
        fcntl.ioctl(fd, UI_SET_PHYS, phys.encode() + b"\0")
    fcntl.ioctl(fd, nav.UI_SET_EVBIT, nav.EV_KEY)
    fcntl.ioctl(fd, nav.UI_SET_EVBIT, nav.EV_ABS)
    for key in (nav.BTN_SOUTH, nav.BTN_EAST, nav.BTN_NORTH, nav.BTN_START, nav.BTN_SELECT):
        fcntl.ioctl(fd, nav.UI_SET_KEYBIT, key)
    for code in (nav.ABS_X, nav.ABS_Y):
        fcntl.ioctl(fd, UI_SET_ABSBIT, code)
        fcntl.ioctl(fd, UI_ABS_SETUP, struct.pack("HH6i", code, 0, 0, -32768, 32767, 16, 128, 0))
    for code in (nav.ABS_HAT0X, nav.ABS_HAT0Y):
        fcntl.ioctl(fd, UI_SET_ABSBIT, code)
        fcntl.ioctl(fd, UI_ABS_SETUP, struct.pack("HH6i", code, 0, 0, -1, 1, 0, 0, 0))
    setup = struct.pack("4H80sI", 0x03, 0x1234, 0x5678, 1, PROBE_NAME.encode(), 0)
    fcntl.ioctl(fd, nav.UI_DEV_SETUP, setup)
    fcntl.ioctl(fd, nav.UI_DEV_CREATE)
    return fd


def _write(fd: int, kind: int, code: int, value: int) -> None:
    os.write(fd, nav._EVENT.pack(0, 0, kind, code, value))
    os.write(fd, nav._EVENT.pack(0, 0, nav.EV_SYN, nav.SYN_REPORT, 0))


def _node_named(name: str, timeout: float = 5.0) -> Path:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for entry in Path("/sys/class/input").glob("event[0-9]*"):
            if nav._read(entry / "device" / "name") == name:
                node = Path("/dev/input") / entry.name
                if os.access(node, os.R_OK):
                    return node
        time.sleep(0.05)
    raise AssertionError(f"{name} não apareceu em /dev/input")


@pytest.mark.skipif(os.getenv("SZ_UINPUT_PROBE") != "1", reason="Requires /dev/uinput access")
def test_virtual_gamepad_moves_and_confirms_through_the_launcher_keyboard() -> None:
    pad = _create_probe_pad()
    keyboard_fd = None
    navigator = None
    try:
        _node_named(PROBE_NAME)

        def probe_only():
            pads, _steam = nav.discover_gamepads()
            return [item for item in pads if item.name == PROBE_NAME], False

        navigator = nav.GamepadNavigator(discover=probe_only, steam_running=lambda: False)
        navigator.heartbeat(True)
        navigator.step(timeout=0)
        assert navigator.status()["state"] == "active"
        keyboard_node = _node_named(nav.KEYBOARD_NAME)
        keyboard_fd = os.open(keyboard_node, os.O_RDONLY | os.O_NONBLOCK)
        # Grab before any key: nothing reaches the compositor or another window.
        fcntl.ioctl(keyboard_fd, EVIOCGRAB, 1)

        _write(pad, nav.EV_ABS, nav.ABS_HAT0Y, 1)
        _write(pad, nav.EV_ABS, nav.ABS_HAT0Y, 0)
        _write(pad, nav.EV_ABS, nav.ABS_X, 30000)
        _write(pad, nav.EV_ABS, nav.ABS_X, 0)
        _write(pad, nav.EV_KEY, nav.BTN_SOUTH, 1)
        _write(pad, nav.EV_KEY, nav.BTN_SOUTH, 0)
        _write(pad, nav.EV_KEY, nav.BTN_EAST, 1)
        _write(pad, nav.EV_KEY, nav.BTN_EAST, 0)
        keys: list[tuple[int, int]] = []
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and len(keys) < 8:
            navigator.heartbeat(True)
            navigator.step(timeout=0.05)
            try:
                data = os.read(keyboard_fd, nav._EVENT.size * 64)
            except BlockingIOError:
                continue
            for offset in range(0, len(data), nav._EVENT.size):
                _s, _u, kind, code, value = nav._EVENT.unpack_from(data, offset)
                if kind == nav.EV_KEY:
                    keys.append((code, value))
        print(f"keys={keys}")
        assert keys == [
            (nav.KEY_DOWN, 1),
            (nav.KEY_DOWN, 0),
            (nav.KEY_RIGHT, 1),
            (nav.KEY_RIGHT, 0),
            (nav.KEY_ENTER, 1),
            (nav.KEY_ENTER, 0),
            (nav.KEY_ESC, 1),
            (nav.KEY_ESC, 0),
        ]
        assert navigator.status()["lastControllerName"] == PROBE_NAME

        # Leaving the front closes the gamepads and removes the keyboard.
        navigator.heartbeat(False)
        navigator.step(timeout=0)
        assert navigator.status() | {"reason": ""} == {
            "state": "idle",
            "reason": "",
            "lastControllerId": navigator.status()["lastControllerId"],
            "lastControllerName": PROBE_NAME,
            "devices": 0,
        }
    finally:
        if keyboard_fd is not None:
            os.close(keyboard_fd)
        if navigator is not None:
            navigator.close()
        fcntl.ioctl(pad, nav.UI_DEV_DESTROY)
        os.close(pad)


@pytest.mark.skipif(os.getenv("SZ_UINPUT_PROBE") != "1", reason="Requires /dev/uinput access")
def test_virtual_controller_is_noticed_and_its_start_invites_a_second_player() -> None:
    from steamzero.adapters.player_join import JoinWatcher
    from steamzero.adapters.split_play import SplitCoordinator

    shown: list[object] = []
    joined: list[str] = []

    class Backend:
        def limit(self) -> int:
            return 2

        def players(self) -> list[str | None]:
            return ["host-not-a-probe"]

        def join(self, device: str) -> None:
            joined.append(device)

        def leave(self, device: str) -> None:
            pass

    coordinator = SplitCoordinator(show=shown.append, run=lambda task: task())
    coordinator.attach(Backend())

    def probe_only():
        pads, _steam = nav.discover_gamepads()
        return [item for item in pads if item.name == PROBE_NAME], False

    watcher = JoinWatcher(coordinator.event, discover=probe_only)
    watcher.set_active(True)
    watcher.step(timeout=0)  # the first scan learns the controllers already present
    pad = _create_probe_pad()
    try:
        _node_named(PROBE_NAME)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not (shown and shown[-1]):
            time.sleep(0.2)
            watcher._last_scan = float("-inf")
            watcher.step(timeout=0)
        assert shown[-1] and shown[-1]["kind"] == "invite"
        for _press in range(2):
            _write(pad, nav.EV_KEY, nav.BTN_START, 1)
            _write(pad, nav.EV_KEY, nav.BTN_START, 0)
            end = time.monotonic() + 2
            count = len(shown)
            while time.monotonic() < end and len(shown) == count:
                watcher.step(timeout=0.05)
        print(f"notices={[item and item['text'] for item in shown]}")
        assert len(joined) == 1
        assert shown[-1]["text"] == "Jogador 2 entrou!"
    finally:
        watcher.close()
        fcntl.ioctl(pad, nav.UI_DEV_DESTROY)
        os.close(pad)
