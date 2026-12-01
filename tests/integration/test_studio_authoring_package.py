# SPDX-License-Identifier: GPL-3.0-or-later
"""Source proof of the portable Studio package and its production bridge."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from zipfile import ZipFile

import pytest
from tests.integration.test_experience_journey_bridge_e2e import (  # noqa: F401
    _request,
    journey_bridge,
)
from tests.integration.test_studio_scene_authoring_e2e import _png, _wav

from steamzero.adapters.journey_studio import JourneyStudioService
from steamzero.adapters.scene_studio import resolve_journey_authored_scene
from steamzero.core import paths
from steamzero.domain import theme_assets, theme_import_retrofe, theme_scene
from steamzero.domain.experience_journey import JourneyDocument, JourneyStore


def test_export_and_reopen_scene_and_masters_on_an_empty_profile(
    journey_bridge,  # noqa: F811
    tmp_path: Path,
) -> None:
    base, token, _ = journey_bridge

    def post(endpoint: str, **payload: Any) -> dict[str, Any]:
        return _request(base, token, endpoint, method="POST", payload=payload)

    project_id = "org.test.portable"
    project = post("/studio/scene/create", projectId=project_id, name="Tema viajante")
    scene_session = project["sessionId"]
    photo = _png(tmp_path / "capa.png", 64, 36, (200, 50, 90))
    data = photo.read_bytes()
    master = post(
        "/studio/scene/import-media", sessionId=scene_session, path=str(photo), origin="folder"
    )["mediaId"]
    track = _wav(tmp_path / "efeito.wav")
    audio_bytes = track.read_bytes()
    audio_master = post(
        "/studio/scene/import-media", sessionId=scene_session, path=str(track), origin="folder"
    )["mediaId"]
    font = (
        Path(__file__).resolve().parents[1]
        / "fixtures/fonts/liberation-sans-2.1.5/LiberationSans-Bold.ttf"
    )
    font_master = post(
        "/studio/scene/import-media", sessionId=scene_session, path=str(font), origin="folder"
    )["mediaId"]

    def edit(operation: str, **payload: Any) -> dict[str, Any]:
        return post(
            "/studio/scene/transact", sessionId=scene_session, operation=operation, payload=payload
        )

    image = edit("drop", mediaId=master, x=0.2, y=0.2)["selection"][0]
    edit("set-content", layerId=image, content={"field": "coverUrl", "coverOffset": -2})
    edit("set-anchor", layerId=image, anchor="bottom-left")
    label = edit("add-text", text="Sem publicadora", x=0.1, y=0.1)["selection"][0]
    edit("set-content", layerId=label, content={"field": "publisher", "action": "back"})
    edit("set-text", layerId=label, style={"fontId": font_master})
    edit("set-collection", name="Coleção portátil")
    outer = edit("group-layers", layerIds=[image, label], name="Composição")["layerTree"][
        "selectedGroupId"
    ]
    audio = edit("drop", mediaId=audio_master, x=0.7, y=0.7)["selection"][0]
    playback = {
        "volume": 0.35,
        "delayMs": 250,
        "loop": True,
        "event": "highlightEnter",
        "durationMs": 3000,
    }
    edit("set-playback", layerId=audio, playback=playback)
    caption = edit("add-text", text="Trilha", x=0.1, y=0.85)["selection"][0]
    inner = edit("group-layers", layerIds=[audio, caption], name="Som")["layerTree"][
        "selectedGroupId"
    ]
    grouped = edit(
        "move-tree-node",
        kind="group",
        nodeId=inner,
        placement="inside",
        targetKind="group",
        targetId=outer,
    )
    edit("set-group-geometry", groupId=outer, aspect="21:9", geometry={"w": 0.64})
    rotated = edit("rotate-group", groupId=inner, aspect="21:9", degrees=90)
    aligned = edit("align", layerIds=[audio, caption], mode="top", aspect="21:9", keepGroups=True)
    assert aligned["groupBounds"]["21:9"]["y"] == pytest.approx(0)
    assert aligned["groupBounds"]["21:9"]["h"] == pytest.approx(rotated["groupBounds"]["21:9"]["h"])
    video = edit("add-library-video")["selection"][0]
    saved = post("/studio/scene/save", sessionId=scene_session)["snapshot"]["document"]
    edit("set-text", layerId=label, text="Rascunho local")
    photo.unlink()
    track.unlink()

    journey = post("/journey/studio/create", name="Jornada viajante")
    session_id = journey["sessionId"]
    staged = post(
        "/journey/studio/transact",
        operation="set-stage-appearance",
        payload={
            "sessionId": session_id,
            "expectedGeneration": journey["generation"],
            "stageId": "bezel",
            "appearance": {
                "mode": "authored-scene",
                "projectId": project_id,
                "sceneId": "scene-1",
            },
        },
    )
    assert staged["document"]["schemaVersion"] == 3
    staged = post(
        "/journey/studio/transact",
        operation="set-stage-bezel-from-scene",
        payload={
            "sessionId": session_id,
            "expectedGeneration": staged["generation"],
            "enabled": True,
        },
    )
    staged = post(
        "/journey/studio/transact",
        operation="set-stage-appearance",
        payload={
            "sessionId": session_id,
            "expectedGeneration": staged["generation"],
            "stageId": "saves",
            "appearance": {"mode": "authored-scene", "projectId": project_id, "sceneId": "scene-1"},
        },
    )
    post(
        "/journey/studio/transact",
        operation="set-menu-appearance",
        payload={
            "sessionId": session_id,
            "expectedGeneration": staged["generation"],
            "menuId": "home",
            "appearance": {
                "mode": "authored-scene",
                "projectId": project_id,
                "sceneId": "scene-1",
            },
        },
    )
    path = tmp_path / "portatil.zip"
    plan = post("/journey/studio/export/prepare", sessionId=session_id, destination=str(path))
    entries = [
        "experience.json",
        f"scenes/{project_id}.scene.json",
        *(f"masters/{identity}" for identity in sorted([master, audio_master, font_master])),
    ]
    assert plan["packageContents"] == entries
    assert not path.exists()
    confirmed = post(
        "/journey/studio/export/apply", planId=plan["planId"], confirmToken=plan["confirmToken"]
    )
    assert confirmed["status"] == "ok"
    profile = tmp_path / "receiver"
    receiver = JourneyStudioService(profile / "journeys")
    exported = path.read_bytes()
    from_bridge = post("/journey/studio/import", source=str(path), copyName="Cópia da Central")
    assert from_bridge["packageContents"] == entries
    bridge_copy_id = from_bridge["document"]["menus"][0]["appearance"]["projectId"]
    assert bridge_copy_id != project_id
    catalog = _request(base, token, "/journey/studio/catalog")
    assert {project_id, bridge_copy_id} <= {item["projectId"] for item in catalog["authoredScenes"]}

    copied = receiver.import_file(path, copy_name="Cópia portátil")
    assert copied["packageContents"] == entries
    assert copied["dirty"] is True
    assert JourneyStore(profile / "journeys").active_id() is None
    appearance = copied["document"]["menus"][0]["appearance"]
    copied_id = appearance["projectId"]
    assert copied_id != project_id
    assert copied["document"]["sessionStages"] == [
        {"stageId": "bezel", "appearance": appearance, "bezelFromScene": True},
        {"stageId": "saves", "appearance": appearance},
    ]
    assert receiver.scene_studio.load(copied_id)["document"] == saved
    assert saved["scenes"][0]["groups"] == grouped["document"]["scenes"][0]["groups"]
    assert receiver.scene_studio.master_path(master).read_bytes() == data
    assert receiver.scene_studio.master_path(audio_master).read_bytes() == audio_bytes
    assert receiver.scene_studio.master_path(font_master).read_bytes() == font.read_bytes()
    assert len(list((profile / "scenes" / "masters").iterdir())) == 3
    scene = resolve_journey_authored_scene(
        copied_id, appearance["sceneId"], root=profile / "scenes"
    )["scene"]
    elements = {element["origin"]["layerId"]: element for element in scene["views"][0]["elements"]}
    assert list(elements) == [image, label, audio, caption, video]
    assert elements[image]["contextualImage"]["field"] == "coverUrl"
    assert elements[image]["contextualImage"]["coverOffset"] == -2
    assert elements[image]["anchor"]["y"] == 1.0
    assert elements[label]["binding"]["field"] == "publisher"
    assert elements[label]["sceneAction"] == "back"
    assert elements[label]["fallbackText"] == "Sem publicadora"
    assert (
        elements[label]["appearance"]["fontSource"]
        == receiver.scene_studio.master_path(font_master).as_uri()
    )
    assert scene["collection"] == "Coleção portátil"
    assert elements[audio]["kind"] == "audio"
    assert elements[audio]["playback"] == playback
    assert elements[video]["binding"]["field"] == "videoUrl"
    assert "source" not in elements[video]
    assert elements[caption]["variants"]["21:9"]["transform"][1] == pytest.approx(-1)
    caption_variant = next(
        layer for layer in saved["scenes"][0]["layers"] if layer["id"] == caption
    )["variants"]["21:9"]
    assert elements[caption]["variants"]["21:9"]["y"] == caption_variant["y"]
    assert (
        receiver.import_file(path, copy_name="Outra cópia")["document"]["id"]
        != copied["document"]["id"]
    )
    assert len(list((profile / "scenes" / "masters").iterdir())) == 3

    broken = BytesIO()
    with ZipFile(BytesIO(exported)) as original, ZipFile(broken, "w") as archive:
        for name in entries:
            archive.writestr(
                name, b"original alterado" if name.startswith("masters/") else original.read(name)
            )
    rejected_profile = tmp_path / "rejected"
    with pytest.raises(ValueError, match="original não confere"):
        JourneyStudioService(rejected_profile / "journeys").import_copy(
            broken.getvalue(), copy_name="Incompleta"
        )
    assert not rejected_profile.exists()

    with ZipFile(BytesIO(exported)) as archive:
        legacy_document = JourneyDocument.parse(archive.read("experience.json"))
    legacy = receiver.import_copy(JourneyStore.export_copy(legacy_document), copy_name="Legado")
    assert legacy["authoredSceneDependencies"] == [project_id]


def test_foreign_dependencies_round_trip_with_one_shared_resource(
    journey_bridge,  # noqa: F811
    tmp_path: Path,
) -> None:
    base, token, _dashboard = journey_bridge
    fixtures = Path(__file__).resolve().parents[1] / "fixtures" / "themes"
    retrofe_root = fixtures / "retrofe-mini"
    esde_id = "org.test.portable-esde"
    retrofe_id = "org.test.portable-retrofe"
    external_id = "org.test.external-retrofe"
    for identity, license_id in ((retrofe_id, "CC0-1.0"), (external_id, "CC-BY-NC-SA-4.0")):
        theme_import_retrofe.apply(
            str(retrofe_root),
            "layout",
            scene_id=identity,
            name=identity,
            author="Fixture",
            license_id=license_id,
        )
    store = theme_assets.ThemeAssetStore(paths.theme_assets_dir())
    image = (retrofe_root / "assets" / "logo.png").read_bytes()
    esde_files = {
        "theme.xml": b"<theme><include>./nested/view.xml</include></theme>",
        "nested/view.xml": (
            b'<theme><view name="gamelist"><image name="background"><pos>0 0</pos>'
            b"<size>1 1</size><path>./background.png</path></image></view></theme>"
        ),
        "background.png": image,
    }
    assets = {name: {"digest": store.put(name, data).digest} for name, data in esde_files.items()}
    manifest = paths.themes_dir() / esde_id / "theme.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "kind": "steamzero-theme-v1",
                "id": esde_id,
                "name": "ES-DE portátil",
                "version": "1",
                "license": "CC0-1.0",
                "author": "Fixture",
                "credits": ["Arte original CC0"],
                "assets": assets,
            }
        )
    )

    def post(endpoint: str, **payload: Any) -> dict[str, Any]:
        return _request(base, token, endpoint, method="POST", payload=payload)

    journey = post("/journey/studio/create", name="Duas origens")
    session = journey["sessionId"]

    def edit(operation: str, **payload: Any) -> None:
        nonlocal journey
        journey = post(
            "/journey/studio/transact",
            operation=operation,
            payload=dict(sessionId=session, expectedGeneration=journey["generation"], **payload),
        )

    edit(
        "set-menu-appearance",
        menuId="home",
        appearance={"mode": "imported-scene", "sceneId": retrofe_id},
    )
    for menu_id, appearance in (
        ("esde", {"mode": "custom", "themeId": esde_id}),
        ("external", {"mode": "imported-scene", "sceneId": external_id}),
    ):
        edit(
            "add-menu",
            menu={
                "id": menu_id,
                "name": menu_id,
                "source": {"readModelId": "library.games"},
                "filters": [],
                "sort": [],
                "appearance": appearance,
            },
        )
    path = tmp_path / "dependencies.zip"
    try:
        plan = post("/journey/studio/export/prepare", sessionId=session, destination=str(path))
    except HTTPError as error:
        pytest.fail(error.read().decode("utf-8"))
    report = {item["id"]: item for item in plan["packageDependencies"]}
    assert report[esde_id]["state"] == report[retrofe_id]["state"] == "included"
    assert report[external_id]["reason"] == "license"
    post("/journey/studio/export/apply", planId=plan["planId"], confirmToken=plan["confirmToken"])
    bundled = path.read_bytes()
    with ZipFile(BytesIO(bundled)) as archive:
        assert archive.namelist() == plan["packageContents"]
        assert len([name for name in archive.namelist() if name.startswith("theme-assets/")]) == 3

    imported = post("/journey/studio/import", source=str(path), copyName="Cópia de dependências")
    assert imported["sceneDependencies"] == [external_id]
    preview = post(
        "/journey/studio/engine-preview",
        sessionId=imported["sessionId"],
        menuId="esde",
        expectedGeneration=imported["generation"],
    )
    assert preview["declaredThemeId"] == esde_id
    assert preview["importedScenePreview"]["scene"]["id"] == esde_id

    clean_root = tmp_path / "clean"
    receiver = JourneyStudioService(clean_root / "journeys")
    assert receiver.import_copy(bundled, copy_name="Cópia limpa")["packageDependencies"] == list(
        report.values()
    )
    clean_store = theme_assets.ThemeAssetStore(clean_root / "theme-assets")
    assert len(list(clean_store.iter_blobs())) == 3
    esde_scene = theme_scene.resolve_journey_esde_scene(
        esde_id, themes_root=clean_root / "themes", asset_store=clean_store
    )
    assert esde_scene["state"] == "resolved"
    assert (
        esde_scene["scene"]["views"][0]["elements"][0]["source"]
        == clean_store.blob_path(assets["background.png"]["digest"]).as_uri()
    )
    assert (
        theme_scene.render_imported_scene(
            retrofe_id,
            scenes_root=clean_root / "scenes",
            store=clean_store,
        )["assets"]["resolved"]
        == 1
    )
    assert not (clean_root / "scenes" / f"{external_id}.json").exists()
    receiver.import_copy(bundled, copy_name="Reutilizar dependências")
    assert len(list(clean_store.iter_blobs())) == 3

    foreign_theme = clean_root / "themes" / esde_id / "theme.json"
    revision = json.loads(foreign_theme.read_bytes())
    revision["name"] = "Minha versão"
    changed = json.dumps(revision).encode("utf-8")
    foreign_theme.write_bytes(changed)
    with pytest.raises(ValueError, match="já existe outra revisão"):
        receiver.import_copy(bundled, copy_name="Conflito")
    assert foreign_theme.read_bytes() == changed

    altered = BytesIO()
    with ZipFile(BytesIO(bundled)) as original, ZipFile(altered, "w") as bad:
        for name in original.namelist():
            bad.writestr(
                name,
                b"arquivo alterado" if name.startswith("theme-assets/") else original.read(name),
            )
    refused_root = tmp_path / "refused"
    with pytest.raises(ValueError, match="não confere com o SHA-256"):
        JourneyStudioService(refused_root / "journeys").import_copy(
            altered.getvalue(), copy_name="Recurso alterado"
        )
    assert not refused_root.exists()
