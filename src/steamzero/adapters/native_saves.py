# SPDX-License-Identifier: GPL-3.0-or-later
"""Native RetroArch saves (SRAM and RTC) for one game: read, back up, restore.

RetroArch writes ``<content>.srm`` and ``<content>.rtc`` into its configured
save directory, optionally under one folder per core. These files are the
game's own progress, separate from checkpoints. The vault keeps verified
copies under the SteamZero state home; restoring first preserves the current
file, so every restore can be undone. No path crosses the public model.
"""

from __future__ import annotations

import hashlib
import json
import re
import stat
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from steamzero.core import fs
from steamzero.core.errors import SteamZeroError

NATIVE_SAVE_SUFFIXES = {".srm": "sram", ".rtc": "rtc"}
MAX_NATIVE_SAVE_BYTES = 32 * 1024 * 1024
MAX_CORE_FOLDERS = 256
BACKUPS_PER_FILE = 5
_GAME_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_HEX = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class NativeSaveFile:
    """A native save found for the game; ``key`` names its location only."""

    key: str
    kind: str
    folder: str
    path: Path

    def public(self) -> dict[str, Any]:
        info = self.path.stat()
        return {
            "key": self.key,
            "kind": self.kind,
            "folder": self.folder,
            "timestamp": datetime.fromtimestamp(info.st_mtime, UTC).isoformat(),
            "sizeBytes": info.st_size,
        }


def _regular(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_NATIVE_SAVE_BYTES


def _location_key(folder: str, name: str) -> str:
    return hashlib.sha256(f"{folder}\0{name}".encode()).hexdigest()


def find_native_saves(save_root: Path | None, content: Path) -> list[NativeSaveFile]:
    """Native saves for ``content`` in the root and its direct core folders."""
    if save_root is None or save_root.is_symlink() or not save_root.is_dir():
        return []
    stem = content.name.rsplit(".", 1)[0] if "." in content.name else content.name
    folders: list[tuple[str, Path]] = [("", save_root)]
    try:
        children = sorted(save_root.iterdir(), key=lambda child: child.name)
    except OSError:
        children = []
    for child in children[:MAX_CORE_FOLDERS]:
        if child.is_dir() and not child.is_symlink():
            folders.append((child.name, child))
    found: list[NativeSaveFile] = []
    for folder, directory in folders:
        for suffix, kind in NATIVE_SAVE_SUFFIXES.items():
            path = directory / f"{stem}{suffix}"
            if _regular(path):
                found.append(NativeSaveFile(_location_key(folder, path.name), kind, folder, path))
    return found


class NativeSaveVault:
    """Bounded, verified copies of native saves per game and location."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def _game_dir(self, game_id: str, *, create: bool) -> Path:
        if not _GAME_ID.fullmatch(game_id):
            raise SteamZeroError("E-API-SCHEMA", detail="identificador de jogo inválido")
        if create:
            fs.ensure_dir(self._root.parent, mode=0o700)
            base = fs.ensure_private_child(self._root.parent, self._root.name)
            return fs.ensure_private_child(base, game_id)
        return self._root / game_id

    def _location_dir(self, game_id: str, key: str, *, create: bool) -> Path:
        if not _HEX.fullmatch(key):
            raise SteamZeroError("E-API-SCHEMA", detail="identificador de save inválido")
        game_dir = self._game_dir(game_id, create=create)
        return fs.ensure_private_child(game_dir, key) if create else game_dir / key

    def _backups(self, game_id: str, key: str) -> Iterator[tuple[str, Path, dict[str, Any]]]:
        directory = self._location_dir(game_id, key, create=False)
        if directory.is_symlink() or not directory.is_dir():
            return
        for manifest in sorted(directory.glob("*.json"), reverse=True):
            backup_id = manifest.stem
            payload = directory / f"{backup_id}.bin"
            if not _HEX.fullmatch(backup_id) or not _regular(payload):
                continue
            try:
                meta = json.loads(manifest.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(meta, dict) or meta.get("sha256") != backup_id:
                continue
            yield backup_id, payload, meta

    def backups(self, game_id: str, key: str) -> list[dict[str, Any]]:
        rows = [
            {
                "backupId": backup_id,
                "timestamp": str(meta.get("savedAt", "")),
                "sourceTimestamp": str(meta.get("sourceTimestamp", "")),
                "sizeBytes": payload.stat().st_size,
                "reason": str(meta.get("reason", "")),
            }
            for backup_id, payload, meta in self._backups(game_id, key)
        ]
        return sorted(rows, key=lambda row: row["timestamp"], reverse=True)

    def snapshot(self, game_id: str, save: NativeSaveFile, *, reason: str) -> str:
        """Keep a verified copy of the current file; repeated content is stored once."""
        digest = fs.hash_file(save.path, algo="sha256")
        directory = self._location_dir(game_id, save.key, create=True)
        payload = directory / f"{digest}.bin"
        manifest = directory / f"{digest}.json"
        info = save.path.stat()
        if not _regular(payload):
            fs.copy_file_atomic(save.path, payload)
            if fs.hash_file(payload, algo="sha256") != digest:
                fs.remove_file(payload)
                raise SteamZeroError("E-CONTENT-INCOMPLETE", detail="cópia do save divergente")
        fs.write_atomic_text(
            manifest,
            json.dumps(
                {
                    "sha256": digest,
                    "kind": save.kind,
                    "folder": save.folder,
                    "name": save.path.name,
                    "reason": reason,
                    "savedAt": datetime.now(UTC).isoformat(),
                    "sourceTimestamp": datetime.fromtimestamp(info.st_mtime, UTC).isoformat(),
                },
                sort_keys=True,
            ),
        )
        self._prune(game_id, save.key)
        return digest

    def _prune(self, game_id: str, key: str) -> None:
        rows = self.backups(game_id, key)
        directory = self._location_dir(game_id, key, create=False)
        for row in rows[BACKUPS_PER_FILE:]:
            for suffix in (".json", ".bin"):
                candidate = directory / f"{row['backupId']}{suffix}"
                if candidate.is_file() and not candidate.is_symlink():
                    fs.remove_file(candidate)

    def recorded_locations(self, game_id: str, save_root: Path) -> list[NativeSaveFile]:
        """Locations that have backups, including saves missing from disk now."""
        game_dir = self._game_dir(game_id, create=False)
        if game_dir.is_symlink() or not game_dir.is_dir():
            return []
        found: dict[str, NativeSaveFile] = {}
        for directory in sorted(game_dir.iterdir()):
            key = directory.name
            if not _HEX.fullmatch(key) or directory.is_symlink() or not directory.is_dir():
                continue
            for _backup_id, _payload, meta in self._backups(game_id, key):
                folder, name, kind = meta.get("folder"), meta.get("name"), meta.get("kind")
                if (
                    isinstance(folder, str)
                    and isinstance(name, str)
                    and kind in NATIVE_SAVE_SUFFIXES.values()
                    and _safe_component(folder, allow_empty=True)
                    and _safe_component(name)
                    and _location_key(folder, name) == key
                ):
                    directory_path = save_root / folder if folder else save_root
                    found[key] = NativeSaveFile(key, str(kind), folder, directory_path / name)
                    break
        return list(found.values())

    def restore(self, game_id: str, save: NativeSaveFile, backup_id: str) -> str:
        """Replace the native save with a backup after preserving the current file."""
        if not _HEX.fullmatch(backup_id):
            raise SteamZeroError("E-API-SCHEMA", detail="identificador de backup inválido")
        match = next(
            (
                payload
                for found, payload, _meta in self._backups(game_id, save.key)
                if found == backup_id
            ),
            None,
        )
        if match is None or fs.hash_file(match, algo="sha256") != backup_id:
            raise SteamZeroError("E-TX-STALE-PLAN", detail="o backup mudou; atualize a galeria")
        if save.path.parent.is_symlink():
            raise SteamZeroError("E-CONTENT-UNSAFE-PATH", detail="pasta de saves é um link")
        if _regular(save.path):
            self.snapshot(game_id, save, reason="before-restore")
        elif save.path.exists() or save.path.is_symlink():
            raise SteamZeroError("E-CONTENT-UNSAFE-PATH", detail="o save atual não é um arquivo")
        fs.copy_file_atomic(match, save.path)
        if fs.hash_file(save.path, algo="sha256") != backup_id:
            raise SteamZeroError("E-CONTENT-INCOMPLETE", detail="restauração do save divergente")
        return backup_id


def _safe_component(value: str, *, allow_empty: bool = False) -> bool:
    if not value:
        return allow_empty
    return value not in {".", ".."} and "/" not in value and "\0" not in value


def native_save_model(
    vault: NativeSaveVault, game_id: str, saves: list[NativeSaveFile]
) -> Mapping[str, Any]:
    """Public read model; locations are identified by key, never by path."""
    entries = []
    for save in saves:
        backups = vault.backups(game_id, save.key)
        if _regular(save.path):
            row = {**save.public(), "available": True}
        elif backups:
            # The game file is gone, but a verified copy can bring it back.
            row = {
                "key": save.key,
                "kind": save.kind,
                "folder": save.folder,
                "timestamp": None,
                "sizeBytes": 0,
                "available": False,
            }
        else:
            continue
        entries.append({**row, "backups": backups})
    return {
        "state": "ready" if entries else "empty",
        "entries": entries,
        "reason": ""
        if entries
        else "O jogo ainda não gravou um save próprio. Ele aparece após salvar dentro do jogo.",
    }
