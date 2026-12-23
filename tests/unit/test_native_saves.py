# SPDX-License-Identifier: GPL-3.0-or-later
"""Native RetroArch saves are found, copied before launch and restored reversibly."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from steamzero.adapters import native_saves
from steamzero.adapters.emulation import EmulationController
from steamzero.adapters.native_saves import (
    BACKUPS_PER_FILE,
    NativeSaveVault,
    find_native_saves,
    native_save_model,
)
from steamzero.core import fs, paths
from steamzero.core.errors import SteamZeroError


def _layout(tmp_path: Path) -> tuple[Path, Path, NativeSaveVault]:
    root = tmp_path / "saves"
    (root / "Mesen").mkdir(parents=True)
    content = tmp_path / "roms" / "Quest.nes"
    return root, content, NativeSaveVault(tmp_path / "state" / "native-saves")


def test_saves_are_found_in_root_and_core_folders_without_following_links(
    tmp_path: Path,
) -> None:
    root, content, _vault = _layout(tmp_path)
    (root / "Mesen" / "Quest.srm").write_bytes(b"sram")
    (root / "Quest.rtc").write_bytes(b"clock")
    (root / "Quest.srm").write_bytes(b"")  # empty files are not saves
    (root / "Other.srm").write_bytes(b"other game")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "Quest.srm").write_bytes(b"outside")
    (root / "Linked").symlink_to(tmp_path / "outside")
    found = {(save.folder, save.kind) for save in find_native_saves(root, content)}
    assert found == {("Mesen", "sram"), ("", "rtc")}
    assert find_native_saves(None, content) == []
    assert find_native_saves(tmp_path / "missing", content) == []


def test_snapshot_deduplicates_content_and_keeps_a_bounded_history(tmp_path: Path) -> None:
    root, content, vault = _layout(tmp_path)
    sram = root / "Mesen" / "Quest.srm"
    sram.write_bytes(b"first")
    save = find_native_saves(root, content)[0]
    first = vault.snapshot("game", save, reason="before-launch")
    assert vault.snapshot("game", save, reason="before-launch") == first
    assert len(vault.backups("game", save.key)) == 1
    for index in range(BACKUPS_PER_FILE + 2):
        sram.write_bytes(f"progress {index}".encode())
        vault.snapshot("game", save, reason="before-launch")
    rows = vault.backups("game", save.key)
    assert len(rows) == BACKUPS_PER_FILE
    model = native_save_model(vault, "game", [save])
    entry = model["entries"][0]
    assert entry["available"] is True and entry["sizeBytes"] == len(b"progress 6")
    # The public model never carries a filesystem path.
    assert str(tmp_path) not in json.dumps(model)


def test_restore_preserves_the_current_save_and_verifies_the_copy(tmp_path: Path) -> None:
    root, content, vault = _layout(tmp_path)
    sram = root / "Mesen" / "Quest.srm"
    sram.write_bytes(b"old progress")
    save = find_native_saves(root, content)[0]
    old = vault.snapshot("game", save, reason="before-launch")
    sram.write_bytes(b"overwritten by mistake")
    vault.restore("game", save, old)
    assert sram.read_bytes() == b"old progress"
    current = fs.hash_file(sram, algo="sha256")
    reasons = {row["backupId"]: row["reason"] for row in vault.backups("game", save.key)}
    # The overwritten file became a backup, so the restore can be undone.
    assert reasons[current] == "before-launch"
    assert "before-restore" in reasons.values()
    with pytest.raises(SteamZeroError, match="backup mudou"):
        vault.restore("game", save, "0" * 64)
    payload = vault._location_dir("game", save.key, create=False) / f"{old}.bin"
    payload.write_bytes(b"tampered")
    with pytest.raises(SteamZeroError, match="backup mudou"):
        vault.restore("game", save, old)
    assert sram.read_bytes() == b"old progress"


def test_a_deleted_save_stays_listed_and_restorable_from_its_backup(tmp_path: Path) -> None:
    root, content, vault = _layout(tmp_path)
    sram = root / "Mesen" / "Quest.srm"
    sram.write_bytes(b"keep me")
    save = find_native_saves(root, content)[0]
    backup = vault.snapshot("game", save, reason="before-launch")
    sram.unlink()
    assert find_native_saves(root, content) == []
    recorded = vault.recorded_locations("game", root)
    assert [item.path for item in recorded] == [sram]
    entry = native_save_model(vault, "game", recorded)["entries"][0]
    assert entry["available"] is False and entry["backups"][0]["backupId"] == backup
    vault.restore("game", recorded[0], backup)
    assert sram.read_bytes() == b"keep me"
    with pytest.raises(SteamZeroError):
        vault.snapshot("../escape", save, reason="x")


def test_controller_backs_up_before_launch_and_refuses_restore_during_a_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root, content, _vault = _layout(tmp_path)
    (root / "Mesen" / "Quest.srm").write_bytes(b"progress")
    monkeypatch.setattr(paths, "state_home", lambda: tmp_path / "state")
    monkeypatch.setattr("steamzero.adapters.emulation.retroarch_save_root", lambda: root)
    preflight = {
        "source_type": "flatpak-user",
        "flatpak_ref": "org.libretro.RetroArch",
        "rom": content,
    }
    controller = EmulationController.__new__(EmulationController)
    monkeypatch.setattr(controller, "_launch_preflight", lambda _game: preflight)
    controller._backup_native_saves("game", preflight)
    model = controller.native_saves("game", preflight)
    entry = model["entries"][0]
    assert entry["backups"][0]["reason"] == "before-launch"
    store = Mock()
    store.__enter__ = Mock(return_value=store)
    store.__exit__ = Mock(return_value=False)
    store.active_game_sessions.return_value = [{"game_id": "game"}]
    controller._store_factory = lambda: store
    backup_id = entry["backups"][0]["backupId"]
    with pytest.raises(SteamZeroError, match="encerre a sessão"):
        controller.restore_native_save("game", entry["key"], backup_id, confirmed=True)
    store.active_game_sessions.return_value = []
    with pytest.raises(SteamZeroError, match="confirmação"):
        controller.restore_native_save("game", entry["key"], backup_id, confirmed=False)
    (root / "Mesen" / "Quest.srm").write_bytes(b"lost")
    assert controller.restore_native_save("game", entry["key"], backup_id, confirmed=True) == {
        "gameId": "game",
        "saveKey": entry["key"],
        "backupId": backup_id,
    }
    assert (root / "Mesen" / "Quest.srm").read_bytes() == b"progress"
    # Non-RetroArch runtimes publish no native saves instead of guessing paths.
    assert controller.native_saves("game", {**preflight, "source_type": "appimage"}) == {
        "state": "empty",
        "entries": [],
        "reason": native_saves.native_save_model(_vault, "game", [])["reason"],
    }
