# SPDX-License-Identifier: GPL-3.0-or-later
"""Restore the verified local player's record in a staged legacy Java save."""

from __future__ import annotations

import gzip
import re
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from steamzero.core import fs

_MAX_BYTES = 16 << 20
_MAX_DEPTH = 64
_MAX_TAGS = 250_000
_COMPOUND = 10
_FIXED_WIDTH = {1: 1, 2: 2, 3: 4, 4: 8, 5: 4, 6: 8}
_ARRAY_WIDTH = {7: 1, 11: 4, 12: 8}


@dataclass(frozen=True)
class _Tag:
    kind: int
    start: int
    end: int


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.offset = 0
        self.remaining = _MAX_TAGS

    def advance(self, length: int) -> int:
        start = self.offset
        self.offset += length
        if length < 0 or self.offset > len(self.data):
            raise ValueError("invalid NBT payload size")
        return start

    def number(self, width: int, *, signed: bool = False) -> int:
        start = self.advance(width)
        return int.from_bytes(self.data[start : self.offset], "big", signed=signed)

    def name(self) -> bytes:
        length = self.number(2)
        start = self.advance(length)
        return self.data[start : self.offset]

    def fields(self, depth: int) -> Iterator[tuple[bytes, _Tag]]:
        kind = self.number(1)
        while kind:
            name = self.name()
            start = self.offset
            self.skip(kind, depth)
            yield name, _Tag(kind, start, self.offset)
            kind = self.number(1)

    def skip(self, kind: int, depth: int) -> None:
        self.remaining -= 1
        if depth >= _MAX_DEPTH or self.remaining < 0:
            raise ValueError("NBT traversal budget exceeded")
        if kind in _FIXED_WIDTH:
            self.advance(_FIXED_WIDTH[kind])
        elif kind in _ARRAY_WIDTH:
            self.advance(self.number(4, signed=True) * _ARRAY_WIDTH[kind])
        elif kind == 8:
            self.advance(self.number(2))
        elif kind == 9:
            item = self.number(1)
            count = self.number(4, signed=True)
            if count < 0 or count > self.remaining or item > 12 or (count and not item):
                raise ValueError("invalid NBT list")
            for _ in range(count):
                self.skip(item, depth + 1)
        elif kind == _COMPOUND:
            for _ in self.fields(depth + 1):
                pass
        else:
            raise ValueError("unknown NBT tag")

    def compound(self, offset: int) -> dict[bytes, _Tag]:
        self.offset = offset
        fields: dict[bytes, _Tag] = {}
        for name, tag in self.fields(0):
            if name in fields:
                raise ValueError("duplicate NBT field")
            fields[name] = tag
        return fields

    def value(self, tag: _Tag) -> bytes:
        return self.data[tag.start : tag.end]


def _legacy_player(data: bytes, player_id: UUID) -> bytes | None:
    reader = _Reader(data)
    if reader.number(1) != _COMPOUND:
        return None
    reader.name()
    root = reader.compound(reader.offset)
    world = root.get(b"Data")
    if world is None or world.kind != _COMPOUND:
        return None
    metadata = reader.compound(world.start)
    if b"singleplayer_uuid" in metadata:
        return None
    player = metadata.get(b"Player")
    if player is None or player.kind != _COMPOUND:
        return None
    fields = reader.compound(player.start)
    identity = fields.get(b"UUID")
    if identity is None or identity.kind != 11:
        return None
    if reader.value(identity) != b"\0\0\0\4" + player_id.bytes:
        return None
    record = reader.value(player)
    version = metadata.get(b"DataVersion")
    if b"DataVersion" not in fields:
        if version is None or version.kind != 3:
            return None
        record = record[:-1] + b"\x03\x00\x0bDataVersion" + reader.value(version) + b"\x00"
    return b"\x0a\x00\x00" + record


def seed_legacy_player(world: Path, account_id: str) -> None:
    if re.fullmatch(r"[0-9a-f]{32}", account_id) is None:
        return
    modern_data = world / "players" / "data"
    if modern_data.exists() or modern_data.is_symlink():
        return
    player_id = UUID(hex=account_id)
    output = world / "playerdata" / f"{player_id}.dat"
    backup = output.with_suffix(".dat_old")
    if output.exists() or output.is_symlink() or backup.exists() or backup.is_symlink():
        return
    level = world / "level.dat"
    try:
        if level.stat().st_size > _MAX_BYTES:
            return
        with gzip.open(level, "rb") as stream:
            data = stream.read(_MAX_BYTES + 1)
        if len(data) > _MAX_BYTES:
            return
        record = _legacy_player(data, player_id)
    except (ValueError, OSError, EOFError, zlib.error):
        return
    if record is not None:
        fs.ensure_private_child(world, "playerdata")
        fs.write_atomic(output, gzip.compress(record, mtime=0))
