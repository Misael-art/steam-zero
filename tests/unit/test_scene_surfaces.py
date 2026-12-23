# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Contrato executável de slots, galeria de saves e OSD da Theme Engine."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from steamzero.adapters.theme_catalog import ThemeCatalog
from steamzero.domain.scene_surfaces import (
    DIAG_SURFACE_BEZEL,
    DIAG_SURFACE_ERROR,
    DIAG_SURFACE_PAGINATION,
    DIAG_SURFACE_PROGRESS,
    DIAG_SURFACE_THUMBNAIL,
    DIAG_SURFACE_WIDGET,
    OSD_ITEMS,
    SEMANTIC_SLOTS,
    SurfaceBook,
    resolve_scene_surfaces,
)
from steamzero.domain.session_overlay import OSD_ACTIONS
from steamzero.domain.theme_editor import ThemeEditorManager
from steamzero.domain.themes import THEME_DEFAULT_ID

SCHEMA = json.loads(
    Path("src/steamzero/schemas/scene-surfaces-v1.schema.json").read_text(encoding="utf-8")
)


def _book() -> dict[str, object]:
    return {
        "schemaVersion": 1,
        "slots": {
            "home": {"component": "recentRail"},
            "library": {"component": "libraryGrid"},
            "saveStates": {"component": "saveGallery"},
            "osd": {"component": "quickOsd"},
            "error": {"component": "errorBanner"},
        },
        "components": {
            "recentRail": {"kind": "recentlyPlayed", "source": "library.recent"},
            "libraryGrid": {"kind": "gameGrid", "source": "library.items"},
            "saveGallery": {
                "kind": "saveGallery",
                "source": "saves.slots",
                "maxItems": 4,
            },
            "quickOsd": {
                "kind": "osd",
                # D-28 (7b): `volume` não é mais item declarável (sem porta);
                # o binding osd.volume continua válido como fonte de progresso.
                "items": ["mute", "pause", "saveState"],
                "progress": {"binding": "osd.volume", "fallback": 0},
            },
            "errorBanner": {"kind": "errorBanner"},
        },
    }


def _read_model() -> dict[str, object]:
    return {
        "library": {"items": [{"title": "Celeste"}], "recent": [{"title": "Celeste"}]},
        "saves": {
            "slots": [
                {
                    "label": "Auto",
                    "timestamp": "2026-08-17T12:00:00Z",
                    "playtime": "1h 12m",
                    "compatible": True,
                    "hasThumbnail": True,
                },
                {
                    "label": "Slot 2",
                    "timestamp": "",
                    "playtime": "",
                    "compatible": False,
                    "hasThumbnail": False,
                },
            ]
        },
        "osd": {"volume": 0.4, "muted": False, "paused": False},
    }


def test_schema_and_domain_accept_the_same_closed_surface_recipe() -> None:
    raw = _book()
    jsonschema.validate(raw, SCHEMA)
    book = SurfaceBook.from_dict(raw)
    assert set(book.slots) >= {"saveStates", "osd"}
    assert book.components["saveGallery"].kind == "saveGallery"


def test_all_semantic_slots_resolve_and_saves_keep_fallback_without_capture() -> None:
    resolved = resolve_scene_surfaces(_book(), _read_model())
    assert set(resolved.slots) == set(SEMANTIC_SLOTS)
    gallery = resolved.slots["saveStates"]
    assert gallery.kind == "saveGallery"
    assert [entry["title"] for entry in gallery.entries] == ["Auto", "Slot 2"]
    assert gallery.entries[1]["thumbnailFallback"] is True
    assert gallery.entries[0]["compatible"] is True
    assert all("/" not in str(entry) for entry in gallery.entries)
    assert any(item.code == DIAG_SURFACE_THUMBNAIL for item in resolved.diagnostics)


def test_gallery_pages_preserve_access_beyond_surface_limit() -> None:
    model = {
        "saves": {
            "slots": [{"label": f"Slot {index}", "hasThumbnail": True} for index in range(70)]
        }
    }
    first = resolve_scene_surfaces(_book(), model)
    gallery = first.slots["saveStates"]
    assert len(gallery.entries) == 4
    assert gallery.page_count == 18 and gallery.total_count == 70
    assert any(d.code == DIAG_SURFACE_PAGINATION for d in first.diagnostics)
    last = resolve_scene_surfaces(_book(), model, pages={"saveStates": 99}).slots["saveStates"]
    assert last.page_index == 17
    assert [entry["title"] for entry in last.entries] == ["Slot 68", "Slot 69"]
    assert (
        resolve_scene_surfaces(_book(), model, pages={"saveStates": -1})
        .slots["saveStates"]
        .page_index
        == 0
    )


def test_additive_bezel_slot_inherits_aura_and_filters_untrusted_assets() -> None:
    default = ThemeCatalog().resolve(THEME_DEFAULT_ID).scene_surfaces
    assert default is not None
    assert default.slots["bezel"].component == "sessionBezel"
    assert default.to_dict()["schemaVersion"] == 1

    # A legacy v1 package with no bezel slot still parses and gets an honest
    # empty surface when it is inspected without an inherited AURA theme.
    legacy = resolve_scene_surfaces(_book(), _read_model())
    assert legacy.slots["bezel"].kind == "emptyState"

    raw = _book()
    slots = dict(raw["slots"])
    slots["bezel"] = {"component": "sessionBezel"}
    components = dict(raw["components"])
    components["sessionBezel"] = {
        "kind": "bezel",
        "source": "session.peripherals.bezels",
    }
    raw["slots"] = slots
    raw["components"] = components
    jsonschema.validate(raw, SCHEMA)
    model = _read_model()
    model["session"] = {
        "peripherals": {
            "bezels": [
                {
                    "id": "aura-default",
                    "label": "AURA",
                    "assetUrl": "asset://bezels/aura-bezel.svg",
                    "available": True,
                    "compatible": True,
                    "selected": True,
                },
                {
                    "id": "private",
                    "label": "Private file",
                    "assetUrl": "file:///home/operator/frame.svg",
                    "available": True,
                    "compatible": True,
                    "selected": False,
                },
            ]
        }
    }
    resolved = resolve_scene_surfaces(raw, model)
    assert list(resolved.slots["bezel"].entries) == [
        {
            "id": "aura-default",
            "label": "AURA",
            "assetUrl": "asset://bezels/aura-bezel.svg",
            "selected": True,
            "applied": False,
            "origin": "unknown",
            "version": "",
            "license": "",
            "applyMode": "unavailable",
            "executionState": "unavailable",
        }
    ]
    assert any(item.code == DIAG_SURFACE_BEZEL for item in resolved.diagnostics)


def test_bezel_surface_reports_unavailable_capability_without_faking_a_fallback() -> None:
    raw = _book()
    slots = dict(raw["slots"])
    slots["bezel"] = {"component": "sessionBezel"}
    components = dict(raw["components"])
    components["sessionBezel"] = {
        "kind": "bezel",
        "source": "session.peripherals.bezels",
    }
    raw["slots"] = slots
    raw["components"] = components

    resolved = resolve_scene_surfaces(raw, _read_model())

    assert resolved.slots["bezel"].entries == ()
    assert any(
        item.code == DIAG_SURFACE_BEZEL and item.slot == "bezel" and item.fallback == "omit"
        for item in resolved.diagnostics
    )


def test_bezel_pages_keep_asset_validation_on_later_pages() -> None:
    raw = _book()
    raw["slots"]["bezel"] = {"component": "bezels"}
    raw["components"]["bezels"] = {
        "kind": "bezel",
        "source": "session.peripherals.bezels",
        "maxItems": 1,
    }
    model = {
        "session": {
            "peripherals": {
                "bezels": [
                    {
                        "id": "first",
                        "label": "First",
                        "assetUrl": "asset://bezels/a.svg",
                        "available": True,
                        "compatible": True,
                    },
                    {
                        "id": "second",
                        "label": "Second",
                        "assetUrl": "file:///private.svg",
                        "available": True,
                        "compatible": True,
                    },
                    {
                        "id": "third",
                        "label": "Third",
                        "assetUrl": "asset://bezels/b.svg",
                        "available": True,
                        "compatible": True,
                    },
                ]
            }
        }
    }
    second = resolve_scene_surfaces(raw, model, pages={"bezel": 1})
    assert second.slots["bezel"].entries == ()
    assert any(d.code == DIAG_SURFACE_BEZEL for d in second.diagnostics)
    last = resolve_scene_surfaces(raw, model, pages={"bezel": 2}).slots["bezel"]
    assert last.page_count == 3 and last.entries[0]["id"] == "third"


def test_osd_cannot_hide_critical_error_or_fake_success() -> None:
    model = _read_model()
    osd = dict(model["osd"])  # type: ignore[arg-type]
    osd["criticalError"] = {"code": "E-LAUNCH-FAIL", "message": "Falha ao iniciar"}
    osd["success"] = True
    model["osd"] = osd
    resolved = resolve_scene_surfaces(_book(), model)
    bar = resolved.slots["osd"]
    assert bar.critical_visible is True
    assert bar.success is False
    assert bar.progress == 0.4
    assert "mute" in bar.items
    assert any(item.code == DIAG_SURFACE_ERROR for item in resolved.diagnostics)
    assert resolved.slots["error"].kind == "errorBanner"


def _progress_book(**component: object) -> dict[str, object]:
    raw = _book()
    slots = dict(raw["slots"])  # type: ignore[arg-type]
    slots["loading"] = {"component": "downloadBar"}
    raw["slots"] = slots
    components = dict(raw["components"])  # type: ignore[arg-type]
    components["downloadBar"] = {
        "kind": "progressBar",
        "progress": {"binding": "progress.download.ratio", "fallback": 0},
        **component,
    }
    raw["components"] = components
    return raw


def _progress_model(**progress: object) -> dict[str, object]:
    model = _read_model()
    model["progress"] = {"download": {"ratio": 0.375, "current": 3, "total": 8, **progress}}
    return model


def test_progress_bar_materializes_value_segments_and_counter_label() -> None:
    raw = _progress_book(
        style="segmented",
        segments=8,
        counter={
            "current": "progress.download.current",
            "total": "progress.download.total",
            "format": "{current}/{total}",
        },
    )
    jsonschema.validate(raw, SCHEMA)
    resolved = resolve_scene_surfaces(raw, _progress_model())
    bar = resolved.slots["loading"]
    assert bar.kind == "progressBar"
    assert bar.progress == 0.375
    assert bar.style == "segmented"
    assert bar.segments == 8
    assert bar.filled_segments == 3
    assert bar.sweep == 0.0
    assert bar.label == "3/8"
    assert not any(item.code == DIAG_SURFACE_PROGRESS for item in resolved.diagnostics)
    assert bar.to_dict()["filledSegments"] == 3


def test_circular_progress_materializes_the_sweep_angle() -> None:
    raw = _progress_book(style="circular")
    jsonschema.validate(raw, SCHEMA)
    bar = resolve_scene_surfaces(raw, _progress_model()).slots["loading"]
    assert bar.style == "circular"
    assert bar.sweep == 135.0
    assert bar.segments == 0
    assert bar.filled_segments == 0


def test_dotted_progress_clamps_filled_dots_to_the_declared_segments() -> None:
    raw = _progress_book(style="dotted", segments=4)
    jsonschema.validate(raw, SCHEMA)
    bar = resolve_scene_surfaces(raw, _progress_model(ratio=2.5)).slots["loading"]
    assert bar.style == "dotted"
    assert bar.progress == 1.0
    assert bar.filled_segments == 4


def test_progress_counter_without_source_keeps_the_bar_and_reports_a_diagnostic() -> None:
    raw = _progress_book(
        counter={
            "current": "progress.download.current",
            "total": "progress.download.total",
        }
    )
    jsonschema.validate(raw, SCHEMA)
    model = _read_model()
    model["progress"] = {"download": {"ratio": 0.5}}
    resolved = resolve_scene_surfaces(raw, model)
    bar = resolved.slots["loading"]
    assert bar.kind == "progressBar"
    assert bar.progress == 0.5
    assert bar.label == ""
    assert any(
        item.code == DIAG_SURFACE_PROGRESS and item.slot == "loading"
        for item in resolved.diagnostics
    )


def test_progress_recipe_refuses_unsafe_styles_limits_and_formats() -> None:
    for component, message in (
        ({"style": "hologram"}, "style"),
        ({"style": "segmented", "segments": 64}, "segments"),
        ({"style": "linear", "segments": 4}, "segments"),
        (
            {
                "counter": {
                    "current": "progress.download.current",
                    "total": "progress.download.total",
                    "format": "{current} de {secret}",
                }
            },
            "format",
        ),
        (
            {"counter": {"current": "saves.slots", "total": "progress.download.total"}},
            "counter",
        ),
    ):
        with pytest.raises(ValueError, match=message):
            SurfaceBook.from_dict(_progress_book(**component))


def _widget_book(**components: object) -> dict[str, object]:
    raw = _book()
    slots = dict(raw["slots"])  # type: ignore[arg-type]
    slots["quickMenu"] = {"component": "headerClock"}
    slots["collections"] = {"component": "libraryStats"}
    raw["slots"] = slots
    declared = dict(raw["components"])  # type: ignore[arg-type]
    declared["headerClock"] = {"kind": "clock", "source": "clock.iso", "format": "HH:mm"}
    declared["libraryStats"] = {
        "kind": "statistics",
        "source": "stats.totalGames",
        "format": "{value} jogos",
    }
    declared.update(components)
    raw["components"] = declared
    return raw


def _widget_model(**overrides: object) -> dict[str, object]:
    model = _read_model()
    model["clock"] = {"iso": "2026-08-18T21:07:42"}
    model["stats"] = {"totalGames": 128}
    model.update(overrides)
    return model


def test_clock_and_statistics_widgets_are_formatted_in_the_domain() -> None:
    raw = _widget_book()
    jsonschema.validate(raw, SCHEMA)
    resolved = resolve_scene_surfaces(raw, _widget_model())
    clock = resolved.slots["quickMenu"]
    stats = resolved.slots["collections"]
    assert clock.kind == "clock"
    assert clock.label == "21:07"
    assert stats.kind == "statistics"
    assert stats.label == "128 jogos"
    assert not any(item.code == DIAG_SURFACE_WIDGET for item in resolved.diagnostics)


def test_clock_widget_honours_the_declared_second_precision() -> None:
    raw = _widget_book(headerClock={"kind": "clock", "source": "clock.iso", "format": "HH:mm:ss"})
    jsonschema.validate(raw, SCHEMA)
    resolved = resolve_scene_surfaces(raw, _widget_model())
    assert resolved.slots["quickMenu"].label == "21:07:42"


def test_widget_without_a_real_source_reports_a_diagnostic_and_stays_empty() -> None:
    raw = _widget_book()
    jsonschema.validate(raw, SCHEMA)
    resolved = resolve_scene_surfaces(raw, _widget_model(clock={"iso": "ontem à noite"}))
    clock = resolved.slots["quickMenu"]
    assert clock.kind == "clock"
    assert clock.label == ""
    assert any(
        item.code == DIAG_SURFACE_WIDGET and item.slot == "quickMenu"
        for item in resolved.diagnostics
    )


def test_widget_recipe_refuses_unsafe_formats_and_sources() -> None:
    for component, message in (
        ({"kind": "clock", "source": "clock.iso", "format": "HH:mm {shell}"}, "format"),
        ({"kind": "clock", "source": "saves.slots", "format": "HH:mm"}, "source"),
        ({"kind": "statistics", "source": "stats.totalGames", "format": "{secret}"}, "format"),
    ):
        with pytest.raises(ValueError, match=message):
            SurfaceBook.from_dict(_widget_book(headerClock=component))


def test_recipe_refuses_unknown_slot_code_paths_and_private_sources() -> None:
    with pytest.raises(ValueError, match="slot"):
        SurfaceBook.from_dict(
            {
                "schemaVersion": 1,
                "slots": {"bigPicture": {"component": "libraryGrid"}},
                "components": {"libraryGrid": {"kind": "gameGrid", "source": "library.items"}},
            }
        )
    with pytest.raises(ValueError, match=r"kind|source"):
        SurfaceBook.from_dict(
            {
                "schemaVersion": 1,
                "slots": {"osd": {"component": "evil"}},
                "components": {
                    "evil": {"kind": "osd", "source": "saves.__class__", "items": ["mute"]}
                },
            }
        )
    raw = _book()
    raw["script"] = "Qt.quit()"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(raw, SCHEMA)


def test_builtin_preview_consumes_surfaces_without_promoting_launcher() -> None:
    preview = ThemeEditorManager().load("org.steamzero.asset-recipes-demo")["preview"]
    assert isinstance(preview, dict)
    surfaces = preview["sceneSurfacePreview"]
    assert surfaces["slots"]["saveStates"]["kind"] == "saveGallery"
    assert surfaces["slots"]["osd"]["criticalVisible"] is False
    assert surfaces["slots"]["osd"]["items"][0] == "mute"
    accessible = ThemeCatalog().resolve(
        "org.steamzero.asset-recipes-demo",
        high_contrast=True,
        reduced_motion=True,
    )
    assert accessible.scene_surfaces is not None
    assert accessible.reduced_motion is True
    assert accessible.high_contrast is True
    fallback = ThemeCatalog().resolve("org.missing.surfaces")
    assert fallback.id == THEME_DEFAULT_ID
    assert fallback.scene_surfaces is not None
    assert fallback.scene_surfaces.slots["bezel"].component == "sessionBezel"


# D-28 (7b): o vocabulário de tema é o gate de renderização — um id que a
# sessão publica mas que o tema não pode declarar some da fileira filtrada
# (LauncherSessionOverlay.qml::_visibleActions). O inverso também vale: um id
# sem porta no backend (volume/brightness/control/achievement/network) não
# pode mais ser declarado como item de ação; volume/brightness sobrevivem
# apenas como fontes de binding em _PROGRESS_BINDING, conceito distinto.
_RETIRED_WITHOUT_PORT = frozenset({"volume", "brightness", "control", "achievement", "network"})
_DEMO_THEME_PATH = Path("src/steamzero/themes/org.steamzero.asset-recipes-demo/theme.json")


def _demo_osd_items() -> list[str]:
    raw = json.loads(_DEMO_THEME_PATH.read_text(encoding="utf-8"))
    surfaces = raw["sceneSurfaces"]
    jsonschema.validate(surfaces, SCHEMA)
    book = SurfaceBook.from_dict(surfaces)
    return [item for component in book.components.values() for item in component.items]


def test_every_publishable_session_action_is_theme_declarable() -> None:
    missing = (set(OSD_ACTIONS) | {"exit"}) - set(OSD_ITEMS)
    assert not missing, f"sessão publica ids que nenhum tema pode declarar: {sorted(missing)}"
    retired = _RETIRED_WITHOUT_PORT & set(OSD_ITEMS)
    assert not retired, f"item sem porta no backend voltou ao vocabulário: {sorted(retired)}"


def test_schema_enum_mirrors_the_domain_vocabulary_exactly() -> None:
    assert frozenset(SCHEMA["$defs"]["osdItem"]["enum"]) == OSD_ITEMS


def test_demo_theme_declares_only_actions_the_session_publishes() -> None:
    items = _demo_osd_items()
    assert items, "o tema demo precisa declarar uma fileira OSD"
    orphans = set(items) - set(OSD_ACTIONS)
    assert not orphans, f"tema demo declara ids que a sessão nunca publica: {sorted(orphans)}"
    assert "volume" not in items, "volume não tem porta e não pode ser item de ação"
    assert "swapDisc" in items, (
        "D-28: o demo precisa declarar ao menos uma ação recém-publicada com porta real"
    )


def test_default_surface_without_declaration_uses_admissible_items() -> None:
    raw = {
        "schemaVersion": 1,
        "slots": {"library": {"component": "libraryGrid"}},
        "components": {"libraryGrid": {"kind": "gameGrid", "source": "library.items"}},
    }
    resolved = resolve_scene_surfaces(raw, _read_model())
    assert set(resolved.slots["osd"].items) <= OSD_ITEMS
    assert not _RETIRED_WITHOUT_PORT & set(resolved.slots["osd"].items)


def test_volume_binding_survives_as_binding_source_only() -> None:
    # O binding de progresso osd.volume é conceito distinto do item de ação:
    # continua válido (allowlist _PROGRESS_BINDING) mesmo com volume fora do
    # vocabulário de itens, e o read model ainda o materializa na barra.
    raw = _book()
    jsonschema.validate(raw, SCHEMA)
    resolved = resolve_scene_surfaces(raw, _read_model())
    assert resolved.slots["osd"].progress == 0.4
    assert "volume" not in resolved.slots["osd"].items
