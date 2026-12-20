# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Direct-manipulation scene authoring for the Theme Studio ("renderize, não edite").

Layers reference canonical masters by SHA-256 and carry a declarative recipe
(brightness, saturation, framing). The master is never rewritten. Geometry is
stored in normalized stage units (0..1 of a 16:9 stage) so the composition is
preserved when the Studio window changes size; pixels are derived per viewport.

This module is pure data: no QML, no file decoding, no process execution.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from steamzero.core import fs
from steamzero.domain.media_registry import (
    IMAGE_ASSIGNMENT_KINDS,
    IMAGE_MEDIA_FIELDS,
    MEDIA_ROLE_URL_FIELDS,
)
from steamzero.domain.theme_effects import (
    EffectSpec,
    EffectType,
    effect_defaults,
    effect_editor_schema,
)

KIND = "steamzero-scene-authoring-v1"
SCHEMA_VERSION = 1
EFFECTS_KIND = "steamzero-scene-authoring-v2"
EFFECTS_SCHEMA_VERSION = 2
STAGE_ASPECT = 16 / 9
MAX_SCENES = 20
MAX_LAYERS_PER_SCENE = 60
MAX_MASTERS = 30
MAX_MASTER_BYTES = 8 * 1024 * 1024
MAX_MASTER_PIXELS = 24_000_000
MAX_TOTAL_MASTER_BYTES = 32 * 1024 * 1024
MAX_DOCUMENT_BYTES = 2 * 1024 * 1024
MAX_HISTORY = 100
MIN_SIZE = 0.01
MAX_GROUP_SIZE = 3.0
IDENTITY_TRANSFORM: tuple[float, float, float, float] = (1.0, 0.0, 0.0, 1.0)
SNAP_THRESHOLD = 0.01
MEDIA_KINDS = {
    "image/png": "image",
    "image/jpeg": "image",
    "image/webp": "image",
    "audio/wav": "audio",
    "video/mp4": "video",
    "video/webm": "video",
    "font/ttf": "font",
    "font/otf": "font",
}
PLAYBACK_KINDS = frozenset({"audio", "video"})
MAX_PLAYBACK_LAYERS = 4
MAX_PLAYBACK_DELAY_MS = 15_000
MAX_PLAYBACK_DURATION_MS = 60_000
MAX_COVER_OFFSET = 4
FITS = frozenset({"cover", "contain"})
PRESETS = frozenset({"none", "mono", "warm", "cool"})
ALIGN_MODES = frozenset({"left", "hcenter", "right", "top", "vcenter", "bottom"})
HANDLES = frozenset({"nw", "n", "ne", "e", "se", "s", "sw", "w"})
TEXT_FAMILIES = frozenset({"sans", "serif", "mono"})
TEXT_WEIGHTS = frozenset({"regular", "bold"})
TEXT_ALIGNS = frozenset({"left", "center", "right"})
MIN_FONT_SIZE = 0.01
MAX_FONT_SIZE = 0.5
MAX_TEXT_CHARS = 500
PASTE_OFFSET = 0.02
SCENE_EFFECTS = (EffectType.CONTRAST, EffectType.BLUR, EffectType.COLORIZE, EffectType.OPACITY)
MOTION_EVENTS = ("enter", "exit", "highlightEnter")
PLAYBACK_EVENTS = ("enter", "highlightEnter")
MOTION_EASINGS = ("linear", "easeIn", "easeOut", "easeInOut")
MAX_KEYFRAMES = 16
MAX_TIMELINE_MS = 10_000
TIMELINE_LOOP_EVENTS = ("enter", "highlightEnter")
VISUAL_LAYERS = {"text", "image", "video", "wheel"}
_FRAME_FIELDS = {"timeMs", "offsetX", "offsetY", "opacity", "scale", "easing"}
SCENE_TEXT_FIELDS = {
    "title": "string",
    "platformName": "string",
    "year": "integer",
    "genre": "string",
    "developer": "string",
    "publisher": "string",
    "releaseDate": "string",
    "players": "integer",
}
SCENE_CONTEXT_TEXT = ("indexLetter", "selectionPosition")
CONTROLLER_NAMES = tuple(f"controllerP{player}Name" for player in range(1, 9))
CONTROLLER_ICONS = tuple(f"controllerP{player}Icon" for player in range(1, 9))
MINECRAFT_NAMES = tuple(f"minecraftP{player}Name" for player in range(1, 5))
MINECRAFT_AVATARS = tuple(f"minecraftP{player}Avatar" for player in range(1, 5))
MINECRAFT_PREVIEW_AVATAR = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAYAAADED76L"
    "AAAAFUlEQVR4nGPskXP7z4AHMOGTHD4KAAJIAf9m6idrAAAAAElFTkSuQmCC"
)
SAVE_TEXT_FIELDS = ("saveGame", "saveSlot", "saveDate", "savePlaytime", "saveMarker", "saveNote")
SAVE_IMAGE_FIELD = "saveThumbnail"
STAGE_TEXT_FIELDS = ("stageGameTitle", "stageMessage")
SCENE_ACTIONS = (
    "select",
    "play",
    "back",
    "retry",
    "open-saves",
    "open-controllers",
    "open-minecraft",
    "open-minecraft-participants",
    "checkpoint-new",
    "checkpoint-resume",
    "checkpoint-previous",
    "checkpoint-next",
    "checkpoint-favorite",
    "session-pause",
    "session-save",
    "session-load",
    "session-disc",
    "session-hd-pack",
    "session-exit",
    "session-screenshot",
    "session-mute",
    "session-fast-forward",
    "session-rewind",
    "session-transmission",
    "session-record-video",
    "session-close",
)
_COLOR = re.compile(r"^#[0-9a-f]{6}$")
_ID = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")


class SceneAuthoringError(ValueError):
    """Refused edit; the document and history are unchanged."""


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        raise SceneAuthoringError(f"{name} precisa ser numérico")
    return float(value)


def default_recipe() -> dict[str, Any]:
    return {
        "brightness": 0.0,
        "saturation": 1.0,
        "preset": "none",
        "fit": "cover",
        "focalX": 0.5,
        "focalY": 0.5,
    }


def validate_recipe(recipe: Mapping[str, Any]) -> dict[str, Any]:
    merged = {**default_recipe(), **dict(recipe)}
    if set(merged) - (set(default_recipe()) | {"effects", "crop", "mask"}):
        raise SceneAuthoringError("receita contém campos não publicados")
    crop = validate_crop(merged.pop("crop", None))
    mask = validate_mask(merged.pop("mask", None))
    merged["brightness"] = _clamp(_number(merged["brightness"], "brilho"), -1.0, 1.0)
    merged["saturation"] = _clamp(_number(merged["saturation"], "saturação"), 0.0, 2.0)
    merged["focalX"] = _clamp(_number(merged["focalX"], "enquadramento"), 0.0, 1.0)
    merged["focalY"] = _clamp(_number(merged["focalY"], "enquadramento"), 0.0, 1.0)
    if merged["preset"] not in PRESETS:
        raise SceneAuthoringError(f"preset desconhecido: {merged['preset']}")
    if merged["fit"] not in FITS:
        raise SceneAuthoringError(f"enquadramento desconhecido: {merged['fit']}")
    nodes = merged.pop("effects", [])
    if not isinstance(nodes, list) or len(nodes) > len(SCENE_EFFECTS):
        raise SceneAuthoringError("lista de efeitos inválida ou acima do limite")
    effects: list[dict[str, Any]] = []
    seen: set[EffectType] = set()
    for node in nodes:
        if not isinstance(node, Mapping) or "fallback" in node:
            raise SceneAuthoringError("efeito de camada inválido")
        spec = EffectSpec.from_dict(node)
        if spec.type not in SCENE_EFFECTS or spec.type in seen:
            raise SceneAuthoringError(f"efeito de camada não disponível ou repetido: {spec.type}")
        seen.add(spec.type)
        effects.append({"type": spec.type.value, **effect_defaults(spec.type), **spec.parameters})
    if effects:
        merged["effects"] = effects
    if crop is not None:
        merged["crop"] = crop
    if mask is not None:
        merged["mask"] = mask
    return merged


CROP_EDGES = ("left", "top", "right", "bottom")
MASK_SHAPES = frozenset({"none", "rounded", "ellipse"})
MAX_CROP_EDGE = 0.45


def validate_crop(raw: Any) -> dict[str, float] | None:
    """Non-destructive crop as fractions of the master; neutral crop is omitted."""
    if raw is None:
        return None
    if not isinstance(raw, Mapping) or set(raw) - set(CROP_EDGES):
        raise SceneAuthoringError("recorte contém campos não publicados")
    crop = {
        edge: _clamp(_number(raw.get(edge, 0.0), f"recorte {edge}"), 0.0, MAX_CROP_EDGE)
        for edge in CROP_EDGES
    }
    if crop["left"] + crop["right"] > 0.9 or crop["top"] + crop["bottom"] > 0.9:
        raise SceneAuthoringError("o recorte precisa deixar ao menos 10 % da foto")
    return crop if any(crop.values()) else None


def validate_mask(raw: Any) -> dict[str, Any] | None:
    """Shape mask drawn by the renderer; the master keeps its pixels."""
    if raw is None:
        return None
    if not isinstance(raw, Mapping) or set(raw) - {"shape", "radius"}:
        raise SceneAuthoringError("máscara contém campos não publicados")
    shape = raw.get("shape", "none")
    if shape not in MASK_SHAPES:
        raise SceneAuthoringError("máscara precisa ser none, rounded ou ellipse")
    if shape == "none":
        return None
    radius = _clamp(_number(raw.get("radius", 0.15), "raio"), 0.0, 0.5)
    return {"shape": shape, "radius": radius if shape == "rounded" else 0.5}


_IMAGE_CATEGORIES = (*IMAGE_ASSIGNMENT_KINDS, "image")


def media_category(media_type: str, filename: str, directories: Sequence[str] = ()) -> str:
    kind = MEDIA_KINDS[media_type]
    if kind != "image":
        return kind
    name = Path(filename).stem.casefold()
    for part in (*directories, name):
        token = re.sub(r"[\s_]+", "-", part.casefold())
        for category, aliases in IMAGE_ASSIGNMENT_KINDS.items():
            candidates = (category, *aliases)
            if token in candidates or (
                part == name and any(token.startswith(alias + "-") for alias in candidates)
            ):
                return category
    return "image"


def authoring_controls() -> dict[str, Any]:
    schema = effect_editor_schema()
    return {
        "effects": {effect.value: schema[effect.value]["parameters"] for effect in SCENE_EFFECTS},
        "assetCategories": [
            {"id": name, "field": MEDIA_ROLE_URL_FIELDS.get(name, "")}
            for name in (*_IMAGE_CATEGORIES, "audio", "video", "font")
        ],
        "content": {
            "fields": [
                *SCENE_TEXT_FIELDS,
                *SCENE_CONTEXT_TEXT,
                *CONTROLLER_NAMES,
                *MINECRAFT_NAMES,
                *SAVE_TEXT_FIELDS,
                *STAGE_TEXT_FIELDS,
            ],
            "imageFields": [
                *sorted(IMAGE_MEDIA_FIELDS),
                *CONTROLLER_ICONS,
                *MINECRAFT_AVATARS,
                SAVE_IMAGE_FIELD,
            ],
            "minecraftAvatarFields": list(MINECRAFT_AVATARS),
            "coverOffsets": list(range(-MAX_COVER_OFFSET, MAX_COVER_OFFSET + 1)),
            "titleOffsets": list(range(-MAX_COVER_OFFSET, MAX_COVER_OFFSET + 1)),
            "actions": list(SCENE_ACTIONS),
            "example": {
                "title": "Meridiano Boreal",
                "stageGameTitle": "Meridiano Boreal",
                "stageMessage": "Aguardando o emulador…",
                "saveGame": "Meridiano Boreal",
                "saveSlot": "Checkpoint 3",
                "saveDate": "01/12/2026 18:42",
                "savePlaytime": "42 min",
                "saveMarker": "Chefe",
                "saveNote": "Entrada da fortaleza",
                "indexLetter": "M",
                "selectionPosition": "3 / 12",
                "minecraftP1Name": "Alex (prévia)",
                "minecraftP2Name": "Sam (prévia)",
                "minecraftP3Name": "Dani (prévia)",
                "minecraftP4Name": "Rafa (prévia)",
                "minecraftP1Avatar": MINECRAFT_PREVIEW_AVATAR,
                "platformName": "Amiga",
                "year": 1991,
                "genre": "Aventura",
                "developer": "Horizonte Digital",
                "publisher": "Editora Aurora",
                "releaseDate": "1991-08-09",
                "players": 2,
            },
        },
        "playback": {
            "maxDelayMs": MAX_PLAYBACK_DELAY_MS,
            "maxDurationMs": MAX_PLAYBACK_DURATION_MS,
            "events": list(PLAYBACK_EVENTS),
        },
        "anchors": ["proportional", *LAYER_ANCHORS],
        "groupGeometry": {"minSize": MIN_SIZE, "maxSize": MAX_GROUP_SIZE},
        "motion": {
            "events": list(MOTION_EVENTS),
            "easings": list(MOTION_EASINGS),
            "maxKeyframes": MAX_KEYFRAMES,
            "maxTimeMs": MAX_TIMELINE_MS,
            "loopEvents": list(TIMELINE_LOOP_EVENTS),
        },
    }


def validate_content(raw: Any, kind: str) -> dict[str, str | int]:
    if isinstance(raw, Mapping) and "alternateMediaId" in raw:
        action = validate_content({"action": raw["action"]}, kind) if "action" in raw else {}
        raw = {key: value for key, value in raw.items() if key != "action"}
        media_id = raw["alternateMediaId"]
        if kind != "image" or not isinstance(media_id, str) or not _SHA.fullmatch(media_id):
            raise SceneAuthoringError("a alternativa precisa ser uma imagem do projeto")
        if set(raw) == {"alternateMediaId", "platformId"}:
            platform = raw["platformId"]
            if isinstance(platform, str) and re.fullmatch(
                r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}", platform
            ):
                return {**action, "alternateMediaId": media_id, "platformId": platform}
        if set(raw) == {"alternateMediaId", "hourStart", "hourEnd"}:
            start, end = raw["hourStart"], raw["hourEnd"]
            if (
                type(start) is int
                and type(end) is int
                and 0 <= start < 24
                and 0 <= end < 24
                and start != end
            ):
                return {**action, "alternateMediaId": media_id, "hourStart": start, "hourEnd": end}
        raise SceneAuthoringError("selecione plataforma ou um intervalo de horário válido")
    if not isinstance(raw, Mapping) or set(raw) - {"field", "action", "coverOffset", "titleOffset"}:
        raise SceneAuthoringError("conteúdo da camada inválido")
    fields = {
        "text": (
            *SCENE_TEXT_FIELDS,
            *SCENE_CONTEXT_TEXT,
            *CONTROLLER_NAMES,
            *MINECRAFT_NAMES,
            *SAVE_TEXT_FIELDS,
            *STAGE_TEXT_FIELDS,
        ),
        "image": (*IMAGE_MEDIA_FIELDS, *CONTROLLER_ICONS, *MINECRAFT_AVATARS, SAVE_IMAGE_FIELD),
        "video": ("videoUrl",),
    }.get(kind, ())
    actions = SCENE_ACTIONS if kind in VISUAL_LAYERS else ()
    result: dict[str, str | int] = {}
    for key, allowed in (("field", fields), ("action", actions)):
        if key not in raw:
            continue
        value = raw[key]
        if not isinstance(value, str) or value not in allowed:
            raise SceneAuthoringError(f"{key} não publicado para esta camada")
        result[key] = value
    for key, binding_kind, field in (
        ("coverOffset", "image", "coverUrl"),
        ("titleOffset", "text", "title"),
    ):
        if key not in raw:
            continue
        offset = raw[key]
        if (
            kind != binding_kind
            or result.get("field") != field
            or type(offset) is not int
            or abs(offset) > MAX_COVER_OFFSET
        ):
            raise SceneAuthoringError(
                "posição inválida no carrossel de capas"
                if binding_kind == "image"
                else "posição inválida na lista de jogos"
            )
        result[key] = offset
    return result


def _requires_master(layer: Mapping[str, Any]) -> bool:
    kind = layer.get("kind")
    if (
        kind == "image"
        and "mediaId" not in layer
        and isinstance(layer.get("content"), Mapping)
        and layer["content"].get("field") in MINECRAFT_AVATARS
    ):
        return False
    if kind == "video" and "mediaId" not in layer and layer.get("content") == {"field": "videoUrl"}:
        return False
    return kind in {"image", "audio", "video"}


def validate_playback(raw: Any, kind: str) -> dict[str, bool | int | float | str]:
    if not isinstance(raw, Mapping) or set(raw) - {
        "volume",
        "loop",
        "delayMs",
        "event",
        "durationMs",
    }:
        raise SceneAuthoringError("controles de reprodução inválidos")
    volume = _number(raw.get("volume", 0.7 if kind == "audio" else 0), "volume")
    loop = raw.get("loop", kind == "video")
    delay = raw.get("delayMs", 0)
    if (
        not 0.0 <= volume <= 1.0
        or type(loop) is not bool
        or type(delay) is not int
        or not 0 <= delay <= MAX_PLAYBACK_DELAY_MS
    ):
        raise SceneAuthoringError("volume, repetição ou atraso fora do limite publicado")
    event = raw.get("event", "enter")
    if not isinstance(event, str) or event not in PLAYBACK_EVENTS:
        raise SceneAuthoringError("evento de reprodução indisponível")
    duration = raw.get("durationMs", 0)
    if type(duration) is not int or not 0 <= duration <= MAX_PLAYBACK_DURATION_MS:
        raise SceneAuthoringError("duração de reprodução fora do limite publicado")
    result: dict[str, bool | int | float | str] = {"volume": volume, "loop": loop, "delayMs": delay}
    if event != "enter":
        result["event"] = event
    if duration > 0:
        result["durationMs"] = duration
    return result


def validate_timeline(frames: Any, kind: str = "image") -> list[dict[str, Any]]:
    if not isinstance(frames, list) or len(frames) > MAX_KEYFRAMES:
        raise SceneAuthoringError(f"a timeline aceita até {MAX_KEYFRAMES} quadros-chave")
    result = []
    previous = -1
    for frame in frames:
        if (
            not isinstance(frame, Mapping)
            or not set(frame) >= _FRAME_FIELDS
            or set(frame) - _FRAME_FIELDS - {"blur"}
        ):
            raise SceneAuthoringError("quadro-chave contém campos inválidos")
        time = frame["timeMs"]
        if (
            isinstance(time, bool)
            or not isinstance(time, int)
            or not previous < time <= MAX_TIMELINE_MS
        ):
            raise SceneAuthoringError("tempos precisam ser únicos, crescentes e dentro do limite")
        if previous < 0 and time != 0:
            raise SceneAuthoringError("o primeiro quadro-chave precisa começar em 0 ms")
        previous = time
        if frame["easing"] not in MOTION_EASINGS:
            raise SceneAuthoringError("curva de movimento não disponível")
        for field, lower, upper in (
            ("offsetX", -1, 1),
            ("offsetY", -1, 1),
            ("opacity", 0, 1),
            ("scale", 0.5, 2),
        ):
            if not lower <= _number(frame[field], field) <= upper:
                raise SceneAuthoringError(f"{field} fora de {lower:g}..{upper:g}")
        if "blur" in frame and (
            kind != "image" or not 0 <= _number(frame["blur"], "desfoque") <= 64
        ):
            raise SceneAuthoringError("desfoque exige imagem e raio entre 0 e 64 px")
        result.append(dict(frame))
    return result


def default_text_style() -> dict[str, Any]:
    """Typography of a text layer. ``fontSize`` is a fraction of the stage height."""
    return {
        "fontSize": 0.06,
        "color": "#f2f6fb",
        "weight": "bold",
        "align": "left",
        "family": "sans",
    }


def validate_text_style(style: Mapping[str, Any]) -> dict[str, Any]:
    merged = {**default_text_style(), **dict(style)}
    if set(merged) - {"fontId"} != set(default_text_style()):
        raise SceneAuthoringError("tipografia contém campos não publicados")
    if "fontId" in merged:
        font_id = merged.pop("fontId")
        if font_id != "":
            if not isinstance(font_id, str) or not _SHA.fullmatch(font_id):
                raise SceneAuthoringError(
                    "a fonte do texto precisa identificar um original por SHA-256"
                )
            merged["fontId"] = font_id
    merged["fontSize"] = _clamp(
        _number(merged["fontSize"], "tamanho da fonte"), MIN_FONT_SIZE, MAX_FONT_SIZE
    )
    color = str(merged["color"]).lower()
    if not _COLOR.match(color):
        raise SceneAuthoringError("cor do texto precisa ser #rrggbb")
    merged["color"] = color
    if merged["weight"] not in TEXT_WEIGHTS:
        raise SceneAuthoringError(f"peso de fonte desconhecido: {merged['weight']}")
    if merged["align"] not in TEXT_ALIGNS:
        raise SceneAuthoringError(f"alinhamento de texto desconhecido: {merged['align']}")
    if merged["family"] not in TEXT_FAMILIES:
        raise SceneAuthoringError(f"família de fonte desconhecida: {merged['family']}")
    return merged


def validate_collection(raw: Any) -> str:
    """A RetroFE collection name is a literal label and a single path component."""
    if (
        not isinstance(raw, str)
        or not raw.isprintable()
        or len(raw) > 96
        or raw.strip() in {".", ".."}
        or "/" in raw
        or "\\" in raw
    ):
        raise SceneAuthoringError("nome de coleção inválido")
    return raw.strip()


@dataclass(frozen=True)
class Viewport:
    """Pixel rectangle of the 16:9 stage inside an editor area (letterboxed)."""

    x: float
    y: float
    width: float
    height: float

    @classmethod
    def fit(cls, area_width: float, area_height: float) -> Viewport:
        if area_width <= 0 or area_height <= 0:
            raise SceneAuthoringError("área de edição precisa ter tamanho positivo")
        width = min(area_width, area_height * STAGE_ASPECT)
        height = width / STAGE_ASPECT
        return cls((area_width - width) / 2, (area_height - height) / 2, width, height)

    def to_stage(self, px: float, py: float) -> tuple[float, float]:
        return (px - self.x) / self.width, (py - self.y) / self.height

    def to_pixels(self, layer: Mapping[str, Any]) -> dict[str, float]:
        return {
            "x": self.x + float(layer["x"]) * self.width,
            "y": self.y + float(layer["y"]) * self.height,
            "width": float(layer["w"]) * self.width,
            "height": float(layer["h"]) * self.height,
        }


def master_id(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def resolve_master(
    master: Mapping[str, Any], locate: Callable[[Mapping[str, Any]], bytes | None]
) -> dict[str, str]:
    """Report whether a referenced master is usable, without substituting another.

    ``locate`` reads the source through the canonical library or an authorized
    folder and returns ``None`` when it cannot be found.
    """
    payload = locate(master)
    if payload is None:
        return {"mediaId": str(master["id"]), "status": "missing", "action": "relink-or-remove"}
    if master_id(payload) != master["id"]:
        return {"mediaId": str(master["id"]), "status": "changed", "action": "relink-or-accept"}
    return {"mediaId": str(master["id"]), "status": "available", "action": ""}


def new_document(name: str = "Experiência") -> dict[str, Any]:
    return {
        "schemaVersion": SCHEMA_VERSION,
        "kind": KIND,
        "name": name,
        "masters": [],
        "scenes": [{"id": "scene-1", "name": "Cena 1", "layers": []}],
    }


BASE_ASPECT = "16:9"
ASPECTS = {"16:9": 16 / 9, "16:10": 16 / 10, "21:9": 21 / 9}
LAYER_ANCHORS = {
    "top-left": (0.0, 0.0),
    "top": (0.5, 0.0),
    "top-right": (1.0, 0.0),
    "left": (0.0, 0.5),
    "center": (0.5, 0.5),
    "right": (1.0, 0.5),
    "bottom-left": (0.0, 1.0),
    "bottom": (0.5, 1.0),
    "bottom-right": (1.0, 1.0),
}


def effective_geometry(layer: Mapping[str, Any], aspect: str) -> dict[str, float]:
    """Resolve authored geometry before applying a responsive anchor."""
    variant = layer.get("variants", {}).get(aspect) if aspect != BASE_ASPECT else None
    source = variant if variant else layer
    geometry = {key: float(source[key]) for key in ("x", "y", "w", "h")}
    pin = LAYER_ANCHORS.get(layer.get("anchor", ""))
    if variant or pin is None or aspect == BASE_ASPECT:
        return geometry
    ratio = ASPECTS.get(aspect, STAGE_ASPECT)
    sx, sy = min(1.0, STAGE_ASPECT / ratio), min(1.0, ratio / STAGE_ASPECT)
    # Keep the smallest layers editable at the same time as preserving their shape.
    minimum = max(1.0, MIN_SIZE / (geometry["w"] * sx), MIN_SIZE / (geometry["h"] * sy))
    sx, sy = sx * minimum, sy * minimum
    px, py = pin
    return {
        "x": px + (geometry["x"] - px) * sx,
        "y": py + (geometry["y"] - py) * sy,
        "w": max(MIN_SIZE, geometry["w"] * sx),
        "h": max(MIN_SIZE, geometry["h"] * sy),
    }


def nearest_aspect(width: float, height: float) -> str:
    ratio = width / height if height > 0 else ASPECTS[BASE_ASPECT]
    return min(ASPECTS, key=lambda name: abs(ASPECTS[name] - ratio))


def validate_transform(raw: Any) -> list[float]:
    if not isinstance(raw, list) or len(raw) != 4:
        raise SceneAuthoringError("transformação exige quatro coeficientes")
    values = [_number(value, "transformação") for value in raw]
    a, b, c, d = values
    if max(map(abs, values)) > 1024 or abs(a * d - b * c) < 1e-12:
        raise SceneAuthoringError("transformação fora do limite de escala")
    return values


def effective_transform(layer: Mapping[str, Any], aspect: str) -> tuple[float, float, float, float]:
    variant = layer.get("variants", {}).get(aspect) if aspect != BASE_ASPECT else None
    source = variant if variant is not None else layer
    a, b, c, d = source.get("transform", IDENTITY_TRANSFORM)
    return float(a), float(b), float(c), float(d)


def _painted_rect(
    rect: dict[str, float], transform: tuple[float, float, float, float], ratio: float
) -> dict[str, float]:
    if transform == IDENTITY_TRANSFORM:
        return rect
    a, b, c, d = transform
    width = abs(a) * rect["w"] + abs(b) * rect["h"] / ratio
    height = abs(c) * rect["w"] * ratio + abs(d) * rect["h"]
    return {
        "x": rect["x"] + (rect["w"] - width) / 2,
        "y": rect["y"] + (rect["h"] - height) / 2,
        "w": width,
        "h": height,
    }


def _bounding_rect(rectangles: Sequence[dict[str, float]]) -> dict[str, float]:
    x = min(rect["x"] for rect in rectangles)
    y = min(rect["y"] for rect in rectangles)
    return {
        "x": x,
        "y": y,
        "w": max(rect["x"] + rect["w"] for rect in rectangles) - x,
        "h": max(rect["y"] + rect["h"] for rect in rectangles) - y,
    }


def _write_layer_geometry(
    layer: dict[str, Any], values: Mapping[str, float], aspect: str
) -> dict[str, Any]:
    target = layer
    if aspect != BASE_ASPECT:
        variants = layer.setdefault("variants", {})
        if aspect not in variants:
            inherited = effective_transform(layer, aspect)
            variants[aspect] = (
                {"transform": list(inherited)} if inherited != IDENTITY_TRANSFORM else {}
            )
        target = variants[aspect]
    target.update(values)
    return target


def validate_variants(raw: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(raw, Mapping) or set(raw) - (set(ASPECTS) - {BASE_ASPECT}):
        raise SceneAuthoringError("variantes só existem para 16:10 e 21:9")
    result: dict[str, dict[str, Any]] = {}
    for aspect, geometry in raw.items():
        fields = {"x", "y", "w", "h"}
        if not isinstance(geometry, Mapping) or set(geometry) - {"transform"} != fields:
            raise SceneAuthoringError("variante precisa de x, y, w e h")
        values: dict[str, Any] = {key: _number(geometry[key], key) for key in ("x", "y", "w", "h")}
        if values["w"] < MIN_SIZE or values["h"] < MIN_SIZE:
            raise SceneAuthoringError("variante abaixo do tamanho mínimo")
        if "transform" in geometry:
            values["transform"] = validate_transform(geometry["transform"])
        result[str(aspect)] = values
    return result


WHEEL_MIN_ITEMS = 2
WHEEL_MAX_ITEMS = 12
WHEEL_SIDE_MODES = frozenset({"grayscale", "silhouette"})
WHEEL_EASINGS = ("linear", "quadOut", "cubicOut", "cubicInOut", "backOut")
WHEEL_INTERRUPTIONS = frozenset({"retarget", "snap"})


def default_wheel() -> dict[str, Any]:
    """Section 22.5: one coloured master per item, sides and centre by recipe."""
    return {
        "items": [],
        "selected": 0,
        "itemWidth": 0.2,
        "itemHeight": 0.7,
        "gap": 0.02,
        "side": {"mode": "grayscale", "color": "#ffffff", "opacity": 0.55, "scale": 0.75},
        "center": {"saturation": 1.0, "outlineWidth": 4.0, "outlineColor": "#ffffff", "scale": 1.2},
        "motion": {"durationMs": 220, "easing": "cubicOut", "interruption": "retarget"},
    }


def validate_wheel(raw: Mapping[str, Any], master_ids: Iterable[str]) -> dict[str, Any]:
    base = default_wheel()
    if not isinstance(raw, Mapping) or set(raw) - set(base):
        raise SceneAuthoringError("wheel contém campos não publicados")
    merged: dict[str, Any] = {**base, **deepcopy(dict(raw))}
    for group in ("side", "center", "motion"):
        part = merged[group]
        if not isinstance(part, Mapping) or set(part) - set(base[group]):
            raise SceneAuthoringError(f"wheel.{group} contém campos não publicados")
        merged[group] = {**base[group], **dict(part)}
    items = merged["items"]
    known = set(master_ids)
    if not isinstance(items, list) or not WHEEL_MIN_ITEMS <= len(items) <= WHEEL_MAX_ITEMS:
        raise SceneAuthoringError(
            f"a wheel precisa de {WHEEL_MIN_ITEMS} a {WHEEL_MAX_ITEMS} logos da biblioteca"
        )
    if any(str(item) not in known for item in items):
        raise SceneAuthoringError("logo da wheel não está na biblioteca do projeto")
    merged["items"] = [str(item) for item in items]
    selected = merged["selected"]
    if isinstance(selected, bool) or not isinstance(selected, int):
        raise SceneAuthoringError("item em foco precisa ser um índice")
    merged["selected"] = max(0, min(len(items) - 1, selected))
    merged["itemWidth"] = _clamp(_number(merged["itemWidth"], "largura do item"), 0.05, 1.0)
    merged["itemHeight"] = _clamp(_number(merged["itemHeight"], "altura do item"), 0.05, 1.0)
    merged["gap"] = _clamp(_number(merged["gap"], "espaço"), 0.0, 0.2)
    side, center, motion = merged["side"], merged["center"], merged["motion"]
    if side["mode"] not in WHEEL_SIDE_MODES:
        raise SceneAuthoringError("aparência lateral precisa ser grayscale ou silhouette")
    for group, field in ((side, "color"), (center, "outlineColor")):
        color = str(group[field]).lower()
        if not _COLOR.match(color):
            raise SceneAuthoringError("cor da wheel precisa ser #rrggbb")
        group[field] = color
    side["opacity"] = _clamp(_number(side["opacity"], "opacidade lateral"), 0.0, 1.0)
    side["scale"] = _clamp(_number(side["scale"], "escala lateral"), 0.25, 1.0)
    center["saturation"] = _clamp(_number(center["saturation"], "saturação central"), 0.0, 2.0)
    center["outlineWidth"] = _clamp(_number(center["outlineWidth"], "contorno"), 0.0, 24.0)
    center["scale"] = _clamp(_number(center["scale"], "escala central"), 1.0, 2.0)
    duration = motion["durationMs"]
    if isinstance(duration, bool) or not isinstance(duration, int) or not 0 <= duration <= 1500:
        raise SceneAuthoringError("duração da transição fora de 0..1500 ms")
    if motion["easing"] not in WHEEL_EASINGS:
        raise SceneAuthoringError("curva da transição não disponível")
    if motion["interruption"] not in WHEEL_INTERRUPTIONS:
        raise SceneAuthoringError("interrupção precisa ser retarget ou snap")
    return merged


def validate_document(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Validate structure, budgets and references of a scene-authoring document."""
    version = raw.get("schemaVersion")
    if type(version) is not int or (version, raw.get("kind")) not in (
        (SCHEMA_VERSION, KIND),
        (EFFECTS_SCHEMA_VERSION, EFFECTS_KIND),
    ):
        raise SceneAuthoringError("documento de cena não é da versão publicada")
    if set(raw) != {"schemaVersion", "kind", "name", "masters", "scenes"}:
        raise SceneAuthoringError("documento de cena contém campos não publicados")
    document = json.loads(json.dumps(raw, ensure_ascii=False, allow_nan=False))
    masters = document["masters"]
    scenes = document["scenes"]
    if not isinstance(masters, list) or not isinstance(scenes, list) or not scenes:
        raise SceneAuthoringError("documento precisa de mestres e ao menos uma cena")
    if len(masters) > MAX_MASTERS or len(scenes) > MAX_SCENES:
        raise SceneAuthoringError("documento excede o limite de mestres ou cenas")
    master_kinds: dict[str, str] = {}
    total = 0
    for master in masters:
        if not _SHA.match(str(master.get("id", ""))):
            raise SceneAuthoringError("mestre precisa de SHA-256")
        kind = MEDIA_KINDS.get(master.get("mediaType", ""))
        if kind is None or (
            (kind in PLAYBACK_KINDS or kind == "font") and version == SCHEMA_VERSION
        ):
            raise SceneAuthoringError("tipo de mídia não permitido")
        size = int(master.get("bytes", 0))
        width, height = int(master.get("width", 0)), int(master.get("height", 0))
        if size <= 0 or size > MAX_MASTER_BYTES:
            raise SceneAuthoringError("mestre excede o limite publicado")
        if kind == "image":
            if min(width, height) <= 0 or width * height > MAX_MASTER_PIXELS:
                raise SceneAuthoringError("imagem excede o limite publicado")
        elif width != 0 or height != 0:
            raise SceneAuthoringError("mídia sem imagem não usa dimensões de pixels")
        if master.get("origin") not in {"library", "folder"}:
            raise SceneAuthoringError("origem do mestre precisa ser biblioteca ou pasta")
        if "category" in master:
            allowed = _IMAGE_CATEGORIES if kind == "image" else (kind,)
            if master["category"] not in allowed:
                raise SceneAuthoringError("categoria incompatível com o tipo da mídia")
        total += size
        master_kinds[str(master["id"])] = kind
    if len(master_kinds) != len(masters):
        raise SceneAuthoringError("mestre duplicado")
    if total > MAX_TOTAL_MASTER_BYTES:
        raise SceneAuthoringError("mídias importadas excedem o limite do projeto")
    image_ids = {identity for identity, kind in master_kinds.items() if kind == "image"}
    scene_ids: set[str] = set()
    for scene in scenes:
        if not _ID.match(str(scene.get("id", ""))) or scene["id"] in scene_ids:
            raise SceneAuthoringError("cena com ID inválido ou duplicado")
        scene_ids.add(scene["id"])
        if "collection" in scene:
            if version == SCHEMA_VERSION:
                raise SceneAuthoringError("coleções exigem um documento de cena v2")
            if collection := validate_collection(scene.pop("collection")):
                scene["collection"] = collection
        layers = scene.get("layers")
        if not isinstance(layers, list) or len(layers) > MAX_LAYERS_PER_SCENE:
            raise SceneAuthoringError("cena excede o limite de camadas")
        if sum(layer.get("kind") in PLAYBACK_KINDS for layer in layers) > MAX_PLAYBACK_LAYERS:
            raise SceneAuthoringError("a cena pode ter até quatro camadas de áudio e vídeo")
        layer_ids: set[str] = set()
        for layer in layers:
            if not _ID.match(str(layer.get("id", ""))) or layer["id"] in layer_ids:
                raise SceneAuthoringError("camada com ID inválido ou duplicado")
            layer_ids.add(layer["id"])
            kind = layer.get("kind")
            if _requires_master(layer) and master_kinds.get(layer.get("mediaId")) != kind:
                raise SceneAuthoringError(
                    f"camada {layer['id']} referencia mestre ausente ou incompatível"
                )
            if "progressBar" in layer and (
                version == SCHEMA_VERSION or kind != "text" or layer["progressBar"] is not True
            ):
                raise SceneAuthoringError("barra de progresso exige uma camada de cena v2")
            if kind not in {"image", "text", "wheel", "audio", "video"}:
                raise SceneAuthoringError("natureza de camada desconhecida")
            if "indexOverlay" in layer:
                enabled = layer.pop("indexOverlay")
                if (
                    type(enabled) is not bool
                    or kind not in {"text", "image"}
                    or version == SCHEMA_VERSION
                ):
                    raise SceneAuthoringError("o índice exige uma camada de texto ou imagem v2")
                if enabled:
                    layer["indexOverlay"] = True
            if kind in PLAYBACK_KINDS:
                layer["playback"] = validate_playback(layer.get("playback", {}), kind)
            elif "playback" in layer:
                raise SceneAuthoringError("reprodução só se aplica a áudio ou vídeo")
            if "variants" in layer:
                if version == SCHEMA_VERSION:
                    raise SceneAuthoringError(
                        "variantes por proporção exigem um documento de cena v2"
                    )
                variants = validate_variants(layer.pop("variants"))
                if variants:
                    layer["variants"] = variants
            if "anchor" in layer:
                anchor = layer["anchor"]
                if (
                    version == SCHEMA_VERSION
                    or kind == "audio"
                    or not isinstance(anchor, str)
                    or anchor not in LAYER_ANCHORS
                ):
                    raise SceneAuthoringError(
                        "âncora exige uma camada visual v2 e uma posição publicada"
                    )
            if "transform" in layer:
                if version == SCHEMA_VERSION:
                    raise SceneAuthoringError("transformações exigem um documento de cena v2")
                layer["transform"] = validate_transform(layer["transform"])
            if "opacity" in layer:
                opacity = _number(layer["opacity"], "opacidade")
                if version == SCHEMA_VERSION or not 0 <= opacity <= 1:
                    raise SceneAuthoringError("opacidade entre 0 e 1 exige uma cena v2")
                layer["opacity"] = opacity
            if layer["kind"] == "wheel":
                if version == SCHEMA_VERSION:
                    raise SceneAuthoringError("wheel exige um documento de cena v2")
                layer["wheel"] = validate_wheel(layer.get("wheel", {}), image_ids)
            elif "wheel" in layer:
                raise SceneAuthoringError("configuração de wheel só se aplica a camadas wheel")
            for key in ("x", "y", "w", "h"):
                _number(layer.get(key), key)
            if layer["w"] < MIN_SIZE or layer["h"] < MIN_SIZE:
                raise SceneAuthoringError("camada abaixo do tamanho mínimo")
            layer["recipe"] = validate_recipe(layer.get("recipe", {}))
            if version == SCHEMA_VERSION and (
                {"effects", "crop", "mask"} & set(layer["recipe"])
                or {"timelines", "timelineLoops"} & set(layer)
            ):
                raise SceneAuthoringError(
                    "efeitos adicionais e timeline exigem um documento de cena v2"
                )
            if {"effects", "crop", "mask"} & set(layer["recipe"]) and layer["kind"] != "image":
                raise SceneAuthoringError("efeitos, recorte e máscara só se aplicam a fotos")
            if "timelines" in layer:
                timelines = layer.pop("timelines")
                if not isinstance(timelines, dict) or set(timelines) - set(MOTION_EVENTS):
                    raise SceneAuthoringError("evento de movimento não disponível")
                normalized = {
                    event: validate_timeline(frames, kind) for event, frames in timelines.items()
                }
                if active := {event: frames for event, frames in normalized.items() if frames}:
                    layer["timelines"] = active
            if "timelineLoops" in layer:
                loops = layer.pop("timelineLoops")
                if (
                    not isinstance(loops, list)
                    or any(
                        event not in TIMELINE_LOOP_EVENTS
                        or len(layer.get("timelines", {}).get(event, ())) < 2
                        for event in loops
                    )
                    or len(set(loops)) != len(loops)
                ):
                    raise SceneAuthoringError(
                        "repetição exige um evento com duração e que possa repetir"
                    )
                if loops:
                    layer["timelineLoops"] = [
                        event for event in TIMELINE_LOOP_EVENTS if event in loops
                    ]
            if layer["kind"] == "text":
                if len(str(layer.get("text", ""))) > MAX_TEXT_CHARS:
                    raise SceneAuthoringError("texto excede o limite publicado")
                layer["style"] = validate_text_style(layer.get("style", {}))
                if (font_id := layer["style"].get("fontId")) and master_kinds.get(
                    font_id
                ) != "font":
                    raise SceneAuthoringError("a camada de texto precisa de uma fonte do projeto")
            elif "style" in layer:
                raise SceneAuthoringError("tipografia só se aplica a camadas de texto")
            if "content" in layer:
                if version == SCHEMA_VERSION or layer["kind"] not in VISUAL_LAYERS:
                    raise SceneAuthoringError("conteúdo contextual exige uma camada visual v2")
                if content := validate_content(layer.pop("content"), layer["kind"]):
                    alternate = content.get("alternateMediaId")
                    if alternate and alternate not in image_ids:
                        raise SceneAuthoringError("imagem alternativa ausente do projeto")
                    layer["content"] = content
        if "groups" in scene:
            if version == SCHEMA_VERSION:
                raise SceneAuthoringError("grupos exigem um documento de cena v2")
            groups = _validate_groups(scene.pop("groups"), layer_ids)
            if groups:
                scene["groups"] = groups
    result: dict[str, Any] = document
    return result


def _validate_groups(groups: Any, layer_ids: set[str]) -> list[dict[str, Any]]:
    if not isinstance(groups, list) or len(groups) > MAX_LAYERS_PER_SCENE:
        raise SceneAuthoringError("grupos excedem o limite da cena")
    used_ids: set[str] = set()
    used_layers: set[str] = set()
    result: list[dict[str, Any]] = []
    for group in groups:
        if (
            not isinstance(group, Mapping)
            or not {"id", "name", "layerIds"} <= set(group)
            or set(group) - {"id", "name", "layerIds", "parentId"}
        ):
            raise SceneAuthoringError("grupo contém campos inválidos")
        identity, name, members = group["id"], group["name"], group["layerIds"]
        if not isinstance(identity, str) or not _ID.fullmatch(identity) or identity in used_ids:
            raise SceneAuthoringError("grupo com ID inválido ou duplicado")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
            raise SceneAuthoringError("nome de grupo inválido")
        if (
            not isinstance(members, list)
            or any(not isinstance(member, str) for member in members)
            or len(set(members)) != len(members)
            or not set(members) <= layer_ids
            or used_layers.intersection(members)
        ):
            raise SceneAuthoringError("grupo precisa de camadas distintas e exclusivas da cena")
        used_ids.add(identity)
        used_layers.update(members)
        entry = {"id": identity, "name": name.strip(), "layerIds": members}
        parent = group.get("parentId")
        if parent is not None:
            if not isinstance(parent, str):
                raise SceneAuthoringError("grupo pai inválido")
            entry["parentId"] = parent
        result.append(entry)
    by_id = {group["id"]: group for group in result}
    for group in result:
        if not group["layerIds"] and not any(
            child.get("parentId") == group["id"] for child in result
        ):
            raise SceneAuthoringError("grupo precisa ter ao menos um item")
        ancestors = {group["id"]}
        parent = group.get("parentId")
        while parent is not None:
            if parent not in by_id:
                raise SceneAuthoringError("grupo pai não existe nesta cena")
            if parent in ancestors:
                raise SceneAuthoringError("grupos não podem formar ciclos")
            ancestors.add(parent)
            parent = by_id[parent].get("parentId")
    return result


def _group_members(groups: Sequence[Mapping[str, Any]]) -> dict[str, set[str]]:
    """Expand direct membership in the already validated hierarchy."""
    parents = {group["id"]: group.get("parentId") for group in groups}
    members = {group["id"]: set(group["layerIds"]) for group in groups}
    for group in groups:
        parent = group.get("parentId")
        while parent is not None:
            members[parent].update(group["layerIds"])
            parent = parents[parent]
    return members


def _complete_groups(
    groups: Sequence[Mapping[str, Any]], members: Mapping[str, set[str]], selected: set[str]
) -> dict[str, set[str]]:
    complete = {group_id for group_id, leaves in members.items() if leaves <= selected}
    return {
        str(group["id"]): members[group["id"]]
        for group in groups
        if group["id"] in complete and group.get("parentId") not in complete
    }


@dataclass
class SnapResult:
    x: float
    y: float
    guides: tuple[dict[str, Any], ...]


@dataclass
class _CompositionUnit:
    bounds: dict[str, float]
    layers: dict[str, dict[str, float]]


def _edges(x: float, size: float) -> tuple[float, float, float]:
    return x, x + size / 2, x + size


def snap_rect(
    x: float,
    y: float,
    w: float,
    h: float,
    others: Iterable[Mapping[str, Any]],
    threshold: float = SNAP_THRESHOLD,
) -> SnapResult:
    """Snap a rectangle's edges or center to the stage and to other layers."""
    vertical = [0.0, 0.5, 1.0]
    horizontal = [0.0, 0.5, 1.0]
    for other in others:
        vertical.extend(_edges(float(other["x"]), float(other["w"])))
        horizontal.extend(_edges(float(other["y"]), float(other["h"])))
    guides: list[dict[str, Any]] = []

    def best(origin: float, size: float, targets: Sequence[float]) -> tuple[float, float | None]:
        chosen: tuple[float, float] | None = None
        for anchor_offset in (0.0, size / 2, size):
            for target in targets:
                distance = abs(origin + anchor_offset - target)
                if distance <= threshold and (chosen is None or distance < chosen[0]):
                    chosen = (distance, target - anchor_offset)
        if chosen is None:
            return origin, None
        snapped = chosen[1]
        line = next(
            t for t in targets if any(abs(snapped + o - t) < 1e-9 for o in (0, size / 2, size))
        )
        return snapped, line

    nx, vline = best(x, w, vertical)
    ny, hline = best(y, h, horizontal)
    if vline is not None:
        guides.append({"axis": "vertical", "at": vline})
    if hline is not None:
        guides.append({"axis": "horizontal", "at": hline})
    return SnapResult(nx, ny, tuple(guides))


class SceneAuthoringSession:
    """Edit one scene-authoring document with transactional undo/redo."""

    def __init__(self, document: Mapping[str, Any] | None = None) -> None:
        self._data = validate_document(document or new_document())
        self._undo: list[dict[str, Any]] = []
        self._redo: list[dict[str, Any]] = []
        self._baseline: dict[str, Any] = deepcopy(self._data)
        self._clipboard: tuple[list[dict[str, Any]], list[dict[str, Any]]] = ([], [])
        self.selection: list[str] = []
        self._active_group: str | None = None
        self.scene_id: str = str(self._data["scenes"][0]["id"])
        self._counter = 0

    @property
    def document(self) -> dict[str, Any]:
        return deepcopy(self._data)

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    @property
    def dirty(self) -> bool:
        """True when the document differs from the last saved or opened revision."""
        return self._data != self._baseline

    @property
    def clipboard_size(self) -> int:
        return len(self._clipboard[0])

    def mark_saved(self) -> None:
        self._baseline = deepcopy(self._data)

    def replace_document(self, document: Mapping[str, Any]) -> None:
        """Adopt a recovered revision (e.g. a draft) as one undoable edit."""
        validated = validate_document(document)

        def mutate(data: dict[str, Any]) -> None:
            data.clear()
            data.update(deepcopy(validated))

        self._commit(mutate)
        self._repair_context()

    def _scene(self, data: dict[str, Any] | None = None) -> dict[str, Any]:
        source = self._data if data is None else data
        for scene in source["scenes"]:
            if scene["id"] == self.scene_id:
                result: dict[str, Any] = scene
                return result
        raise SceneAuthoringError(f"cena não existe: {self.scene_id}")

    def layers(self) -> list[dict[str, Any]]:
        return deepcopy(self._scene()["layers"])

    def layer_tree(self) -> dict[str, Any]:
        scene = self._scene()
        groups = scene.get("groups", [])
        members = _group_members(groups)
        ids = [layer["id"] for layer in scene["layers"]]
        stack = {layer_id: index for index, layer_id in enumerate(ids)}
        parents = {layer_id: group["id"] for group in groups for layer_id in group["layerIds"]}
        children: dict[str | None, list[tuple[int, str, str]]] = {}
        for layer_id in ids:
            children.setdefault(parents.get(layer_id), []).append(
                (stack[layer_id], "layer", layer_id)
            )
        for group in groups:
            group_id = group["id"]
            rank = max(stack[layer_id] for layer_id in members[group_id])
            children.setdefault(group.get("parentId"), []).append((rank, "group", group_id))

        rows: list[dict[str, Any]] = []

        def visit(parent: str | None, depth: int) -> None:
            for _rank, kind, identity in sorted(children.get(parent, []), reverse=True):
                rows.append({"kind": kind, "id": identity, "parentId": parent, "depth": depth})
                if kind == "group":
                    visit(identity, depth + 1)

        visit(None, 0)
        chosen = set(self.selection)
        active = self._active_group
        if active is None or members.get(active) != chosen:
            active = None
            if len(chosen) > 1:
                active = next(
                    (
                        row["id"]
                        for row in reversed(rows)
                        if row["kind"] == "group" and members[row["id"]] == chosen
                    ),
                    None,
                )
        complete_groups = _complete_groups(groups, members, chosen)
        return {
            "rows": rows,
            "members": {
                group_id: sorted(leaves, key=stack.__getitem__)
                for group_id, leaves in members.items()
            },
            "selectedGroupId": active,
            "compositionGroupIds": list(complete_groups),
            "compositionCount": len(chosen)
            + sum(1 - len(leaves) for leaves in complete_groups.values()),
            "canGroupSelection": (
                len(chosen) >= 2
                and active is None
                and len({parents.get(layer_id) for layer_id in chosen}) == 1
            ),
        }

    def layer(self, layer_id: str) -> dict[str, Any]:
        for layer in self._scene()["layers"]:
            if layer["id"] == layer_id:
                return deepcopy(layer)
        raise SceneAuthoringError(f"camada não existe: {layer_id}")

    def _commit(
        self, mutate: Callable[[dict[str, Any]], None], *, persist: Callable[[], None] | None = None
    ) -> None:
        candidate = deepcopy(self._data)
        mutate(candidate)
        if candidate["schemaVersion"] == SCHEMA_VERSION and any(
            scene.get("groups")
            or any(
                layer.get("timelines")
                or layer.get("progressBar")
                or layer.get("recipe", {}).get("effects")
                or layer.get("recipe", {}).get("crop")
                or layer.get("recipe", {}).get("mask")
                or layer.get("kind") == "wheel"
                or layer.get("variants")
                or layer.get("anchor")
                or layer.get("transform")
                or "opacity" in layer
                or layer.get("content")
                for layer in scene["layers"]
            )
            for scene in candidate["scenes"]
        ):
            candidate.update(schemaVersion=EFFECTS_SCHEMA_VERSION, kind=EFFECTS_KIND)
        validated = validate_document(candidate)
        if validated != self._data:
            if validated["schemaVersion"] == EFFECTS_SCHEMA_VERSION:
                _encode_document(validated)
            if persist is not None:
                persist()
            self._undo.append(self._data)
            del self._undo[:-MAX_HISTORY]
            self._redo.clear()
            self._data = validated

    def undo(self) -> None:
        if self._undo:
            self._redo.append(self._data)
            self._data = self._undo.pop()
            self._repair_context()

    def redo(self) -> None:
        if self._redo:
            self._undo.append(self._data)
            self._data = self._redo.pop()
            self._repair_context()

    def _repair_context(self) -> None:
        scene_ids = [scene["id"] for scene in self._data["scenes"]]
        if self.scene_id not in scene_ids:
            self.scene_id = scene_ids[0]
        present = {layer["id"] for layer in self._scene()["layers"]}
        self.selection = [item for item in self.selection if item in present]

    def _new_id(self, prefix: str, existing: Iterable[str]) -> str:
        taken = set(existing)
        while True:
            self._counter += 1
            candidate = f"{prefix}-{self._counter}"
            if candidate not in taken:
                return candidate

    def _scene_layers(self, data: dict[str, Any]) -> list[dict[str, Any]]:
        for scene in data["scenes"]:
            if scene["id"] == self.scene_id:
                layers: list[dict[str, Any]] = scene["layers"]
                return layers
        raise SceneAuthoringError(f"cena não existe: {self.scene_id}")

    def _editable(self, data: dict[str, Any], layer_id: str) -> dict[str, Any]:
        for layer in self._scene_layers(data):
            if layer["id"] == layer_id:
                if layer.get("locked"):
                    raise SceneAuthoringError(f"camada bloqueada: {layer_id}")
                return layer
        raise SceneAuthoringError(f"camada não existe: {layer_id}")

    # --- media -----------------------------------------------------------
    def import_master(
        self,
        payload: bytes,
        *,
        name: str,
        media_type: str,
        width: int,
        height: int,
        origin: str,
        source_ref: str,
        category: str | None = None,
        persist: Callable[[], None] | None = None,
    ) -> str:
        """Register a master once; reusing the same bytes returns the same ID."""
        identity = master_id(payload)
        if any(item["id"] == identity for item in self._data["masters"]):
            if persist is not None:
                persist()
            return identity

        def mutate(data: dict[str, Any]) -> None:
            if (
                MEDIA_KINDS.get(media_type) in PLAYBACK_KINDS
                or MEDIA_KINDS.get(media_type) == "font"
            ):
                data.update(schemaVersion=EFFECTS_SCHEMA_VERSION, kind=EFFECTS_KIND)
            data["masters"].append(
                {
                    "id": identity,
                    "name": name[:120],
                    "mediaType": media_type,
                    "bytes": len(payload),
                    "width": int(width),
                    "height": int(height),
                    "origin": origin,
                    "sourceRef": source_ref[:512],
                    **({"category": category} if category else {}),
                }
            )

        self._commit(mutate, persist=persist)
        return identity

    def library(self, *, origin: str | None = None, query: str = "") -> list[dict[str, Any]]:
        """Library search/filter: locates masters, never changes how a layer looks."""
        needle = query.casefold().strip()
        return [
            deepcopy(item)
            for item in self._data["masters"]
            if (origin is None or item["origin"] == origin)
            and (not needle or needle in str(item["name"]).casefold())
        ]

    # --- composition ------------------------------------------------------
    def set_media_category(self, media_id: str, category: str) -> None:
        def mutate(data: dict[str, Any]) -> None:
            master = next((item for item in data["masters"] if item["id"] == media_id), None)
            if master is None:
                raise SceneAuthoringError("mídia não está na biblioteca do projeto")
            master["category"] = category

        self._commit(mutate)

    def drop_master(
        self,
        media_id: str,
        x: float,
        y: float,
        *,
        width: float = 0.3,
        content: Any = None,
    ) -> str:
        master = next((m for m in self._data["masters"] if m["id"] == media_id), None)
        if master is None:
            raise SceneAuthoringError("mídia não está na biblioteca do projeto")
        kind = MEDIA_KINDS[master["mediaType"]]
        if kind == "font":
            raise SceneAuthoringError("aplique a fonte a uma camada de texto no inspetor")
        binding = validate_content(content, kind) if content is not None else {}
        w = _clamp(width, MIN_SIZE, 1.0)
        h = w
        if kind == "image":
            h = w * STAGE_ASPECT * master["height"] / master["width"]
        elif kind == "audio":
            h = 0.12
        layer_id = self._new_id("layer", (layer["id"] for layer in self._scene()["layers"]))

        def mutate(data: dict[str, Any]) -> None:
            layers = self._scene_layers(data)
            layers.append(
                {
                    "id": layer_id,
                    "kind": kind,
                    "name": master["name"],
                    "mediaId": media_id,
                    "x": _clamp(x - w / 2, -1.0, 2.0),
                    "y": _clamp(y - h / 2, -1.0, 2.0),
                    "w": w,
                    "h": h,
                    "visible": True,
                    "locked": False,
                    "recipe": default_recipe(),
                    **({"content": binding} if binding else {}),
                }
            )

        self._commit(mutate)
        self.selection = [layer_id]
        return layer_id

    def add_text(self, text: str, x: float, y: float, *, progress_bar: bool = False) -> str:
        layer_id = self._new_id("text", (layer["id"] for layer in self._scene()["layers"]))

        def mutate(data: dict[str, Any]) -> None:
            self._scene_layers(data).append(
                {
                    "id": layer_id,
                    "kind": "text",
                    "name": text[:40] or "Texto",
                    "text": text[:MAX_TEXT_CHARS],
                    "x": x,
                    "y": y,
                    "w": 0.5 if progress_bar else 0.3,
                    "h": 0.028 if progress_bar else 0.08,
                    **({"progressBar": True} if progress_bar else {}),
                    "visible": True,
                    "locked": False,
                    "recipe": default_recipe(),
                    "style": default_text_style(),
                }
            )

        self._commit(mutate)
        self.selection = [layer_id]
        return layer_id

    def add_library_video(self) -> str:
        layer_id = self._new_id("video", (layer["id"] for layer in self._scene()["layers"]))

        def mutate(data: dict[str, Any]) -> None:
            self._scene_layers(data).append(
                {
                    "id": layer_id,
                    "kind": "video",
                    "name": "Vídeo da biblioteca",
                    "x": 0.3,
                    "y": 0.3,
                    "w": 0.4,
                    "h": 0.4,
                    "visible": True,
                    "locked": False,
                    "recipe": default_recipe(),
                    "content": {"field": "videoUrl"},
                    "playback": {"volume": 0, "loop": True, "delayMs": 150},
                }
            )

        self._commit(mutate)
        self.selection = [layer_id]
        return layer_id

    def add_minecraft_avatar(self) -> str:
        layer_id = self._new_id("avatar", (layer["id"] for layer in self._scene()["layers"]))

        def mutate(data: dict[str, Any]) -> None:
            self._scene_layers(data).append(
                {
                    "id": layer_id,
                    "kind": "image",
                    "name": "Avatar do Minecraft",
                    "x": 0.1,
                    "y": 0.25,
                    "w": 0.09,
                    "h": 0.09 * STAGE_ASPECT,
                    "visible": True,
                    "locked": False,
                    "recipe": {**default_recipe(), "fit": "contain"},
                    "content": {"field": MINECRAFT_AVATARS[0]},
                }
            )

        self._commit(mutate)
        self.selection = [layer_id]
        return layer_id

    def select(self, layer_id: str | None, *, extend: bool = False) -> list[str]:
        self._active_group = None
        if layer_id is None:
            self.selection = []
            return []
        self.layer(layer_id)
        return self._select_layers([layer_id], extend=extend)

    def _select_layers(self, ids: list[str], *, extend: bool) -> list[str]:
        if not extend:
            self.selection = list(ids)
        elif all(layer_id in self.selection for layer_id in ids):
            self.selection = [layer_id for layer_id in self.selection if layer_id not in ids]
        else:
            self.selection.extend(layer_id for layer_id in ids if layer_id not in self.selection)
        return list(self.selection)

    def _group(self, scene: Mapping[str, Any], group_id: str) -> dict[str, Any]:
        for group in scene.get("groups", []):
            if group["id"] == group_id:
                result: dict[str, Any] = group
                return result
        raise SceneAuthoringError("grupo não existe nesta cena")

    def select_group(self, group_id: str, *, extend: bool = False) -> list[str]:
        scene = self._scene()
        self._group(scene, group_id)
        members = _group_members(scene.get("groups", []))[group_id]
        self._active_group = None if extend else group_id
        return self._select_layers(
            [layer["id"] for layer in scene["layers"] if layer["id"] in members], extend=extend
        )

    @staticmethod
    def _layer_parent(scene: Mapping[str, Any], layer_id: str) -> str | None:
        for group in scene.get("groups", []):
            if layer_id in group["layerIds"]:
                return str(group["id"])
        return None

    def group_layers(self, layer_ids: Sequence[str], name: str) -> str:
        ids = set(layer_ids)
        if len(ids) < 2:
            raise SceneAuthoringError("selecione pelo menos duas camadas para agrupar")
        scene = self._scene()
        members = [layer["id"] for layer in scene["layers"] if layer["id"] in ids]
        if len(members) != len(ids):
            raise SceneAuthoringError("camadas precisam pertencer à cena aberta")
        groups = scene.get("groups", [])
        parents = {self._layer_parent(scene, member) for member in members}
        if len(parents) != 1:
            raise SceneAuthoringError("selecione camadas do mesmo nível para agrupar")
        parent = parents.pop()
        group_id = self._new_id("group", (group["id"] for group in groups))

        def mutate(data: dict[str, Any]) -> None:
            scene = self._scene(data)
            group: dict[str, Any] = {"id": group_id, "name": name, "layerIds": members}
            if parent is not None:
                owner = self._group(scene, parent)
                owner["layerIds"] = [
                    layer_id for layer_id in owner["layerIds"] if layer_id not in ids
                ]
                group["parentId"] = parent
            scene.setdefault("groups", []).append(group)

        self._commit(mutate)
        self.selection = members
        self._active_group = group_id
        return group_id

    def rename_group(self, group_id: str, name: str) -> None:
        def mutate(data: dict[str, Any]) -> None:
            self._group(self._scene(data), group_id)["name"] = name

        self._commit(mutate)

    def ungroup(self, group_id: str) -> None:
        members = self.select_group(group_id)

        def mutate(data: dict[str, Any]) -> None:
            scene = self._scene(data)
            group = self._group(scene, group_id)
            parent = group.get("parentId")
            if parent is not None:
                self._group(scene, parent)["layerIds"].extend(group["layerIds"])
            for child in scene["groups"]:
                if child.get("parentId") == group_id:
                    child.pop("parentId")
                    if parent is not None:
                        child["parentId"] = parent
            scene["groups"] = [group for group in scene["groups"] if group["id"] != group_id]

        self._commit(mutate)
        self.selection = members
        self._active_group = None

    def move_tree_node(
        self,
        kind: str,
        identity: str,
        placement: str,
        target_kind: str = "",
        target_id: str = "",
    ) -> None:
        """Reparent a node or change its position in the drawing stack as a block."""
        scene = self._scene()
        members = _group_members(scene.get("groups", []))

        def node(node_kind: str, node_id: str) -> tuple[str | None, set[str]]:
            if node_kind == "layer":
                self.layer(node_id)
                return self._layer_parent(scene, node_id), {node_id}
            if node_kind == "group":
                return self._group(scene, node_id).get("parentId"), members[node_id]
            raise SceneAuthoringError("item inválido na árvore")

        source_parent, source_layers = node(kind, identity)
        anchors: set[str] = set()
        if placement == "out":
            if source_parent is None or target_kind or target_id:
                raise SceneAuthoringError("o item já está na raiz ou recebeu um destino inválido")
            destination = self._group(scene, source_parent).get("parentId")
        else:
            if (kind, identity) == (target_kind, target_id):
                raise SceneAuthoringError("escolha outro item como destino")
            target_parent, target_layers = node(target_kind, target_id)
            if placement == "inside" and target_kind == "group":
                destination = target_id
            elif placement in ("before", "after"):
                destination = target_parent
                anchors = target_layers - source_layers
            else:
                raise SceneAuthoringError("destino da movimentação inválido")

        ancestor = destination
        while ancestor is not None:
            if kind == "group" and ancestor == identity:
                raise SceneAuthoringError(
                    "um grupo não pode ser movido para dentro de si ou de um descendente"
                )
            ancestor = self._group(scene, ancestor).get("parentId")

        def mutate(data: dict[str, Any]) -> None:
            scene = self._scene(data)
            if destination != source_parent:
                if kind == "group":
                    group = self._group(scene, identity)
                    group.pop("parentId", None)
                    if destination is not None:
                        group["parentId"] = destination
                else:
                    if source_parent is not None:
                        self._group(scene, source_parent)["layerIds"].remove(identity)
                    if destination is not None:
                        self._group(scene, destination)["layerIds"].append(identity)
                self._prune_groups(scene, set())
            if anchors:
                layers = scene["layers"]
                block = [layer for layer in layers if layer["id"] in source_layers]
                remaining = [layer for layer in layers if layer["id"] not in source_layers]
                indices = [i for i, layer in enumerate(remaining) if layer["id"] in anchors]
                index = max(indices) + 1 if placement == "before" else min(indices)
                scene["layers"] = remaining[:index] + block + remaining[index:]

        self._commit(mutate)
        if kind == "group":
            self.select_group(identity)
        else:
            self.select(identity)

    def _group_rectangles(
        self, group_id: str, aspect: str
    ) -> list[tuple[str, dict[str, float], tuple[float, float, float, float]]]:
        if aspect not in ASPECTS:
            raise SceneAuthoringError(f"proporção não disponível: {aspect}")
        scene = self._scene()
        self._group(scene, group_id)
        ids = _group_members(scene.get("groups", []))[group_id]
        return [
            (layer["id"], effective_geometry(layer, aspect), effective_transform(layer, aspect))
            for layer in scene["layers"]
            if layer["id"] in ids
        ]

    def group_bounds(self, group_id: str, aspect: str) -> dict[str, float]:
        """Axis-aligned envelope of all transformed descendants, including nested groups."""
        rectangles = self._group_rectangles(group_id, aspect)
        return _bounding_rect(
            [_painted_rect(rect, basis, ASPECTS[aspect]) for _, rect, basis in rectangles]
        )

    def set_group_geometry(self, group_id: str, aspect: str, geometry: Any) -> None:
        if (
            not isinstance(geometry, Mapping)
            or not geometry
            or set(geometry) - {"x", "y", "w", "h"}
        ):
            raise SceneAuthoringError("campos inválidos para geometria do grupo")
        old = self.group_bounds(group_id, aspect)
        values = {key: _number(value, key) for key, value in geometry.items()}
        if not all(map(math.isfinite, values.values())):
            raise SceneAuthoringError("geometria do grupo exige valores finitos")
        if any(not MIN_SIZE <= values[key] <= MAX_GROUP_SIZE for key in values.keys() & {"w", "h"}):
            raise SceneAuthoringError("tamanho do grupo fora do limite publicado")
        target = {**old, **values}
        sx, sy = target["w"] / old["w"], target["h"] / old["h"]
        self._transform_group(
            group_id, aspect, (sx, 0, 0, sy), (old["x"], old["y"]), (target["x"], target["y"])
        )

    def rotate_group(self, group_id: str, aspect: str, degrees: float) -> None:
        self.transform_selection(group_id, aspect, group=True, operation="rotate", degrees=degrees)

    def transform_selection(
        self, identity: str, aspect: str, *, group: bool, operation: str, degrees: float = 0
    ) -> None:
        if aspect not in ASPECTS:
            raise SceneAuthoringError("proporção indisponível")
        if group:
            bounds = self.group_bounds(identity, aspect)
            rectangles = self._group_rectangles(identity, aspect)
        else:
            layer = self.layer(identity)
            if layer["kind"] not in VISUAL_LAYERS:
                raise SceneAuthoringError("transformações exigem uma camada visual")
            bounds = effective_geometry(layer, aspect)
            rectangles = [(identity, bounds, effective_transform(layer, aspect))]
        if operation == "rotate":
            matrix = self._rotation(degrees)
        elif operation == "flip-horizontal":
            matrix = (-1.0, 0.0, 0.0, 1.0)
        elif operation == "flip-vertical":
            matrix = (1.0, 0.0, 0.0, -1.0)
        else:
            raise SceneAuthoringError("transformação desconhecida")
        center = bounds["x"] + bounds["w"] / 2, bounds["y"] + bounds["h"] / 2
        self._transform_layers(rectangles, aspect, matrix, center, center)

    @staticmethod
    def _rotation(degrees: float) -> tuple[float, float, float, float]:
        degrees = _number(degrees, "ângulo")
        if not math.isfinite(degrees):
            raise SceneAuthoringError("ângulo exige um valor finito")
        angle = math.radians(math.remainder(degrees, 360))
        cosine, sine = math.cos(angle), math.sin(angle)
        return cosine, -sine, sine, cosine

    def _transform_group(
        self,
        group_id: str,
        aspect: str,
        transform: tuple[float, float, float, float],
        source: tuple[float, float],
        target: tuple[float, float],
    ) -> None:
        self._transform_layers(
            self._group_rectangles(group_id, aspect), aspect, transform, source, target
        )

    def _transform_layers(
        self,
        rectangles: Sequence[tuple[str, dict[str, float], tuple[float, float, float, float]]],
        aspect: str,
        transform: tuple[float, float, float, float],
        source: tuple[float, float],
        target: tuple[float, float],
    ) -> None:
        if transform == IDENTITY_TRANSFORM and source == target:
            return
        a, b, c, d = transform
        ratio = ASPECTS[aspect]

        def mutate(data: dict[str, Any]) -> None:
            for layer_id, rect, (e, f, g, h) in rectangles:
                layer = self._editable(data, layer_id)
                dx = rect["x"] + rect["w"] / 2 - source[0]
                dy = rect["y"] + rect["h"] / 2 - source[1]
                values = {
                    **rect,
                    "x": target[0] + a * dx + b * dy / ratio - rect["w"] / 2,
                    "y": target[1] + c * dx * ratio + d * dy - rect["h"] / 2,
                }
                geometry = _write_layer_geometry(layer, values, aspect)
                matrix = [a * e + b * g, a * f + b * h, c * e + d * g, c * f + d * h]
                if (
                    aspect != BASE_ASPECT
                    or "transform" in geometry
                    or matrix != list(IDENTITY_TRANSFORM)
                ):
                    geometry["transform"] = matrix

        self._commit(mutate)

    def move(
        self,
        layer_ids: Sequence[str],
        dx: float,
        dy: float,
        *,
        snap: bool = True,
        aspect: str = BASE_ASPECT,
    ) -> SnapResult:
        ids = list(dict.fromkeys(layer_ids))
        if not ids or aspect not in ASPECTS:
            raise SceneAuthoringError("selecione camadas e uma proporção disponível")
        layers = [self.layer(item) for item in ids]
        current = [effective_geometry(layer, aspect) for layer in layers]
        ratio = ASPECTS[aspect]
        bounds = [
            _painted_rect(rect, effective_transform(layer, aspect), ratio)
            for layer, rect in zip(layers, current, strict=True)
        ]
        left = min(rect["x"] for rect in bounds) + dx
        top = min(rect["y"] for rect in bounds) + dy
        right = max(rect["x"] + rect["w"] for rect in bounds) + dx
        bottom = max(rect["y"] + rect["h"] for rect in bounds) + dy
        result = SnapResult(left, top, ())
        if snap:
            others = [
                _painted_rect(
                    effective_geometry(layer, aspect), effective_transform(layer, aspect), ratio
                )
                for layer in self._scene()["layers"]
                if layer["id"] not in ids and layer["visible"]
            ]
            result = snap_rect(left, top, right - left, bottom - top, others)
        offset_x = dx + (result.x - left)
        offset_y = dy + (result.y - top)

        def mutate(data: dict[str, Any]) -> None:
            for layer_id, geometry in zip(ids, current, strict=True):
                layer = self._editable(data, layer_id)
                x, y = geometry["x"] + offset_x, geometry["y"] + offset_y
                if aspect == BASE_ASPECT:
                    layer.update(x=x, y=y)
                elif offset_x or offset_y:
                    _write_layer_geometry(layer, {**geometry, "x": x, "y": y}, aspect)

        self._commit(mutate)
        return result

    def resize(
        self, layer_id: str, handle: str, x: float, y: float, *, keep_aspect: bool | None = None
    ) -> dict[str, Any]:
        """Drag a handle to a stage point. Corners keep aspect by default."""
        if handle not in HANDLES:
            raise SceneAuthoringError(f"alça desconhecida: {handle}")
        layer = self.layer(layer_id)
        left, top = layer["x"], layer["y"]
        right, bottom = left + layer["w"], top + layer["h"]
        if "w" in handle:
            left = min(x, right - MIN_SIZE)
        if "e" in handle:
            right = max(x, left + MIN_SIZE)
        if "n" in handle:
            top = min(y, bottom - MIN_SIZE)
        if "s" in handle:
            bottom = max(y, top + MIN_SIZE)
        corner = len(handle) == 2
        if keep_aspect if keep_aspect is not None else corner:
            ratio = layer["w"] / layer["h"]
            width = right - left
            height = width / ratio
            if "n" in handle:
                top = bottom - height
            else:
                bottom = top + height

        def mutate(data: dict[str, Any]) -> None:
            target = self._editable(data, layer_id)
            target.update(x=left, y=top, w=right - left, h=bottom - top)

        self._commit(mutate)
        return self.layer(layer_id)

    def _composition_units(
        self, layer_ids: Sequence[str], aspect: str, keep_groups: bool
    ) -> list[_CompositionUnit]:
        if aspect not in ASPECTS:
            raise SceneAuthoringError("proporção de composição inválida")
        ids = set(layer_ids)
        scene = self._scene()
        layers = [layer for layer in scene["layers"] if layer["id"] in ids]
        if len(layers) != len(ids) or any(layer.get("locked") for layer in layers):
            raise SceneAuthoringError("a seleção contém camadas ausentes ou bloqueadas")
        groups = scene.get("groups", []) if keep_groups else []
        complete = _complete_groups(groups, _group_members(groups), ids)
        owners = {
            layer_id: group_id for group_id, leaves in complete.items() for layer_id in leaves
        }
        nominal: dict[tuple[str, str], dict[str, dict[str, float]]] = {}
        painted: dict[tuple[str, str], list[dict[str, float]]] = {}
        for layer in layers:
            layer_id = layer["id"]
            key = ("group", owners[layer_id]) if layer_id in owners else ("layer", layer_id)
            geometry = effective_geometry(layer, aspect)
            nominal.setdefault(key, {})[layer_id] = geometry
            painted.setdefault(key, []).append(
                _painted_rect(geometry, effective_transform(layer, aspect), ASPECTS[aspect])
            )
        return [
            _CompositionUnit(_bounding_rect(painted[key]), values)
            for key, values in nominal.items()
        ]

    def _offset_composition(
        self, placements: Sequence[tuple[_CompositionUnit, float]], axis: str, aspect: str
    ) -> None:
        def mutate(data: dict[str, Any]) -> None:
            for unit, offset in placements:
                if abs(offset) <= 1e-10:
                    continue
                for layer_id, geometry in unit.layers.items():
                    layer = self._editable(data, layer_id)
                    _write_layer_geometry(
                        layer, {**geometry, axis: geometry[axis] + offset}, aspect
                    )

        self._commit(mutate)

    def align(
        self,
        layer_ids: Sequence[str],
        mode: str,
        aspect: str = BASE_ASPECT,
        *,
        keep_groups: bool = False,
    ) -> None:
        """Align one unit to the stage or several units to their combined bounds."""
        if mode not in ALIGN_MODES:
            raise SceneAuthoringError(f"alinhamento desconhecido: {mode}")
        units = self._composition_units(layer_ids, aspect, keep_groups)
        if not units:
            raise SceneAuthoringError("selecione ao menos uma camada")
        axis, size = ("x", "w") if mode in {"left", "hcenter", "right"} else ("y", "h")
        factor = 0.5 if mode in {"hcenter", "vcenter"} else float(mode in {"right", "bottom"})
        reference = (
            {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}
            if len(units) == 1
            else _bounding_rect([unit.bounds for unit in units])
        )
        target = reference[axis] + factor * reference[size]
        self._offset_composition(
            [(unit, target - (unit.bounds[axis] + factor * unit.bounds[size])) for unit in units],
            axis,
            aspect,
        )

    def distribute(
        self,
        layer_ids: Sequence[str],
        axis: str,
        aspect: str = BASE_ASPECT,
        *,
        keep_groups: bool = False,
    ) -> None:
        """Equalize the gaps between selected units within their combined span."""
        if axis not in ("x", "y"):
            raise SceneAuthoringError("eixo de distribuição inválido")
        units = self._composition_units(layer_ids, aspect, keep_groups)
        if len(units) < 3:
            raise SceneAuthoringError("selecione pelo menos três itens para distribuir")
        size = "w" if axis == "x" else "h"
        units.sort(key=lambda unit: unit.bounds[axis])
        position = units[0].bounds[axis]
        end = max(unit.bounds[axis] + unit.bounds[size] for unit in units)
        space = end - position - sum(unit.bounds[size] for unit in units)
        if space < -1e-10:
            raise SceneAuthoringError("afaste os itens para abrir espaço no eixo escolhido")
        gap = max(0.0, space) / (len(units) - 1)
        placements = []
        for unit in units:
            placements.append((unit, position - unit.bounds[axis]))
            position += unit.bounds[size] + gap
        self._offset_composition(placements, axis, aspect)

    def reorder(self, layer_id: str, index: int) -> None:
        def mutate(data: dict[str, Any]) -> None:
            layers = self._scene_layers(data)
            position = next(i for i, layer in enumerate(layers) if layer["id"] == layer_id)
            layer = layers.pop(position)
            layers.insert(max(0, min(index, len(layers))), layer)

        self.layer(layer_id)
        self._commit(mutate)

    def set_flag(self, layer_id: str, flag: str, value: bool) -> None:
        if flag not in {"visible", "locked", "indexOverlay"}:
            raise SceneAuthoringError(f"propriedade não editável: {flag}")

        def mutate(data: dict[str, Any]) -> None:
            for layer in self._scene_layers(data):
                if layer["id"] == layer_id:
                    if flag == "indexOverlay":
                        if layer.get("locked"):
                            raise SceneAuthoringError(f"camada bloqueada: {layer_id}")
                        data.update(schemaVersion=EFFECTS_SCHEMA_VERSION, kind=EFFECTS_KIND)
                    layer[flag] = bool(value)
                    return
            raise SceneAuthoringError(f"camada não existe: {layer_id}")

        self._commit(mutate)

    def set_opacity(self, layer_id: str, value: Any) -> None:
        opacity = _number(value, "opacidade")
        if not 0 <= opacity <= 1:
            raise SceneAuthoringError("opacidade precisa estar entre 0 e 1")

        def mutate(data: dict[str, Any]) -> None:
            layer = self._editable(data, layer_id)
            if opacity == 1:
                layer.pop("opacity", None)
            else:
                layer["opacity"] = opacity

        self._commit(mutate)

    def set_recipe(self, layer_id: str, **changes: Any) -> dict[str, Any]:
        def mutate(data: dict[str, Any]) -> None:
            layer = self._editable(data, layer_id)
            layer["recipe"] = validate_recipe({**layer["recipe"], **changes})

        self._commit(mutate)
        recipe: dict[str, Any] = self.layer(layer_id)["recipe"]
        return recipe

    def set_timeline(
        self, layer_id: str, event: str, frames: Any, *, repeat: bool | None = None
    ) -> None:
        if event not in MOTION_EVENTS:
            raise SceneAuthoringError("evento de movimento não disponível")
        if repeat is not None and type(repeat) is not bool:
            raise SceneAuthoringError("modo de repetição inválido")

        def mutate(data: dict[str, Any]) -> None:
            layer = self._editable(data, layer_id)
            timeline = validate_timeline(frames, layer["kind"])
            if repeat and (event not in TIMELINE_LOOP_EVENTS or len(timeline) < 2):
                raise SceneAuthoringError(
                    "repetição exige um evento com duração e que possa repetir"
                )
            loops = list(layer.get("timelineLoops", []))
            if event in loops and (repeat is False or len(timeline) < 2):
                loops.remove(event)
            if repeat and event not in loops:
                loops.append(event)
            if loops:
                layer["timelineLoops"] = loops
            else:
                layer.pop("timelineLoops", None)
            if timeline:
                layer.setdefault("timelines", {})[event] = timeline
            elif "timelines" in layer:
                layer["timelines"].pop(event, None)

        self._commit(mutate)

    def set_geometry(
        self,
        layer_id: str,
        *,
        x: float | None = None,
        y: float | None = None,
        w: float | None = None,
        h: float | None = None,
        aspect: str = BASE_ASPECT,
    ) -> dict[str, Any]:
        """Exact numeric edit (normalized stage units).

        ``aspect`` other than 16:9 writes that layer's variant for the aspect,
        starting from its effective geometry there; the base stays untouched.
        """
        if aspect not in ASPECTS:
            raise SceneAuthoringError(f"proporção não disponível: {aspect}")
        current = effective_geometry(self.layer(layer_id), aspect)
        values = {
            "x": current["x"] if x is None else _clamp(_number(x, "x"), -1.0, 2.0),
            "y": current["y"] if y is None else _clamp(_number(y, "y"), -1.0, 2.0),
            "w": current["w"] if w is None else _number(w, "largura"),
            "h": current["h"] if h is None else _number(h, "altura"),
        }
        if values["w"] < MIN_SIZE or values["h"] < MIN_SIZE:
            raise SceneAuthoringError("camada abaixo do tamanho mínimo")
        if values["w"] > 3.0 or values["h"] > 3.0:
            raise SceneAuthoringError("camada acima do tamanho máximo")

        def mutate(data: dict[str, Any]) -> None:
            layer = self._editable(data, layer_id)
            _write_layer_geometry(layer, values, aspect)

        self._commit(mutate)
        return self.layer(layer_id)

    def clear_variant(self, layer_id: str, aspect: str) -> None:
        """Return to the inherited or anchored geometry for ``aspect``."""
        if aspect not in ASPECTS or aspect == BASE_ASPECT:
            raise SceneAuthoringError("só variantes 16:10 e 21:9 podem ser removidas")

        def mutate(data: dict[str, Any]) -> None:
            layer = self._editable(data, layer_id)
            variants = layer.get("variants", {})
            variants.pop(aspect, None)
            if not variants:
                layer.pop("variants", None)

        self._commit(mutate)

    def set_anchor(self, layer_id: str, anchor: str) -> None:
        if not isinstance(anchor, str) or (
            anchor != "proportional" and anchor not in LAYER_ANCHORS
        ):
            raise SceneAuthoringError("posição de âncora não disponível")

        def mutate(data: dict[str, Any]) -> None:
            layer = self._editable(data, layer_id)
            if layer["kind"] == "audio":
                raise SceneAuthoringError("âncora só se aplica a camadas visuais")
            if anchor == "proportional":
                layer.pop("anchor", None)
            else:
                layer["anchor"] = anchor

        self._commit(mutate)

    def add_wheel(self, media_ids: Sequence[str], x: float = 0.1, y: float = 0.35) -> str:
        """Create a wheel from library logos; each item keeps its one master."""
        layer_id = self._new_id("wheel", (layer["id"] for layer in self._scene()["layers"]))
        wheel = {**default_wheel(), "items": [str(item) for item in media_ids]}

        def mutate(data: dict[str, Any]) -> None:
            self._scene_layers(data).append(
                {
                    "id": layer_id,
                    "kind": "wheel",
                    "name": "Wheel",
                    "x": float(x),
                    "y": float(y),
                    "w": 0.8,
                    "h": 0.3,
                    "visible": True,
                    "locked": False,
                    "recipe": default_recipe(),
                    "wheel": wheel,
                }
            )

        self._commit(mutate)
        self.selection = [layer_id]
        return layer_id

    def set_wheel(self, layer_id: str, **changes: Any) -> dict[str, Any]:
        """Edit items, focus, sizes and the side/centre/motion groups (merged)."""
        if self.layer(layer_id)["kind"] != "wheel":
            raise SceneAuthoringError("camada não é uma wheel")

        def mutate(data: dict[str, Any]) -> None:
            layer = self._editable(data, layer_id)
            wheel = deepcopy(layer["wheel"])
            for key, value in changes.items():
                if key in ("side", "center", "motion") and isinstance(value, Mapping):
                    wheel[key] = {**wheel[key], **dict(value)}
                else:
                    wheel[key] = value
            layer["wheel"] = wheel

        self._commit(mutate)
        wheel: dict[str, Any] = self.layer(layer_id)["wheel"]
        return wheel

    def set_text(self, layer_id: str, *, text: str | None = None, **style: Any) -> dict[str, Any]:
        """Edit the content and typography of a text layer."""
        if self.layer(layer_id)["kind"] != "text":
            raise SceneAuthoringError("camada não é de texto")

        def mutate(data: dict[str, Any]) -> None:
            layer = self._editable(data, layer_id)
            if text is not None:
                layer["text"] = str(text)
            layer["style"] = validate_text_style({**layer.get("style", {}), **style})

        self._commit(mutate)
        return self.layer(layer_id)

    def set_content(self, layer_id: str, content: Any) -> None:
        def mutate(data: dict[str, Any]) -> None:
            layer = self._editable(data, layer_id)
            if layer["kind"] not in VISUAL_LAYERS:
                raise SceneAuthoringError("conteúdo contextual exige uma camada visual")
            fields = validate_content(content, layer["kind"])
            if fields:
                layer["content"] = fields
            else:
                layer.pop("content", None)

        self._commit(mutate)

    def set_playback(self, layer_id: str, values: Any) -> None:
        if not isinstance(values, Mapping):
            raise SceneAuthoringError("controles de reprodução inválidos")

        def mutate(data: dict[str, Any]) -> None:
            layer = self._editable(data, layer_id)
            if layer["kind"] not in PLAYBACK_KINDS:
                raise SceneAuthoringError("esta camada não tem reprodução")
            layer["playback"] = validate_playback({**layer["playback"], **values}, layer["kind"])

        self._commit(mutate)

    def rename_layer(self, layer_id: str, name: str) -> None:
        label = str(name).strip()[:80]
        if not label:
            raise SceneAuthoringError("nome da camada não pode ficar vazio")

        def mutate(data: dict[str, Any]) -> None:
            for layer in self._scene_layers(data):
                if layer["id"] == layer_id:
                    layer["name"] = label
                    return
            raise SceneAuthoringError(f"camada não existe: {layer_id}")

        self._commit(mutate)

    def _copy_sources(
        self, layer_ids: Sequence[str]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        if not layer_ids:
            raise SceneAuthoringError("selecione ao menos uma camada para copiar")
        order = {layer["id"]: i for i, layer in enumerate(self._scene()["layers"])}
        ids = set(layer_ids)
        chosen = sorted(ids, key=lambda item: order.get(item, -1))
        scene = self._scene()
        groups = scene.get("groups", [])
        members = _group_members(groups)
        excluded: set[str] = set()
        active = self._active_group
        if active is not None and members.get(active) != ids:
            active = None
        if active is not None:
            parent = self._group(scene, active).get("parentId")
            while parent is not None:
                excluded.add(parent)
                parent = self._group(scene, parent).get("parentId")
        chosen_groups = [
            group
            for group in groups
            if (len(ids) > 1 or active is not None)
            and group["id"] not in excluded
            and members[group["id"]] <= ids
        ]
        return [self.layer(item) for item in chosen], deepcopy(chosen_groups)

    def copy(self, layer_ids: Sequence[str]) -> int:
        """Copy layers and any complete groups in the selection."""
        self._clipboard = self._copy_sources(layer_ids)
        return self.clipboard_size

    def paste(self) -> list[str]:
        """Paste clipboard layers into the current scene with new IDs, offset and selected."""
        if not self.clipboard_size:
            raise SceneAuthoringError("a área de transferência está vazia")
        return self._insert_copies(*self._clipboard)

    def duplicate(self, layer_ids: Sequence[str]) -> list[str]:
        return self._insert_copies(*self._copy_sources(layer_ids))

    def _insert_copies(
        self, sources: Sequence[Mapping[str, Any]], groups: Sequence[Mapping[str, Any]]
    ) -> list[str]:
        masters = {master["id"] for master in self._data["masters"]}
        taken = [layer["id"] for layer in self._scene()["layers"]]
        copies: list[dict[str, Any]] = []
        remapped: dict[str, str] = {}
        copied_groups: list[dict[str, Any]] = []
        for source in sources:
            if _requires_master(source) and source.get("mediaId") not in masters:
                raise SceneAuthoringError("a mídia copiada não está mais na biblioteca do projeto")
            clone = deepcopy(dict(source))
            clone["id"] = self._new_id(str(source["kind"]), taken)
            taken.append(clone["id"])
            clone["x"] = float(clone["x"]) + PASTE_OFFSET
            clone["y"] = float(clone["y"]) + PASTE_OFFSET
            for variant in clone.get("variants", {}).values():
                variant["x"] += PASTE_OFFSET
                variant["y"] += PASTE_OFFSET
            clone["locked"] = False
            remapped[str(source["id"])] = clone["id"]
            copies.append(clone)

        def mutate(data: dict[str, Any]) -> None:
            scene = self._scene(data)
            scene["layers"].extend(copies)
            group_ids = [group["id"] for group in scene.get("groups", [])]
            new_groups: dict[str, str] = {}
            for group in groups:
                group_id = self._new_id("group", group_ids)
                group_ids.append(group_id)
                new_groups[group["id"]] = group_id
            for group in groups:
                target = scene.setdefault("groups", [])
                entry = {
                    "id": new_groups[group["id"]],
                    "name": group["name"],
                    "layerIds": [remapped[member] for member in group["layerIds"]],
                }
                if parent := new_groups.get(group.get("parentId", "")):
                    entry["parentId"] = parent
                target.append(entry)
                copied_groups.append(entry)

        self._commit(mutate)
        self.selection = [item["id"] for item in copies]
        copied_members = _group_members(copied_groups)
        self._active_group = next(
            (
                group["id"]
                for group in copied_groups
                if "parentId" not in group and copied_members[group["id"]] == set(self.selection)
            ),
            None,
        )
        return list(self.selection)

    def _prune_groups(self, scene: dict[str, Any], removed: set[str]) -> None:
        groups = scene.get("groups", [])
        for group in groups:
            group["layerIds"] = [item for item in group["layerIds"] if item not in removed]
        while groups:
            parents = {group.get("parentId") for group in groups}
            retained = [group for group in groups if group["layerIds"] or group["id"] in parents]
            if len(retained) == len(groups):
                scene["groups"] = groups
                return
            groups = retained
        scene.pop("groups", None)

    def remove_layers(self, layer_ids: Sequence[str]) -> None:
        ids = {str(item) for item in layer_ids}
        if not ids:
            raise SceneAuthoringError("selecione ao menos uma camada para remover")
        for layer_id in ids:
            self.layer(layer_id)

        def mutate(data: dict[str, Any]) -> None:
            scene = self._scene(data)
            layers = scene["layers"]
            for layer in layers:
                if layer["id"] in ids and layer.get("locked"):
                    raise SceneAuthoringError(f"camada bloqueada: {layer['id']}")
            layers[:] = [layer for layer in layers if layer["id"] not in ids]
            self._prune_groups(scene, ids)

        self._commit(mutate)
        self._repair_context()

    def rename_scene(self, scene_id: str, name: str) -> None:
        label = str(name).strip()[:80]
        if not label:
            raise SceneAuthoringError("nome da cena não pode ficar vazio")

        def mutate(data: dict[str, Any]) -> None:
            for scene in data["scenes"]:
                if scene["id"] == scene_id:
                    scene["name"] = label
                    return
            raise SceneAuthoringError(f"cena não existe: {scene_id}")

        self._commit(mutate)

    def remove_scene(self, scene_id: str) -> None:
        if scene_id not in {scene["id"] for scene in self._data["scenes"]}:
            raise SceneAuthoringError(f"cena não existe: {scene_id}")
        if len(self._data["scenes"]) == 1:
            raise SceneAuthoringError("o projeto precisa de ao menos uma cena")
        self._commit(
            lambda data: data.__setitem__(
                "scenes", [scene for scene in data["scenes"] if scene["id"] != scene_id]
            )
        )
        if self.scene_id == scene_id:
            self.scene_id = str(self._data["scenes"][0]["id"])
            self.selection = []

    def remove_layer(self, layer_id: str) -> None:
        def mutate(data: dict[str, Any]) -> None:
            scene = self._scene(data)
            scene["layers"] = [layer for layer in scene["layers"] if layer["id"] != layer_id]
            self._prune_groups(scene, {layer_id})

        self.layer(layer_id)
        self._commit(mutate)
        self._repair_context()

    def add_scene(self, name: str) -> str:
        scene_id = self._new_id("scene", (scene["id"] for scene in self._data["scenes"]))
        self._commit(
            lambda data: data["scenes"].append({"id": scene_id, "name": name[:80], "layers": []})
        )
        self.scene_id = scene_id
        self.selection = []
        self._active_group = None
        return scene_id

    def open_scene(self, scene_id: str) -> None:
        if scene_id not in {scene["id"] for scene in self._data["scenes"]}:
            raise SceneAuthoringError(f"cena não existe: {scene_id}")
        self.scene_id = scene_id
        self.selection = []
        self._active_group = None

    def set_collection(self, name: Any) -> None:
        label = validate_collection(name)

        def mutate(data: dict[str, Any]) -> None:
            scene = self._scene(data)
            if label:
                data.update(schemaVersion=EFFECTS_SCHEMA_VERSION, kind=EFFECTS_KIND)
                scene["collection"] = label
            else:
                scene.pop("collection", None)

        self._commit(mutate)

    def media_report(
        self, locate: Callable[[Mapping[str, Any]], bytes | None]
    ) -> list[dict[str, str]]:
        return [resolve_master(master, locate) for master in self._data["masters"]]


def serialize(document: Mapping[str, Any]) -> bytes:
    return _encode_document(validate_document(document))


def _encode_document(document: Mapping[str, Any]) -> bytes:
    payload = json.dumps(document, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
    if len(payload) > MAX_DOCUMENT_BYTES:
        raise SceneAuthoringError("documento de cena excede o limite")
    return payload


def parse(payload: bytes) -> dict[str, Any]:
    if len(payload) > MAX_DOCUMENT_BYTES:
        raise SceneAuthoringError("documento de cena excede o limite")
    try:
        raw = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SceneAuthoringError("arquivo de cena inválido") from exc
    if not isinstance(raw, dict):
        raise SceneAuthoringError("arquivo de cena inválido")
    return validate_document(raw)


def save(path: Path, document: Mapping[str, Any]) -> None:
    """Atomic write: a failed write leaves the previous file intact."""
    fs.write_atomic(path, serialize(document))


def load(path: Path) -> dict[str, Any]:
    return parse(path.read_bytes())


# --- compilation for the shared scene renderer -----------------------------

COMPILED_VIEW_ID = "system"


def _recipe_is_neutral(recipe: Mapping[str, Any]) -> bool:
    return bool(
        recipe["preset"] == "none" and recipe["brightness"] == 0.0 and recipe["saturation"] == 1.0
    )


def recipe_effects(recipe: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Allowlisted renderer effects for a recipe (same mapping as the editor)."""
    effects: list[dict[str, Any]] = []
    saturation = -1.0 if recipe["preset"] == "mono" else float(recipe["saturation"]) - 1.0
    if saturation != 0:
        effects.append(
            {"type": "saturation", "parameters": {"amount": max(-1.0, min(1.0, saturation))}}
        )
    if float(recipe["brightness"]) != 0:
        effects.append(
            {"type": "brightness", "parameters": {"amount": float(recipe["brightness"])}}
        )
    if recipe["preset"] in ("warm", "cool"):
        effects.append(
            {
                "type": "colorize",
                "parameters": {
                    "strength": 0.25,
                    "color": "#ff9a3c" if recipe["preset"] == "warm" else "#3c9aff",
                },
            }
        )
    by_type = {effect["type"]: effect for effect in effects}
    for node in recipe.get("effects", []):
        effect_type = node["type"]
        by_type[effect_type] = {
            "type": effect_type,
            "parameters": {key: value for key, value in node.items() if key != "type"},
        }
    return list(by_type.values())


def _compile_timeline(
    layer: Mapping[str, Any], frames: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    previous = 0
    animated_blur = any("blur" in frame for frame in frames)
    blur = (
        next(
            (
                node["parameters"]["radius"]
                for node in recipe_effects(layer["recipe"])
                if node["type"] == "blur"
            ),
            0,
        )
        if animated_blur
        else 0
    )
    for frame in frames:
        values = {
            "x": layer["x"] + frame["offsetX"],
            "y": layer["y"] + frame["offsetY"],
            "alpha": frame["opacity"],
            "scale": frame["scale"],
        }
        if animated_blur:
            blur = frame.get("blur", blur)
            values["blur"] = blur
        time = frame["timeMs"]
        blocks.append(
            {
                "duration": (time - previous) / 1000,
                "animations": [
                    {"property": channel, "to": value, "easing": frame["easing"]}
                    for channel, value in values.items()
                ],
            }
        )
        previous = time
    return blocks


REFERENCE_STAGE = (1280.0, 720.0)


def wheel_asset_recipes(wheel: Mapping[str, Any]) -> dict[str, Any]:
    """Side and centre derived from the same master by recipe (no edited copies)."""
    side = wheel["side"]
    center = wheel["center"]
    side_node = (
        {"type": "grayscale", "parameters": {"amount": 1.0}}
        if side["mode"] == "grayscale"
        else {"type": "silhouette", "parameters": {"color": side["color"], "opacity": 1.0}}
    )
    center_nodes: list[dict[str, Any]] = []
    if center["saturation"] != 1.0:
        center_nodes.append({"type": "saturation", "parameters": {"amount": center["saturation"]}})
    if center["outlineWidth"] > 0:
        center_nodes.append(
            {
                "type": "outline",
                "parameters": {
                    "width": max(1.0, float(center["outlineWidth"])),
                    "color": center["outlineColor"],
                    "opacity": 1.0,
                    "position": "outer",
                    "mask": "alpha",
                },
            }
        )
    return {
        "side": {"source": "logo", "nodes": [side_node], "fallback": "source"},
        "center": {"source": "logo", "nodes": center_nodes, "fallback": "source"},
    }


def compile_wheel(layer: Mapping[str, Any], master_source: Callable[[str], str]) -> dict[str, Any]:
    """Resolve the wheel once per focus position through the shared layout engine.

    ``states[i]`` is the ``SceneRepeater`` layout with item ``i`` in the centre;
    entries keep their identity key across states, so the renderer retargets
    the same delegates and the motion transitions stay interruptible.
    """
    from steamzero.domain.scene_layout import (
        LayoutBounds,
        LayoutRecipeBook,
        resolve_scene_layouts,
    )

    wheel = layer["wheel"]
    bounds_w = REFERENCE_STAGE[0] * float(layer["w"])
    bounds_h = REFERENCE_STAGE[1] * float(layer["h"])
    rows = [
        {"id": f"item-{index}", "logoUrl": master_source(media_id), "mediaId": media_id}
        for index, media_id in enumerate(wheel["items"])
    ]
    side, center, motion = wheel["side"], wheel["center"], wheel["motion"]
    duration = int(motion["durationMs"])
    transition = {"duration": duration, "easing": motion["easing"]}
    states = []
    for selected in range(len(rows)):
        book = LayoutRecipeBook.from_dict(
            {
                "schemaVersion": 1,
                "layouts": {
                    "wheel": {
                        "source": "wheel.items",
                        "kind": "wheel",
                        "direction": "horizontal",
                        "selected": selected,
                        "maxItems": len(rows),
                        "gap": float(wheel["gap"]) * bounds_w,
                        "item": {
                            "width": max(8.0, float(wheel["itemWidth"]) * bounds_w),
                            "height": max(8.0, float(wheel["itemHeight"]) * bounds_h),
                        },
                        "template": {
                            "id": "logo",
                            "kind": "image",
                            # Papel de mídia publicado "logo": a URI passa pela validação
                            # pública do resolvedor, como em qualquer tema.
                            "properties": {"source": {"binding": "item.logoUrl", "fallback": ""}},
                        },
                        "imageRecipes": {"normal": "side", "focused": "center"},
                        "offset": {
                            "minScale": float(side["scale"]),
                            "minOpacity": float(side["opacity"]),
                            "scaleStep": max(0.0, min(0.5, 1.0 - float(side["scale"]))),
                            "opacityStep": max(0.0, min(0.5, 1.0 - float(side["opacity"]))),
                        },
                        "highlight": {"scale": float(center["scale"]), "opacity": 1.0},
                        "motion": {
                            "enter": "wheel-move",
                            "exit": "wheel-move",
                            "move": "wheel-move",
                            "interruption": motion["interruption"],
                        },
                    }
                },
            }
        )
        resolved = resolve_scene_layouts(
            book,
            {"wheel": {"items": rows}},
            bounds=LayoutBounds(bounds_w, bounds_h),
            asset_recipes=wheel_asset_recipes(wheel),
            motion={"transitions": {"wheel-move": transition}, "states": {}},
        ).to_qml_object()
        states.append(resolved["layouts"]["wheel"])
    return {
        "states": states,
        "selected": int(wheel["selected"]),
        "count": len(rows),
        "bounds": {"width": bounds_w, "height": bounds_h},
        "items": [row["mediaId"] for row in rows],
        "focusIndicator": {"outlineColor": center["outlineColor"]},
    }


def compile_scene(
    document: Mapping[str, Any],
    scene_id: str,
    master_source: Callable[[str], str],
) -> dict[str, Any]:
    """Translate one authored scene into the compiled-scene IR of the Launcher.

    The IR is the one ``SceneEsdeView`` already renders for imported scenes
    (normalized ``layout`` and ``appearance`` per element), so the Studio and
    the Launcher can draw the same persisted revision with the same component.
    Recipe effects, exact ``cover`` with focal point and typography travel in
    ``appearance``; a renderer that cannot draw an effect (Qt software backend)
    reports the element as ``partial`` at runtime instead of success (22.8).
    ``master_source`` maps a master SHA-256 to the URI the renderer loads.
    """
    data = validate_document(document)
    scene = next((item for item in data["scenes"] if item["id"] == scene_id), None)
    if scene is None:
        raise SceneAuthoringError(f"cena não existe: {scene_id}")
    elements: list[dict[str, Any]] = []
    losses: list[dict[str, str]] = []
    for index, layer in enumerate(scene["layers"]):
        element: dict[str, Any] = {
            "id": f"{scene_id}-{layer['id']}",
            "name": str(layer["name"]),
            "kind": layer["kind"],
            "layout": {
                "x": float(layer["x"]),
                "y": float(layer["y"]),
                "width": float(layer["w"]),
                "height": float(layer["h"]),
            },
            "appearance": {"layer": index, "visible": bool(layer["visible"])},
            "origin": {"kind": data["kind"], "sceneId": scene_id, "layerId": str(layer["id"])},
        }
        if action := layer.get("content", {}).get("action"):
            element["sceneAction"] = action
        if layer.get("timelineLoops"):
            element["motionLoops"] = layer["timelineLoops"]
        if layer.get("indexOverlay"):
            element["appearance"]["indexOverlay"] = True
        if "opacity" in layer:
            element["appearance"]["opacity"] = layer["opacity"]
        if layer.get("variants"):
            element["variants"] = {
                aspect: {
                    "x": geometry["x"],
                    "y": geometry["y"],
                    "width": geometry["w"],
                    "height": geometry["h"],
                    **({"transform": geometry["transform"]} if "transform" in geometry else {}),
                }
                for aspect, geometry in layer["variants"].items()
            }
        if "transform" in layer:
            element["layout"]["transform"] = layer["transform"]
        if anchor := layer.get("anchor"):
            x, y = LAYER_ANCHORS[anchor]
            element["anchor"] = {
                "x": x,
                "y": y,
                "referenceAspect": STAGE_ASPECT,
                "minimumSize": MIN_SIZE,
            }
        if layer["kind"] == "image":
            media_id = layer.get("mediaId")
            if media_id is not None:
                element["source"] = master_source(str(media_id))
            content = layer.get("content", {})
            if alternate := content.get("alternateMediaId"):
                element["contextualImage"] = {
                    "alternateSource": master_source(str(alternate)),
                    **{
                        key: content[key]
                        for key in ("platformId", "hourStart", "hourEnd")
                        if key in content
                    },
                }
            if media_field := content.get("field"):
                element["contextualImage"] = {
                    "source": (
                        "controllers"
                        if media_field in CONTROLLER_ICONS
                        else "minecraftPlayers"
                        if media_field in MINECRAFT_AVATARS
                        else "save"
                        if media_field == SAVE_IMAGE_FIELD
                        else "item"
                    ),
                    "field": media_field,
                    "valueType": "string",
                }
                if "coverOffset" in content:
                    element["contextualImage"]["coverOffset"] = content["coverOffset"]
            recipe = layer["recipe"]
            element["appearance"].update(
                fit=recipe["fit"],
                focalX=float(recipe["focalX"]),
                focalY=float(recipe["focalY"]),
                effects=recipe_effects(recipe),
            )
            master = next((m for m in data["masters"] if m["id"] == media_id), None)
            if master is not None:
                element["appearance"].update(
                    sourceWidth=int(master["width"]), sourceHeight=int(master["height"])
                )
            if "crop" in recipe:
                element["appearance"]["crop"] = dict(recipe["crop"])
            if "mask" in recipe:
                element["appearance"]["mask"] = dict(recipe["mask"])
        elif layer["kind"] == "wheel":
            element["wheel"] = compile_wheel(layer, master_source)
        elif layer.get("progressBar"):
            element["kind"] = "progress"
            element["appearance"]["color"] = layer["style"]["color"]
        elif layer["kind"] in PLAYBACK_KINDS:
            if media_id := layer.get("mediaId"):
                element["source"] = master_source(str(media_id))
            element["playback"] = dict(layer["playback"])
            if layer["kind"] == "video" and layer.get("content", {}).get("field") == "videoUrl":
                element["binding"] = {"source": "item", "field": "videoUrl", "valueType": "string"}
        else:
            style = layer["style"]
            element["text"] = str(layer.get("text", ""))
            content = layer.get("content", {})
            if field := content.get("field"):
                element["kind"] = "boundText"
                element["binding"] = {
                    "source": (
                        "scene"
                        if field in SCENE_CONTEXT_TEXT
                        else "controllers"
                        if field in CONTROLLER_NAMES
                        else "minecraftPlayers"
                        if field in MINECRAFT_NAMES
                        else "save"
                        if field in SAVE_TEXT_FIELDS
                        else "status"
                        if field in STAGE_TEXT_FIELDS
                        else "item"
                    ),
                    "field": field,
                    "valueType": SCENE_TEXT_FIELDS.get(field, "string"),
                }
                element["fallbackText"] = element.pop("text")
                if "titleOffset" in content:
                    element["binding"]["titleOffset"] = content["titleOffset"]
            element["layout"]["fontSize"] = float(style["fontSize"])
            element["appearance"].update(
                color=str(style["color"]),
                weight=str(style["weight"]),
                family=str(style["family"]),
                align=str(style["align"]),
                wrap=True,
            )
            if font_id := style.get("fontId"):
                element["appearance"]["fontId"] = font_id
                if source := master_source(font_id):
                    element["appearance"]["fontSource"] = source
                else:
                    losses.append({"layerId": str(layer["id"]), "reason": "fonte indisponível"})
        if "timelines" in layer:
            element["on"] = {
                event: _compile_timeline(layer, frames)
                for event, frames in layer["timelines"].items()
            }
        elements.append(element)
    return {
        "scene": {
            "id": scene_id,
            "schemaVersion": 1,
            "source": data["kind"],
            "name": str(scene["name"]),
            **({"collection": scene["collection"]} if "collection" in scene else {}),
            "views": [{"id": COMPILED_VIEW_ID, "elements": elements}],
        },
        "fidelity": {
            "elements": len(elements),
            "losses": losses,
            "state": "partial" if losses else "complete",
        },
    }
