# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Empacotamento derivado e não destrutivo de instalações Vita3K."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
import unicodedata
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from steamzero.adapters.discovery.vita_sfo import read_vita_metadata
from steamzero.core import fs
from steamzero.core.errors import SteamZeroError
from steamzero.domain import managed_derivatives

_TITLE_ID_RE = re.compile(r"^[A-Z]{4}[0-9]{5}$")
_FORBIDDEN_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_PACKAGE_SPACE_MARGIN = 8 * 1024**2
_ZIP_MEMBER_OVERHEAD_ESTIMATE = 1024


@dataclass(frozen=True)
class VitaPackagePlan:
    source_app: Path
    destination: Path
    title: str
    title_id: str
    files: int
    source_bytes: int
    estimated_output_bytes: int
    required_space_bytes: int
    existing: bool = False


def canonical_vita_filename(title: str, title_id: str) -> str:
    """Nome editorial estável, mantendo o Title ID como identidade técnica."""
    normalized_title = unicodedata.normalize("NFC", " ".join(title.split()))
    normalized_title = _FORBIDDEN_FILENAME_CHARS.sub("-", normalized_title)
    normalized_title = normalized_title.rstrip(" .") or "PlayStation Vita game"
    normalized_id = title_id.strip().upper()
    if _TITLE_ID_RE.fullmatch(normalized_id) is None:
        raise SteamZeroError("E-CONTENT-INCOMPLETE", detail="Title ID Vita inválido")
    return f"{normalized_title} [{normalized_id}].zip"


def _validate_app(source_app: Path, title_id: str) -> tuple[str, tuple[Path, ...], int]:
    if source_app.is_symlink() or not source_app.is_dir():
        raise SteamZeroError("E-CONTENT-UNSAFE-PATH", detail="app Vita3K inválido")
    if _TITLE_ID_RE.fullmatch(source_app.name) is None:
        raise SteamZeroError("E-CONTENT-INCOMPLETE", detail="pasta Vita3K sem Title ID")
    normalized_id = title_id.strip().upper()
    if source_app.name != normalized_id:
        raise SteamZeroError("E-CONTENT-INCOMPLETE", detail="pasta e Title ID divergem")
    required = (source_app / "sce_sys" / "param.sfo", source_app / "eboot.bin")
    if any(item.is_symlink() or not item.is_file() for item in required):
        raise SteamZeroError("E-CONTENT-INCOMPLETE", detail="app Vita3K sem param.sfo/eboot.bin")
    files: list[Path] = []
    for path in sorted(source_app.rglob("*"), key=lambda item: item.as_posix().casefold()):
        if path.is_symlink():
            raise SteamZeroError("E-CONTENT-UNSAFE-PATH", detail=f"symlink na app Vita3K: {path}")
        if path.is_file():
            files.append(path)
    source_bytes = sum(path.stat().st_size for path in files)
    return normalized_id, tuple(files), source_bytes


def plan_vita_package(
    source_app: Path, *, title: str, title_id: str, derived_root: Path, allow_existing: bool = False
) -> VitaPackagePlan:
    """Valida uma app Vita3K e calcula seu destino gerenciado, sem escrever."""
    normalized_id, files, source_bytes = _validate_app(source_app, title_id)
    destination = derived_root / canonical_vita_filename(title, normalized_id)
    if destination.is_symlink() or (destination.exists() and not destination.is_file()):
        raise SteamZeroError("E-CONTENT-UNSAFE-PATH", detail="destino Vita derivado inválido")
    if destination.is_file() and not allow_existing:
        raise SteamZeroError("E-TX-STALE-PLAN", detail="pacote Vita derivado já existe")
    estimated_output_bytes = source_bytes + len(files) * _ZIP_MEMBER_OVERHEAD_ESTIMATE
    required_space_bytes = estimated_output_bytes + _PACKAGE_SPACE_MARGIN
    return VitaPackagePlan(
        source_app,
        destination,
        title,
        normalized_id,
        len(files),
        source_bytes,
        estimated_output_bytes,
        required_space_bytes,
        destination.is_file(),
    )


def _verify_existing(
    plan: VitaPackagePlan, files: tuple[Path, ...], safepoint: Callable[[], None] | None
) -> str:
    """Confere nomes e SHA-256 de cada membro antes de associar um ZIP existente."""
    expected = {path.relative_to(plan.source_app).as_posix(): path for path in files}
    try:
        original_hash = fs.hash_file(plan.destination, algo="sha256")
        with zipfile.ZipFile(plan.destination) as archive:
            entries = archive.infolist()
            if len(entries) != len(expected) or {entry.filename for entry in entries} != set(
                expected
            ):
                raise ValueError("membros divergentes")
            for entry in entries:
                if safepoint is not None:
                    safepoint()
                source = expected[entry.filename]
                if entry.file_size != source.stat().st_size:
                    raise ValueError("tamanho divergente")
                hasher = hashlib.sha256()
                with archive.open(entry) as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        hasher.update(chunk)
                digest = hasher.hexdigest()
                if digest != fs.hash_file(source, algo="sha256"):
                    raise ValueError("conteúdo divergente")
        if fs.hash_file(plan.destination, algo="sha256") != original_hash:
            raise ValueError("ZIP mudou durante a verificação")
        return original_hash
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError) as exc:
        raise SteamZeroError(
            "E-TX-STALE-PLAN", detail=f"ZIP Vita existente não confere: {exc}"
        ) from exc


def package_vita_app(
    plan: VitaPackagePlan,
    *,
    library_root: Path | None = None,
    safepoint: Callable[[], None] | None = None,
) -> dict[str, object]:
    """Cria ZIP Vita3K em staging local e publica atomicamente o derivado.

    O ZIP contém o conteúdo da app na raiz (não ``app/<Title ID>/``), que é o
    mesmo contrato observado nos cinco archives Vita existentes. A origem só é
    lida e nunca é renomeada, apagada ou alterada.
    """
    if library_root is not None:
        for path in (plan.source_app, plan.destination):
            if (
                not path.is_relative_to(library_root)
                or fs.resolve_within(library_root, path) != path
            ):
                raise SteamZeroError("E-CONTENT-UNSAFE-PATH", detail="caminho Vita mudou")
            if any(
                parent.is_symlink()
                for parent in (path, *path.parents)
                if parent.is_relative_to(library_root)
            ):
                raise SteamZeroError("E-CONTENT-UNSAFE-PATH", detail="symlink no caminho Vita")
    normalized_id, files, source_bytes = _validate_app(plan.source_app, plan.title_id)
    if (
        normalized_id != plan.title_id
        or len(files) != plan.files
        or source_bytes != plan.source_bytes
    ):
        raise SteamZeroError("E-TX-STALE-PLAN", detail="app Vita3K mudou desde o plano")
    if plan.existing:
        if plan.destination.is_symlink() or not plan.destination.is_file():
            raise SteamZeroError("E-TX-STALE-PLAN", detail="ZIP Vita existente mudou")
        digest = _verify_existing(plan, files, safepoint)
        if library_root is not None:
            _write_relation(plan, library_root, expected_hash=digest)
        return {
            "status": "verified",
            "destination": str(plan.destination),
            "titleId": plan.title_id,
        }
    if fs.free_space(plan.destination.parent) < plan.required_space_bytes:
        raise SteamZeroError(
            "E-STORAGE-SPACE",
            detail=(
                f"necessários ~{plan.required_space_bytes} bytes livres em "
                f"{plan.destination.parent}"
            ),
        )
    fs.ensure_dir(plan.destination.parent)
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{plan.destination.name}.", suffix=".tmp", dir=plan.destination.parent
    )
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in files:
                if safepoint is not None:
                    safepoint()
                archive.write(path, path.relative_to(plan.source_app).as_posix())
        fs.move_file_noreplace(temporary, plan.destination)
    finally:
        fs.remove_file(temporary)
    with zipfile.ZipFile(plan.destination) as archive:
        names = set(archive.namelist())
        if "sce_sys/param.sfo" not in names or "eboot.bin" not in names:
            raise SteamZeroError("E-CONTENT-INCOMPLETE", detail="ZIP Vita derivado incompleto")
    if library_root is not None:
        _write_relation(plan, library_root)
    return {
        "status": "materialized",
        "destination": str(plan.destination),
        "title": plan.title,
        "titleId": plan.title_id,
        "files": plan.files,
    }


def _write_relation(
    plan: VitaPackagePlan, library_root: Path, *, expected_hash: str | None = None
) -> None:
    digest = fs.hash_file(plan.destination, algo="sha256")
    if expected_hash is not None and digest != expected_hash:
        raise SteamZeroError("E-TX-STALE-PLAN", detail="ZIP Vita mudou antes de vincular")
    content = managed_derivatives.manifest_bytes(
        library_root,
        plan.destination,
        [plan.source_app],
        {plan.destination: digest},
    )
    path = managed_derivatives.manifest_path(plan.destination)
    if path.exists() or path.is_symlink():
        existing = managed_derivatives.read_manifest(library_root, path)
        if existing is None or existing["owners"] != [plan.source_app]:
            raise SteamZeroError("E-TX-STALE-PLAN", detail="vínculo Vita existente diverge")
        managed_derivatives.verified_files(existing)
        return
    fs.write_atomic(path, content, must_not_exist=True)


def plan_from_app(
    source_app: Path, *, derived_root: Path, allow_existing: bool = False
) -> VitaPackagePlan:
    """Deriva título e identidade do SFO antes de calcular o pacote."""
    metadata = read_vita_metadata(source_app)
    if metadata.identity is None or not metadata.title:
        raise SteamZeroError("E-CONTENT-INCOMPLETE", detail=metadata.diagnosis)
    return plan_vita_package(
        source_app,
        title=metadata.title,
        title_id=metadata.identity.value,
        derived_root=derived_root,
        allow_existing=allow_existing,
    )
