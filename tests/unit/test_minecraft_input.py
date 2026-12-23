# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import fcntl
import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from steamzero.adapters import minecraft_input
from steamzero.adapters.minecraft_input import InputChoice, MinecraftInputs, PreparedInput
from steamzero.core import ids
from steamzero.core.errors import SteamZeroError


def _source(root: Path, path: str, value: str) -> None:
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(value, encoding="utf-8")


@pytest.fixture
def inputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MinecraftInputs:
    sys_class, udev, input_dir = (tmp_path / name for name in ("sys", "udev", "input"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("WAYLAND_DISPLAY", "fixture")

    for current, event, sibling in ((0, 10, 40), (1, 11, 41)):
        name = f"js{current}"
        _source(sys_class, f"{name}/device/name", "Gamepad")
        _source(sys_class, f"{name}/device/uniq", f"fixture-pad-{current}")
        _source(sys_class, f"{name}/dev", f"13:{current}")
        (sys_class / name / "device" / f"event{event}").mkdir()
        (sys_class / name / "device" / f"event{sibling}").mkdir()
        _source(sys_class, f"event{event}/dev", f"13:{64 + event}")
        _source(udev, f"c13:{64 + event}", "I:1\nE:ID_INPUT_JOYSTICK=1\n")
        _source(sys_class, f"event{sibling}/dev", f"13:{64 + sibling}")
        _source(udev, f"c13:{64 + sibling}", "E:ID_INPUT_JOYSTICK=1\nE:ID_INPUT_KEYBOARD=1\n")

    _source(sys_class, "event12/dev", "13:76")
    _source(udev, "c13:76", "E:ID_INPUT_MOUSE=1\n")
    _source(sys_class, "event14/dev", "13:78")
    _source(udev, "c13:78", "E:ID_INPUT_TOUCHSCREEN=1\n")

    original = Path.lstat

    def lstat(path: Path) -> os.stat_result:
        if path.parent == input_dir:
            minor = (
                int(path.name.removeprefix("event")) + 64
                if path.name.startswith("event")
                else int(path.name.removeprefix("js"))
            )
            return SimpleNamespace(st_mode=stat.S_IFCHR, st_rdev=os.makedev(13, minor))
        return original(path)

    monkeypatch.setattr(Path, "lstat", lstat)
    return MinecraftInputs(
        sys_class=sys_class,
        udev_data=udev,
        input_dir=input_dir,
        which=lambda path: f"/usr/bin/{path}",
    )


def test_gamepad_mode_binds_only_the_selected_controllers_evdev_nodes(
    inputs: MinecraftInputs, tmp_path: Path
) -> None:
    read = inputs.view()
    first, second = read["gamepads"]
    assert first["name"] == second["name"] == "Gamepad"
    assert first["id"] != second["id"]
    assert read["keyboardDetected"] and read["pointerDetected"] and read["touchDetected"]
    assert "nodes" not in first

    gamepad = inputs.prepare(InputChoice("gamepad", first["id"]), "minecraft-bedrock")
    assert gamepad.device_id == first["id"]
    assert gamepad.wrapper[:2] == ("/usr/bin/flock", "--nonblock")
    assert Path(gamepad.wrapper[2]).name == f"{first['id']}.lock"
    assert "--tmpfs" in gamepad.wrapper
    assert str(tmp_path / "input/event10") in gamepad.wrapper
    assert str(tmp_path / "input/js0") in gamepad.wrapper
    assert str(tmp_path / "input/event11") not in gamepad.wrapper
    assert str(tmp_path / "input/event40") not in gamepad.wrapper
    assert "--device=input" in gamepad.flatpak_flags

    profile_id = ids.new_ulid()
    app_runtime = tmp_path / "app-runtime"
    original = gamepad.profile_wrapper(profile_id)
    isolated = gamepad.profile_wrapper(profile_id, app_runtime=app_runtime)
    assert isolated == (*original[:-1], "--tmpfs", str(app_runtime), "--")
    assert isolated.count("/usr/bin/bwrap") == 1


def test_gamepad_keeps_its_profile_id_without_joydev_and_after_evdev_renumbering(
    inputs: MinecraftInputs, tmp_path: Path
) -> None:
    sys_class, udev = tmp_path / "sys", tmp_path / "udev"
    first, second = (row["id"] for row in inputs.view()["gamepads"])
    device = tmp_path / "first-pad"
    (sys_class / "js0/device").rename(device)
    (sys_class / "js0/device").symlink_to(device, target_is_directory=True)
    (sys_class / "event10/device").symlink_to(device, target_is_directory=True)
    (sys_class / "event11/device").symlink_to(sys_class / "js1/device", target_is_directory=True)
    assert [row["id"] for row in inputs.view()["gamepads"]] == [first, second]

    # Other interfaces can be tagged as joysticks as well as keyboard or touchpad.
    for number, other_class in ((40, "KEYBOARD"), (41, "TOUCHPAD")):
        (sys_class / f"event{number}/device").symlink_to(device, target_is_directory=True)
        _source(udev, f"c13:{64 + number}", f"E:ID_INPUT_JOYSTICK=1\nE:ID_INPUT_{other_class}=1\n")

    (sys_class / "js0").rename(tmp_path / "joydev-absent")
    assert {row["id"] for row in inputs.view()["gamepads"]} == {first, second}
    assert inputs._relay_source(first) == (tmp_path / "input/event10", os.makedev(13, 74))
    controls = inputs.prepare(InputChoice("gamepad", first), "minecraft-bedrock")
    assert str(tmp_path / "input/event10") in controls.wrapper
    assert not any(
        str(tmp_path / f"input/{node}") in controls.wrapper
        for node in ("js0", "event11", "event40", "event41")
    )

    (sys_class / "event10").rename(tmp_path / "before-reconnect")
    assert inputs._relay_source(first) is None
    _source(device, "phys", "usb-other-port/input0")
    _source(sys_class, "event22/dev", "13:86")
    _source(udev, "c13:86", "E:ID_INPUT_JOYSTICK=1\n")
    (sys_class / "event22/device").symlink_to(device, target_is_directory=True)
    assert inputs._relay_source(first) == (tmp_path / "input/event22", os.makedev(13, 86))
    assert inputs._relay_source(second) == (tmp_path / "input/event11", os.makedev(13, 75))


def test_duplicate_hardware_identity_does_not_expose_both_pads_to_one_client(
    inputs: MinecraftInputs, tmp_path: Path
) -> None:
    first = inputs.view()["gamepads"][0]["id"]
    duplicate_serial = tmp_path / "sys/js1/device/uniq"
    duplicate_serial.write_text("fixture-pad-0", encoding="utf-8")

    assert inputs._relay_source(first) is None
    assert not inputs.can_attach_gamepad(first)
    with pytest.raises(SteamZeroError, match="mesma identidade"):
        inputs.prepare(InputChoice("gamepad", first), "minecraft-bedrock")
    fallback = inputs.prepare(InputChoice(), "minecraft-bedrock")
    assert fallback.device_id is None and fallback.mode == "keyboard-mouse"
    assert "--nodevice=input" in fallback.flatpak_flags and not fallback.wrapper

    _source(tmp_path / "udev", "c13:75", "E:ID_INPUT_KEYBOARD=1\n")
    isolated = inputs.prepare(InputChoice("gamepad", first), "minecraft-bedrock")
    assert str(tmp_path / "input/js0") in isolated.wrapper
    assert str(tmp_path / "input/js1") not in isolated.wrapper
    assert str(tmp_path / "input/event11") not in isolated.wrapper

    _source(tmp_path / "udev", "c13:75", "E:ID_INPUT_JOYSTICK=1\n")
    duplicate_serial.write_text("fixture-pad-1", encoding="utf-8")
    assert inputs._relay_source(first) == (tmp_path / "input/event10", os.makedev(13, 74))


def test_local_relay_binds_only_its_virtual_node_and_releases_the_pad(
    inputs: MinecraftInputs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    identifier = inputs.view()["gamepads"][0]["id"]
    choice = InputChoice("gamepad", identifier)
    controls = inputs.prepare(choice, "minecraft-java", mods=frozenset({"controlify"}))
    virtual = tmp_path / "input/event99"
    closed = []

    def relay(source, request_menu):
        assert source() == (tmp_path / "input/event10", os.makedev(13, 74))
        return SimpleNamespace(start=lambda: virtual, close=lambda: closed.append(True))

    monkeypatch.setattr(minecraft_input, "ControllerRelay", relay)
    with inputs.local_gamepad(controls, ids.new_ulid()) as (prepared, route):
        assert route is not None and prepared.wrapper.count(str(virtual)) == 2
        assert str(tmp_path / "input/event10") not in prepared.wrapper
        assert str(tmp_path / "input/js0") not in prepared.wrapper
        with pytest.raises(SteamZeroError, match="está em uso"):
            inputs.prepare(choice, "minecraft-bedrock")
    assert closed == [True]
    assert inputs.prepare(choice, "minecraft-bedrock").wrapper == controls.wrapper


def test_late_gamepad_detection_ignores_other_players_reservations(
    inputs: MinecraftInputs, tmp_path: Path
) -> None:
    first, second = (row["id"] for row in inputs.view()["gamepads"])
    first_lock = minecraft_input._lock_path("minecraft-gamepads", first)
    second_lock = minecraft_input._lock_path("minecraft-gamepads", second)
    assert inputs.can_attach_gamepad(first)
    with minecraft_input._gamepad_reservation(first_lock, create=True):
        assert not inputs.can_attach_gamepad(first)
        assert inputs.can_attach_gamepad(None)
        with minecraft_input._gamepad_reservation(second_lock, create=True):
            assert not inputs.can_attach_gamepad(None)
    (tmp_path / "sys/event10").rename(tmp_path / "missing-evdev-node")
    with minecraft_input._gamepad_reservation(second_lock, create=True):
        assert not inputs.can_attach_gamepad(None)
    (tmp_path / "sys/js0").rename(tmp_path / "sys/unplugged")
    assert not inputs.can_attach_gamepad(first)
    assert inputs.can_attach_gamepad(second)


def test_auto_respects_the_saved_device_and_explicit_gamepad_never_substitutes_another(
    inputs: MinecraftInputs, tmp_path: Path
) -> None:
    first = inputs.view()["gamepads"][0]["id"]
    ready = inputs.prepare(
        InputChoice("auto", first), "minecraft-java", mods=frozenset({"controlify"})
    )
    assert ready.mode == "gamepad"
    (tmp_path / "sys/js0").rename(tmp_path / "sys/offline")
    assert inputs.prepare(InputChoice("auto", first), "minecraft-bedrock").mode == "keyboard-mouse"
    with pytest.raises(SteamZeroError, match="Reconecte o gamepad escolhido"):
        inputs.prepare(InputChoice("gamepad", first), "minecraft-bedrock")
    (tmp_path / "sys/offline").rename(tmp_path / "sys/js0")
    assert inputs.prepare(InputChoice("auto", first), "minecraft-bedrock").device_id == first


def test_local_gamepad_never_falls_back_to_a_recycled_physical_node(
    inputs: MinecraftInputs, tmp_path: Path
) -> None:
    first = inputs.view()["gamepads"][0]["id"]
    controls = inputs.prepare(InputChoice("gamepad", first), "minecraft-bedrock")
    (tmp_path / "sys/js0").rename(tmp_path / "sys/disconnected")
    with (
        pytest.raises(SteamZeroError, match="Reconecte o controle escolhido"),
        inputs.local_gamepad(controls, ids.new_ulid()),
    ):
        pytest.fail("o nó físico antigo não deve ser entregue ao jogo")


def test_local_gamepad_without_virtual_node_never_exposes_physical_input(
    inputs: MinecraftInputs, monkeypatch: pytest.MonkeyPatch
) -> None:
    device_id = inputs.view()["gamepads"][0]["id"]
    controls = inputs.prepare(InputChoice("gamepad", device_id), "minecraft-bedrock")
    controls = controls.with_touch_bridge(("--env=FIXTURE_MOD=1",))
    closed = []
    monkeypatch.setattr(
        minecraft_input,
        "ControllerRelay",
        lambda *_: SimpleNamespace(
            start=lambda: None, close=lambda: closed.append(True), source_changed=False
        ),
    )
    with (
        pytest.raises(SteamZeroError, match="gamepad virtual está indisponível"),
        inputs.local_gamepad(controls, ids.new_ulid(), requested_mode="gamepad"),
    ):
        pytest.fail("um gamepad físico não pode ser entregue diretamente ao cliente local")
    with inputs.local_gamepad(controls, ids.new_ulid(), requested_mode="auto") as (fallback, relay):
        assert relay is None and fallback.mode == "keyboard-mouse"
        assert fallback.device_id is None and fallback.wrapper == ()
        assert "--device=input" not in fallback.flatpak_flags
        assert "--nodevice=input" in fallback.flatpak_flags
        assert fallback.touch_bridge and "--env=FIXTURE_MOD=1" in fallback.flatpak_flags
        inputs.prepare(InputChoice("gamepad", device_id), "minecraft-bedrock")
    assert closed == [True, True]


def test_keyboard_can_reserve_an_explicit_pad_for_the_shared_world(inputs: MinecraftInputs) -> None:
    first = inputs.view()["gamepads"][0]["id"]
    choice = InputChoice.parse({"mode": "keyboard-mouse", "deviceId": first})
    mods = frozenset({"controlify"})
    assert inputs.prepare(choice, "minecraft-java", mods=mods).mode == "keyboard-mouse"
    assert inputs.prepare(choice, "minecraft-java", standby_gamepad=True).mode == "keyboard-mouse"
    scope = inputs.prepare(choice, "minecraft-java", mods=mods, standby_gamepad=True)
    assert scope.device_id == first and scope.mode == "gamepad"


@pytest.mark.parametrize("edition", ["minecraft-java", "minecraft-bedrock"])
@pytest.mark.parametrize("already_reserved", [False, True])
def test_keyboard_can_enter_while_its_standby_gamepad_is_reserved(
    edition: str, already_reserved: bool, inputs: MinecraftInputs, monkeypatch: pytest.MonkeyPatch
) -> None:
    preferred = inputs.view()["gamepads"][0]["id"]
    keyboard = InputChoice("keyboard-mouse", preferred)

    def prepare() -> PreparedInput:
        return inputs.prepare(
            keyboard, edition, mods=frozenset({"controlify"}), standby_gamepad=True
        )

    monkeypatch.setattr(
        minecraft_input,
        "ControllerRelay",
        lambda *_: pytest.fail("um gamepad em espera não pode substituir o controle salvo"),
    )
    before_reservation = None if already_reserved else prepare()
    lock = minecraft_input._lock_path("minecraft-gamepads", preferred)
    with minecraft_input._gamepad_reservation(lock, create=True):
        candidate = before_reservation if before_reservation is not None else prepare()
        with inputs.local_gamepad(candidate, ids.new_ulid(), requested_mode="keyboard-mouse") as (
            controls,
            relay,
        ):
            assert relay is None and controls.mode == "keyboard-mouse"
            assert controls.device_id is None and controls.wrapper == ()
            assert "--nodevice=input" in controls.flatpak_flags
            assert "--device=input" not in controls.flatpak_flags
            assert not inputs.can_attach_gamepad(preferred)
    assert inputs.can_attach_gamepad(preferred)
    assert prepare().device_id == keyboard.device_id == preferred


def test_shared_auto_assigns_the_next_available_pad_without_rebinding_a_saved_choice(
    inputs: MinecraftInputs, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    first, second = (row["id"] for row in inputs.view()["gamepads"])
    mods = frozenset({"controlify"})
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    assert inputs.prepare(InputChoice(), "minecraft-java", mods=mods).mode == "keyboard-mouse"
    prepared = inputs.prepare(InputChoice(), "minecraft-java", mods=mods, standby_gamepad=True)
    preferred = inputs.prepare(
        InputChoice("auto", first), "minecraft-java", mods=mods, standby_gamepad=True
    )
    assert prepared.device_id == first
    virtual = tmp_path / "input/event99"
    opened = []
    reject_first = False

    def make_relay(source, _menu):
        observed = source()
        opened.append(observed)
        node = None if reject_first and observed[0].name == "event10" else virtual
        return SimpleNamespace(start=lambda: node, close=lambda: None, source_changed=False)

    monkeypatch.setattr(minecraft_input, "ControllerRelay", make_relay)
    lock = minecraft_input._lock_path("minecraft-gamepads", first)
    with minecraft_input._gamepad_reservation(lock, create=True):
        assert (
            inputs.prepare(
                InputChoice(), "minecraft-java", mods=mods, standby_gamepad=True
            ).device_id
            == second
        )
        assert (
            inputs.prepare(
                InputChoice("auto", first), "minecraft-java", mods=mods, standby_gamepad=True
            ).mode
            == "keyboard-mouse"
        )
        with (
            pytest.raises(SteamZeroError, match="está em uso"),
            inputs.local_gamepad(prepared, ids.new_ulid(), requested_mode="gamepad"),
        ):
            pytest.fail("um pedido explícito não pode substituir o controle em uso")
        with inputs.local_gamepad(preferred, ids.new_ulid(), requested_mode="auto") as (
            fallback,
            relay,
        ):
            assert fallback.mode == "keyboard-mouse" and fallback.device_id is None
            assert not fallback.wrapper and relay is None
            assert "--nodevice=input" in fallback.flatpak_flags
        with inputs.local_gamepad(prepared, ids.new_ulid(), requested_mode="auto") as (
            alternate,
            route,
        ):
            assert route is not None and alternate.device_id == second
            assert alternate.wrapper.count(str(virtual)) == 2
            assert str(tmp_path / "input/event11") not in alternate.wrapper
            assert opened == [(tmp_path / "input/event11", os.makedev(13, 75))]
            with inputs.local_gamepad(prepared, ids.new_ulid(), requested_mode="auto") as (
                fallback,
                unavailable,
            ):
                assert unavailable is None and fallback.mode == "keyboard-mouse"
                assert fallback.wrapper == () and fallback.device_id is None
    reject_first = True
    opened.clear()
    with inputs.local_gamepad(prepared, ids.new_ulid(), requested_mode="auto") as route_info:
        alternate, route = route_info
        assert route is not None and alternate.device_id == second
        assert [path.name for path, _ in opened] == ["event10", "event11"]


@pytest.mark.parametrize("edition", ["minecraft-java", "minecraft-bedrock"])
def test_fixed_gamepad_can_select_a_free_device_without_falling_back_to_keyboard(
    inputs: MinecraftInputs, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, edition: str
) -> None:
    first, second = (row["id"] for row in inputs.view()["gamepads"])
    choice = InputChoice.parse({"mode": "gamepad", "deviceId": None})
    mods = frozenset({"controlify"})
    assert inputs.prepare(choice, edition, mods=mods).device_id == first
    standby = inputs.prepare(choice, edition, mods=mods, standby_gamepad=True)
    assert standby.device_id == first
    virtual = tmp_path / "input/event99"

    def relay(source, _menu):
        assert source() == (tmp_path / "input/event11", os.makedev(13, 75))
        return SimpleNamespace(start=lambda: virtual, close=lambda: None)

    monkeypatch.setattr(minecraft_input, "ControllerRelay", relay)
    with minecraft_input._gamepad_reservation(
        minecraft_input._lock_path("minecraft-gamepads", first), create=True
    ):
        assert inputs.prepare(choice, edition, mods=mods).device_id == second
        with inputs.local_gamepad(standby, ids.new_ulid()) as (assigned, route):
            assert assigned.mode == "gamepad" and assigned.device_id == second and route is not None
            assert assigned.wrapper.count(str(virtual)) == 2
            assert str(tmp_path / "input/event11") not in assigned.wrapper
            with pytest.raises(SteamZeroError, match="está em uso"):
                inputs.prepare(choice, edition, mods=mods)
            with (
                pytest.raises(SteamZeroError, match="Nenhum gamepad está disponível"),
                inputs.local_gamepad(standby, ids.new_ulid()),
            ):
                pytest.fail("o modo Gamepad só admite outro controle livre")
    monkeypatch.setattr(inputs, "_devices", lambda: [])
    with pytest.raises(SteamZeroError, match="Conecte um gamepad"):
        inputs.prepare(choice, edition, mods=mods)


def test_keyboard_and_touch_use_the_compositor_and_java_modes_require_their_mods(
    inputs: MinecraftInputs, monkeypatch: pytest.MonkeyPatch
) -> None:
    keyboard = inputs.prepare(InputChoice("keyboard-mouse"), "minecraft-java")
    assert not keyboard.wrapper and "--nodevice=input" in keyboard.flatpak_flags
    assert "--device=input" not in keyboard.flatpak_flags
    touch = inputs.prepare(InputChoice("touch"), "minecraft-bedrock")
    assert touch.mode == "touch" and "--nosocket=x11" in touch.flatpak_flags
    assert "--env=SDL_TOUCH_MOUSE_EVENTS=0" in touch.flatpak_flags
    with pytest.raises(SteamZeroError, match="TouchController"):
        inputs.prepare(InputChoice("touch"), "minecraft-java")
    assert (
        inputs.prepare(
            InputChoice("touch"), "minecraft-java", mods=frozenset({"touchcontroller"})
        ).mode
        == "touch"
    )
    with pytest.raises(SteamZeroError, match="Controlify"):
        inputs.prepare(InputChoice("gamepad", inputs.view()["gamepads"][0]["id"]), "minecraft-java")
    monkeypatch.delenv("WAYLAND_DISPLAY")
    with pytest.raises(SteamZeroError, match="Wayland"):
        inputs.prepare(InputChoice("touch"), "minecraft-bedrock")
    assert inputs.prepare(InputChoice("touch"), "minecraft-bedrock", wayland=True).mode == "touch"
    monkeypatch.setenv("WAYLAND_DISPLAY", "previous-desktop")
    with pytest.raises(SteamZeroError, match="Wayland"):
        inputs.prepare(InputChoice("touch"), "minecraft-bedrock", wayland=False)


def test_auto_uses_native_touch_without_a_keyboard_or_pointer(
    inputs: MinecraftInputs, tmp_path: Path
) -> None:
    assert inputs.prepare(InputChoice(), "minecraft-bedrock").mode == "keyboard-mouse"
    for device in ("c13:76", "c13:104", "c13:105"):
        (tmp_path / "udev" / device).unlink()

    assert inputs.prepare(InputChoice(), "minecraft-bedrock").mode == "touch"
    assert (
        inputs.prepare(InputChoice(), "minecraft-bedrock", wayland=False).mode == "keyboard-mouse"
    )
    assert inputs.prepare(InputChoice(), "minecraft-java").mode == "keyboard-mouse"
    assert (
        inputs.prepare(InputChoice(), "minecraft-java", mods=frozenset({"touchcontroller"})).mode
        == "touch"
    )


def test_bedrock_touch_can_keep_a_gamepad_in_standby_in_shared_play(
    inputs: MinecraftInputs,
) -> None:
    touch = InputChoice("touch")
    solo = inputs.prepare(touch, "minecraft-bedrock").for_bedrock(touch, live=False)
    assert solo.device_id is None
    assert "--env=MCPELAUNCHER_CLIENT_FORCED_INPUT_MODE=0" in solo.flatpak_flags
    shared = inputs.prepare(touch, "minecraft-bedrock", standby_gamepad=True)
    assert shared.device_id == inputs.view()["gamepads"][0]["id"]
    prepared = shared.for_bedrock(touch, live=True, native_touch=True)
    assert "--env=SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS=1" in prepared.flatpak_flags
    assert "--env=STEAMZERO_BEDROCK_BACKGROUND=1" in prepared.flatpak_flags
    assert "--env=SDL_TOUCH_MOUSE_EVENTS=0" in prepared.flatpak_flags
    assert "--nosocket=x11" in prepared.flatpak_flags
    assert "--env=MCPELAUNCHER_CLIENT_FORCED_INPUT_MODE=0" in prepared.flatpak_flags
    assert "--env=STEAMZERO_BEDROCK_INPUT_MODE=0" in prepared.flatpak_flags
    assert "--unset-env=MCPELAUNCHER_CLIENT_RAW_INPUT" in prepared.flatpak_flags
    automatic = shared.for_bedrock(InputChoice(), live=True, native_touch=True)
    assert "--unset-env=MCPELAUNCHER_CLIENT_FORCED_INPUT_MODE" in automatic.flatpak_flags
    assert "--env=STEAMZERO_BEDROCK_INPUT_MODE=auto" in automatic.flatpak_flags
    keyboard = InputChoice("keyboard-mouse")
    prepared_keyboard = inputs.prepare(keyboard, "minecraft-bedrock").for_bedrock(
        keyboard, live=False
    )
    assert "--env=MCPELAUNCHER_CLIENT_FORCED_INPUT_MODE=1" in prepared_keyboard.flatpak_flags


@pytest.mark.parametrize("edition", ["minecraft-java", "minecraft-bedrock"])
@pytest.mark.parametrize("desktop_devices", [False, True])
def test_auto_keeps_a_usable_fallback_if_gamepads_are_claimed_during_launch(
    inputs: MinecraftInputs, tmp_path: Path, edition: str, desktop_devices: bool
) -> None:
    if not desktop_devices:
        for device in ("c13:76", "c13:104", "c13:105"):
            (tmp_path / "udev" / device).unlink()
    first, second = (pad["id"] for pad in inputs.view()["gamepads"])
    candidate = inputs.prepare(
        InputChoice(),
        edition,
        mods=frozenset({"controlify", "touchcontroller"}),
        standby_gamepad=True,
    )
    assert candidate.device_id == first and candidate.alternate_gamepads == (second,)
    with (
        minecraft_input._gamepad_reservation(
            minecraft_input._lock_path("minecraft-gamepads", first), create=True
        ),
        minecraft_input._gamepad_reservation(
            minecraft_input._lock_path("minecraft-gamepads", second), create=True
        ),
        inputs.local_gamepad(candidate, ids.new_ulid(), requested_mode="auto") as (controls, relay),
    ):
        assert controls.mode == ("keyboard-mouse" if desktop_devices else "touch")
        assert controls.device_id is None and not controls.wrapper and relay is None
        assert ("--nosocket=x11" in controls.flatpak_flags) is not desktop_devices
        assert "--device=input" not in controls.flatpak_flags


def test_java_touch_keeps_its_bridge_when_preferred_gamepad_is_busy(
    inputs: MinecraftInputs,
) -> None:
    first = inputs.view()["gamepads"][0]["id"]
    mods = frozenset({"touchcontroller", "controlify"})
    touch = InputChoice("touch", first)
    prepared = inputs.prepare(touch, "minecraft-java", mods=mods, standby_gamepad=True)
    assert prepared.device_id == first and not prepared.alternate_gamepads
    assert "--socket=wayland" in prepared.flatpak_flags
    bridge_flag = "--filesystem=/fixture/steamzero-touch.jar:ro"
    prepared = prepared.with_touch_bridge((bridge_flag,))
    lock = minecraft_input._lock_path("minecraft-gamepads", first)

    with (
        minecraft_input._gamepad_reservation(lock, create=True),
        inputs.local_gamepad(prepared, ids.new_ulid(), requested_mode="touch") as (active, relay),
    ):
        assert relay is None and active.device_id is None and active.wrapper == ()
        assert active.mode == "touch" and active.touch_bridge
        assert bridge_flag in active.flatpak_flags
        assert active.flatpak_flags.count("--socket=wayland") == 1
        assert "--device=input" not in active.flatpak_flags


def test_bedrock_touch_standby_survives_other_players_claiming_the_pads(
    inputs: MinecraftInputs, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    first, second = (pad["id"] for pad in inputs.view()["gamepads"])
    touch = InputChoice("touch")
    prepared = inputs.prepare(touch, "minecraft-bedrock", standby_gamepad=True)
    virtual = tmp_path / "input/event99"
    opened = []

    def make_relay(source, _menu):
        opened.append(source()[0].name)
        return SimpleNamespace(start=lambda: virtual, close=lambda: None)

    monkeypatch.setattr(minecraft_input, "ControllerRelay", make_relay)
    lock = minecraft_input._lock_path("minecraft-gamepads", first)
    with (
        minecraft_input._gamepad_reservation(lock, create=True),
        inputs.local_gamepad(prepared, ids.new_ulid(), requested_mode="touch") as (controls, relay),
    ):
        assert controls.device_id == second and relay is not None
        assert str(virtual) in controls.wrapper
        assert opened == ["event11"]
        with inputs.local_gamepad(prepared, ids.new_ulid(), requested_mode="touch") as (
            fallback,
            unavailable,
        ):
            assert fallback.mode == "touch" and unavailable is None
            assert fallback.device_id is None and fallback.wrapper == ()
            assert "--socket=wayland" in fallback.flatpak_flags
            assert "--nodevice=input" in fallback.flatpak_flags
            assert "--device=input" not in fallback.flatpak_flags
    assert opened == ["event11"]


def test_a_running_profile_cannot_forward_a_new_launch_to_its_existing_input_scope(
    inputs: MinecraftInputs,
) -> None:
    prepared = inputs.prepare(InputChoice("keyboard-mouse"), "minecraft-java")
    profile = ids.new_ulid()
    commands = prepared.profile_wrapper(profile)
    file = Path(commands[2])
    with file.open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(SteamZeroError, match="está em uso"):
            prepared.profile_wrapper(profile)
        assert prepared.profile_wrapper(ids.new_ulid()) != commands
    assert prepared.profile_wrapper(profile) == commands
