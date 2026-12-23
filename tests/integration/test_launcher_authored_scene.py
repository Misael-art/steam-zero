# SPDX-License-Identifier: GPL-3.0-or-later
"""A Studio scene reaches the Launcher through the real ``main`` path.

The menu appearance ``authored-scene`` is resolved by the Launcher from the
saved revision, with the same compiled IR and revision hash that the Studio
preview receives from ``resolve_journey_authored_scene``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from tests.integration.test_studio_scene_authoring_e2e import _png, _wav

from steamzero.adapters.scene_studio import SceneStudioService, resolve_journey_authored_scene
from steamzero.domain.experience_journey import JourneyDocument, JourneyStore
from steamzero.launcher.app import main as launcher_main


def _document(
    appearance: dict[str, str],
    *,
    with_launch_stage: bool = False,
    source: str = "library.platforms",
) -> JourneyDocument:
    return JourneyDocument.parse(
        {
            "schemaVersion": 3,
            "kind": "steamzero-experience-journey-v3",
            "id": "org.steamzero.authored-scene",
            "name": "Cena do Studio",
            "entryMenuId": "platforms",
            "organization": [],
            "menus": [
                {
                    "id": "platforms",
                    "name": "Plataformas",
                    "source": {"readModelId": source},
                    "filters": [],
                    "sort": [],
                    "appearance": appearance,
                }
            ],
            "connections": [],
            "sessionStages": (
                [{"stageId": "loading", "appearance": appearance}] if with_launch_stage else []
            ),
        }
    )


def _launch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    appearance: dict[str, str],
    *,
    with_wheel: bool = False,
    with_content: bool = False,
    with_logo_motion: bool = False,
    with_launch_stage: bool = False,
    with_minecraft: bool = False,
    source: str = "library.platforms",
) -> Any:
    isolated_root = tmp_path / "isolated-root"
    isolated_root.mkdir(mode=0o700)
    data_root = isolated_root / "data"
    data_root.mkdir(mode=0o700)
    app_data = data_root / "steamzero"
    scenes = SceneStudioService(app_data / "scenes")
    sid = scenes.create("org.test.launcher-scene", "Oficina")["sessionId"]
    authored = scenes.transact(sid, "add-text", {"text": "Meridiano", "x": 0.1, "y": 0.1})
    if with_minecraft:
        scenes.transact(
            sid,
            "set-content",
            {
                "layerId": authored["selection"][0],
                "content": {"action": "open-minecraft-participants"},
            },
        )
        scenes.transact(sid, "add-minecraft-avatar", {})
    if with_launch_stage:
        scenes.transact(
            sid,
            "set-content",
            {"layerId": authored["selection"][0], "content": {"field": "stageGameTitle"}},
        )
        scenes.transact(sid, "add-progress", {})
    if with_content:
        scenes.transact(
            sid, "set-anchor", {"layerId": authored["selection"][0], "anchor": "top-right"}
        )
        scenes.transact(
            sid,
            "set-content",
            {
                "layerId": authored["selection"][0],
                "content": {"field": "title", "action": "select"},
            },
        )
        audio = _wav(tmp_path / "tema.wav")
        media_id = scenes.import_media(sid, audio, origin="folder")["mediaId"]
        dropped = scenes.transact(sid, "drop", {"mediaId": media_id, "x": 0.1, "y": 0.1})
        scenes.transact(
            sid,
            "set-playback",
            {
                "layerId": dropped["selection"][0],
                "playback": {
                    "volume": 0.4,
                    "delayMs": 250,
                    "loop": True,
                    "event": "highlightEnter",
                    "durationMs": 3000,
                },
            },
        )
        audio.unlink()
    if with_wheel:
        media = []
        for index in range(3):
            logo = tmp_path / f"logo-{index}.png"
            logo.write_bytes(
                b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"
                + (64).to_bytes(4, "big")
                + (32).to_bytes(4, "big")
                + b"\x08\x06\x00\x00\x00"
                + bytes([index]) * 16
            )
            media.append(scenes.import_media(sid, logo, origin="library")["mediaId"])
        scenes.transact(sid, "add-wheel", {"mediaIds": media})
    if with_logo_motion:
        logo = _png(tmp_path / "logo.png", 96, 48, (245, 106, 16))
        media = scenes.import_media(sid, logo, origin="library")["mediaId"]
        layer = scenes.transact(sid, "drop", {"mediaId": media, "x": 0.4, "y": 0.4})["selection"][0]
        scenes.transact(
            sid,
            "transform-selection",
            {"id": layer, "kind": "layer", "aspect": "16:9", "transform": "flip-horizontal"},
        )
        scenes.transact(
            sid, "set-content", {"layerId": layer, "content": {"action": "open-controllers"}}
        )
        initial = {"offsetX": 0, "offsetY": 0, "opacity": 1, "scale": 1, "easing": "linear"}
        scenes.transact(
            sid,
            "set-timeline",
            {
                "layerId": layer,
                "event": "enter",
                "repeat": True,
                "frames": [
                    {**initial, "timeMs": time, "blur": blur}
                    for time, blur in ((0, 48), (1000, 48), (2000, 0))
                ],
            },
        )
    scenes.save(sid)
    store = JourneyStore(app_data / "journeys")
    document = _document(appearance, with_launch_stage=with_launch_stage, source=source)
    store.save(document)
    assert store.set_active(store.load(document.id)) is None
    library = tmp_path / "library.json"
    library.write_text(
        json.dumps({"games": [{"id": "celeste", "name": "Celeste", "platform": "nes"}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("DISPLAY", ":0")

    def forbidden(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("o launcher isolado consultou uma capacidade do host")

    monkeypatch.setattr("steamzero.launcher.app._steam_catalog", forbidden)
    monkeypatch.setattr("steamzero.launcher.app._host_accessibility", forbidden)
    captured: dict[str, Any] = {}

    def capture_bridge(bridge: Any) -> int:
        captured["bridge"] = bridge
        return 0

    monkeypatch.setattr("steamzero.adapters.launcher_ui.launch_launcher_ui", capture_bridge)
    argv = ["--library", str(library), "--isolated-library", "--isolated-root", str(isolated_root)]
    assert launcher_main(argv) == 0
    captured["scenes"] = app_data / "scenes"
    return captured


def test_launcher_draws_the_saved_studio_scene_with_the_preview_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    appearance = {
        "mode": "authored-scene",
        "projectId": "org.test.launcher-scene",
        "sceneId": "scene-1",
    }
    captured = _launch(tmp_path, monkeypatch, appearance)
    theme = captured["bridge"].journey_current()["theme"]
    preview = resolve_journey_authored_scene(
        "org.test.launcher-scene", "scene-1", root=captured["scenes"]
    )
    assert theme["sceneResolutionState"] == "resolved"
    assert theme["requestedSceneId"] == "authored:org.test.launcher-scene/scene-1"
    assert theme["sceneRevision"] == preview["revision"]
    assert theme["compiledScene"] == preview["scene"]
    assert theme["sceneFidelity"]["losses"] == []
    elements = theme["compiledScene"]["views"][0]["elements"]
    assert [element["text"] for element in elements] == ["Meridiano"]


def test_launcher_reports_a_missing_studio_scene_without_drawing_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    appearance = {"mode": "authored-scene", "projectId": "org.test.absent", "sceneId": "scene-1"}
    captured = _launch(tmp_path, monkeypatch, appearance)
    theme = captured["bridge"].journey_current()["theme"]
    assert theme["sceneResolutionState"] == "failed"
    assert "compiledScene" not in theme
    assert theme["sceneDiagnostic"]


def test_launcher_resolves_the_saved_animated_logo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    appearance = {
        "mode": "authored-scene",
        "projectId": "org.test.launcher-scene",
        "sceneId": "scene-1",
    }
    captured = _launch(tmp_path, monkeypatch, appearance, with_logo_motion=True)
    logo = captured["bridge"].journey_current()["theme"]["compiledScene"]["views"][0]["elements"][1]
    assert logo["layout"]["transform"] == [-1, 0, 0, 1]
    assert logo["sceneAction"] == "open-controllers"
    assert logo["motionLoops"] == ["enter"]
    assert [block["duration"] for block in logo["on"]["enter"]] == [0, 1, 1]
    assert [block["animations"][-1]["to"] for block in logo["on"]["enter"]] == [48, 48, 0]


def test_launcher_runs_the_saved_wheel_with_the_preview_states(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    appearance = {
        "mode": "authored-scene",
        "projectId": "org.test.launcher-scene",
        "sceneId": "scene-1",
    }
    captured = _launch(tmp_path, monkeypatch, appearance, with_wheel=True)
    theme = captured["bridge"].journey_current()["theme"]
    preview = resolve_journey_authored_scene(
        "org.test.launcher-scene", "scene-1", root=captured["scenes"]
    )
    assert theme["sceneRevision"] == preview["revision"]
    assert theme["compiledScene"] == preview["scene"]
    wheel = next(
        element
        for element in theme["compiledScene"]["views"][0]["elements"]
        if element["kind"] == "wheel"
    )
    assert wheel["wheel"]["count"] == 3 and len(wheel["wheel"]["states"]) == 3
    assert {entry["recipeName"] for entry in wheel["wheel"]["states"][0]["entries"]} == {
        "side",
        "center",
    }


def test_launcher_resolves_saved_minecraft_selector_and_avatar_without_a_master(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = "org.test.launcher-scene"
    appearance = {"mode": "authored-scene", "projectId": project, "sceneId": "scene-1"}
    captured = _launch(tmp_path, monkeypatch, appearance, with_minecraft=True)
    theme = captured["bridge"].journey_current()["theme"]
    preview = resolve_journey_authored_scene(project, "scene-1", root=captured["scenes"])
    assert theme["sceneRevision"] == preview["revision"]
    assert theme["compiledScene"] == preview["scene"]
    selector, portrait = theme["compiledScene"]["views"][0]["elements"]
    assert selector["sceneAction"] == "open-minecraft-participants"
    assert portrait["contextualImage"]["field"] == "minecraftP1Avatar"
    assert "source" not in portrait


def test_launcher_cinema_delivers_the_authored_binding_and_current_public_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    appearance = {
        "mode": "authored-scene",
        "projectId": "org.test.launcher-scene",
        "sceneId": "scene-1",
    }
    captured = _launch(tmp_path, monkeypatch, appearance, with_content=True)
    bridge = captured["bridge"]
    row = bridge.journey_current()["items"][0]
    cinema = bridge.cinema(f"journey:platforms:{row['id']}", width=1024, height=740)
    element, audio = cinema["theme"]["compiledScene"]["views"][0]["elements"]
    preview = resolve_journey_authored_scene(
        "org.test.launcher-scene", "scene-1", root=captured["scenes"]
    )
    assert cinema["theme"]["sceneRevision"] == preview["revision"]
    assert element["sceneAction"] == "select"
    assert element["binding"]["valueType"] == "string"
    assert (element["anchor"]["x"], element["anchor"]["y"]) == (1.0, 0.0)
    assert audio["kind"] == "audio"
    assert audio["playback"] == {
        "volume": 0.4,
        "delayMs": 250,
        "loop": True,
        "event": "highlightEnter",
        "durationMs": 3000,
    }
    assert audio["source"] == preview["scene"]["views"][0]["elements"][1]["source"]
    selected = cinema["items"][cinema["selected"]]
    assert selected["journeyRecordId"] == row["id"]
    assert selected[element["binding"]["field"]]


def test_loading_resolves_same_persisted_revision_for_the_launcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    appearance = {
        "mode": "authored-scene",
        "projectId": "org.test.launcher-scene",
        "sceneId": "scene-1",
    }
    captured = _launch(tmp_path, monkeypatch, appearance, with_launch_stage=True)
    preview = resolve_journey_authored_scene(
        appearance["projectId"], appearance["sceneId"], root=captured["scenes"]
    )
    stage = captured["bridge"].journey_launch_stages()["loading"]
    theme = stage["theme"]
    assert theme["sceneRevision"] == preview["revision"]
    assert theme["compiledScene"] == preview["scene"]
    label, bar = theme["compiledScene"]["views"][0]["elements"]
    assert label["binding"]["source"] == "status"
    assert bar["kind"] == "progress"


def test_launcher_can_start_from_favorites_and_updates_canonical_membership(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from steamzero.core.paths import collection_config_path

    appearance = {
        "mode": "authored-scene",
        "projectId": "org.test.launcher-scene",
        "sceneId": "scene-1",
    }
    captured = _launch(tmp_path, monkeypatch, appearance, source="library.favorites")
    bridge = captured["bridge"]
    assert bridge.journey_current()["items"] == []
    config = collection_config_path()
    assert config.is_relative_to(tmp_path)
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "revision": 1,
                "tags": [],
                "assignments": [],
                "collections": [],
                "favorites": ["emulation:celeste"],
            }
        )
    )
    assert [row["gameId"] for row in bridge.journey_current()["items"]] == ["celeste"]
