# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

from steamzero.adapters.journey_public import journey_public_field_types, project_game_row
from steamzero.adapters.launcher_catalog import CatalogGame
from steamzero.core.errors import SteamZeroError
from steamzero.domain.experience_journey import (
    JOURNEY_ROUTE_MODEL,
    JourneyDocument,
    JourneyStore,
    migrate_journey_v2_to_v3,
)
from steamzero.launcher.app import _search_catalog_records
from steamzero.launcher.journey_runtime import JourneyRuntime, _facet_field_ids


def _journey() -> JourneyDocument:
    return JourneyDocument.parse(
        {
            "schemaVersion": 2,
            "kind": "steamzero-experience-journey-v2",
            "id": "org.steamzero.launcher-test",
            "name": "Launcher de teste",
            "entryMenuId": "platforms",
            "organization": [],
            "menus": [
                {
                    "id": "platforms",
                    "name": "Plataformas",
                    "source": {"readModelId": "library.platforms"},
                    "filters": [],
                    "sort": [],
                },
                {
                    "id": "genres",
                    "name": "Gêneros",
                    "source": {"readModelId": "library.games"},
                    "filters": [],
                    "sort": [],
                },
                {
                    "id": "years",
                    "name": "Anos",
                    "source": {"readModelId": "library.games"},
                    "filters": [],
                    "sort": [],
                },
                {
                    "id": "games",
                    "name": "Jogos",
                    "source": {"readModelId": "library.games"},
                    "filters": [],
                    "sort": [],
                },
            ],
            "connections": [
                {
                    "id": "platforms-to-genres",
                    "from": {"kind": "menu", "id": "platforms"},
                    "event": "select",
                    "when": "user-input",
                    "action": "navigate",
                    "to": {"kind": "menu", "id": "genres"},
                    "label": "Abrir gêneros",
                    "bindings": [{"sourceFieldId": "id", "targetFieldId": "platformId"}],
                },
                {
                    "id": "genres-to-games",
                    "from": {"kind": "menu", "id": "genres"},
                    "event": "select",
                    "when": "user-input",
                    "action": "navigate",
                    "to": {"kind": "menu", "id": "games"},
                    "label": "Abrir jogos",
                    "bindings": [{"sourceFieldId": "genre", "targetFieldId": "genre"}],
                },
                {
                    "id": "years-to-games",
                    "from": {"kind": "menu", "id": "years"},
                    "event": "select",
                    "when": "user-input",
                    "action": "navigate",
                    "to": {"kind": "menu", "id": "games"},
                    "label": "Abrir jogos",
                    "bindings": [{"sourceFieldId": "year", "targetFieldId": "year"}],
                },
                {
                    "id": "games-back",
                    "from": {"kind": "menu", "id": "games"},
                    "event": "back",
                    "when": "user-input",
                    "action": "back",
                    "to": {"kind": "history"},
                    "label": "Voltar",
                },
                {
                    "id": "games-play",
                    "from": {"kind": "menu", "id": "games"},
                    "event": "play",
                    "when": "user-input",
                    "action": "launch",
                    "to": {"kind": "stage", "id": "entryFade"},
                    "label": "Jogar",
                },
            ],
            "sessionStages": [],
        }
    )


def _runtime() -> JourneyRuntime:
    fields = journey_public_field_types()
    platform_fields = {
        "id": "string",
        "name": "string",
        "shortName": "string",
        "state": "string",
        "gameCount": "integer",
    }
    games = [
        {
            "id": "emulation:celeste",
            "gameId": "celeste",
            "title": "Celeste",
            "name": "Celeste",
            "source": "emulation",
            "platformId": "nes-famicom",
            "year": 2018,
            "genre": "Platformer",
            "developer": "Maddy Makes Games",
        },
        {
            "id": "emulation:metroid",
            "gameId": "metroid",
            "title": "Metroid",
            "name": "Metroid",
            "source": "emulation",
            "platformId": "nes-famicom",
            "year": 1986,
            "genre": "Action",
            "developer": "Nintendo",
        },
        {
            "id": "emulation:unknown",
            "gameId": "unknown",
            "title": "Sem metadados",
            "name": "Sem metadados",
            "source": "emulation",
            "platformId": "snes",
            "year": None,
            "genre": None,
            "developer": None,
        },
    ]
    return JourneyRuntime(
        _journey(),
        read_models={
            "library.games": games,
            "library.platforms": [
                {
                    "id": "nes-famicom",
                    "name": "NES",
                    "shortName": "NES",
                    "state": "available",
                    "gameCount": 2,
                },
                {
                    "id": "snes",
                    "name": "Super Nintendo",
                    "shortName": "SNES",
                    "state": "available",
                    "gameCount": 1,
                },
            ],
        },
        published_read_models={
            "library.games": fields,
            "library.platforms": platform_fields,
        },
        source_states={"library.games": "available", "library.platforms": "available"},
        launchable_game_ids=("celeste", "metroid", "unknown"),
    )


def _event(
    runtime: JourneyRuntime,
    event: str,
    *,
    record_id: str | None = None,
    connection_id: str | None = None,
) -> dict[str, object]:
    view = runtime.current()
    request: dict[str, object] = {
        "requestId": f"request-{runtime.navigator.generation}-{event}",
        "event": event,
        "menuId": view["menuId"],
        "generation": view["generation"],
        "scrollPosition": 84,
        "focusId": "card:focused",
    }
    if record_id is not None:
        request["recordId"] = record_id
    if connection_id is not None:
        request["connectionId"] = connection_id
    return runtime.handle(request)


def test_route_menu_projects_saved_edges_and_restores_selection() -> None:
    data = _journey().data
    data["menus"][0]["source"] = {"readModelId": JOURNEY_ROUTE_MODEL}
    data["connections"] = [
        edge for edge in data["connections"] if edge["id"] != "platforms-to-genres"
    ]
    data["connections"].extend(
        {
            "id": edge_id,
            "from": {"kind": "menu", "id": "platforms"},
            "to": {"kind": "menu", "id": "games"},
            "event": "route",
            "action": "navigate",
            "when": "user-input",
            "label": label,
        }
        for edge_id, label in (("systems", "Plataformas"), ("categories", "Categorias"))
    )
    runtime = JourneyRuntime(
        JourneyDocument.parse(data),
        read_models={"library.games": []},
        published_read_models={"library.games": journey_public_field_types()},
    )
    home = runtime.current()
    assert [row["title"] for row in home["items"]] == ["Plataformas", "Categorias"]
    assert home["facets"] == []
    mismatch = _event(runtime, "route", record_id="systems", connection_id="categories")
    assert mismatch["diagnosticCode"] == "JOURNEY-ROUTE-SELECTION-MISMATCH"
    assert runtime.current()["generation"] == home["generation"]
    result = _event(runtime, "route", record_id="categories", connection_id="categories")
    assert result["state"] == "navigated"
    assert runtime.current()["menuId"] == "games"
    assert _event(runtime, "back")["state"] == "navigated"
    assert runtime.current()["selectedItemId"] == "categories"


def test_saved_runtime_executes_shared_menu_routes_and_restores_origin_context() -> None:
    runtime = _runtime()
    platforms = runtime.current()
    assert platforms["menuName"] == "Plataformas"
    assert len(platforms["facets"]) >= 2

    selected_platform = _event(runtime, "select", record_id="nes-famicom")
    assert selected_platform["state"] == "navigated"
    assert selected_platform["view"]["menuId"] == "genres"
    assert selected_platform["view"]["filters"]["platformId"] == "nes-famicom"

    selected_genre = _event(runtime, "select", record_id="emulation:celeste")
    assert selected_genre["state"] == "navigated"
    assert selected_genre["connectionId"] == "genres-to-games"
    assert selected_genre["view"]["menuId"] == "games"
    assert selected_genre["view"]["filters"]["genre"] == "Platformer"

    returned = _event(runtime, "back")
    assert returned["state"] == "navigated"
    assert returned["view"]["menuId"] == "genres"
    assert returned["view"]["filters"]["platformId"] == "nes-famicom"
    assert returned["view"]["scrollPosition"] == 84
    assert returned["view"]["focusId"] == "card:focused"

    # A second origin resolves the same games menu without cloning its identity.
    runtime.navigator.navigate("years")
    runtime.navigator.update_context(filters={})
    selected_year = _event(runtime, "select", record_id="emulation:celeste")
    assert selected_year["state"] == "navigated"
    assert selected_year["connectionId"] == "years-to-games"
    assert selected_year["view"]["menuId"] == "games"
    assert len([menu for menu in runtime.document.menus if menu["id"] == "games"]) == 1


def test_facets_use_the_default_set_instead_of_every_public_scalar() -> None:
    runtime = _runtime()
    platforms = runtime.current()
    assert {facet["fieldId"] for facet in platforms["facets"]} == {
        "shortName",
        "state",
        "gameCount",
    }

    genres = _event(runtime, "select", record_id="nes-famicom")["view"]
    shown = {facet["fieldId"] for facet in genres["facets"]}
    fields = journey_public_field_types()
    expected = {
        field_id
        for field_id in (
            "platformId",
            "genre",
            "year",
            "developer",
            "publisher",
            "family",
            "emulatorId",
            "availability",
        )
        if field_id in fields and fields[field_id] in {"string", "integer", "number", "boolean"}
    }
    assert shown == expected
    assert {"description", "size", "container", "rating"}.isdisjoint(shown)

    menu = {
        "groupBy": ["series"],
        "filters": [{"fieldId": "region", "operator": "equals", "value": "jp"}],
    }
    chosen = _facet_field_ids(menu, fields)
    assert "series" in chosen
    assert "region" in chosen
    assert "genre" in chosen
    assert "description" not in chosen


def test_facets_are_typed_unknowns_and_stale_events_cannot_rewrite_the_route() -> None:
    runtime = _runtime()
    before = runtime.current()
    request = {
        "requestId": "facet-platform",
        "event": "facet",
        "menuId": "platforms",
        "generation": before["generation"],
        "fieldId": "gameCount",
        "value": "2",
    }
    rejected = runtime.handle(request)
    assert rejected["state"] == "invalid-filter"

    facet = {
        **request,
        "requestId": "facet-platform-valid",
        "fieldId": "id",
        "value": "nes-famicom",
    }
    assert runtime.handle(facet)["state"] == "invalid-filter"

    moved = _event(runtime, "select", record_id="nes-famicom")
    stale = runtime.handle({**request, "requestId": "old", "generation": before["generation"]})
    assert moved["view"]["menuId"] == "genres"
    assert stale["state"] == "stale-response"
    assert runtime.current()["menuId"] == "genres"

    runtime.navigator.navigate("games")
    games = runtime.current()
    changed = runtime.handle(
        {
            "requestId": "facet-year",
            "event": "facet",
            "menuId": "games",
            "generation": games["generation"],
            "fieldId": "year",
            "value": 2018,
        }
    )
    assert changed["state"] == "filtered"
    assert [row["gameId"] for row in changed["view"]["items"]] == ["celeste"]


def test_filter_values_use_public_projection_and_never_publish_local_paths() -> None:
    row = project_game_row(
        {
            "id": "celeste",
            "title": "Celeste",
            "platformId": "nes-famicom",
            "releaseDate": "2018-09-06",
            "genres": ["Platformer"],
            "developer": "Maddy Makes Games",
            "path": "/home/operator/private.rom",
            "saves": [{"path": "/home/operator/save.srm"}],
        },
        source="emulation",
    )
    assert row is not None
    assert row["platformId"] == "nes-famicom"
    assert row["year"] == 2018
    assert row["genre"] == "Platformer"
    assert row["developer"] == "Maddy Makes Games"
    assert "path" not in row
    assert "saves" not in row


def test_projected_platform_id_keeps_catalog_id_when_system_id_differs() -> None:
    catalog_id = project_game_row(
        {
            "id": "synthetic-catalog",
            "title": "Synthetic",
            "platformId": "nes-famicom",
            "platform": "nes-famicom",
            "systemId": "famicom",
            "platformName": "NES / Famicom",
        },
        source="emulation",
    )
    assert catalog_id is not None
    assert catalog_id["platformId"] == "nes-famicom"
    assert catalog_id["systemId"] == "famicom"
    assert catalog_id["platformName"] == "NES / Famicom"

    platform_field = project_game_row(
        {
            "id": "synthetic-platform",
            "title": "Synthetic",
            "platform": "nes-famicom",
            "systemId": "nes",
        },
        source="emulation",
    )
    assert platform_field is not None
    assert platform_field["platformId"] == "nes-famicom"
    assert platform_field["systemId"] == "nes"

    core_only = project_game_row(
        {
            "id": "synthetic-core",
            "title": "Synthetic",
            "systemId": "famicom",
        },
        source="emulation",
    )
    assert core_only is not None
    assert core_only["platformId"] == "famicom"
    assert core_only["systemId"] == "famicom"

    blank_platform_id = project_game_row(
        {
            "id": "synthetic-blank",
            "title": "Synthetic",
            "platformId": "",
            "platform": "master-system",
            "systemId": "sms",
        },
        source="emulation",
    )
    assert blank_platform_id is not None
    assert blank_platform_id["platformId"] == "master-system"
    assert blank_platform_id["systemId"] == "sms"


def test_catalog_platform_survives_projection_after_search_join() -> None:
    records = _search_catalog_records(
        (
            CatalogGame(
                id="synthetic-nes",
                title="Synthetic",
                platform="nes-famicom",
                platform_label="NES / Famicom",
            ),
        ),
        ({"id": "synthetic-nes", "systemId": "famicom", "system": "famicom"},),
    )
    row = project_game_row(dict(records[0]), source="emulation")
    assert row is not None
    assert row["platformId"] == "nes-famicom"
    assert row["systemId"] == "famicom"
    assert row["platformName"] == "NES / Famicom"


def test_active_pointer_reopens_the_same_persisted_journey(tmp_path: Path) -> None:
    store = JourneyStore(tmp_path / "journeys")
    document = _journey()
    store.root.mkdir()
    store.save(document)
    assert store.active_id() is None
    assert store.set_active(document) is None
    assert store.active_id() == document.id
    assert store.load(store.active_id() or "").serialize() == document.serialize()


def test_runtime_projects_raw_rows_before_they_can_reach_launcher_or_cinema() -> None:
    fields = journey_public_field_types()
    fields.update(
        {
            "rom_path": "string",
            "privatePath": "string",
            "authToken": "string",
            "launchArguments": "string[]",
        }
    )
    runtime = JourneyRuntime(
        _journey(),
        read_models={
            "library.games": [
                {
                    "id": "emulation:celeste",
                    "gameId": "celeste",
                    "title": "Celeste",
                    "name": "Celeste",
                    "source": "emulation",
                    "platformId": "nes-famicom",
                    "year": 2018,
                    "genre": "Platformer",
                    "rom_path": "/home/operator/roms/celeste.rom",
                    "privatePath": "/home/operator/private",
                    "authToken": "never-publish",
                    "launchArguments": ["/home/operator/private --password=secret"],
                    "unpublished": "never-publish-this-either",
                }
            ],
            "library.platforms": [],
        },
        published_read_models={
            "library.games": fields,
            "library.platforms": {
                "id": "string",
                "name": "string",
                "shortName": "string",
                "state": "string",
                "gameCount": "integer",
            },
        },
        launchable_game_ids=("celeste",),
    )

    runtime.navigator.navigate("games")
    view = runtime.current()

    assert view["items"] == [
        {
            "id": "emulation:celeste",
            "gameId": "celeste",
            "title": "Celeste",
            "name": "Celeste",
            "source": "emulation",
            "platformId": "nes-famicom",
            "year": 2018,
            "genre": "Platformer",
        }
    ]
    assert not any("path" in field.casefold() for field in runtime._published["library.games"])
    assert "authToken" not in runtime._published["library.games"]


def test_pause_inherits_the_authored_session_menu_unless_explicitly_set() -> None:
    runtime = _runtime()
    document = migrate_journey_v2_to_v3(runtime.document.data)
    appearance = {"mode": "authored-scene", "projectId": "org.test.theme", "sceneId": "menu"}
    presentation = {"layout": "horizontal", "useSceneControls": True}
    document["sessionStages"] = [
        {"stageId": "osd", "appearance": appearance, "sessionMenu": presentation}
    ]
    runtime.document = JourneyDocument.parse(document)
    runtime._theme_resolver = lambda _key, value: {"scene": value}

    paused = runtime.stage_appearance("pause")
    assert paused["stageId"] == "pause"
    assert paused["appearance"] == appearance
    assert paused["theme"]["scene"] == appearance
    assert paused["sessionMenu"] == presentation

    inherited_aura = {"mode": "inherit-aura"}
    document["sessionStages"].append({"stageId": "pause", "appearance": inherited_aura})
    runtime.document = JourneyDocument.parse(document)
    assert runtime.stage_appearance("pause")["appearance"] == inherited_aura
    assert runtime.stage_appearance("pause")["sessionMenu"] == presentation


def test_stage_bezel_distinguishes_inheritance_missing_incompatible_and_available() -> None:
    runtime = _runtime()
    assert runtime.stage_bezel("bezel")["state"] == "inherited-aura"
    resource_id = "asset://bezels/org.test.bezel@1.2.3-" + "e" * 64 + ".png"
    document = dict(runtime.document.data)
    document["sessionStages"].append({"stageId": "bezel", "bezelResource": resource_id})
    runtime.document = JourneyDocument.parse(document)

    runtime._bezel_resolver = lambda _resource: {
        "resourceId": resource_id,
        "origin": "custom-theme",
        "version": "1.2.3",
        "license": "CC-BY-4.0",
        "label": "Test bezel",
        "available": True,
        "compatible": True,
    }
    available = runtime.stage_bezel("bezel")
    assert available["state"] == "available"
    assert available["resourceId"] == resource_id
    assert available["applyMode"] == "next-launch"

    def missing(_resource: str) -> dict[str, object]:
        raise SteamZeroError("E-THEME-NOT-FOUND", detail="tema ausente")

    runtime._bezel_resolver = missing
    absent = runtime.stage_bezel("bezel")
    assert absent["state"] == "missing-reference"
    assert absent["diagnosticMessage"] == "tema ausente"

    def incompatible(_resource: str) -> dict[str, object]:
        raise SteamZeroError("E-THEME-INCOMPATIBLE", detail="digest desatualizado")

    runtime._bezel_resolver = incompatible
    invalid = runtime.stage_bezel("bezel")
    assert invalid["state"] == "incompatible"
    assert invalid["diagnosticMessage"] == "digest desatualizado"

    runtime._bezel_resolver = None
    unsupported = runtime.stage_bezel("bezel")
    assert unsupported["state"] == "unavailable"
    assert unsupported["resourceId"] == resource_id


def test_journey_catalog_includes_games_the_editorial_slice_omits(monkeypatch) -> None:
    from steamzero.adapters import desktop_ui

    catalog = [
        {
            "id": "kept",
            "name": "Kept",
            "title": "Kept",
            "platform": "nes-famicom",
            "platformId": "nes-famicom",
            "platformLabel": "NES / Famicom",
            "systemId": "famicom",
            "source": "emulation",
            "path": "roms/kept.nes",
        },
        {
            "id": "omitted",
            "name": "Omitted",
            "title": "Omitted",
            "platform": "nes-famicom",
            "platformId": "nes-famicom",
            "platformLabel": "NES / Famicom",
            "source": "emulation",
        },
        {
            "id": "steam-1",
            "name": "Steam Game",
            "title": "Steam Game",
            "platform": "steam",
            "platformId": "steam",
            "source": "steam",
        },
    ]
    monkeypatch.setattr(desktop_ui, "_launcher_journey_catalog", lambda: catalog)
    dashboard = {
        "emulation": {
            "editorialPlatforms": [
                {
                    "id": "nes-famicom",
                    "name": "NES / Famicom",
                    "shortName": "NES",
                    "state": "ready",
                    "games": [{"id": "kept", "name": "Kept"}],
                }
            ]
        },
        "steamGameplay": {"games": [{"id": "steam-extra", "name": "Extra"}]},
    }
    snapshot = desktop_ui._snapshot_with_launcher_catalog(dashboard)
    projected = desktop_ui._project_journey_read_models(snapshot)

    assert "journeyCatalog" not in dashboard
    assert len(dashboard["emulation"]["editorialPlatforms"][0]["games"]) == 1
    rows = projected["library.games"]["rows"]
    assert projected["library.games"]["totalRecordCount"] == 3
    by_id = {row["gameId"]: row for row in rows}
    assert set(by_id) == {"kept", "omitted", "steam-1"}
    assert by_id["kept"]["platformId"] == "nes-famicom"
    assert by_id["kept"]["systemId"] == "famicom"
    assert "path" not in by_id["kept"]
    assert "genre" not in by_id["omitted"]
    assert "year" not in by_id["omitted"]
    counts = {row["id"]: row["gameCount"] for row in projected["library.platforms"]["rows"]}
    assert counts == {"nes-famicom": 2, "steam": 1}


def test_journey_read_model_without_catalog_keeps_editorial_and_steam() -> None:
    from steamzero.adapters.desktop_ui import _project_journey_read_models

    projected = _project_journey_read_models(
        {
            "emulation": {
                "editorialPlatforms": [
                    {
                        "id": "nes",
                        "name": "NES",
                        "shortName": "NES",
                        "state": "ready",
                        "games": [{"id": "rom-001", "name": "Synthetic"}],
                    }
                ]
            },
            "steamGameplay": {"games": [{"id": "steam-001", "name": "Synthetic Steam"}]},
        }
    )

    assert projected["library.games"]["totalRecordCount"] == 2
    assert {row["gameId"] for row in projected["library.games"]["rows"]} == {
        "rom-001",
        "steam-001",
    }


def test_explicit_empty_journey_catalog_does_not_revive_editorial_rows() -> None:
    from steamzero.adapters.desktop_ui import _project_journey_read_models

    projected = _project_journey_read_models(
        {
            "journeyCatalog": [],
            "emulation": {
                "editorialPlatforms": [
                    {
                        "id": "nes",
                        "name": "NES",
                        "games": [{"id": "rom-001", "name": "Synthetic"}],
                    }
                ]
            },
            "steamGameplay": {"games": [{"id": "steam-001", "name": "Synthetic Steam"}]},
        }
    )

    assert projected["library.games"]["rows"] == []
    assert projected["library.games"]["state"] == "empty"
    assert projected["library.games"]["totalRecordCount"] == 0
    assert projected["library.platforms"]["rows"] == []


def test_launcher_catalog_reads_base_games_without_private_paths(
    tmp_path: Path, monkeypatch
) -> None:
    import json

    from steamzero.adapters import desktop_ui

    data = tmp_path / "xdg"
    cache = data / "steamzero" / "emulation-library-cache-v1.json"
    cache.parent.mkdir(parents=True)
    cache.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "games": [
                    {
                        "id": "kept",
                        "name": "Kept",
                        "platform": "nes-famicom",
                        "contentKind": "base",
                        "path": "roms/kept.nes",
                        "systemId": "famicom",
                        "fingerprint": "secret",
                    },
                    {
                        "id": "update-1",
                        "name": "Update",
                        "platform": "nes-famicom",
                        "contentKind": "update",
                        "path": "roms/update.nes",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setattr(desktop_ui, "_launcher_catalog_memo", None)
    monkeypatch.setattr(
        "steamzero.adapters.launcher_steam.steam_catalog_games",
        lambda: (CatalogGame(id="steam-1", title="Steam Game", platform="steam", kind="steam"),),
    )

    catalog = desktop_ui._launcher_journey_catalog()

    assert catalog is not None
    by_id = {row["id"]: row for row in catalog}
    assert set(by_id) == {"kept", "steam-1"}
    assert by_id["kept"]["platformId"] == "nes-famicom"
    assert by_id["kept"]["systemId"] == "famicom"
    assert "path" not in by_id["kept"]
    assert "fingerprint" not in by_id["kept"]
    assert "genre" not in by_id["kept"]
    assert by_id["steam-1"]["source"] == "steam"


def test_missing_launcher_library_does_not_invent_a_catalog(tmp_path: Path, monkeypatch) -> None:
    from steamzero.adapters import desktop_ui

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "empty"))
    monkeypatch.setattr(desktop_ui, "_launcher_catalog_memo", None)

    assert desktop_ui._launcher_journey_catalog() is None


def _observed_launch_runtime() -> JourneyRuntime:
    """v3 journey: games → play waits for the result observed by the session service."""
    base = _runtime()

    def menu(menu_id: str, nature: str, source: str = "library.games") -> dict[str, object]:
        return {
            "id": menu_id,
            "name": menu_id.title(),
            "nature": nature,
            "source": {"readModelId": source},
            "filters": [],
            "sort": [],
            "groupBy": [],
        }

    def link(cid: str, src: str, event: str, action: str, to: str, when: str) -> dict[str, object]:
        return {
            "id": cid,
            "from": {"kind": "menu", "id": src},
            "event": event,
            "when": when,
            "action": action,
            "to": {"kind": "menu", "id": to},
            "label": cid,
        }

    document = JourneyDocument.parse(
        {
            "schemaVersion": 3,
            "kind": "steamzero-experience-journey-v3",
            "id": "org.test.observed-launch",
            "name": "Observed",
            "entryMenuId": "games",
            "organization": [],
            "menus": [
                menu("games", "games"),
                menu("session", "session"),
                menu("recover", "recovery"),
            ],
            "connections": [
                link("ok", "games", "play", "launch", "session", "operation-success"),
                link("fail", "games", "play", "launch", "recover", "operation-failure"),
                link("late", "games", "play", "launch", "recover", "timeout"),
                link("again", "recover", "retry", "retry", "games", "user-input"),
                link("end", "session", "exit", "exit", "games", "user-input"),
            ],
            "sessionStages": [],
        }
    )
    return JourneyRuntime(
        document,
        read_models={key: list(rows or ()) for key, rows in base._read_models.items()},
        published_read_models=base._published,
        source_states={"library.games": "available"},
        launchable_game_ids=("celeste", "metroid"),
    )


def _outcome(runtime: JourneyRuntime, token: str, outcome: str) -> dict[str, object]:
    return runtime.handle(
        {
            "requestId": f"outcome-{token}-{outcome}",
            "event": "operation-outcome",
            "menuId": "stale-menu",
            "generation": 0,
            "operationToken": token,
            "outcome": outcome,
        }
    )


def test_observed_launch_routes_success_failure_timeout_and_refuses_duplicates() -> None:
    runtime = _observed_launch_runtime()
    record = next(row["id"] for row in runtime.current()["items"] if row.get("gameId") == "celeste")
    first = _event(runtime, "play", record_id=record)
    assert first["state"] == "operation-request"
    request = first["operationRequest"]
    assert request["gameId"] == "celeste" and request["timeoutSeconds"] == 60
    assert runtime.current()["menuId"] == "games"  # no session before the observed result
    assert _event(runtime, "play", record_id=record)["state"] == "operation-pending"

    failed = _outcome(runtime, request["operationToken"], "operation-failure")
    assert failed["state"] == "navigated" and failed["view"]["menuId"] == "recover"
    late = _outcome(runtime, request["operationToken"], "operation-success")
    assert late["state"] == "stale-response" and late["view"]["menuId"] == "recover"

    runtime.navigator.navigate("games")
    second = _event(runtime, "play", record_id=record)["operationRequest"]
    assert _outcome(runtime, second["operationToken"], "timeout")["view"]["menuId"] == "recover"

    runtime.navigator.navigate("games")
    third = _event(runtime, "play", record_id=record)["operationRequest"]
    confirmed = _outcome(runtime, third["operationToken"], "operation-success")
    assert confirmed["view"]["menuId"] == "session"
    assert _outcome(runtime, "op-999", "bogus")["diagnosticCode"] == "JOURNEY-OUTCOME-INVALID"


def test_observed_launch_refuses_unlaunchable_game_and_clears_pending() -> None:
    runtime = _observed_launch_runtime()
    blocked = next(
        row["id"]
        for row in runtime.current()["items"]
        if row.get("gameId") not in {"celeste", "metroid"}
    )
    refused = _event(runtime, "play", record_id=blocked)
    assert refused["state"] == "operation-unavailable"
    assert runtime.executor.pending_operation is None


def test_free_entry_genre_related_and_favorite_routes_share_catalog(monkeypatch) -> None:
    from steamzero.adapters.journey_public import journey_library_sources
    from steamzero.domain.collections import CollectionManager

    monkeypatch.setattr(
        CollectionManager,
        "state",
        lambda self, games: {
            "favorites": ["emulation:platformer"],
            "collections": [{"id": "curated", "name": "Seleção", "members": ["emulation:second"]}],
        },
    )
    rows = [
        {
            "id": "emulation:origin",
            "gameId": "origin",
            "title": "Primeiro",
            "source": "emulation",
            "genre": "Aventura",
            "platformId": "nes",
        },
        {
            "id": "emulation:second",
            "gameId": "second",
            "title": "Segundo",
            "source": "emulation",
            "genre": "Ação",
            "genres": ["Ação", "aventura"],
            "platformId": "snes",
        },
        {
            "id": "emulation:platformer",
            "gameId": "platformer",
            "title": "Plataforma",
            "source": "emulation",
            "genre": "Plataforma",
            "platformId": "nes",
        },
    ]
    sources = journey_library_sources(rows)

    def menu(identity, source):
        return {
            "id": identity,
            "name": identity,
            "source": {"readModelId": source},
            "filters": [],
            "sort": [],
        }

    def edge(identity, source, target, event="route", **extra):
        return {
            "id": identity,
            "from": {"kind": "menu", "id": source},
            "to": {"kind": "menu", "id": target},
            "label": identity,
            "event": event,
            "when": "user-input",
            "action": "navigate",
            **extra,
        }

    document = JourneyDocument.parse(
        {
            "schemaVersion": 3,
            "kind": "steamzero-experience-journey-v3",
            "id": "org.test.hierarchy",
            "name": "Entrada criada pelo artista",
            "entryMenuId": "welcome",
            "organization": [],
            "sessionStages": [],
            "menus": [
                menu("welcome", JOURNEY_ROUTE_MODEL),
                menu("genres", "library.genres"),
                menu("games", "library.games"),
                menu("related", "library.games"),
                menu("favorites", "library.favorites"),
                menu("collections", "library.collections"),
            ],
            "connections": [
                edge("choose-genre", "welcome", "genres"),
                edge("choose-collection", "welcome", "collections"),
                edge(
                    "genre-games",
                    "genres",
                    "games",
                    "select",
                    bindings=[{"sourceFieldId": "id", "targetFieldId": "genreIds"}],
                ),
                edge(
                    "related-games",
                    "games",
                    "related",
                    excludeSelectedGame=True,
                    inheritFilters=False,
                    bindings=[{"sourceFieldId": "primaryGenreId", "targetFieldId": "genreIds"}],
                ),
                edge("favorite-games", "related", "favorites", inheritFilters=False),
                edge(
                    "collection-games",
                    "collections",
                    "games",
                    "select",
                    bindings=[{"sourceFieldId": "id", "targetFieldId": "collectionIds"}],
                ),
            ],
        }
    )
    runtime = JourneyRuntime(
        document,
        read_models={"library.games": rows, **{k: v["rows"] for k, v in sources.items()}},
        published_read_models={
            "library.games": journey_public_field_types(),
            **{k: v["fields"] for k, v in sources.items()},
        },
    )

    def move(event, record=None, route=None):
        current = runtime.current()
        request = {
            "requestId": "manual",
            "menuId": current["menuId"],
            "generation": current["generation"],
            "event": event,
        }
        if record is not None:
            request["recordId"] = record
        if route is not None:
            request["connectionId"] = route
        result = runtime.handle(request)
        assert result["state"] == "navigated", result
        return result["view"]

    assert runtime.current()["menuId"] == "welcome"
    assert move("route", "choose-genre", "choose-genre")["menuId"] == "genres"
    filtered = move("select", "aventura")
    assert {item["gameId"] for item in filtered["items"]} == {"origin", "second"}
    related = move("route", "emulation:origin", "related-games")
    assert [item["gameId"] for item in related["items"]] == ["second"]
    favorites = move("route", route="favorite-games")
    assert [item["gameId"] for item in favorites["items"]] == ["platformer"]
    back = move("back")
    assert back["menuId"] == "related" and [item["gameId"] for item in back["items"]] == ["second"]
    assert sources["library.collections"]["rows"][0]["gameCount"] == 1


def test_replacing_public_catalog_updates_rows_and_launchable_ids() -> None:
    runtime = _runtime()
    runtime.replace_public_catalog(
        {
            "library.games": {
                "rows": [{"id": "new-game", "name": "New Game", "source": "emulation"}],
                "state": "available",
            },
            "library.platforms": {"rows": [], "state": "available"},
        },
        ["new-game"],
    )
    assert runtime._read_models["library.games"][0]["id"] == "new-game"
    assert runtime._read_models["library.platforms"] == ()
    assert runtime._launchable_game_ids == frozenset({"new-game"})
