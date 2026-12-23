# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import gzip
from pathlib import Path
from uuid import UUID

import pytest

from steamzero.adapters.minecraft_world_snapshot import import_world
from steamzero.core.net import CancellationToken

_HOST = UUID("a8212345-6712-4ff1-ad80-0123456789ab")
_OTHER = UUID("11212345-6712-4ff1-ad80-0123456789ab")
_ROOT = b"\x0a\x00\x00"
_END = b"\x00"
_VERSION = 4671


def _tag(kind: int, name: bytes, data: bytes) -> bytes:
    return bytes([kind]) + len(name).to_bytes(2, "big") + name + data


def _player(account: UUID) -> bytes:
    inventory_item = (
        _tag(1, b"Slot", b"\x00")
        + _tag(8, b"id", b"\x00\x11minecraft:diamond")
        + _tag(3, b"count", b"\x00\x00\x00\x05")
        + _END
    )
    return (
        _tag(11, b"UUID", b"\x00\x00\x00\x04" + account.bytes)
        + _tag(9, b"Inventory", b"\x0a\x00\x00\x00\x01" + inventory_item)
        + _END
    )


def _level(account: UUID) -> bytes:
    version = _tag(3, b"DataVersion", _VERSION.to_bytes(4, "big"))
    return _ROOT + _tag(10, b"Data", _tag(10, b"Player", _player(account)) + version + _END) + _END


def test_closed_java_world_seeds_the_matching_hosts_legacy_inventory(tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    original = profile / "world"
    original.mkdir(parents=True)
    level = original / "level.dat"
    original_bytes = gzip.compress(_level(_HOST), mtime=0)
    level.write_bytes(original_bytes)
    target = tmp_path / "shared"

    import_world(profile, original, target, CancellationToken(), java_host_account=_HOST.hex)

    inventory = target / "playerdata" / f"{_HOST}.dat"
    version = _tag(3, b"DataVersion", _VERSION.to_bytes(4, "big"))
    assert gzip.decompress(inventory.read_bytes()) == _ROOT + _player(_HOST)[:-1] + version + _END
    assert not (original / "playerdata").exists()
    assert level.read_bytes() == (target / "level.dat").read_bytes() == original_bytes


@pytest.mark.parametrize("mixed_metadata", [False, True])
def test_modern_java_world_keeps_the_native_player_record(
    tmp_path: Path, mixed_metadata: bool
) -> None:
    original = tmp_path / "profile" / "world"
    player_data = original / "players" / "data"
    player_data.mkdir(parents=True)
    identifier = _tag(11, b"singleplayer_uuid", b"\x00\x00\x00\x04" + _HOST.bytes)
    metadata = _tag(10, b"Player", _player(_HOST)) + identifier if mixed_metadata else identifier
    (original / "level.dat").write_bytes(
        gzip.compress(_ROOT + _tag(10, b"Data", metadata + _END) + _END)
    )
    player = gzip.compress(_ROOT + _player(_HOST))
    (player_data / f"{_HOST}.dat").write_bytes(player)
    target = tmp_path / "shared"

    import_world(
        original.parent, original, target, CancellationToken(), java_host_account=_HOST.hex
    )

    assert (target / "players" / "data" / f"{_HOST}.dat").read_bytes() == player
    assert not (target / "playerdata").exists()


@pytest.mark.parametrize(
    "reason", ["different account", "existing record", "existing backup", "invalid NBT"]
)
def test_legacy_player_seeding_never_replaces_or_guesses_an_inventory(
    reason: str, tmp_path: Path
) -> None:
    profile = tmp_path / "profile"
    original = profile / "world"
    original.mkdir(parents=True)
    level = original / "level.dat"
    level.write_bytes(
        gzip.compress(
            b"broken"
            if reason == "invalid NBT"
            else _level(_OTHER if reason == "different account" else _HOST),
            mtime=0,
        )
    )
    keep = {
        "existing record": f"{_HOST}.dat",
        "existing backup": f"{_HOST}.dat_old",
    }.get(reason)
    if keep is not None:
        (original / "playerdata").mkdir()
        (original / "playerdata" / keep).write_bytes(b"preserved record")

    target = tmp_path / "shared"
    import_world(profile, original, target, CancellationToken(), java_host_account=_HOST.hex)

    if keep is not None:
        assert list((target / "playerdata").iterdir()) == [target / "playerdata" / keep]
        assert (target / "playerdata" / keep).read_bytes() == b"preserved record"
    else:
        assert not (target / "playerdata").exists()
    assert (target / "level.dat").read_bytes() == level.read_bytes()
