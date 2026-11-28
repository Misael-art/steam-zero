# SPDX-License-Identifier: GPL-3.0-or-later
"""Source proof of the portable Studio package and its production bridge."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any
from zipfile import ZipFile

import pytest
from tests.integration.test_experience_journey_bridge_e2e import (  # noqa: F401
    _request,
    journey_bridge,
)
from tests.integration.test_studio_scene_authoring_e2e import _png

from steamzero.adapters.journey_studio import JourneyStudioService
from steamzero.adapters.scene_studio import resolve_journey_authored_scene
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

    def edit(operation: str, **payload: Any) -> dict[str, Any]:
        return post(
            "/studio/scene/transact", sessionId=scene_session, operation=operation, payload=payload
        )

    image = edit("drop", mediaId=master, x=0.2, y=0.2)["selection"][0]
    edit("set-content", layerId=image, content={"field": "coverUrl"})
    label = edit("add-text", text="Sem publicadora", x=0.1, y=0.1)["selection"][0]
    edit("set-content", layerId=label, content={"field": "publisher", "action": "back"})
    saved = post("/studio/scene/save", sessionId=scene_session)["snapshot"]["document"]
    edit("set-text", layerId=label, text="Rascunho local")
    photo.unlink()

    journey = post("/journey/studio/create", name="Jornada viajante")
    session_id = journey["sessionId"]
    post(
        "/journey/studio/transact",
        operation="set-menu-appearance",
        payload={
            "sessionId": session_id,
            "expectedGeneration": journey["generation"],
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
    entries = ["experience.json", f"scenes/{project_id}.scene.json", f"masters/{master}"]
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
    assert receiver.scene_studio.load(copied_id)["document"] == saved
    assert receiver.scene_studio.master_path(master).read_bytes() == data
    assert len(list((profile / "scenes" / "masters").iterdir())) == 1
    scene = resolve_journey_authored_scene(
        copied_id, appearance["sceneId"], root=profile / "scenes"
    )["scene"]
    elements = {element["origin"]["layerId"]: element for element in scene["views"][0]["elements"]}
    assert elements[image]["contextualImage"]["field"] == "coverUrl"
    assert elements[label]["binding"]["field"] == "publisher"
    assert elements[label]["sceneAction"] == "back"
    assert elements[label]["fallbackText"] == "Sem publicadora"
    assert (
        receiver.import_file(path, copy_name="Outra cópia")["document"]["id"]
        != copied["document"]["id"]
    )
    assert len(list((profile / "scenes" / "masters").iterdir())) == 1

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
