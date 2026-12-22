# SPDX-License-Identifier: GPL-3.0-or-later
"""Private annotations for the versions published by the session's save adapter."""

from __future__ import annotations

import hashlib
import json
import stat
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from steamzero.adapters.scene_studio import read_portable_file
from steamzero.core import fs

MARKERS = ("", "boss", "final", "challenge", "discovery", "checkpoint", "practice")
MAX_NOTE = 500
MAX_METADATA_BYTES = 512 * 1024


def _key(*parts: object) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


class SaveJournal:
    def __init__(self, root: Path) -> None:
        self._root = root

    def _path(self, game_id: str) -> Path:
        return self._root / (_key(game_id) + ".json")

    @staticmethod
    def legacy_identity(game_id: str, slot: int, timestamp: str) -> str:
        return _key(game_id, slot, timestamp)

    @classmethod
    def checkpoint_identity(cls, game_id: str, row: Mapping[str, Any]) -> str:
        revision = row.get("stateRevision")
        if isinstance(revision, str) and len(revision) == 64:
            return _key(game_id, row["slot"], row["timestamp"], revision)
        return cls.legacy_identity(game_id, row["slot"], row["timestamp"])

    @staticmethod
    def core_identity(path: Path | None) -> str | None:
        """Identify the installed core revision without reading the core binary."""
        if path is None:
            return None
        try:
            resolved = path.resolve(strict=True)
            info = resolved.stat()
            if not stat.S_ISREG(info.st_mode):
                return None
            return _key(
                str(resolved),
                info.st_dev,
                info.st_ino,
                info.st_size,
                info.st_mtime_ns,
                info.st_ctime_ns,
            )
        except OSError:
            return None

    @staticmethod
    def _read(path: Path) -> tuple[dict[str, Any], str | None]:
        try:
            payload = read_portable_file(path, MAX_METADATA_BYTES)
        except FileNotFoundError:
            return {}, None
        value = json.loads(payload)
        if not isinstance(value, dict):
            raise ValueError("metadados de checkpoints ilegíveis")
        return value, hashlib.blake2b(payload).hexdigest()

    def decorate(
        self, game_id: str, gallery: Mapping[str, Any], *, core_identity: str | None = None
    ) -> dict[str, Any]:
        entries = gallery.get("entries", [])
        if not entries:
            return dict(gallery)
        try:
            if self._root.is_symlink():
                raise OSError("diretório de anotações inválido")
            annotations, _digest = self._read(self._path(game_id))
            editable = True
        except (OSError, ValueError):
            annotations = {}
            editable = False
        projected = []
        for row in entries:
            legacy = self.legacy_identity(game_id, row["slot"], row["timestamp"])
            identity = self.checkpoint_identity(game_id, row)
            stored = annotations.get(identity, annotations.get(legacy, {}))
            if not isinstance(stored, Mapping):
                stored = {}
            marker = stored.get("marker")
            note = stored.get("note")
            seconds = stored.get("playtimeSeconds")
            saved_core = stored.get("coreIdentity")
            core_matches = core_identity is not None and saved_core == core_identity
            core_changed = (
                core_identity is not None and isinstance(saved_core, str) and not core_matches
            )
            projected.append(
                {
                    **row,
                    **({"compatibility": "native"} if core_matches else {}),
                    **(
                        {
                            "available": False,
                            "reason": "Checkpoint criado com outra revisão do núcleo.",
                        }
                        if core_changed
                        else {}
                    ),
                    "checkpointId": identity,
                    "favorite": stored.get("favorite") is True,
                    "marker": marker if marker in MARKERS else "",
                    "note": note[:MAX_NOTE] if isinstance(note, str) else "",
                    **(
                        {"playtimeSeconds": seconds}
                        if type(seconds) is int and 0 <= seconds < 2**31
                        else {}
                    ),
                }
            )
        return {
            **gallery,
            "entries": projected,
            "annotationsEditable": editable,
            **({"loadAvailable": False} if not any(r.get("available") for r in projected) else {}),
        }

    def update(
        self,
        game_id: str,
        identity: str,
        values: Mapping[str, Any],
        *,
        legacy_identity: str | None = None,
    ) -> None:
        if not values or set(values) - {"favorite", "marker", "note"}:
            raise ValueError("campos inválidos para o checkpoint")
        if "favorite" in values and type(values["favorite"]) is not bool:
            raise ValueError("favorito inválido")
        if "marker" in values and values["marker"] not in MARKERS:
            raise ValueError("marcação inválida")
        note = values.get("note", "")
        if not isinstance(note, str) or len(note) > MAX_NOTE:
            raise ValueError("a nota deve ter até 500 caracteres")
        self._update_record(game_id, identity, values, legacy_identity=legacy_identity)

    def record_playtime(
        self,
        game_id: str,
        row: Mapping[str, Any],
        seconds: int,
        *,
        core_identity: str | None = None,
    ) -> None:
        """Record observed active-session time for a verified file revision."""
        revision = row.get("stateRevision")
        if not isinstance(revision, str) or len(revision) != 64:
            raise ValueError("revisão do checkpoint indisponível")
        if type(seconds) is not int or not 0 <= seconds < 2**31:
            raise ValueError("tempo de sessão inválido")
        self._update_record(
            game_id,
            self.checkpoint_identity(game_id, row),
            {
                "playtimeSeconds": seconds,
                **({"coreIdentity": core_identity} if core_identity else {}),
            },
        )

    def _update_record(
        self,
        game_id: str,
        identity: str,
        values: Mapping[str, Any],
        *,
        legacy_identity: str | None = None,
    ) -> None:
        path = self._path(game_id)
        if self._root.is_symlink():
            raise OSError("diretório de anotações inválido")
        stored, digest = self._read(path)
        previous = stored.get(identity, stored.get(legacy_identity, {}) if legacy_identity else {})
        if not isinstance(previous, dict):
            raise ValueError("metadados de checkpoint ilegíveis")
        stored[identity] = {**previous, **values}
        if legacy_identity and legacy_identity != identity:
            stored.pop(legacy_identity, None)
        encoded = json.dumps(stored, ensure_ascii=False).encode()
        if len(encoded) > MAX_METADATA_BYTES:
            raise ValueError("limite de anotações deste jogo atingido")
        holding = None
        if digest is not None:
            holding = fs.ensure_private_child(self._root, ".holding")
        fs.write_atomic(
            path, encoded, expect_hash=digest, must_not_exist=digest is None, holding=holding
        )
