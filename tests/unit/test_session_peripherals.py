# SPDX-License-Identifier: GPL-3.0-or-later
"""Contracts and concrete boundaries for AURA session peripherals."""

from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path

import pytest

from steamzero.adapters import session_peripherals
from steamzero.adapters.session_peripherals import (
    RetroArchSessionPeripheral,
    allocate_retroarch_command_port,
    cleanup_retroarch_session_artifacts,
    prepare_retroarch_session_config,
    retroarch_session_udp_log,
)
from steamzero.core import paths
from steamzero.domain.session_peripherals import resolve_session_peripherals


def test_resolver_bounds_and_hides_private_bezel_paths() -> None:
    model = resolve_session_peripherals(
        {
            "state": "ready",
            "activeDisc": 1,
            "discs": [
                {"id": "disc-0", "label": "A", "available": True},
                {"id": "disc-1", "label": "B", "available": True},
            ],
            "selectedBezel": "crt",
            "bezels": [
                {"id": "crt", "label": "CRT", "assetUrl": "/home/user/private.png"},
                {"id": "safe", "label": "Safe", "assetUrl": "asset://bezels/safe.png"},
            ],
            "fade": {"phase": "return", "progress": 2, "durationMs": 99999},
        },
        reduced_motion=True,
    )
    payload = model.to_dict()
    assert payload["activeDisc"] == 1
    assert payload["discs"][1]["inserted"] is True
    assert payload["bezels"][0]["assetUrl"] == ""
    assert payload["bezels"][0]["available"] is False
    assert payload["bezels"][1]["assetUrl"] == "asset://bezels/safe.png"
    assert payload["fade"] == {
        "phase": "return",
        "progress": 1.0,
        "durationMs": 10000,
        "reducedMotion": True,
    }


def test_retroarch_session_config_publishes_managed_aura_bezel(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(paths, "config_home", lambda: tmp_path / "config")
    monkeypatch.setattr(paths, "saves_dir", lambda: tmp_path / "saves")

    config = prepare_retroarch_session_config()
    text = config.read_text(encoding="utf-8")
    bezel_config = config.parent / "aura-bezel-overlay.cfg"
    bezel_asset = config.parent / "aura-bezel.png"

    assert "SteamZero-Session-Managed: true" in text
    assert 'input_overlay_enable = "true"' in text
    assert 'state_slot = "0"' in text
    assert 'savestate_auto_index = "false"' in text
    assert f'input_overlay = "{bezel_config}"' in text
    bezel_text = bezel_config.read_text(encoding="utf-8")
    assert bezel_text.startswith("# SteamZero-Session-Managed: true")
    assert 'overlays = "1"' in bezel_text
    assert bezel_asset.is_file()
    assert bezel_asset.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_retroarch_session_config_creates_managed_state_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(paths, "config_home", lambda: tmp_path / "config")
    monkeypatch.setattr(paths, "saves_dir", lambda: tmp_path / "saves")

    prepare_retroarch_session_config()

    state_root = tmp_path / "saves" / "states"
    assert state_root.is_dir()
    assert state_root.stat().st_mode & 0o777 == 0o700


def test_retroarch_config_uses_the_session_command_port(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(paths, "config_home", lambda: tmp_path / "config")
    monkeypatch.setattr(paths, "saves_dir", lambda: tmp_path / "saves")
    port = allocate_retroarch_command_port()
    assert 1024 <= port <= 65535
    config = prepare_retroarch_session_config(command_port=port)
    assert f'network_cmd_port = "{port}"' in config.read_text()
    for invalid in (0, 1023, 65536, True):
        with pytest.raises(ValueError, match="porta RetroArch"):
            prepare_retroarch_session_config(command_port=invalid)


def test_retroarch_complete_peripheral_projection_uses_logical_bezel_asset(
    tmp_path: Path,
) -> None:
    content = tmp_path / "game.sfc"
    content.write_bytes(b"content")
    projection = RetroArchSessionPeripheral(content, tmp_path / "states").list_peripherals()

    assert projection["state"] == "ready"
    assert projection["selectedBezel"] == "aura-default"
    assert projection["appliedBezel"] is None
    assert projection["bezelExecutionState"] == "launch-configured-unconfirmed"
    assert len(projection["bezels"]) == 1
    assert projection["bezels"][0]["id"] == "aura-default"
    assert projection["bezels"][0]["assetUrl"] == "asset://bezels/aura-bezel.svg"
    assert projection["bezels"][0]["selected"] is True
    assert projection["bezels"][0]["applied"] is False
    assert projection["bezels"][0]["executionState"] == "launch-configured-unconfirmed"
    assert projection["fade"] == {"phase": "idle", "progress": 0.0, "durationMs": 180}


def test_custom_bezel_config_is_session_private_and_cleanup_is_idempotent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from PIL import Image

    monkeypatch.setattr(paths, "config_home", lambda: tmp_path / "config")
    monkeypatch.setattr(paths, "saves_dir", lambda: tmp_path / "saves")
    output = io.BytesIO()
    Image.new("RGBA", (20, 12), (90, 30, 10, 255)).save(output, format="PNG")
    png = output.getvalue()
    resource_id = "asset://bezels/org.test.bezel@1.0.0-" + hashlib.sha256(png).hexdigest() + ".png"
    session_id = "A" * 26
    unrelated_config = tmp_path / "config" / "retroarch" / "retroarch.cfg"
    unrelated_config.parent.mkdir(parents=True)
    unrelated_config.write_text("third-party = true\n", encoding="utf-8")

    config = prepare_retroarch_session_config(
        resource_id,
        session_id=session_id,
        resolved_bezel={
            "resourceId": resource_id,
            "_sourceBytes": png,
            "available": True,
            "compatible": True,
            "origin": "custom-theme",
            "themeId": "org.test.bezel",
            "version": "1.0.0",
            "license": "CC-BY-4.0",
        },
    )
    overlay_config = config.parent / "aura-bezel-overlay.cfg"
    overlay_asset = config.parent / "aura-bezel.png"
    session_text = config.read_text(encoding="utf-8")
    assert config.parent.parent.name == "sessions"
    assert config.parent.name == session_id
    assert f'input_overlay = "{overlay_config}"' in session_text
    assert 'config_save_on_exit = "false"' in session_text
    assert overlay_asset.read_bytes() == png
    assert unrelated_config.read_text(encoding="utf-8") == "third-party = true\n"
    (config.parent / "udp-commands.log").write_text(
        '{"command":"SAVE_STATE","cursor":0}\n', encoding="utf-8"
    )
    assert cleanup_retroarch_session_artifacts(session_id, config_home=tmp_path / "config") is True
    assert cleanup_retroarch_session_artifacts(session_id, config_home=tmp_path / "config") is True
    assert config.parent.is_dir()
    assert list(config.parent.iterdir()) == []
    assert unrelated_config.read_text(encoding="utf-8") == "third-party = true\n"


def test_session_read_model_preserves_custom_uri_and_does_not_claim_applied(
    tmp_path: Path,
) -> None:
    content = tmp_path / "game.sfc"
    content.write_bytes(b"content")
    resource_id = "asset://bezels/org.test.bezel@1.0.0-" + "b" * 64 + ".png"
    selected = {
        "id": resource_id,
        "resourceId": resource_id,
        "assetUrl": resource_id,
        "label": "Test bezel",
        "origin": "custom-theme",
        "themeId": "org.test.bezel",
        "version": "1.0.0",
        "license": "CC-BY-4.0",
        "format": "png",
        "available": True,
        "compatible": True,
        "applyMode": "next-launch",
    }
    adapter = RetroArchSessionPeripheral(
        content,
        tmp_path / "states",
        bezel_resource=selected,
        bezel_catalog=[selected],
    )
    projection = resolve_session_peripherals(adapter.list_peripherals()).to_dict()
    bezel = projection["bezels"][0]
    assert bezel["id"] == resource_id
    assert bezel["assetUrl"] == resource_id
    assert bezel["selected"] is True
    assert bezel["applied"] is False
    assert bezel["executionState"] == "launch-configured-unconfirmed"
    assert "pixels" in bezel["reason"]


def test_retroarch_save_state_slot_zero_waits_for_a_real_file(tmp_path: Path) -> None:
    commands: list[str] = []
    content = tmp_path / "game.zip"
    content.write_bytes(b"content")
    states = tmp_path / "states"
    states.mkdir()

    def send(command: str) -> None:
        commands.append(command)
        (states / "game.state").write_bytes(b"real-state")

    adapter = RetroArchSessionPeripheral(content, states, send_command=send, sleep=lambda _: None)
    result = adapter.save_state(0)
    assert result.state == "running"
    assert commands == ["SAVE_STATE"]
    assert adapter.list_save_states()["entries"][0]["compatibility"] == "unknown"


def test_retroarch_save_detects_replacement_with_unchanged_timestamp(tmp_path: Path) -> None:
    states = tmp_path / "states"
    states.mkdir()
    current = states / "game.state"
    current.write_bytes(b"old")
    stamp = current.stat().st_mtime_ns

    def send(command: str) -> None:
        assert command == "SAVE_STATE"
        replacement = states / "replacement"
        replacement.write_bytes(b"new")
        os.utime(replacement, ns=(stamp, stamp))
        replacement.replace(current)

    adapter = RetroArchSessionPeripheral(
        tmp_path / "game.sfc", states, send_command=send, sleep=lambda _: None
    )
    adapter.save_state(0)
    assert current.read_bytes() == b"new"
    assert current.stat().st_mtime_ns == stamp
    assert (states / ".backups" / "game.slot0.state").read_bytes() == b"old"


def test_retroarch_save_state_backups_the_previous_snapshot_atomically(tmp_path: Path) -> None:
    content = tmp_path / "game.zip"
    content.write_bytes(b"content")
    states = tmp_path / "states"
    states.mkdir()
    previous = states / "game.state"
    previous.write_bytes(b"previous")

    def send(command: str) -> None:
        assert command == "SAVE_STATE"
        previous.write_bytes(b"next")

    adapter = RetroArchSessionPeripheral(content, states, send_command=send, sleep=lambda _: None)
    adapter.save_state(0)

    assert (states / ".backups" / "game.slot0.state").read_bytes() == b"previous"
    assert adapter.list_save_states()["entries"][0]["backupAvailable"] is True


def test_retroarch_gallery_saves_and_loads_a_bounded_nonzero_slot(tmp_path: Path) -> None:
    content = tmp_path / "game.zip"
    content.write_bytes(b"content")
    states = tmp_path / "states"
    states.mkdir()
    commands: list[str] = []

    def send(command: str) -> None:
        commands.append(command)
        if command == "SAVE_STATE":
            (states / "game.state2").write_bytes(b"slot-two")

    adapter = RetroArchSessionPeripheral(content, states, send_command=send, sleep=lambda _: None)
    adapter.save_state(2)
    assert commands == ["STATE_SLOT_PLUS", "STATE_SLOT_PLUS", "SAVE_STATE"]
    assert adapter.load_state(2).state == "running"
    assert commands[-1] == "LOAD_STATE_SLOT 2"


def test_loading_a_different_slot_does_not_move_the_managed_save_cursor(tmp_path: Path) -> None:
    content = tmp_path / "game.zip"
    states = tmp_path / "states"
    states.mkdir()
    (states / "game.state2").write_bytes(b"old checkpoint")
    logs = tmp_path / "logs" / "Core Name"
    logs.mkdir(parents=True)
    (logs / "game.lrtl").write_text('{"state_slot":"7"}', encoding="utf-8")
    commands: list[str] = []
    retroarch_slot = 0

    def send(command: str) -> None:
        nonlocal retroarch_slot
        commands.append(command)
        if command == "STATE_SLOT_PLUS":
            retroarch_slot += 1
        elif command == "SAVE_STATE":
            (states / f"game.state{retroarch_slot}").write_bytes(b"new checkpoint")

    adapter = RetroArchSessionPeripheral(
        content,
        states,
        send_command=send,
        sleep=lambda _: None,
        runtime_log_root=tmp_path / "logs",
        managed_slots=True,
    )
    adapter.load_state(2)
    adapter.save_state(3)

    assert commands == ["LOAD_STATE_SLOT 2", *["STATE_SLOT_PLUS"] * 3, "SAVE_STATE"]
    assert (states / "game.state2").read_bytes() == b"old checkpoint"
    assert (states / "game.state3").read_bytes() == b"new checkpoint"


def test_managed_save_gives_slots_seven_and_eight_a_fresh_step_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = tmp_path / "game.gba"
    content.write_bytes(b"content")
    states = tmp_path / "states"
    states.mkdir()
    log = tmp_path / "session" / "udp-commands.log"
    log.parent.mkdir()
    commands: list[str] = []
    cursor = 0
    clock = {"now": 1_000.0}

    def send(command: str) -> None:
        nonlocal cursor
        commands.append(command)
        if command == "STATE_SLOT_PLUS":
            cursor += 1
        elif command == "STATE_SLOT_MINUS":
            cursor -= 1
        elif command == "SAVE_STATE":
            name = "game.state" if cursor == 0 else f"game.state{cursor}"
            (states / name).write_bytes(b"saved")

    def poll(deadline: float) -> None:
        clock["now"] += 0.4
        if clock["now"] > deadline:
            raise RuntimeError("O RetroArch ainda não respondeu ao canal de comandos.")

    adapter = RetroArchSessionPeripheral(
        content,
        states,
        managed_slots=True,
        sleep=lambda _: None,
        command_log=log,
    )
    monkeypatch.setattr(session_peripherals.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(adapter, "_send", send)
    monkeypatch.setattr(adapter, "_wait_for_command_poll", poll)

    adapter.save_state(8)
    adapter.save_state(7)

    assert commands == [*["STATE_SLOT_PLUS"] * 8, "SAVE_STATE", "STATE_SLOT_MINUS", "SAVE_STATE"]
    assert (states / "game.state8").read_bytes() == b"saved"
    assert (states / "game.state7").read_bytes() == b"saved"
    records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert [row["command"] for row in records] == commands
    assert records[8]["cursor"] == 8
    assert records[10]["cursor"] == 7


def test_udp_command_log_stays_inside_the_managed_session(tmp_path: Path) -> None:
    assert retroarch_session_udp_log("not-a-session", config_home=tmp_path) is None
    session_id = "B" * 26
    root = tmp_path / "retroarch" / "sessions" / session_id
    root.mkdir(parents=True)
    assert retroarch_session_udp_log(session_id, config_home=tmp_path) == root / "udp-commands.log"
    outside = tmp_path / "outside.log"
    outside.write_text("secret", encoding="utf-8")
    link = root / "udp-commands.log"
    link.symlink_to(outside)
    adapter = RetroArchSessionPeripheral(
        tmp_path / "game.gba",
        tmp_path / "states",
        send_command=lambda _command: None,
        sleep=lambda _: None,
        command_log=link,
    )
    adapter.toggle_mute()
    assert outside.read_text(encoding="utf-8") == "secret"


def test_managed_save_does_not_write_if_retroarch_cannot_confirm_command_poll(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[str] = []
    adapter = RetroArchSessionPeripheral(
        tmp_path / "game.zip", tmp_path / "states", managed_slots=True, sleep=lambda _: None
    )
    monkeypatch.setattr(adapter, "_send", commands.append)
    polls = 0

    def poll(_deadline: float) -> None:
        nonlocal polls
        polls += 1
        if polls == 2:
            raise RuntimeError("RetroArch sem resposta")

    monkeypatch.setattr(adapter, "_wait_for_command_poll", poll)
    with pytest.raises(RuntimeError, match="sem resposta"):
        adapter.save_state(2)
    assert commands == ["STATE_SLOT_PLUS"]
    with pytest.raises(RuntimeError, match="Slot atual incerto"):
        adapter.save_state(0)
    assert commands == ["STATE_SLOT_PLUS"]


def test_retroarch_session_cursor_starts_from_per_content_runtime_log(tmp_path: Path) -> None:
    content = tmp_path / "game.zip"
    content.write_bytes(b"content")
    states = tmp_path / "states"
    (states / "Core Name").mkdir(parents=True)
    logs = tmp_path / "logs" / "Core Name"
    logs.mkdir(parents=True)
    (logs / "game.lrtl").write_text('{"state_slot":"1"}', encoding="utf-8")
    commands: list[str] = []

    def send(command: str) -> None:
        commands.append(command)
        if command == "SAVE_STATE":
            (states / "Core Name" / "game.state3").write_bytes(b"slot-three")

    adapter = RetroArchSessionPeripheral(
        content,
        states,
        send_command=send,
        sleep=lambda _: None,
        runtime_log_root=tmp_path / "logs",
    )
    adapter.save_state(3)

    assert commands == ["STATE_SLOT_PLUS", "STATE_SLOT_PLUS", "SAVE_STATE"]


def test_retroarch_invalid_runtime_log_falls_back_to_slot_zero(tmp_path: Path) -> None:
    content = tmp_path / "game.zip"
    content.write_bytes(b"content")
    logs = tmp_path / "logs" / "Core Name"
    logs.mkdir(parents=True)
    (logs / "game.lrtl").write_text("not-json", encoding="utf-8")

    adapter = RetroArchSessionPeripheral(
        content,
        tmp_path / "states",
        send_command=lambda _: None,
        sleep=lambda _: None,
        runtime_log_root=tmp_path / "logs",
    )

    assert adapter._state_slot == 0


def test_retroarch_slot_commands_are_settled_before_the_next_command(tmp_path: Path) -> None:
    content = tmp_path / "game.zip"
    content.write_bytes(b"content")
    states = tmp_path / "states"
    states.mkdir()
    commands: list[str] = []
    settles: list[float] = []

    def send(command: str) -> None:
        commands.append(command)
        if command == "SAVE_STATE":
            (states / "game.state3").write_bytes(b"slot-three")

    adapter = RetroArchSessionPeripheral(
        content,
        states,
        send_command=send,
        sleep=settles.append,
    )
    adapter.save_state(3)

    assert commands == ["STATE_SLOT_PLUS", "STATE_SLOT_PLUS", "STATE_SLOT_PLUS", "SAVE_STATE"]
    assert settles[:3] == [0.05, 0.05, 0.05]
    assert settles[-1] == 0.05


def test_retroarch_bounds_save_slots_and_supports_m3u_swap(tmp_path: Path) -> None:
    first = tmp_path / "disc-one.cue"
    second = tmp_path / "disc-two.cue"
    first.write_text("FILE one.bin BINARY\n", encoding="utf-8")
    second.write_text("FILE two.bin BINARY\n", encoding="utf-8")
    playlist = tmp_path / "game.m3u"
    playlist.write_text("disc-one.cue\ndisc-two.cue\n", encoding="utf-8")
    commands: list[str] = []
    adapter = RetroArchSessionPeripheral(
        playlist, tmp_path / "states", send_command=commands.append, sleep=lambda _: None
    )
    with pytest.raises(ValueError, match=r"limite 0\.\.31"):
        adapter.save_state(32)
    assert adapter.list_discs()["discs"][1]["label"] == "disc-two.cue"
    adapter.swap_disc("disc-1")
    assert commands == ["DISK_EJECT_TOGGLE", "DISK_NEXT", "DISK_EJECT_TOGGLE"]


def _ephemeral_adapter(tmp_path: Path, commands: list[str]) -> RetroArchSessionPeripheral:
    """Adapter real com gravador de comandos: nenhuma linha de teste abre UDP."""

    content = tmp_path / "game.zip"
    content.write_bytes(b"content")
    return RetroArchSessionPeripheral(
        content, tmp_path / "states", send_command=commands.append, sleep=lambda _: None
    )


def test_retroarch_mute_sends_the_documented_toggle_command(tmp_path: Path) -> None:
    commands: list[str] = []
    adapter = _ephemeral_adapter(tmp_path, commands)

    result = adapter.toggle_mute()

    assert commands == ["MUTE"]
    assert result.state == "running"


def test_retroarch_screenshot_sends_the_documented_capture_command(tmp_path: Path) -> None:
    commands: list[str] = []
    adapter = _ephemeral_adapter(tmp_path, commands)

    result = adapter.take_screenshot()

    assert commands == ["SCREENSHOT"]
    assert result.state == "running"


def test_retroarch_fast_forward_sends_the_documented_toggle_command(tmp_path: Path) -> None:
    commands: list[str] = []
    adapter = _ephemeral_adapter(tmp_path, commands)

    result = adapter.toggle_fast_forward()

    assert commands == ["FAST_FORWARD"]
    assert result.state == "running"


def test_retroarch_rewind_sends_one_documented_single_frame_step(tmp_path: Path) -> None:
    """1.22 documenta `REWIND` como "one frame when sent as a command": um toque, um passo."""
    commands: list[str] = []
    adapter = _ephemeral_adapter(tmp_path, commands)

    result = adapter.step_rewind()

    assert commands == ["REWIND"]
    assert result.state == "running"


def test_retroarch_managed_m3u_preserves_stable_disc_identity(tmp_path: Path) -> None:
    first = tmp_path / "converted-disc-one.chd"
    second = tmp_path / "converted-disc-two.chd"
    first.write_bytes(b"disc-one")
    second.write_bytes(b"disc-two")
    playlist = tmp_path / "game.m3u"
    playlist.write_text(
        "\n".join(
            (
                "# SteamZero-MultiDisc-Managed: true",
                "# SteamZero-MultiDisc-Set: psx:game",
                "# SteamZero-MultiDisc-Disc: psx:game:disc-1",
                first.name,
                "# SteamZero-MultiDisc-Disc: psx:game:disc-2",
                second.name,
                "",
            )
        ),
        encoding="utf-8",
    )
    commands: list[str] = []
    adapter = RetroArchSessionPeripheral(
        playlist, tmp_path / "states", send_command=commands.append, sleep=lambda _: None
    )

    discs = adapter.list_discs()["discs"]
    assert [entry["id"] for entry in discs] == ["psx:game:disc-1", "psx:game:disc-2"]
    adapter.swap_disc("psx:game:disc-2")
    assert commands == ["DISK_EJECT_TOGGLE", "DISK_NEXT", "DISK_EJECT_TOGGLE"]


def test_retroarch_refuses_confirmation_if_only_old_state_is_visible(tmp_path: Path) -> None:
    content = tmp_path / "game.zip"
    states = tmp_path / "states"
    states.mkdir()
    current = states / "game.state"
    current.write_bytes(b"old")
    adapter = RetroArchSessionPeripheral(
        content, states, send_command=lambda _: None, sleep=lambda _: None
    )
    with pytest.raises(RuntimeError, match="nova gravação"):
        adapter.save_state(0)
    assert current.read_bytes() == b"old"
    assert adapter.list_save_states()["nextSlot"] == 1


def test_retroarch_checkpoint_reuses_only_unoccupied_slots(tmp_path: Path) -> None:
    states = tmp_path / "states"
    states.mkdir()
    (states / "game.state").symlink_to(tmp_path / "missing")
    (states / "game.state31").write_bytes(b"last checkpoint")
    commands: list[str] = []

    def send(command: str) -> None:
        commands.append(command)
        if command == "SAVE_STATE":
            (states / "game.state1").write_bytes(b"new checkpoint")

    adapter = RetroArchSessionPeripheral(
        tmp_path / "game.zip", states, send_command=send, sleep=lambda _: None
    )

    gallery = adapter.list_save_states()
    assert gallery["nextSlot"] == 1
    assert [entry["slot"] for entry in gallery["entries"]] == [31]
    adapter.save_state(gallery["nextSlot"])
    assert commands == ["STATE_SLOT_PLUS", "SAVE_STATE"]
    assert (states / "game.state1").read_bytes() == b"new checkpoint"
    assert (states / "game.state31").read_bytes() == b"last checkpoint"

    for slot in range(2, 31):
        (states / f"game.state{slot}").write_bytes(b"checkpoint")
    assert adapter.list_save_states()["nextSlot"] is None
    assert (states / "game.state31").read_bytes() == b"last checkpoint"


def test_saved_authored_bezel_is_materialized_for_retroarch_without_covering_game(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PIL import Image

    from steamzero.adapters.authored_bezel import authored_bezel_reference
    from steamzero.adapters.scene_studio import SceneStudioService

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    root = paths.data_home() / "scenes"
    service = SceneStudioService(root)
    project = "org.test.bezel"
    token = service.create(project, "Moldura")["sessionId"]
    art = tmp_path / "edge.png"
    Image.new("RGBA", (32, 32), (220, 90, 30, 255)).save(art)
    master = service.import_media(token, art, origin="folder")["mediaId"]
    layer = service.transact(token, "drop", {"mediaId": master, "x": 0.12, "y": 0.5})["selection"][
        0
    ]
    service.transact(
        token,
        "set-geometry",
        {
            "layerId": layer,
            "aspect": "16:9",
            "x": 0,
            "y": 0,
            "w": 0.18,
            "h": 1,
        },
    )
    service.save(token)
    resource = authored_bezel_reference({"projectId": project, "sceneId": "scene-1"})
    config = prepare_retroarch_session_config(resource)
    with Image.open(config.with_name("aura-bezel.png")) as image:
        assert image.getpixel((40, 360)) == (220, 90, 30, 255)
        assert image.getpixel((640, 360))[3] == 0
    assert 'input_overlay_enable = "true"' in config.read_text()
    service.transact(token, "add-text", {"text": "Não pode rasterizar texto", "x": 0.1, "y": 0.1})
    service.save(token)
    with pytest.raises(ValueError, match="imagens estáticas"):
        authored_bezel_reference({"projectId": project, "sceneId": "scene-1"})


def test_recording_sends_toggle_only_when_session_has_recording_directory(tmp_path: Path) -> None:
    commands: list[str] = []
    unavailable = _ephemeral_adapter(tmp_path, commands)
    assert unavailable.list_peripherals()["recordingAvailable"] is False
    with pytest.raises(RuntimeError, match="gravação"):
        unavailable.toggle_recording()

    available = RetroArchSessionPeripheral(
        tmp_path / "game.nes",
        tmp_path / "states",
        send_command=commands.append,
        recording_directory=tmp_path / "recordings",
    )
    assert available.list_peripherals()["recordingAvailable"] is True
    available.toggle_recording()
    available.toggle_recording()
    assert commands == ["RECORDING_TOGGLE", "RECORDING_TOGGLE"]


def test_empty_state_is_not_loadable_even_after_gallery_selection(tmp_path: Path) -> None:
    commands: list[str] = []
    adapter = RetroArchSessionPeripheral(
        tmp_path / "game.gba", tmp_path, send_command=commands.append, managed_slots=True
    )
    state = tmp_path / "game.state7"
    state.write_bytes(b"snapshot")
    assert adapter.list_save_states()["entries"][0]["slot"] == 7
    state.write_bytes(b"")
    with pytest.raises(RuntimeError, match="vazio"):
        adapter.load_state(7)
    assert not commands


def test_direct_runtime_log_matches_flat_save_directory(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "game.lrtl").write_text('{"state_slot":7}', encoding="utf-8")
    states = tmp_path / "states"
    states.mkdir()
    (states / "game.state7").write_bytes(b"flat")
    adapter = RetroArchSessionPeripheral(tmp_path / "game.gba", states, runtime_log_root=logs)
    assert adapter.state_path(7) == states / "game.state7"
    assert adapter.list_save_states()["entries"][0]["slot"] == 7


def test_slot_discovery_ignores_orphan_thumbnails_and_rechecks_after_empty_listing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    states = tmp_path / "states"
    old = states / "A"
    old.mkdir(parents=True)
    (old / "game.state7.png").write_bytes(b"thumbnail")
    (old / "game.state8.tmp").write_bytes(b"partial")
    adapter = RetroArchSessionPeripheral(tmp_path / "game.gba", states, managed_slots=True)
    inspections = []
    discover = adapter._discover_state_subdir

    def count() -> str | None:
        inspections.append(True)
        return discover()

    monkeypatch.setattr(adapter, "_discover_state_subdir", count)
    assert adapter.list_save_states()["entries"] == []
    assert inspections == [True]
    active = states / "B"
    active.mkdir()
    (active / "game.state8").write_bytes(b"new")
    assert adapter.list_save_states()["entries"][0]["slot"] == 8
    assert adapter.state_path(8) == active / "game.state8"


def test_duplicate_core_slots_never_choose_the_first_core_by_name(tmp_path: Path) -> None:
    commands: list[str] = []
    for name in ("A", "B"):
        core = tmp_path / name
        core.mkdir()
        (core / "game.state7").write_bytes(name.encode())
    adapter = RetroArchSessionPeripheral(
        tmp_path / "game.gba",
        tmp_path,
        managed_slots=True,
        send_command=commands.append,
        sleep=lambda _: None,
    )
    with pytest.raises(RuntimeError, match="diretório"):
        adapter.load_state(7)
    with pytest.raises(RuntimeError, match="diretório"):
        adapter.save_state(7)
    assert not commands


def test_slot_change_during_cursor_selection_prevents_overwrite(tmp_path: Path) -> None:
    commands: list[str] = []
    target = tmp_path / "game.state7"

    def send(command: str) -> None:
        commands.append(command)
        if len(commands) == 6:
            target.write_bytes(b"concurrent progress")

    adapter = RetroArchSessionPeripheral(
        tmp_path / "game.gba", tmp_path, managed_slots=True, send_command=send, sleep=lambda _: None
    )
    with pytest.raises(RuntimeError, match="mudou"):
        adapter.save_state(7)
    assert commands == ["STATE_SLOT_PLUS"] * 7
    assert target.read_bytes() == b"concurrent progress"


def test_linked_backup_directory_blocks_overwrite_before_any_command(tmp_path: Path) -> None:
    commands: list[str] = []
    root = tmp_path / "states"
    root.mkdir()
    outside = tmp_path / "other"
    outside.mkdir(mode=0o700)
    (root / ".backups").symlink_to(outside, target_is_directory=True)
    (root / "game.state8").write_bytes(b"save")
    adapter = RetroArchSessionPeripheral(
        tmp_path / "game.gba",
        root,
        managed_slots=True,
        send_command=commands.append,
        sleep=lambda _: None,
    )
    with pytest.raises((RuntimeError, OSError)):
        adapter.save_state(8)
    assert not commands
    assert not list(outside.iterdir())


def test_checkpoint_revision_rejects_replaced_file_with_same_timestamp(tmp_path: Path) -> None:
    import os

    from steamzero.adapters.save_journal import SaveJournal
    from steamzero.domain.save_states import resolve_save_state_gallery

    adapter = RetroArchSessionPeripheral(tmp_path / "game.nes", tmp_path, managed_slots=True)
    state = tmp_path / "game.state"
    state.write_bytes(b"first")
    info = state.stat()

    def gallery():
        raw = adapter.list_save_states()
        return resolve_save_state_gallery(raw, save_available=True, load_available=True).to_dict()

    journal = SaveJournal(tmp_path / "journal")
    first = gallery()
    legacy = journal.legacy_identity("game", 0, first["entries"][0]["timestamp"])
    journal.update("game", legacy, {"favorite": True})
    old = journal.decorate("game", first)["entries"][0]
    assert old["favorite"]
    journal.update("game", old["checkpointId"], {"note": "keep"}, legacy_identity=legacy)
    migrated = journal.decorate("game", first)["entries"][0]
    assert migrated["favorite"] and migrated["note"] == "keep"

    replacement = tmp_path / "replacement"
    replacement.write_bytes(b"other")
    os.utime(replacement, ns=(info.st_atime_ns, info.st_mtime_ns))
    replacement.replace(state)
    second = gallery()
    assert second["entries"][0]["timestamp"] == first["entries"][0]["timestamp"]
    assert second["entries"][0]["stateRevision"] != first["entries"][0]["stateRevision"]
    new = journal.decorate("game", second)["entries"][0]
    assert new["checkpointId"] != old["checkpointId"]
    assert not new["favorite"] and new["note"] == ""
