# SPDX-License-Identifier: GPL-3.0-or-later
"""Bridge QML: loopback, token, allowlist e confirmação do plano."""

from __future__ import annotations

import json
import queue
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, cast

import pytest

from steamzero.adapters import desktop_ui
from steamzero.adapters.desktop_dashboard import DesktopDashboard
from steamzero.adapters.desktop_ui import DesktopControlServer
from steamzero.adapters.emulation import EmulationController, SessionSecretStore
from steamzero.adapters.flatpak import FlatpakState
from steamzero.core.state import StateStore
from steamzero.domain.desktop import (
    DesktopConflictAction,
    DesktopContext,
    DisplayState,
    ExperienceCoordinator,
)
from steamzero.ports import CaptureConsent


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ("Qml Runtime 6.11.1", True),
        ("Qml Runtime 6.5.0", True),
        ("Qml Runtime 6.4.2", False),
        ("versão desconhecida", False),
    ],
)
def test_quick_effects_capability_follows_qt_runtime(
    monkeypatch: pytest.MonkeyPatch, output: str, expected: bool
) -> None:
    completed = desktop_ui.subprocess.CompletedProcess(
        args=["qml6", "--version"], returncode=0, stdout=output, stderr=""
    )
    monkeypatch.setattr(desktop_ui.subprocess, "run", lambda *_args, **_kwargs: completed)
    assert desktop_ui._qml_supports_quick_effects("/usr/bin/qml6") is expected


def test_quick_effects_probe_failure_degrades_without_blocking_ui(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_probe(*_args: object, **_kwargs: object) -> None:
        raise OSError("runtime indisponível durante a sonda")

    monkeypatch.setattr(desktop_ui.subprocess, "run", fail_probe)
    assert desktop_ui._qml_supports_quick_effects("/usr/bin/qml6") is False


class Context:
    def snapshot(self) -> DesktopContext:
        return DesktopContext(
            "deck-lcd",
            "wayland",
            (DisplayState("eDP-1", True, True, 800, 1280, 60.0, 1.35),),
            False,
            False,
            False,
            frozenset(),
        )


class ConflictContext:
    def __init__(self) -> None:
        self.value = DesktopContext(
            "deck-lcd",
            "wayland",
            (DisplayState("eDP-1", True, True, 800, 1280, 60.0, 1.35),),
            False,
            False,
            False,
            frozenset(),
            ("controlador externo ativo: test-mode-watcher.service",),
        )

    def snapshot(self) -> DesktopContext:
        return self.value


class ConflictResolver:
    def __init__(self, context: ConflictContext) -> None:
        self.context = context
        self.calls = 0

    def actions(self, context: DesktopContext) -> tuple[DesktopConflictAction, ...]:
        if not context.conflicts:
            return ()
        return (
            DesktopConflictAction(
                "release-test-watcher",
                "test-mode-watcher.service",
                "user",
                "Desativar watcher de teste",
                False,
                (("systemctl", "--user", "stop", "test-mode-watcher.service"),),
            ),
        )

    def release(self, action: DesktopConflictAction) -> dict[str, object]:
        self.calls += 1
        self.context.value = DesktopContext(**{**self.context.value.__dict__, "conflicts": ()})
        return {"stopped": True, "disabled": True}


class BrokenContext:
    def snapshot(self) -> DesktopContext:
        raise RuntimeError("falha inesperada simulada")


class FakeSecretStore(SessionSecretStore):
    """Cofre estritamente em memória para atravessar a bridge sem credenciais reais."""


class FakeFlatpak:
    """Porta read-only: a bridge de teste nunca consulta o Flatpak do host."""

    @staticmethod
    def status(ref: str) -> FlatpakState:
        return FlatpakState(False, ref)


@pytest.mark.parametrize(
    ("backend", "expected"), [(None, "software"), ("vulkan", "software"), ("opengl", "opengl")]
)
def test_ui_bootstrap_does_not_put_snapshot_in_process_arguments(
    monkeypatch: pytest.MonkeyPatch, backend: str | None, expected: str
) -> None:
    argv: list[str] = []
    launch_env: dict[str, str] = {}

    class Coordinator:
        def status(self) -> dict[str, object]:
            raise AssertionError("status deve ser obtido pela bridge após o QML iniciar")

    class Server:
        server_port = 43210
        timeout = 0.0

        def __init__(self, *_args: object) -> None:
            pass

        def handle_request(self) -> None:
            raise AssertionError("processo de teste já terminou")

        def server_close(self) -> None:
            pass

    class Process:
        returncode = 0

        def poll(self) -> int:
            return 0

    def popen(command: list[str], **kwargs: object) -> Process:
        argv.extend(command)
        environment = kwargs.get("env")
        assert isinstance(environment, dict)
        launch_env.update({str(key): str(value) for key, value in environment.items()})
        return Process()

    monkeypatch.setenv("QT_QUICK_BACKEND", "hostile-host-default")
    if backend is None:
        monkeypatch.delenv("STEAMZERO_DESKTOP_QT_QUICK_BACKEND", raising=False)
    else:
        monkeypatch.setenv("STEAMZERO_DESKTOP_QT_QUICK_BACKEND", backend)
    monkeypatch.setattr(desktop_ui.shutil, "which", lambda _name: "/usr/bin/qml6")
    monkeypatch.setattr(desktop_ui, "DesktopDashboard", lambda: object())
    monkeypatch.setattr(desktop_ui, "DesktopControlServer", Server)
    monkeypatch.setattr(desktop_ui, "_qml_supports_quick_effects", lambda _executable: True)
    monkeypatch.setattr(desktop_ui.subprocess, "Popen", popen)

    assert desktop_ui.launch_desktop_ui(Coordinator()) == 0  # type: ignore[arg-type]
    assert "--steamzero-status" not in argv
    assert argv[0] == "/usr/bin/qml6"
    assert "--steamzero-api" in argv
    assert "--steamzero-token" in argv
    assert "--steamzero-qtquick-effects" in argv
    assert sum(len(value) for value in argv) < 4096
    assert launch_env["QT_QUICK_BACKEND"] == expected


class FakeDashboard:
    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.asset_recipe_kwargs: dict[str, object] = {}

    def snapshot(self, _status: dict[str, object]) -> dict[str, object]:
        return {
            "components": [{"id": "dolphin"}],
            "steam": [{"id": "steam-client"}],
            "steamGameplay": {"games": [{"id": "10"}]},
        }

    def plan_component(self, component_id: str, action: str) -> dict[str, object]:
        self.calls.append(("plan", component_id, action))
        return {"planId": "component-plan", "confirmToken": "confirm"}

    def apply_component(self, plan_id: str, confirm_token: str) -> dict[str, object]:
        self.calls.append(("apply", plan_id, confirm_token))
        return {"jobId": "component-job", "state": "queued"}

    def launch_component(self, component_id: str) -> dict[str, object]:
        self.calls.append(("launch", component_id))
        return {"status": "started"}

    def editor_edit_asset_recipe(
        self, session_id: str, op: str, **kwargs: object
    ) -> dict[str, object]:
        self.asset_recipe_kwargs = dict(kwargs)
        self.calls.append(
            (
                "asset-recipe-edit",
                session_id,
                op,
                str(kwargs.get("recipe", "")),
                str(kwargs.get("node_type", "")),
                str(kwargs.get("field_name", "")),
                str(kwargs.get("value", "")),
            )
        )
        return {"accepted": True, "op": op}

    def component_operation_history(self, component_id: str) -> dict[str, object]:
        self.calls.append(("component-history", component_id))
        return {"componentId": component_id, "operations": [], "count": 0}

    def plan_component_rollback(self, component_id: str, operation_id: str) -> dict[str, object]:
        self.calls.append(("component-rollback-plan", component_id, operation_id))
        return {"planId": "rollback-plan", "confirmToken": "rollback-confirm"}

    def apply_component_rollback(self, plan_id: str, confirm_token: str) -> dict[str, object]:
        self.calls.append(("component-rollback-apply", plan_id, confirm_token))
        return {"status": "rolled-back"}

    def list_components(self) -> list[dict[str, object]]:
        self.calls.append(("component-list",))
        return [{"id": "dolphin", "state": "installed"}]

    def component_status(self, component_id: str) -> dict[str, object]:
        self.calls.append(("component-status", component_id))
        return {"id": component_id, "state": "installed"}

    def verify_component(self, component_id: str) -> dict[str, object]:
        self.calls.append(("component-verify", component_id))
        return {"id": component_id, "state": "installed", "verified": True}

    def component_capability_matrix(self) -> dict[str, object]:
        self.calls.append(("component-matrix",))
        return {"components": [{"componentId": "dolphin", "capabilities": ["verify"]}]}

    def component_open_config_matrix(self) -> dict[str, object]:
        self.calls.append(("component-open-config-matrix",))
        return {"decisions": [{"componentId": "dolphin", "strategy": "main-ui"}], "count": 1}

    def component_recovery_inspect(self) -> dict[str, object]:
        self.calls.append(("component-recovery-inspect",))
        return {"operations": [], "count": 0}

    def plan_component_recovery(self) -> dict[str, object]:
        self.calls.append(("component-recovery-plan",))
        return {"planId": "recovery-plan", "confirmToken": "recovery-confirm"}

    def apply_component_recovery(self, plan_id: str, confirm_token: str) -> dict[str, object]:
        self.calls.append(("component-recovery-apply", plan_id, confirm_token))
        return {"status": "ok", "operations": []}

    def bios_status(self, platform_id: str | None = None) -> dict[str, object]:
        assert platform_id is None
        self.calls.append(("bios-status",))
        return {
            "entries": [{"id": "ps2-rom", "platformId": "ps2", "required": True, "present": False}]
        }

    def bios_audit(self) -> dict[str, object]:
        self.calls.append(("bios-audit",))
        return {"status": "ok", "issues": []}

    def bios_source_selector(self) -> dict[str, object]:
        self.calls.append(("bios-sources",))
        # Este identificador é interno ao dashboard. A bridge deve substituí-lo
        # por um handle efêmero antes de devolvê-lo ao cliente.
        return {"sources": [{"sourceId": "dashboard-source", "label": "~/Emulation/bios"}]}

    def bios_scan_selected(self, source_id: str) -> dict[str, object]:
        self.calls.append(("bios-scan", source_id))
        assert source_id == "dashboard-source"
        return {"scanId": "bios-scan-1", "examined": 1, "candidates": []}

    def bios_scan_status(self, scan_id: str) -> dict[str, object]:
        self.calls.append(("bios-scan-status", scan_id))
        return {"scanId": scan_id, "examined": 1, "candidates": []}

    def bios_import_plan(
        self, scan_id: str, selection: list[str] | None = None
    ) -> dict[str, object]:
        self.calls.append(("bios-import-plan", scan_id, *(selection or [])))
        return {"planId": "bios-import-plan", "confirmToken": "bios-import-confirm"}

    def bios_import_apply(self, plan_id: str, confirm_token: str) -> dict[str, object]:
        self.calls.append(("bios-import-apply", plan_id, confirm_token))
        return {"operationId": "bios-operation", "status": "applied"}

    def plan_bios_import_rollback(self, operation_id: str) -> dict[str, object]:
        self.calls.append(("bios-rollback-plan", operation_id))
        return {"planId": "bios-rollback-plan", "confirmToken": "bios-rollback-confirm"}

    def apply_bios_import_rollback(self, plan_id: str, confirm_token: str) -> dict[str, object]:
        self.calls.append(("bios-rollback-apply", plan_id, confirm_token))
        return {"operationId": "bios-operation", "status": "rolled-back"}

    def plan_emulation_emulator(self, emulator_id: str, action: str) -> dict[str, object]:
        self.calls.append(("emulation-emulator-plan", emulator_id, action))
        return {"planId": "emulator-plan", "confirmToken": "emulator-confirm"}

    def apply_emulation_emulator(self, plan_id: str, confirm_token: str) -> dict[str, object]:
        self.calls.append(("emulation-emulator-apply", plan_id, confirm_token))
        return {"status": "committed"}

    def launch_emulation_emulator(self, emulator_id: str) -> dict[str, object]:
        self.calls.append(("emulation-emulator-launch", emulator_id))
        return {"status": "started"}

    def stop_emulation_emulator(self, emulator_id: str) -> dict[str, object]:
        self.calls.append(("emulation-emulator-stop", emulator_id))
        return {"status": "stopping"}

    def launch_emulation_game(self, game_id: str) -> dict[str, object]:
        self.calls.append(("emulation-game-launch", game_id))
        return {"status": "started", "gameId": game_id}

    def launch_cloud_platform(self, platform_id: str) -> dict[str, object]:
        self.calls.append(("cloud-launch", platform_id))
        return {"status": "started", "platformId": platform_id}

    def plan_emulation_action(self, payload: dict[str, object]) -> dict[str, object]:
        self.calls.append(("emulation-action-plan", str(payload["actionId"])))
        return {"planId": "emulation-plan", "confirmToken": "emulation-confirm"}

    def apply_emulation_action(self, plan_id: str, confirm_token: str) -> dict[str, object]:
        self.calls.append(("emulation-action-apply", plan_id, confirm_token))
        return {"status": "committed"}

    def rollback_emulation_action(self, operation_id: str) -> dict[str, object]:
        self.calls.append(("emulation-action-rollback", operation_id))
        return {"status": "rolled-back"}

    def scan_emulation_library(self) -> dict[str, object]:
        self.calls.append(("emulation-library-scan",))
        return {"status": "scanned", "games": 2}

    def list_emulation_jobs(self) -> list[dict[str, object]]:
        self.calls.append(("emulation-jobs-list",))
        return [{"jobId": "job-1", "state": "running"}]

    def cancel_emulation_job(self, job_id: str) -> dict[str, object]:
        self.calls.append(("emulation-job-cancel", job_id))
        return {"jobId": job_id, "state": "cancelled"}

    def retry_emulation_job(self, job_id: str) -> dict[str, object]:
        self.calls.append(("emulation-job-retry", job_id))
        return {"jobId": "job-2", "retryOf": job_id, "state": "succeeded"}

    def open_steam(self, target: str) -> dict[str, object]:
        self.calls.append(("steam", target))
        return {"status": "started", "target": target}

    def launch_steam_game(self, game_id: str) -> dict[str, object]:
        self.calls.append(("steam-game-launch", game_id))
        return {"status": "started", "gameId": game_id}

    def open_steam_input(self, game_id: str) -> dict[str, object]:
        self.calls.append(("steam-input", game_id))
        return {"status": "started", "gameId": game_id}

    def plan_steam_gameplay(
        self, payload: dict[str, object], _status: dict[str, object]
    ) -> dict[str, object]:
        self.calls.append(("gameplay-plan", str(payload["gameId"])))
        return {"planId": "gameplay-plan", "confirmToken": "gameplay-confirm"}

    def hud_presets(self) -> dict[str, object]:
        self.calls.append(("hud-presets",))
        return {"schemaVersion": 1, "presets": []}

    def apply_steam_gameplay(
        self,
        plan_id: str,
        confirm_token: str,
        _status: dict[str, object],
    ) -> dict[str, object]:
        self.calls.append(("gameplay-apply", plan_id, confirm_token))
        return {"status": "saved"}

    def recover_steam_gameplay(self, game_id: str) -> dict[str, object]:
        self.calls.append(("gameplay-recover", game_id))
        return {"status": "recovered", "gameId": game_id}

    def rollback_steam_gameplay(self, operation_id: str) -> dict[str, object]:
        self.calls.append(("gameplay-rollback", operation_id))
        return {"status": "rolled-back", "operationId": operation_id}

    def plan_steam_launch_options(self, game_id: str) -> dict[str, object]:
        self.calls.append(("launch-options-plan", game_id))
        return {"planId": "launch-options-plan", "confirmToken": "launch-options-confirm"}

    def apply_steam_launch_options(
        self, plan_id: str, confirm_token: str, game_id: str
    ) -> dict[str, object]:
        self.calls.append(("launch-options-apply", plan_id, confirm_token, game_id))
        return {"status": "configured", "operationId": "launch-options-operation"}

    def rollback_steam_launch_options(self, operation_id: str) -> dict[str, object]:
        self.calls.append(("launch-options-rollback", operation_id))
        return {"status": "rolled-back"}

    def plan_lsfg_install(self) -> dict[str, object]:
        self.calls.append(("lsfg-plan",))
        return {"planId": "lsfg-plan", "confirmToken": "lsfg-confirm"}

    def apply_lsfg_install(self, plan_id: str, confirm_token: str) -> dict[str, object]:
        self.calls.append(("lsfg-apply", plan_id, confirm_token))
        return {"status": "installed", "operationId": "lsfg-operation"}

    def rollback_lsfg_install(self, operation_id: str) -> dict[str, object]:
        self.calls.append(("lsfg-rollback", operation_id))
        return {"status": "rolled-back"}

    def operations_history(self, page: int, page_size: int) -> dict[str, object]:
        self.calls.append(("operations-history", str(page), str(page_size)))
        return {"page": page, "pageSize": page_size, "total": 1, "items": []}

    def operation_detail(self, operation_id: str) -> dict[str, object]:
        self.calls.append(("operation-detail", operation_id))
        return {"operation": {"operationId": operation_id}}

    def plan_operation_rollback(self, operation_id: str) -> dict[str, object]:
        self.calls.append(("operation-rollback-plan", operation_id))
        return {"plan": {"planId": "rollback-plan", "confirmToken": "rollback-confirm"}}

    def apply_operation_rollback(self, plan_id: str, confirm_token: str) -> dict[str, object]:
        self.calls.append(("operation-rollback-apply", plan_id, confirm_token))
        return {"result": {"status": "rolled-back", "verified": True}}

    def collection_state(self) -> dict[str, object]:
        self.calls.append(("collections-list",))
        return {"schemaVersion": 1, "favorites": ["steam:10"]}

    def plan_collection_action(self, action: dict[str, object]) -> dict[str, object]:
        self.calls.append(("collections-plan", str(action["actionId"])))
        return {"planId": "collection-plan", "confirmToken": "collection-confirm"}

    def apply_collection_action(self, plan_id: str, confirm_token: str) -> dict[str, object]:
        self.calls.append(("collections-apply", plan_id, confirm_token))
        return {"status": "ok", "operationId": "collection-operation"}

    def library_health(self) -> dict[str, object]:
        self.calls.append(("library-health",))
        return {"schemaVersion": 1, "state": "healthy"}

    def plan_library_health(self) -> dict[str, object]:
        self.calls.append(("library-health-plan",))
        return {"planId": "health-plan", "confirmToken": "health-confirm"}

    def apply_library_health(self, plan_id: str, confirm_token: str) -> dict[str, object]:
        self.calls.append(("library-health-apply", plan_id, confirm_token))
        return {"status": "committed", "operationId": "health-operation"}

    def admin_health(self) -> dict[str, object]:
        self.calls.append(("admin-health",))
        return {"available": True, "state": "healthy"}

    def cast_discover(self, timeout_ms: int = 5000) -> list[dict[str, object]]:
        self.calls.append(("cast-discover", str(timeout_ms)))
        return [{"receiverId": "tv-sala", "name": "TV Sala", "kind": "miracast"}]

    def cast_pair(self, receiver_id: str, pin: object = None) -> dict[str, object]:
        self.calls.append(("cast-pair", receiver_id, str(pin) if pin is not None else ""))
        return {"paired": True, "receiverId": receiver_id}

    def cast_start(
        self,
        receiver_id: str,
        profile_id: str = "balanced",
        mode: str = "game",
        consent: CaptureConsent | None = None,
    ) -> dict[str, object]:
        self.calls.append(
            (
                "cast-start",
                receiver_id,
                profile_id,
                mode,
                consent.scope if consent is not None else "",
                str(consent.audio) if consent is not None else "",
            )
        )
        return {"started": True, "receiverId": receiver_id}

    def cast_stop(self) -> dict[str, object]:
        self.calls.append(("cast-stop",))
        return {"stopped": True}

    def cast_status(self) -> dict[str, object]:
        self.calls.append(("cast-status",))
        return {"state": "idle", "receivers": []}

    def cast_sessions(self) -> list[dict[str, object]]:
        self.calls.append(("cast-sessions",))
        return []


@pytest.fixture
def bridge(tmp_path: Path) -> tuple[str, str]:
    ready: queue.Queue[DesktopControlServer] = queue.Queue()

    def run_server() -> None:
        store = StateStore(tmp_path / "state.db")
        store.migrate()
        server = DesktopControlServer(ExperienceCoordinator(Context(), (), store), "secret-token")
        ready.put(server)
        server.serve_forever()
        server.server_close()
        store.close()

    thread = threading.Thread(target=run_server, daemon=True)
    thread.start()
    server = ready.get(timeout=3)
    yield f"http://127.0.0.1:{server.server_port}", "secret-token"
    server.shutdown()
    thread.join(timeout=2)


@pytest.fixture
def conflict_bridge(tmp_path: Path) -> tuple[str, str, ConflictResolver]:
    ready: queue.Queue[DesktopControlServer] = queue.Queue()
    context = ConflictContext()
    resolver = ConflictResolver(context)

    def run_server() -> None:
        store = StateStore(tmp_path / "conflict-state.db")
        store.migrate()
        coordinator = ExperienceCoordinator(context, (), store, resolver)
        server = DesktopControlServer(coordinator, "secret-token")
        ready.put(server)
        server.serve_forever()
        server.server_close()
        store.close()

    thread = threading.Thread(target=run_server, daemon=True)
    thread.start()
    server = ready.get(timeout=3)
    yield f"http://127.0.0.1:{server.server_port}", "secret-token", resolver
    server.shutdown()
    thread.join(timeout=2)


@pytest.fixture
def broken_bridge(tmp_path: Path) -> tuple[str, str]:
    ready: queue.Queue[DesktopControlServer] = queue.Queue()

    def run_server() -> None:
        store = StateStore(tmp_path / "broken-state.db")
        store.migrate()
        server = DesktopControlServer(
            ExperienceCoordinator(BrokenContext(), (), store), "secret-token"
        )
        ready.put(server)
        server.serve_forever()
        server.server_close()
        store.close()

    thread = threading.Thread(target=run_server, daemon=True)
    thread.start()
    server = ready.get(timeout=3)
    yield f"http://127.0.0.1:{server.server_port}", "secret-token"
    server.shutdown()
    thread.join(timeout=2)


@pytest.fixture
def dashboard_bridge(tmp_path: Path) -> tuple[str, str, FakeDashboard]:
    ready: queue.Queue[DesktopControlServer] = queue.Queue()
    dashboard = FakeDashboard()

    def run_server() -> None:
        store = StateStore(tmp_path / "dashboard-state.db")
        store.migrate()
        server = DesktopControlServer(
            ExperienceCoordinator(Context(), (), store),
            "secret-token",
            dashboard,  # type: ignore[arg-type]
        )
        ready.put(server)
        server.serve_forever()
        server.server_close()
        store.close()

    thread = threading.Thread(target=run_server, daemon=True)
    thread.start()
    server = ready.get(timeout=3)
    yield f"http://127.0.0.1:{server.server_port}", "secret-token", dashboard
    server.shutdown()
    thread.join(timeout=2)


@pytest.fixture
def conflicted_dashboard_bridge(tmp_path: Path) -> tuple[str, str, FakeDashboard]:
    ready: queue.Queue[DesktopControlServer] = queue.Queue()
    dashboard = FakeDashboard()

    def run_server() -> None:
        store = StateStore(tmp_path / "conflicted-dashboard-state.db")
        store.migrate()
        server = DesktopControlServer(
            ExperienceCoordinator(ConflictContext(), (), store),
            "secret-token",
            dashboard,  # type: ignore[arg-type]
        )
        ready.put(server)
        server.serve_forever()
        server.server_close()
        store.close()

    thread = threading.Thread(target=run_server, daemon=True)
    thread.start()
    server = ready.get(timeout=3)
    yield f"http://127.0.0.1:{server.server_port}", "secret-token", dashboard
    server.shutdown()
    thread.join(timeout=2)


@pytest.fixture
def credential_bridge(tmp_path: Path) -> tuple[str, str, FakeSecretStore]:
    ready: queue.Queue[DesktopControlServer] = queue.Queue()
    secret_store = FakeSecretStore()
    store_factory = lambda: StateStore(tmp_path / "credential-state.db")  # noqa: E731
    emulation = EmulationController(
        store_factory=store_factory,
        which=lambda _command: None,
        spawn=lambda _argv: None,
        secret_store=secret_store,
        flatpak_factory=FakeFlatpak,  # type: ignore[arg-type]
    )
    dashboard = DesktopDashboard(
        store_factory=store_factory,
        emulation=emulation,
        which=lambda _command: None,
        spawn=lambda _argv: None,
        flatpak_factory=FakeFlatpak,  # type: ignore[arg-type]
    )

    def run_server() -> None:
        store = StateStore(tmp_path / "credential-coordinator.db")
        store.migrate()
        server = DesktopControlServer(
            ExperienceCoordinator(Context(), (), store),
            "secret-token",
            dashboard,
        )
        ready.put(server)
        server.serve_forever()
        server.server_close()
        store.close()

    thread = threading.Thread(target=run_server, daemon=True)
    thread.start()
    server = ready.get(timeout=3)
    yield f"http://127.0.0.1:{server.server_port}", "secret-token", secret_store
    server.shutdown()
    thread.join(timeout=2)


def request_json(
    base: str, token: str, path: str, payload: dict[str, Any] | None = None
) -> dict[str, object]:
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(  # noqa: S310 - URL loopback criada pela fixture
        base + path,
        data=data,
        method="GET" if payload is None else "POST",
        headers={"X-SteamZero-Token": token, "Content-Type": "application/json"},
    )
    # BUG-01: /status compõe o snapshot inteiro da dashboard (emulação + jogos +
    # recursos); medido em 3,3-3,75 s em máquina de dev sem carga e o timeout de
    # 3 s estourava no CI (Python 3.11, runner compartilhado) - a Manifestação B.
    # 10 s = pior caso medido (~3,8 s) x ~2,5 de margem para CI compartilhado.
    with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 - loopback fixture
        loaded: dict[str, object] = json.loads(response.read())
        return loaded


def test_closed_client_is_diagnosed_without_breaking_the_next_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import socket
    import struct
    import sys

    from steamzero.adapters.desktop_ui import DesktopControlHandler

    entered = threading.Event()
    release = threading.Event()
    completed = threading.Event()
    ready: queue.Queue[DesktopControlServer] = queue.Queue()
    errors: list[str] = []
    dropped_peer: tuple[str, int] | None = None
    original = DesktopControlHandler._send

    def delayed_response(
        handler: DesktopControlHandler, status: Any, payload: dict[str, Any]
    ) -> None:
        if handler.path == "/status?drop=1":
            entered.set()
            assert release.wait(3), "client teardown was not released"
        original(handler, status, payload)

    class ObservedServer(DesktopControlServer):
        def handle_error(self, request: Any, client_address: Any) -> None:
            errors.append(type(sys.exception()).__name__)

        def process_request_thread(self, request: Any, client_address: Any) -> None:
            try:
                super().process_request_thread(request, client_address)
            finally:
                if client_address == dropped_peer:
                    completed.set()

    monkeypatch.setattr(DesktopControlHandler, "_send", delayed_response)

    def serve() -> None:
        with StateStore(tmp_path / "disconnect.db") as store:
            store.migrate()
            server = ObservedServer(ExperienceCoordinator(Context(), (), store), "drop-test")
            ready.put(server)
            try:
                server.serve_forever(poll_interval=0.02)
            finally:
                server.server_close()

    worker = threading.Thread(target=serve, daemon=True)
    worker.start()
    server = ready.get(timeout=3)
    client = socket.create_connection(server.server_address, timeout=3)
    dropped_peer = client.getsockname()
    try:
        client.sendall(
            b"GET /status?drop=1 HTTP/1.1\r\nHost: localhost\r\n"
            b"X-SteamZero-Token: drop-test\r\nConnection: close\r\n\r\n"
        )
        assert entered.wait(3)
        # A real TCP reset, delivered before the server writes any headers.
        client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        client.close()
        release.set()
        assert completed.wait(3)
        status = request_json(f"http://127.0.0.1:{server.server_port}", "drop-test", "/status")
        assert status["independentRuntime"] is True
        assert errors == [], errors
        messages = [record.getMessage() for record in caplog.records]
        assert any("DESKTOP-CLIENT-DISCONNECTED-001" in message for message in messages)
        assert not any("drop-test" in message or "/status?drop" in message for message in messages)
    finally:
        client.close()
        release.set()
        server.shutdown()
        worker.join(timeout=3)
        assert not worker.is_alive()


def test_credential_bridge_complete_flow_uses_only_fake_secret_store(
    credential_bridge: tuple[str, str, FakeSecretStore],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from steamzero.adapters.scraping.steamgriddb import SteamGridDbAdapter

    base, token, secret_store = credential_bridge
    initial = request_json(base, token, "/scraping/credential/status", {})
    providers = cast(list[dict[str, object]], initial["providers"])
    initial_provider = next(item for item in providers if item["id"] == "steamgriddb")
    assert initial_provider["credentialState"] == "notConfigured"

    saved = request_json(
        base,
        token,
        "/scraping/credential/save",
        {
            "provider": "steamgriddb",
            "credentials": {"api_key": "bridge-only-secret"},
        },
    )
    assert saved["state"] == "stored"
    stored = secret_store.retrieve("steamgriddb", "api_key")
    assert stored is not None and stored.reveal() == "bridge-only-secret"
    assert "bridge-only-secret" not in json.dumps(saved, sort_keys=True)

    monkeypatch.setattr(SteamGridDbAdapter, "test_connection", lambda _self: True)
    tested = request_json(
        base,
        token,
        "/scraping/credential/test",
        {"provider": "steamgriddb"},
    )
    assert tested["valid"] is True
    assert tested["state"] == "validated"
    assert "bridge-only-secret" not in json.dumps(tested, sort_keys=True)

    deleted = request_json(
        base,
        token,
        "/scraping/credential/delete",
        {"provider": "steamgriddb"},
    )
    assert deleted["state"] == "notConfigured"
    assert secret_store.retrieve("steamgriddb", "api_key") is None


def test_bridge_rejects_missing_token(bridge: tuple[str, str]) -> None:
    base, _ = bridge
    with pytest.raises(urllib.error.HTTPError) as error:
        request_json(base, "wrong", "/status")
    assert error.value.code == 403
    error.value.close()


def test_bridge_plan_and_confirmed_safe_apply(bridge: tuple[str, str]) -> None:
    base, token = bridge
    status = request_json(base, token, "/status")
    assert status["independentRuntime"] is True
    planned = request_json(base, token, "/plan", {"profile": "safe"})
    plan = planned["plan"]
    assert isinstance(plan, dict)
    applied = request_json(
        base,
        token,
        "/reset",
        {"planId": str(plan["planId"]), "confirmToken": str(plan["confirmToken"])},
    )
    profile = applied["profile"]
    assert isinstance(profile, dict)
    assert profile["id"] == "safe"


def test_status_keeps_full_emulation_model_across_http_thread(
    credential_bridge: tuple[str, str, FakeSecretStore],
) -> None:
    """A bridge não pode degradar o workspace por afinidade SQLite de thread."""
    base, token, _ = credential_bridge

    status = request_json(base, token, "/status")
    dashboard = cast(dict[str, object], status["dashboard"])
    workspace = cast(dict[str, object], dashboard["emulation"])
    platforms = cast(list[dict[str, object]], workspace["platforms"])
    switch = next(row for row in platforms if row["id"] == "switch")
    emulators = cast(list[dict[str, object]], switch["emulators"])
    eden = next(row for row in emulators if row["id"] == "eden")

    actions = cast(list[dict[str, object]], eden["actions"])
    health = cast(dict[str, object], eden["health"])
    assert actions[0]["id"] == "emulator.install:eden"
    assert health["state"] == "unavailable"


def test_bridge_conflict_resolution_requires_confirmation_and_refreshes_status(
    conflict_bridge: tuple[str, str, ConflictResolver],
) -> None:
    base, token, resolver = conflict_bridge
    status = request_json(base, token, "/status")
    actions = status["conflictActions"]
    assert isinstance(actions, list) and len(actions) == 1
    action = actions[0]
    assert isinstance(action, dict)

    planned = request_json(base, token, "/conflict/plan", {"actionId": str(action["actionId"])})
    plan = planned["plan"]
    assert isinstance(plan, dict)
    with pytest.raises(urllib.error.HTTPError) as error:
        request_json(
            base,
            token,
            "/conflict/apply",
            {"planId": str(plan["planId"]), "confirmToken": "incorreto"},
        )
    assert error.value.code == 409
    error.value.close()
    assert resolver.calls == 0

    result = request_json(
        base,
        token,
        "/conflict/apply",
        {"planId": str(plan["planId"]), "confirmToken": str(plan["confirmToken"])},
    )
    assert result["status"] == "ok"
    assert resolver.calls == 1
    refreshed = request_json(base, token, "/status")
    assert refreshed["conflictActions"] == []


def test_slow_apply_does_not_block_concurrent_status(
    dashboard_bridge: tuple[str, str, FakeDashboard],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base, token, dashboard = dashboard_bridge
    apply_started = threading.Event()
    release_apply = threading.Event()
    apply_finished = threading.Event()
    apply_errors: queue.Queue[BaseException] = queue.Queue()

    def slow_apply(_plan_id: str, _confirm_token: str) -> dict[str, object]:
        apply_started.set()
        if not release_apply.wait(timeout=10):
            raise RuntimeError("teste não liberou a aplicação lenta")
        return {"status": "ok"}

    monkeypatch.setattr(dashboard, "apply_component", slow_apply)

    def request_apply() -> None:
        try:
            request_json(
                base,
                token,
                "/component/apply",
                {"planId": "slow-plan", "confirmToken": "slow-confirm"},
            )
        except BaseException as exc:
            apply_errors.put(exc)
        finally:
            apply_finished.set()

    apply_thread = threading.Thread(target=request_apply, daemon=True)
    apply_thread.start()
    assert apply_started.wait(timeout=1)

    status = request_json(base, token, "/status")

    assert status["truthState"] in {"ready", "unapplied"}
    assert not apply_finished.is_set()

    release_apply.set()
    apply_thread.join(timeout=2)
    assert apply_finished.is_set()
    assert apply_errors.empty()


def test_bridge_returns_structured_error_instead_of_closing_connection(
    broken_bridge: tuple[str, str],
) -> None:
    base, token = broken_bridge
    with pytest.raises(urllib.error.HTTPError) as error:
        request_json(base, token, "/status")
    assert error.value.code == 500
    payload = json.loads(error.value.read())
    assert payload["error"]["code"] == "E-INTERNAL-UNEXPECTED"
    error.value.close()


def test_bridge_exposes_read_only_component_lifecycle_surface(
    dashboard_bridge: tuple[str, str, FakeDashboard],
) -> None:
    base, token, dashboard = dashboard_bridge

    assert request_json(base, token, "/component/list") == {
        "components": [{"id": "dolphin", "state": "installed"}]
    }
    assert request_json(base, token, "/component/matrix") == {
        "components": [{"componentId": "dolphin", "capabilities": ["verify"]}]
    }
    assert request_json(base, token, "/component/status", {"componentId": "dolphin"}) == {
        "id": "dolphin",
        "state": "installed",
    }
    assert request_json(base, token, "/component/verify", {"componentId": "dolphin"}) == {
        "id": "dolphin",
        "state": "installed",
        "verified": True,
    }
    assert request_json(base, token, "/component/open-config/matrix") == {
        "decisions": [{"componentId": "dolphin", "strategy": "main-ui"}],
        "count": 1,
    }
    assert request_json(base, token, "/component/recovery/inspect") == {
        "operations": [],
        "count": 0,
    }
    assert request_json(base, token, "/bios/status") == {
        "entries": [{"id": "ps2-rom", "platformId": "ps2", "required": True, "present": False}]
    }
    assert request_json(base, token, "/bios/audit") == {"status": "ok", "issues": []}
    assert dashboard.calls == [
        ("component-list",),
        ("component-matrix",),
        ("component-status", "dolphin"),
        ("component-verify", "dolphin"),
        ("component-open-config-matrix",),
        ("component-recovery-inspect",),
        ("bios-status",),
        ("bios-audit",),
    ]


def test_bridge_bios_selector_issues_session_handles_and_refuses_unapproved_source(
    dashboard_bridge: tuple[str, str, FakeDashboard],
) -> None:
    base, token, dashboard = dashboard_bridge

    sources = request_json(base, token, "/bios/sources")
    rows = cast(list[dict[str, object]], sources["sources"])
    assert len(rows) == 1
    assert rows[0]["label"] == "~/Emulation/bios"
    handle = rows[0]["sourceId"]
    assert isinstance(handle, str)
    assert handle != "dashboard-source"
    assert "/home/" not in json.dumps(sources)

    scan = request_json(base, token, "/bios/scan", {"sourceId": handle})
    assert scan == {"scanId": "bios-scan-1", "examined": 1, "candidates": []}
    assert dashboard.calls == [
        ("bios-sources",),
        ("bios-scan", "dashboard-source"),
    ]

    with pytest.raises(urllib.error.HTTPError) as unknown:
        request_json(base, token, "/bios/scan", {"sourceId": "inventado"})
    assert unknown.value.code == 409
    assert json.loads(unknown.value.read())["error"]["code"] == "E-CONTENT-UNSAFE-PATH"
    unknown.value.close()

    # Renovar a lista revoga os handles anteriores no mesmo servidor.
    request_json(base, token, "/bios/sources")
    with pytest.raises(urllib.error.HTTPError) as expired:
        request_json(base, token, "/bios/scan", {"sourceId": handle})
    assert expired.value.code == 409
    assert json.loads(expired.value.read())["error"]["code"] == "E-CONTENT-UNSAFE-PATH"
    expired.value.close()

    with pytest.raises(urllib.error.HTTPError) as bad_schema:
        request_json(base, token, "/bios/scan", {"sourceId": "extra", "path": "untrusted-path"})
    assert bad_schema.value.code == 400
    assert json.loads(bad_schema.value.read())["error"]["code"] == "E-API-SCHEMA"
    bad_schema.value.close()

    with pytest.raises(urllib.error.HTTPError) as unauthorized:
        request_json(base, "wrong", "/bios/sources")
    assert unauthorized.value.code == 403
    unauthorized.value.close()


def test_bridge_bios_import_and_rollback_are_plan_confirmed(
    dashboard_bridge: tuple[str, str, FakeDashboard],
) -> None:
    base, token, dashboard = dashboard_bridge

    assert request_json(base, token, "/bios/scan/status", {"scanId": "bios-scan-1"}) == {
        "scanId": "bios-scan-1",
        "examined": 1,
        "candidates": [],
    }
    planned = request_json(
        base,
        token,
        "/bios/import/plan",
        {"scanId": "bios-scan-1", "selection": ["a" * 64]},
    )
    assert planned["plan"] == {"planId": "bios-import-plan", "confirmToken": "bios-import-confirm"}
    imported = request_json(
        base,
        token,
        "/bios/import/apply",
        {"planId": "bios-import-plan", "confirmToken": "bios-import-confirm"},
    )
    assert imported == {"operationId": "bios-operation", "status": "applied"}
    rollback = request_json(
        base,
        token,
        "/bios/rollback/plan",
        {"operationId": "bios-operation"},
    )
    assert rollback["plan"] == {
        "planId": "bios-rollback-plan",
        "confirmToken": "bios-rollback-confirm",
    }
    assert request_json(
        base,
        token,
        "/bios/rollback/apply",
        {"planId": "bios-rollback-plan", "confirmToken": "bios-rollback-confirm"},
    ) == {"operationId": "bios-operation", "status": "rolled-back"}
    assert dashboard.calls == [
        ("bios-scan-status", "bios-scan-1"),
        ("bios-import-plan", "bios-scan-1", "a" * 64),
        ("bios-import-apply", "bios-import-plan", "bios-import-confirm"),
        ("bios-rollback-plan", "bios-operation"),
        ("bios-rollback-apply", "bios-rollback-plan", "bios-rollback-confirm"),
    ]

    empty = request_json(
        base, token, "/bios/import/plan", {"scanId": "bios-scan-1", "selection": []}
    )
    # Lista vazia representa "não importar nenhum candidato"; não pode cair
    # silenciosamente no comportamento histórico de importar todos.
    assert empty["plan"] == {"planId": "bios-import-plan", "confirmToken": "bios-import-confirm"}
    assert dashboard.calls[-1] == ("bios-import-plan", "bios-scan-1")

    with pytest.raises(urllib.error.HTTPError) as bad_schema:
        request_json(
            base,
            token,
            "/bios/import/plan",
            {"scanId": "bios-scan-1", "path": "untrusted-path"},
        )
    assert bad_schema.value.code == 400
    assert json.loads(bad_schema.value.read())["error"]["code"] == "E-API-SCHEMA"
    bad_schema.value.close()


def test_theme_asset_recipe_action_reaches_dashboard_with_typed_value(
    dashboard_bridge: tuple[str, str, FakeDashboard],
) -> None:
    base, token, dashboard = dashboard_bridge
    result = request_json(
        base,
        token,
        "/theme/editor/edit-asset-recipe",
        {
            "sessionId": "edit-session",
            "op": "set",
            "recipe": "outlineThin",
            "nodeType": "outline",
            "index": 0,
            "field": "width",
            "value": 6.0,
        },
    )
    assert result == {"accepted": True, "op": "set"}
    assert dashboard.calls[-1] == (
        "asset-recipe-edit",
        "edit-session",
        "set",
        "outlineThin",
        "outline",
        "width",
        "6.0",
    )


def test_theme_asset_recipe_profile_fields_reach_dashboard_as_typed_values(
    dashboard_bridge: tuple[str, str, FakeDashboard],
) -> None:
    base, token, dashboard = dashboard_bridge
    request_json(
        base,
        token,
        "/theme/editor/edit-asset-recipe",
        {
            "sessionId": "edit-session",
            "op": "set-breakpoint",
            "recipe": "outlineThin",
            "breakpointId": "wide",
            "priority": 20,
            "minWidth": 1600,
        },
    )
    assert dashboard.asset_recipe_kwargs == {
        "recipe": "outlineThin",
        "source_slot": "",
        "name": "",
        "node_type": "",
        "index": None,
        "to_index": None,
        "field_name": "",
        "value": None,
        "profile_type": "",
        "tier": "",
        "breakpoint_id": "wide",
        "priority": 20,
        "min_width": 1600,
        "max_width": None,
        "min_height": None,
        "max_height": None,
    }


def test_bridge_exposes_dashboard_component_and_steam_actions(
    dashboard_bridge: tuple[str, str, FakeDashboard],
) -> None:
    base, token, dashboard = dashboard_bridge
    status = request_json(base, token, "/status")
    assert status["dashboard"] == {
        "components": [{"id": "dolphin"}],
        "steam": [{"id": "steam-client"}],
        "steamGameplay": {"games": [{"id": "10"}]},
    }

    planned = request_json(
        base, token, "/component/plan", {"componentId": "dolphin", "action": "install"}
    )
    assert planned["plan"] == {"planId": "component-plan", "confirmToken": "confirm"}
    applied = request_json(
        base,
        token,
        "/component/apply",
        {"planId": "component-plan", "confirmToken": "confirm"},
    )
    assert applied == {"jobId": "component-job", "state": "queued"}
    request_json(base, token, "/component/launch", {"componentId": "dolphin"})
    assert request_json(base, token, "/component/history", {"componentId": "dolphin"}) == {
        "componentId": "dolphin",
        "operations": [],
        "count": 0,
    }
    rollback = request_json(
        base,
        token,
        "/component/rollback/plan",
        {"componentId": "dolphin", "operationId": "component-operation"},
    )
    assert rollback["plan"] == {"planId": "rollback-plan", "confirmToken": "rollback-confirm"}
    request_json(
        base,
        token,
        "/component/rollback/apply",
        {"planId": "rollback-plan", "confirmToken": "rollback-confirm"},
    )
    recovery_plan = request_json(base, token, "/component/recovery/plan", {})
    assert recovery_plan["plan"] == {
        "planId": "recovery-plan",
        "confirmToken": "recovery-confirm",
    }
    assert request_json(
        base,
        token,
        "/component/recovery/apply",
        {"planId": "recovery-plan", "confirmToken": "recovery-confirm"},
    ) == {"status": "ok", "operations": []}
    emulator_plan = request_json(
        base,
        token,
        "/emulation/emulator/plan",
        {"emulatorId": "eden", "action": "install"},
    )
    assert emulator_plan["plan"] == {
        "planId": "emulator-plan",
        "confirmToken": "emulator-confirm",
    }
    request_json(
        base,
        token,
        "/emulation/emulator/apply",
        {"planId": "emulator-plan", "confirmToken": "emulator-confirm"},
    )
    request_json(base, token, "/emulation/emulator/launch", {"emulatorId": "eden"})
    request_json(base, token, "/emulation/emulator/stop", {"emulatorId": "eden"})
    request_json(base, token, "/emulation/game/launch", {"gameId": "game-1"})
    request_json(base, token, "/cloud/launch", {"platformId": "xbox-cloud-gaming"})
    emulation_plan = request_json(
        base,
        token,
        "/emulation/action/plan",
        {"actionId": "storage.recover"},
    )
    assert emulation_plan["plan"] == {
        "planId": "emulation-plan",
        "confirmToken": "emulation-confirm",
    }
    request_json(
        base,
        token,
        "/emulation/action/apply",
        {"planId": "emulation-plan", "confirmToken": "emulation-confirm"},
    )
    request_json(
        base,
        token,
        "/emulation/action/rollback",
        {"operationId": "emulation-operation"},
    )
    request_json(base, token, "/emulation/library/scan", {})
    jobs = request_json(base, token, "/emulation/jobs")
    assert jobs["jobs"] == [{"jobId": "job-1", "state": "running"}]
    request_json(base, token, "/emulation/job/cancel", {"jobId": "job-1"})
    request_json(base, token, "/emulation/job/retry", {"jobId": "job-1"})
    request_json(base, token, "/steam/open", {"target": "library"})
    request_json(base, token, "/steam/game/launch", {"gameId": "10"})
    request_json(base, token, "/steam/input/open", {"gameId": "10"})
    assert request_json(base, token, "/hud/presets")["schemaVersion"] == 1
    gameplay_plan = request_json(
        base,
        token,
        "/steam/gameplay/plan",
        {"gameId": "10"},
    )
    assert gameplay_plan["plan"] == {
        "planId": "gameplay-plan",
        "confirmToken": "gameplay-confirm",
    }
    request_json(
        base,
        token,
        "/steam/gameplay/apply",
        {"planId": "gameplay-plan", "confirmToken": "gameplay-confirm"},
    )
    request_json(
        base,
        token,
        "/steam/gameplay/rollback",
        {"operationId": "gameplay-operation"},
    )
    request_json(base, token, "/steam/gameplay/recover", {"gameId": "10"})
    launch_options_plan = request_json(
        base, token, "/steam/gameplay/launch-options/plan", {"gameId": "10"}
    )
    assert launch_options_plan["plan"] == {
        "planId": "launch-options-plan",
        "confirmToken": "launch-options-confirm",
    }
    request_json(
        base,
        token,
        "/steam/gameplay/launch-options/apply",
        {
            "planId": "launch-options-plan",
            "confirmToken": "launch-options-confirm",
            "gameId": "10",
        },
    )
    request_json(
        base,
        token,
        "/steam/gameplay/launch-options/rollback",
        {"operationId": "launch-options-operation"},
    )
    lsfg_plan = request_json(base, token, "/system/lsfg/plan", {})
    assert lsfg_plan["plan"] == {
        "planId": "lsfg-plan",
        "confirmToken": "lsfg-confirm",
    }
    request_json(
        base,
        token,
        "/system/lsfg/apply",
        {"planId": "lsfg-plan", "confirmToken": "lsfg-confirm"},
    )
    request_json(
        base,
        token,
        "/system/lsfg/rollback",
        {"operationId": "lsfg-operation"},
    )
    operations = request_json(base, token, "/system/operations?page=2&pageSize=5")
    assert operations == {"page": 2, "pageSize": 5, "total": 1, "items": []}
    assert request_json(
        base,
        token,
        "/system/operations/show",
        {"operationId": "operation-1"},
    ) == {"operation": {"operationId": "operation-1"}}
    rollback_plan = request_json(
        base,
        token,
        "/system/operations/rollback/plan",
        {"operationId": "operation-1"},
    )
    assert rollback_plan["plan"]["planId"] == "rollback-plan"
    rollback_result = request_json(
        base,
        token,
        "/system/operations/rollback/apply",
        {"planId": "rollback-plan", "confirmToken": "rollback-confirm"},
    )
    assert rollback_result["result"]["verified"] is True
    assert request_json(base, token, "/collections")["favorites"] == ["steam:10"]
    collection_plan = request_json(
        base,
        token,
        "/collections/plan",
        {"action": {"actionId": "favorite.set", "gameRef": "steam:10", "value": True}},
    )
    assert collection_plan["planId"] == "collection-plan"
    request_json(
        base,
        token,
        "/collections/apply",
        {"planId": "collection-plan", "confirmToken": "collection-confirm"},
    )
    assert request_json(base, token, "/library/health")["state"] == "healthy"
    health_plan = request_json(base, token, "/library/health/plan", {})
    assert health_plan["plan"]["planId"] == "health-plan"
    request_json(
        base,
        token,
        "/library/health/apply",
        {"planId": "health-plan", "confirmToken": "health-confirm"},
    )
    assert request_json(base, token, "/system/admin/health") == {
        "available": True,
        "state": "healthy",
    }
    assert dashboard.calls == [
        ("plan", "dolphin", "install"),
        ("apply", "component-plan", "confirm"),
        ("launch", "dolphin"),
        ("component-history", "dolphin"),
        ("component-rollback-plan", "dolphin", "component-operation"),
        ("component-rollback-apply", "rollback-plan", "rollback-confirm"),
        ("component-recovery-plan",),
        ("component-recovery-apply", "recovery-plan", "recovery-confirm"),
        ("emulation-emulator-plan", "eden", "install"),
        ("emulation-emulator-apply", "emulator-plan", "emulator-confirm"),
        ("emulation-emulator-launch", "eden"),
        ("emulation-emulator-stop", "eden"),
        ("emulation-game-launch", "game-1"),
        ("cloud-launch", "xbox-cloud-gaming"),
        ("emulation-action-plan", "storage.recover"),
        ("emulation-action-apply", "emulation-plan", "emulation-confirm"),
        ("emulation-action-rollback", "emulation-operation"),
        ("emulation-library-scan",),
        ("emulation-jobs-list",),
        ("emulation-job-cancel", "job-1"),
        ("emulation-job-retry", "job-1"),
        ("steam", "library"),
        ("steam-game-launch", "10"),
        ("steam-input", "10"),
        ("hud-presets",),
        ("gameplay-plan", "10"),
        ("gameplay-apply", "gameplay-plan", "gameplay-confirm"),
        ("gameplay-rollback", "gameplay-operation"),
        ("gameplay-recover", "10"),
        ("launch-options-plan", "10"),
        (
            "launch-options-apply",
            "launch-options-plan",
            "launch-options-confirm",
            "10",
        ),
        ("launch-options-rollback", "launch-options-operation"),
        ("lsfg-plan",),
        ("lsfg-apply", "lsfg-plan", "lsfg-confirm"),
        ("lsfg-rollback", "lsfg-operation"),
        ("operations-history", "2", "5"),
        ("operation-detail", "operation-1"),
        ("operation-rollback-plan", "operation-1"),
        ("operation-rollback-apply", "rollback-plan", "rollback-confirm"),
        ("collections-list",),
        ("collections-plan", "favorite.set"),
        ("collections-apply", "collection-plan", "collection-confirm"),
        ("library-health",),
        ("library-health-plan",),
        ("library-health-apply", "health-plan", "health-confirm"),
        ("admin-health",),
    ]


def test_component_routes_reject_extra_properties(
    dashboard_bridge: tuple[str, str, FakeDashboard],
) -> None:
    base, token, _dashboard = dashboard_bridge

    with pytest.raises(urllib.error.HTTPError) as response:
        request_json(
            base,
            token,
            "/component/rollback/plan",
            {
                "componentId": "dolphin",
                "operationId": "component-operation",
                "unexpected": "rejected",
            },
        )

    assert response.value.code == 400
    assert "E-API-SCHEMA" in response.value.read().decode("utf-8")
    response.value.close()


def test_bridge_exposes_cast_endpoints(
    dashboard_bridge: tuple[str, str, FakeDashboard],
) -> None:
    base, token, dashboard = dashboard_bridge

    discover = request_json(base, token, "/cast/discover?timeout=3000")
    assert discover == {
        "receivers": [{"receiverId": "tv-sala", "name": "TV Sala", "kind": "miracast"}]
    }
    pair = request_json(base, token, "/cast/pair", {"receiverId": "tv-sala"})
    assert pair == {"paired": True, "receiverId": "tv-sala"}
    with pytest.raises(urllib.error.HTTPError) as missing_consent:
        request_json(base, token, "/cast/start", {"receiverId": "tv-sala"})
    assert missing_consent.value.code == 400
    missing_consent.value.close()
    start = request_json(
        base,
        token,
        "/cast/start",
        {
            "receiverId": "tv-sala",
            "consent": {"granted": True, "scope": "window", "audio": False},
        },
    )
    assert start == {"started": True, "receiverId": "tv-sala"}
    stop = request_json(base, token, "/cast/stop", {})
    assert stop == {"stopped": True}
    status = request_json(base, token, "/cast/status")
    assert status == {"state": "idle", "receivers": []}
    sessions = request_json(base, token, "/cast/sessions")
    assert sessions == {"sessions": []}

    assert dashboard.calls == [
        ("cast-discover", "3000"),
        ("cast-pair", "tv-sala", ""),
        ("cast-start", "tv-sala", "balanced", "game", "window", "False"),
        ("cast-stop",),
        ("cast-status",),
        ("cast-sessions",),
    ]


def test_bridge_rechecks_owner_conflict_before_dashboard_mutations(
    conflicted_dashboard_bridge: tuple[str, str, FakeDashboard],
) -> None:
    base, token, dashboard = conflicted_dashboard_bridge

    with pytest.raises(urllib.error.HTTPError) as error:
        request_json(
            base,
            token,
            "/component/apply",
            {"planId": "stale-plan", "confirmToken": "stale-confirmation"},
        )

    assert error.value.code == 409
    payload = json.loads(error.value.read())
    assert payload["error"]["code"] == "E-DESKTOP-OWNER-CONFLICT"
    error.value.close()

    with pytest.raises(urllib.error.HTTPError) as gameplay_error:
        request_json(
            base,
            token,
            "/steam/gameplay/apply",
            {"planId": "stale-plan", "confirmToken": "stale-confirmation"},
        )
    assert gameplay_error.value.code == 409
    gameplay_payload = json.loads(gameplay_error.value.read())
    assert gameplay_payload["error"]["code"] == "E-DESKTOP-OWNER-CONFLICT"
    gameplay_error.value.close()
    assert dashboard.calls == []


def test_bridge_keyboard_toggle_and_activate(
    bridge: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    base, token = bridge
    monkeypatch.setattr(
        "steamzero.adapters.desktop_ui.toggle_virtual_keyboard",
        lambda language=None: {"action": "show", "provider": "kwin-maliit", "language": language},
    )
    monkeypatch.setattr(
        "steamzero.adapters.desktop_ui.activate_virtual_keyboard",
        lambda language=None: "wvkbd",
    )
    toggled = request_json(base, token, "/keyboard", {"action": "toggle", "language": "br"})
    assert toggled["action"] == "show"
    assert toggled["language"] == "br"
    activated = request_json(base, token, "/keyboard", {})
    assert activated["provider"] == "wvkbd"


def test_bridge_launches_ashyterm(bridge: tuple[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    base, token = bridge
    monkeypatch.setattr(
        "steamzero.adapters.desktop_ui.launch_ashyterm",
        lambda: {"status": "started", "application": "ashyterm"},
    )
    result = request_json(base, token, "/ashyterm", {})
    assert result == {"status": "started", "application": "ashyterm"}


def test_bridge_panel_autohide_applies_profile_override(
    bridge: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    base, token = bridge
    applied: list[bool] = []

    class FakePanelEffect:
        def available(self, _context: object) -> bool:
            return True

        def apply(self, profile: object, _context: object) -> None:
            applied.append(bool(profile.panel_auto_hide))

    monkeypatch.setattr("steamzero.adapters.desktop_ui.KDEPanelEffect", FakePanelEffect)
    enabled = request_json(base, token, "/panel/autohide", {"enable": True})
    assert enabled == {"status": "ok", "autoHide": True}
    disabled = request_json(base, token, "/panel/autohide", {"enable": False})
    assert disabled == {"status": "ok", "autoHide": False}
    assert applied == [True, False]


def test_bridge_panel_autohide_conflicts_when_unavailable(
    bridge: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    base, token = bridge

    class UnavailablePanelEffect:
        def available(self, _context: object) -> bool:
            return False

    monkeypatch.setattr("steamzero.adapters.desktop_ui.KDEPanelEffect", UnavailablePanelEffect)
    with pytest.raises(urllib.error.HTTPError) as error:
        request_json(base, token, "/panel/autohide", {"enable": True})
    assert error.value.code == 409
    error.value.close()


def test_bridge_keyboard_settings_endpoint(
    bridge: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    base, token = bridge
    received: list[dict[str, object]] = []

    def fake_comfort(settings: dict[str, object]) -> dict[str, object]:
        received.append(settings)
        return {"applied": {"sound": "true"}, "previous": {"sound": "false"}}

    monkeypatch.setattr("steamzero.adapters.desktop_ui.apply_maliit_comfort", fake_comfort)
    result = request_json(
        base, token, "/keyboard/settings", {"sound": True, "ignored": "x", "theme": "SuruDark"}
    )
    assert result["applied"] == {"sound": "true"}
    assert received == [{"sound": True, "theme": "SuruDark"}]


def test_bridge_keyboard_settings_requires_known_keys(bridge: tuple[str, str]) -> None:
    base, token = bridge
    with pytest.raises(urllib.error.HTTPError) as error:
        request_json(base, token, "/keyboard/settings", {"ignored": "x"})
    assert error.value.code == 400
    error.value.close()


_READY_SESSION = {
    "state": "ready",
    "statusLabel": "Game Mode disponível",
    "steam": True,
    "gamescope": True,
    "gamescopeSession": True,
    "desktopFallback": True,
}


def test_bridge_session_select_requires_confirmation_then_switches(
    bridge: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    base, token = bridge
    requested: list[str] = []
    logouts: list[bool] = []

    monkeypatch.setattr(
        "steamzero.adapters.desktop_ui.session_readiness", lambda: dict(_READY_SESSION)
    )
    monkeypatch.setattr(
        "steamzero.adapters.desktop_ui.request_target",
        lambda target: (requested.append(target), {"status": "requested", "target": target})[1],
    )
    monkeypatch.setattr(
        "steamzero.adapters.desktop_ui.logout_desktop_session",
        lambda: (logouts.append(True), True)[1],
    )

    plan = request_json(base, token, "/session/select", {"target": "steam"})
    assert plan["target"] == "steam"
    assert plan["planId"] and plan["confirmToken"]
    assert requested == []  # nada muda sem confirmação

    result = request_json(
        base,
        token,
        "/session/select",
        {
            "target": "steam",
            "planId": str(plan["planId"]),
            "confirmToken": str(plan["confirmToken"]),
        },
    )
    assert result["status"] == "requested"
    assert result["logout"] is True
    assert requested == ["steam"]
    assert logouts == [True]


def test_bridge_session_select_degraded_readiness_conflicts(
    bridge: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    base, token = bridge
    monkeypatch.setattr(
        "steamzero.adapters.desktop_ui.session_readiness",
        lambda: {"state": "degraded", "statusLabel": "Dependências incompletas"},
    )
    with pytest.raises(urllib.error.HTTPError) as error:
        request_json(base, token, "/session/select", {"target": "steam"})
    assert error.value.code == 409
    error.value.close()


def test_bridge_session_select_rejects_bad_target_and_token(
    bridge: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    base, token = bridge
    monkeypatch.setattr(
        "steamzero.adapters.desktop_ui.session_readiness", lambda: dict(_READY_SESSION)
    )
    # Alvo fora da allowlist é pedido malformado: 400 + E-API-SCHEMA.
    with pytest.raises(urllib.error.HTTPError) as bad_target:
        request_json(base, token, "/session/select", {"target": "shutdown"})
    assert bad_target.value.code == 400
    assert json.loads(bad_target.value.read())["error"]["code"] == "E-API-SCHEMA"
    bad_target.value.close()

    # Token de confirmação errado/expirado é pré-condição de conflito, não schema:
    # o pedido está bem formado, o estado é que não autoriza. 409 + E-TX-CONFIRM-REQUIRED.
    plan = request_json(base, token, "/session/select", {"target": "steam"})
    with pytest.raises(urllib.error.HTTPError) as bad_token:
        request_json(
            base,
            token,
            "/session/select",
            {"target": "steam", "planId": str(plan["planId"]), "confirmToken": "errado"},
        )
    assert bad_token.value.code == 409
    assert json.loads(bad_token.value.read())["error"]["code"] == "E-TX-CONFIRM-REQUIRED"
    bad_token.value.close()


def test_bridge_unknown_action_is_not_found(bridge: tuple[str, str]) -> None:
    """Rota fora da allowlist: 404 + E-API-UNKNOWN-ACTION (não E-API-SCHEMA)."""
    base, token = bridge
    with pytest.raises(urllib.error.HTTPError) as error:
        request_json(base, token, "/nao/existe", {})
    assert error.value.code == 404
    assert json.loads(error.value.read())["error"]["code"] == "E-API-UNKNOWN-ACTION"
    error.value.close()


def test_theme_bezel_upload_is_an_authenticated_allowlisted_bridge_action(
    dashboard_bridge: tuple[str, str, FakeDashboard],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    base, token, dashboard = dashboard_bridge
    contract = request_json(base, token, "/contracts")
    action = contract["byId"]["theme.editor.set-bezel"]
    assert action["endpoint"] == "/theme/editor/set-bezel"
    assert action["inputSchema"]["required"] == ["sessionId", "source"]

    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        dashboard,
        "editor_set_bezel",
        lambda session_id, source: (calls.append((session_id, source)), {"status": "accepted"})[1],
        raising=False,
    )
    source = str(tmp_path / "local-bezel.png")
    result = request_json(
        base,
        token,
        "/theme/editor/set-bezel",
        {"sessionId": "editor-session", "source": source},
    )
    assert result == {"status": "accepted"}
    assert calls == [("editor-session", source)]

    with pytest.raises(urllib.error.HTTPError) as missing:
        request_json(base, token, "/theme/editor/set-bezel", {"sessionId": "editor-session"})
    assert missing.value.code == 400
    missing.value.close()
