# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Portable Studio scenes in the existing Journey ZIP format."""

from __future__ import annotations

import re
import secrets
import stat
import zlib
from io import BytesIO
from typing import Any
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from steamzero.adapters.scene_studio import (
    PORTABLE_SCENE_BYTES,
    PORTABLE_SCENE_MASTERS,
    PORTABLE_SCENE_PROJECTS,
    SceneStudioService,
    portable_project,
    validate_portable_master,
)
from steamzero.domain import scene_authoring as sa
from steamzero.domain.experience_journey import MAX_DOCUMENT_BYTES, JourneyDocument, JourneyStore

_EXPERIENCE = "experience.json"
_PROJECT = re.compile(r"scenes/([a-z0-9]+(?:[.-][a-z0-9]+)+)\.scene\.json")
_MASTER = re.compile(r"masters/([0-9a-f]{64})")
MAX_STUDIO_PACKAGE_BYTES = PORTABLE_SCENE_BYTES + MAX_DOCUMENT_BYTES + 65536


def _references(document: JourneyDocument) -> dict[str, set[str]]:
    references: dict[str, set[str]] = {}
    for menu in document.menus:
        appearance = menu.get("appearance", {})
        if appearance.get("mode") == "authored-scene":
            references.setdefault(appearance["projectId"], set()).add(appearance["sceneId"])
    return references


def export_bundle(
    document: JourneyDocument, scene_studio: SceneStudioService
) -> tuple[bytes, list[str]]:
    references = _references(document)
    if not references:
        return JourneyStore.export_copy(document), [_EXPERIENCE]
    projects, masters = scene_studio.export_projects(references)
    buffer = BytesIO()
    with ZipFile(buffer, mode="w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(_EXPERIENCE, document.serialize())
        for project_id, payload in projects.items():
            archive.writestr(f"scenes/{project_id}.scene.json", payload)
        for media_id, payload in masters.items():
            archive.writestr(f"masters/{media_id}", payload, compress_type=ZIP_STORED)
        contents = archive.namelist()
    if buffer.tell() > MAX_STUDIO_PACKAGE_BYTES:
        raise ValueError("pacote do Studio excede o limite compactado")
    return buffer.getvalue(), contents


def _read_bundle(bundle: bytes) -> tuple[bytes, dict[str, bytes], dict[str, bytes]]:
    if len(bundle) > MAX_STUDIO_PACKAGE_BYTES:
        raise ValueError("pacote do Studio excede o limite compactado")
    document = b""
    projects: dict[str, bytes] = {}
    masters: dict[str, bytes] = {}
    remaining = PORTABLE_SCENE_BYTES
    seen: set[str] = set()
    try:
        with ZipFile(BytesIO(bundle), mode="r") as archive:
            entries = archive.infolist()
            if len(entries) > 1 + PORTABLE_SCENE_PROJECTS + PORTABLE_SCENE_MASTERS:
                raise ValueError("pacote do Studio excede o limite de entradas")
            for entry in entries:
                name = entry.filename
                if (
                    name in seen
                    or name != entry.orig_filename
                    or stat.S_IFMT(entry.external_attr >> 16) not in {0, stat.S_IFREG}
                    or entry.flag_bits & 1
                    or entry.compress_type not in {ZIP_STORED, ZIP_DEFLATED}
                ):
                    raise ValueError("entrada não permitida no pacote do Studio")
                seen.add(name)
                if name == _EXPERIENCE:
                    limit = MAX_DOCUMENT_BYTES
                elif _PROJECT.fullmatch(name) and len(projects) < PORTABLE_SCENE_PROJECTS:
                    limit = min(sa.MAX_DOCUMENT_BYTES, remaining)
                elif _MASTER.fullmatch(name) and len(masters) < PORTABLE_SCENE_MASTERS:
                    limit = min(sa.MAX_MASTER_BYTES, remaining)
                else:
                    raise ValueError("entrada não publicada no pacote do Studio")
                if entry.file_size > limit:
                    raise ValueError("entrada do pacote do Studio excede o limite")
                with archive.open(entry) as stream:
                    data = stream.read(limit + 1)
                if len(data) != entry.file_size:
                    raise ValueError("entrada do pacote do Studio está incompleta")
                if name == _EXPERIENCE:
                    document = data
                else:
                    remaining -= len(data)
                    if name.startswith("scenes/"):
                        project_id = name.removeprefix("scenes/").removesuffix(".scene.json")
                        projects[project_id] = data
                    else:
                        masters[name.removeprefix("masters/")] = data
    except (BadZipFile, EOFError, zlib.error) as exc:
        raise ValueError("pacote do Studio inválido") from exc
    return document, projects, masters


def import_bundle(
    bundle: bytes, scene_studio: SceneStudioService, *, copy_id: str, copy_name: str
) -> tuple[JourneyDocument, list[str], list[str]]:
    payload, projects, masters = _read_bundle(bundle)
    if not projects and not masters:
        legacy = JourneyStore.import_copy(bundle, copy_id=copy_id, copy_name=copy_name)
        return legacy, [_EXPERIENCE], sorted(_references(legacy))

    original = JourneyDocument.parse(payload)
    references = _references(original)
    if set(references) != projects.keys():
        raise ValueError("os projetos do pacote não correspondem às cenas da Jornada")
    ids = {
        project_id: f"org.steamzero.scene-copy-{secrets.token_hex(12)}" for project_id in projects
    }
    expected_masters: set[str] = set()
    copies: dict[str, bytes] = {}
    for project_id, payload in projects.items():
        document = portable_project(payload)
        if not references[project_id] <= {scene["id"] for scene in document["scenes"]}:
            raise ValueError("o projeto do pacote não contém uma cena referenciada pela Jornada")
        for master in document["masters"]:
            media_id = master["id"]
            if media_id not in masters:
                raise ValueError("o pacote está sem um original referenciado pela cena")
            validate_portable_master(master, masters[media_id])
            expected_masters.add(media_id)
        copies[ids[project_id]] = sa.serialize(document)
    if expected_masters != masters.keys():
        raise ValueError("o pacote contém originais sem referência")

    raw: dict[str, Any] = dict(original.data)
    raw.update(id=copy_id, name=copy_name)
    for menu in raw["menus"]:
        appearance = menu.get("appearance", {})
        if appearance.get("mode") == "authored-scene":
            appearance["projectId"] = ids[appearance["projectId"]]
    copied = JourneyDocument.parse(raw)
    scene_studio.import_projects(copies, masters)
    contents = [
        _EXPERIENCE,
        *(f"scenes/{project_id}.scene.json" for project_id in sorted(projects)),
        *(f"masters/{media_id}" for media_id in sorted(masters)),
    ]
    return copied, contents, []
