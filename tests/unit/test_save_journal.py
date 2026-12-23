# SPDX-License-Identifier: GPL-3.0-or-later
"""Checkpoint metadata is bound to the observed file revision."""

from pathlib import Path

import pytest

from steamzero.adapters.save_journal import SaveJournal


def test_recorded_session_time_preserves_annotations_and_stays_with_revision(
    tmp_path: Path,
) -> None:
    journal = SaveJournal(tmp_path / "journal")
    row = {"slot": 1, "timestamp": "2026-12-20T10:00:00Z", "stateRevision": "a" * 64}
    journal.record_playtime("game", row, 125)
    identity = journal.checkpoint_identity("game", row)
    journal.update("game", identity, {"note": "Antes do chefe"})
    entry = journal.decorate("game", {"entries": [row]})["entries"][0]
    assert entry["playtimeSeconds"] == 125 and entry["note"] == "Antes do chefe"
    changed = {**row, "stateRevision": "b" * 64}
    other = journal.decorate("game", {"entries": [changed]})["entries"][0]
    assert "playtimeSeconds" not in other and other["note"] == ""
    with pytest.raises(ValueError, match="revisão"):
        journal.record_playtime("game", {**row, "stateRevision": ""}, 125)


def test_core_revision_controls_checkpoint_compatibility(tmp_path: Path) -> None:
    core = tmp_path / "core.so"
    core.write_bytes(b"core one")
    journal = SaveJournal(tmp_path / "journal")
    identity = journal.core_identity(core)
    assert identity is not None
    row = {
        "slot": 1,
        "timestamp": "2026-12-20T10:00:00Z",
        "stateRevision": "a" * 64,
        "available": True,
        "compatibility": "unknown",
    }
    gallery = {"entries": [row], "loadAvailable": True}
    journal.record_playtime("game", row, 42, core_identity=identity)
    matching = journal.decorate("game", gallery, core_identity=identity)
    assert matching["entries"][0]["compatibility"] == "native"
    core.write_bytes(b"core revision two")
    changed = journal.decorate("game", gallery, core_identity=journal.core_identity(core))
    assert changed["entries"][0]["available"] is False
    assert changed["loadAvailable"] is False
    assert "coreIdentity" not in changed["entries"][0]
    assert journal.core_identity(tmp_path / "missing") is None
