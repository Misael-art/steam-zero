# SPDX-License-Identifier: GPL-3.0-or-later
"""Checkpoint selection before launch and ownership checks."""

from pathlib import Path
from unittest.mock import Mock

import pytest

from steamzero.adapters.emulation import EmulationController
from steamzero.adapters.session_control import SessionControlOwner
from steamzero.adapters.session_peripherals import RetroArchSessionPeripheral
from steamzero.core import paths
from steamzero.core.errors import SteamZeroError
from steamzero.core.session_state import SESSION_OWNER


def test_checkpoint_selection_is_bound_to_file_revision(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(paths, "saves_dir", lambda: tmp_path / "saves")
    monkeypatch.setattr(paths, "state_home", lambda: tmp_path / "state")
    root = tmp_path / "saves" / "states"
    root.mkdir(parents=True)
    state = root / "Game.state2"
    state.write_bytes(b"first")
    preflight = {
        "source_type": "flatpak-user",
        "flatpak_ref": "org.libretro.RetroArch",
        "rom": tmp_path / "Game.rom",
    }
    controller = EmulationController.__new__(EmulationController)
    monkeypatch.setattr(controller, "_launch_preflight", lambda _game: preflight)

    result = controller.checkpoint_gallery("game")
    row = result["saveStates"]["entries"][0]
    assert result["gameId"] == "game"
    assert result["saveStates"]["saveAvailable"] is False
    assert row["compatibility"] == "unknown"
    assert controller._checkpoint_slot("game", preflight, row["checkpointId"]) == 2
    state.write_bytes(b"second revision")
    with pytest.raises(SteamZeroError, match="checkpoint mudou"):
        controller._checkpoint_slot("game", preflight, row["checkpointId"])
    with pytest.raises(SteamZeroError):
        controller._checkpoint_slot("game", preflight, "../bad")
    with pytest.raises(SteamZeroError):
        controller._checkpoint_gallery_for(
            "game", {**preflight, "source_type": "external-appimage"}
        )


def test_startup_restore_waits_for_content_and_rechecks_selection() -> None:
    controller = EmulationController.__new__(EmulationController)
    peripheral = Mock()
    owner = Mock(session_id="session")
    controller._checkpoint_slot = Mock(return_value=3)
    controller._restore_selected_checkpoint("game", {}, "a" * 64, 3, peripheral, owner)
    peripheral.wait_for_content.assert_called_once()
    callback = owner.restore_checkpoint.call_args.args[1]
    assert callback() is True
    controller._checkpoint_slot.return_value = 4
    assert callback() is False
    peripheral.wait_for_content.side_effect = RuntimeError("wrong content")
    owner.reset_mock()
    controller._restore_selected_checkpoint("game", {}, "a" * 64, 3, peripheral, owner)
    owner.restore_checkpoint.assert_not_called()
    owner.checkpoint_restore_result.assert_called_once_with("failed")


def test_restore_requires_running_owned_process(monkeypatch: pytest.MonkeyPatch) -> None:
    row = {
        "id": "session",
        "game_id": "game",
        "owner": SESSION_OWNER,
        "state": "running",
        "pid": 123,
        "start_ticks": 42,
    }
    store = Mock()
    store.__enter__ = Mock(return_value=store)
    store.__exit__ = Mock(return_value=False)
    store.get_game_session.return_value = row
    peripheral = Mock()
    peripheral.list_save_states.return_value = {"entries": []}
    owner = SessionControlOwner(
        "session",
        "game",
        123,
        42,
        store_factory=lambda: store,
        read_start_ticks=lambda _pid: 42,
        read_process_group_identity=lambda _pid: (123, 123),
        peripheral_control=peripheral,
        checkpoint_restore_pending=True,
    )
    with pytest.raises(RuntimeError):
        owner.restore_checkpoint(3, lambda: False)
    row["state"] = "suspended"
    with pytest.raises(RuntimeError):
        owner.restore_checkpoint(3, lambda: True)
    row["state"] = "running"
    row["owner"] = "other"
    with pytest.raises(RuntimeError):
        owner.restore_checkpoint(3, lambda: True)
    peripheral.load_state.assert_not_called()
    row["owner"] = SESSION_OWNER
    owner.restore_checkpoint(3, lambda: True)
    peripheral.load_state.assert_called_once_with(3)
    assert owner.list_save_states()["restoreStatus"] == "requested"


def test_wait_for_content_rejects_other_game(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import socket

    replies = iter(
        [
            b"GET_STATUS PLAYING NES,Other,crc32=12345678",
            b"GET_STATUS PLAYING NES,Game,crc32=12345678",
        ]
    )
    connection = Mock()
    connection.__enter__ = Mock(return_value=connection)
    connection.__exit__ = Mock(return_value=False)
    connection.recv.side_effect = lambda _size: next(replies)
    monkeypatch.setattr(socket, "socket", lambda *_args: connection)
    peripheral = RetroArchSessionPeripheral(
        tmp_path / "Game.rom", tmp_path / "states", managed_slots=True, sleep=lambda _seconds: None
    )
    peripheral.wait_for_content(timeout=1)
    assert connection.sendall.call_count == 2


def test_manual_load_cancels_pending_startup_restore() -> None:
    peripheral = Mock()
    peripheral.list_save_states.return_value = {"entries": []}
    store = Mock()
    store.__enter__ = Mock(return_value=store)
    store.__exit__ = Mock(return_value=False)
    store.get_game_session.return_value = {"id": "session", "game_id": "game", "state": "running"}
    owner = SessionControlOwner(
        "session",
        "game",
        123,
        42,
        store_factory=lambda: store,
        read_start_ticks=lambda _pid: 42,
        peripheral_control=peripheral,
        checkpoint_restore_pending=True,
    )
    owner.load_state(1)
    with pytest.raises(RuntimeError, match="cancelada"):
        owner.restore_checkpoint(2, lambda: True)
    owner.checkpoint_restore_result("failed")
    assert owner.list_save_states()["restoreStatus"] == "cancelled"
    peripheral.load_state.assert_called_once_with(1)


def test_backup_recovery_preserves_existing_slots_and_rejects_stale_revision(
    tmp_path: Path,
) -> None:
    root = tmp_path / "states"
    root.mkdir()
    (root / "Game.state").write_bytes(b"current")
    backup_dir = root / ".backups"
    backup_dir.mkdir()
    backup = backup_dir / "Game.slot0.state"
    backup.write_bytes(b"previous")
    peripheral = RetroArchSessionPeripheral(tmp_path / "Game.rom", root, managed_slots=True)
    row = peripheral.list_save_states()["entries"][0]
    revision = row["backupRevision"]
    assert peripheral.recover_backup(0, revision) == 1
    assert (root / "Game.state").read_bytes() == b"current"
    assert (root / "Game.state1").read_bytes() == b"previous"
    assert backup.read_bytes() == b"previous"
    backup.write_bytes(b"changed backup")
    with pytest.raises(RuntimeError, match="backup mudou"):
        peripheral.recover_backup(0, revision)
    assert not (root / "Game.state2").exists()


def test_orphan_backup_is_visible_and_recovered_without_reusing_its_slot(tmp_path: Path) -> None:
    root = tmp_path / "states"
    (root / ".backups").mkdir(parents=True)
    backup = root / ".backups" / "Game.slot0.state"
    backup.write_bytes(b"preserved")
    peripheral = RetroArchSessionPeripheral(tmp_path / "Game.rom", root, managed_slots=True)
    gallery = peripheral.list_save_states()
    assert gallery["nextSlot"] == 1
    row = gallery["entries"][0]
    assert row["slot"] == 0 and row["available"] is False and row["backupAvailable"] is True
    assert peripheral.recover_backup(0, row["backupRevision"]) == 1
    assert (root / "Game.state1").read_bytes() == b"preserved"
    assert not (root / "Game.state").exists()
    assert backup.read_bytes() == b"preserved"


def test_controller_recovers_only_confirmed_current_backup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(paths, "saves_dir", lambda: tmp_path / "saves")
    monkeypatch.setattr(paths, "state_home", lambda: tmp_path / "state")
    root = tmp_path / "saves" / "states"
    root.mkdir(parents=True)
    (root / "Game.state").write_bytes(b"current")
    (root / ".backups").mkdir()
    (root / ".backups" / "Game.slot0.state").write_bytes(b"backup")
    preflight = {
        "source_type": "flatpak-user",
        "flatpak_ref": "org.libretro.RetroArch",
        "rom": tmp_path / "Game.rom",
    }
    controller = EmulationController.__new__(EmulationController)
    monkeypatch.setattr(controller, "_launch_preflight", lambda _game: preflight)
    store = Mock()
    store.__enter__ = Mock(return_value=store)
    store.__exit__ = Mock(return_value=False)
    store.active_game_sessions.return_value = []
    controller._store_factory = lambda: store
    row = controller.checkpoint_gallery("game")["saveStates"]["entries"][0]
    with pytest.raises(SteamZeroError):
        controller.recover_checkpoint_backup(
            "game", row["checkpointId"], row["backupRevision"], confirmed=False
        )
    store.active_game_sessions.return_value = [{"game_id": "game"}]
    with pytest.raises(SteamZeroError):
        controller.recover_checkpoint_backup(
            "game", row["checkpointId"], row["backupRevision"], confirmed=True
        )
    store.active_game_sessions.return_value = []
    assert (
        controller.recover_checkpoint_backup(
            "game", row["checkpointId"], row["backupRevision"], confirmed=True
        )["slot"]
        == 1
    )
    assert (root / "Game.state1").read_bytes() == b"backup"
    (root / "Game.state").unlink()
    orphan = next(
        row
        for row in controller.checkpoint_gallery("game")["saveStates"]["entries"]
        if row["slot"] == 0
    )
    assert orphan["available"] is False
    assert (
        controller.recover_checkpoint_backup(
            "game", orphan["checkpointId"], orphan["backupRevision"], confirmed=True
        )["slot"]
        == 2
    )
    assert (root / "Game.state2").read_bytes() == b"backup"


def test_verified_copy_never_replaces_a_destination(tmp_path: Path) -> None:
    from steamzero.core import fs

    source, target = tmp_path / "source", tmp_path / "target"
    source.write_bytes(b"backup")
    target.write_bytes(b"existing")
    info = source.lstat()
    signature = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    with pytest.raises(FileExistsError):
        fs.copy_file_new(source, target, expected=signature)
    assert target.read_bytes() == b"existing"
    source.write_bytes(b"changed")
    with pytest.raises(RuntimeError, match="origem mudou"):
        fs.copy_file_new(source, tmp_path / "other", expected=signature)
    assert not (tmp_path / "other").exists()


def test_core_info_lookup_covers_core_directory_and_flatpak_bundle(tmp_path: Path) -> None:
    from steamzero.adapters.input_devices import retroarch_core_info_present

    cores = tmp_path / "cores"
    cores.mkdir()
    core = cores / "probe_libretro.so"
    core.write_bytes(b"")
    assert retroarch_core_info_present(core, home=tmp_path) is False
    bundle = tmp_path / ".local/share/flatpak/app/org.libretro.RetroArch/x86_64/stable/active"
    info = bundle / "files/share/libretro/info"
    info.mkdir(parents=True)
    (info / "other_libretro.info").write_text("")
    assert retroarch_core_info_present(core, home=tmp_path) is False
    (info / "probe_libretro.info").write_text("")
    assert retroarch_core_info_present(core, home=tmp_path) is True
    (info / "probe_libretro.info").unlink()
    (cores / "probe_libretro.info").write_text("")
    assert retroarch_core_info_present(core, home=tmp_path) is True


def test_startup_restore_is_not_requested_for_core_without_info(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from steamzero.adapters import input_devices

    monkeypatch.setattr(input_devices, "retroarch_core_info_present", lambda _core: False)
    controller = EmulationController.__new__(EmulationController)
    peripheral = Mock()
    owner = Mock(session_id="session")
    controller._checkpoint_slot = Mock(return_value=3)
    preflight = {"core_path": tmp_path / "probe_libretro.so"}
    controller._restore_selected_checkpoint("game", preflight, "a" * 64, 3, peripheral, owner)
    # Asking the frontend for its content would stop the running game.
    peripheral.wait_for_content.assert_not_called()
    owner.restore_checkpoint.assert_not_called()
    owner.checkpoint_restore_result.assert_called_once_with("failed")

    monkeypatch.setattr(input_devices, "retroarch_core_info_present", lambda _core: True)
    owner.reset_mock()
    controller._restore_selected_checkpoint("game", preflight, "a" * 64, 3, peripheral, owner)
    peripheral.wait_for_content.assert_called_once()
    owner.restore_checkpoint.assert_called_once()


def test_gallery_reports_when_startup_restore_is_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from steamzero.adapters import input_devices

    controller = EmulationController.__new__(EmulationController)
    preflight = {"core_path": tmp_path / "probe_libretro.so"}
    monkeypatch.setattr(controller, "_launch_preflight", lambda _game: preflight)
    monkeypatch.setattr(controller, "_checkpoint_gallery_for", lambda _game, _pre: {"entries": []})
    monkeypatch.setattr(input_devices, "retroarch_core_info_present", lambda _core: False)
    result = controller.checkpoint_gallery("game")
    assert result["startupRestoreAvailable"] is False
    assert "galeria da partida" in result["startupRestoreReason"]
    monkeypatch.setattr(input_devices, "retroarch_core_info_present", lambda _core: True)
    result = controller.checkpoint_gallery("game")
    assert result["startupRestoreAvailable"] is True
    assert result["startupRestoreReason"] is None
    # Profiles without a core keep the existing behavior.
    preflight.pop("core_path")
    assert controller.checkpoint_gallery("game")["startupRestoreAvailable"] is True


def test_pre_launch_gallery_publishes_only_current_thumbnails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import os

    monkeypatch.setattr(paths, "saves_dir", lambda: tmp_path / "saves")
    monkeypatch.setattr(paths, "state_home", lambda: tmp_path / "state")
    root = tmp_path / "saves" / "states"
    root.mkdir(parents=True)
    fresh, stale = root / "Game.state1", root / "Game.state2"
    for state in (fresh, stale):
        state.write_bytes(b"state")
        Path(str(state) + ".png").write_bytes(b"\x89PNG\r\n\x1a\n thumbnail")
    # The second slot was saved again after its thumbnail was written.
    old = stale.stat().st_mtime_ns - 60_000_000_000
    os.utime(Path(str(stale) + ".png"), ns=(old, old))
    preflight = {
        "source_type": "flatpak-user",
        "flatpak_ref": "org.libretro.RetroArch",
        "rom": tmp_path / "Game.rom",
    }
    controller = EmulationController.__new__(EmulationController)
    monkeypatch.setattr(controller, "_launch_preflight", lambda _game: preflight)
    rows = {
        row["slot"]: row for row in controller.checkpoint_gallery("game")["saveStates"]["entries"]
    }
    assert rows[1]["thumbnailUrl"] == Path(str(fresh) + ".png").as_uri()
    assert rows[1]["thumbnailFallback"] is False
    assert rows[2]["thumbnailUrl"] == ""
    assert rows[2]["thumbnailFallback"] is True
