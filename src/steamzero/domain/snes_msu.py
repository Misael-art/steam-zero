# SPDX-License-Identifier: GPL-3.0-or-later
"""Observe an in-place Snes9x MSU-1 audio set without copying game assets."""

from pathlib import Path
from typing import Any

from steamzero.core import fs


def inspect_msu_audio(rom: Path) -> dict[str, Any] | None:
    """Report the sidecars that Snes9x names after an uncompressed cart."""
    if rom.suffix.casefold() not in (".sfc", ".smc"):
        return None
    marker = rom.with_suffix(".msu")
    prefix = rom.stem + "-"
    tracks: set[int] = set()
    invalid: set[int] = set()
    try:
        if not marker.is_file() or marker.is_symlink():
            return None
        for candidate in rom.parent.iterdir():
            if candidate.suffix != ".pcm" or not candidate.name.startswith(prefix):
                continue
            number = candidate.stem[len(prefix) :]
            if not number.isascii() or not number.isdecimal() or len(number) > 5:
                continue
            track = int(number)
            if number != str(track) or track > 65_535:
                continue
            try:
                if candidate.is_symlink() or not candidate.is_file():
                    raise OSError("arquivo de áudio inválido")
                size = candidate.stat().st_size
                header = fs.read_at(candidate, 0, 8)
                if (
                    size <= 8
                    or (size - 8) % 4
                    or len(header) != 8
                    or header[:4] != b"MSU1"
                    or int.from_bytes(header[4:8], "little") >= (size - 8) // 4
                ):
                    invalid.add(track)
                else:
                    tracks.add(track)
            except OSError:
                invalid.add(track)
    except OSError:
        return {"state": "unverified", "trackCount": 0, "invalidTrackCount": 0}
    return {
        "state": "detected" if tracks and not invalid else "incomplete",
        "trackCount": len(tracks),
        "invalidTrackCount": len(invalid),
    }
