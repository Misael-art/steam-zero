# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only Studio projection of a session stage and its saved revision."""

from __future__ import annotations

import base64
import io
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from PIL import Image

from steamzero.adapters.authored_bezel import authored_bezel_reference, resolve_authored_bezel
from steamzero.adapters.scene_studio import resolve_journey_authored_scene
from steamzero.adapters.theme_catalog import ThemeCatalog, resolve_bezel_resource
from steamzero.core.errors import SteamZeroError
from steamzero.domain.experience_journey import SESSION_STAGES, session_stage_appearance
from steamzero.domain.theme_scene import resolve_journey_esde_scene, resolve_journey_imported_scene


def preview_session_stage(
    document: Mapping[str, Any], stage_id: str, scene_root: Path
) -> dict[str, Any]:
    if stage_id not in SESSION_STAGES:
        raise SteamZeroError("E-API-SCHEMA", detail="Etapa desconhecida da Jornada.")
    stages = {stage["stageId"]: stage for stage in document["sessionStages"]}
    appearance = session_stage_appearance(document, stage_id)
    mode = appearance["mode"] if appearance else "inherit-aura"
    result: dict[str, Any] = {
        "stageId": stage_id,
        "appearance": appearance,
        "sessionMenu": stages.get("osd", {}).get("sessionMenu", {}),
        "state": "standard",
        "diagnostic": "",
    }
    if stage_id == "bezel":
        stage = stages.get("bezel", {})
        try:
            if stage.get("bezelFromScene") and appearance is not None:
                reference = authored_bezel_reference(appearance, root=scene_root)
                bezel = resolve_authored_bezel(reference, root=scene_root)
            else:
                bezel = resolve_bezel_resource(stage.get("bezelResource", "aura-default"))
            with Image.open(io.BytesIO(bezel["_sourceBytes"])) as image:
                image.thumbnail((640, 360))
                output = io.BytesIO()
                image.save(output, format="PNG")
            result.update(
                state="resolved",
                bezelUrl="data:image/png;base64," + base64.b64encode(output.getvalue()).decode(),
                revision=bezel.get("revision") or bezel.get("sourceDigest"),
            )
        except (OSError, ValueError, SteamZeroError) as exc:
            detail = exc.detail if isinstance(exc, SteamZeroError) else str(exc)
            result.update(state="failed", diagnostic=(detail or str(exc))[:240])
        return result

    theme_id = (
        str(appearance["themeId"]) if appearance and mode == "custom" else "org.steamzero.aura"
    )
    theme = ThemeCatalog().resolve(theme_id).to_theme_qml_object()
    if appearance and mode == "authored-scene":
        scene = resolve_journey_authored_scene(
            appearance["projectId"], appearance["sceneId"], root=scene_root
        )
    elif appearance and mode == "imported-scene":
        scene = resolve_journey_imported_scene(appearance["sceneId"])
    elif mode == "custom":
        scene = resolve_journey_esde_scene(theme_id)
    else:
        scene = None
    if scene is not None:
        theme["compiledScene"] = scene["scene"]
        result.update(
            state=scene["state"],
            diagnostic=scene["diagnostic"],
            revision=scene.get("revision"),
        )
    if stage_id == "gameplay" and not result["diagnostic"]:
        result["diagnostic"] = (
            "Durante a partida, o emulador desenha a imagem do jogo. "
            "Use a etapa Bezel para compor a moldura nativa."
        )
    result["theme"] = theme
    return result
