# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded raster export of a saved Studio scene for native RetroArch overlays."""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from steamzero.adapters.scene_studio import (
    SceneStudioService,
    read_portable_file,
    validate_portable_master,
)
from steamzero.core import paths
from steamzero.domain import scene_authoring as sa
from steamzero.domain.asset_recipes import validate_retroarch_bezel_source

AUTHORED_BEZEL_URI = re.compile(
    r"asset://bezel-scenes/(?P<project>[a-z0-9]+(?:[.-][a-z0-9]+)+)/"
    r"(?P<scene>[a-z][a-z0-9-]{0,63})@(?P<revision>[0-9a-f]{64})\.png"
)
SIZE = (1280, 720)
MAX_LAYER_COUNT = 16
MAX_MASTER_PIXELS = 8_000_000


def _saved_scene(
    project_id: str, scene_id: str, root: Path
) -> tuple[SceneStudioService, str, dict[str, Any], list[dict[str, Any]]]:
    service = SceneStudioService(root)
    payload = service.saved_revision(project_id)
    document = sa.parse(payload)
    scene = next((item for item in document["scenes"] if item["id"] == scene_id), None)
    if scene is None:
        raise ValueError("Salve a cena que será usada como bezel.")
    visible = [layer for layer in scene["layers"] if layer["visible"]]
    if not 1 <= len(visible) <= MAX_LAYER_COUNT:
        raise ValueError("Use de 1 a 16 camadas visíveis para o bezel do RetroArch.")
    for layer in visible:
        recipe = layer["recipe"]
        if (
            layer["kind"] != "image"
            or layer.get("content")
            or layer.get("timelines")
            or layer.get("indexOverlay")
            or recipe.get("mask")
            or sa.recipe_effects(recipe)
        ):
            raise ValueError("O bezel nativo aceita imagens estáticas, recorte e opacidade.")
    return service, sa.master_id(payload), document, visible


def authored_bezel_reference(appearance: dict[str, Any], *, root: Path | None = None) -> str:
    base = root or paths.data_home() / "scenes"
    project, scene = appearance["projectId"], appearance["sceneId"]
    _service, revision, _document, _layers = _saved_scene(project, scene, base)
    return f"asset://bezel-scenes/{project}/{scene}@{revision}.png"


def _project_layer(canvas: Image.Image, source: Image.Image, layer: dict[str, Any]) -> None:
    recipe = layer["recipe"]
    crop = recipe.get("crop")
    if crop:
        w, h = source.size
        source = source.crop(
            (
                round(w * crop["left"]),
                round(h * crop["top"]),
                round(w * (1 - crop["right"])),
                round(h * (1 - crop["bottom"])),
            )
        )
    x, y, w, h = (layer[key] for key in ("x", "y", "w", "h"))
    size = max(1, round(w * SIZE[0])), max(1, round(h * SIZE[1]))
    if size[0] > 2560 or size[1] > 1440:
        raise ValueError("A camada do bezel excede o limite de escala.")
    if recipe.get("fit") == "cover":
        box = ImageOps.fit(
            source,
            size,
            method=Image.Resampling.BICUBIC,
            centering=(recipe["focalX"], recipe["focalY"]),
        )
    else:
        contained = ImageOps.contain(source, size, method=Image.Resampling.BICUBIC)
        box = Image.new("RGBA", size)
        box.alpha_composite(
            contained,
            (
                (size[0] - contained.width) // 2,
                (size[1] - contained.height) // 2,
            ),
        )
    opacity = layer.get("opacity", 1)
    if opacity != 1:
        box.putalpha(box.getchannel("A").point([round(level * opacity) for level in range(256)]))
    a, b, c, d = sa.effective_transform(layer, sa.BASE_ASPECT)
    determinant = a * d - b * c
    a, b, c, d = d / determinant, -b / determinant, -c / determinant, a / determinant
    left, top = (x + w / 2) * SIZE[0], (y + h / 2) * SIZE[1]
    projected = box.transform(
        SIZE,
        Image.Transform.AFFINE,
        (a, b, size[0] / 2 - a * left - b * top, c, d, size[1] / 2 - c * left - d * top),
        resample=Image.Resampling.BICUBIC,
    )
    canvas.alpha_composite(projected)


def resolve_authored_bezel(resource_id: str, *, root: Path | None = None) -> dict[str, Any]:
    match = AUTHORED_BEZEL_URI.fullmatch(resource_id)
    if match is None:
        raise ValueError("Referência de bezel do Studio inválida.")
    service, revision, document, layers = _saved_scene(
        match["project"], match["scene"], root or paths.data_home() / "scenes"
    )
    if revision != match["revision"]:
        raise ValueError("A revisão da cena de bezel mudou. Reabra a Jornada.")
    masters = {item["id"]: item for item in document["masters"]}
    canvas = Image.new("RGBA", SIZE)
    for layer in layers:
        master = masters[layer["mediaId"]]
        if master["width"] * master["height"] > MAX_MASTER_PIXELS:
            raise ValueError("O original do bezel excede 8 megapixels.")
        data = read_portable_file(service.master_path(master["id"]), sa.MAX_MASTER_BYTES)
        validate_portable_master(master, data)
        with Image.open(io.BytesIO(data)) as image:
            _project_layer(canvas, ImageOps.exif_transpose(image).convert("RGBA"), layer)
    alpha = canvas.getchannel("A")
    if alpha.getbbox() is None or alpha.crop((320, 180, 960, 540)).getbbox() is not None:
        raise ValueError("Deixe o centro livre para a imagem do jogo e inclua uma moldura visível.")
    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG")
    data = buffer.getvalue()
    validate_retroarch_bezel_source(data)
    return {
        "resourceId": resource_id,
        "origin": "authored-scene",
        "revision": revision,
        "sourceDigest": sa.master_id(data),
        "available": True,
        "compatible": True,
        "label": "Bezel do Studio",
        "format": "png",
        "_sourceBytes": data,
    }
