# SPDX-License-Identifier: GPL-3.0-or-later
"""Matriz verificável backend → tela → controle da central handheld."""

from __future__ import annotations

import re
from pathlib import Path

from steamzero.adapters.desktop_contracts import handheld_ui_contracts


def test_every_bridge_route_is_declared_by_backend_contract() -> None:
    source = Path("src/steamzero/adapters/desktop_ui.py").read_text(encoding="utf-8")
    exact = set(re.findall(r'path == "([^"]+)"', source))
    dynamic = set(re.findall(r'path\.startswith\("([^"]+)"\)', source))
    declared = {
        str(action["endpoint"])
        for action in handheld_ui_contracts()["actions"]
        if action["endpoint"] is not None
    }
    dynamic_contracts = {
        str(action["jobSemantics"]["pollEndpoint"])
        for action in handheld_ui_contracts()["actions"]
        if action["jobSemantics"]["pollEndpoint"] is not None
    }
    # /contracts publica o próprio catálogo; não é uma ação operacional.
    assert exact - {"/contracts"} <= declared
    assert all(
        any(endpoint.startswith(prefix) for endpoint in dynamic_contracts) for prefix in dynamic
    )


def test_every_contract_route_uses_its_declared_http_method() -> None:
    source = Path("src/steamzero/adapters/desktop_ui.py").read_text(encoding="utf-8")
    get_handler = source.split("    def do_GET(self) -> None:", 1)[1].split(
        "    def do_POST(self) -> None:", 1
    )[0]
    post_dispatch = source.split("    def _dispatch(self, path: str, payload: dict[str, Any])", 1)[
        1
    ]

    def routes(handler: str) -> set[str]:
        return set(re.findall(r'path == "([^"]+)"', handler)) | set(
            re.findall(r'path\.startswith\("([^"]+)"\)', handler)
        )

    by_method = {"GET": routes(get_handler), "POST": routes(post_dispatch)}
    for action in handheld_ui_contracts()["actions"]:
        endpoint = action["endpoint"]
        if endpoint is None:
            continue
        method = str(action["method"])
        assert method in by_method
        static = str(endpoint).split("/{", 1)[0]
        assert static in by_method[method] or any(
            static.startswith(prefix) for prefix in by_method[method]
        ), f"{action['id']} declara {method} {endpoint}, mas a bridge diverge"


def test_contract_matrix_has_handheld_control_semantics() -> None:
    matrix = handheld_ui_contracts()
    required_states = {"ready", "empty", "degraded", "pending", "failed", "offline"}
    assert set(matrix["states"]) == required_states
    assert len(matrix["actions"]) == len(matrix["byId"])
    required_fields = {
        "id",
        "label",
        "enabled",
        "reason",
        "service",
        "endpoint",
        "method",
        "screen",
        "control",
        "states",
        "applicability",
        "confirmation",
        "inputSchema",
        "jobSemantics",
        "rollback",
    }
    for action in matrix["actions"]:
        assert set(action) == required_fields
        assert set(action["states"]) <= required_states
        assert action["label"]
        assert action["screen"]
        assert action["control"]
        if action["applicability"] == "not-applicable":
            assert action["enabled"] is False
            assert action["endpoint"] is None
            assert action["reason"]


def test_matrix_covers_required_services_and_explicit_non_applicable_items() -> None:
    matrix = handheld_ui_contracts()
    services = {str(action["service"]) for action in matrix["actions"]}
    assert {
        "bridge",
        "controller",
        "jobs",
        "components",
        "steam",
        "sync",
        "session",
        "maintenance",
        "media",
        "library",
        "emulation",
        "system",
    } <= services
    for action_id in (
        "component.rollback",
        "component.recover",
        "profiles.history",
        "session.recovery",
    ):
        action = matrix["byId"][action_id]
        assert action["applicability"] == "not-applicable"
        assert action["reason"]
    for action_id in (
        "operations.history",
        "state.export",
        "admin.health",
        "support.bundle",
    ):
        action = matrix["byId"][action_id]
        assert action["applicability"] == "applicable"
        assert action["enabled"] is True
        assert action["endpoint"]


def test_theme_export_contract_requires_destination_and_confirmation() -> None:
    matrix = handheld_ui_contracts()["byId"]
    export = matrix["theme.editor.export"]
    assert export["endpoint"] == "/theme/editor/export"
    assert export["confirmation"] == {"required": True, "mode": "dialog"}
    assert export["inputSchema"]["required"] == ["sessionId", "destination"]

    confirm = matrix["theme.editor.export.apply"]
    assert confirm["endpoint"] == "/theme/editor/export/apply"
    assert confirm["inputSchema"]["required"] == ["planId", "confirmToken"]
    assert confirm["confirmation"] == {"required": True, "mode": "dialog"}


def test_asset_recipe_editor_contract_is_closed_and_routes_to_theme_surface() -> None:
    action = handheld_ui_contracts()["byId"]["theme.editor.edit-asset-recipe"]
    assert action["endpoint"] == "/theme/editor/edit-asset-recipe"
    assert action["method"] == "POST"
    assert action["screen"] == "themes"
    schema = action["inputSchema"]
    assert schema["required"] == ["sessionId", "op"]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["value"]["type"] == ["string", "number", "boolean"]
    assert "nodeType" in schema["properties"]
    for field in (
        "profileType",
        "tier",
        "breakpointId",
        "priority",
        "minWidth",
        "maxWidth",
        "minHeight",
        "maxHeight",
    ):
        assert field in schema["properties"]
    assert schema["properties"]["priority"]["type"] == "integer"


def test_theme_preview_contract_accepts_profile_target_context() -> None:
    schema = handheld_ui_contracts()["byId"]["theme.editor.preview"]["inputSchema"]
    assert schema["required"] == ["sessionId"]
    assert schema["properties"]["performanceTier"]["type"] == "string"
    assert schema["properties"]["viewportWidth"]["type"] == "integer"
    assert schema["properties"]["viewportHeight"]["type"] == "integer"
    assert schema["additionalProperties"] is False


def test_async_scan_contract_publishes_polling_and_terminal_states() -> None:
    scan = handheld_ui_contracts()["byId"]["library.scan"]
    assert scan["jobSemantics"] == {
        "kind": "asynchronous",
        "states": ["queued", "running", "succeeded", "failed", "cancelled"],
        "pollEndpoint": "/emulation/job/status/{jobId}",
    }


def test_component_apply_contract_is_asynchronous_and_pollable() -> None:
    apply = handheld_ui_contracts()["byId"]["component.apply"]
    assert apply["jobSemantics"] == {
        "kind": "asynchronous",
        "states": ["queued", "running", "succeeded", "failed", "cancelled"],
        "pollEndpoint": "/emulation/job/status/{jobId}",
    }


def test_cloud_launch_contract_is_closed_and_routes_to_allowlisted_bridge() -> None:
    action = handheld_ui_contracts()["byId"]["cloud.launch"]
    assert action["endpoint"] == "/cloud/launch"
    assert action["inputSchema"] == {
        "type": "object",
        "required": ["platformId"],
        "properties": {"platformId": {"type": "string"}},
        "additionalProperties": False,
    }
    assert action["rollback"]["supported"] is False


def test_hud_presets_contract_is_read_only() -> None:
    action = handheld_ui_contracts()["byId"]["hud.presets"]
    assert action["endpoint"] == "/hud/presets"
    assert action["method"] == "GET"
    assert action["confirmation"] == {"required": False, "mode": "none"}
    assert action["rollback"]["supported"] is False


def test_gameplay_profile_apply_points_to_real_rollback_contract() -> None:
    matrix = handheld_ui_contracts()["byId"]
    assert matrix["steam.gameplay.apply"]["rollback"] == {
        "supported": True,
        "endpoint": "/steam/gameplay/rollback",
    }
    assert matrix["steam.gameplay.rollback"]["inputSchema"]["required"] == ["operationId"]


def test_emulation_platform_picker_publishes_minecraft_and_roblox() -> None:
    matrix = handheld_ui_contracts()["byId"]
    assert matrix["minecraft.profile.open"]["screen"] == "emulators"
    assert matrix["minecraft.profile.open"]["endpoint"] == "/minecraft/profile/open"
    favorites = matrix["roblox.favorites"]
    assert favorites["method"] == "GET"
    assert favorites["endpoint"] == "/roblox/favorites"
    assert favorites["screen"] == "emulators"
    assert matrix["roblox.favorite.save"]["endpoint"] == "/roblox/favorite/save"
    assert matrix["roblox.favorite.record-opening"]["inputSchema"]["properties"]["opened"] == {
        "type": "boolean"
    }


def test_editorial_library_launch_uses_the_published_steam_contract() -> None:
    action = handheld_ui_contracts()["byId"]["steam.game.launch"]
    assert action["endpoint"] == "/steam/game/launch"
    assert action["screen"] == "library"
    assert action["control"] == "game-primary"
    assert action["inputSchema"] == {
        "type": "object",
        "required": ["gameId"],
        "properties": {"gameId": {"type": "string"}},
        "additionalProperties": False,
    }


def test_qml_resolves_operational_routes_from_backend_catalog() -> None:
    qml = Path("src/steamzero/ui/qml/Main.qml").read_text(encoding="utf-8")
    direct_routes = re.findall(r'request\("(?:GET|POST)",\s*"([^"]+)"', qml)
    assert direct_routes == ["/status"]
    assert "o único bootstrap" in qml

    known = set(handheld_ui_contracts()["byId"])
    static_action_ids = set(re.findall(r'requestAction\("([^"]+)"', qml))
    assert static_action_ids <= known
    assert {
        "component.plan",
        "emulator.plan",
        "library.scan",
        "steam.gameplay.plan",
        "credential.save",
        "desktop.recover",
        "operations.detail",
        "operations.rollback.plan",
        "operations.rollback.apply",
        "collections.plan",
        "collections.apply",
        "library.health.plan",
        "library.health.apply",
        "steam.game.launch",
    } <= static_action_ids
    assert "1900000" not in qml


def test_qml_fallback_rows_do_not_publish_decorative_actions() -> None:
    qml = Path("src/steamzero/ui/qml/Main.qml").read_text(encoding="utf-8")
    fallback_region = qml[qml.index("property var fallbackComponents") :]
    fallback_region = fallback_region[: fallback_region.index("property var fallbackSteamGameplay")]
    assert '"label": "Ver detalhes", "enabled": true' not in fallback_region
    assert fallback_region.count('"enabled": false') >= 4


def test_qml_cast_start_transports_explicit_capture_intent() -> None:
    qml = Path("src/steamzero/ui/qml/Main.qml").read_text(encoding="utf-8")

    assert 'property string castCaptureScope: "monitor"' in qml
    assert '"value": "monitor"' in qml
    assert '"value": "window"' in qml
    assert '"granted": true' in qml
    assert '"scope": root.castCaptureScope' in qml


def test_main_palette_remains_loadable_on_supported_qt_64() -> None:
    qml = Path("src/steamzero/ui/qml/Main.qml").read_text(encoding="utf-8")
    assert "palette.highlight:" in qml
    assert "palette.accent:" not in qml
