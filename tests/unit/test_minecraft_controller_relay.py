# SPDX-License-Identifier: GPL-3.0-or-later
"""The in-game Guide shortcut never becomes input for the gamepad clone."""

import errno
import stat
from contextlib import contextmanager
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest

from steamzero.adapters import minecraft_controller_relay as controller_relay
from steamzero.adapters.minecraft_controller_relay import ControllerRelay, _Forwarder


@pytest.mark.parametrize(("selected", "inode"), [(False, 21), (True, 22), (True, 21)])
def test_gamepad_open_checks_selection_and_recycled_evdev_inode(
    monkeypatch: pytest.MonkeyPatch, selected: bool, inode: int
) -> None:
    path = Path("/dev/input/event42")
    identity = SimpleNamespace(st_mode=stat.S_IFCHR, st_rdev=42, st_dev=3, st_ino=21)
    current = SimpleNamespace(st_mode=stat.S_IFCHR, st_rdev=42, st_dev=3, st_ino=inode)
    closed = []
    lib = SimpleNamespace(libevdev_new_from_fd=lambda *_: 0)

    def selected_source() -> tuple[Path, int] | None:
        return (path, 42) if selected else None

    with monkeypatch.context() as patch:
        patch.setattr(controller_relay.os, "open", lambda *_: 16)
        patch.setattr(controller_relay.os, "fstat", lambda _: identity)
        patch.setattr(controller_relay.os, "close", closed.append)
        patch.setattr(Path, "lstat", lambda _: current)
        if selected and inode == 21:
            with controller_relay._source(lib, path, 42, selected_source=selected_source) as (
                fd,
                _,
            ):
                assert fd == 16
        else:
            with (
                pytest.raises(OSError) as failure,
                controller_relay._source(lib, path, 42, selected_source=selected_source),
            ):
                pytest.fail("o descritor trocado chegou ao relay")
            assert failure.value.errno == errno.ENODEV
    assert closed == [16]


def test_guide_is_consumed_and_only_a_fresh_press_opens_the_menu() -> None:
    output = []
    menu = []
    relay = _Forwarder(lambda *event: output.append(event), lambda: menu.append(True), {})
    for value in (1, 2, 1, 0, 1, 0):
        relay.event(1, 316, value)
    relay.event(1, 304, 1)
    relay.event(0, 0, 0)
    relay.event(1, 304, 0)
    relay.event(0, 0, 0)
    assert menu == [True, True]
    assert output == [(1, 304, 1), (0, 0, 0), (1, 304, 0), (0, 0, 0)]


@pytest.mark.parametrize("with_guide", [False, True])
@pytest.mark.parametrize("virtual_failure", [None, "startup", "reconnect"])
def test_relay_reattaches_to_the_same_virtual_gamepad_with_or_without_guide(
    monkeypatch: pytest.MonkeyPatch, with_guide: bool, virtual_failure: str | None
) -> None:
    initial = (Path("/dev/input/event11"), 11)
    initializing = (Path("/dev/input/event20"), 20)
    incompatible = (Path("/dev/input/event21"), 21)
    restored = (Path("/dev/input/event27"), 27)
    virtual_node = Path("/dev/input/event99")
    candidates = iter((None, initializing, incompatible, restored, restored))
    relay = ControllerRelay(lambda: next(candidates), lambda: True)
    cloned: list[int] = []
    grabbed: list[int] = []
    attached: list[int] = []
    destroyed: list[int] = []
    delivered: list[tuple[int, int, int]] = []
    keys = {304, 316} if with_guide else {304}
    axis = controller_relay._AbsInfo(value=21000, minimum=-32768, maximum=32767)
    simulated_position = axis.value
    observed_values: list[int] = []
    failed_grabs: list[int] = []
    opened: list[int] = []

    @contextmanager
    def source(_lib, _path, number, **_kwargs):
        opened.append(number)
        if number == initializing[1]:
            assert relay.state == "disconnected" and relay.path == virtual_node
            raise OSError(errno.EIO, "gamepad initializing")
        yield number, number

    def grab(device, _mode):
        if device == restored[1] and not failed_grabs:
            assert relay.state == "disconnected" and relay.path == virtual_node
            failed_grabs.append(device)
            return -errno.EIO
        grabbed.append(device)
        return 0

    def clone(device, _mode, pointer):
        assert axis.value == 0
        cloned.append(device)
        pointer._obj.value = 99
        return 0

    def set_axis(device, code, info):
        assert device == initial[1] and code == 0
        axis.value = info._obj.value
        observed_values.append(axis.value)

    def write(_device, *event):
        nonlocal simulated_position
        if virtual_failure == "startup" or (
            virtual_failure == "reconnect" and restored[1] in attached
        ):
            return -errno.EIO
        if event[:2] == (3, 0):
            simulated_position = event[2]
        delivered.append(event)
        return 0

    def ready(*_args):
        assert simulated_position == 0
        assert axis.value == 21000
        assert delivered == [(3, 0, 0), (0, 0, 0)]
        return virtual_node

    def drive(_lib, fd, device, forwarder):
        attached.append(fd)
        assert relay.state == "available" and relay.path == virtual_node
        assert relay.guide_supported is with_guide
        if device == restored[1]:
            assert set(delivered[-3:-1]) == {(1, 304, 0), (3, 0, 0)}
            assert delivered[-1] == (0, 0, 0)
            before = len(delivered)
            forwarder.event(1, 304, 1)
            forwarder.event(1, 304, 0)
            assert len(delivered) == before
            relay._stop.set()
        if device == initial[1]:
            forwarder.event(3, 0, axis.value)
            assert simulated_position == 0
            forwarder.event(3, 0, 0)
            forwarder.event(3, 0, 12000)
            assert simulated_position == 12000
        forwarder.event(1, 304, 1)
        forwarder.event(0, 0, 0)
        forwarder.reset()
        relay.state = "disconnected"

    lib = SimpleNamespace(
        libevdev_get_abs_info=lambda _device, code: (
            SimpleNamespace(contents=axis) if code == 0 else None
        ),
        libevdev_has_event_code=lambda device, _, code: (
            code in ({305, *keys} if device == incompatible[1] else keys)
        ),
        libevdev_get_event_value=lambda device, kind, code: (
            axis.value
            if (device, kind, code) == (initial[1], 3, 0)
            else int((device, kind, code) == (restored[1], 1, 304))
        ),
        libevdev_get_name=lambda _: b"Controller",
        libevdev_set_abs_info=set_axis,
        libevdev_set_name=lambda *_: None,
        libevdev_disable_event_type=lambda *_: 0,
        libevdev_uinput_create_from_device=clone,
        libevdev_uinput_write_event=write,
        libevdev_uinput_destroy=lambda device: destroyed.append(device.value),
        libevdev_grab=grab,
    )
    monkeypatch.setattr(controller_relay, "_source", source)
    monkeypatch.setattr(relay, "_ready_node", ready)
    monkeypatch.setattr(relay, "_relay_source", drive)
    if virtual_failure is None:
        relay._serve(lib, initial)
    else:
        with pytest.raises(OSError) as error:
            relay._serve(lib, initial)
        assert error.value.errno == errno.EIO
    assert cloned == [initial[1]] and destroyed == [99]
    assert observed_values == [0, 21000]
    assert relay.path is None and relay.state == "unavailable"
    if virtual_failure != "startup":
        assert opened == [initial[1], initializing[1], incompatible[1], restored[1], restored[1]]
        assert failed_grabs == [restored[1]]
        assert grabbed == attached == [initial[1], restored[1]]
        assert delivered.count((1, 304, 1)) == (2 if virtual_failure is None else 1)
    else:
        assert grabbed == [initial[1]] and not attached and not delivered


def test_hot_unplug_releases_buttons_and_neutralizes_sticks_and_triggers() -> None:
    output = []
    relay = _Forwarder(
        lambda *event: output.append(event),
        lambda: None,
        {0: (-32768, 32767), 2: (0, 255), 16: (-1, 1)},
    )
    relay.event(1, 304, 1)
    relay.event(3, 0, 20000)
    relay.event(3, 2, 255)
    relay.event(3, 16, -1)
    output.clear()

    relay.reset()
    assert set(output[:-1]) == {(1, 304, 0), (3, 0, 0), (3, 2, 0), (3, 16, 0)}
    assert output[-1] == (0, 0, 0)
    output.clear()
    relay.reset()
    assert output == [(0, 0, 0)]


def test_hotplug_ignores_buttons_and_analog_positions_already_held_at_grab() -> None:
    output = []
    commands = []
    menu = []
    axes = {0: (-32768, 32767), 16: (-1, 1)}
    relay = _Forwarder(
        lambda *event: output.append(event), lambda: menu.append(True), axes, commands.append
    )
    state = {(1, 304): 1, (1, 316): 1, (3, 0): 21000, (3, 16): 1}
    lib = SimpleNamespace(libevdev_get_event_value=lambda _, kind, code: state.get((kind, code), 0))
    relay.prime_source(lib, object())
    relay.set_gameplay(False)
    relay.set_menu_navigation(True)
    output.clear()
    for (kind, code), value in state.items():
        relay.event(kind, code, value)
    relay.event(0, 0, 0)
    assert output == [] and commands == [] and menu == []

    relay.set_menu_navigation(False)
    relay.set_gameplay(True)
    for kind, code in state:
        relay.event(kind, code, 0)
    assert output == []
    relay.event(1, 316, 1)
    relay.event(1, 304, 1)
    relay.event(3, 0, 21000)
    relay.event(3, 16, 1)
    relay.event(0, 0, 0)
    assert menu == [True] and commands == []
    assert output == [(1, 304, 1), (3, 0, 21000), (3, 16, 1), (0, 0, 0)]


@pytest.mark.parametrize("menu_open", [False, True])
def test_evdev_resync_releases_controls_and_waits_for_fresh_gestures(menu_open: bool) -> None:
    output = []
    guide = []
    commands = []
    relay = _Forwarder(
        lambda *event: output.append(event),
        lambda: guide.append(True),
        {0: (-32768, 32767), 16: (-1, 1)},
        commands.append,
    )
    relay.set_gameplay(not menu_open)
    relay.set_menu_navigation(menu_open)
    relay.event(1, 304, 1)
    relay.event(3, 0, 12000)
    output.clear()

    # A remains held and is absent from the delta. B, Guide and the hat
    # change while events are missing. The new gestures follow a release.
    state = {(1, 304): 1, (1, 305): 1, (1, 316): 1, (3, 0): 24000, (3, 16): 1}
    events = [
        (2, 1, (0, 3, 0)),
        *((1, 1, (kind, code, value)) for (kind, code), value in state.items() if code != 304),
        (1, -errno.EAGAIN, None),
        (2, -errno.EAGAIN, None),
    ]
    pending = iter(events)

    def next_event(_source, flags, target):
        expected_flags, status, event = next(pending)
        assert flags == expected_flags
        if event is not None:
            target._obj.type, target._obj.code, target._obj.value = event
        return status

    lib = SimpleNamespace(
        libevdev_next_event=next_event,
        libevdev_get_event_value=lambda _, kind, code: state.get((kind, code), 0),
    )
    controller_relay._drain(lib, object(), relay, Event())
    if menu_open:
        assert output == [(0, 0, 0)]
    else:
        assert {(1, 304, 0), (3, 0, 0)} == set(output[:-1])
        assert output[-1] == (0, 0, 0)
    assert guide == [] and commands == []

    output.clear()
    for (kind, code), value in state.items():
        relay.event(kind, code, value)
    assert output == [] and guide == [] and commands == []
    for kind, code in state:
        relay.event(kind, code, 0)
    relay.event(1, 304, 1)
    relay.event(1, 316, 1)
    relay.event(3, 0, 18000)
    relay.event(3, 16, 1)
    relay.event(0, 0, 0)
    assert guide == [True]
    if menu_open:
        assert commands == ["accept", "right"]
        assert output == []
    else:
        assert commands == []
        assert output == [(1, 304, 1), (3, 0, 18000), (3, 16, 1), (0, 0, 0)]


def test_menu_neutralizes_gameplay_and_held_inputs_require_a_fresh_gesture() -> None:
    output = []
    menu = []
    relay = _Forwarder(
        lambda *event: output.append(event), lambda: menu.append(True), {0: (-32768, 32767)}
    )
    relay.event(1, 304, 1)
    relay.event(3, 0, 18000)
    output.clear()

    relay.set_gameplay(False)
    assert set(output[:-1]) == {(1, 304, 0), (3, 0, 0)}
    assert output[-1] == (0, 0, 0)
    output.clear()
    relay.event(1, 305, 1)
    relay.event(1, 316, 1)
    relay.event(0, 0, 0)
    assert output == [] and menu == [True]

    relay.set_gameplay(True)
    relay.event(1, 304, 2)
    relay.event(3, 0, 19000)
    relay.event(1, 305, 0)
    relay.event(1, 304, 0)
    relay.event(3, 0, 10)
    assert output == []

    relay.event(1, 305, 1)
    relay.event(3, 0, 15000)
    relay.event(0, 0, 0)
    assert output == [(1, 305, 1), (3, 0, 15000), (0, 0, 0)]


def test_menu_routes_new_dpad_and_ab_presses_without_gameplay_or_replay() -> None:
    output = []
    commands = []
    relay = _Forwarder(
        lambda *event: output.append(event),
        lambda: None,
        {16: (-1, 1), 17: (-1, 1)},
        commands.append,
    )
    relay.event(1, 304, 1)
    relay.set_gameplay(False)
    relay.set_menu_navigation(True)
    output.clear()
    relay.event(1, 304, 2)
    relay.event(0, 0, 0)
    assert commands == []

    relay.event(1, 304, 0)
    relay.event(1, 305, 0)
    relay.event(1, 547, 1)
    relay.event(3, 16, 1)
    relay.event(0, 0, 0)
    relay.event(3, 16, 1)
    relay.event(0, 0, 0)
    relay.event(1, 304, 1)
    relay.event(1, 305, 1)
    relay.event(3, 17, -1)
    relay.event(0, 0, 0)
    assert commands == ["right", "accept", "back", "up"]
    assert output == []

    relay.event(1, 545, 1)
    relay.set_menu_navigation(False)
    relay.set_gameplay(True)
    relay.event(0, 0, 0)
    assert commands[-1] == "up"


@pytest.mark.parametrize("before, opposite, command", [(1, -1, "left"), (-1, 1, "right")])
def test_reconnected_dpad_must_center_before_moving_the_menu(
    before: int, opposite: int, command: str
) -> None:
    output = []
    commands = []
    relay = _Forwarder(
        lambda *event: output.append(event), lambda: None, {16: (-1, 1)}, commands.append
    )
    relay.set_gameplay(False)
    relay.set_menu_navigation(True)
    output.clear()
    lib = SimpleNamespace(
        libevdev_get_event_value=lambda _source, kind, code: (
            before if (kind, code) == (3, 16) else 0
        )
    )
    relay.prime_source(lib, object())

    relay.event(3, 16, opposite)
    relay.event(0, 0, 0)
    assert commands == []

    relay.event(3, 16, 0)
    relay.event(0, 0, 0)
    relay.event(3, 16, opposite)
    relay.event(0, 0, 0)
    assert commands == [command]
    assert output == []
