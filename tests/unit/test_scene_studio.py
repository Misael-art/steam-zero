# SPDX-License-Identifier: GPL-3.0-or-later
"""SceneStudioService: media sniffing, operations, persistence and refusals."""

from __future__ import annotations

import errno
import struct
import wave
from pathlib import Path

import pytest

from steamzero.adapters.journey_public import journey_public_field_types
from steamzero.adapters.scene_studio import SceneStudioService, sniff_image, sniff_master
from steamzero.core import fs
from steamzero.domain.scene_authoring import SCENE_TEXT_FIELDS, SceneAuthoringError


def test_scene_content_fields_match_the_public_journey_types() -> None:
    public_fields = journey_public_field_types()
    assert {key: public_fields[key] for key in SCENE_TEXT_FIELDS} == SCENE_TEXT_FIELDS
    assert public_fields["videoUrl"] == "string"


def test_minecraft_selector_and_avatar_compile_from_the_saved_scene(tmp_path: Path) -> None:
    project = "org.test.minecraft"
    root = tmp_path / "scenes"
    service = SceneStudioService(root)
    session = service.create(project, "Jogadores")["sessionId"]
    avatar = service.transact(session, "add-minecraft-avatar", {})
    avatar_layer = avatar["selection"][0]
    assert avatar["document"]["masters"] == []
    service.transact(
        session, "set-content", {"layerId": avatar_layer, "content": {"field": "minecraftP2Avatar"}}
    )
    selector = service.transact(session, "add-text", {"text": "Jogadores", "x": 0.3, "y": 0.7})
    service.transact(
        session,
        "set-content",
        {
            "layerId": selector["selection"][0],
            "content": {
                "field": "minecraftP2Name",
                "action": "open-minecraft-participants",
            },
        },
    )
    with pytest.raises(SceneAuthoringError, match="não publicado"):
        service.transact(
            session,
            "set-content",
            {"layerId": selector["selection"][0], "content": {"field": "accountId"}},
        )
    preview = service.transact(session, "preview-motion", {})["view"]
    service.save(session)
    saved = SceneStudioService(root).compiled(project, "scene-1")["scene"]["views"][0]
    assert saved == preview
    portrait, button = saved["elements"]
    assert "source" not in portrait
    assert portrait["contextualImage"] == {
        "source": "minecraftPlayers",
        "field": "minecraftP2Avatar",
        "valueType": "string",
    }
    assert button["sceneAction"] == "open-minecraft-participants"
    assert button["binding"] == {
        "source": "minecraftPlayers",
        "field": "minecraftP2Name",
        "valueType": "string",
    }


def test_external_font_requires_verified_bytes_and_retains_the_fallback(tmp_path: Path) -> None:
    font = (
        Path(__file__).resolve().parents[1]
        / "fixtures/fonts/liberation-sans-2.1.5/LiberationSans-Bold.ttf"
    )
    data = font.read_bytes()
    assert sniff_master(data) == ("font/ttf", 0, 0)
    with pytest.raises(SceneAuthoringError, match="tabela"):
        sniff_master(data[:120])
    service = SceneStudioService(tmp_path / "scenes")
    project = "org.test.font"
    session = service.create(project, "Tipografia")["sessionId"]
    master = service.import_media(session, font, origin="folder")["mediaId"]
    layer = service.transact(session, "add-text", {"text": "Coleção", "x": 0.2, "y": 0.3})[
        "selection"
    ][0]
    with pytest.raises(SceneAuthoringError, match="fonte do projeto"):
        service.transact(session, "set-text", {"layerId": layer, "style": {"fontId": "1" * 64}})
    service.transact(session, "set-text", {"layerId": layer, "style": {"fontId": master}})
    service.save(session)
    service.master_path(master).unlink()
    compiled = service.compiled(project, "scene-1")
    appearance = compiled["scene"]["views"][0]["elements"][0]["appearance"]
    assert appearance["fontId"] == master and "fontSource" not in appearance
    assert appearance["family"] == "sans"
    assert compiled["fidelity"]["state"] == "partial"


def test_changed_audio_is_reported_without_publishing_a_playback_uri(tmp_path: Path) -> None:
    service = SceneStudioService(tmp_path / "scenes")
    project = "org.test.audio"
    session = service.create(project, "Áudio")["sessionId"]
    path = tmp_path / "ambiente.wav"
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        stream.writeframes(bytes(160))
    media = service.import_media(session, path, origin="folder")["mediaId"]
    layer = service.transact(session, "drop", {"mediaId": media, "x": 0.5, "y": 0.5})
    with pytest.raises(SceneAuthoringError, match="fora do limite"):
        service.transact(
            session, "set-playback", {"layerId": layer["selection"][0], "playback": {"volume": 2}}
        )
    with pytest.raises(SceneAuthoringError, match="evento de reprodução indisponível"):
        service.transact(
            session,
            "set-playback",
            {"layerId": layer["selection"][0], "playback": {"event": "exit"}},
        )
    with pytest.raises(SceneAuthoringError, match="duração de reprodução fora do limite"):
        service.transact(
            session,
            "set-playback",
            {"layerId": layer["selection"][0], "playback": {"durationMs": 60001}},
        )
    assert service.snapshot(session)["document"] == layer["document"]
    service.save(session)
    assert service.compiled(project, "scene-1")["scene"]["views"][0]["elements"][0]["source"]
    service.master_path(media).write_bytes(b"corrupted audio")
    compiled = service.compiled(project, "scene-1")
    assert compiled["scene"]["views"][0]["elements"][0]["source"] == ""
    assert compiled["fidelity"]["losses"][0]["feature"] == "master-changed"


def _png(width: int, height: int) -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n"
        + b"\x00\x00\x00\x0dIHDR"
        + struct.pack(">II", width, height)
        + b"\x08\x02\x00\x00\x00"
    )


@pytest.mark.parametrize("damage", ["missing", "changed"])
def test_restore_master_preserves_document_draft_and_export(tmp_path: Path, damage: str) -> None:
    root = tmp_path / "scenes"
    service = SceneStudioService(root)
    project = "org.test.restore"
    session = service.create(project, "Recuperação")["sessionId"]
    original = tmp_path / "backup.png"
    original.write_bytes(_png(64, 36))
    media_id = service.import_media(session, original, origin="library")["mediaId"]
    layer = service.transact(session, "drop", {"mediaId": media_id, "x": 0.5, "y": 0.5})
    service.transact(session, "duplicate", {"layerIds": layer["selection"]})
    service.save(session)
    project_file = root / f"{project}.scene.json"
    revision = service.compiled(project, "scene-1")["revision"]
    saved_bytes = project_file.read_bytes()
    service.transact(session, "add-text", {"text": "Rascunho", "x": 0.2, "y": 0.2})
    draft_file = root / f"{project}.scene.draft.json"
    draft_bytes = draft_file.read_bytes()
    target = service.master_path(media_id)
    if damage == "missing":
        target.unlink()
    else:
        target.write_bytes(b"damaged")
    before = service.snapshot(session)
    assert before["media"][0]["status"] == damage
    assert service.compiled(project, "scene-1")["fidelity"]["state"] == "partial"

    unrelated = tmp_path / "another.png"
    unrelated.write_bytes(_png(65, 36))
    with pytest.raises(SceneAuthoringError, match="identidade ou tamanho"):
        service.restore_media(session, media_id, unrelated)
    other_session = service.create("org.test.other-restore", "Outro projeto")["sessionId"]
    with pytest.raises(SceneAuthoringError, match="não pertence"):
        service.restore_media(other_session, media_id, original)
    assert service.snapshot(session)["media"][0]["status"] == damage

    restored = service.restore_media(session, media_id, original)
    for field in ("document", "selection", "history", "dirty", "draft"):
        assert restored[field] == before[field]
    assert restored["media"][0]["status"] == "available"
    assert project_file.read_bytes() == saved_bytes
    assert draft_file.read_bytes() == draft_bytes
    inode = target.stat().st_ino
    service.restore_media(session, media_id, original)
    assert target.stat().st_ino == inode

    compiled = service.compiled(project, "scene-1")
    assert compiled["revision"] == revision
    assert {item["source"] for item in compiled["scene"]["views"][0]["elements"]} == {
        target.as_uri()
    }
    exported, masters = service.export_projects({project: {"scene-1"}})
    assert exported == {project: saved_bytes}
    assert masters == {media_id: original.read_bytes()}
    reopened = service.load(project)
    assert reopened["media"][0]["status"] == "available"
    assert reopened["draft"]["pending"]
    assert [layer["mediaId"] for layer in reopened["document"]["scenes"][0]["layers"]] == [
        media_id,
        media_id,
    ]


def test_restore_master_returns_custody_on_failed_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = SceneStudioService(tmp_path / "scenes")
    session = service.create("org.test.restore-failure", "Oficina")["sessionId"]
    original = tmp_path / "original.png"
    original.write_bytes(_png(32, 32))
    media_id = service.import_media(session, original, origin="folder")["mediaId"]
    target = service.master_path(media_id)
    target.write_bytes(b"damaged")
    with monkeypatch.context() as patch:

        def disk_full(_staged: Path, _target: Path) -> None:
            assert not _target.exists()
            raise OSError(errno.ENOSPC, "disk full")

        patch.setattr(fs, "publish_link", disk_full)
        with pytest.raises(OSError, match="disk full"):
            service.restore_media(session, media_id, original)
        assert target.read_bytes() == b"damaged"
        assert list(target.parent.iterdir()) == [target]

    assert service.restore_media(session, media_id, original)["media"][0]["status"] == "available"


def test_restore_master_preserves_an_entry_that_changed_during_repair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = SceneStudioService(tmp_path / "scenes")
    session = service.create("org.test.restore-race", "Oficina")["sessionId"]
    original = tmp_path / "original.png"
    original.write_bytes(_png(32, 32))
    media_id = service.import_media(session, original, origin="folder")["mediaId"]
    target = service.master_path(media_id)
    target.write_bytes(b"damaged")
    take_custody = fs.take_custody
    concurrent = tmp_path / "external.png"
    concurrent.write_bytes(b"external file")

    def replace_before_custody(path: Path, holding: Path) -> Path | None:
        # The changed entry is checked after custody, without following its target.
        path.unlink()
        path.symlink_to(concurrent)
        return take_custody(path, holding)

    monkeypatch.setattr(fs, "take_custody", replace_before_custody)
    with pytest.raises(OSError):
        service.restore_media(session, media_id, original)
    assert target.readlink() == concurrent
    assert concurrent.read_bytes() == b"external file"
    assert list(target.parent.iterdir()) == [target]


def test_sniff_png_jpeg_webp_and_refusal() -> None:
    assert sniff_image(_png(10, 20)) == ("image/png", 10, 20)
    jpeg = (
        b"\xff\xd8"
        + b"\xff\xe0\x00\x04ab"
        + b"\xff\xc0\x00\x11\x08"
        + struct.pack(">HH", 30, 40)
        + b"\x00" * 8
    )
    assert sniff_image(jpeg) == ("image/jpeg", 40, 30)
    vp8x = (
        b"RIFF\x00\x00\x00\x00WEBPVP8X"
        + b"\x00" * 8
        + (99).to_bytes(3, "little")
        + (49).to_bytes(3, "little")
    )
    assert sniff_image(vp8x) == ("image/webp", 100, 50)
    vp8 = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 10 + struct.pack("<HH", 64, 32)
    assert sniff_image(vp8) == ("image/webp", 64, 32)
    bits = (15 - 1) | ((7 - 1) << 14)
    vp8l = b"RIFF\x00\x00\x00\x00WEBPVP8L" + b"\x00" * 5 + bits.to_bytes(4, "little")
    assert sniff_image(vp8l) == ("image/webp", 15, 7)
    with pytest.raises(SceneAuthoringError):
        sniff_image(b"GIF89a")


def test_every_operation_persists_and_unknown_is_refused(tmp_path: Path) -> None:
    service = SceneStudioService(tmp_path / "scenes")
    assert service.list() == []
    with pytest.raises(SceneAuthoringError):
        service.create("Bad ID", "x")
    sid = service.create("org.test.ops", "Ops")["sessionId"]
    photo = tmp_path / "p.png"
    photo.write_bytes(_png(32, 18) + b"payload")
    media = service.import_media(sid, photo, origin="library")["mediaId"]
    assert service.master_path(media).is_file()
    with pytest.raises(SceneAuthoringError):
        service.master_path("../x")
    with pytest.raises(SceneAuthoringError):
        service.import_media(sid, photo, origin="web")
    with pytest.raises(SceneAuthoringError):
        service.import_media(sid, tmp_path / "missing.png", origin="folder")
    snap = service.transact(sid, "drop", {"mediaId": media, "x": 0.5, "y": 0.5})
    layer = snap["document"]["scenes"][0]["layers"][0]["id"]
    moved = service.transact(sid, "move", {"layerIds": [layer], "dx": 0.001, "dy": 0.0})
    assert "guides" in moved
    service.transact(
        sid, "resize", {"layerId": layer, "handle": "e", "x": 0.9, "y": 0.0, "keepAspect": False}
    )
    service.transact(sid, "resize", {"layerId": layer, "handle": "nw", "x": 0.1, "y": 0.1})
    service.transact(sid, "align", {"layerIds": [layer], "mode": "vcenter"})
    service.transact(sid, "select", {"layerId": layer, "extend": True})
    service.transact(sid, "select", {"layerId": None})
    service.transact(sid, "add-text", {"text": "Olá", "x": 0.1, "y": 0.1})
    service.transact(sid, "reorder", {"layerId": layer, "index": 5})
    service.transact(sid, "set-flag", {"layerId": layer, "flag": "visible", "value": False})
    service.transact(
        sid, "set-recipe", {"layerId": layer, "recipe": {"preset": "cool", "fit": "contain"}}
    )
    service.transact(sid, "undo", {})
    service.transact(sid, "redo", {})
    scene = service.transact(sid, "add-scene", {"name": "Dois"})["sceneId"]
    service.transact(sid, "open-scene", {"sceneId": "scene-1"})
    service.transact(sid, "remove-layer", {"layerId": layer})
    with pytest.raises(SceneAuthoringError):
        service.transact(sid, "exec", {})
    with pytest.raises(SceneAuthoringError):
        service.transact("nope", "undo", {})
    saved = service.save(sid)
    assert saved["status"] == "saved"
    assert service.list() == ["org.test.ops"]
    reopened = service.load("org.test.ops")
    assert scene in {item["id"] for item in reopened["document"]["scenes"]}
    assert reopened["media"][0]["status"] == "available"
    service.master_path(media).unlink()
    assert service.load("org.test.ops")["media"][0]["status"] == "missing"


def test_inspector_clipboard_and_scene_operations_through_service(tmp_path: Path) -> None:
    service = SceneStudioService(tmp_path / "scenes")
    sid = service.create("org.test.inspector", "Inspetor")["sessionId"]
    photo = tmp_path / "p.png"
    photo.write_bytes(_png(32, 18) + b"payload")
    media = service.import_media(sid, photo, origin="folder")["mediaId"]
    layer = service.transact(sid, "drop", {"mediaId": media, "x": 0.5, "y": 0.5})["selection"][0]
    snap = service.transact(sid, "set-geometry", {"layerId": layer, "x": 0.2, "w": 0.25})
    placed = snap["document"]["scenes"][0]["layers"][0]
    assert (placed["x"], placed["w"]) == (0.2, 0.25)
    text = service.transact(sid, "add-text", {"text": "Olá", "x": 0.1, "y": 0.1})["selection"][0]
    styled = service.transact(
        sid, "set-text", {"layerId": text, "text": "Oficina", "style": {"align": "center"}}
    )
    assert styled["document"]["scenes"][0]["layers"][1]["style"]["align"] == "center"
    service.transact(sid, "rename-layer", {"layerId": text, "name": "Título"})
    copied = service.transact(sid, "copy", {"layerIds": [layer, text]})
    assert copied["clipboard"] == 2
    pasted = service.transact(sid, "paste", {})
    assert len(pasted["selection"]) == 2
    duplicated = service.transact(sid, "duplicate", {"layerIds": [layer]})
    assert len(duplicated["document"]["scenes"][0]["layers"]) == 5
    service.transact(sid, "remove-layers", {"layerIds": duplicated["selection"]})
    scene = service.transact(sid, "add-scene", {"name": "Dois"})["sceneId"]
    service.transact(sid, "rename-scene", {"sceneId": scene, "name": "Detalhes"})
    removed = service.transact(sid, "remove-scene", {"sceneId": scene})
    assert [item["id"] for item in removed["document"]["scenes"]] == ["scene-1"]
    with pytest.raises(SceneAuthoringError):
        service.transact(sid, "remove-scene", {"sceneId": "scene-1"})


def test_draft_survives_session_loss_and_is_recovered_explicitly(tmp_path: Path) -> None:
    service = SceneStudioService(tmp_path / "scenes")
    created = service.create("org.test.draft", "Rascunho")
    sid = created["sessionId"]
    assert created["dirty"] is False and created["saved"] is False
    edited = service.transact(sid, "add-text", {"text": "Antes da queda", "x": 0.1, "y": 0.1})
    assert edited["dirty"] is True and edited["draftWrite"] == "saved"
    # A new project with the same ID sees the older draft and cannot overwrite it.
    parallel = service.create("org.test.draft", "outro")
    assert parallel["draft"] == {"available": True, "pending": True}
    # The editing process is gone; a new service on the same root recovers.
    revived = SceneStudioService(tmp_path / "scenes")
    reopened = revived.load("org.test.draft")
    assert reopened["draft"] == {"available": True, "pending": True}
    assert reopened["document"]["scenes"][0]["layers"] == []
    rid = reopened["sessionId"]
    # Edits before the decision never overwrite the older draft.
    blocked = revived.transact(rid, "add-scene", {"name": "Outra"})
    assert blocked["draftWrite"] == "blocked"
    restored = revived.transact(rid, "restore-draft", {})
    assert restored["document"]["scenes"][0]["layers"][0]["text"] == "Antes da queda"
    assert restored["draft"]["pending"] is False
    undone = revived.transact(rid, "undo", {})
    assert undone["document"]["scenes"][0]["layers"] == []
    revived.transact(rid, "redo", {})
    saved = revived.save(rid)
    assert saved["snapshot"]["dirty"] is False
    assert saved["snapshot"]["draft"]["available"] is False
    assert revived.list() == ["org.test.draft"]
    with pytest.raises(SceneAuthoringError):
        revived.create("org.test.draft", "duplicado")
    final = revived.load("org.test.draft")
    assert final["document"]["scenes"][0]["layers"][0]["text"] == "Antes da queda"
    assert final["draft"] == {"available": False, "pending": False}


def test_discarded_draft_and_failed_draft_write_never_fail_the_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = SceneStudioService(tmp_path / "scenes")
    sid = service.create("org.test.discard", "Descartar")["sessionId"]
    service.transact(sid, "add-text", {"text": "x", "x": 0.1, "y": 0.1})
    other = SceneStudioService(tmp_path / "scenes")
    rid = other.load("org.test.discard")["sessionId"]
    dropped = other.transact(rid, "discard-draft", {})
    assert dropped["draft"] == {"available": False, "pending": False}
    with pytest.raises(SceneAuthoringError):
        other.transact(rid, "restore-draft", {})

    def boom(*_args: object, **_kwargs: object) -> None:
        raise OSError("disco cheio")

    monkeypatch.setattr("steamzero.domain.scene_authoring.save", boom)
    failed = other.transact(rid, "add-text", {"text": "y", "x": 0.2, "y": 0.2})
    assert failed["draftWrite"] == "failed"
    assert failed["document"]["scenes"][0]["layers"][0]["text"] == "y"
    assert failed["dirty"] is True


def test_compiled_reads_saved_revision_and_reports_missing_master(tmp_path: Path) -> None:
    service = SceneStudioService(tmp_path / "scenes")
    sid = service.create("org.test.compiled", "Compilar")["sessionId"]
    with pytest.raises(SceneAuthoringError):
        service.compiled("org.test.compiled", "scene-1")
    photo = tmp_path / "p.png"
    photo.write_bytes(_png(32, 18) + b"payload")
    media = service.import_media(sid, photo, origin="folder")["mediaId"]
    service.transact(sid, "drop", {"mediaId": media, "x": 0.5, "y": 0.5})
    service.save(sid)
    service.transact(sid, "add-text", {"text": "só no rascunho", "x": 0.1, "y": 0.1})
    compiled = service.compiled("org.test.compiled", "scene-1")
    elements = compiled["scene"]["views"][0]["elements"]
    assert [item["kind"] for item in elements] == ["image"]  # draft is not published
    assert elements[0]["source"] == service.master_path(media).resolve().as_uri()
    assert len(compiled["revision"]) == 64
    service.master_path(media).unlink()
    degraded = service.compiled("org.test.compiled", "scene-1")
    assert degraded["fidelity"]["state"] == "partial"
    assert any(loss["feature"] == "master-missing" for loss in degraded["fidelity"]["losses"])


def test_catalog_and_journey_resolver_publish_the_saved_revision(tmp_path: Path) -> None:
    from steamzero.adapters.scene_studio import resolve_journey_authored_scene

    root = tmp_path / "scenes"
    service = SceneStudioService(root)
    assert resolve_journey_authored_scene("org.test.res", "scene-1", root=root)["state"] == (
        "missing"
    )
    sid = service.create("org.test.res", "Oficina")["sessionId"]
    service.transact(sid, "add-text", {"text": "Salvo", "x": 0.1, "y": 0.1})
    service.save(sid)
    service.transact(sid, "add-scene", {"name": "Rascunho"})  # unsaved: not published
    assert service.catalog() == [
        {
            "projectId": "org.test.res",
            "sceneId": "scene-1",
            "name": "Cena 1",
            "projectName": "Oficina",
            "key": "authored:org.test.res/scene-1",
        }
    ]
    first = resolve_journey_authored_scene("org.test.res", "scene-1", root=root)
    second = resolve_journey_authored_scene("org.test.res", "scene-1", root=root)
    assert first["state"] == "resolved" and first["source"] == "authored"
    assert first["revision"] == second["revision"] and first["scene"] == second["scene"]
    assert first["scene"]["views"][0]["elements"][0]["text"] == "Salvo"
    assert resolve_journey_authored_scene("org.test.res", "scene-9", root=root)["state"] == (
        "missing"
    )


def test_motion_preview_uses_draft_then_matches_saved_launcher_revision(tmp_path: Path) -> None:
    service = SceneStudioService(tmp_path / "scenes")
    sid = service.create("org.test.motion", "Movimento")["sessionId"]
    state = service.transact(sid, "add-text", {"text": "Título", "x": 0.1, "y": 0.2})
    layer_id = state["selection"][0]
    service.save(sid)
    first = {
        "timeMs": 0,
        "offsetX": -0.1,
        "offsetY": 0,
        "opacity": 0,
        "scale": 1,
        "easing": "linear",
    }
    second = {**first, "timeMs": 500, "offsetX": 0, "opacity": 1}
    service.transact(
        sid, "set-timeline", {"layerId": layer_id, "event": "enter", "frames": [first, second]}
    )
    preview = service.transact(sid, "preview-motion", {})
    assert preview["draft"] is True
    assert preview["durations"]["enter"] == 500
    assert "on" in preview["view"]["elements"][0]
    saved = service.compiled("org.test.motion", "scene-1")
    assert "on" not in saved["scene"]["views"][0]["elements"][0]
    service.save(sid)
    saved = service.compiled("org.test.motion", "scene-1")
    assert saved["revision"] == preview["revision"]
    assert saved["scene"]["views"][0] == preview["view"]
    assert service.transact(sid, "preview-motion", {})["draft"] is False


def test_wheel_through_service_keeps_single_masters_and_publishes_states(tmp_path: Path) -> None:
    from steamzero.adapters.scene_studio import resolve_journey_authored_scene

    root = tmp_path / "scenes"
    service = SceneStudioService(root)
    sid = service.create("org.test.wheel", "Wheel")["sessionId"]
    media = []
    for index in range(4):
        logo = tmp_path / f"logo-{index}.png"
        logo.write_bytes(_png(40, 20) + bytes([index]) * 32)
        media.append(service.import_media(sid, logo, origin="library")["mediaId"])
    created = service.transact(sid, "add-wheel", {"mediaIds": media})
    wheel_id = created["selection"][0]
    assert created["compiledWheels"][wheel_id]["count"] == 4
    changed = service.transact(
        sid, "set-wheel", {"layerId": wheel_id, "changes": {"side": {"mode": "silhouette"}}}
    )
    states = changed["compiledWheels"][wheel_id]["states"]
    assert states[0]["entries"][1]["recipe"]["nodes"][0]["type"] == "silhouette"
    service.save(sid)
    stored = sorted(path.name for path in (root / "masters").iterdir())
    assert stored == sorted(media)  # one file per master, no persisted variants
    published = resolve_journey_authored_scene("org.test.wheel", "scene-1", root=root)
    element = published["scene"]["views"][0]["elements"][0]
    assert element["kind"] == "wheel"
    assert element["wheel"] == changed["compiledWheels"][wheel_id]
    reopened = service.load("org.test.wheel")
    assert reopened["compiledWheels"][wheel_id] == element["wheel"]
    for name in media:
        assert (root / "masters" / name).read_bytes() != b""
        assert sa_master_id((root / "masters" / name).read_bytes()) == name


def sa_master_id(payload: bytes) -> str:
    from steamzero.domain.scene_authoring import master_id

    return master_id(payload)


def test_snapshots_carry_a_monotonic_revision_in_processing_order(tmp_path: Path) -> None:
    service = SceneStudioService(tmp_path / "scenes")
    first = service.create("org.test.revision", "Revisão")
    sid = first["sessionId"]
    second = service.transact(sid, "add-text", {"text": "a", "x": 0.1, "y": 0.1})
    third = service.transact(sid, "select", {"layerId": None})
    assert first["revision"] < second["revision"] < third["revision"]
