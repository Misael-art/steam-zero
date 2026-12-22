# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Acceptance 1: direct scene authoring with masters preserved and recipes."""

from __future__ import annotations

from pathlib import Path

import pytest

from steamzero.domain import scene_authoring as sa

PHOTO = b"\x89PNG\r\n\x1a\n" + b"fixture-photo-a" * 64
OTHER = b"\x89PNG\r\n\x1a\n" + b"fixture-photo-b" * 64


def test_contextual_text_preserves_fallback_and_rejects_private_fields_and_actions() -> None:
    scene = sa.SceneAuthoringSession()
    layer = scene.add_text("Sem jogo", 0.1, 0.2)
    v1 = scene.document
    scene.set_content(layer, {"field": "year", "action": "play"})
    saved = scene.document
    assert saved["schemaVersion"] == sa.EFFECTS_SCHEMA_VERSION
    for binding in ({"field": "path"}, {"action": "exec"}, {"action": {"url": "file:///tmp"}}):
        with pytest.raises(sa.SceneAuthoringError, match="não publicado"):
            scene.set_content(layer, binding)
    assert scene.document == saved
    scene.undo()
    assert scene.document == v1
    scene.redo()
    compiled = sa.compile_scene(sa.parse(sa.serialize(scene.document)), "scene-1", str)
    element = compiled["scene"]["views"][0]["elements"][0]
    assert element["kind"] == "boundText"
    assert element["binding"] == {"source": "item", "field": "year", "valueType": "integer"}
    assert element["fallbackText"] == "Sem jogo"
    assert element["sceneAction"] == "play"
    scene.set_content(layer, {})
    assert "content" not in scene.layer(layer)


def _session() -> tuple[sa.SceneAuthoringSession, str, str]:
    session = sa.SceneAuthoringSession()
    a = session.import_master(
        PHOTO,
        name="Capa A",
        media_type="image/png",
        width=1600,
        height=900,
        origin="folder",
        source_ref="fixtures/a.png",
    )
    b = session.import_master(
        OTHER,
        name="Capa B",
        media_type="image/png",
        width=800,
        height=800,
        origin="library",
        source_ref="library://b",
    )
    return session, a, b


def test_asset_category_and_placement_are_saved_with_the_same_masters() -> None:
    session, original, alternate = _session()
    assert sa.media_category("image/png", "game.png", ("flyers",)) == "flyer"
    assert sa.media_category("image/png", "game.png", ("support-texture",)) == "cartridge"
    assert sa.media_category("image/png", "spin-game.png") == "spin"
    session.set_media_category(original, "fanart")
    fixed = session.drop_master(original, 0.3, 0.4)
    dynamic = session.drop_master(original, 0.7, 0.6, content={"field": "flyerUrl"})
    session.set_content(dynamic, {"alternateMediaId": alternate, "platformId": "nes-famicom"})
    saved = session.document
    with pytest.raises(sa.SceneAuthoringError, match="ausente"):
        session.set_content(dynamic, {"alternateMediaId": "0" * 64, "hourStart": 18, "hourEnd": 6})
    assert session.document == saved
    session.undo()
    assert session.layer(dynamic)["content"] == {"field": "flyerUrl"}
    session.redo()
    parsed = sa.parse(sa.serialize(session.document))
    assert [item["id"] for item in parsed["masters"]] == [original, alternate]
    assert parsed["masters"][0]["category"] == "fanart"
    assert "content" not in session.layer(fixed)
    elements = sa.compile_scene(parsed, "scene-1", str)["scene"]["views"][0]["elements"]
    assert elements[1]["source"] == original
    assert elements[1]["contextualImage"] == {
        "alternateSource": alternate,
        "platformId": "nes-famicom",
    }


def test_drop_move_resize_align_recipe_undo_redo_and_reopen(tmp_path: Path) -> None:
    session, a, b = _session()
    assert (
        session.import_master(
            PHOTO,
            name="dup",
            media_type="image/png",
            width=1600,
            height=900,
            origin="folder",
            source_ref="x",
        )
        == a
    )
    first = session.drop_master(a, 0.3, 0.4)
    layer = session.layer(first)
    assert layer["x"] + layer["w"] / 2 == pytest.approx(0.3)
    # 16:9 photo on a 16:9 stage: normalized w == h keeps the pixel aspect.
    assert layer["w"] == pytest.approx(layer["h"])

    second = session.drop_master(b, 0.7, 0.6, width=0.2)
    snap = session.move(
        [second], 0.0, session.layer(first)["y"] - session.layer(second)["y"] + 0.004
    )
    assert any(guide["axis"] == "horizontal" for guide in snap.guides)
    assert session.layer(second)["y"] == pytest.approx(session.layer(first)["y"])

    before = session.layer(first)
    ratio = before["w"] / before["h"]
    resized = session.resize(first, "se", before["x"] + 0.5, before["y"] + 0.1)
    assert resized["w"] / resized["h"] == pytest.approx(ratio)
    free = session.resize(first, "e", resized["x"] + 0.3, 0)
    assert free["h"] == pytest.approx(resized["h"])

    session.align([first, second], "left")
    assert session.layer(first)["x"] == pytest.approx(session.layer(second)["x"])
    session.align([second], "hcenter")
    assert session.layer(second)["x"] + session.layer(second)["w"] / 2 == pytest.approx(0.5)

    recipe = session.set_recipe(first, brightness=0.2, saturation=0.0, preset="mono", focalX=0.3)
    assert recipe["preset"] == "mono"
    # The same master can be reused with another treatment.
    reuse = session.drop_master(a, 0.5, 0.5)
    assert session.layer(reuse)["recipe"] == sa.default_recipe()
    assert len(session.document["masters"]) == 2

    session.undo()
    assert reuse not in {layer["id"] for layer in session.layers()}
    session.redo()
    assert reuse in {layer["id"] for layer in session.layers()}

    # Window resize changes pixels only; normalized composition is unchanged.
    big, small = sa.Viewport.fit(1440, 900), sa.Viewport.fit(1024, 740)
    for viewport in (big, small):
        px = viewport.to_pixels(session.layer(first))
        sx, sy = viewport.to_stage(px["x"], px["y"])
        assert (sx, sy) == pytest.approx((session.layer(first)["x"], session.layer(first)["y"]))
    assert big.width / big.height == pytest.approx(small.width / small.height)

    path = tmp_path / "experience.scene.json"
    sa.save(path, session.document)
    reopened = sa.SceneAuthoringSession(sa.load(path))
    assert reopened.layer(first) == session.layer(first)
    assert reopened.layer(first)["recipe"]["preset"] == "mono"
    assert {m["id"] for m in reopened.document["masters"]} == {a, b}
    store = {"fixtures/a.png": PHOTO, "library://b": OTHER}
    report = reopened.media_report(lambda m: store.get(m["sourceRef"]))
    assert {item["status"] for item in report} == {"available"}


def test_layers_order_visibility_lock_and_text() -> None:
    session, a, _b = _session()
    one = session.drop_master(a, 0.2, 0.2)
    text = session.add_text("Título", 0.1, 0.1)
    session.reorder(text, 0)
    assert [layer["id"] for layer in session.layers()] == [text, one]
    session.set_flag(one, "visible", False)
    session.set_flag(one, "locked", True)
    with pytest.raises(sa.SceneAuthoringError, match="bloqueada"):
        session.move([one], 0.1, 0.1)
    assert session.select(one) == [one]
    assert session.select(text, extend=True) == [one, text]


def test_missing_moved_or_changed_master_is_reported_not_replaced() -> None:
    session, a, b = _session()
    session.drop_master(a, 0.5, 0.5)
    report = {
        item["mediaId"]: item
        for item in session.media_report(
            lambda m: {"fixtures/a.png": b"tampered"}.get(m["sourceRef"])
        )
    }
    assert report[a]["status"] == "changed"
    assert report[b]["status"] == "missing" and report[b]["action"] == "relink-or-remove"
    assert session.layers()[0]["mediaId"] == a


def test_library_filter_does_not_touch_treatment() -> None:
    session, a, _b = _session()
    layer = session.drop_master(a, 0.5, 0.5)
    session.set_recipe(layer, preset="warm")
    assert [m["id"] for m in session.library(origin="folder")] == [a]
    assert session.library(query="capa b")[0]["origin"] == "library"
    assert session.layer(layer)["recipe"]["preset"] == "warm"


def test_invalid_file_and_failed_write_preserve_previous_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, a, _b = _session()
    session.drop_master(a, 0.5, 0.5)
    path = tmp_path / "p.scene.json"
    sa.save(path, session.document)
    saved = path.read_bytes()
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"{not json")
    with pytest.raises(sa.SceneAuthoringError):
        sa.load(bad)

    def boom(*_args: object, **_kwargs: object) -> None:
        raise OSError("disco cheio")

    session.drop_master(a, 0.1, 0.1)
    monkeypatch.setattr(sa.fs, "write_atomic", boom)
    with pytest.raises(OSError):
        sa.save(path, session.document)
    assert path.read_bytes() == saved
    with pytest.raises(sa.SceneAuthoringError):
        sa.parse(saved.replace(a.encode(), b"0" * 64, 1))


def test_budgets_and_refusals_leave_history_intact() -> None:
    session, a, _b = _session()
    depth = session.can_undo
    with pytest.raises(sa.SceneAuthoringError):
        session.set_recipe("nope", preset="mono")
    with pytest.raises(sa.SceneAuthoringError):
        session.drop_master("f" * 64, 0.5, 0.5)
    assert session.can_undo == depth
    for _ in range(sa.MAX_LAYERS_PER_SCENE):
        session.drop_master(a, 0.5, 0.5, width=0.05)
    with pytest.raises(sa.SceneAuthoringError, match="limite"):
        session.drop_master(a, 0.5, 0.5)


def test_inspector_geometry_text_typography_and_rename_are_undoable() -> None:
    session, a, _b = _session()
    layer = session.drop_master(a, 0.5, 0.5)
    exact = session.set_geometry(layer, x=0.1, y=0.2, w=0.4, h=0.3)
    assert (exact["x"], exact["y"], exact["w"], exact["h"]) == (0.1, 0.2, 0.4, 0.3)
    partial = session.set_geometry(layer, w=0.5)
    assert (partial["x"], partial["w"], partial["h"]) == (0.1, 0.5, 0.3)
    with pytest.raises(sa.SceneAuthoringError):
        session.set_geometry(layer, w=0.0)
    assert session.layer(layer)["w"] == 0.5
    with pytest.raises(sa.SceneAuthoringError):
        session.set_text(layer, text="foto não é texto")

    text = session.add_text("Título", 0.1, 0.1)
    assert session.layer(text)["style"] == sa.default_text_style()
    styled = session.set_text(
        text, text="Meridiano Boreal", fontSize=0.12, color="#FFAA00", weight="regular"
    )
    assert styled["text"] == "Meridiano Boreal"
    assert styled["style"]["color"] == "#ffaa00"
    assert styled["style"]["fontSize"] == 0.12
    for bad in ({"color": "red"}, {"weight": "black"}, {"align": "justify"}, {"kerning": 1}):
        with pytest.raises(sa.SceneAuthoringError):
            session.set_text(text, **bad)
    assert session.layer(text)["style"]["weight"] == "regular"
    session.rename_layer(text, "Título da cena")
    assert session.layer(text)["name"] == "Título da cena"
    with pytest.raises(sa.SceneAuthoringError):
        session.rename_layer(text, "   ")
    session.undo()
    session.undo()
    assert session.layer(text)["style"] == sa.default_text_style()


def test_copy_paste_duplicate_keep_masters_and_select_the_copies() -> None:
    session, a, b = _session()
    first = session.drop_master(a, 0.3, 0.3)
    second = session.drop_master(b, 0.7, 0.7)
    session.set_recipe(first, preset="mono")
    assert session.copy([second, first]) == 2
    before = session.document
    pasted = session.paste()
    assert len(pasted) == 2 and set(pasted).isdisjoint({first, second})
    assert session.selection == pasted
    layers = session.layers()
    copy_first = next(layer for layer in layers if layer["id"] == pasted[0])
    assert copy_first["mediaId"] == a and copy_first["recipe"]["preset"] == "mono"
    assert copy_first["x"] == pytest.approx(session.layer(first)["x"] + sa.PASTE_OFFSET)
    assert session.document["masters"] == before["masters"]
    session.paste()
    assert len(session.layers()) == 6
    dup = session.duplicate([first])
    assert len(dup) == 1 and session.layer(dup[0])["mediaId"] == a
    session.set_flag(first, "locked", True)
    with pytest.raises(sa.SceneAuthoringError):
        session.remove_layers([first, dup[0]])
    assert len(session.layers()) == 7
    session.remove_layers([dup[0], second])
    assert len(session.layers()) == 5
    session.undo()
    assert len(session.layers()) == 7
    with pytest.raises(sa.SceneAuthoringError):
        sa.SceneAuthoringSession().paste()
    with pytest.raises(sa.SceneAuthoringError):
        session.copy([])


def test_scene_rename_remove_and_dirty_tracking() -> None:
    session = sa.SceneAuthoringSession()
    assert not session.dirty
    scene = session.add_scene("Detalhes")
    assert session.dirty and session.scene_id == scene
    session.rename_scene(scene, "Detalhes do jogo")
    session.mark_saved()
    assert not session.dirty
    session.remove_scene(scene)
    assert session.dirty and session.scene_id == "scene-1"
    with pytest.raises(sa.SceneAuthoringError):
        session.remove_scene("scene-1")
    session.undo()
    assert not session.dirty
    assert [item["name"] for item in session.document["scenes"]][-1] == "Detalhes do jogo"


def test_legacy_text_layer_gains_default_style_and_style_on_image_is_refused() -> None:
    legacy = sa.new_document()
    legacy["scenes"][0]["layers"].append(
        {
            "id": "text-1",
            "kind": "text",
            "name": "Antigo",
            "text": "Antigo",
            "x": 0.1,
            "y": 0.1,
            "w": 0.3,
            "h": 0.08,
            "visible": True,
            "locked": False,
            "recipe": sa.default_recipe(),
        }
    )
    migrated = sa.validate_document(legacy)
    assert migrated["scenes"][0]["layers"][0]["style"] == sa.default_text_style()
    broken = sa.validate_document(legacy)
    broken["scenes"][0]["layers"][0]["kind"] = "image"
    broken["scenes"][0]["layers"][0]["mediaId"] = "0" * 64
    with pytest.raises(sa.SceneAuthoringError):
        sa.validate_document(broken)


def test_compile_scene_matches_renderer_ir_and_reports_losses() -> None:
    session, a, b = _session()
    photo = session.drop_master(a, 0.4, 0.4)
    plain = session.drop_master(b, 0.8, 0.8, width=0.1)
    session.set_recipe(plain, fit="contain")
    session.set_recipe(photo, preset="mono")
    title = session.add_text("Oficina", 0.1, 0.1)
    session.set_text(title, align="center", fontSize=0.1, color="#13bdf2")
    session.set_flag(plain, "visible", False)
    compiled = sa.compile_scene(session.document, "scene-1", lambda sha: f"file:///m/{sha}")
    view = compiled["scene"]["views"][0]
    assert view["id"] == sa.COMPILED_VIEW_ID
    by_layer = {item["origin"]["layerId"]: item for item in view["elements"]}
    image = by_layer[photo]
    assert image["kind"] == "image" and image["source"] == f"file:///m/{a}"
    layer = session.layer(photo)
    assert image["layout"] == {
        "x": layer["x"],
        "y": layer["y"],
        "width": layer["w"],
        "height": layer["h"],
    }
    assert by_layer[plain]["appearance"]["visible"] is False
    text = by_layer[title]
    assert text["text"] == "Oficina" and text["layout"]["fontSize"] == 0.1

    assert text["appearance"]["color"] == "#13bdf2"
    assert [item["appearance"]["layer"] for item in view["elements"]] == [0, 1, 2]
    assert image["appearance"]["fit"] == "cover"
    assert image["appearance"]["effects"] == sa.recipe_effects(session.layer(photo)["recipe"])
    assert {effect["type"] for effect in image["appearance"]["effects"]} == {"saturation"}
    assert by_layer[plain]["appearance"]["fit"] == "contain"
    assert by_layer[plain]["appearance"]["effects"] == []
    assert text["appearance"]["align"] == "center" and text["appearance"]["wrap"] is True
    assert (text["appearance"]["weight"], text["appearance"]["family"]) == ("bold", "sans")
    # Color, framing, focal point and typography are executed, not lost.
    assert compiled["fidelity"]["losses"] == []
    assert compiled["fidelity"]["state"] == "complete"
    clean = sa.SceneAuthoringSession()
    clean.add_text("x", 0.1, 0.1)
    assert sa.compile_scene(clean.document, "scene-1", str)["fidelity"]["state"] == "complete"
    with pytest.raises(sa.SceneAuthoringError):
        sa.compile_scene(clean.document, "scene-9", str)


def test_recipe_effects_mapping_matches_editor_presets() -> None:
    base = sa.default_recipe()
    assert sa.recipe_effects(base) == []
    mono = sa.recipe_effects({**base, "preset": "mono", "brightness": -0.2})
    assert mono == [
        {"type": "saturation", "parameters": {"amount": -1.0}},
        {"type": "brightness", "parameters": {"amount": -0.2}},
    ]
    warm = sa.recipe_effects({**base, "preset": "warm", "saturation": 1.5})
    assert warm[0] == {"type": "saturation", "parameters": {"amount": 0.5}}
    assert warm[-1]["parameters"]["color"] == "#ff9a3c"


def test_scene_effects_and_motion_keep_the_master_and_round_trip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session, master, _ = _session()
    photo = session.drop_master(master, 0.5, 0.5)
    scene_v1 = session.document
    assert sa.parse(sa.serialize(scene_v1)) == scene_v1
    session.set_recipe(photo, preset="warm", effects=[{"type": "contrast", "amount": 0.25}])
    start = {
        "timeMs": 0,
        "offsetX": 0.1,
        "offsetY": 0,
        "opacity": 0,
        "scale": 0.8,
        "easing": "linear",
    }
    end = {**start, "timeMs": 600, "offsetX": 0.0, "opacity": 1, "scale": 1, "easing": "easeOut"}
    session.set_timeline(photo, "enter", [start, end])
    document = session.document
    assert (document["schemaVersion"], document["kind"]) == (2, sa.EFFECTS_KIND)
    with pytest.raises(sa.SceneAuthoringError, match="v2"):
        sa.validate_document({**document, "schemaVersion": 1, "kind": sa.KIND})
    with pytest.raises(ValueError, match="repetido"):
        session.set_recipe(photo, effects=[{"type": "blur"}, {"type": "blur"}])
    with pytest.raises(sa.SceneAuthoringError, match="primeiro"):
        session.set_timeline(photo, "enter", [end])
    with pytest.raises(sa.SceneAuthoringError, match="fora"):
        session.set_timeline(photo, "enter", [start, {**end, "scale": 3}])
    assert session.document == document
    session.undo()
    assert "timelines" not in session.layer(photo)
    session.undo()
    assert session.document == scene_v1
    session.redo()
    session.redo()
    reopened = sa.parse(sa.serialize(session.document))
    assert reopened == document
    output = sa.compile_scene(reopened, "scene-1", lambda sha: f"file:///m/{sha}")
    element = output["scene"]["views"][0]["elements"][0]
    assert element["source"] == f"file:///m/{master}"
    effects = element["appearance"]["effects"]
    assert [effect["type"] for effect in effects] == ["colorize", "contrast"]
    assert effects[1]["parameters"] == {"amount": 0.25}
    first, second = element["on"]["enter"]
    assert first["duration"] == 0 and second["duration"] == 0.6
    x, _, opacity, scale = second["animations"]
    assert x == {"property": "x", "to": element["layout"]["x"], "easing": "easeOut"}
    assert opacity["to"] == scale["to"] == 1
    session.copy([photo])
    session.undo()
    session.undo()
    assert session.document == scene_v1
    [pasted] = session.paste()
    assert session.layer(pasted)["timelines"]["enter"] == [start, end]
    assert session.document["schemaVersion"] == 2
    before = session.document
    with monkeypatch.context() as limit:
        limit.setattr(sa, "MAX_DOCUMENT_BYTES", len(sa.serialize(before)))
        with pytest.raises(sa.SceneAuthoringError, match="excede o limite"):
            session.set_timeline(pasted, "exit", [start, end])
    assert session.document == before


def _logos(session: sa.SceneAuthoringSession, count: int) -> list[str]:
    return [
        session.import_master(
            b"\x89PNG\r\n\x1a\n" + bytes([index]) * 96,
            name=f"Logo {index}",
            media_type="image/png",
            width=400,
            height=200,
            origin="library",
            source_ref=f"library://logo-{index}",
        )
        for index in range(count)
    ]


def test_wheel_from_library_logos_is_validated_editable_and_undoable() -> None:
    session = sa.SceneAuthoringSession()
    logos = _logos(session, 5)
    with pytest.raises(sa.SceneAuthoringError):
        session.add_wheel(logos[:1])
    with pytest.raises(sa.SceneAuthoringError):
        session.add_wheel([logos[0], "f" * 64])
    wheel_id = session.add_wheel(logos)
    document = session.document
    assert document["schemaVersion"] == sa.EFFECTS_SCHEMA_VERSION
    assert session.layer(wheel_id)["wheel"]["items"] == logos
    edited = session.set_wheel(
        wheel_id,
        side={"mode": "silhouette", "color": "#FFFFFF", "opacity": 0.4},
        center={"outlineWidth": 6, "outlineColor": "#13BDF2"},
        motion={"durationMs": 300, "interruption": "snap"},
        selected=9,
    )
    assert edited["side"] == {
        "mode": "silhouette",
        "color": "#ffffff",
        "opacity": 0.4,
        "scale": 0.75,
    }
    assert edited["center"]["outlineColor"] == "#13bdf2" and edited["center"]["scale"] == 1.2
    assert edited["selected"] == 4
    for bad in (
        {"side": {"mode": "sepia"}},
        {"motion": {"easing": "bounce"}},
        {"items": logos * 3},
    ):
        with pytest.raises(sa.SceneAuthoringError):
            session.set_wheel(wheel_id, **bad)
    session.undo()
    assert session.layer(wheel_id)["wheel"]["side"]["mode"] == "grayscale"
    assert len(session.document["masters"]) == 5
    with pytest.raises(sa.SceneAuthoringError):
        session.set_wheel(session.add_text("x", 0.1, 0.1), selected=1)


def test_compiled_wheel_uses_one_master_per_item_and_recipes_per_state() -> None:
    session = sa.SceneAuthoringSession()
    logos = _logos(session, 4)
    wheel_id = session.add_wheel(logos)
    session.set_wheel(wheel_id, center={"saturation": 1.3}, motion={"durationMs": 180})
    element = sa.compile_scene(session.document, "scene-1", lambda sha: f"file:///m/{sha}")[
        "scene"
    ]["views"][0]["elements"][0]
    wheel = element["wheel"]
    assert element["kind"] == "wheel" and wheel["count"] == 4 and len(wheel["states"]) == 4
    for focus, state in enumerate(wheel["states"]):
        entries = state["entries"]
        assert [entry["key"] for entry in entries] == [f"item-{i}" for i in range(4)]
        assert [entry["source"] for entry in entries] == [f"file:///m/{sha}" for sha in logos]
        assert [entry["state"] for entry in entries].count("focused") == 1
        assert entries[focus]["state"] == "focused" and entries[focus]["recipeName"] == "center"
        centre = entries[focus]["recipe"]["nodes"]
        assert {node["type"] for node in centre} == {"saturation", "outline"}
        outline = next(node for node in centre if node["type"] == "outline")
        assert outline["parameters"]["mask"] == "alpha"
        sides = [entry for index, entry in enumerate(entries) if index != focus]
        assert {entry["recipeName"] for entry in sides} == {"side"}
        assert all(entry["recipe"]["nodes"][0]["type"] == "grayscale" for entry in sides)
        assert all(entry["scale"] < entries[focus]["scale"] for entry in sides)
        assert entries[focus]["motionTransitions"]["move"] == {
            "duration": 180,
            "easing": "cubicOut",
        }
        assert entries[focus]["interruption"] == "retarget"
    recipes = sa.wheel_asset_recipes(
        {
            **session.layer(wheel_id)["wheel"],
            "center": {
                "saturation": 1.0,
                "outlineWidth": 0.0,
                "outlineColor": "#ffffff",
                "scale": 1.2,
            },
        }
    )
    assert recipes["center"]["nodes"] == []


def test_wheel_round_trip_keeps_it_editable(tmp_path: Path) -> None:
    session = sa.SceneAuthoringSession()
    logos = _logos(session, 3)
    wheel_id = session.add_wheel(logos)
    session.set_wheel(wheel_id, side={"mode": "silhouette"})
    target = tmp_path / "wheel.scene.json"
    sa.save(target, session.document)
    reopened = sa.SceneAuthoringSession(sa.load(target))
    assert reopened.document == session.document
    assert reopened.set_wheel(wheel_id, selected=2)["selected"] == 2


def test_crop_and_mask_are_non_destructive_v2_recipes() -> None:
    session = sa.SceneAuthoringSession()
    photo = session.import_master(
        PHOTO,
        name="A",
        media_type="image/png",
        width=400,
        height=200,
        origin="folder",
        source_ref="a",
    )
    layer = session.drop_master(photo, 0.5, 0.5)
    assert session.document["schemaVersion"] == sa.SCHEMA_VERSION
    recipe = session.set_recipe(
        layer, crop={"left": 0.1, "right": 0.2}, mask={"shape": "ellipse", "radius": 0.1}
    )
    assert recipe["crop"] == {"left": 0.1, "top": 0.0, "right": 0.2, "bottom": 0.0}
    assert recipe["mask"] == {"shape": "ellipse", "radius": 0.5}
    assert session.document["schemaVersion"] == sa.EFFECTS_SCHEMA_VERSION
    for bad in (
        {"crop": {"left": "x"}},
        {"crop": {"middle": 0.1}},
        {"mask": {"shape": "star"}},
    ):
        with pytest.raises(sa.SceneAuthoringError):
            session.set_recipe(layer, **bad)
    appearance = sa.compile_scene(session.document, "scene-1", str)["scene"]["views"][0][
        "elements"
    ][0]["appearance"]
    assert appearance["crop"]["right"] == 0.2 and appearance["mask"]["shape"] == "ellipse"
    assert (appearance["sourceWidth"], appearance["sourceHeight"]) == (400, 200)
    cleared = session.set_recipe(
        layer, crop={"left": 0, "top": 0, "right": 0, "bottom": 0}, mask={"shape": "none"}
    )
    assert "crop" not in cleared and "mask" not in cleared
    text = session.add_text("x", 0.1, 0.1)
    with pytest.raises(sa.SceneAuthoringError):
        session.set_recipe(text, crop={"left": 0.1})
    assert session.document["masters"][0]["id"] == photo  # the master is untouched


def test_aspect_variants_keep_the_base_and_compile_per_aspect() -> None:
    session = sa.SceneAuthoringSession()
    text = session.add_text("Título", 0.1, 0.1)
    base = session.layer(text)
    variant = session.set_geometry(text, x=0.02, w=0.5, aspect="21:9")
    assert (variant["x"], variant["w"]) == (base["x"], base["w"])  # base untouched
    assert variant["variants"]["21:9"] == {"x": 0.02, "y": base["y"], "w": 0.5, "h": base["h"]}
    assert session.document["schemaVersion"] == sa.EFFECTS_SCHEMA_VERSION
    assert sa.effective_geometry(session.layer(text), "21:9")["x"] == 0.02
    assert sa.effective_geometry(session.layer(text), "16:10")["x"] == base["x"]
    with pytest.raises(sa.SceneAuthoringError):
        session.set_geometry(text, x=0.1, aspect="4:3")
    with pytest.raises(sa.SceneAuthoringError):
        session.clear_variant(text, "16:9")
    element = sa.compile_scene(session.document, "scene-1", str)["scene"]["views"][0]["elements"][0]
    assert element["variants"] == {
        "21:9": {"x": 0.02, "y": base["y"], "width": 0.5, "height": base["h"]}
    }
    assert [sa.nearest_aspect(*size) for size in ((1280, 800), (1920, 1080), (2560, 1080))] == [
        "16:10",
        "16:9",
        "21:9",
    ]
    session.clear_variant(text, "21:9")
    assert "variants" not in session.layer(text)
    broken = session.document
    broken["scenes"][0]["layers"][0]["variants"] = {"21:9": {"x": 0.1}}
    with pytest.raises(sa.SceneAuthoringError):
        sa.validate_document(broken)
    legacy = sa.new_document()
    legacy["scenes"][0]["layers"].append(
        {**base, "variants": {"21:9": dict(x=0, y=0, w=0.2, h=0.2)}}
    )
    with pytest.raises(sa.SceneAuthoringError):
        sa.validate_document(legacy)


def test_layer_anchor_preserves_shape_and_yields_to_an_explicit_variant() -> None:
    session = sa.SceneAuthoringSession()
    layer_id = session.add_text("Rodapé", 0.6, 0.7)
    base = session.set_geometry(layer_id, w=0.3, h=0.2)
    assert session.document["schemaVersion"] == sa.SCHEMA_VERSION
    with pytest.raises(sa.SceneAuthoringError, match="posição de âncora"):
        session.set_anchor(layer_id, "free")
    assert session.layer(layer_id) == base

    session.set_anchor(layer_id, "bottom-right")
    anchored = session.layer(layer_id)
    assert session.document["schemaVersion"] == sa.EFFECTS_SCHEMA_VERSION
    assert sa.effective_geometry(anchored, "16:9") == {k: base[k] for k in ("x", "y", "w", "h")}
    assert sa.effective_geometry(anchored, "16:10") == pytest.approx(
        {"x": 0.6, "y": 0.73, "w": 0.3, "h": 0.18}
    )
    assert sa.effective_geometry(anchored, "21:9") == pytest.approx(
        {"x": 1 - 0.4 * 16 / 21, "y": 0.7, "w": 0.3 * 16 / 21, "h": 0.2}
    )
    variant = session.set_geometry(layer_id, x=0.125, aspect="21:9")
    assert variant["variants"]["21:9"] == pytest.approx(
        {"x": 0.125, "y": 0.7, "w": 0.3 * 16 / 21, "h": 0.2}
    )
    session.clear_variant(layer_id, "21:9")
    assert session.layer(layer_id) == anchored
    detached = session.document
    detached["scenes"][0]["layers"][0]["anchor"] = ["bottom-right"]
    with pytest.raises(sa.SceneAuthoringError, match="posição publicada"):
        sa.validate_document(detached)
    session.set_anchor(layer_id, "proportional")
    assert session.layer(layer_id) == base
    session.undo()
    assert session.layer(layer_id) == anchored


def test_small_anchored_layer_can_be_edited_in_another_aspect() -> None:
    session = sa.SceneAuthoringSession()
    layer_id = session.add_text("Marca", 0.75, 0.8)
    session.set_geometry(layer_id, w=sa.MIN_SIZE, h=sa.MIN_SIZE)
    session.set_anchor(layer_id, "center")
    variant = session.set_geometry(layer_id, x=0.5, aspect="21:9")["variants"]["21:9"]
    assert variant["w"] >= sa.MIN_SIZE
    assert variant["h"] == pytest.approx(sa.MIN_SIZE * 21 / 16)


@pytest.mark.parametrize(("axis", "aspect"), [("x", "16:9"), ("y", "16:10")])
def test_distribution_preserves_span_and_is_one_undo(axis: str, aspect: str) -> None:
    session = sa.SceneAuthoringSession()
    layers = []
    for position, size in ((0.1, 0.1), (0.25, 0.2), (0.8, 0.1)):
        layer_id = session.add_text("Título", position, position)
        session.set_geometry(layer_id, w=size, h=size)
        layers.append(layer_id)
    before = session.document
    session.distribute(list(reversed(layers)), axis, aspect)
    geometry = [sa.effective_geometry(session.layer(layer_id), aspect) for layer_id in layers]
    assert [rectangle[axis] for rectangle in geometry] == pytest.approx([0.1, 0.4, 0.8])
    assert [rectangle["w"] for rectangle in geometry] == [0.1, 0.2, 0.1]
    assert [rectangle["h"] for rectangle in geometry] == [0.1, 0.2, 0.1]
    if aspect != "16:9":
        assert "variants" not in session.layer(layers[0])
        assert session.layer(layers[1])["y"] == 0.25
        assert "variants" not in session.layer(layers[2])
    session.undo()
    assert session.document == before


def test_distribution_refuses_locked_or_overlapping_selection_without_editing() -> None:
    session = sa.SceneAuthoringSession()
    layers = [session.add_text("Título", 0.3, 0.3) for _ in range(3)]
    session.set_flag(layers[-1], "locked", True)
    locked = session.document
    with pytest.raises(sa.SceneAuthoringError, match="bloqueadas"):
        session.distribute(layers, "x")
    assert session.document == locked
    session.set_flag(layers[-1], "locked", False)
    overlapped = session.document
    with pytest.raises(sa.SceneAuthoringError, match="abrir espaço"):
        session.distribute(layers, "x")
    assert session.document == overlapped


def test_group_is_organizational_and_moves_as_one_edit_at_every_aspect() -> None:
    session = sa.SceneAuthoringSession()
    left = session.add_text("Esquerda", 0.1, 0.2)
    intervening = session.add_text("Outra camada", 0.4, 0.3)
    right = session.add_text("Direita", 0.7, 0.2)
    session.set_anchor(right, "top-right")
    session.set_geometry(left, x=0.15, aspect="21:9")
    before = sa.compile_scene(session.document, "scene-1", str)
    group = session.group_layers([right, left], "  Legendas ")
    assert session.document["scenes"][0]["groups"] == [
        {"id": group, "name": "Legendas", "layerIds": [left, right]}
    ]
    assert sa.compile_scene(session.document, "scene-1", str) == before
    assert session.select_group(group) == [left, right]
    assert session.select_group(group, extend=True) == []
    with pytest.raises(sa.SceneAuthoringError, match="mesmo nível"):
        session.group_layers([left, intervening], "Outro grupo")
    saved = session.document
    reopened = sa.SceneAuthoringSession(sa.parse(sa.serialize(saved)))
    assert reopened.select_group(group) == [left, right]
    originals = [reopened.layer(layer_id) for layer_id in (left, right)]
    reopened.move([left, right], 0.05, 0.1, aspect="21:9", snap=False)
    for source in originals:
        changed = reopened.layer(source["id"])
        old = sa.effective_geometry(source, "21:9")
        assert changed["x"] == source["x"]
        assert changed["variants"]["21:9"] == pytest.approx(
            {**old, "x": old["x"] + 0.05, "y": old["y"] + 0.1}
        )
    assert reopened.layer(intervening)["x"] == 0.4
    reopened.undo()
    assert reopened.document == saved
    reopened.move([left, right], 0.08, 0.0, snap=False)
    assert reopened.layer(left)["x"] == pytest.approx(0.18)
    assert reopened.layer(right)["x"] == pytest.approx(0.78)
    reopened.undo()
    assert reopened.document == saved
    reopened.rename_group(group, "HUD")
    reopened.ungroup(group)
    assert "groups" not in reopened.document["scenes"][0]
    assert [layer["id"] for layer in reopened.layers()] == [left, intervening, right]
    reopened.undo()
    assert reopened.document["scenes"][0]["groups"][0]["name"] == "HUD"


def test_group_copy_and_removal_keep_members_valid(tmp_path: Path) -> None:
    session = sa.SceneAuthoringSession()
    members = [session.add_text(str(i), i / 10, 0.3) for i in range(3)]
    group = session.group_layers(members, "Painel")
    assert session.document["schemaVersion"] == sa.EFFECTS_SCHEMA_VERSION
    copied = session.duplicate(members)
    first, second = session.document["scenes"][0]["groups"]
    assert first["id"] == group
    assert second["id"] != first["id"]
    assert second["layerIds"] == copied
    assert set(copied).isdisjoint(members)
    assert session.copy([members[0]]) == 1
    partial = session.paste()
    assert len(session.document["scenes"][0]["groups"]) == 2
    assert all(
        partial[0] not in item["layerIds"] for item in session.document["scenes"][0]["groups"]
    )
    session.remove_layer(members[0])
    assert session.document["scenes"][0]["groups"][0]["layerIds"] == members[1:]
    session.remove_layers([members[1]])
    assert session.document["scenes"][0]["groups"][0]["layerIds"] == members[2:]
    session.remove_layers([members[2]])
    assert [item["id"] for item in session.document["scenes"][0]["groups"]] == [second["id"]]
    session.copy(copied)
    other = session.add_scene("Cópia")
    inserted = session.paste()
    file = tmp_path / "scene.json"
    sa.save(file, session.document)
    scene = next(scene for scene in sa.load(file)["scenes"] if scene["id"] == other)
    assert scene["groups"][0]["layerIds"] == inserted
    assert scene["groups"][0]["name"] == "Painel"


def test_group_validation_rejects_foreign_or_repeated_members() -> None:
    session = sa.SceneAuthoringSession()
    ids = [session.add_text(str(i), i / 10, 0.2) for i in range(4)]
    session.group_layers(ids[:2], "Primeiro")
    session.group_layers(ids[2:], "Segundo")
    for invalid in ([ids[0], ids[3]], [ids[2], ids[2]], [ids[3], "foreign"]):
        document = session.document
        document["scenes"][0]["groups"][1]["layerIds"] = invalid
        with pytest.raises(sa.SceneAuthoringError, match="camadas distintas"):
            sa.validate_document(document)
    with pytest.raises(sa.SceneAuthoringError, match="pertencer"):
        session.group_layers([ids[0], "foreign"], "Inexistente")


def test_nested_groups_preserve_stack_until_reorder_and_move_as_one_block() -> None:
    session = sa.SceneAuthoringSession()
    a, b, c, d, e = [session.add_text(name, 0.1, 0.2) for name in "abcde"]
    outer = session.group_layers([a, c], "Acima")
    inner = session.group_layers([b, d], "Dentro")
    before = sa.compile_scene(session.document, "scene-1", str)
    session.move_tree_node("group", inner, "inside", "group", outer)
    assert sa.compile_scene(session.document, "scene-1", str) == before
    assert session.layer_tree()["members"][outer] == [a, b, c, d]
    assert session.layer_tree()["selectedGroupId"] == inner
    assert session.select_group(inner) == [b, d]
    assert session.select_group(outer) == [a, b, c, d]
    nested = session.document
    with pytest.raises(sa.SceneAuthoringError, match="descendente"):
        session.move_tree_node("group", outer, "inside", "group", inner)
    with pytest.raises(sa.SceneAuthoringError, match="descendente"):
        session.move_tree_node("group", outer, "after", "layer", d)
    assert session.document == nested
    session.move_tree_node("group", inner, "before", "layer", e)
    assert [layer["id"] for layer in session.layers()] == [a, c, e, b, d]
    assert all("parentId" not in group for group in session.document["scenes"][0]["groups"])
    session.undo()
    assert session.document == nested
    session.move_tree_node("layer", b, "out")
    assert session.layer_tree()["members"][inner] == [d]
    assert [layer["id"] for layer in session.layers()] == [a, b, c, d, e]
    session.undo()
    session.ungroup(outer)
    assert session.document["scenes"][0]["groups"] == [
        {"id": inner, "name": "Dentro", "layerIds": [b, d]}
    ]


def test_group_children_reopen_copy_and_reject_cyclic_files() -> None:
    session = sa.SceneAuthoringSession()
    ids = [session.add_text(str(n), 0.1, 0.2) for n in range(3)]
    outer = session.group_layers(ids, "Pai")
    inner = session.group_layers(ids[:2], "Filho")
    saved = session.document
    reopened = sa.SceneAuthoringSession(sa.parse(sa.serialize(saved)))
    rows = {row["id"]: row for row in reopened.layer_tree()["rows"]}
    assert rows[inner]["parentId"] == outer
    assert rows[ids[0]]["depth"] == 2
    assert rows[ids[2]]["depth"] == 1
    reopened.copy(reopened.select_group(outer))
    clone_scene = reopened.add_scene("Cópia")
    remapped = reopened.paste()
    clone = next(scene for scene in reopened.document["scenes"] if scene["id"] == clone_scene)
    first, second = clone["groups"]
    assert second["parentId"] == first["id"]
    assert second["layerIds"] == remapped[:2]
    assert first["layerIds"] == remapped[2:]
    assert {first["id"], second["id"]}.isdisjoint({outer, inner})
    broken = session.document
    broken["scenes"][0]["groups"][0]["parentId"] = inner
    with pytest.raises(sa.SceneAuthoringError, match="ciclos"):
        sa.validate_document(broken)
    broken["scenes"][0]["groups"][0]["parentId"] = "group-absent"
    with pytest.raises(sa.SceneAuthoringError, match="pai não existe"):
        sa.validate_document(broken)


def test_group_affine_resize_and_rotation_preserve_nested_members_and_other_aspects() -> None:
    session = sa.SceneAuthoringSession()
    ids = [session.add_text(str(n), 0.12 + n * 0.13, 0.25 + n * 0.05) for n in range(4)]
    outer = session.group_layers(ids[:3], "Pai")
    inner = session.group_layers(ids[:2], "Filho")
    before = session.document
    base_layers = session.layers()
    old = session.group_bounds(outer, "21:9")
    target = {"x": old["x"] + 0.1, "y": old["y"] - 0.02, "w": old["w"] * 0.6, "h": old["h"] * 1.5}
    session.set_group_geometry(outer, "21:9", target)
    assert session.group_bounds(outer, "21:9") == pytest.approx(target)
    assert [sa.effective_geometry(layer, "16:9") for layer in session.layers()] == [
        sa.effective_geometry(layer, "16:9") for layer in base_layers
    ]
    assert sa.effective_transform(session.layer(ids[0]), "21:9") == pytest.approx((0.6, 0, 0, 1.5))
    assert session.layer(ids[3]) == base_layers[3]
    scaled = session.document
    subgroup = session.group_bounds(inner, "21:9")
    session.rotate_group(inner, "21:9", 90)
    rotated = session.group_bounds(inner, "21:9")
    ratio = sa.ASPECTS["21:9"]
    assert (rotated["w"], rotated["h"]) == pytest.approx(
        (subgroup["h"] / ratio, subgroup["w"] * ratio)
    )
    for axis, size in (("x", "w"), ("y", "h")):
        assert rotated[axis] + rotated[size] / 2 == pytest.approx(
            subgroup[axis] + subgroup[size] / 2
        )
    assert sa.effective_transform(session.layer(ids[0]), "21:9") == pytest.approx((0, -1.5, 0.6, 0))
    assert session.layer(ids[2]) == scaled["scenes"][0]["layers"][2]
    assert session.layer_tree()["members"][outer] == ids[:3]

    current = session.group_bounds(inner, "21:9")
    session.set_group_geometry(inner, "21:9", {"w": current["w"] * 0.75, "h": current["h"] * 1.1})
    assert sa.effective_transform(session.layer(ids[0]), "21:9") == pytest.approx(
        (0, -1.125, 0.66, 0)
    )
    transformed = session.document
    reopened = sa.SceneAuthoringSession(sa.parse(sa.serialize(transformed)))
    element = sa.compile_scene(reopened.document, "scene-1", str)["scene"]["views"][0]["elements"][
        0
    ]
    assert element["variants"]["21:9"]["transform"] == pytest.approx([0, -1.125, 0.66, 0])
    reopened.set_geometry(ids[0], x=0.25, aspect="21:9")
    assert sa.effective_transform(reopened.layer(ids[0]), "21:9") == pytest.approx(
        (0, -1.125, 0.66, 0)
    )
    session.undo()
    session.undo()
    assert session.document == scaled
    session.undo()
    assert session.document == before


def test_locked_descendant_and_invalid_group_transform_preserve_the_document() -> None:
    session = sa.SceneAuthoringSession()
    ids = [session.add_text(str(n), 0.12 + n * 0.13, 0.25) for n in range(3)]
    outer = session.group_layers(ids, "Pai")
    session.group_layers(ids[:2], "Filho")
    session.set_flag(ids[1], "locked", True)
    before = session.document
    with pytest.raises(sa.SceneAuthoringError, match="bloqueada"):
        session.rotate_group(outer, "16:9", 30)
    with pytest.raises(sa.SceneAuthoringError, match="tamanho do grupo"):
        session.set_group_geometry(outer, "16:9", {"w": 0})
    with pytest.raises(sa.SceneAuthoringError, match="valores finitos"):
        session.set_group_geometry(outer, "16:9", {"x": float("inf")})
    with pytest.raises(sa.SceneAuthoringError, match="valor finito"):
        session.rotate_group(outer, "16:9", float("inf"))
    assert session.document == before
    before["scenes"][0]["layers"][0]["transform"] = [1, 0, 0, 0]
    with pytest.raises(sa.SceneAuthoringError, match="limite de escala"):
        sa.validate_document(before)


def test_manual_aspect_stays_intact_and_new_variant_inherits_transform() -> None:
    session = sa.SceneAuthoringSession()
    first = session.add_text("Variante própria", 0.1, 0.2)
    second = session.add_text("Herdada", 0.6, 0.2)
    group = session.group_layers([first, second], "Informações")
    own = session.set_geometry(first, x=0.24, aspect="21:9")["variants"]["21:9"]
    session.rotate_group(group, "16:9", 90)
    assert session.layer(first)["variants"]["21:9"] == own
    assert sa.effective_transform(session.layer(first), "21:9") == sa.IDENTITY_TRANSFORM
    inherited = sa.effective_transform(session.layer(second), "21:9")
    assert inherited == pytest.approx((0, -1, 1, 0))
    session.move([second], 0.025, 0, aspect="21:9", snap=False)
    assert session.layer(second)["variants"]["21:9"]["transform"] == pytest.approx(inherited)


def test_rotated_group_snaps_by_its_painted_bounds() -> None:
    session = sa.SceneAuthoringSession()
    ids = [session.add_text(str(i), 0.2 + i * 0.15, 0.21) for i in range(2)]
    group = session.group_layers(ids, "Rótulos")
    session.rotate_group(group, "16:9", 90)
    bounds = session.group_bounds(group, "16:9")
    moved = session.move(ids, 0.004 - bounds["x"], 0)
    assert moved.x == 0
    assert {"axis": "vertical", "at": 0} in moved.guides
    assert session.group_bounds(group, "16:9")["x"] == pytest.approx(0, abs=1e-12)


def test_layer_opacity_round_trips_and_compiles_without_hiding_the_layer() -> None:
    session = sa.SceneAuthoringSession()
    layer = session.add_text("Opacidade", 0.1, 0.2)
    baseline = session.document
    session.set_opacity(layer, 0.0)
    saved = sa.parse(sa.serialize(session.document))
    element = sa.compile_scene(saved, "scene-1", str)["scene"]["views"][0]["elements"][0]
    assert element["appearance"]["opacity"] == 0
    assert element["appearance"]["visible"] is True
    assert saved["schemaVersion"] == sa.EFFECTS_SCHEMA_VERSION
    for invalid in (-0.1, 1.1, float("inf"), True):
        with pytest.raises(sa.SceneAuthoringError):
            session.set_opacity(layer, invalid)
    assert session.document == saved
    session.undo()
    assert session.document == baseline


def test_carousel_cover_position_requires_a_cover_binding() -> None:
    assert sa.validate_content({"field": "coverUrl", "coverOffset": 0}, "image") == {
        "field": "coverUrl",
        "coverOffset": 0,
    }
    for invalid in (True, 1.5, "1", 5, -5):
        with pytest.raises(sa.SceneAuthoringError, match="carrossel"):
            sa.validate_content({"field": "coverUrl", "coverOffset": invalid}, "image")
    with pytest.raises(sa.SceneAuthoringError, match="carrossel"):
        sa.validate_content({"field": "screenshotUrl", "coverOffset": 1}, "image")


def test_library_video_keeps_a_binding_instead_of_a_project_master() -> None:
    session = sa.SceneAuthoringSession()
    layer_id = session.add_library_video()
    layer = session.layer(layer_id)
    assert layer["content"] == {"field": "videoUrl"}
    assert layer["playback"]["volume"] == 0
    assert session.document["masters"] == []
    session.duplicate([layer_id])
    saved = sa.parse(sa.serialize(session.document))
    compiled = sa.compile_scene(saved, "scene-1", str)["scene"]["views"][0]["elements"]
    assert len(compiled) == 2
    for element in compiled:
        assert "source" not in element
        assert element["binding"] == {"source": "item", "field": "videoUrl", "valueType": "string"}
    with pytest.raises(sa.SceneAuthoringError, match="mestre"):
        session.set_content(layer_id, {})
    assert session.document == saved


def test_aligning_a_group_to_the_scene_uses_the_visible_envelope() -> None:
    session = sa.SceneAuthoringSession()
    ids = [session.add_text(str(i), 0.1 + 0.14 * i, 0.23 + 0.08 * i) for i in range(3)]
    parent = session.group_layers(ids, "Cabeçalho")
    child = session.group_layers(ids[:2], "Identificação")
    session.rotate_group(child, "21:9", 30)
    session.set_anchor(ids[2], "top")
    session.select_group(parent)
    aspect = "21:9"
    before = session.document
    old = session.group_bounds(parent, aspect)
    current = [sa.effective_geometry(session.layer(layer_id), aspect) for layer_id in ids]
    session.align(ids, "hcenter", aspect, keep_groups=True)
    centered = session.group_bounds(parent, aspect)
    assert centered["x"] + centered["w"] / 2 == pytest.approx(0.5)
    assert centered["w"] == pytest.approx(old["w"])
    for layer_id, original, old_layer in zip(
        ids, current, before["scenes"][0]["layers"], strict=True
    ):
        layer = session.layer(layer_id)
        assert sa.effective_geometry(layer, aspect) == pytest.approx(
            {
                **original,
                "x": original["x"] + centered["x"] - old["x"],
            }
        )
        assert sa.effective_transform(layer, aspect) == sa.effective_transform(old_layer, aspect)
        assert sa.effective_geometry(layer, "16:9") == sa.effective_geometry(old_layer, "16:9")
    assert session.layer_tree()["compositionCount"] == 1
    session.undo()
    assert session.document == before
    session.align(ids, "left", aspect, keep_groups=False)
    for layer_id in ids:
        layer = session.layer(layer_id)
        rect = sa.effective_geometry(layer, aspect)
        a, b, _, _ = sa.effective_transform(layer, aspect)
        half_width = (abs(a) * rect["w"] + abs(b) * rect["h"] * 9 / 21) / 2
        assert rect["x"] + rect["w"] / 2 - half_width == pytest.approx(old["x"])


def test_mixed_distribution_counts_a_complete_subtree_once() -> None:
    session = sa.SceneAuthoringSession()
    layers = [
        session.add_text(str(i), x, 0.3) for i, x in enumerate((0.05, 0.28, 0.37, 0.50, 0.82))
    ]
    for layer_id in layers:
        session.set_geometry(layer_id, w=0.07, h=0.06)
    left, first, second, excluded, right = layers
    session.group_layers([first, second, excluded], "Cabeçalho")
    child = session.group_layers([first, second], "Identificação")
    session.rotate_group(child, "21:9", 25)
    session.select_group(child)
    session.select(left, extend=True)
    session.select(right, extend=True)
    ids = session.selection
    assert session.layer_tree()["compositionCount"] == 3
    assert session.layer_tree()["compositionGroupIds"] == [child]
    before = session.document
    old = session.group_bounds(child, "21:9")
    session.distribute(ids, "x", "21:9", keep_groups=True)
    spaced = session.group_bounds(child, "21:9")
    assert spaced["x"] - 0.12 == pytest.approx(0.82 - (spaced["x"] + spaced["w"]))
    assert spaced["w"] == pytest.approx(old["w"])
    assert session.layer(excluded) == before["scenes"][0]["layers"][3]
    assert "variants" not in session.layer(left)
    assert "variants" not in session.layer(right)
    session.undo()
    assert session.document == before
    session.set_flag(second, "locked", True)
    locked = session.document
    with pytest.raises(sa.SceneAuthoringError, match="bloqueadas"):
        session.align(ids, "top", "21:9", keep_groups=True)
    with pytest.raises(sa.SceneAuthoringError, match="bloqueadas"):
        session.distribute(ids, "x", "21:9", keep_groups=True)
    assert session.document == locked


def test_save_stage_bindings_describe_selected_checkpoint_without_private_paths() -> None:
    studio, master, _ = _session()
    label = studio.add_text("Nenhuma gravação", 0.1, 0.1)
    image = studio.drop_master(master, 0.3, 0.4)
    studio.set_content(label, {"field": "saveNote", "action": "checkpoint-resume"})
    studio.set_content(image, {"field": "saveThumbnail"})
    saved = sa.parse(sa.serialize(studio.document))
    elements = sa.compile_scene(saved, "scene-1", str)["scene"]["views"][0]["elements"]
    assert elements[0]["binding"] == {"source": "save", "field": "saveNote", "valueType": "string"}
    assert elements[0]["sceneAction"] == "checkpoint-resume"
    assert elements[1]["contextualImage"] == {
        "source": "save",
        "field": "saveThumbnail",
        "valueType": "string",
    }


def test_duplicate_save_bindings_survive_round_trip_as_independent_layers() -> None:
    studio = sa.SceneAuthoringSession()
    first = studio.add_text("Checkpoint", 0.1, 0.1)
    studio.set_content(first, {"field": "saveSlot", "action": "checkpoint-resume"})
    second = studio.duplicate([first])[0]
    studio.set_geometry(second, x=0.6, y=0.4)
    saved = sa.parse(sa.serialize(studio.document))
    elements = sa.compile_scene(saved, "scene-1", str)["scene"]["views"][0]["elements"]
    assert len(elements) == 2
    assert elements[0]["id"] != elements[1]["id"]
    assert elements[0]["layout"] != elements[1]["layout"]
    assert (
        elements[0]["binding"]
        == elements[1]["binding"]
        == {"source": "save", "field": "saveSlot", "valueType": "string"}
    )
    assert elements[0]["sceneAction"] == elements[1]["sceneAction"] == "checkpoint-resume"
