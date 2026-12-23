# SPDX-License-Identifier: GPL-3.0-or-later
"""Gamepad navigation translates positional buttons and stays out of the way."""

import os
import struct
from pathlib import Path

import pytest

from steamzero.adapters import gamepad_navigation as nav
from steamzero.adapters.controller_board import detect_controllers


def _tap(key: int) -> list[tuple[int, int]]:
    return [(key, 1), (key, 0)]


def test_buttons_mirror_press_and_release_in_positional_layout() -> None:
    translator = nav.NavigationTranslator()
    translator.attach("pad", {})
    assert translator.event("pad", nav.EV_KEY, nav.BTN_SOUTH, 1, 0) == [(nav.KEY_ENTER, 1)]
    # Autorepeat of the same button does not press twice.
    assert translator.event("pad", nav.EV_KEY, nav.BTN_SOUTH, 2, 0) == []
    assert translator.event("pad", nav.EV_KEY, nav.BTN_SOUTH, 0, 0) == [(nav.KEY_ENTER, 0)]
    assert translator.event("pad", nav.EV_KEY, nav.BTN_EAST, 1, 0) == [(nav.KEY_ESC, 1)]
    assert translator.event("pad", nav.EV_KEY, nav.BTN_NORTH, 1, 0) == [(nav.KEY_F, 1)]
    assert translator.event("pad", nav.EV_KEY, nav.BTN_START, 1, 0) == [(nav.KEY_COMPOSE, 1)]
    assert translator.event("pad", nav.EV_KEY, nav.BTN_SELECT, 1, 0) == [(nav.KEY_F2, 1)]
    # Unknown devices and unmapped buttons are ignored.
    assert translator.event("other", nav.EV_KEY, nav.BTN_SOUTH, 1, 0) == []
    assert translator.event("pad", nav.EV_KEY, nav.BTN_WEST, 1, 0) == []
    released = sorted(translator.detach("pad"))
    assert released == sorted(
        [(nav.KEY_ESC, 0), (nav.KEY_F, 0), (nav.KEY_COMPOSE, 0), (nav.KEY_F2, 0)]
    )


def test_dpad_hat_and_stick_move_with_hold_to_repeat() -> None:
    translator = nav.NavigationTranslator(repeat_delay=0.3, repeat_interval=0.1)
    translator.attach("pad", {nav.ABS_X: (-32768, 32767), nav.ABS_Y: (0, 255)})
    assert translator.event("pad", nav.EV_KEY, nav.BTN_DPAD_UP, 1, 0.0) == _tap(nav.KEY_UP)
    assert translator.tick(0.29) == []
    assert translator.tick(0.31) == _tap(nav.KEY_UP)
    assert translator.tick(0.35) == []
    assert translator.tick(0.42) == _tap(nav.KEY_UP)
    assert translator.event("pad", nav.EV_KEY, nav.BTN_DPAD_UP, 0, 0.5) == []
    assert translator.tick(1.0) == []
    assert translator.event("pad", nav.EV_ABS, nav.ABS_HAT0X, -1, 1.0) == _tap(nav.KEY_LEFT)
    assert translator.event("pad", nav.EV_ABS, nav.ABS_HAT0X, 0, 1.1) == []
    # A small stick drift stays inside the dead zone.
    assert translator.event("pad", nav.EV_ABS, nav.ABS_X, 12000, 1.2) == []
    assert translator.event("pad", nav.EV_ABS, nav.ABS_X, 30000, 1.3) == _tap(nav.KEY_RIGHT)
    # Moving the same stick to another direction switches without a release key.
    assert translator.event("pad", nav.EV_ABS, nav.ABS_X, 0, 1.4) == []
    assert translator.event("pad", nav.EV_ABS, nav.ABS_Y, 250, 1.5) == _tap(nav.KEY_DOWN)
    assert translator.release_all() == []
    assert translator.tick(9.0) == []


def _sys_device(root: Path, node: str, name: str, vid: int, pid: int, keys: str, uniq: str) -> None:
    device = root / node / "device"
    (device / "id").mkdir(parents=True)
    (device / "capabilities").mkdir()
    (device / "name").write_text(name + "\n")
    (device / "id" / "vendor").write_text(f"{vid:04x}\n")
    (device / "id" / "product").write_text(f"{pid:04x}\n")
    (device / "capabilities" / "key").write_text(keys + "\n")
    (device / "uniq").write_text(uniq + "\n")
    (device / "phys").write_text("")


def _gamepad_bitmap() -> str:
    # BTN_SOUTH is bit 0x130 = 304: word 4 of 64-bit longs, bit 48.
    bits = struct.calcsize("l") * 8
    words = [0] * (nav.BTN_SOUTH // bits + 1)
    index, offset = divmod(nav.BTN_SOUTH, bits)
    words[index] = 1 << offset
    return " ".join(f"{word:x}" for word in reversed(words))


def test_discovery_reads_sysfs_only_and_matches_the_controller_board(tmp_path: Path) -> None:
    sys_class = tmp_path / "class"
    pad_keys = _gamepad_bitmap()
    _sys_device(sys_class, "event3", "Xbox Wireless Controller", 0x045E, 0x0B13, pad_keys, "aa:bb")
    _sys_device(sys_class, "event4", "AT Keyboard", 0x0001, 0x0001, "fe", "")
    _sys_device(sys_class, "event5", "Pad Motion Sensors", 0x045E, 0x0B13, pad_keys, "m")
    _sys_device(sys_class, "event6", "SteamZero Minecraft • Pad", 0x045E, 0x0B13, pad_keys, "x")
    _sys_device(sys_class, "event7", nav.KEYBOARD_NAME, 0x5A00, 0x0001, pad_keys, "k")
    pads, steam_input = nav.discover_gamepads(sys_class, Path("/dev/input"))
    assert steam_input is False
    assert [(pad.name, pad.node.name) for pad in pads] == [("Xbox Wireless Controller", "event3")]
    # The same identity is used by the controller board for players and artwork.
    board_ids = {
        row["id"] for row in detect_controllers(sys_class, evdev_gamepads=[sys_class / "event3"])
    }
    assert pads[0].identity in board_ids
    _sys_device(sys_class, "event8", "Steam Virtual Gamepad", 0x28DE, 0x11FF, pad_keys, "")
    assert nav.discover_gamepads(sys_class, Path("/dev/input"))[1] is True


class _Keyboard:
    def __init__(self) -> None:
        self.presses: list[tuple[int, int]] = []
        self.closed = False

    def emit(self, presses) -> None:
        self.presses.extend(presses)

    def close(self) -> None:
        self.closed = True


def test_navigator_runs_only_in_front_without_steam_input_or_a_session() -> None:
    clock = [100.0]
    keyboards: list[_Keyboard] = []
    read_end, write_end = os.pipe()
    os.set_blocking(read_end, False)
    pad = nav.Gamepad("a" * 24, "Pad", Path("/dev/input/event9"), 1, 2)
    steam = [False]
    opened: list[Path] = []

    def open_device(node: Path) -> int:
        opened.append(node)
        return os.dup(read_end)

    navigator = nav.GamepadNavigator(
        discover=lambda: ([pad], False),
        steam_running=lambda: steam[0],
        keyboard_factory=lambda: keyboards.append(_Keyboard()) or keyboards[-1],
        open_device=open_device,
        axis_ranges=lambda _fd: {},
        clock=lambda: clock[0],
    )
    try:
        assert navigator.step(timeout=0) is False
        assert opened == [] and keyboards == []
        navigator.heartbeat(True)
        assert navigator.step(timeout=0) is True
        assert navigator.status()["state"] == "active" and opened == [pad.node]
        os.write(write_end, nav._EVENT.pack(0, 0, nav.EV_KEY, nav.BTN_SOUTH, 1))
        navigator.step(timeout=0.05)
        assert keyboards[0].presses == [(nav.KEY_ENTER, 1)]
        assert navigator.status()["lastControllerId"] == pad.identity
        # A held key is released when the Launcher leaves the front.
        clock[0] += nav.HEARTBEAT_SECONDS + 0.1
        assert navigator.step(timeout=0) is False
        assert keyboards[0].presses[-1] == (nav.KEY_ENTER, 0) and keyboards[0].closed
        assert navigator.status()["devices"] == 0
        navigator.heartbeat(True, blocked=True)
        assert navigator.step(timeout=0) is False
        assert navigator.status()["reason"] == "Uma partida está em andamento."
        steam[0] = True
        navigator.heartbeat(True)
        assert navigator.step(timeout=0) is False
        assert navigator.status()["state"] == "steam-input"
        assert len(keyboards) == 1
    finally:
        navigator.close()
        os.close(read_end)
        os.close(write_end)


def test_missing_uinput_is_reported_without_failing(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse() -> None:
        raise PermissionError(13, "Permission denied")

    navigator = nav.GamepadNavigator(
        discover=lambda: ([nav.Gamepad("b" * 24, "Pad", Path("/x"), 1, 2)], False),
        steam_running=lambda: False,
        keyboard_factory=refuse,
    )
    navigator.heartbeat(True)
    assert navigator.step(timeout=0) is False
    status = navigator.status()
    assert status["state"] == "unavailable" and "Permission denied" in status["reason"]
