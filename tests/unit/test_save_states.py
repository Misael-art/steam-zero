# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors

from __future__ import annotations

import json
from pathlib import Path

import jsonschema

from steamzero.domain.save_states import (
    resolve_save_state_gallery,
    unavailable_gallery,
)

ROOT = Path(__file__).parents[2]
SCHEMA = json.loads(
    (ROOT / "src/steamzero/schemas/session-save-state-v1.schema.json").read_text(encoding="utf-8")
)


def test_gallery_is_bounded_and_never_publishes_a_private_thumbnail_path() -> None:
    gallery = resolve_save_state_gallery(
        {
            "entries": [
                {
                    "slot": slot,
                    "timestamp": "2026-09-13T20:00:00Z",
                    "playtimeSeconds": 3600,
                    "thumbnail": "/home/player/.config/retroarch/states/slot3.png",
                    "compatibility": "native",
                    "backupAvailable": True,
                }
                for slot in range(40)
            ]
        },
        save_available=True,
        load_available=True,
    )

    payload = gallery.to_dict()
    jsonschema.validate(payload, SCHEMA)
    assert len(gallery.entries) == 40
    assert payload["entries"][0]["thumbnailUrl"] == ""
    assert payload["entries"][0]["thumbnailFallback"] is True
    assert "/home/player" not in json.dumps(payload)
    assert payload["entries"][0]["backupAvailable"] is True


def test_gallery_accepts_only_allowlisted_thumbnail_urls_and_exposes_empty_state() -> None:
    gallery = resolve_save_state_gallery(
        {
            "entries": [
                {
                    "slot": 1,
                    "timestamp": "2026-09-13T20:00:00Z",
                    "playtimeSeconds": 90,
                    "thumbnailUrl": "asset://save-states/slot-1.png",
                    "compatibility": "emulated",
                }
            ]
        },
        save_available=True,
        load_available=True,
    )
    assert gallery.state == "ready"
    assert gallery.load_available is True
    assert gallery.entries[0].thumbnail_url == "asset://save-states/slot-1.png"

    empty = resolve_save_state_gallery({"entries": []}, save_available=True, load_available=True)
    assert empty.state == "empty"
    assert empty.save_available is True
    assert empty.load_available is False
    jsonschema.validate(empty.to_dict(), SCHEMA)


def test_unavailable_gallery_is_explicit_and_schema_valid() -> None:
    gallery = unavailable_gallery("Adapter ausente")
    payload = gallery.to_dict()
    jsonschema.validate(payload, SCHEMA)
    assert payload == {
        "schemaVersion": 1,
        "state": "unavailable",
        "available": False,
        "saveAvailable": False,
        "loadAvailable": False,
        "reason": "Adapter ausente",
        "entries": [],
    }


def test_invalid_slot_never_aliases_zero_or_authorizes_a_protection_write() -> None:
    rows = [{"slot": slot, "timestamp": "2026-12-19"} for slot in (True, -1, 1000, "4", None)]
    gallery = resolve_save_state_gallery(
        {"entries": rows, "nextSlot": 0}, save_available=True, load_available=True
    )
    assert not gallery.entries
    assert not gallery.load_available
    assert gallery.next_slot is None
    assert gallery.reason
    jsonschema.validate(gallery.to_dict(), SCHEMA)


def test_protection_slot_requires_a_complete_gallery_and_room_to_publish_it() -> None:
    rows = [{"slot": slot, "timestamp": "2026-12-19"} for slot in range(33)]
    for count in (31, 32, 33):
        gallery = resolve_save_state_gallery(
            {"entries": rows[:count], "nextSlot": 32}, save_available=True, load_available=True
        )
        assert gallery.entries[0].slot == 0
        assert gallery.next_slot == (32 if count <= 32 else None)
        jsonschema.validate(gallery.to_dict(), SCHEMA)


def test_duplicate_slots_degrade_gallery_and_never_authorize_a_write() -> None:
    row = {"slot": 2, "timestamp": "2026-12-19"}
    gallery = resolve_save_state_gallery(
        {"entries": [row, row], "nextSlot": 3}, save_available=True, load_available=True
    )
    assert len(gallery.entries) == 1
    assert gallery.state == "degraded"
    assert gallery.next_slot is None


def test_full_slot_range_is_available_with_a_bounded_contract() -> None:
    rows = [{"slot": slot, "timestamp": "2026-12-19"} for slot in range(1000)]
    gallery = resolve_save_state_gallery(
        {"entries": rows}, save_available=True, load_available=True
    )
    assert len(gallery.entries) == 1000
    assert gallery.entries[-1].slot == 999
    jsonschema.validate(gallery.to_dict(), SCHEMA)


def test_checkpoint_revisions_and_restore_status_match_public_schema() -> None:
    gallery = resolve_save_state_gallery(
        {
            "entries": [
                {
                    "slot": 1,
                    "timestamp": "2026-12-19",
                    "stateRevision": "a" * 64,
                    "backupRevision": "b" * 64,
                }
            ],
            "restoreStatus": "requested",
        },
        save_available=True,
        load_available=True,
    )
    payload = gallery.to_dict()
    assert payload["restoreStatus"] == "requested"
    assert payload["entries"][0]["stateRevision"] == "a" * 64
    jsonschema.validate(payload, SCHEMA)


def test_error_with_cached_entries_does_not_enable_checkpoint_operations() -> None:
    for state in ("error", "unavailable", "invalid"):
        gallery = resolve_save_state_gallery(
            {"state": state, "entries": [{"slot": 2, "timestamp": "2026-12-19"}], "nextSlot": 3},
            save_available=True,
            load_available=True,
        )
        assert gallery.next_slot is None
        assert not gallery.load_available
        assert gallery.entries[0].slot == 2
        jsonschema.validate(gallery.to_dict(), SCHEMA)
