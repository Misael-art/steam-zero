# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Portable foreign-format dependencies for the Studio Journey archive."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from jsonschema import ValidationError

from steamzero.adapters.scene_studio import read_portable_file
from steamzero.adapters.theme_catalog import list_builtin_theme_ids
from steamzero.api import contracts
from steamzero.core import fs, transaction
from steamzero.core.errors import SteamZeroError
from steamzero.domain import theme_assets, theme_scene, theme_sources
from steamzero.domain.asset_recipes import validate_asset_source
from steamzero.domain.experience_journey import JourneyDocument
from steamzero.domain.theme_import_retrofe import SCENE_ID, _asset_references

DEPENDENCIES_ENTRY = "dependencies.json"
MAX_DEPENDENCIES = 32
MAX_DEPENDENCY_INDEX_BYTES = 2 * 1024 * 1024
MAX_DEPENDENCY_BLOBS = 256
MAX_DEPENDENCY_BLOB_BYTES = 8 * 1024 * 1024
_MAX_THEME_MANIFEST_BYTES = 256 * 1024
_DIGEST = re.compile(r"[a-f0-9]{64}")
_PORTABLE_LICENSES = frozenset({"CC0-1.0", "CC-BY-4.0", "CC-BY-SA-4.0"})
_EXTERNAL_REASONS = frozenset({"missing", "license", "incomplete", "budget"})


def _json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")


def encode_index(dependencies: list[dict[str, Any]]) -> bytes:
    return _json({"schemaVersion": 1, "dependencies": dependencies})


def _references(document: JourneyDocument) -> set[tuple[str, str]]:
    refs = set()
    for item in [*document.menus, *document.data["sessionStages"]]:
        appearance = item.get("appearance", {})
        if appearance.get("mode") == "imported-scene":
            refs.add(("retrofe", str(appearance["sceneId"])))
        elif appearance.get("mode") == "custom":
            refs.add(("es-de", str(appearance["themeId"])))
    return refs


def _targets(root: Path, kind: str, identity: str) -> dict[str, Path]:
    if kind == "retrofe":
        if identity.endswith(".assets"):
            raise ValueError("identidade RetroFE colide com a de um manifesto de recursos")
        return {
            "scene": root / "scenes" / f"{identity}.json",
            "manifest": root / "scenes" / f"{identity}.assets.json",
        }
    return {"manifest": root / "themes" / identity / "theme.json"}


def _read_document(path: Path, root: Path, limit: int) -> dict[str, Any]:
    if path.parent.resolve() != path.parent or root.is_symlink():
        raise ValueError("diretório da dependência não pode ser um link simbólico")
    raw = json.loads(read_portable_file(path, limit))
    if not isinstance(raw, dict):
        raise ValueError("documento da dependência inválido")
    return raw


def _validate_payload(
    kind: str, identity: str, payload: Any
) -> tuple[str, dict[str, tuple[str, int | None]]]:
    expected = {"scene", "manifest"} if kind == "retrofe" else {"manifest"}
    if not isinstance(payload, dict) or payload.keys() != expected:
        raise ValueError("documentos da dependência não correspondem ao formato")
    manifest = payload["manifest"]
    if (
        not isinstance(manifest, dict)
        or manifest.get("schemaVersion") != 1
        or not isinstance(manifest.get("assets"), dict)
        or len(manifest["assets"]) > MAX_DEPENDENCY_BLOBS
    ):
        raise ValueError("manifesto de dependência inválido")
    assets = manifest["assets"]
    if kind == "retrofe":
        scene = payload["scene"]
        try:
            contracts.validate(scene, "https://steamzero.org/schemas/ir-scene-v1.schema.json")
        except ValidationError as exc:
            raise ValueError("cena RetroFE viola o IR publicado") from exc
        origin = scene.get("origin", {})
        if (
            scene["id"] != identity
            or manifest.get("sceneId") != identity
            or manifest.keys() != {"schemaVersion", "sceneId", "sceneSha256", "origin", "assets"}
            or origin.get("family") != "retrofe"
            or manifest.get("origin") != origin
            or set(_asset_references(scene)) != assets.keys()
        ):
            raise ValueError("cena RetroFE e dependências divergem")
        license_id = origin.get("license")
    else:
        if (
            manifest.get("kind") != "steamzero-theme-v1"
            or manifest.get("id") != identity
            or not isinstance(manifest.get("name"), str)
            or not isinstance(manifest.get("version"), str)
            or "theme.xml" not in assets
            or set(manifest)
            - {
                "schemaVersion",
                "kind",
                "id",
                "name",
                "version",
                "author",
                "credits",
                "license",
                "homepage",
                "origin",
                "assets",
            }
            or len(_json(manifest)) > _MAX_THEME_MANIFEST_BYTES
        ):
            raise ValueError("manifesto ES-DE inválido")
        license_id = manifest.get("license")
    if not isinstance(license_id, str):
        raise ValueError("a dependência não declara licença")

    references: dict[str, tuple[str, int | None]] = {}
    for name, record in assets.items():
        relative = fs.validate_relative_entry(name)
        keys = {"path", "digest", "size"} if kind == "retrofe" else {"digest"}
        if (
            relative.as_posix() != name
            or len(relative.parts) > 16
            or len(name) > 256
            or relative.suffix.casefold() not in theme_assets.ALLOWED_SUFFIXES
            or not isinstance(record, dict)
            or record.keys() != keys
            or not isinstance(digest := record.get("digest"), str)
            or not _DIGEST.fullmatch(digest)
        ):
            raise ValueError("referência a recurso da dependência inválida")
        size = record.get("size")
        if kind == "retrofe" and (record["path"] != name or type(size) is not int or size <= 0):
            raise ValueError("tamanho ou caminho do recurso RetroFE inválido")
        references[name] = (digest, size)
    return license_id, references


def _blob_payload(store: theme_assets.ThemeAssetStore, digest: str, limit: int) -> bytes:
    path = store.blob_path(digest)
    if path.parent.resolve() != path.parent:
        raise ValueError("armazenamento de recursos usa link simbólico")
    return read_portable_file(path, limit)


def _validate_blob(name: str, digest: str, size: int | None, data: bytes) -> None:
    if (
        not data
        or (size is not None and len(data) != size)
        or fs.hash_bytes(data, algo="sha256") != digest
    ):
        raise ValueError("o conteúdo de uma dependência não confere com o SHA-256")
    suffix = Path(name).suffix.casefold()
    if suffix not in {".svg", ".xml"} and data.lstrip(b" \t\r\n\xef\xbb\xbf").startswith(b"<"):
        raise ValueError("conteúdo XML com extensão de outro formato")
    if suffix == ".svg":
        validate_asset_source(data)
    if suffix == ".xml":
        content = data.decode("utf-8").lower()
        if "<!doctype" in content or "<!entity" in content:
            raise ValueError("XML do pacote não pode declarar entidades ou DTD")


def collect(
    document: JourneyDocument, root: Path, available_bytes: int
) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
    """Export verified resources and declare the dependencies that stay external."""
    dependencies: list[dict[str, Any]] = []
    blobs: dict[str, bytes] = {}
    store = theme_assets.ThemeAssetStore(root / "theme-assets")
    curated = {source.id: source for source in theme_sources.bundled().entries}
    for kind, identity in sorted(_references(document)):
        row: dict[str, Any] = {"kind": kind, "id": identity}
        recognized = kind == "retrofe" or identity in curated
        if kind == "es-de" and identity in curated:
            row["catalogCommit"] = curated[identity].commit
        try:
            sources = _targets(root, kind, identity)
            manifest = _read_document(sources["manifest"], root, _MAX_THEME_MANIFEST_BYTES)
            assets = manifest.get("assets")
            if kind == "es-de" and (not isinstance(assets, dict) or "theme.xml" not in assets):
                continue
            recognized = True
            payload = {"manifest": manifest}
            if kind == "es-de":
                row.pop("catalogCommit", None)
                origin = manifest.get("origin")
                commit = origin.get("commit") if isinstance(origin, dict) else None
                if isinstance(commit, str) and re.fullmatch(r"[a-f0-9]{40}", commit):
                    row["catalogCommit"] = commit
            if kind == "retrofe":
                scene_bytes = read_portable_file(sources["scene"], MAX_DEPENDENCY_INDEX_BYTES)
                if manifest.get("sceneSha256") != fs.hash_bytes(scene_bytes, algo="sha256"):
                    raise ValueError("cena RetroFE mudou desde a importação")
                payload["scene"] = json.loads(scene_bytes)
            license_id, refs = _validate_payload(kind, identity, payload)
            if kind == "retrofe":
                manifest["sceneSha256"] = fs.hash_bytes(_json(payload["scene"]), algo="sha256")
            row.update(license=license_id, revision=fs.hash_bytes(_json(payload), algo="sha256"))
            pending: dict[str, bytes] = {}
            if license_id not in _PORTABLE_LICENSES:
                row.update(state="external", reason="license")
            else:
                pending_bytes = 0
                for name, (digest, size) in refs.items():
                    if digest not in blobs and digest not in pending:
                        room = available_bytes - pending_bytes
                        if room <= 0 or len(blobs) + len(pending) >= MAX_DEPENDENCY_BLOBS:
                            raise OverflowError
                        pending[digest] = _blob_payload(
                            store, digest, min(room, MAX_DEPENDENCY_BLOB_BYTES)
                        )
                        pending_bytes += len(pending[digest])
                    data = blobs[digest] if digest in blobs else pending[digest]
                    _validate_blob(name, digest, size, data)
                row.update(state="included", payload=payload)
                if len(encode_index([*dependencies, row])) > MAX_DEPENDENCY_INDEX_BYTES - 8192:
                    row.pop("payload")
                    raise OverflowError
                available_bytes -= pending_bytes
                blobs.update(pending)
        except FileNotFoundError:
            if not recognized:
                continue
            row.update(state="external", reason="missing")
        except OverflowError:
            row.update(state="external", reason="budget")
        except (OSError, ValueError, SteamZeroError, RecursionError):
            if not recognized:
                continue
            row.update(state="external", reason="incomplete")
        dependencies.append(row)
        if len(dependencies) > MAX_DEPENDENCIES:
            raise ValueError("a Jornada excede o limite de dependências do pacote")
    if len(encode_index(dependencies)) > MAX_DEPENDENCY_INDEX_BYTES:
        raise ValueError("o índice excede o limite de dependências do pacote")
    return dependencies, blobs


def reports(dependencies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {key: value for key, value in entry.items() if key != "payload"} for entry in dependencies
    ]


def validate(
    index: bytes, blobs: Mapping[str, bytes], document: JourneyDocument
) -> list[dict[str, Any]]:
    manifest = json.loads(index)
    if (
        not isinstance(manifest, dict)
        or manifest.keys() != {"schemaVersion", "dependencies"}
        or manifest["schemaVersion"] != 1
    ):
        raise ValueError("versão do índice de dependências inválida")
    dependencies = manifest["dependencies"]
    if not isinstance(dependencies, list) or not 1 <= len(dependencies) <= MAX_DEPENDENCIES:
        raise ValueError("índice de dependências inválido")
    refs = _references(document)
    seen: set[tuple[str, str]] = set()
    used_blobs: set[str] = set()
    for row in dependencies:
        if (
            not isinstance(row, dict)
            or set(row)
            - {"kind", "id", "state", "reason", "license", "revision", "payload", "catalogCommit"}
            or not isinstance(kind := row.get("kind"), str)
            or not isinstance(identity := row.get("id"), str)
            or not SCENE_ID.fullmatch(identity)
            or (kind, identity) not in refs
            or (kind, identity) in seen
        ):
            raise ValueError("dependência repetida ou sem referência na Jornada")
        seen.add((kind, identity))
        if row.get("state") == "external":
            if "payload" in row or row.get("reason") not in _EXTERNAL_REASONS:
                raise ValueError("referência externa inválida no pacote")
            continue
        if row.get("state") != "included" or "reason" in row:
            raise ValueError("estado inválido da dependência do pacote")
        payload = row.get("payload")
        if not isinstance(payload, dict):
            raise ValueError("documentos da dependência estão ausentes")
        license_id, assets = _validate_payload(kind, identity, payload)
        if (
            license_id not in _PORTABLE_LICENSES
            or row.get("license") != license_id
            or row.get("revision") != fs.hash_bytes(_json(payload), algo="sha256")
        ):
            raise ValueError("licença ou revisão da dependência não confere")
        if kind == "retrofe" and payload["manifest"].get("sceneSha256") != fs.hash_bytes(
            _json(payload["scene"]), algo="sha256"
        ):
            raise ValueError("revisão do manifesto RetroFE não confere")
        for name, (digest, size) in assets.items():
            if digest not in blobs:
                raise ValueError("o pacote não contém um recurso da dependência")
            _validate_blob(name, digest, size, blobs[digest])
            used_blobs.add(digest)
    if used_blobs != blobs.keys():
        raise ValueError("o pacote contém recursos sem referência em dependências")
    return dependencies


def restore(dependencies: list[dict[str, Any]], blobs: Mapping[str, bytes], root: Path) -> None:
    """Publish validated foreign documents together, preserving existing revisions."""
    included = [item for item in dependencies if item["state"] == "included"]
    if not included:
        return
    builtins = set(list_builtin_theme_ids())
    store = theme_assets.ThemeAssetStore(root / "theme-assets")
    retrofe = any(item["kind"] == "retrofe" for item in included)
    guard = (
        theme_scene.imported_scene_publication(create=True, root=root / "scenes")
        if retrofe
        else nullcontext()
    )
    with guard:
        writes: dict[Path, bytes] = {}
        for row in included:
            kind, identity = row["kind"], row["id"]
            if kind == "es-de" and identity in builtins:
                raise ValueError("a dependência conflita com um tema interno do SteamZero")
            targets = _targets(root, kind, identity)
            local: dict[str, dict[str, Any]] = {}
            payload = row["payload"]
            for key, target in targets.items():
                if target in writes:
                    raise ValueError("dependências disputam o mesmo arquivo")
                try:
                    local[key] = _read_document(target, root, MAX_DEPENDENCY_INDEX_BYTES)
                except FileNotFoundError:
                    continue
            if local:
                if kind == "retrofe" and local.keys() == targets.keys():
                    theme_scene.validate_imported_pair(
                        targets["scene"], targets["manifest"], identity
                    )
                    local["manifest"]["sceneSha256"] = fs.hash_bytes(
                        _json(local["scene"]), algo="sha256"
                    )
                if local != payload:
                    raise ValueError(f"já existe outra revisão de {identity}; a cópia foi recusada")
                continue
            if kind == "es-de" and targets["manifest"].parent.exists():
                raise ValueError(f"há dados preservados para {identity}; a cópia foi recusada")
            writes.update({target: _json(payload[key]) for key, target in targets.items()})
        for digest, data in blobs.items():
            target = store.blob_path(digest)
            if target.parent.resolve() != target.parent:
                raise ValueError("armazenamento de dependências usa link simbólico")
            try:
                fs.write_atomic(target, data, must_not_exist=True)
            except FileExistsError:
                if _blob_payload(store, digest, MAX_DEPENDENCY_BLOB_BYTES) != data:
                    raise ValueError(
                        "já existe um recurso diferente com o SHA-256 informado"
                    ) from None
        if writes:
            plan = transaction.plan_write_files(writes, root=root, kind="theme.dependencies.import")
            if any(item.fingerprint is not None for item in plan.preconditions):
                raise ValueError("outro processo publicou uma dependência durante a importação")
            transaction.apply(plan.plan_id, plan.confirm_token)
