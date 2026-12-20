# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only PlayStation disc descriptor checks before handing off to an emulator."""

import re
from pathlib import Path

from steamzero.core import fs
from steamzero.core.errors import SteamZeroError

_DESCRIPTOR_LIMIT = 64 * 1024
_CUE_FILE = re.compile(r'FILE\s+(?:"([^"]+)"|([^"].*?))\s+([A-Z0-9]+)', re.IGNORECASE)
_CUE_FILE_START = re.compile(r"FILE\b", re.IGNORECASE)
_DISC_FORMATS = frozenset({".bin", ".chd", ".cue", ".iso", ".pbp", ".img", ".ecm"})


def _descriptor_lines(path: Path) -> list[str]:
    try:
        data = fs.read_at(path, 0, _DESCRIPTOR_LIMIT + 1)
    except OSError as exc:
        raise SteamZeroError(
            "E-CONTENT-INCOMPLETE", detail="descritor de disco inacessível"
        ) from exc
    if len(data) > _DESCRIPTOR_LIMIT or b"\0" in data:
        raise SteamZeroError("E-CONTENT-INCOMPLETE", detail="descritor de disco inválido")
    try:
        return data.decode("utf-8-sig").splitlines()
    except UnicodeError:
        return data.decode("latin-1").splitlines()


def _disc_member(root: Path, descriptor: Path, entry: str) -> Path:
    try:
        target = (descriptor.parent / entry).resolve(strict=False)
        if not target.is_relative_to(root):
            raise SteamZeroError(
                "E-CONTENT-UNSAFE-PATH",
                detail="o descritor de disco aponta para fora da biblioteca",
            )
        if target.is_file():
            return target
    except (OSError, RuntimeError, ValueError) as exc:
        raise SteamZeroError("E-CONTENT-INCOMPLETE", detail="arquivo do disco inacessível") from exc
    raise SteamZeroError("E-CONTENT-INCOMPLETE", detail="falta um arquivo referenciado pelo disco")


def _check_cue(cue: Path, root: Path) -> None:
    found = False
    for line in _descriptor_lines(cue):
        line = line.strip()
        if not _CUE_FILE_START.match(line):
            continue
        decoded = _CUE_FILE.fullmatch(line)
        if decoded is None:
            raise SteamZeroError("E-CONTENT-INCOMPLETE", detail="entrada FILE inválida no CUE")
        _disc_member(root, cue, decoded[1] or decoded[2])
        found = True
    if not found:
        raise SteamZeroError("E-CONTENT-INCOMPLETE", detail="o CUE não lista os arquivos do disco")


def check_playstation_discs(path: Path, library_root: Path) -> None:
    """Check all tracks of a CUE and all discs (including CUE tracks) in an M3U."""
    suffix = path.suffix.casefold()
    if suffix == ".cue":
        _check_cue(path, library_root)
    elif suffix == ".m3u":
        discs = [
            line
            for raw in _descriptor_lines(path)
            if (line := raw.strip()) and not line.startswith("#")
        ]
        if not discs:
            raise SteamZeroError("E-CONTENT-INCOMPLETE", detail="a lista M3U não contém discos")
        for entry in discs:
            disc = _disc_member(library_root, path, entry)
            suffix = disc.suffix.casefold()
            if suffix not in _DISC_FORMATS:
                raise SteamZeroError(
                    "E-CONTENT-INCOMPLETE", detail="formato de disco inválido na M3U"
                )
            if suffix == ".cue":
                _check_cue(disc, library_root)
