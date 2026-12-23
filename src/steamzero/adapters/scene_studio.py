# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Studio sessions for direct scene authoring, backed by ``scene_authoring``.

Media is read from a path the author picked (canonical library or an
accessible folder); bytes are hashed into a master and never rewritten. The
original file is copied once into the project's master store so a reopened
project can verify integrity even if the source later moves.
"""

from __future__ import annotations

import os
import re
import secrets
import stat
import struct
import threading
import wave
from collections.abc import Callable, Mapping
from io import BytesIO
from pathlib import Path
from typing import Any

from steamzero.core import fs
from steamzero.core.errors import SteamZeroError
from steamzero.domain import scene_authoring as sa
from steamzero.domain.platforms import PlatformRegistry

_PROJECT_ID = re.compile(r"^[a-z0-9]+(?:[.-][a-z0-9]+)+$")
PORTABLE_SCENE_BYTES = 36 * 1024 * 1024
PORTABLE_SCENE_PROJECTS = 32
PORTABLE_SCENE_MASTERS = 128


def read_portable_file(path: Path, limit: int) -> bytes:
    """Read a selected file with a hard cap and without following a link."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise sa.SceneAuthoringError("arquivo do pacote excede o limite ou não é regular")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise sa.SceneAuthoringError("arquivo do pacote excede o limite")
    return data


def portable_project(payload: bytes) -> dict[str, Any]:
    try:
        document = sa.parse(payload)
        for master in document["masters"]:
            source = str(master.get("sourceRef", "")).replace(chr(92), "/")
            master["sourceRef"] = source.rsplit("/", 1)[-1]
        return document
    except (AttributeError, OverflowError, TypeError) as exc:
        raise sa.SceneAuthoringError("projeto do pacote inválido") from exc


def validate_portable_master(master: Mapping[str, Any], payload: bytes) -> None:
    if len(payload) != int(master["bytes"]) or sa.master_id(payload) != master["id"]:
        raise sa.SceneAuthoringError("identidade ou tamanho do original não confere")
    try:
        actual = sniff_master(payload)
    except struct.error as exc:
        raise sa.SceneAuthoringError("original do pacote incompleto") from exc
    if actual != (master["mediaType"], int(master["width"]), int(master["height"])):
        raise sa.SceneAuthoringError("tipo ou dimensões do original não conferem")


def sniff_image(payload: bytes) -> tuple[str, int, int]:
    """Return media type and pixel size from the file header, or refuse."""
    if payload.startswith(b"\x89PNG\r\n\x1a\n") and payload[12:16] == b"IHDR":
        width, height = struct.unpack(">II", payload[16:24])
        return "image/png", width, height
    if payload[:4] == b"RIFF" and payload[8:12] == b"WEBP":
        chunk = payload[12:16]
        if chunk == b"VP8X":
            width = 1 + int.from_bytes(payload[24:27], "little")
            height = 1 + int.from_bytes(payload[27:30], "little")
            return "image/webp", width, height
        if chunk == b"VP8 ":
            width, height = struct.unpack("<HH", payload[26:30])
            return "image/webp", width & 0x3FFF, height & 0x3FFF
        if chunk == b"VP8L":
            bits = int.from_bytes(payload[21:25], "little")
            return "image/webp", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if payload[:2] == b"\xff\xd8":
        index = 2
        while index + 9 < len(payload):
            if payload[index] != 0xFF:
                index += 1
                continue
            marker = payload[index + 1]
            length = struct.unpack(">H", payload[index + 2 : index + 4])[0]
            if marker in {0xC0, 0xC1, 0xC2, 0xC3}:
                height, width = struct.unpack(">HH", payload[index + 5 : index + 9])
                return "image/jpeg", width, height
            index += 2 + length
    raise sa.SceneAuthoringError("formato de imagem não permitido (PNG, JPEG ou WebP)")


def sniff_master(payload: bytes) -> tuple[str, int, int]:
    """Identify a supported local source without invoking a decoder or re-encoding it."""
    if payload[:4] in {b"\x00\x01\x00\x00", b"OTTO"}:
        return _sniff_font(payload), 0, 0
    if payload.startswith(b"RIFF") and payload[8:12] == b"WAVE":
        try:
            with wave.open(BytesIO(payload), "rb") as stream:
                frames = stream.getnframes()
                frame_bytes = stream.getnchannels() * stream.getsampwidth()
                if frames <= 0 or len(stream.readframes(frames)) != frames * frame_bytes:
                    raise sa.SceneAuthoringError("WAV PCM vazio ou incompleto")
        except (wave.Error, EOFError) as exc:
            raise sa.SceneAuthoringError("o áudio precisa ser um arquivo WAV PCM válido") from exc
        return "audio/wav", 0, 0
    if (
        len(payload) >= 16
        and payload[4:8] == b"ftyp"
        and 16 <= int.from_bytes(payload[:4], "big") <= len(payload)
        and payload[8:12] in {b"isom", b"iso2", b"mp41", b"mp42", b"avc1", b"M4V ", b"dash"}
    ):
        return "video/mp4", 0, 0
    if payload.startswith(b"\x1a\x45\xdf\xa3") and b"\x42\x82\x84webm" in payload[:4096]:
        return "video/webm", 0, 0
    try:
        return sniff_image(payload)
    except sa.SceneAuthoringError as exc:
        raise sa.SceneAuthoringError("use PNG, JPEG, WebP, WAV PCM, MP4, WebM, TTF ou OTF") from exc


def _sniff_font(payload: bytes) -> str:
    """Check the single-font SFNT directory before handing bytes to Qt."""
    if len(payload) < 12:
        raise sa.SceneAuthoringError("cabeçalho da fonte incompleto")
    count = int.from_bytes(payload[4:6], "big")
    end = 12 + 16 * count
    if not 1 <= count <= 128 or end > len(payload):
        raise sa.SceneAuthoringError("diretório de tabelas da fonte inválido")
    tables: dict[bytes, tuple[int, int]] = {}
    for tag, _, offset, length in struct.iter_unpack(">4sIII", payload[12:end]):
        if tag in tables or offset < end or offset % 4 or offset + length > len(payload):
            raise sa.SceneAuthoringError("tabela da fonte inválida ou fora do arquivo")
        tables[tag] = (offset, length)
    required = {
        b"cmap": 4,
        b"head": 54,
        b"hhea": 36,
        b"hmtx": 4,
        b"maxp": 6,
        b"name": 6,
        b"OS/2": 68,
        b"post": 32,
    }
    if any(tag not in tables or tables[tag][1] < limit for tag, limit in required.items()):
        raise sa.SceneAuthoringError("a fonte não tem as tabelas obrigatórias")
    start, _ = tables[b"head"]
    if payload[start + 12 : start + 16] != b"\x5f\x0f\x3c\xf5":
        raise sa.SceneAuthoringError("assinatura interna da fonte inválida")
    start, _ = tables[b"maxp"]
    if payload[start + 4 : start + 6] == b"\x00\x00":
        raise sa.SceneAuthoringError("fonte sem glifos")
    if payload[:4] == b"OTTO":
        if not any(tag in tables and tables[tag][1] >= 4 for tag in (b"CFF ", b"CFF2")):
            raise sa.SceneAuthoringError("fonte OpenType sem contornos")
        return "font/otf"
    if any(tag not in tables or not tables[tag][1] for tag in (b"glyf", b"loca")):
        raise sa.SceneAuthoringError("fonte TrueType sem contornos")
    return "font/ttf"


class SceneStudioService:
    """Transactional scene-authoring sessions persisted under ``root``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._sessions: dict[str, tuple[str, sa.SceneAuthoringSession]] = {}
        # Sessions opened while an older draft exists must not overwrite it
        # before the author restores or discards that draft.
        self._draft_pending: set[str] = set()
        # Monotonic per-session revision, in processing order: clients apply a
        # snapshot only if it is not older than the one they already show.
        self._revisions: dict[str, int] = {}
        self._lock = threading.RLock()

    def _project_path(self, project_id: str) -> Path:
        if not _PROJECT_ID.match(project_id):
            raise sa.SceneAuthoringError("ID de projeto inválido")
        return self.root / f"{project_id}.scene.json"

    def _masters_dir(self) -> Path:
        return self.root / "masters"

    def _draft_path(self, project_id: str) -> Path:
        return self._project_path(project_id).with_name(f"{project_id}.scene.draft.json")

    def _read_draft(self, project_id: str) -> dict[str, Any] | None:
        try:
            return sa.load(self._draft_path(project_id))
        except FileNotFoundError:
            return None
        except (OSError, sa.SceneAuthoringError):
            return None

    def _write_draft(self, token: str) -> str:
        """Persist the in-memory revision; never fails the edit that produced it."""
        project_id, session = self._get(token)
        if token in self._draft_pending:
            return "blocked"
        try:
            if session.dirty:
                fs.ensure_dir(self.root)
                sa.save(self._draft_path(project_id), session.document)
            else:
                fs.remove_file(self._draft_path(project_id))
        except (OSError, sa.SceneAuthoringError):
            return "failed"
        return "saved" if session.dirty else "none"

    def create(self, project_id: str, name: str) -> dict[str, Any]:
        if self._project_path(project_id).exists():
            raise sa.SceneAuthoringError("projeto já existe; abra-o para continuar a edição")
        return self._open(project_id, sa.SceneAuthoringSession(sa.new_document(name)))

    def load(self, project_id: str) -> dict[str, Any]:
        path = self._project_path(project_id)
        draft = self._read_draft(project_id)
        if not path.exists() and draft is not None:
            # Never saved, but a draft survived: reopen an empty revision and
            # offer the draft, so recovery is an explicit, undoable choice.
            return self._open(project_id, sa.SceneAuthoringSession(sa.new_document()))
        document = sa.load(path)
        return self._open(project_id, sa.SceneAuthoringSession(document))

    def saved_revision(self, project_id: str) -> bytes:
        if self.root.is_symlink() or self._masters_dir().is_symlink():
            raise sa.SceneAuthoringError("armazenamento de cenas indisponível")
        return read_portable_file(self._project_path(project_id), sa.MAX_DOCUMENT_BYTES)

    def _open(self, project_id: str, session: sa.SceneAuthoringSession) -> dict[str, Any]:
        token = secrets.token_urlsafe(18)
        with self._lock:
            self._sessions[token] = (project_id, session)
            draft = self._read_draft(project_id)
            if draft is not None and draft != session.document:
                self._draft_pending.add(token)
        return self.snapshot(token)

    def _get(self, token: str) -> tuple[str, sa.SceneAuthoringSession]:
        found = self._sessions.get(token)
        if found is None:
            raise sa.SceneAuthoringError("sessão de cena não existe ou expirou")
        return found

    def snapshot(self, token: str) -> dict[str, Any]:
        with self._lock:
            project_id, session = self._get(token)
            document = session.document
            draft = self._read_draft(project_id)
            media = session.media_report(self._locate)
            layers = session.layers()
            tree = session.layer_tree()
            group_id = tree["selectedGroupId"]
            self._revisions[token] = self._revisions.get(token, 0) + 1
            return {
                "sessionId": token,
                "revision": self._revisions[token],
                "projectId": project_id,
                "sceneId": session.scene_id,
                "selection": list(session.selection),
                "layerTree": tree,
                "groupBounds": {
                    aspect: session.group_bounds(group_id, aspect) for aspect in sa.ASPECTS
                }
                if group_id
                else {},
                "document": document,
                "authoringControls": sa.authoring_controls(),
                "assetPlatforms": [
                    {"id": entry.id, "name": entry.name}
                    for entry in PlatformRegistry.bundled().list()
                ],
                "assetCategoriesById": {
                    master["id"]: master.get("category")
                    or sa.media_category(
                        master["mediaType"], master.get("sourceRef") or master.get("name") or ""
                    )
                    for master in document["masters"]
                },
                "layerEffects": {
                    layer["id"]: sa.recipe_effects(layer["recipe"])
                    for layer in layers
                    if layer["kind"] == "image"
                },
                "anchoredGeometry": {
                    layer["id"]: {
                        aspect: sa.effective_geometry(layer, aspect)
                        for aspect in sa.ASPECTS
                        if aspect != sa.BASE_ASPECT
                    }
                    for layer in layers
                    if layer.get("anchor")
                },
                "media": media,
                "history": {"canUndo": session.can_undo, "canRedo": session.can_redo},
                "dirty": session.dirty,
                "saved": self._project_path(project_id).exists(),
                "clipboard": session.clipboard_size,
                "draft": {
                    "available": draft is not None and draft != session.document,
                    "pending": token in self._draft_pending,
                },
                "masterRoot": str(self._masters_dir()),
                "compiledWheels": self._compiled_wheels(session, self._verified_sources(media)),
            }

    def _verified_sources(self, media: list[dict[str, str]]) -> dict[str, str]:
        return {
            report["mediaId"]: self.master_path(report["mediaId"]).absolute().as_uri()
            for report in media
            if report["status"] == "available"
        }

    def _compiled_wheels(
        self, session: sa.SceneAuthoringSession, sources: Mapping[str, str]
    ) -> dict[str, Any]:
        """Wheels of the open scene resolved by the same compiler the Launcher reads."""
        return {
            str(layer["id"]): sa.compile_wheel(layer, lambda media_id: sources.get(media_id, ""))
            for layer in session.layers()
            if layer["kind"] == "wheel"
        }

    def _locate(self, master: Mapping[str, Any]) -> bytes | None:
        stored = self._masters_dir() / str(master["id"])
        try:
            if self._masters_dir().is_symlink():
                return None
            return read_portable_file(stored, sa.MAX_MASTER_BYTES)
        except (OSError, sa.SceneAuthoringError):
            return None

    def import_media(self, token: str, source: Path, *, origin: str) -> dict[str, Any]:
        with self._lock:
            _project, session = self._get(token)
            if origin not in {"library", "folder"}:
                raise sa.SceneAuthoringError("origem precisa ser biblioteca ou pasta")
            try:
                payload = read_portable_file(source, sa.MAX_MASTER_BYTES)
            except OSError as exc:
                raise sa.SceneAuthoringError("mídia indisponível ou movida") from exc
            media_type, width, height = sniff_master(payload)
            stored = self.master_path(sa.master_id(payload))

            def persist() -> None:
                if self.root.is_symlink() or self._masters_dir().is_symlink():
                    raise sa.SceneAuthoringError("armazenamento de mídias indisponível")
                try:
                    fs.write_atomic(stored, payload, must_not_exist=True)
                except FileExistsError:
                    if read_portable_file(stored, sa.MAX_MASTER_BYTES) != payload:
                        raise sa.SceneAuthoringError("original local em conflito") from None

            media_id = session.import_master(
                payload,
                name=source.stem,
                media_type=media_type,
                width=width,
                height=height,
                origin=origin,
                source_ref=source.name,
                category=sa.media_category(
                    media_type,
                    source.name,
                    tuple(parent.name for parent in source.parents[:4]),
                ),
                persist=persist,
            )
            draft_status = self._write_draft(token)
            result = self.snapshot(token)
            result["mediaId"] = media_id
            result["draftWrite"] = draft_status
            return result

    def master_path(self, media_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{64}", media_id):
            raise sa.SceneAuthoringError("ID de mídia inválido")
        return self._masters_dir() / media_id

    def restore_media(self, token: str, media_id: str, source: Path) -> dict[str, Any]:
        """Restore the exact master bytes without editing the document or its history."""
        with self._lock:
            _project, session = self._get(token)
            target = self.master_path(media_id)
            master = next(
                (row for row in session.document["masters"] if row["id"] == media_id), None
            )
            if master is None:
                raise sa.SceneAuthoringError("o original não pertence a este projeto")
            if self.root.is_symlink() or target.parent.is_symlink():
                raise sa.SceneAuthoringError("armazenamento de mídias indisponível")
            try:
                data = read_portable_file(source, sa.MAX_MASTER_BYTES)
            except OSError as exc:
                raise sa.SceneAuthoringError("não foi possível ler o arquivo escolhido") from exc
            validate_portable_master(master, data)
            try:
                previous = read_portable_file(target, sa.MAX_MASTER_BYTES)
            except FileNotFoundError:
                fs.write_atomic(target, data, must_not_exist=True)
            else:
                if previous != data:
                    self._repair_master(target, previous, data)
            return self.snapshot(token)

    @staticmethod
    def _repair_master(target: Path, previous: bytes, data: bytes) -> None:
        # Stage the original before moving the damaged entry. A conflicting
        # entry is returned to its slot, never overwritten by the repair.
        staged = fs.write_tmp(target.parent, data)
        try:
            custody = fs.take_custody(target, target.parent)
            try:
                if (
                    custody is not None
                    and read_portable_file(custody, sa.MAX_MASTER_BYTES) != previous
                ):
                    raise sa.SceneAuthoringError("o original local mudou durante a recuperação")
                fs.publish_link(staged, target)
            except (OSError, sa.SceneAuthoringError, SteamZeroError):
                if custody is not None:
                    fs.return_custody(custody, target)
                raise
            if custody is not None:
                fs.release_custody(custody)
        finally:
            fs.discard_tmp(staged)

    def transact(self, token: str, operation: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            project_id, session = self._get(token)
            ids = [str(item) for item in payload.get("layerIds", [])]
            if operation == "drop":
                session.drop_master(
                    str(payload["mediaId"]),
                    float(payload["x"]),
                    float(payload["y"]),
                    width=float(payload.get("width", 0.3)),
                    content=payload.get("content"),
                )
            elif operation == "set-media-category":
                if set(payload) != {"mediaId", "category"}:
                    raise sa.SceneAuthoringError("selecione uma mídia e uma categoria")
                session.set_media_category(str(payload["mediaId"]), str(payload["category"]))
            elif operation == "move":
                result = session.move(
                    ids,
                    float(payload["dx"]),
                    float(payload["dy"]),
                    snap=bool(payload.get("snap", True)),
                    aspect=str(payload.get("aspect", sa.BASE_ASPECT)),
                )
                draft_status = self._write_draft(token)
                snapshot = self.snapshot(token)
                snapshot["guides"] = list(result.guides)
                snapshot["draftWrite"] = draft_status
                return snapshot
            elif operation == "resize":
                keep = payload.get("keepAspect")
                session.resize(
                    str(payload["layerId"]),
                    str(payload["handle"]),
                    float(payload["x"]),
                    float(payload["y"]),
                    keep_aspect=None if keep is None else bool(keep),
                )
            elif operation in {"align", "distribute"}:
                keep_groups = payload.get("keepGroups", False)
                field = "mode" if operation == "align" else "axis"
                required = (
                    {"layerIds", field} if operation == "align" else {"layerIds", field, "aspect"}
                )
                if not isinstance(keep_groups, bool) or not required <= set(payload) <= required | {
                    "aspect",
                    "keepGroups",
                }:
                    raise sa.SceneAuthoringError("campos inválidos para composição")
                aspect = str(payload.get("aspect", sa.BASE_ASPECT))
                if operation == "align":
                    session.align(ids, str(payload[field]), aspect, keep_groups=keep_groups)
                else:
                    session.distribute(ids, str(payload[field]), aspect, keep_groups=keep_groups)
            elif operation == "select":
                layer = payload.get("layerId")
                session.select(
                    None if layer is None else str(layer), extend=bool(payload.get("extend"))
                )
            elif operation == "group-layers":
                if set(payload) != {"layerIds", "name"}:
                    raise sa.SceneAuthoringError("campos inválidos para agrupar camadas")
                session.group_layers(ids, payload["name"])
            elif operation == "select-group":
                session.select_group(str(payload["groupId"]), extend=bool(payload.get("extend")))
            elif operation == "rename-group":
                session.rename_group(str(payload["groupId"]), payload["name"])
            elif operation == "set-group-geometry":
                if set(payload) != {"groupId", "aspect", "geometry"}:
                    raise sa.SceneAuthoringError("campos inválidos para geometria do grupo")
                session.set_group_geometry(
                    str(payload["groupId"]), str(payload["aspect"]), payload["geometry"]
                )
            elif operation == "rotate-group":
                if set(payload) != {"groupId", "aspect", "degrees"}:
                    raise sa.SceneAuthoringError("campos inválidos para rotação do grupo")
                session.rotate_group(
                    str(payload["groupId"]), str(payload["aspect"]), payload["degrees"]
                )
            elif operation == "transform-selection":
                required = {"id", "kind", "aspect", "transform"}
                if (
                    required - set(payload)
                    or set(payload) - required - {"degrees"}
                    or payload["kind"] not in ("layer", "group")
                ):
                    raise sa.SceneAuthoringError("campos inválidos para transformar a seleção")
                session.transform_selection(
                    str(payload["id"]),
                    str(payload["aspect"]),
                    group=payload["kind"] == "group",
                    operation=str(payload["transform"]),
                    degrees=payload.get("degrees", 0),
                )
            elif operation == "ungroup":
                session.ungroup(str(payload["groupId"]))
            elif operation == "move-tree-node":
                if set(payload) != {"kind", "nodeId", "placement", "targetKind", "targetId"}:
                    raise sa.SceneAuthoringError("campos inválidos para mover item na árvore")
                session.move_tree_node(
                    str(payload["kind"]),
                    str(payload["nodeId"]),
                    str(payload["placement"]),
                    str(payload["targetKind"]),
                    str(payload["targetId"]),
                )
            elif operation == "reorder":
                session.reorder(str(payload["layerId"]), int(payload["index"]))
            elif operation == "set-opacity":
                if set(payload) != {"layerId", "opacity"}:
                    raise sa.SceneAuthoringError("campos inválidos para opacidade")
                session.set_opacity(str(payload["layerId"]), payload["opacity"])
            elif operation == "set-flag":
                session.set_flag(
                    str(payload["layerId"]), str(payload["flag"]), bool(payload["value"])
                )
            elif operation == "set-recipe":
                session.set_recipe(str(payload["layerId"]), **dict(payload["recipe"]))
            elif operation == "set-playback":
                if set(payload) != {"layerId", "playback"}:
                    raise sa.SceneAuthoringError("campos inválidos para edição da reprodução")
                session.set_playback(str(payload["layerId"]), payload["playback"])
            elif operation == "set-timeline":
                required = {"layerId", "event", "frames"}
                if required - set(payload) or set(payload) - required - {"repeat"}:
                    raise sa.SceneAuthoringError("campos inválidos para edição da timeline")
                session.set_timeline(
                    str(payload["layerId"]),
                    str(payload["event"]),
                    payload["frames"],
                    repeat=payload.get("repeat"),
                )
            elif operation == "preview-motion":
                if payload:
                    raise sa.SceneAuthoringError("prévia da timeline usa a cena em edição")
                document = session.document
                sources = self._verified_sources(session.media_report(self._locate))
                preview = sa.compile_scene(
                    document,
                    session.scene_id,
                    lambda media_id: sources.get(media_id, ""),
                )
                return {
                    "view": preview["scene"]["views"][0],
                    "projectId": project_id,
                    "sceneId": session.scene_id,
                    **(
                        {"collection": preview["scene"]["collection"]}
                        if "collection" in preview["scene"]
                        else {}
                    ),
                    "revision": sa.master_id(sa.serialize(document)),
                    "draft": session.dirty or not self._project_path(project_id).exists(),
                    "durations": {
                        event: max(
                            (
                                layer["timelines"][event][-1]["timeMs"]
                                for layer in session.layers()
                                if layer["visible"] and event in layer.get("timelines", {})
                            ),
                            default=0,
                        )
                        for event in sa.MOTION_EVENTS
                    },
                }
            elif operation == "remove-layer":
                session.remove_layer(str(payload["layerId"]))
            elif operation == "add-text":
                session.add_text(str(payload["text"]), float(payload["x"]), float(payload["y"]))
            elif operation == "add-progress":
                if payload:
                    raise sa.SceneAuthoringError("a barra de carregamento usa a cena atual")
                session.add_text("Barra de carregamento", 0.25, 0.75, progress_bar=True)
            elif operation == "add-minecraft-avatar":
                if payload:
                    raise sa.SceneAuthoringError("o avatar usa a cena em edição")
                session.add_minecraft_avatar()
            elif operation == "inspect-native-bezel":
                if payload or session.dirty:
                    raise sa.SceneAuthoringError("salve a cena antes de verificar o bezel")
                from steamzero.adapters.authored_bezel import (
                    authored_bezel_reference,
                    resolve_authored_bezel,
                )

                resource = authored_bezel_reference(
                    {"projectId": project_id, "sceneId": session.scene_id}, root=self.root
                )
                bezel = resolve_authored_bezel(resource, root=self.root)
                return {"resourceId": resource, "revision": bezel["revision"], "compatible": True}
            elif operation == "add-library-video":
                if payload:
                    raise sa.SceneAuthoringError("vídeo da biblioteca usa a seleção atual")
                session.add_library_video()
            elif operation == "add-scene":
                session.add_scene(str(payload["name"]))
            elif operation == "open-scene":
                session.open_scene(str(payload["sceneId"]))
            elif operation == "set-collection":
                if set(payload) != {"name"}:
                    raise sa.SceneAuthoringError("atribua um nome de coleção à cena")
                session.set_collection(payload["name"])
            elif operation == "clear-variant":
                session.clear_variant(str(payload["layerId"]), str(payload["aspect"]))
            elif operation == "set-anchor":
                if set(payload) != {"layerId", "anchor"}:
                    raise sa.SceneAuthoringError("campos inválidos para ancoragem")
                session.set_anchor(str(payload["layerId"]), payload["anchor"])
            elif operation == "set-geometry":
                session.set_geometry(
                    str(payload["layerId"]),
                    aspect=str(payload.get("aspect", sa.BASE_ASPECT)),
                    **{
                        key: float(payload[key])
                        for key in ("x", "y", "w", "h")
                        if payload.get(key) is not None
                    },
                )
            elif operation == "set-text":
                style = dict(payload.get("style", {}))
                text = payload.get("text")
                session.set_text(
                    str(payload["layerId"]), text=None if text is None else str(text), **style
                )
            elif operation == "set-content":
                if set(payload) != {"layerId", "content"}:
                    raise sa.SceneAuthoringError("campos inválidos para conteúdo contextual")
                session.set_content(str(payload["layerId"]), payload["content"])
            elif operation == "add-wheel":
                session.add_wheel(
                    [str(item) for item in payload["mediaIds"]],
                    float(payload.get("x", 0.1)),
                    float(payload.get("y", 0.35)),
                )
            elif operation == "set-wheel":
                session.set_wheel(str(payload["layerId"]), **dict(payload["changes"]))
            elif operation == "rename-layer":
                session.rename_layer(str(payload["layerId"]), str(payload["name"]))
            elif operation == "copy":
                session.copy(ids)
            elif operation == "paste":
                session.paste()
            elif operation == "duplicate":
                session.duplicate(ids)
            elif operation == "remove-layers":
                session.remove_layers(ids)
            elif operation == "rename-scene":
                session.rename_scene(str(payload["sceneId"]), str(payload["name"]))
            elif operation == "remove-scene":
                session.remove_scene(str(payload["sceneId"]))
            elif operation == "restore-draft":
                draft = self._read_draft(project_id)
                if draft is None:
                    raise sa.SceneAuthoringError("não há rascunho recuperável deste projeto")
                session.replace_document(draft)
                self._draft_pending.discard(token)
            elif operation == "discard-draft":
                fs.remove_file(self._draft_path(project_id))
                self._draft_pending.discard(token)
                return self.snapshot(token)
            elif operation == "undo":
                session.undo()
            elif operation == "redo":
                session.redo()
            else:
                raise sa.SceneAuthoringError(f"operação de cena não permitida: {operation}")
            draft_status = self._write_draft(token)
            snapshot = self.snapshot(token)
            snapshot["draftWrite"] = draft_status
            return snapshot

    def save(self, token: str) -> dict[str, Any]:
        with self._lock:
            project_id, session = self._get(token)
            fs.ensure_dir(self.root)
            sa.save(self._project_path(project_id), session.document)
            session.mark_saved()
            if token not in self._draft_pending:
                # An older, unacknowledged draft is kept until restored or discarded.
                fs.remove_file(self._draft_path(project_id))
            return {"status": "saved", "projectId": project_id, "snapshot": self.snapshot(token)}

    def export_projects(
        self, references: Mapping[str, set[str]]
    ) -> tuple[dict[str, bytes], dict[str, bytes]]:
        """Collect saved scene projects and each referenced original only once."""
        if len(references) > PORTABLE_SCENE_PROJECTS:
            raise sa.SceneAuthoringError("pacote excede o limite de projetos")
        projects: dict[str, bytes] = {}
        masters: dict[str, bytes] = {}
        remaining = PORTABLE_SCENE_BYTES
        with self._lock:
            if self.root.is_symlink() or self._masters_dir().is_symlink():
                raise sa.SceneAuthoringError("armazenamento de cenas indisponível")
            for project_id, scene_ids in sorted(references.items()):
                document = portable_project(
                    read_portable_file(
                        self._project_path(project_id), min(remaining, sa.MAX_DOCUMENT_BYTES)
                    )
                )
                if not scene_ids <= {scene["id"] for scene in document["scenes"]}:
                    raise sa.SceneAuthoringError("a Jornada referencia uma cena ainda não salva")
                projects[project_id] = sa.serialize(document)
                remaining -= len(projects[project_id])
                for master in document["masters"]:
                    media_id = master["id"]
                    if media_id not in masters:
                        if len(masters) >= PORTABLE_SCENE_MASTERS:
                            raise sa.SceneAuthoringError("pacote excede o limite de originais")
                        masters[media_id] = read_portable_file(
                            self.master_path(media_id), min(remaining, sa.MAX_MASTER_BYTES)
                        )
                        remaining -= len(masters[media_id])
                    validate_portable_master(master, masters[media_id])
                if remaining < 0:
                    raise sa.SceneAuthoringError("pacote excede o limite de cenas e originais")
        return projects, masters

    def import_projects(
        self,
        projects: Mapping[str, bytes],
        masters: Mapping[str, bytes],
        *,
        publish_dependencies: Callable[[], None],
    ) -> None:
        """Publish validated copies with fresh IDs and reuse identical originals."""
        with self._lock:
            if self.root.is_symlink() or self._masters_dir().is_symlink():
                raise sa.SceneAuthoringError("armazenamento de cenas indisponível")
            for media_id, data in masters.items():
                target = self.master_path(media_id)
                try:
                    fs.write_atomic(target, data, must_not_exist=True)
                except FileExistsError:
                    if read_portable_file(target, sa.MAX_MASTER_BYTES) != data:
                        raise sa.SceneAuthoringError("original local em conflito") from None
            published: list[Path] = []
            try:
                for project_id, data in projects.items():
                    target = self._project_path(project_id)
                    if self._draft_path(project_id).exists() or any(
                        active_id == project_id for active_id, _session in self._sessions.values()
                    ):
                        raise sa.SceneAuthoringError("já existe edição local com o ID da cópia")
                    fs.write_atomic(target, data, must_not_exist=True)
                    published.append(target)
                publish_dependencies()
            except (OSError, ValueError, SteamZeroError):
                for target in published:
                    fs.remove_file(target)
                raise

    def compiled(self, project_id: str, scene_id: str) -> dict[str, Any]:
        """Compile the saved revision (never the draft) for the shared renderer.

        Studio preview and Launcher read this same persisted revision. Masters
        that are missing or changed are reported as losses, not drawn as success.
        """
        with self._lock:
            path = self._project_path(project_id)
            if not path.exists():
                raise sa.SceneAuthoringError("projeto ainda não foi salvo")
            revision = read_portable_file(path, sa.MAX_DOCUMENT_BYTES)
            document = sa.parse(revision)
            media = [sa.resolve_master(master, self._locate) for master in document["masters"]]
            sources = self._verified_sources(media)
            result = sa.compile_scene(
                document, scene_id, lambda media_id: sources.get(media_id, "")
            )
            for report in media:
                if report["status"] == "available":
                    continue
                result["fidelity"]["losses"].append(
                    {
                        "layerId": "",
                        "feature": f"master-{report['status']}",
                        "detail": f"mídia {report['mediaId'][:12]} {report['status']}",
                    }
                )
            if result["fidelity"]["losses"]:
                result["fidelity"]["state"] = "partial"
            result["revision"] = sa.master_id(revision)
            result["projectId"] = project_id
            return result

    def catalog(self) -> list[dict[str, str]]:
        """Saved scenes the Journey can reference (never drafts)."""
        rows: list[dict[str, str]] = []
        for project_id in self.list():
            try:
                document = sa.load(self._project_path(project_id))
            except (OSError, sa.SceneAuthoringError):
                continue
            for scene in document["scenes"]:
                rows.append(
                    {
                        "projectId": project_id,
                        "sceneId": str(scene["id"]),
                        "name": str(scene["name"]),
                        "projectName": str(document["name"]),
                        "key": f"authored:{project_id}/{scene['id']}",
                    }
                )
        return rows

    def list(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(
            path.name.removesuffix(".scene.json")
            for path in self.root.glob("*.scene.json")
            if not path.name.endswith(".scene.draft.json")
        )


def resolve_journey_authored_scene(
    project_id: str, scene_id: str, *, root: Path | None = None
) -> dict[str, Any]:
    """Publish a saved authored scene to the Studio preview and the Launcher.

    Same shape as ``theme_scene.resolve_journey_imported_scene``: both consumers
    receive the compiled IR of the same saved revision, its hash and its losses.
    """
    from steamzero.core import paths

    service = SceneStudioService(root if root is not None else paths.data_home() / "scenes")
    try:
        compiled = service.compiled(project_id, scene_id)
    except FileNotFoundError:
        return {"state": "missing", "scene": None, "diagnostic": "Cena do Studio não salva."}
    except (OSError, ValueError) as exc:
        state = "missing" if "não foi salvo" in str(exc) or "não existe" in str(exc) else "failed"
        return {"state": state, "scene": None, "diagnostic": str(exc)[:240]}
    losses = compiled["fidelity"]["losses"]
    missing_master = any(str(loss["feature"]).startswith("master-") for loss in losses)
    return {
        "state": "degraded" if missing_master else "resolved",
        "scene": compiled["scene"],
        "fidelity": compiled["fidelity"],
        "revision": compiled["revision"],
        "source": "authored",
        "diagnostic": "Foto da cena ausente ou alterada." if missing_master else "",
    }
