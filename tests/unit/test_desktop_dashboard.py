# SPDX-License-Identifier: GPL-3.0-or-later
"""Dashboard Desktop agrega providers opcionais sem esconder degradação."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from steamzero.adapters import desktop_dashboard as module
from steamzero.adapters.cast_orchestrator import CastOrchestrator
from steamzero.adapters.desktop_dashboard import DesktopDashboard, SteamDesktopController
from steamzero.adapters.flatpak import FlatpakState
from steamzero.adapters.gamemode_probe import GameModeProbe
from steamzero.adapters.registry import AdapterRegistry
from steamzero.adapters.steam_gameplay import SteamGameplayController
from steamzero.core import ids
from steamzero.core.errors import SteamZeroError
from steamzero.core.state import StateStore
from steamzero.domain.gamemode import GameModeTruth, build_truth
from steamzero.domain.readiness import READINESS_CONTRACT_VERSION
from steamzero.domain.saves import SavesStore
from steamzero.domain.theme_editor import ThemeEditorManager
from steamzero.ports import CaptureConsent


def ready_gamemode_probe() -> GameModeProbe:
    """Probe determinística de happy path: daemon disponível, autorizado, ocioso."""
    truth = build_truth(
        binary_state="present",
        daemon_state="available",
        authorization_state="authorized",
        activity_state="idle",
        effects={"governor": "unknown", "splitLock": "unknown", "ioprio": "unknown"},
    )

    class FakeProbe(GameModeProbe):
        def probe(self) -> GameModeTruth:
            return truth

    return FakeProbe()


class FakeFlatpak:
    def __init__(self, states: dict[str, FlatpakState] | None = None) -> None:
        self.states = states or {}

    def status(self, ref: str) -> FlatpakState:
        return self.states.get(ref, FlatpakState(False, ref))

    def resolve(self, remote: str, ref: str, commit: str) -> str:
        return commit

    def install(self, remote: str, ref: str) -> None:
        self.states[ref] = FlatpakState(True, ref, remote, "0" * 64)

    def deploy(self, ref: str, commit: str) -> None:
        origin = self.states.get(ref, FlatpakState(True, ref, "flathub")).origin or "flathub"
        self.states[ref] = FlatpakState(True, ref, origin, commit)

    def uninstall(self, ref: str) -> None:
        self.states[ref] = FlatpakState(False, ref)

    def smoke(
        self,
        ref: str,
        arguments: Sequence[str],
        environment: Sequence[tuple[str, str]] = (),
        exit_codes: Sequence[int] = (0,),
        match: str | None = None,
        mode: str = "application",
    ) -> None:
        return


class FakeGameplay:
    def snapshot(self, _status: dict[str, object]) -> dict[str, object]:
        return {"readiness": {"percent": 100}, "games": []}

    def plan(self, payload: dict[str, object], _status: dict[str, object]) -> dict[str, object]:
        return {"planId": "gameplay-plan", "profile": payload}

    def apply(
        self,
        plan_id: str,
        confirm_token: str,
        _status: dict[str, object],
    ) -> dict[str, object]:
        return {"status": "saved", "planId": plan_id, "token": confirm_token}


class BrokenGameplay(FakeGameplay):
    def snapshot(self, _status: dict[str, object]) -> dict[str, object]:
        raise OSError("biblioteca Steam temporariamente ilegível")


class InterruptedGameplay(FakeGameplay):
    def session_status(self, game_id: str) -> dict[str, object]:
        return {"gameId": game_id, "recoveryRequired": True}


def _status(*, conflict: bool = False) -> dict[str, object]:
    return {
        "context": {
            "capabilities": ["steam-keyboard"],
            "conflicts": ["watcher.service"] if conflict else [],
        }
    }


def test_steam_rows_are_optional_and_conflict_aware() -> None:
    controller = SteamDesktopController(
        which=lambda command: "/usr/bin/steam" if command == "steam" else None,
        running_probe=lambda: False,
        spawn=lambda _argv: None,
    )

    rows = controller.rows(_status(conflict=True))

    assert rows[0]["statusLabel"] == "Instalado"
    assert rows[0]["versionLabel"] == "Cliente do sistema"
    assert rows[2]["state"] == "blocked"
    assert rows[3]["action"]["kind"] == "keyboard"


def test_steam_rows_do_not_claim_a_specific_distribution() -> None:
    controller = SteamDesktopController(
        which=lambda _command: None,
        running_probe=lambda: False,
        spawn=lambda _argv: None,
    )

    rows = controller.rows(_status())

    assert "sua distribuição" in rows[0]["detail"]
    assert "BigLinux" not in str(rows)


def test_open_config_matrix_covers_each_active_emulator_without_exposing_argv() -> None:
    matrix = DesktopDashboard(
        registry_factory=AdapterRegistry.bundled
    ).component_open_config_matrix()

    # 15 -> 16 em 2026-09-02 com a entrada de `vita3k`; 16 -> 17 em
    # 2026-09-10 com a entrada de `shadps4`; 2026-09-17 com `sharpemu`; 18 -> 19 em
    # 2026-12-23 com `mgba`, para o Game Boy Advance em grupo. A asserção abaixo é a
    # que protege de verdade: o conjunto precisa ser exatamente o dos
    # emuladores do registro, então um emulador novo sem decisão reprova.
    assert matrix["count"] == 19
    assert {item["componentId"] for item in matrix["decisions"]} == {
        manifest.id for manifest in AdapterRegistry.bundled().list() if manifest.kind == "emulator"
    }
    for decision in matrix["decisions"]:
        assert decision["strategy"] == "main-ui"
        assert decision["action"] == "component.launch"
        assert decision["applicableStates"] == ["installed", "outdated"]
        assert set(decision["evidence"]) == {"upstream", "version"}
        assert decision["evidence"]["upstream"].startswith("https://")
        assert "argv" not in str(decision)
        assert "/home/" not in str(decision)


def test_steam_open_uses_only_allowlisted_uri() -> None:
    calls: list[tuple[str, ...]] = []
    controller = SteamDesktopController(
        which=lambda _command: "/usr/bin/steam",
        running_probe=lambda: False,
        spawn=lambda argv: calls.append(tuple(argv)),
    )

    assert controller.open("library")["uri"] == "steam://open/games"
    assert calls == [("/usr/bin/steam", "steam://open/games")]
    with pytest.raises(SteamZeroError, match="não permitido"):
        controller.open("arbitrary-uri")


def test_steam_input_opens_only_numeric_game_configuration() -> None:
    calls: list[tuple[str, ...]] = []
    controller = SteamDesktopController(
        which=lambda _command: "/usr/bin/steam",
        running_probe=lambda: False,
        spawn=lambda argv: calls.append(tuple(argv)),
    )

    result = controller.open_controller_config("1091500")

    assert result["uri"] == "steam://controllerconfig/1091500"
    assert calls == [("/usr/bin/steam", "steam://controllerconfig/1091500")]
    with pytest.raises(SteamZeroError, match="gameId inválido"):
        controller.open_controller_config("1091500;shutdown")


def test_theme_apply_reports_active_theme_without_creating_plan(tmp_path: Path) -> None:
    dashboard = DesktopDashboard()
    dashboard._theme_prefs = module.ThemePreferenceManager(config_dir=tmp_path / "config")
    dashboard._theme_catalog = MagicMock()
    dashboard._theme_catalog.list_catalog.return_value = [
        {"id": "org.steamzero.default", "version": "1.0.0", "compatible": True}
    ]
    preference_path = dashboard._theme_prefs._preference_path()
    preference_path.parent.mkdir(parents=True, exist_ok=True)
    preference_path.write_text(
        '{"schemaVersion":1,"themeId":"org.steamzero.default","themeVersion":"1.0.0"}'
    )

    result = dashboard.plan_theme_apply("org.steamzero.default")

    assert result == {
        "status": "already-active",
        "alreadyActive": True,
        "themeId": "org.steamzero.default",
        "message": "Já está em uso",
    }
    assert list((tmp_path / "config").glob("**/*")) == [preference_path]


def test_theme_asset_uris_accept_resolved_asset_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    theme_root = tmp_path / "themes" / "org.test.esde"
    asset = theme_root / "assets" / "background.png"
    asset.parent.mkdir(parents=True)
    asset.write_bytes(b"png-fixture")
    monkeypatch.setattr(module.paths, "themes_dir", lambda: tmp_path / "themes")

    uris = DesktopDashboard._theme_asset_uris(
        "org.test.esde",
        {"assets": {"background": {"slot": "background", "path": "assets/background.png"}}},
    )

    assert uris == {"background": asset.resolve().as_uri()}


def test_theme_export_uses_confirmed_transaction_and_preserves_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    manager = ThemeEditorManager()
    dashboard = DesktopDashboard(theme_editor=manager)
    session = manager.create("Exportável")
    session_id = str(session["sessionId"])
    destination = tmp_path / "exports" / "theme.zip"
    destination.parent.mkdir()

    planned = dashboard.plan_theme_export(session_id, destination)
    plan = planned["plan"]
    assert plan["kind"] == "theme.editor.export"
    assert not destination.exists()

    with pytest.raises(SteamZeroError, match="confirmToken"):
        dashboard.apply_theme_export(str(plan["planId"]), "wrong-token")
    assert not destination.exists()

    result = dashboard.apply_theme_export(str(plan["planId"]), str(plan["confirmToken"]))
    assert result["status"] == "ok"
    assert destination.read_bytes()[:2] == b"PK"


def test_theme_export_rejects_unsafe_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    manager = ThemeEditorManager()
    dashboard = DesktopDashboard(theme_editor=manager)
    session_id = str(manager.create("Exportável")["sessionId"])

    with pytest.raises(SteamZeroError, match=r"terminar em \.zip"):
        dashboard.plan_theme_export(session_id, tmp_path / "theme.json")


def test_steam_continue_uses_only_numeric_rungameid_uri() -> None:
    calls: list[tuple[str, ...]] = []
    controller = SteamDesktopController(
        which=lambda _command: "/usr/bin/steam",
        running_probe=lambda: False,
        spawn=lambda argv: calls.append(tuple(argv)),
    )

    result = controller.open_game("1091500")

    assert result["uri"] == "steam://rungameid/1091500"
    assert calls == [("/usr/bin/steam", "steam://rungameid/1091500")]
    with pytest.raises(SteamZeroError, match="gameId Steam inválido"):
        controller.open_game("../../evil")


def test_playtime_enrichment_turns_dead_active_steam_session_into_recovery() -> None:
    dashboard = DesktopDashboard(gameplay=InterruptedGameplay())  # type: ignore[arg-type]
    payload: dict[str, object] = {
        "games": [
            {
                "gameId": "10",
                "title": "Jogo 10",
                "coverUrl": "",
                "source": "steam",
                "continueState": "in-progress",
                "action": {"kind": "detail", "enabled": False},
            }
        ]
    }

    dashboard._enrich_playtime(  # type: ignore[attr-defined]
        payload,
        steam_games=[{"id": "10", "name": "Portal", "coverUrl": "file:///cover.jpg"}],
        emulation={},
    )

    game = payload["games"][0]  # type: ignore[index]
    assert game["title"] == "Portal"
    assert game["continueState"] == "interrupted"
    assert game["action"]["kind"] == "steam-recover"


def test_collection_catalog_unifies_sources_and_enriches_recent_games() -> None:
    catalog = DesktopDashboard._collection_games(  # type: ignore[attr-defined]
        steam_games=[{"id": "10", "name": "Steam Game"}],
        emulation={"platforms": [{"id": "switch", "games": [{"id": "abc", "name": "Emulated"}]}]},
    )
    assert [item["gameRef"] for item in catalog] == ["steam:10", "emulation:abc"]
    playtime = {
        "games": [
            {"gameId": "10", "source": "steam"},
            {"gameId": "abc", "source": "emulation"},
        ]
    }
    DesktopDashboard._enrich_collection_state(  # type: ignore[attr-defined]
        playtime,
        {
            "favorites": ["steam:10"],
            "assignments": [{"gameRef": "emulation:abc", "tagIds": ["retro"]}],
        },
    )
    assert playtime["games"] == [
        {
            "gameId": "10",
            "source": "steam",
            "gameRef": "steam:10",
            "favorite": True,
            "tagIds": [],
        },
        {
            "gameId": "abc",
            "source": "emulation",
            "gameRef": "emulation:abc",
            "favorite": False,
            "tagIds": ["retro"],
        },
    ]


class BrokenFlatpak(FakeFlatpak):
    def status(self, ref: str) -> FlatpakState:
        raise SteamZeroError("E-COMPONENT-DEGRADED", detail="probe quebrada")


def _registry_with_eol_duckstation() -> AdapterRegistry:
    """Registry real com a fonte do DuckStation forçada a EOL.

    O dashboard exibe uma lista fixa de três componentes, então o EOL precisa
    recair sobre um deles. Antes o DuckStation era EOL de verdade e o teste lia
    o manifesto empacotado; ele migrou para o AppImage oficial na Etapa 1, e o
    contrato verificado aqui — componente descontinuado aparece `unsupported`,
    com a ação desabilitada — continua valendo e passa a ser sintetizado.
    """
    import dataclasses

    manifests = []
    for manifest in AdapterRegistry.bundled().list():
        if manifest.id == "duckstation":
            source = dataclasses.replace(manifest.sources[0], end_of_life=True)
            manifest = dataclasses.replace(manifest, sources=(source,))
        manifests.append(manifest)
    return AdapterRegistry(manifests)


def test_dashboard_snapshot_keeps_eol_component_honest(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    flatpak = FakeFlatpak()
    steam = SteamDesktopController(
        which=lambda _command: None,
        running_probe=lambda: False,
        spawn=lambda _argv: None,
    )
    dashboard = DesktopDashboard(
        store_factory=lambda: StateStore(tmp_path / "state.db"),
        flatpak_factory=lambda: flatpak,  # type: ignore[arg-type]
        doctor_runner=lambda: ({"version": "test"}, []),
        steam=steam,
        gameplay=FakeGameplay(),  # type: ignore[arg-type]
        which=lambda command: "/usr/bin/flatpak" if command == "flatpak" else None,
        spawn=lambda _argv: None,
        reduced_motion_probe=lambda: True,
        high_contrast_probe=lambda: True,
        visual_scale_probe=lambda: 1.5,
        registry_factory=_registry_with_eol_duckstation,
    )

    snapshot = dashboard.snapshot(_status())

    components = snapshot["components"]
    assert isinstance(components, list)
    assert [row["id"] for row in components] == ["dolphin", "duckstation", "retroarch"]
    assert {
        row["id"]: (row["state"], row["action"]["kind"], row["action"]["enabled"])
        for row in snapshot["minecraftComponents"]
    } == {
        "minecraft-bedrock": ("missing", "component-plan", True),
        "minecraft-java": ("missing", "component-plan", True),
    }
    assert all(row["profilesCanPrepare"] for row in snapshot["minecraftComponents"])
    duckstation = components[1]
    assert duckstation["state"] == "unsupported"
    assert duckstation["action"]["enabled"] is False
    assert snapshot["doctor"]["state"] == "healthy"
    assert snapshot["accessibility"] == {
        "reducedMotion": True,
        "highContrast": True,
        "visualScale": 1.5,
    }
    assert snapshot["steamGameplay"]["readiness"]["percent"] == 100
    assert snapshot["playtime"]["schemaVersion"] == 1
    assert snapshot["playtime"]["games"] == []
    assert snapshot["libraryHealth"]["state"] == "unchecked"
    assert snapshot["libraryHealth"]["counts"]["unchecked"] == 0
    assert snapshot["emulation"]["schemaVersion"] == 1
    assert snapshot["sync"]["mode"] == "read-only"
    assert snapshot["sync"]["provider"]["configured"] is False
    assert snapshot["sync"]["capabilities"] == {
        "retry": False,
        "cancel": False,
        "resolveConflict": False,
    }
    platform = snapshot["emulation"]["platforms"][0]
    assert platform["id"] == "switch"
    refresh = platform["areaData"]["overview"]["primaryAction"]
    assert refresh == {
        "id": "library.scan",
        "label": "Varrer biblioteca",
        "enabled": True,
        "reason": None,
        "requiresConfirmation": False,
    }
    imports = [card["action"] for card in platform["areaData"]["keysFirmware"]["cards"]]
    assert {action["id"] for action in imports} == {"keys.import", "firmware.import"}
    assert all(action["enabled"] and action["requiresConfirmation"] for action in imports)
    eden = platform["emulators"][0]
    assert eden["sourceState"] == "verified"
    assert eden["action"]["id"] == "emulator.install:eden"


class StubResourceProbe:
    def __init__(self, payload: dict[str, object]) -> None:
        self._payload = payload

    def snapshot(self) -> dict[str, object]:
        return self._payload


def test_dashboard_snapshot_publishes_resource_attribution(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    resources_payload = {
        "schemaVersion": 1,
        "readOnly": True,
        "complete": True,
        "reason": None,
        "classes": [],
        "totals": {
            "attributed": {
                "displayName": "Consumo atribuído",
                "processCount": 1,
                "pssBytes": 1024,
                "swapBytes": 0,
                "processesWithUnknownMemory": 0,
            },
            "unattributable": {
                "displayName": "Não atribuível",
                "processCount": 1,
                "pssBytes": 512,
                "swapBytes": 0,
                "processesWithUnknownMemory": 0,
            },
        },
        "processes": [],
    }
    dashboard = DesktopDashboard(
        store_factory=lambda: StateStore(tmp_path / "state.db"),
        flatpak_factory=lambda: FakeFlatpak(),  # type: ignore[arg-type]
        doctor_runner=lambda: ({"version": "test"}, []),
        steam=SteamDesktopController(
            which=lambda _command: None,
            running_probe=lambda: False,
            spawn=lambda _argv: None,
        ),
        gameplay=FakeGameplay(),  # type: ignore[arg-type]
        which=lambda _command: None,
        spawn=lambda _argv: None,
        reduced_motion_probe=lambda: True,
        high_contrast_probe=lambda: True,
        resources=StubResourceProbe(resources_payload),  # type: ignore[arg-type]
    )
    snapshot = dashboard.snapshot(_status())
    resources = snapshot["resources"]
    assert resources == resources_payload
    assert resources["totals"]["attributed"]["processCount"] == 1
    assert resources["totals"]["unattributable"]["processCount"] == 1


def test_dashboard_unavailable_component_never_looks_installed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    dashboard = DesktopDashboard(
        store_factory=lambda: StateStore(tmp_path / "state.db"),
        flatpak_factory=lambda: BrokenFlatpak(),  # type: ignore[arg-type]
        doctor_runner=lambda: ({"version": "test"}, []),
        steam=SteamDesktopController(
            which=lambda _command: None,
            running_probe=lambda: False,
            spawn=lambda _argv: None,
        ),
        gameplay=FakeGameplay(),  # type: ignore[arg-type]
        which=lambda command: "/usr/bin/flatpak" if command == "flatpak" else None,
        spawn=lambda _argv: None,
        reduced_motion_probe=lambda: True,
        high_contrast_probe=lambda: True,
    )

    snapshot = dashboard.snapshot(_status())
    retroarch = next(row for row in snapshot["components"] if row["id"] == "retroarch")
    assert retroarch["state"] == "attention"
    assert retroarch["statusLabel"] == "Indisponível"
    assert retroarch["action"]["kind"] == "component-plan"
    assert retroarch["action"]["label"] == "Verificar"
    assert retroarch["blockedReason"] == "E-COMPONENT-DEGRADED: probe quebrada"


def test_dashboard_launch_component_uses_injected_which_and_spawn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    source = AdapterRegistry.bundled().get("retroarch").preferred_source("flatpak")
    flatpak = FakeFlatpak(
        {source.ref: FlatpakState(True, source.ref, source.remote, source.version)}
    )
    spawned: list[tuple[str, ...]] = []
    dashboard = DesktopDashboard(
        store_factory=lambda: StateStore(tmp_path / "state.db"),
        flatpak_factory=lambda: flatpak,  # type: ignore[arg-type]
        doctor_runner=lambda: ({"version": "test"}, []),
        steam=SteamDesktopController(
            which=lambda _command: None,
            running_probe=lambda: False,
            spawn=lambda _argv: None,
        ),
        gameplay=FakeGameplay(),  # type: ignore[arg-type]
        which=lambda name: "/usr/bin/flatpak" if name == "flatpak" else None,
        spawn=lambda argv: spawned.append(tuple(argv)) or 0,  # type: ignore[return-value]
        reduced_motion_probe=lambda: True,
        high_contrast_probe=lambda: True,
    )

    result = dashboard.launch_component("retroarch")

    assert result["status"] == "started"
    assert spawned == [("/usr/bin/flatpak", "run", "--user", source.ref)], (
        "launch_component precisa usar o which/spawn injetados, não os reais"
    )


def test_dashboard_action_respects_installable_false(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    dashboard = DesktopDashboard(
        store_factory=lambda: StateStore(tmp_path / "state.db"),
        flatpak_factory=lambda: FakeFlatpak(),  # type: ignore[arg-type]
        doctor_runner=lambda: ({"version": "test"}, []),
        steam=SteamDesktopController(
            which=lambda _command: None,
            running_probe=lambda: False,
            spawn=lambda _argv: None,
        ),
        gameplay=FakeGameplay(),  # type: ignore[arg-type]
        which=lambda command: "/usr/bin/flatpak" if command == "flatpak" else None,
        spawn=lambda _argv: None,
        reduced_motion_probe=lambda: True,
        high_contrast_probe=lambda: True,
    )
    manifest = AdapterRegistry.bundled().get("retroarch")
    lifecycle = MagicMock()
    lifecycle.status.return_value = {
        "id": "retroarch",
        "state": "unavailable",
        "installed": False,
        "installable": False,
        "executor": "none",
        "sourceType": "flatpak",
        "version": None,
        "targetVersion": "1.0.0",
        "origin": None,
        "detail": "sem fonte instalável",
        "endOfLife": False,
    }

    row = dashboard._component_row(manifest, lifecycle, conflicts=False)  # type: ignore[attr-defined]

    assert row["action"]["enabled"] is False, (
        "componente com installable=false não pode oferecer ação habilitada"
    )
    assert row["blockedReason"] == "sem fonte instalável"


def test_sync_snapshot_lists_real_queue_without_inventing_mutations(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    database = tmp_path / "state.db"
    with StateStore(database) as store:
        store.migrate()
        store.save_platform({"id": "switch", "name": "Switch"})
        game_id = ids.new_ulid()
        store.save_game(
            {"id": game_id, "platform_id": "switch", "title": "Example", "state": "ready"}
        )
        save = SavesStore(store).record_save(game_id, b"save")
        store.save_sync_entry(
            {
                "id": "sync-1",
                "save_entry_id": save.id,
                "direction": "upload",
                "state": "conflicted",
            }
        )
    dashboard = DesktopDashboard(
        store_factory=lambda: StateStore(database),
        flatpak_factory=FakeFlatpak,  # type: ignore[arg-type]
        doctor_runner=lambda: ({"version": "test"}, []),
        steam=SteamDesktopController(
            which=lambda _command: None,
            running_probe=lambda: False,
            spawn=lambda _argv: None,
        ),
        gameplay=FakeGameplay(),  # type: ignore[arg-type]
        which=lambda _command: None,
        spawn=lambda _argv: None,
    )

    sync = dashboard.snapshot(_status())["sync"]
    assert sync["state"] == "attention"
    assert sync["items"] == [
        {
            "id": "sync-1",
            "saveEntryId": save.id,
            "gameId": game_id,
            "direction": "upload",
            "state": "conflicted",
            "lastAttempt": None,
            "error": None,
            "conflict": {"preserved": True, "group": None},
        }
    ]
    assert all(value is False for value in sync["capabilities"].values())


def test_gameplay_snapshot_reads_real_manifest_and_capabilities(tmp_path: Path) -> None:
    root = tmp_path / "Steam"
    steamapps = root / "steamapps"
    steamapps.mkdir(parents=True)
    (steamapps / "appmanifest_1091500.acf").write_text(
        '"AppState"\n{\n  "appid" "1091500"\n  "name" "Cyberpunk 2077"\n}\n',
        encoding="utf-8",
    )
    (steamapps / "appmanifest_993090.acf").write_text(
        '"AppState"\n{\n  "appid" "993090"\n  "name" "Lossless Scaling"\n'
        '  "installdir" "Lossless Scaling"\n}\n',
        encoding="utf-8",
    )
    lossless_dir = steamapps / "common" / "Lossless Scaling"
    lossless_dir.mkdir(parents=True)
    (lossless_dir / "Lossless.dll").write_bytes(b"owned fixture")
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemAvailable:       11744000 kB\n", encoding="utf-8")
    available = {"steam", "gamescope", "gamemoderun"}
    controller = SteamGameplayController(
        roots=(root,),
        which=lambda command: f"/usr/bin/{command}" if command in available else None,
        store_factory=lambda: StateStore(tmp_path / "state.db"),
        meminfo=meminfo,
        gamemode_probe=ready_gamemode_probe(),
    )

    snapshot = controller.snapshot(
        {
            "context": {
                "deviceKind": "deck-lcd",
                "displays": [
                    {
                        "name": "eDP-1",
                        "connected": True,
                        "internal": True,
                        "width": 800,
                        "height": 1280,
                        "refreshHz": 60.0,
                    }
                ],
            }
        }
    )

    assert snapshot["games"] == [
        {"id": "1091500", "name": "Cyberpunk 2077", "coverUrl": "", "state": "installed"}
    ]
    assert snapshot["hardware"]["tdpMax"] == 15
    assert snapshot["hardware"]["memoryGb"] == 11.2
    assert snapshot["impact"]["resolution"] == "800x1280"
    assert snapshot["readiness"]["state"] == "ready"
    assert snapshot["readiness"]["measure"]["percent"] == 100
    assert snapshot["lsfgInstaller"]["losslessScalingInstalled"] is True


def test_gameplay_failure_degrades_only_steam_section(tmp_path: Path) -> None:
    dashboard = DesktopDashboard(
        store_factory=lambda: StateStore(tmp_path / "state.db"),
        flatpak_factory=FakeFlatpak,  # type: ignore[arg-type]
        doctor_runner=lambda: ({"version": "test"}, []),
        steam=SteamDesktopController(
            which=lambda _command: None,
            running_probe=lambda: False,
            spawn=lambda _argv: None,
        ),
        gameplay=BrokenGameplay(),  # type: ignore[arg-type]
        which=lambda _command: None,
        spawn=lambda _argv: None,
    )

    snapshot = dashboard.snapshot(_status())

    assert snapshot["steamGameplay"]["truthState"] == "degraded"
    assert snapshot["doctor"]["state"] == "healthy"
    assert len(snapshot["components"]) == 3

    # "Indisponível" não é uma medição de 0%: sem dados, o número desaparece e a
    # superfície diz o que aconteceu e o que fazer em seguida.
    readiness = snapshot["steamGameplay"]["readiness"]
    assert readiness["contractVersion"] == READINESS_CONTRACT_VERSION
    assert readiness["state"] == "unavailable"
    assert readiness["verification"] == "not_applicable"
    assert readiness["basis"] == "none"
    assert readiness["cause"]
    assert readiness["nextAction"]
    measure = readiness["measure"]
    assert measure["percent"] is None
    assert measure["absentReason"] == "missing_data"
    assert measure["numerator"] is None
    assert measure["denominator"] is None


def test_emulation_builder_failure_degrades_only_emulation_section(tmp_path: Path) -> None:
    def broken_builder(**_kwargs: object) -> dict[str, object]:
        raise OSError("provider de emulação indisponível")

    dashboard = DesktopDashboard(
        store_factory=lambda: StateStore(tmp_path / "state.db"),
        flatpak_factory=FakeFlatpak,  # type: ignore[arg-type]
        doctor_runner=lambda: ({"version": "test"}, []),
        steam=SteamDesktopController(
            which=lambda _command: None,
            running_probe=lambda: False,
            spawn=lambda _argv: None,
        ),
        gameplay=FakeGameplay(),  # type: ignore[arg-type]
        emulation_builder=broken_builder,
        which=lambda _command: None,
        spawn=lambda _argv: None,
    )

    snapshot = dashboard.snapshot(_status())

    assert snapshot["emulation"]["truthState"] == "unverified"
    assert snapshot["doctor"]["state"] == "healthy"


def test_gameplay_plan_requires_confirmation_and_persists_policy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    root = tmp_path / "Steam"
    steamapps = root / "steamapps"
    steamapps.mkdir(parents=True)
    (steamapps / "appmanifest_10.acf").write_text(
        '"AppState"\n{\n  "appid" "10"\n  "name" "Counter-Strike"\n}\n',
        encoding="utf-8",
    )
    available = {"steam", "gamescope", "gamemoderun", "mangohud", "mangoapp", "vkbasalt"}
    status = {"context": {"deviceKind": "deck-lcd", "displays": []}}
    payload = {
        "gameId": "10",
        "scope": "game",
        "profile": "balanced",
        "fps": 40,
        "tdp": 10,
        "gpuMode": "auto",
        "gpuClock": None,
        "gamescope": True,
        "gameMode": True,
        "mangoHud": "basic",
        "vkBasalt": "cas",
        "upscaling": "fsr2-quality",
        "frameGeneration": "lsfg-2x",
        "controllerLayout": "official",
    }

    lsfg_manifest = tmp_path / "VkLayer_LS_frame_generation.json"
    lsfg_manifest.write_text("{}", encoding="utf-8")
    controller = SteamGameplayController(
        roots=(root,),
        which=lambda command: f"/usr/bin/{command}" if command in available else None,
        store_factory=lambda: StateStore(tmp_path / "state.db"),
        lsfg_manifests=(lsfg_manifest,),
        vkbasalt_config_root=tmp_path / "vkbasalt",
    )

    plan = controller.plan(payload, status)
    assert plan["blockers"] == []
    with pytest.raises(SteamZeroError, match="plano Steam inválido"):
        controller.apply(str(plan["planId"]), "wrong", status)

    result = controller.apply(str(plan["planId"]), str(plan["confirmToken"]), status)
    assert result["status"] == "saved"
    assert ids.is_ulid(str(result["operationId"]))
    with StateStore(tmp_path / "state.db") as store:
        saved = store.get_profile("steam-gameplay:game:10")
    assert saved is not None
    assert saved["kind"] == "performance"
    assert "controllerLayout" not in str(saved["payload_json"])
    vkbasalt_config = tmp_path / "vkbasalt/10.conf"
    assert "effects = cas" in vkbasalt_config.read_text(encoding="utf-8")
    with StateStore(tmp_path / "state.db") as store:
        controls = store.get_profile("steam-controls:game:10")
    assert controls is not None
    assert controls["kind"] == "controls"
    assert '"layout":"official"' in str(controls["payload_json"])

    changed = dict(payload)
    changed["mangoHud"] = "detailed"
    changed["vkBasalt"] = "off"
    changed_plan = controller.plan(changed, status)
    assert "MangoHud: basic → detailed" in changed_plan["changes"]
    assert "vkBasalt: cas → off" in changed_plan["changes"]
    changed_result = controller.apply(
        str(changed_plan["planId"]), str(changed_plan["confirmToken"]), status
    )
    assert not vkbasalt_config.exists()
    rolled_back = controller.rollback_profile(str(changed_result["operationId"]))
    assert rolled_back["status"] == "rolled-back"
    with StateStore(tmp_path / "state.db") as store:
        restored = store.get_profile("steam-gameplay:game:10")
    assert restored is not None
    assert '"mangoHud":"basic"' in str(restored["payload_json"])
    assert '"vkBasalt":"cas"' in str(restored["payload_json"])
    assert "effects = cas" in vkbasalt_config.read_text(encoding="utf-8")
    with pytest.raises(SteamZeroError, match="indisponível"):
        controller.rollback_profile(str(changed_result["operationId"]))


def test_gameplay_plan_blocks_lsfg_when_vulkan_layer_is_missing(tmp_path: Path) -> None:
    root = tmp_path / "Steam"
    steamapps = root / "steamapps"
    steamapps.mkdir(parents=True)
    (steamapps / "appmanifest_10.acf").write_text(
        '"AppState"\n{\n  "appid" "10"\n  "name" "Counter-Strike"\n}\n',
        encoding="utf-8",
    )
    available = {"steam", "gamescope", "gamemoderun"}
    controller = SteamGameplayController(
        roots=(root,),
        which=lambda command: f"/usr/bin/{command}" if command in available else None,
        store_factory=lambda: StateStore(tmp_path / "state.db"),
        lsfg_manifests=(tmp_path / "missing.json",),
    )

    payload = SteamGameplayController.safe_profile("10")
    payload["frameGeneration"] = "lsfg-3x"
    plan = controller.plan(
        payload,
        {"context": {"deviceKind": "deck-lcd", "displays": []}},
    )

    assert any("LSFG-VK" in blocker for blocker in plan["blockers"])


@pytest.mark.parametrize(
    "field,value",
    [
        ("frameGeneration", "latest"),
        ("controllerLayout", "shell"),
        ("vkBasalt", "custom-shader"),
    ],
)
def test_gameplay_rejects_unknown_rendering_and_controller_values(
    tmp_path: Path, field: str, value: str
) -> None:
    root = tmp_path / "Steam"
    (root / "steamapps").mkdir(parents=True)
    controller = SteamGameplayController(
        roots=(root,),
        which=lambda command: "/usr/bin/steam" if command == "steam" else None,
        store_factory=lambda: StateStore(tmp_path / "state.db"),
    )
    payload = SteamGameplayController.safe_profile("")
    payload[field] = value

    with pytest.raises(SteamZeroError) as error:
        controller.plan(payload, {"context": {"deviceKind": "deck-lcd", "displays": []}})
    assert error.value.code == "E-API-SCHEMA"


def test_gameplay_vkbasalt_requires_per_game_scope_and_capability(tmp_path: Path) -> None:
    root = tmp_path / "Steam"
    steamapps = root / "steamapps"
    steamapps.mkdir(parents=True)
    (steamapps / "appmanifest_10.acf").write_text(
        '"AppState"\n{\n  "appid" "10"\n  "name" "Game"\n}\n',
        encoding="utf-8",
    )
    controller = SteamGameplayController(
        roots=(root,),
        which=lambda command: "/usr/bin/steam" if command == "steam" else None,
        store_factory=lambda: StateStore(tmp_path / "state.db"),
        vkbasalt_config_root=tmp_path / "vkbasalt",
        vkbasalt_manifests=(tmp_path / "missing-vkBasalt.json",),
    )
    payload = SteamGameplayController.safe_profile("10")
    payload["scope"] = "global"
    payload["vkBasalt"] = "smaa"

    plan = controller.plan(payload, {"context": {"deviceKind": "deck-lcd", "displays": []}})

    assert any("exclusivamente" in blocker for blocker in plan["blockers"])
    assert any("não está disponível" in blocker for blocker in plan["blockers"])


def test_gameplay_plan_blocks_missing_runtime_instead_of_simulating_apply(
    tmp_path: Path,
) -> None:
    root = tmp_path / "Steam"
    (root / "steamapps").mkdir(parents=True)
    controller = SteamGameplayController(
        roots=(root,),
        which=lambda command: "/usr/bin/steam" if command == "steam" else None,
        store_factory=lambda: StateStore(tmp_path / "state.db"),
    )
    plan = controller.plan(
        {
            "gameId": "",
            "scope": "global",
            "profile": "performance",
            "fps": 60,
            "tdp": 15,
            "gpuMode": "auto",
            "gpuClock": None,
            "gamescope": True,
            "gameMode": True,
            "mangoHud": "detailed",
            "upscaling": "native",
        },
        {"context": {"deviceKind": "deck-lcd", "displays": []}},
    )

    assert len(plan["blockers"]) == 3
    assert "Gamescope" in plan["blockers"][0]


def test_gameplay_apply_refuses_plan_after_library_changes(tmp_path: Path) -> None:
    root = tmp_path / "Steam"
    steamapps = root / "steamapps"
    steamapps.mkdir(parents=True)
    manifest = steamapps / "appmanifest_10.acf"
    manifest.write_text(
        '"AppState"\n{\n  "appid" "10"\n  "name" "Counter-Strike"\n}\n',
        encoding="utf-8",
    )
    available = {"steam", "gamescope", "gamemoderun"}
    controller = SteamGameplayController(
        roots=(root,),
        which=lambda command: f"/usr/bin/{command}" if command in available else None,
        store_factory=lambda: StateStore(tmp_path / "state.db"),
    )
    status = {"context": {"deviceKind": "deck-lcd", "displays": []}}
    plan = controller.plan(
        {
            "gameId": "10",
            "scope": "game",
            "profile": "economy",
            "fps": 30,
            "tdp": 7,
            "gpuMode": "auto",
            "gpuClock": None,
            "gamescope": True,
            "gameMode": True,
            "mangoHud": "off",
            "upscaling": "native",
        },
        status,
    )
    manifest.unlink()

    with pytest.raises(SteamZeroError) as error:
        controller.apply(str(plan["planId"]), str(plan["confirmToken"]), status)
    assert error.value.code == "E-TX-STALE-PLAN"


def _refuses_to_build(*_args: object, **_kwargs: object) -> None:
    """Simula ambiente sem transmissão: construir o orquestrador falha."""
    raise OSError("sem compositor de captura")


def test_component_apply_and_job_controls_use_async_component_service(
    tmp_path: Path,
) -> None:
    component_jobs = MagicMock()
    component_jobs.start.return_value = {"jobId": "component-job", "state": "queued"}
    component_jobs.get.side_effect = lambda job_id: (
        {"jobId": job_id, "state": "running"} if job_id == "component-job" else None
    )
    component_jobs.cancel.return_value = {
        "jobId": "component-job",
        "state": "running",
        "rawState": "cancelling",
    }
    component_jobs.retry.return_value = {
        "jobId": "component-retry",
        "state": "queued",
    }
    component_jobs.list.return_value = [
        {"jobId": "component-job", "state": "running"},
    ]
    emulation = MagicMock()
    emulation.get_job_status.return_value = {"jobId": "emulation-job", "state": "running"}
    emulation.cancel_job.return_value = {"jobId": "emulation-job", "state": "cancelled"}
    emulation.retry_job.return_value = {"jobId": "emulation-retry", "state": "queued"}
    emulation.list_jobs.return_value = [
        {"jobId": "component-job", "state": "running"},
        {"jobId": "emulation-job", "state": "running"},
    ]
    dashboard = DesktopDashboard(
        store_factory=lambda: StateStore(tmp_path / "state.db"),
        component_jobs=component_jobs,
        emulation=emulation,
    )

    assert dashboard.apply_component("plan", "token") == {
        "jobId": "component-job",
        "state": "queued",
    }
    assert dashboard.get_emulation_job_status("component-job") == {
        "jobId": "component-job",
        "state": "running",
    }
    assert dashboard.cancel_emulation_job("component-job")["rawState"] == "cancelling"
    assert dashboard.retry_emulation_job("component-job")["jobId"] == "component-retry"
    assert dashboard.get_emulation_job_status("emulation-job") == {
        "jobId": "emulation-job",
        "state": "running",
    }
    assert dashboard.cancel_emulation_job("emulation-job")["state"] == "cancelled"
    assert dashboard.retry_emulation_job("emulation-job")["jobId"] == "emulation-retry"
    assert dashboard.list_emulation_jobs() == [
        {"jobId": "component-job", "state": "running"},
        {"jobId": "emulation-job", "state": "running"},
    ]

    component_jobs.start.assert_called_once_with("plan", "token")
    component_jobs.cancel.assert_called_once_with("component-job")
    component_jobs.retry.assert_called_once_with("component-job")
    component_jobs.list.assert_called_once_with()
    emulation.get_job_status.assert_called_once_with("emulation-job")
    emulation.cancel_job.assert_called_once_with("emulation-job")
    emulation.retry_job.assert_called_once_with("emulation-job")
    emulation.list_jobs.assert_called_once_with()


class TestCastDashboardIntegration:
    """Testes de integração entre DesktopDashboard e CastOrchestrator."""

    @pytest.fixture
    def mock_cast(self) -> MagicMock:
        cast = MagicMock(spec=CastOrchestrator)
        cast.discover_receivers.return_value = [{"receiverId": "tv-sala", "name": "TV Sala"}]
        cast.pair_receiver.return_value = True
        cast.start_stream.return_value = {"started": True, "receiverId": "tv-sala"}
        cast.session_status.return_value = {"state": "streaming", "receiverId": "tv-sala"}
        cast.active_sessions.return_value = [
            {"sessionId": "sess-1", "receiverId": "tv-sala", "state": "streaming"}
        ]
        return cast

    def test_cast_section_is_unavailable_when_the_orchestrator_cannot_be_built(
        self, tmp_path: Path, monkeypatch
    ) -> None:  # type: ignore[no-untyped-def]
        monkeypatch.setattr(module, "CastOrchestrator", _refuses_to_build)
        dashboard = DesktopDashboard(
            store_factory=lambda: StateStore(tmp_path / "state.db"),
            flatpak_factory=lambda: MagicMock(),
            doctor_runner=lambda: ({"version": "test"}, []),
            which=lambda _: None,
            spawn=lambda _argv: None,
        )
        snapshot = dashboard.snapshot({"context": {"deviceKind": "deck-lcd"}})
        cast = snapshot.get("cast", {})
        assert cast.get("state") == "unavailable"
        assert cast.get("detail") is not None

    def test_cast_section_is_available_when_orchestrator_configured(
        self, tmp_path: Path, mock_cast: MagicMock
    ) -> None:
        dashboard = DesktopDashboard(
            cast_orchestrator=mock_cast,
            store_factory=lambda: StateStore(tmp_path / "state.db"),
            flatpak_factory=lambda: MagicMock(),
            doctor_runner=lambda: ({"version": "test"}, []),
            which=lambda _: None,
            spawn=lambda _argv: None,
        )
        snapshot = dashboard.snapshot({"context": {"deviceKind": "deck-lcd"}})
        cast = snapshot.get("cast", {})
        assert cast.get("state") == "available"
        assert cast.get("status") == {"state": "streaming", "receiverId": "tv-sala"}
        assert len(cast.get("activeSessions", [])) == 1

    def test_cast_section_degrades_on_orchestrator_error(
        self, tmp_path: Path, mock_cast: MagicMock
    ) -> None:
        mock_cast.session_status.side_effect = RuntimeError("connection lost")
        dashboard = DesktopDashboard(
            cast_orchestrator=mock_cast,
            store_factory=lambda: StateStore(tmp_path / "state.db"),
            flatpak_factory=lambda: MagicMock(),
            doctor_runner=lambda: ({"version": "test"}, []),
            which=lambda _: None,
            spawn=lambda _argv: None,
        )
        snapshot = dashboard.snapshot({"context": {"deviceKind": "deck-lcd"}})
        cast = snapshot.get("cast", {})
        assert cast.get("state") == "degraded"
        assert "connection lost" in cast.get("detail", "")

    def test_cast_discover_delegates_to_orchestrator(
        self, tmp_path: Path, mock_cast: MagicMock
    ) -> None:
        dashboard = DesktopDashboard(
            cast_orchestrator=mock_cast,
            store_factory=lambda: StateStore(tmp_path / "state.db"),
            flatpak_factory=lambda: MagicMock(),
            doctor_runner=lambda: ({"version": "test"}, []),
            which=lambda _: None,
            spawn=lambda _argv: None,
        )
        receivers = dashboard.cast_discover(timeout_ms=3000)
        mock_cast.discover_receivers.assert_called_once_with(timeout_ms=3000)
        assert receivers == [{"receiverId": "tv-sala", "name": "TV Sala"}]

    def test_cast_pair_delegates_to_orchestrator(
        self, tmp_path: Path, mock_cast: MagicMock
    ) -> None:
        dashboard = DesktopDashboard(
            cast_orchestrator=mock_cast,
            store_factory=lambda: StateStore(tmp_path / "state.db"),
            flatpak_factory=lambda: MagicMock(),
            doctor_runner=lambda: ({"version": "test"}, []),
            which=lambda _: None,
            spawn=lambda _argv: None,
        )
        result = dashboard.cast_pair("tv-sala", pin="1234")
        mock_cast.pair_receiver.assert_called_once()
        args, kwargs = mock_cast.pair_receiver.call_args
        assert args == ("tv-sala",)
        assert "pin" in kwargs
        secret = kwargs["pin"]
        assert secret is not None
        assert secret.reveal() == "1234"
        assert result == {"paired": True, "receiverId": "tv-sala"}

    def test_cast_start_delegates_to_orchestrator(
        self, tmp_path: Path, mock_cast: MagicMock
    ) -> None:
        dashboard = DesktopDashboard(
            cast_orchestrator=mock_cast,
            store_factory=lambda: StateStore(tmp_path / "state.db"),
            flatpak_factory=lambda: MagicMock(),
            doctor_runner=lambda: ({"version": "test"}, []),
            which=lambda _: None,
            spawn=lambda _argv: None,
        )
        consent = CaptureConsent(granted=True, scope="window", audio=False)
        result = dashboard.cast_start(
            "tv-sala",
            profile_id="game",
            mode="mirror",
            consent=consent,
        )
        mock_cast.start_stream.assert_called_once_with(
            "tv-sala",
            profile_id="game",
            mode="mirror",
            consent=consent,
        )
        assert result == {"started": True, "receiverId": "tv-sala"}

    def test_cast_stop_delegates_to_orchestrator(
        self, tmp_path: Path, mock_cast: MagicMock
    ) -> None:
        dashboard = DesktopDashboard(
            cast_orchestrator=mock_cast,
            store_factory=lambda: StateStore(tmp_path / "state.db"),
            flatpak_factory=lambda: MagicMock(),
            doctor_runner=lambda: ({"version": "test"}, []),
            which=lambda _: None,
            spawn=lambda _argv: None,
        )
        result = dashboard.cast_stop()
        mock_cast.stop_stream.assert_called_once_with()
        assert result == {"stopped": True}

    def test_cast_status_delegates_to_orchestrator(
        self, tmp_path: Path, mock_cast: MagicMock
    ) -> None:
        dashboard = DesktopDashboard(
            cast_orchestrator=mock_cast,
            store_factory=lambda: StateStore(tmp_path / "state.db"),
            flatpak_factory=lambda: MagicMock(),
            doctor_runner=lambda: ({"version": "test"}, []),
            which=lambda _: None,
            spawn=lambda _argv: None,
        )
        result = dashboard.cast_status()
        mock_cast.session_status.assert_called_once_with()
        assert result == {"state": "streaming", "receiverId": "tv-sala"}

    def test_cast_sessions_delegates_to_orchestrator(
        self, tmp_path: Path, mock_cast: MagicMock
    ) -> None:
        dashboard = DesktopDashboard(
            cast_orchestrator=mock_cast,
            store_factory=lambda: StateStore(tmp_path / "state.db"),
            flatpak_factory=lambda: MagicMock(),
            doctor_runner=lambda: ({"version": "test"}, []),
            which=lambda _: None,
            spawn=lambda _argv: None,
        )
        result = dashboard.cast_sessions()
        mock_cast.active_sessions.assert_called_once_with()
        assert len(result) == 1

    def test_cast_methods_raise_when_the_orchestrator_cannot_be_built(
        self, tmp_path: Path, monkeypatch
    ) -> None:  # type: ignore[no-untyped-def]
        """Contrato alterado em 2026-08-12 (G41).

        Antes este teste construía o dashboard SEM injetar orquestrador e
        afirmava indisponibilidade — congelando como correto exatamente o estado
        que era a produção quebrada: nenhum caminho real construía um, e a
        transmissão nunca funcionou. A indisponibilidade continua sendo contrato,
        mas agora tem a premissa certa: ela vale quando CONSTRUIR falha.
        """
        monkeypatch.setattr(module, "CastOrchestrator", _refuses_to_build)
        dashboard = DesktopDashboard(
            store_factory=lambda: StateStore(tmp_path / "state.db"),
            flatpak_factory=lambda: MagicMock(),
            doctor_runner=lambda: ({"version": "test"}, []),
            which=lambda _: None,
            spawn=lambda _argv: None,
        )
        with pytest.raises(SteamZeroError) as exc:
            dashboard.cast_pair("tv-sala")
        assert exc.value.code == "E-CAST-UNAVAILABLE"

        with pytest.raises(SteamZeroError) as exc:
            dashboard.cast_start("tv-sala")
        assert exc.value.code == "E-CAST-UNAVAILABLE"

        with pytest.raises(SteamZeroError) as exc:
            dashboard.cast_stop()
        assert exc.value.code == "E-CAST-UNAVAILABLE"

    def test_cast_discover_returns_empty_when_the_orchestrator_cannot_be_built(
        self, tmp_path: Path, monkeypatch
    ) -> None:  # type: ignore[no-untyped-def]
        monkeypatch.setattr(module, "CastOrchestrator", _refuses_to_build)
        dashboard = DesktopDashboard(
            store_factory=lambda: StateStore(tmp_path / "state.db"),
            flatpak_factory=lambda: MagicMock(),
            doctor_runner=lambda: ({"version": "test"}, []),
            which=lambda _: None,
            spawn=lambda _argv: None,
        )
        assert dashboard.cast_discover() == []

    def test_cast_sessions_returns_empty_when_the_orchestrator_cannot_be_built(
        self, tmp_path: Path, monkeypatch
    ) -> None:  # type: ignore[no-untyped-def]
        monkeypatch.setattr(module, "CastOrchestrator", _refuses_to_build)
        dashboard = DesktopDashboard(
            store_factory=lambda: StateStore(tmp_path / "state.db"),
            flatpak_factory=lambda: MagicMock(),
            doctor_runner=lambda: ({"version": "test"}, []),
            which=lambda _: None,
            spawn=lambda _argv: None,
        )
        assert dashboard.cast_sessions() == []

    def test_cast_status_returns_unavailable_when_the_orchestrator_cannot_be_built(
        self, tmp_path: Path, monkeypatch
    ) -> None:  # type: ignore[no-untyped-def]
        monkeypatch.setattr(module, "CastOrchestrator", _refuses_to_build)
        dashboard = DesktopDashboard(
            store_factory=lambda: StateStore(tmp_path / "state.db"),
            flatpak_factory=lambda: MagicMock(),
            doctor_runner=lambda: ({"version": "test"}, []),
            which=lambda _: None,
            spawn=lambda _argv: None,
        )
        result = dashboard.cast_status()
        assert result.get("state") == "unavailable"


def test_dashboard_snapshot_includes_touch_mode_from_profile(tmp_path: Path) -> None:
    dashboard = DesktopDashboard(
        store_factory=lambda: StateStore(tmp_path / "state.db"),
        flatpak_factory=FakeFlatpak,  # type: ignore[arg-type]
        doctor_runner=lambda: ({"version": "test"}, []),
        steam=SteamDesktopController(
            which=lambda _command: None,
            running_probe=lambda: False,
            spawn=lambda _argv: None,
        ),
        gameplay=FakeGameplay(),  # type: ignore[arg-type]
        which=lambda _command: None,
        spawn=lambda _argv: None,
    )

    status = {
        "context": {"capabilities": [], "conflicts": []},
        "current": {"profile": {"touchMode": True}},
    }
    snapshot = dashboard.snapshot(status)
    assert snapshot["touchMode"] is True


class TestPublishingSteamZeroToTheBigPicture:
    """A linha que expõe o atalho da propria central na tela Steam.

    Fica ali, e nao por jogo, porque publica a INTERFACE — nao um destino. E o
    que faz o Big Picture virar porta de entrada, como em ES-DE ou RetroFE.
    """

    class _Shortcuts:
        def __init__(self, modes: set[str] | Exception) -> None:
            self._modes = modes

        def managed_frontend_mode_ids(self) -> set[str]:
            if isinstance(self._modes, Exception):
                raise self._modes
            return self._modes

    @staticmethod
    def _row(modes: set[str] | Exception) -> dict[str, object]:
        dashboard = DesktopDashboard()
        try:
            dashboard._emulation._shortcuts = (  # type: ignore[assignment]
                TestPublishingSteamZeroToTheBigPicture._Shortcuts(modes)
            )
            return dashboard._frontend_shortcut_row()
        finally:
            # Sem isto o read model deixa recurso de thread aberto e a suíte
            # passa a acumular ResourceWarning por teste.
            dashboard.close_request_context()

    def test_the_button_offers_publishing_when_absent(self) -> None:
        row = self._row(set())
        action = row["action"]
        assert isinstance(action, dict)
        assert row["statusLabel"] == "Não publicado"
        assert action["selected"] is True, "o botao precisa PUBLICAR quando nao ha atalho"
        assert action["enabled"] is True

    def test_the_button_offers_removal_when_present(self) -> None:
        """A metade que pega o defeito real.

        Conferir so o estado "nao publicado" passaria com o botao travado em
        publicar — e reaplicar seria no-op, entao ninguem notaria que remover
        nunca funcionou.
        """
        row = self._row({"central"})
        action = row["action"]
        assert isinstance(action, dict)
        assert row["statusLabel"] == "Publicado"
        assert action["selected"] is False, "o botao precisa REMOVER quando ja ha atalho"

    def test_an_unreadable_shortcuts_file_degrades_instead_of_breaking(self) -> None:
        """AGENTS.md §8: falha degrada, nunca trava.

        Um `shortcuts.vdf` ilegivel e problema da integracao com a Steam, nao da
        central; derrubar a tela inteira por causa dele seria desproporcional.
        """
        row = self._row(SteamZeroError("E-COMPONENT-DEGRADED", detail="ilegível"))
        action = row["action"]
        assert isinstance(action, dict)
        assert row["statusLabel"] == "Não publicado"
        assert action["enabled"] is True, "degradar nao pode tirar a acao do usuario"
        assert "não foi possível ler" in str(row["detail"]).lower()


class TestTheCastOrchestratorExistsInProduction:
    """G41: a transmissao inteira estava morta por falta de INSTANCIA.

    `self._cast` so recebia valor por injecao, usada apenas nos testes. Nenhum
    caminho de producao construia um orquestrador, entao toda chamada via `None`
    e a tela respondia "Orquestrador nao configurado" para sempre. Nao faltava
    configuracao — faltava construir.
    """

    def test_cast_is_available_without_injection(self, monkeypatch) -> None:  # type: ignore[no-untyped-def]
        """A ascercao que pega o defeito.

        Testar com orquestrador injetado passava — e passou, por todo esse
        tempo. O que nao passa e exigir que a producao, SEM injecao, tenha um.
        """
        dashboard = DesktopDashboard()
        try:
            assert dashboard.cast_status()["state"] != "unavailable"
            assert dashboard.cast_sessions() == []
        finally:
            dashboard.close_request_context()

    def test_the_orchestrator_is_not_built_at_construction(self, monkeypatch) -> None:  # type: ignore[no-untyped-def]
        """Construir dispara `_reconcile`, que encerra sessoes orfas.

        Isso pertence a quem consulta a transmissao, nao a quem instancia o
        dashboard: uma fixture nao pode derrubar sessao de ninguem.
        """
        from steamzero.adapters import desktop_dashboard as module

        built: list[int] = []
        monkeypatch.setattr(
            module, "CastOrchestrator", lambda *a, **k: built.append(1) or MagicMock()
        )
        dashboard = DesktopDashboard()
        try:
            assert built == [], "instanciar o dashboard nao pode construir o orquestrador"
            dashboard.cast_sessions()
            assert built == [1], "a primeira consulta constroi"
            dashboard.cast_sessions()
            assert built == [1], "a segunda reaproveita"
        finally:
            dashboard.close_request_context()

    def test_a_failing_orchestrator_degrades_instead_of_breaking(self, monkeypatch) -> None:  # type: ignore[no-untyped-def]
        """AGENTS.md §8: sem transmissao a central continua utilizavel."""
        from steamzero.adapters import desktop_dashboard as module

        def explode(*_args: object, **_kwargs: object) -> None:
            raise OSError("sem compositor")

        monkeypatch.setattr(module, "CastOrchestrator", explode)
        dashboard = DesktopDashboard()
        try:
            assert dashboard.cast_status()["state"] == "unavailable"
            assert dashboard.cast_discover(10) == []
            with pytest.raises(SteamZeroError, match="indisponível"):
                dashboard.cast_pair("qualquer")
        finally:
            dashboard.close_request_context()


def test_theme_runtime_model_projects_catalog_media_and_redacts_launch_path() -> None:
    dashboard = DesktopDashboard.__new__(DesktopDashboard)
    dashboard._last_emulation = {
        "editorialPlatforms": [
            {
                "id": "snes",
                "name": "Super Nintendo",
                "state": "ready",
                "statusLabel": "Jogos inventariados",
                "games": [
                    {
                        "id": "game-1",
                        "name": "Super Metroid",
                        "path": "/roms/secret.sfc",
                        "coverUrl": "file:///art/cover.png",
                        "heroUrl": "file:///art/fanart.png",
                        "genre": "Ação",
                        "year": 1994,
                    }
                ],
            }
        ]
    }

    model = dashboard._theme_runtime_model("snes")

    assert model["selected"]["name"] == "Super Metroid"
    assert model["selected"]["coverUrl"] == "file:///art/cover.png"
    assert model["system"] == {
        "id": "snes",
        "name": "Super Nintendo",
        "label": "Super Nintendo",
    }
    assert "path" not in model["selected"]
    assert model["actions"] == ["Selecionar", "Detalhes", "Jogar"]
