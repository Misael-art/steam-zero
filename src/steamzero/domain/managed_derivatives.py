# SPDX-License-Identifier: GPL-3.0-or-later
"""Relações declaradas entre origens e arquivos derivados da biblioteca."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from steamzero.core import fs
from steamzero.core.errors import SteamZeroError

_NAME = ".steamzero-derived.json"
_SUFFIX = ".steamzero-derived.json"
_HASH = re.compile(r"^[0-9a-f]{64}$")
_MAX_BYTES = 8 * 1024 * 1024


def manifest_path(primary: Path) -> Path:
    return primary.with_name("." + primary.name + _SUFFIX)


def _relative(root: Path, path: Path) -> str:
    try:
        relative = path.relative_to(root).as_posix()
        fs.validate_relative_entry(relative)
        return relative
    except (ValueError, SteamZeroError) as exc:
        raise SteamZeroError("E-CONTENT-UNSAFE-PATH", detail="caminho derivado inválido") from exc


def manifest_bytes(
    root: Path, primary: Path, owners: Sequence[Path], outputs: Mapping[Path, str]
) -> bytes:
    """Serializa caminhos relativos e hashes SHA-256 dos arquivos publicados."""
    body = {
        "schemaVersion": 1,
        "primary": _relative(root, primary),
        "owners": [_relative(root, owner) for owner in owners],
        "outputs": {_relative(root, path): digest for path, digest in outputs.items()},
    }
    return json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")


def _safe_path(root: Path, raw: str) -> Path:
    relative = fs.validate_relative_entry(raw)
    path = root / relative
    for parent in (path, *path.parents):
        if parent == root:
            break
        if parent.is_symlink():
            raise ValueError("symlink")
    if fs.resolve_within(root, path) != path:
        raise ValueError("caminho fora da raiz")
    return path


def read_manifest(root: Path, path: Path) -> dict[str, Any] | None:
    """Reconhece apenas grupos confinados à árvore derivada, com origens existentes."""
    try:
        derived = root / ".steamzero" / "derived"
        if not path.is_relative_to(derived) or path.is_symlink() or not path.is_file():
            return None
        _safe_path(root, _relative(root, path))
        if path.stat().st_size > _MAX_BYTES:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("schemaVersion") != 1:
            return None
        if not isinstance(data.get("owners"), list) or not data["owners"]:
            return None
        if not isinstance(data.get("outputs"), dict) or not data["outputs"]:
            return None
        primary = _safe_path(root, data["primary"])
        owners = [_safe_path(root, item) for item in data["owners"]]
        outputs = {_safe_path(root, item): digest for item, digest in data["outputs"].items()}
        if any(
            owner.is_relative_to(root / ".steamzero")
            or owner.is_relative_to(root / ".steamzero-quarantine")
            or not owner.exists()
            for owner in owners
        ):
            return None
        if primary not in outputs or (path.name != _NAME and path != manifest_path(primary)):
            return None
        if any(
            not output.is_relative_to(path.parent)
            or not output.is_relative_to(derived)
            or output == path
            or not output.is_file()
            or not isinstance(digest, str)
            or not _HASH.fullmatch(digest)
            for output, digest in outputs.items()
        ):
            return None
        return {"primary": primary, "owners": owners, "outputs": outputs, "manifest": path}
    except (OSError, ValueError, TypeError, KeyError, SteamZeroError, UnicodeError):
        return None


def discover(root: Path, *, safepoint: Callable[[], None] | None = None) -> list[dict[str, Any]]:
    derived = root / ".steamzero" / "derived"
    if not derived.is_dir() or any(p.is_symlink() for p in (derived, derived.parent)):
        return []
    groups = []
    for path in sorted(derived.rglob("*" + _SUFFIX)):
        if safepoint is not None:
            safepoint()
        group = read_manifest(root, path)
        if group is not None:
            groups.append(group)
    owners: dict[Path, int] = {}
    for group in groups:
        for path in group["outputs"]:
            owners[path] = owners.get(path, 0) + 1
    return [group for group in groups if all(owners[path] == 1 for path in group["outputs"])]


def verified_files(group: Mapping[str, Any]) -> list[Path]:
    """Confere o conteúdo novamente antes de permitir a quarentena do grupo."""
    outputs: Mapping[Path, str] = group["outputs"]
    for path, expected in outputs.items():
        if fs.hash_file(path, algo="sha256") != expected:
            raise SteamZeroError("E-TX-STALE-PLAN", detail=f"derivado mudou: {path}")
    return [*outputs, group["manifest"]]
