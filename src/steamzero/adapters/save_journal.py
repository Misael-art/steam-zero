# SPDX-License-Identifier: GPL-3.0-or-later
"""Private annotations for the versions published by the session's save adapter."""

from __future__ import annotations

import hashlib
import json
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
    def _read(path: Path) -> tuple[dict[str, Any], str | None]:
        try:
            payload = read_portable_file(path, MAX_METADATA_BYTES)
        except FileNotFoundError:
            return {}, None
        value = json.loads(payload)
        if not isinstance(value, dict):
            raise ValueError("metadados de checkpoints ilegíveis")
        return value, hashlib.sha256(payload).hexdigest()

    def decorate(self, game_id: str, gallery: Mapping[str, Any]) -> dict[str, Any]:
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
            identity = _key(game_id, row["slot"], row["timestamp"])
            stored = annotations.get(identity, {})
            if not isinstance(stored, Mapping):
                stored = {}
            marker = stored.get("marker")
            note = stored.get("note")
            projected.append(
                {
                    **row,
                    "checkpointId": identity,
                    "favorite": stored.get("favorite") is True,
                    "marker": marker if marker in MARKERS else "",
                    "note": note[:MAX_NOTE] if isinstance(note, str) else "",
                }
            )
        return {**gallery, "entries": projected, "annotationsEditable": editable}

    def update(self, game_id: str, identity: str, values: Mapping[str, Any]) -> None:
        if not values or set(values) - {"favorite", "marker", "note"}:
            raise ValueError("campos inválidos para o checkpoint")
        if "favorite" in values and type(values["favorite"]) is not bool:
            raise ValueError("favorito inválido")
        if "marker" in values and values["marker"] not in MARKERS:
            raise ValueError("marcação inválida")
        note = values.get("note", "")
        if not isinstance(note, str) or len(note) > MAX_NOTE:
            raise ValueError("a nota deve ter até 500 caracteres")
        path = self._path(game_id)
        if self._root.is_symlink():
            raise OSError("diretório de anotações inválido")
        stored, digest = self._read(path)
        previous = stored.get(identity, {})
        if not isinstance(previous, dict):
            raise ValueError("metadados de checkpoint ilegíveis")
        stored[identity] = {**previous, **values}
        encoded = json.dumps(stored, ensure_ascii=False).encode()
        if len(encoded) > MAX_METADATA_BYTES:
            raise ValueError("limite de anotações deste jogo atingido")
        fs.write_atomic(path, encoded, expect_hash=digest, must_not_exist=digest is None)
