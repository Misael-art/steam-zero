# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

import pytest
from jsonschema import ValidationError

from steamzero.adapters.journey_studio import MAX_PREVIEW_ROWS, JourneyStudioService
from steamzero.domain.experience_journey import (
    JourneyDocument,
    JourneyStore,
    JourneyValidationError,
)


def _menu(menu_id: str, name: str, read_model_id: str) -> dict[str, object]:
    return {
        "id": menu_id,
        "name": name,
        "source": {"readModelId": read_model_id},
        "filters": [],
        "sort": [],
        "groupBy": [],
    }


def _connection(
    connection_id: str,
    source: str,
    event: str,
    action: str,
    target: dict[str, str],
) -> dict[str, object]:
    return {
        "id": connection_id,
        "from": {"kind": "menu", "id": source},
        "event": event,
        "when": "user-input",
        "action": action,
        "to": target,
        "label": connection_id.replace("-", " ").title(),
    }


def test_scene_preview_links_use_unique_saved_journey_and_typed_platform_target(
    tmp_path: Path,
) -> None:
    root = tmp_path / "journeys"
    service = JourneyStudioService(root)
    store = JourneyStore(root)
    project = "org.test.menus"
    refs = {
        key: {"mode": "authored-scene", "projectId": project, "sceneId": key}
        for key in ("categories", "games")
    }
    data = {
        "id": "org.test.aeon",
        "name": "Categorias",
        "schemaVersion": 3,
        "kind": "steamzero-experience-journey-v3",
        "entryMenuId": "categories",
        "menus": [
            {
                **_menu("categories", "Categorias", "library.platforms"),
                "appearance": refs["categories"],
            },
            {**_menu("games", "Jogos", "library.games"), "appearance": refs["games"]},
        ],
        "connections": [
            {
                **_connection(
                    "choose-platform",
                    "categories",
                    "select",
                    "navigate",
                    {"kind": "menu", "id": "games"},
                ),
                "bindings": [{"sourceFieldId": "id", "targetFieldId": "platformId"}],
            }
        ],
        "organization": [],
        "sessionStages": [],
    }
    store.save(JourneyDocument.parse(data))
    (root / "org.test.invalid.journey.json").write_text('{"schemaVersion":3}', encoding="utf-8")
    links = service.scene_preview_links(project, "categories")
    assert links["platform"] == {"projectId": project, "sceneId": "games"}
    assert links["collections"]["Categorias"]["sceneId"] == "categories"
    assert service.scene_preview_links("org.test.other", "categories") == {}
    store.save(JourneyDocument.parse({**data, "id": "org.test.duplicate"}))
    assert service.scene_preview_links(project, "categories") == {}


def test_authoring_transactions_history_save_reopen_and_preview(tmp_path: Path) -> None:
    service = JourneyStudioService(tmp_path / "journeys")
    created = service.create(name="Rota retro", journey_id="org.steamzero.retro")
    session_id = created["sessionId"]
    generation = created["generation"]

    platforms = service.transact(
        session_id,
        "add-menu",
        {"menu": _menu("platforms", "Plataformas", "library.platforms")},
        expected_generation=generation,
    )
    assert platforms["dirty"] is True
    generation = platforms["generation"]
    games = service.transact(
        session_id,
        "add-menu",
        {"menu": _menu("games", "Jogos", "library.games")},
        expected_generation=generation,
    )
    generation = games["generation"]
    service.transact(
        session_id,
        "set-entry-menu",
        {"menuId": "platforms"},
        expected_generation=generation,
    )
    service.transact(
        session_id,
        "add-connection",
        {
            "connection": {
                **_connection(
                    "platforms-games",
                    "platforms",
                    "select",
                    "navigate",
                    {"kind": "menu", "id": "games"},
                ),
                "bindings": [{"sourceFieldId": "id", "targetFieldId": "platformId"}],
            }
        },
    )
    service.transact(
        session_id,
        "add-connection",
        {"connection": _connection("games-back", "games", "back", "back", {"kind": "history"})},
    )
    service.transact(
        session_id,
        "set-group-by",
        {"menuId": "games", "values": ["genre"]},
    )
    service.transact(
        session_id,
        "set-sort",
        {
            "menuId": "games",
            "values": [{"fieldId": "year", "direction": "descending"}],
        },
    )

    edited = service.snapshot(session_id)
    assert edited["history"]["canUndo"] is True
    before_undo_generation = edited["generation"]
    undone = service.undo(session_id)
    assert undone["generation"] > before_undo_generation
    assert undone["document"]["menus"][2]["sort"] == []
    redone = service.redo(session_id)
    assert redone["document"]["menus"][2]["sort"][0]["fieldId"] == "year"

    saved = service.save(session_id)
    assert saved["snapshot"]["dirty"] is False
    reopened = service.load("org.steamzero.retro")
    assert reopened["dirty"] is False
    assert reopened["document"] == saved["snapshot"]["document"]

    preview = service.preview_menu(
        reopened["sessionId"],
        "games",
        rows=[
            {"id": "rpg-94", "platformId": "snes", "genre": "RPG", "year": 1994},
            {"id": "rpg-92", "platformId": "snes", "genre": "RPG", "year": 1992},
            {"id": "nes-rpg", "platformId": "nes", "genre": "RPG", "year": 1988},
        ],
        published_fields={
            "id": "string",
            "platformId": "string",
            "genre": "string",
            "year": "integer",
        },
        published_read_models={
            "library.platforms": {"id": "string", "name": "string"},
            "library.games": {
                "id": "string",
                "platformId": "string",
                "genre": "string",
                "year": "integer",
            },
        },
        context_filters={"platformId": "snes"},
    )
    assert preview["resultState"] == "results"
    assert [row["id"] for row in preview["rows"]] == ["rpg-94", "rpg-92"]
    assert preview["groups"][0]["count"] == 2
    with pytest.raises(JourneyValidationError):
        service.preview_menu(
            reopened["sessionId"],
            "games",
            rows=[],
            published_fields={"year": "integer"},
            published_read_models={"library.games": {"year": "integer"}},
        )


def test_launcher_activation_requires_the_exact_saved_document_and_public_fields(
    tmp_path: Path,
) -> None:
    service = JourneyStudioService(tmp_path / "journeys")
    created = service.create(name="Jornada de teste", journey_id="org.steamzero.launcher")
    session_id = str(created["sessionId"])
    fields = {
        "library.games": {
            "id": "string",
            "gameId": "string",
            "title": "string",
            "name": "string",
            "platformId": "string",
        }
    }

    with pytest.raises(ValueError, match="salve"):
        service.activate(
            session_id,
            expected_generation=int(created["generation"]),
            published_read_models=fields,
        )

    service.transact(
        session_id,
        "set-filters",
        {
            "menuId": "home",
            "values": [{"fieldId": "year", "operator": "equals", "value": 1992}],
        },
        expected_generation=int(created["generation"]),
    )
    saved = service.save(session_id)
    snapshot = saved["snapshot"]
    with pytest.raises((ValueError, JourneyValidationError)):
        service.activate(
            session_id,
            expected_generation=int(snapshot["generation"]),
            published_read_models=fields,
        )

    result = service.activate(
        session_id,
        expected_generation=int(snapshot["generation"]),
        published_read_models={"library.games": {**fields["library.games"], "year": "integer"}},
    )
    assert result["status"] == "activated"
    assert result["journeyId"] == "org.steamzero.launcher"
    assert result["previousJourneyId"] is None
    assert service.active_id() == "org.steamzero.launcher"
    assert service.active_selection() == ("org.steamzero.launcher", False)

    published = {"library.games": {**fields["library.games"], "year": "integer"}}
    for startup, expected in [(True, True), (None, True), (False, False)]:
        result = service.activate(
            session_id,
            expected_generation=int(snapshot["generation"]),
            published_read_models=published,
            launch_on_start=startup,
        )
        assert result["launchOnStart"] is expected
        assert service.active_selection() == ("org.steamzero.launcher", expected)


def test_launcher_activation_rejects_a_dirty_saved_session(tmp_path: Path) -> None:
    service = JourneyStudioService(tmp_path / "journeys")
    created = service.create(journey_id="org.steamzero.dirty")
    session_id = str(created["sessionId"])
    service.save(session_id)
    edited = service.transact(
        session_id,
        "rename-menu",
        {"menuId": "home", "name": "Alterado depois de salvar"},
        expected_generation=int(created["generation"]),
    )
    with pytest.raises(ValueError, match="salve"):
        service.activate(
            session_id,
            expected_generation=int(edited["generation"]),
            published_read_models={"library.games": {"id": "string"}},
        )


def test_session_menu_survives_appearance_reset_save_and_reopen(tmp_path: Path) -> None:
    studio = JourneyStudioService(tmp_path / "journeys")
    created = studio.create(journey_id="org.test.session-menu")
    layout = {
        "layout": "list",
        "actions": ["open-hd-pack", "exit", "saveState"],
        "useSceneControls": True,
    }
    session_id = created["sessionId"]
    studio.transact(session_id, "set-session-menu", {"sessionMenu": layout})
    studio.transact(session_id, "set-stage-appearance", {"stageId": "osd", "appearance": None})
    studio.save(session_id)
    loaded = studio.load("org.test.session-menu")
    assert loaded["document"]["sessionStages"] == [{"stageId": "osd", "sessionMenu": layout}]


def test_schema_rejection_is_atomic_and_stale_edits_are_refused(tmp_path: Path) -> None:
    service = JourneyStudioService(tmp_path / "journeys")
    opened = service.create(journey_id="org.steamzero.atomic")
    session_id = opened["sessionId"]
    generation = opened["generation"]

    with pytest.raises(ValidationError):
        service.transact(
            session_id,
            "set-filters",
            {
                "menuId": "home",
                "values": [{"fieldId": "year", "operator": "oneOf"}],
            },
        )
    unchanged = service.snapshot(session_id)
    assert unchanged["generation"] == generation
    assert unchanged["document"]["menus"][0]["filters"] == []

    with pytest.raises(ValueError, match="rascunho mudou"):
        service.transact(
            session_id,
            "rename-journey",
            {"name": "Nome antigo"},
            expected_generation=generation - 1,
        )


def test_save_blocks_graph_errors_and_import_shows_document_only_dependencies(
    tmp_path: Path,
) -> None:
    service = JourneyStudioService(tmp_path / "journeys")
    opened = service.create(name="Dependente", journey_id="org.steamzero.dependent")
    session_id = opened["sessionId"]
    service.transact(
        session_id,
        "set-menu-appearance",
        {
            "menuId": "home",
            "appearance": {"mode": "custom", "themeId": "org.steamzero.nebula"},
        },
    )
    service.transact(
        session_id,
        "add-connection",
        {
            "connection": _connection(
                "dangling-route",
                "home",
                "select",
                "navigate",
                {"kind": "menu", "id": "missing"},
            )
        },
    )
    with pytest.raises(JourneyValidationError):
        service.save(session_id)
    assert not (tmp_path / "journeys" / "org.steamzero.dependent.journey.json").exists()

    service.transact(session_id, "remove-connection", {"connectionId": "dangling-route"})
    service.save(session_id)
    bundle = JourneyStore(tmp_path / "journeys").export_copy(
        JourneyDocument.parse(
            (tmp_path / "journeys" / "org.steamzero.dependent.journey.json").read_bytes()
        )
    )
    imported = service.import_copy(bundle, copy_name="Cópia")
    assert imported["document"]["name"] == "Cópia"
    assert imported["packageContents"] == ["experience.json"]
    assert imported["dependencies"] == [
        {
            "themeId": "org.steamzero.nebula",
            "version": None,
            "state": "version-not-declared",
        }
    ]
    assert imported["dirty"] is True


def test_removing_referenced_menu_requires_explicit_reconnection(tmp_path: Path) -> None:
    service = JourneyStudioService(tmp_path / "journeys")
    opened = service.create(journey_id="org.steamzero.reconnect")
    session_id = opened["sessionId"]
    generation = opened["generation"]
    platforms = service.transact(
        session_id,
        "add-menu",
        {"menu": _menu("platforms", "Plataformas", "library.platforms")},
        expected_generation=generation,
    )
    generation = platforms["generation"]
    games = service.transact(
        session_id,
        "add-menu",
        {"menu": _menu("games", "Jogos", "library.games")},
        expected_generation=generation,
    )
    generation = games["generation"]
    replacement = service.transact(
        session_id,
        "add-menu",
        {"menu": _menu("games-next", "Jogos filtrados", "library.games")},
        expected_generation=generation,
    )
    generation = replacement["generation"]
    route = _connection(
        "platforms-to-games",
        "platforms",
        "select",
        "navigate",
        {"kind": "menu", "id": "games"},
    )
    service.transact(
        session_id,
        "add-connection",
        {"connection": route},
        expected_generation=generation,
    )

    with pytest.raises(ValueError, match="destino de substituição"):
        service.transact(session_id, "remove-menu", {"menuId": "games"})
    unchanged = service.snapshot(session_id)
    assert any(menu["id"] == "games" for menu in unchanged["document"]["menus"])
    assert unchanged["document"]["connections"][0]["to"]["id"] == "games"

    removed = service.transact(
        session_id,
        "remove-menu",
        {"menuId": "games", "replacementMenuId": "games-next"},
    )
    assert [menu["id"] for menu in removed["document"]["menus"]] == [
        "home",
        "platforms",
        "games-next",
    ]
    assert removed["document"]["connections"][0]["to"] == {
        "kind": "menu",
        "id": "games-next",
    }


def test_theme_consumers_keep_redo_dependencies_without_mutating_the_session(
    tmp_path: Path,
) -> None:
    service = JourneyStudioService(tmp_path / "journeys")
    session = str(service.create(name="Open consumer")["sessionId"])
    service.transact(
        session,
        "set-menu-appearance",
        {"menuId": "home", "appearance": {"mode": "custom", "themeId": "org.example.used"}},
    )
    service.undo(session)
    before = service.snapshot(session)
    assert service.theme_consumers("org.example.used")
    assert service.theme_consumers("org.example.unused") == []
    assert service.snapshot(session) == before
    service.redo(session)
    assert (
        service.snapshot(session)["document"]["menus"][0]["appearance"]["themeId"]
        == "org.example.used"
    )
    service.close(session)
    assert service.theme_consumers("org.example.used") == []


@pytest.mark.parametrize("budget", ["files", "bytes", "snapshots"])
def test_theme_consumer_budgets_refuse_instead_of_returning_a_partial_graph(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, budget: str
) -> None:
    from steamzero.adapters import journey_studio as module
    from steamzero.domain.experience_journey import JourneyBudgetError

    service = JourneyStudioService(tmp_path / "journeys")
    session = str(service.create(name="Bounded consumer")["sessionId"])
    service.transact(
        session,
        "set-menu-appearance",
        {"menuId": "home", "appearance": {"mode": "custom", "themeId": "org.example.used"}},
    )
    service.save(session)
    before = service.snapshot(session)
    stored = {p: p.read_bytes() for p in (tmp_path / "journeys").glob("*.journey.json")}
    setting = {
        "files": "MAX_THEME_CONSUMER_FILES",
        "bytes": "MAX_THEME_CONSUMER_BYTES",
        "snapshots": "MAX_THEME_CONSUMER_SNAPSHOTS",
    }[budget]
    with monkeypatch.context() as patch:
        patch.setattr(module, setting, 0)
        with pytest.raises(JourneyBudgetError, match="nenhuma remoção"):
            service.theme_consumers("org.example.used")
    assert service.snapshot(session) == before
    assert all(p.read_bytes() == data for p, data in stored.items())
    assert service.theme_consumers("org.example.used")


def test_theme_consumer_query_does_not_ignore_or_follow_invalid_saved_documents(
    tmp_path: Path,
) -> None:
    root = tmp_path / "journeys"
    root.mkdir()
    path = root / "org.example.broken.journey.json"
    path.write_bytes(b"not-json")
    service = JourneyStudioService(root)
    with pytest.raises(ValueError):
        service.theme_consumers("org.example.used")
    assert path.read_bytes() == b"not-json"
    path.unlink()
    outside = tmp_path / "owned-outside.json"
    outside.write_bytes(b"owned sentinel")
    path.symlink_to(outside)
    with pytest.raises(ValueError, match="link simbólico"):
        service.theme_consumers("org.example.used")
    assert outside.read_bytes() == b"owned sentinel"


def test_custom_bezel_survives_history_save_reopen_and_journey_copy(tmp_path: Path) -> None:
    service = JourneyStudioService(tmp_path / "journeys")
    created = service.create(name="Jornada com bezel", journey_id="org.steamzero.bezel-journey")
    session_id = str(created["sessionId"])
    resource_id = "asset://bezels/org.test.bezel@1.2.3-" + "c" * 64 + ".png"

    selected = service.transact(
        session_id,
        "set-stage-bezel",
        {"stageId": "bezel", "bezelResource": resource_id},
        expected_generation=created["generation"],
    )
    assert selected["document"]["sessionStages"] == [
        {"stageId": "bezel", "bezelResource": resource_id}
    ]
    stage_theme = service.transact(
        session_id,
        "set-stage-appearance",
        {"stageId": "bezel", "appearance": {"mode": "inherit-aura"}},
        expected_generation=selected["generation"],
    )
    cleared_appearance = service.transact(
        session_id,
        "set-stage-appearance",
        {"stageId": "bezel", "appearance": None},
        expected_generation=stage_theme["generation"],
    )
    assert cleared_appearance["document"]["sessionStages"] == [
        {"stageId": "bezel", "bezelResource": resource_id}
    ]

    undone = service.undo(session_id)
    assert undone["document"]["sessionStages"][0]["appearance"] == {"mode": "inherit-aura"}
    redone = service.redo(session_id)
    assert redone["document"]["sessionStages"] == [
        {"stageId": "bezel", "bezelResource": resource_id}
    ]
    saved = service.save(session_id)
    reopened = service.load("org.steamzero.bezel-journey")
    assert reopened["document"] == saved["snapshot"]["document"]

    copied = service.import_copy(service.export_copy(session_id), copy_name="Cópia com bezel")
    assert copied["document"]["sessionStages"] == [
        {"stageId": "bezel", "bezelResource": resource_id}
    ]
    dependency = next(
        item for item in copied["dependencies"] if item["themeId"] == "org.test.bezel"
    )
    assert dependency == {
        "themeId": "org.test.bezel",
        "version": "1.2.3",
        "state": "version-locked",
    }


def test_grouped_preview_truncation_follows_facets_not_sliced_rows(tmp_path: Path) -> None:
    service = JourneyStudioService(tmp_path / "journeys")
    created = service.create(name="Prévia agrupada", template="complete")
    session_id = str(created["sessionId"])
    published = {
        "id": "string",
        "title": "string",
        "platformId": "string",
        "genre": "string",
        "year": "integer",
    }
    models = {
        "library.games": published,
        "library.platforms": {"id": "string", "name": "string"},
    }
    one_genre = [
        {
            "id": f"emulation:game-{index}",
            "title": f"Game {index}",
            "platformId": "nes-famicom",
            "genre": "Action",
            "year": 1986,
        }
        for index in range(MAX_PREVIEW_ROWS + 6)
    ]
    complete = service.preview_menu(
        session_id,
        "genres",
        rows=one_genre,
        published_fields=published,
        published_read_models=models,
    )
    assert complete["resultCount"] == MAX_PREVIEW_ROWS + 6
    assert len(complete["rows"]) == MAX_PREVIEW_ROWS
    assert complete["groups"] == [{"values": {"genre": "Action"}, "count": MAX_PREVIEW_ROWS + 6}]
    assert complete["groupsTruncated"] is False
    assert complete["truncated"] is False
    assert complete["diagnosticCode"] != "JOURNEY-PREVIEW-TRUNCATED"
    assert "registros" not in complete["diagnosticMessage"]

    many_genres = [
        {
            "id": f"emulation:game-{index}",
            "title": f"Game {index}",
            "platformId": "nes-famicom",
            "genre": f"Genre {index}",
            "year": 1986,
        }
        for index in range(MAX_PREVIEW_ROWS + 6)
    ]
    limited = service.preview_menu(
        session_id,
        "genres",
        rows=many_genres,
        published_fields=published,
        published_read_models=models,
    )
    assert limited["groupsTruncated"] is True
    assert limited["truncated"] is True
    assert limited["diagnosticCode"] == "JOURNEY-PREVIEW-TRUNCATED"
    assert limited["diagnosticMessage"] == (
        f"Prévia limitada a {MAX_PREVIEW_ROWS} de {MAX_PREVIEW_ROWS + 6} facetas."
    )

    flat = service.preview_menu(
        session_id,
        "games",
        rows=one_genre,
        published_fields=published,
        published_read_models=models,
    )
    assert flat["groups"] == [{"values": {}, "count": MAX_PREVIEW_ROWS + 6}]
    assert flat["truncated"] is True
    assert flat["diagnosticMessage"] == (
        f"Prévia limitada a {MAX_PREVIEW_ROWS} de {MAX_PREVIEW_ROWS + 6} registros."
    )
