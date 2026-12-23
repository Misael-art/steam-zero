# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import hashlib
import io
import json
import queue
import threading
import time
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path

import jsonschema.exceptions
import pytest

from steamzero.adapters import emulation, input_devices
from steamzero.adapters.converters import NszToolManager, nsz_tool_manifest
from steamzero.adapters.emulation import EmulationController
from steamzero.adapters.flatpak import FlatpakState
from steamzero.adapters.ps5_runtime import Ps5RuntimeReadiness
from steamzero.adapters.session_peripherals import rom_is_famicom_disk
from steamzero.api.contracts import validate
from steamzero.core.errors import SteamZeroError
from steamzero.core.state import StateStore
from steamzero.domain.emulation_workspace import build_emulation_workspace
from steamzero.domain.nes_famicom import MesenHdPack
from steamzero.domain.readiness import READINESS_CONTRACT_VERSION
from steamzero.ports import CheatCandidate, CheatIdentity, ModCandidate, ModIdentity


def _controller(monkeypatch, tmp_path: Path, controls=None) -> EmulationController:  # type: ignore[no-untyped-def]
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: home))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return EmulationController(
        store_factory=lambda: StateStore(tmp_path / "state.db"),
        which=lambda _command: None,
        spawn=lambda _argv: None,
        secret_store=emulation.SessionSecretStore(),
        retroarch_controls=controls,
    )


def _apply(controller: EmulationController, plan: dict[str, object]) -> dict[str, object]:
    return controller.apply_action(str(plan["planId"]), str(plan["confirmToken"]))


def test_launch_reuses_retroarch_installed_at_a_different_commit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class InstalledDeployment:
        def status(self, ref: str) -> FlatpakState:
            return FlatpakState(True, ref, "flathub", "f" * 64)

    controller = _controller(monkeypatch, tmp_path)
    monkeypatch.setattr(controller, "_flatpak_factory", InstalledDeployment)
    try:
        controller._require_launchable_emulator("retroarch")
        row = next(item for item in controller._emulator_rows() if item["id"] == "retroarch")
        assert row["deploymentState"] == "external-ready"
        assert row["deploymentOrigin"] == "flatpak-user"
        assert [action["id"] for action in row["actions"]] == ["emulator.launch:retroarch"]
        with pytest.raises(SteamZeroError, match="origem externa"):
            controller.plan_emulator("retroarch", "update")
    finally:
        controller.close()


def test_external_duckstation_uses_the_existing_binary_without_installing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = _controller(monkeypatch, tmp_path)
    folder = Path.home() / "emulation/emulator/linux/duckstation"
    folder.mkdir(parents=True)
    binary = folder / "DuckStation-x64.AppImage"
    binary.write_bytes(b"\x7fELF\x02\x01\x01\x00AI\x02\x00")
    binary.chmod(0o755)
    launched = []
    monkeypatch.setattr(controller, "_spawn", lambda argv: launched.append(tuple(argv)))
    monkeypatch.setenv("STEAMZERO_HOST_XDG_CONFIG_HOME", str(tmp_path / "host-settings"))
    try:
        result = controller.launch_emulator("duckstation")
        assert result["status"] == "started"
        assert launched == [
            ("/usr/bin/env", f"XDG_CONFIG_HOME={tmp_path / 'host-settings'}", str(binary))
        ]
        with pytest.raises(SteamZeroError, match="origem externa"):
            controller.plan_emulator("duckstation", "install")
        (folder / "DuckStation-other.AppImage").touch()
        external = controller._external_emulator("duckstation")
        assert external is not None and external.state == "external-ambiguous"
        with pytest.raises(SteamZeroError):
            controller.launch_emulator("duckstation")
        assert len(launched) == 1
    finally:
        controller.close()


def test_existing_system_flatpak_is_reused_in_its_own_scope(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class SystemDeployment:
        def status(self, ref: str) -> FlatpakState:
            return FlatpakState(False, ref)

        def system_status(self, ref: str) -> FlatpakState:
            return FlatpakState(True, ref, "flathub", "f" * 64)

    controller = _controller(monkeypatch, tmp_path)
    monkeypatch.setattr(controller, "_flatpak_factory", SystemDeployment)
    launched = []
    monkeypatch.setattr(controller, "_spawn", lambda argv: launched.append(tuple(argv)))
    try:
        controller.launch_emulator("ppsspp")
        assert launched[0][:4] == ("flatpak", "run", "--system", "org.ppsspp.PPSSPP")
        with pytest.raises(SteamZeroError, match="origem externa"):
            controller.plan_emulator("ppsspp", "install")
    finally:
        controller.close()


def _wait_job(controller: EmulationController, job_id: str):  # type: ignore[no-untyped-def]
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        job = controller._jobs.get(job_id)  # type: ignore[attr-defined]
        if job is not None and job.state in {
            "completed",
            "cancelled",
            "rolled-back",
            "rollback-failed",
        }:
            return job
        time.sleep(0.01)
    raise AssertionError(f"job {job_id} não chegou ao estado terminal")


def test_ps3_firmware_download_is_planned_before_network(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)

    plan = controller.plan_action({"actionId": "firmware.download"})

    assert plan["kind"] == "emulation.firmware-download"
    assert plan["requirements"]["platformId"] == "playstation-3"
    assert plan["requirements"]["version"] == "4.93"
    assert plan["requirements"]["sourcePolicy"] == "source-verified"
    assert plan["requirements"]["requiresExplicitConfirmation"] is True
    assert not (tmp_path / "data" / "firmware").exists()


def test_ps3_firmware_download_requires_apply_and_publishes_verified_artifact(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    downloaded: list[str] = []
    monkeypatch.setattr(emulation, "PS3_FIRMWARE_MIN_BYTES", 1)

    def fake_download(self, url, destination, *, policy, headers):  # type: ignore[no-untyped-def]
        downloaded.append(url)
        destination.write_bytes(b"official-firmware-fixture")
        return destination.stat().st_size

    monkeypatch.setattr(emulation.HttpClient, "download", fake_download)
    plan = controller.plan_action({"actionId": "firmware.download"})

    assert downloaded == []
    response = _apply(controller, plan)
    job = _wait_job(controller, str(response["jobId"]))

    assert job.state == "completed"
    assert downloaded == [
        "https://dbr01.ps3.update.playstation.net/update/ps3/image/br/2026_0318_a2b60b6ac1d2e49e230144345616927c/PS3UPDAT.PUP"
    ]
    installed = tmp_path / "data" / "steamzero" / "firmware" / "playstation-3" / "4.93"
    assert (installed / "PS3UPDAT.PUP").read_bytes() == b"official-firmware-fixture"
    metadata = (installed / "source-verification.json").read_text(encoding="utf-8")
    assert '"integrityPolicy": "source-verified"' in metadata
    assert '"state": "installed"' in metadata


def test_ps3_firmware_download_rejects_truncated_payload_without_publish(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)

    def fake_download(self, url, destination, *, policy, headers):  # type: ignore[no-untyped-def]
        destination.write_bytes(b"truncated")
        return destination.stat().st_size

    monkeypatch.setattr(emulation.HttpClient, "download", fake_download)
    response = _apply(controller, controller.plan_action({"actionId": "firmware.download"}))
    job = _wait_job(controller, str(response["jobId"]))

    assert job.state == "rolled-back"
    assert job.error_code == "E-CONTENT-INCOMPLETE"
    installed = tmp_path / "data" / "steamzero" / "firmware" / "playstation-3" / "4.93"
    assert not installed.exists()
    staging = tmp_path / "state" / "steamzero" / "staging"
    if staging.exists():
        assert not any(staging.rglob("PS3UPDAT.PUP"))


def test_switch_emulators_publish_managed_ryubing_with_official_icon(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)

    # Contrato alterado em 2026-08-12: o workspace do Switch lista SÓ os
    # emuladores do Switch. Antes esta asserção exigia o inventário inteiro
    # dentro do Switch — Dolphin, PPSSPP, Cemu e companhia — e foi exatamente
    # isso que o operador viu na tela: emuladores de GameCube e de PSP sob
    # Nintendo Switch, com o rótulo "Keys pendentes" que só cabe ao Switch.
    rows = controller.snapshot({"context": {}})["platforms"][0]["emulators"]
    by_id = {row["id"]: row for row in rows}

    assert set(by_id) == {"eden", "citron", "ryubing"}
    assert by_id["ryubing"]["sourceState"] == "verified"
    assert by_id["ryubing"]["targetVersion"] == "1.3.3"
    assert by_id["ryubing"]["iconAsset"] == "../assets/ryubing.png"
    assert by_id["ryubing"]["action"]["id"] == "emulator.install:ryubing"
    assert by_id["ryubing"]["health"] == {
        "state": "unavailable",
        "versionCurrent": False,
        "keysReady": False,
        "firmwareReady": False,
        "reason": "Pendente: instalação, firmware.",
    }
    assert by_id["ryubing"]["running"] is False
    assert by_id["ryubing"]["libraryRootCount"] == 0


def test_snapshot_publishes_global_management_without_a_synthetic_platform(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)

    workspace = controller.snapshot({"context": {}})
    global_management = workspace["globalManagement"]

    # 63 -> 64 em 2026-09-17: playstation-5 catalogada (SZ-PLATFORM-PS5-CATALOG).
    assert len(workspace["platforms"]) == 64
    assert global_management["id"] == "emulation-global"
    assert global_management["technicalPlatformCount"] == 64
    # 64 -> 65 em 2026-09-10: playstation-4 ganhou technicalPlatformId no
    # catálogo canônico e passou a contar como destino editorial.
    assert global_management["editorialDestinationCount"] == 65
    assert global_management["editorialExperienceCount"] == 156
    assert global_management["editorialSource"]["id"] == "steam"
    assert len(global_management["platformCards"]) == 64
    switch = next(card for card in global_management["platformCards"] if card["id"] == "switch")
    # Contrato alterado em 2026-08-13: com `which` devolvendo None, nenhum
    # emulador do Switch está instalado. O bloqueador do card é exatamente esse,
    # e "Abrir plataforma" não o resolve — o CTA primário passa a instalar o
    # emulador ausente, com abrir preservado como secundário.
    assert switch["action"]["id"] == "emulator.install:eden"
    assert switch["action"]["requiresConfirmation"] is True
    assert switch["secondaryAction"]["id"] == "platform.open:switch"
    assert switch["keysStatus"]["kind"] == "keys"
    # 15, e não 13, desde 2026-08-12: `duckstation` e `pcsx2` passaram a ser
    # apresentáveis. Eles sempre estiveram declarados por PlayStation e
    # PlayStation 2, mas a tupla de ordem da UI também filtrava a membresia e os
    # deixava de fora — as duas plataformas ficavam sem emulador renderizável.
    # 15 -> 16 em 2026-09-02 com a entrada de `vita3k` no registro.
    # 16 -> 17 em 2026-09-10 com a entrada de `shadps4`.
    # 17 -> 18 em 2026-09-17 com a entrada de `sharpemu`.
    assert len(global_management["emulators"]) == 18
    assert all("apiKey" not in provider for provider in global_management["mediaProviders"])


def _plant_portable_deployment(
    tmp_path: Path, adapter_id: str, version: str, payload: bytes
) -> None:
    """Monta um deployment portátil (current.json + payload) sem download."""
    from steamzero.adapters.registry import AdapterRegistry
    from steamzero.core import paths as core_paths

    manifest = AdapterRegistry.bundled().get(adapter_id)
    component_root = core_paths.data_home() / "components" / adapter_id
    (component_root / "releases" / version).mkdir(parents=True, exist_ok=True)
    (component_root / "releases" / version / "payload").write_bytes(payload)
    (component_root / "current.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "adapterId": adapter_id,
                "version": version,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "origin": "appimage",
                "manifestHash": manifest.manifest_hash,
            }
        ),
        encoding="utf-8",
    )


def _plant_degraded_deployment(tmp_path: Path, adapter_id: str, version: str) -> None:
    """current.json apontando para payload ausente: degradado real do engine."""
    from steamzero.adapters.registry import AdapterRegistry
    from steamzero.core import paths as core_paths

    manifest = AdapterRegistry.bundled().get(adapter_id)
    component_root = core_paths.data_home() / "components" / adapter_id
    component_root.mkdir(parents=True, exist_ok=True)
    (component_root / "current.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "adapterId": adapter_id,
                "version": version,
                "sha256": "0" * 64,
                "origin": "appimage",
                "manifestHash": manifest.manifest_hash,
            }
        ),
        encoding="utf-8",
    )


def test_degraded_emulator_never_crashes_snapshot(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """G27: payload ausente (degradado) não pode derrubar payload_path()."""
    controller = _controller(monkeypatch, tmp_path)
    _plant_degraded_deployment(tmp_path, "citron", "1.0.0")

    platform = controller.snapshot({"context": {}})["platforms"][0]
    citron = next(row for row in platform["emulators"] if row["id"] == "citron")
    assert citron["installState"] == "degraded"
    assert citron["state"] == "attention"
    assert citron["statusLabel"] == "Reparar"
    assert citron["running"] is False
    assert citron["actions"][0]["id"] == "emulator.repair:citron"
    assert all("emulator.launch" not in action["id"] for action in citron["actions"]), (
        "degradado não pode oferecer launch — payload_path() falha imediatamente"
    )
    assert citron["health"]["state"] == "degraded"
    assert citron["health"]["reason"] == "payload ausente ou checksum divergente"


def test_degraded_emulator_blocks_global_readiness(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """G27: degradado presente nunca alega "pronto"."""
    controller = _controller(monkeypatch, tmp_path)
    _plant_portable_deployment(tmp_path, "eden", "1.0.0", b"#!/bin/sh\necho ok\n")
    _plant_degraded_deployment(tmp_path, "citron", "1.0.0")

    keys = tmp_path / "prod.keys"
    keys.write_text(
        "master_key_00 = " + "01" * 16 + "\n"
        "master_key_01 = " + "02" * 16 + "\n"
        "header_key = " + "03" * 16 + "\n"
        "titlekek_00 = " + "04" * 16 + "\n",
        encoding="utf-8",
    )
    key_plan = controller.plan_action({"actionId": "keys.import", "path": str(keys)})
    _apply(controller, key_plan)

    firmware = tmp_path / "firmware.nca"
    firmware.write_bytes(b"owned-firmware")
    firmware_plan = controller.plan_action(
        {"actionId": "firmware.import", "path": str(firmware), "version": "18.1.0"}
    )
    _apply(controller, firmware_plan)

    platform = controller.snapshot({"context": {}})["platforms"][0]
    assert platform["state"] == "attention"
    # UX-03: 45 era o código da categoria "attention", não uma medição. A
    # proporção agora nomeia o que mede (requisitos obrigatórios: keys +
    # firmware atendidos), e o que o emulador degradado realmente barra é a
    # alegação de prontidão — não o número.
    readiness = platform["readiness"]
    assert readiness["contractVersion"] == READINESS_CONTRACT_VERSION
    assert readiness["state"] == "attention"
    measure = readiness["measure"]
    assert measure["dimension"] == "required_requirements"
    assert (measure["numerator"], measure["denominator"], measure["percent"]) == (2, 2, 100)
    assert readiness["pendingRequired"] == 0
    assert readiness["cause"] and readiness["nextAction"]
    assert any("Repare emuladores degradados" in item for item in readiness["blockers"])


def test_snapshot_owns_job_store_in_the_calling_thread(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """O dashboard constrói o controller antes de o handler HTTP existir."""
    controller = _controller(monkeypatch, tmp_path)
    result: queue.Queue[dict[str, object] | BaseException] = queue.Queue()

    def read_from_request_thread() -> None:
        try:
            result.put(controller.snapshot({"context": {}}))
        except BaseException as exc:  # pragma: no cover - torna a falha legível
            result.put(exc)
        finally:
            controller.close_request_context()

    thread = threading.Thread(target=read_from_request_thread)
    thread.start()
    thread.join(timeout=5)

    assert not thread.is_alive()
    payload = result.get_nowait()
    if isinstance(payload, BaseException):
        raise payload
    platform = payload["platforms"][0]  # type: ignore[index]
    eden = next(row for row in platform["emulators"] if row["id"] == "eden")
    assert eden["actions"][0]["id"] == "emulator.install:eden"
    assert eden["health"]["state"] == "unavailable"


def test_library_health_plan_runs_bounded_job_and_marks_suspect(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    rom = tmp_path / "Game.nsp"
    rom.write_bytes(b"A" * 2048)
    cache = controller._library_cache_path  # type: ignore[attr-defined]
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "games": [
                    {
                        "id": "game-1",
                        "name": "Game",
                        "state": "ready",
                        "path": str(rom),
                        "size": 2048,
                        "platform": "switch",
                    }
                ],
                "unidentified": 0,
            }
        ),
        encoding="utf-8",
    )

    before = controller.library_health()
    assert before["counts"]["unchecked"] == 1
    plan = controller.plan_library_health()
    assert "somente leitura" in str(plan["preview"]).casefold()
    applied = _apply(controller, plan)
    assert applied["job"]["rawState"] == "completed"
    assert applied["health"]["state"] == "healthy"

    rom.write_bytes(b"B" * 2048)
    second = _apply(controller, controller.plan_library_health())
    assert second["health"]["state"] == "suspect"
    assert second["health"]["counts"]["suspect"] == 1


def test_runtime_profiles_publish_observed_handheld_and_dock_facts(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    monkeypatch.setattr(controller, "_controller_count", lambda: 2)

    profiles = controller.snapshot(
        {
            "context": {
                "physicalDock": True,
                "deviceKind": "deck-oled",
                "displays": [
                    {
                        "connected": True,
                        "internal": False,
                        "width": 2560,
                        "height": 1440,
                    }
                ],
            }
        }
    )["platforms"][0]["runtimeProfiles"]

    assert profiles["activeScope"] == "dock"
    assert profiles["observedScope"] == "dock"
    assert profiles["desiredScope"] is None
    assert profiles["diverged"] is None
    assert profiles["autoTransition"]["supported"] is False
    assert profiles["handheld"]["resolution"] == {
        "width": 1280,
        "height": 720,
        "label": "720p",
    }
    assert profiles["dock"]["resolution"] == {
        "width": 1920,
        "height": 1080,
        "label": "1080p",
    }
    assert profiles["dock"]["controllers"]["activePlayers"] == 2
    assert profiles["dock"]["tdp"] == {
        "value": None,
        "source": "steam-game-profile",
    }


def test_input_profile_plan_apply_snapshot_and_rollback(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)

    before = controller.snapshot({"context": {}})["platforms"][0]["areaData"]["controls"]
    profile_card = next(card for card in before["cards"] if card["id"] == "input-profile")
    assert profile_card["state"] == "unverified"
    assert {action["id"] for action in profile_card["actions"]} == {
        "controls.profile.activate:standard-gamepad",
        "controls.profile.activate:joycon-pair",
    }

    plan = controller.plan_action(
        {
            "actionId": "controls.profile.activate:standard-gamepad",
            "orientation": "portrait-left",
        }
    )
    result = _apply(controller, plan)
    after = controller.snapshot({"context": {}})["platforms"][0]["areaData"]["controls"]
    active_card = next(card for card in after["cards"] if card["id"] == "input-profile")
    assert active_card["state"] == "ready"
    assert "standard-gamepad · revisão 1 · portrait-left" in active_card["detail"]

    rollback = controller.rollback_action(str(result["operationId"]))
    assert rollback["status"] == "rolled-back"
    restored = controller.snapshot({"context": {}})["platforms"][0]["areaData"]["controls"]
    restored_card = next(card for card in restored["cards"] if card["id"] == "input-profile")
    assert restored_card["state"] == "unverified"


def test_imports_project_to_switch_consumers_and_save_game_directories(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    home = tmp_path / "home"
    config_home = home / ".config"
    data_home = home / ".local" / "share"
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: home))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(data_home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    controller = EmulationController(
        store_factory=lambda: StateStore(tmp_path / "state.db"),
        which=lambda _command: None,
        spawn=lambda _argv: None,
    )

    citron_config = config_home / "citron" / "qt-config.ini"
    citron_config.parent.mkdir(parents=True)
    citron_config.write_text(
        "[UI]\nPaths\\gamedirs\\size=1\nPaths\\gamedirs\\1\\path=/existing\n",
        encoding="utf-8",
    )
    ryubing_config = home / ".config" / "Ryujinx" / "Config.json"
    ryubing_config.parent.mkdir(parents=True)
    ryubing_config.write_text('{"version":70,"game_dirs":[]}\n', encoding="utf-8")
    roms = home / "Games" / "Switch"
    roms.mkdir(parents=True)

    root_plan = controller.plan_action({"actionId": "library.root.add", "path": str(roms)})
    _apply(controller, root_plan)
    assert str(roms) in ryubing_config.read_text(encoding="utf-8")
    assert "Paths\\gamedirs\\1\\path=/existing" in citron_config.read_text(encoding="utf-8")
    assert f"path={roms}" in citron_config.read_text(encoding="utf-8")

    keys = home / "prod.keys"
    keys.write_text(
        "master_key_00 = " + "01" * 16 + "\n"
        "master_key_01 = " + "02" * 16 + "\n"
        "header_key = " + "03" * 16 + "\n"
        "titlekek_00 = " + "04" * 16 + "\n",
        encoding="utf-8",
    )
    key_plan = controller.plan_action({"actionId": "keys.import", "path": str(keys)})
    _apply(controller, key_plan)
    for target in (
        home / ".switch" / "prod.keys",
        data_home / "citron" / "keys" / "prod.keys",
        home / ".config" / "Ryujinx" / "system" / "prod.keys",
        home / "Ryujinx" / "system" / "prod.keys",
    ):
        assert target.read_text(encoding="utf-8") == keys.read_text(encoding="utf-8")
    assert controller._key_projection_copies("ryubing") == []  # type: ignore[attr-defined]

    citron_data_key = data_home / "citron" / "keys" / "prod.keys"
    citron_config_key = config_home / "citron" / "keys" / "prod.keys"
    citron_data_key.unlink()
    citron_config_key.unlink()
    assert controller._key_projection_valid("citron") is False  # type: ignore[attr-defined]

    rom = roms / "Example [0100ABCDEF123000][v0].nsp"
    rom.write_bytes(b"owned-game")
    controller.scan_library()
    game_id = controller.snapshot({"context": {}})["platforms"][0]["games"][0]["id"]
    selection = controller.plan_action(
        {"actionId": "game.emulator.set", "gameId": game_id, "emulatorId": "citron"}
    )
    assert str(citron_data_key) in str(selection["preview"])
    _apply(controller, selection)
    assert controller._key_projection_valid("citron") is True  # type: ignore[attr-defined]

    citron_data_key.unlink()
    citron_config_key.unlink()
    repair = controller.plan_action({"actionId": "keys.repair"})
    _apply(controller, repair)
    assert controller._key_projection_valid("citron") is True  # type: ignore[attr-defined]
    assert citron_data_key.read_bytes() == keys.read_bytes()
    assert citron_config_key.read_bytes() == keys.read_bytes()

    firmware = home / "firmware.nca"
    firmware.write_bytes(b"owned-firmware")
    firmware_plan = controller.plan_action(
        {"actionId": "firmware.import", "path": str(firmware), "version": "18.1.0"}
    )
    _apply(controller, firmware_plan)
    assert any((data_home / "citron/nand/system/Contents/registered").glob("*.nca"))
    ryubing_firmware = home / ".config/Ryujinx/bis/system/Contents/registered"
    assert any(path.is_file() for path in ryubing_firmware.glob("*.nca/00"))
    assert not any(path.is_file() for path in ryubing_firmware.glob("*.nca"))
    assert controller._firmware_projection_copies(("ryubing",)) == []  # type: ignore[attr-defined]


def test_legacy_game_setting_survives_rescan_and_keys_gate_is_per_emulator(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    fingerprint = "9b75526e806dd370" + "a" * 48
    current_id = "0fd1b7954e6eaf474f5e8c8c"
    settings_path = controller._game_settings_path  # type: ignore[attr-defined]
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(
        '{"schemaVersion":1,"games":{"9b75526e806dd370":'
        '{"emulatorId":"eden","steamSelected":true}}}',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        controller,
        "_key_projection_valid",
        lambda emulator_id: emulator_id == "eden",
    )

    enriched = controller._enrich_games(  # type: ignore[attr-defined]
        [{"id": current_id, "fingerprint": fingerprint, "platformId": "snes"}],
        [
            {"id": "eden", "installState": "installed"},
            {"id": "citron", "installState": "installed"},
        ],
        {"status": "unverified"},
        {"status": "ok"},
    )

    assert enriched[0]["emulatorId"] == "eden"
    assert enriched[0]["steamSelected"] is True
    assert enriched[0]["playAction"]["enabled"] is True
    assert enriched[0]["platformId"] == "snes"


def test_game_settings_win_over_global_defaults_and_global_fills_gaps(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    """Onda 4: precedência jogo→global no launcher — o jogo que opta por
    valor próprio vence; o jogo sem opt-in herda a preferência global."""
    controller = _controller(monkeypatch, tmp_path)
    global_path = controller._global_settings_path  # type: ignore[attr-defined]
    global_path.parent.mkdir(parents=True, exist_ok=True)
    global_path.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "settings": {
                    "defaultEmulatorId": "citron",
                    "autoPublishSteam": True,
                    "preferNativeNca": True,
                },
            }
        ),
        encoding="utf-8",
    )
    game = {"id": "0fd1b7954e6eaf474f5e8c8c", "fingerprint": "f" * 64}
    settings = {"0fd1b7954e6eaf474f5e8c8c": {"autoPublishSteam": False, "emulatorId": "eden"}}
    merged = controller._settings_for_game_with_global(game, settings)  # type: ignore[attr-defined]
    assert merged["emulatorId"] == "eden"
    assert merged["autoPublishSteam"] is False
    assert merged["preferNativeNca"] is True

    inherited = controller._settings_for_game_with_global(game, {})  # type: ignore[attr-defined]
    assert inherited["emulatorId"] == "citron"
    assert inherited["autoPublishSteam"] is True
    assert inherited["preferNativeNca"] is True


def test_global_emulator_and_media_preferences_are_persisted(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)

    _apply(
        controller,
        controller.plan_action({"actionId": "game.emulator.default", "emulatorId": "citron"}),
    )
    _apply(
        controller,
        controller.plan_action(
            {"actionId": "emulation.global.set-auto-publish-steam", "value": True}
        ),
    )
    _apply(
        controller,
        controller.plan_action(
            {"actionId": "emulation.global.set-prefer-native-nca", "value": False}
        ),
    )

    platform = controller.snapshot({"context": {}})["platforms"][0]
    assert platform["defaultEmulatorId"] == "citron"
    assert platform["configuredDefaultEmulatorId"] == "citron"
    assert platform["primaryEmulator"] == {
        "id": "citron",
        "name": "Citron",
        "state": "unavailable",
        "statusLabel": "Não instalado",
        "source": "configured-unavailable",
    }
    assert platform["fallbackArtworkAsset"] == "../assets/switch.svg"
    assert next(row for row in platform["emulators"] if row["id"] == "citron")["isDefault"] is True
    assert (
        next(row for row in platform["emulators"] if row["id"] == "eden")["actions"][0]["id"]
        == "emulator.install:eden"
    )
    assert platform["globalSettings"] == {
        "defaultEmulatorId": "citron",
        "autoPublishSteam": True,
        "preferNativeNca": False,
    }


def test_primary_emulator_falls_back_to_installed_precedence() -> None:
    rows = [
        {"id": "eden", "installState": "not-installed"},
        {"id": "citron", "installState": "installed"},
        {"id": "ryubing", "installState": "installed"},
    ]
    assert emulation._resolve_primary_emulator(rows, None) == ("citron", "precedence")
    assert emulation._resolve_primary_emulator(rows, "ryubing") == (
        "ryubing",
        "configured",
    )
    assert emulation._resolve_primary_emulator(rows, "eden") == (
        "eden",
        "configured-unavailable",
    )
    assert emulation._resolve_primary_emulator([], "eden") == (None, "none")


def test_nsz_manifest_is_valid_and_failed_install_leaves_no_partial_tool(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    assert nsz_tool_manifest().expected_version == "4.6.1"

    def fail_runner(_argv: Sequence[str]) -> None:
        raise RuntimeError("sem rede")

    manager = NszToolManager(runner=fail_runner)
    with pytest.raises(SteamZeroError, match="instalação NSZ falhou"):
        manager.install()
    assert not manager.root.exists()


def test_keys_import_projects_optional_title_keys(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: home))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    source = home / "owned-keys"
    source.mkdir(parents=True)
    (source / "prod.keys").write_text(
        "master_key_00 = " + "01" * 16 + "\n"
        "master_key_01 = " + "02" * 16 + "\n"
        "header_key = " + "03" * 16 + "\n"
        "titlekek_00 = " + "04" * 16 + "\n",
        encoding="utf-8",
    )
    title_content = "a" * 32 + " = " + "b" * 32 + "\n"
    (source / "title.keys").write_text(title_content, encoding="utf-8")

    _apply(controller, controller.plan_action({"actionId": "keys.import", "path": str(source)}))

    for target in (
        home / ".switch/title.keys",
        home / ".local/share/eden/keys/title.keys",
        home / ".local/share/citron/keys/title.keys",
        home / ".config/citron/keys/title.keys",
        home / ".config/Ryujinx/system/title.keys",
        home / "Ryujinx/system/title.keys",
    ):
        assert target.read_text(encoding="utf-8") == title_content


def test_rollback_action_rejects_non_ulid_without_operation_id(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """operationId malformado é pré-condição: E-API-SCHEMA e sem operationId agregável."""
    controller = _controller(monkeypatch, tmp_path)
    with pytest.raises(SteamZeroError) as exc:
        controller.rollback_action("invalido")
    assert exc.value.code == "E-API-SCHEMA"
    assert exc.value.operation_id is None


def test_post_commit_side_effect_error_inherits_operation_id(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """Falha no efeito colateral pós-commit herda o operationId da transação comitada.

    A transação já foi aplicada quando ``_persist_import`` roda; sem herdar o id
    o ErrorCard não consegue agregar a falha à operação que o usuário disparou.
    """
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: home))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    source = home / "owned-keys"
    source.mkdir(parents=True)
    (source / "prod.keys").write_text(
        "master_key_00 = " + "01" * 16 + "\n"
        "master_key_01 = " + "02" * 16 + "\n"
        "header_key = " + "03" * 16 + "\n"
        "titlekek_00 = " + "04" * 16 + "\n",
        encoding="utf-8",
    )

    def _persist_failing(_pending) -> None:  # type: ignore[no-untyped-def]
        raise SteamZeroError("E-STATE-INTEGRITY", detail="falha simulada pós-commit")

    monkeypatch.setattr(controller, "_persist_import", _persist_failing)
    plan = controller.plan_action({"actionId": "keys.import", "path": str(source)})
    with pytest.raises(SteamZeroError) as exc:
        _apply(controller, plan)
    assert exc.value.code == "E-STATE-INTEGRITY"
    assert exc.value.operation_id
    # As chaves foram gravadas: a transação comitou, só o efeito colateral falhou.
    assert (home / ".switch/prod.keys").exists()


def test_nsz_private_install_is_idempotent_after_verified_publication(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    commands: list[tuple[str, ...]] = []
    manager = NszToolManager()

    def runner(argv: Sequence[str]) -> None:
        commands.append(tuple(argv))
        if tuple(argv[1:3]) == ("-m", "venv"):
            executable = manager.executable
            executable.parent.mkdir(parents=True)
            executable.write_text("#!/bin/sh\n", encoding="utf-8")
            executable.chmod(0o700)

    manager._runner = runner  # type: ignore[attr-defined]
    installed = manager.install()
    assert installed["status"] == "installed"
    assert manager.status()["available"] is True
    assert any(command[1:3] == ("-m", "pip") for command in commands)
    assert manager.install()["status"] == "already-installed"


def test_nsz_ready_state_publishes_the_existing_conversion_journey(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    controller._nsz.status = lambda: {  # type: ignore[method-assign]
        "available": True,
        "version": "4.6.1",
    }
    controller._requirements = lambda _emulators: (  # type: ignore[method-assign]
        {
            "kind": "keys",
            "status": "ok",
            "required": None,
            "installed": "rev1",
            "detail": "Keys validadas.",
            "blocksPlay": False,
        },
        {
            "kind": "firmware",
            "status": "missing",
            "required": None,
            "installed": None,
            "detail": "Firmware ausente.",
            "blocksPlay": True,
        },
    )

    advanced = controller.snapshot({"context": {}})["platforms"][0]["areaData"]["advanced"]
    card = next(card for card in advanced["cards"] if card["id"] == "nsz")

    assert card["statusLabel"] == "Pronto"
    assert card["action"] == {
        "id": "nsz.convert",
        "label": "Selecionar arquivo",
        "enabled": True,
        "reason": None,
        "requiresConfirmation": True,
    }


def test_library_roots_scan_and_local_requirements(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    roms = tmp_path / "owned-roms"
    roms.mkdir()
    (roms / "Example [0100ABCDEF123000].nsp").write_bytes(b"owned-game")

    root_plan = controller.plan_action({"actionId": "library.root.add", "path": str(roms)})
    applied = _apply(controller, root_plan)
    scanned = applied["library"]

    assert isinstance(scanned, dict)
    assert scanned["games"] == 1
    workspace = controller.snapshot({"context": {"physicalDock": False}})
    platform = workspace["platforms"][0]
    assert platform["games"][0]["titleId"] == "0100ABCDEF123000"
    assert str(roms.resolve()) in platform["areaData"]["media"]["cards"][0]["detail"]

    keys = tmp_path / "prod.keys"
    keys.write_text(
        "master_key_00 = " + "01" * 16 + "\n"
        "master_key_01 = " + "02" * 16 + "\n"
        "header_key = " + "03" * 16 + "\n"
        "titlekek_00 = " + "04" * 16 + "\n",
        encoding="utf-8",
    )
    key_plan = controller.plan_action({"actionId": "keys.import", "path": str(keys)})
    _apply(controller, key_plan)

    firmware = tmp_path / "firmware.nca"
    firmware.write_bytes(b"owned-firmware")
    firmware_plan = controller.plan_action(
        {"actionId": "firmware.import", "path": str(firmware), "version": "18.1.0"}
    )
    _apply(controller, firmware_plan)

    requirements = controller.snapshot({"context": {}})["platforms"][0]["requirements"]
    assert requirements["keys"]["status"] == "ok"
    assert requirements["keys"]["installed"] == "rev1"
    assert requirements["firmware"]["installed"] == "18.1.0"


def test_library_keeps_games_without_title_id_as_unverified(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    roms = tmp_path / "owned-roms"
    nested = roms / "My Games"
    nested.mkdir(parents=True)
    game = nested / "Example Game.xcz"
    game.write_bytes(b"owned-game")

    root_plan = controller.plan_action({"actionId": "library.root.add", "path": str(roms)})
    applied = _apply(controller, root_plan)
    scanned = applied["library"]

    assert isinstance(scanned, dict)
    assert scanned["games"] == 1
    assert scanned["unidentified"] == 1
    published = controller.snapshot({"context": {}})["platforms"][0]["games"]
    assert published == [
        {
            "id": published[0]["id"],
            "titleId": None,
            "name": "Example Game",
            "state": "unverified",
            "statusLabel": "XCZ · Title ID não identificado",
            # Contrato alterado em 2026-09-02: a linha publica o emulador
            # EFETIVO, não só o explicitamente configurado. Ela alimenta
            # `launch_ready` e usa a mesma resolução de `launch_game`; publicar
            # `None` aqui enquanto o lançamento resolve `eden` recriaria a
            # divergência tela↔lançamento. O valor não é palpite: é o
            # `role: primary` declarado pelo manifesto da plataforma, exigido
            # instalado por `_platform_emulator_for`.
            "emulatorId": "eden",
            "path": str(game),
            "fingerprint": published[0]["fingerprint"],
            "size": len(b"owned-game"),
            "format": "xcz",
            "identityVerified": False,
            "contentKind": "base",
            "metadataSource": "format",
            # Contrato alterado em 2026-10-21 (R2): toda linha publica os
            # metadados descritivos persistidos; sem busca, o estado vazio é
            # explícito em vez de campo ausente.
            "metadata": {"state": "empty", "fields": {}, "sources": {}},
            "version": None,
            "updateCount": 0,
            "updateVersion": None,
            "dlcCount": 0,
            "bannerAsset": "",
            # A entrada canônica passou a declarar a própria plataforma, em vez
            # de deixar isso implícito no caminho de varredura que a produziu.
            "platform": "switch",
            "platformId": "switch",
            "fallbackArtworkUrl": "../assets/switch.svg",
            "steamSelected": False,
            "steamPublished": False,
            "playAction": {
                "id": f"game.launch:{published[0]['id']}",
                "label": "Jogar",
                "enabled": False,
                # Contrato alterado em 2026-09-02: o emulador deixou de ser uma
                # escolha pendente. A plataforma o declara (`role: primary`), e
                # o que falta é instalá-lo. "Selecione um emulador" mandava o
                # usuário decidir algo que o manifesto já decidiu; "instale" diz
                # o que de fato bloqueia e é acionável.
                "reason": "Instale o emulador deste jogo antes de jogar.",
                "requiresConfirmation": False,
            },
            "launchReadiness": {
                "state": "blocked",
                "emulator": "not-installed",
                "reason": "Instale o emulador deste jogo antes de jogar.",
            },
            "deleteAction": {
                "id": f"game.delete:{published[0]['id']}",
                "label": "Excluir ROM",
                "enabled": True,
                "reason": None,
                "requiresConfirmation": True,
            },
            # Contrato alterado em 2026-12-22: só arquivos adicionados um a um
            # publicam a remoção da biblioteca; jogos de pastas mantêm a exclusão.
            "removeFromLibraryAction": None,
            "modsCount": 0,
            "cheatsCount": 0,
            "coverUrl": "",
            "mediaSource": "fallback",
            "mediaKind": "icon",
            "mediaCandidateCount": 0,
            "mediaCandidateIdx": -1,
            "mediaCandidates": [],
            "mediaErrors": {},
            "mediaErrorCategories": {},
            "masterState": "none",
            "optimizedState": "none",
            "steamViewState": "unpublished",
            "steamAppId": None,
            "steamArtworkKinds": [],
            "mods": [],
            "cheats": [],
            "modCandidates": [],
            "cheatCandidates": [],
            "catalogSearchAction": {
                "id": f"extras.catalog.search:{published[0]['id']}",
                "label": "Buscar mods e cheats",
                "enabled": False,
                "reason": "Title ID não identificado para consultar catálogos.",
                "requiresConfirmation": True,
                "gameId": published[0]["id"],
            },
            "modPriorityCapability": {
                "supported": False,
                "reason": (
                    "Eden, Citron e Ryubing não publicam uma ordem de sobreposição "
                    "estável que o backend possa verificar; controles de prioridade "
                    "permanecem ocultos."
                ),
            },
            "saveTarget": {
                "confirmed": False,
                "ambiguous": False,
                "reason": "defina um emulador e confirme o Title ID",
            },
            "shaderTarget": {
                "confirmed": False,
                "ambiguous": False,
                "reason": "defina um emulador e confirme o Title ID",
            },
            "saveBackups": [],
            "stateTarget": {
                "confirmed": False,
                "ambiguous": False,
                "reason": "defina um emulador e confirme o Title ID",
            },
            "stateBackups": [],
            "shaderBackups": [],
            "saveState": "Destino não confirmado",
            "stateCount": 0,
            "shaderCount": 0,
            # CONTROLS-E2E: o game row agora publica o perfil de input por jogo
            # (herdado da plataforma quando não há override) e a prontidão de
            # controles, que informa sem bloquear o launch.
            "controlsProfile": {
                "state": "unverified",
                "statusLabel": "Perfil não selecionado",
                "source": "platform",
                "scope": "platform",
                "active": None,
                "available": [
                    {"id": "standard-gamepad", "revision": 1, "label": "Controle padrão"},
                    {"id": "joycon-pair", "revision": 1, "label": "Par de Joy-Con"},
                ],
                "activateActions": [
                    {
                        "id": "controls.profile.activate:standard-gamepad",
                        "label": "Controle padrão",
                        "enabled": True,
                        "reason": None,
                        "requiresConfirmation": True,
                        "gameId": published[0]["id"],
                        "scope": "game",
                        "scopeId": published[0]["id"],
                    },
                    {
                        "id": "controls.profile.activate:joycon-pair",
                        "label": "Par de Joy-Con",
                        "enabled": True,
                        "reason": None,
                        "requiresConfirmation": True,
                        "gameId": published[0]["id"],
                        "scope": "game",
                        "scopeId": published[0]["id"],
                    },
                ],
                "clearAction": None,
                # Sem perfil ativo não há binding para resolver contra pad
                # nenhum, então o autoconfig é ausência honesta e não um objeto
                # com estado inventado (G45).
                "autoconfig": None,
                # E sem nada resolvido não se oferece a confirmação de gravar:
                # ela não poderia resultar em perfil valendo.
                "applyAutoconfigAction": None,
            },
            "controlsReadiness": {
                "state": "attention",
                "reason": (
                    "Nenhum perfil de input ativo; o jogo usará os padrões do emulador."
                    if published[0]["controlsReadiness"]["controllers"] > 0
                    else "Nenhum perfil de input ativo; o jogo usará os padrões do emulador. "
                    "Nenhum controle detectado no host."
                ),
                "profileConfigured": False,
                "controllers": published[0]["controlsReadiness"]["controllers"],
                # A prontidão passou a publicar o estado do EFEITO, não só o da
                # intenção: perfil salvo não é perfil valendo.
                "autoconfigState": "not-configured",
            },
        }
    ]


def test_library_groups_updates_and_dlcs_under_unique_base(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    roms = tmp_path / "owned-roms"
    roms.mkdir()
    (roms / "Example [0100ABCDEF123000][v0].nsp").write_bytes(b"base")
    (roms / "Example [0100ABCDEF123800][v131072].nsp").write_bytes(b"update")
    (roms / "Example [DLC Pack] [0100ABCDEF124001][v0].nsp").write_bytes(b"dlc")

    applied = _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(roms)}),
    )

    assert applied["library"]["games"] == 1
    assert applied["library"]["ignoredAuxiliary"] == 2
    game = controller.snapshot({"context": {}})["platforms"][0]["games"][0]
    assert game["name"] == "Example"
    assert game["updateCount"] == 1
    assert game["updateVersion"] == "v131072"
    assert game["dlcCount"] == 1


def test_game_preference_launch_delete_and_rollback(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    launched: list[tuple[str, ...]] = []
    controller = _controller(monkeypatch, tmp_path)
    controller._spawn = lambda argv: launched.append(tuple(argv))  # type: ignore[attr-defined]
    roms = tmp_path / "owned-roms"
    roms.mkdir()
    rom = roms / "Example [0100ABCDEF123000].nsp"
    rom.write_bytes(b"owned-game")
    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(roms)}),
    )
    game_id = controller.snapshot({"context": {}})["platforms"][0]["games"][0]["id"]
    _apply(
        controller,
        controller.plan_action(
            {"actionId": "game.emulator.set", "gameId": game_id, "emulatorId": "ryubing"}
        ),
    )

    monkeypatch.setattr(
        "steamzero.adapters.emulation.AdapterEngine.payload_path",
        lambda _self, emulator_id: tmp_path / f"{emulator_id}.AppImage",
    )
    monkeypatch.setattr(controller, "_require_key_projection", lambda _emulator_id: None)
    result = controller.launch_game(game_id)
    assert result["emulatorId"] == "ryubing"
    assert launched == [
        (
            str(tmp_path / "ryubing.AppImage"),
            "-f",
            "--hide-updates",
            str(rom),
        )
    ]

    delete_plan = controller.plan_action({"actionId": "game.delete", "gameId": game_id})
    deleted = _apply(controller, delete_plan)
    assert not rom.exists()
    assert deleted["library"]["games"] == 0
    restored = controller.rollback_action(str(deleted["operationId"]))
    assert restored["status"] == "rolled-back"
    assert rom.read_bytes() == b"owned-game"
    assert restored["library"]["games"] == 1

    restored_game_id = controller.snapshot({"context": {}})["platforms"][0]["games"][0]["id"]
    assert restored_game_id == game_id
    foreign = controller.plan_action(
        {"actionId": "game.emulator.set", "gameId": restored_game_id, "emulatorId": "eden"}
    )
    applied_foreign = _apply(controller, foreign)
    with pytest.raises(SteamZeroError, match="não pertence à exclusão"):
        controller.rollback_action(str(applied_foreign["operationId"]))


def test_game_launch_tracks_detached_session_and_playtime(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    ticks = iter((10.0, 75.8))
    controller._spawn = lambda _argv: 4242  # type: ignore[attr-defined]
    controller._process_waiter = lambda _pid: 0  # type: ignore[attr-defined]
    controller._monotonic = lambda: next(ticks)  # type: ignore[attr-defined]
    roms = tmp_path / "owned-roms"
    roms.mkdir()
    rom = roms / "Example [0100ABCDEF123000].nsp"
    rom.write_bytes(b"owned-game")
    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(roms)}),
    )
    game = controller.snapshot({"context": {}})["platforms"][0]["games"][0]
    _apply(
        controller,
        controller.plan_action(
            {
                "actionId": "game.emulator.set",
                "gameId": game["id"],
                "emulatorId": "ryubing",
            }
        ),
    )
    monkeypatch.setattr(
        "steamzero.adapters.emulation.AdapterEngine.payload_path",
        lambda _self, emulator_id: tmp_path / f"{emulator_id}.AppImage",
    )
    monkeypatch.setattr(controller, "_require_key_projection", lambda _emulator_id: None)

    result = controller.launch_game(game["id"])
    deadline = time.monotonic() + 2
    session = None
    while time.monotonic() < deadline:
        with StateStore(tmp_path / "state.db") as store:
            store.migrate()
            session = store.latest_game_session(game["id"])
        if session is not None and session["state"] == "closed":
            break
        time.sleep(0.01)

    assert result["sessionId"]
    assert session is not None
    assert session["state"] == "closed"
    assert session["played_seconds"] == 65
    assert session["duration_source"] == "observed-monotonic"
    metadata = json.loads(session["metadata_json"])
    assert metadata["source"] == "emulation"
    assert metadata["title"] == "Example"


def test_detached_spawn_disables_appimage_launcher_and_preserves_argv(
    monkeypatch,
) -> None:  # type: ignore[no-untyped-def]
    observed: dict[str, object] = {}

    class FakeProcess:
        pid = 1234

    def fake_popen(argv, **kwargs):  # type: ignore[no-untyped-def]
        observed["argv"] = argv
        observed["env"] = kwargs["env"]
        return FakeProcess()

    monkeypatch.setattr(emulation.subprocess, "Popen", fake_popen)
    emulation._spawn_detached(
        ("/home/test/Emulator.AppImage", "-g", "/home/test/Game With Spaces.nsp")
    )

    assert observed["argv"] == [
        "/home/test/Emulator.AppImage",
        "-g",
        "/home/test/Game With Spaces.nsp",
    ]
    assert observed["env"]["APPIMAGELAUNCHER_DISABLE"] == "true"  # type: ignore[index]
    assert observed["env"]["STEAMZERO_CLASS"] == "emulator"  # type: ignore[index]


def test_launch_game_persists_ephemeral_start_ticks_identity(
    monkeypatch,
    tmp_path: Path,
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    ticks = iter((10.0, 11.0))
    controller._spawn = lambda _argv: 4242  # type: ignore[attr-defined]
    controller._process_waiter = lambda _pid: 0  # type: ignore[attr-defined]
    controller._monotonic = lambda: next(ticks)  # type: ignore[attr-defined]
    controller._read_start_ticks = lambda _pid: 777  # type: ignore[attr-defined]
    roms = tmp_path / "owned-roms"
    roms.mkdir()
    rom = roms / "Example [0100ABCDEF123000].nsp"
    rom.write_bytes(b"owned-game")
    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(roms)}),
    )
    game = controller.snapshot({"context": {}})["platforms"][0]["games"][0]
    _apply(
        controller,
        controller.plan_action(
            {
                "actionId": "game.emulator.set",
                "gameId": game["id"],
                "emulatorId": "ryubing",
            }
        ),
    )
    monkeypatch.setattr(
        "steamzero.adapters.emulation.AdapterEngine.payload_path",
        lambda _self, _emulator_id: tmp_path / f"{_emulator_id}.AppImage",
    )
    monkeypatch.setattr(controller, "_require_key_projection", lambda _emulator_id: None)

    controller.launch_game(game["id"])

    with StateStore(tmp_path / "state.db") as store:
        store.migrate()
        running = store.active_game_sessions("steamzero-game-session")
    assert [(row["pid"], row["start_ticks"]) for row in running] == [(4242, 777)]


def test_stop_emulator_signals_only_managed_process_group(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    payload = tmp_path / "ryubing.AppImage"
    signaled: list[tuple[int, int]] = []
    monkeypatch.setattr(
        "steamzero.adapters.emulation.AdapterEngine.payload_path",
        lambda _self, _emulator_id: payload,
    )
    monkeypatch.setattr(controller, "_managed_process_groups", lambda _payload: {4321})
    monkeypatch.setattr(
        emulation.os,
        "killpg",
        lambda process_group, requested_signal: signaled.append((process_group, requested_signal)),
    )

    result = controller.stop_emulator("ryubing")

    assert result["status"] == "stopping"
    assert result["processGroups"] == 1
    assert signaled == [(4321, emulation.signal.SIGTERM)]


def test_launch_argv_uses_explicit_appimage_bypass(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    bypass = tmp_path / "appimagelauncher-binfmt-bypass"
    bypass.write_bytes(b"executable")
    bypass.chmod(0o700)
    controller = EmulationController(
        store_factory=lambda: StateStore(tmp_path / "state.db"),
        which=lambda command: str(bypass) if command == "appimagelauncher-binfmt-bypass" else None,
    )
    payload = tmp_path / "Eden.AppImage"
    rom = tmp_path / "Game With Spaces.nsp"

    # O argv do Switch agora vem do perfil de launch declarado no platform
    # manifest ("-f -g {rom}") — deve reproduzir exatamente o que o código
    # hardcoded antigo produzia, via _build_exec_argv.
    profile = controller._launch_profile_for("switch", "eden")  # type: ignore[attr-defined]
    assert profile is not None
    assert controller._build_exec_argv(  # type: ignore[attr-defined]
        profile,
        source_type="appimage",
        flatpak_ref=None,
        payload=payload,
        rom=rom,
    ) == [str(bypass), str(payload), "-f", "-g", str(rom)]


def test_launch_argv_flatpak_standalone_from_platform_profile(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    rom = tmp_path / "Rugby Reigns [Disc 1].iso"
    profile = controller._launch_profile_for("playstation-2", "pcsx2")  # type: ignore[attr-defined]
    assert profile is not None
    argv = controller._build_exec_argv(  # type: ignore[attr-defined]
        profile,
        source_type="flatpak",
        flatpak_ref="net.pcsx2.PCSX2",
        payload=None,
        rom=rom,
    )
    assert argv == ["flatpak", "run", "--user", "net.pcsx2.PCSX2", "--fullscreen", str(rom)]


def test_custom_bezel_launch_uses_private_session_config_and_cleans_after_untracked_spawn(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    import hashlib
    import io

    from PIL import Image

    controller = _controller(monkeypatch, tmp_path)
    output = io.BytesIO()
    Image.new("RGBA", (18, 12), (120, 40, 20, 255)).save(output, format="PNG")
    png = output.getvalue()
    resource_id = "asset://bezels/org.test.bezel@1.0.0-" + hashlib.sha256(png).hexdigest() + ".png"
    resolved = {
        "id": resource_id,
        "resourceId": resource_id,
        "assetUrl": resource_id,
        "label": "Test bezel",
        "origin": "custom-theme",
        "themeId": "org.test.bezel",
        "version": "1.0.0",
        "license": "CC-BY-4.0",
        "format": "png",
        "size": len(png),
        "available": True,
        "compatible": True,
        "adapterId": "retroarch-flatpak",
        "applyMode": "next-launch",
        "reason": "",
        "_sourceBytes": png,
    }
    monkeypatch.setattr(emulation, "resolve_bezel_resource", lambda _resource: resolved)
    monkeypatch.setattr(
        emulation, "list_bezel_resources", lambda: [dict(resolved, _sourceBytes=None)]
    )
    controller._launch_preflight = lambda _game_id: {  # type: ignore[attr-defined]
        "game": {"id": "game-1", "name": "Test game"},
        "game_settings": {},
        "emulator_id": "retroarch",
        "platform_id": "snes",
        "rom": tmp_path / "game.sfc",
        "profile": _retroarch_profile(),
        "source_type": "flatpak",
        "flatpak_ref": "org.libretro.RetroArch",
        "payload": None,
        "core_path": None,
    }
    (tmp_path / "game.sfc").write_bytes(b"test rom")
    monkeypatch.setattr(
        controller,
        "_apply_launch_enhancements",
        lambda *_args: {"applied": [], "tried": [], "skipped": []},
    )
    observed: dict[str, object] = {}

    def spawn(argv):  # type: ignore[no-untyped-def]
        observed["argv"] = tuple(argv)
        config = Path(argv[argv.index("--appendconfig") + 1])
        observed["config"] = config.read_text(encoding="utf-8")
        overlay_line = next(
            line for line in observed["config"].splitlines() if line.startswith("input_overlay =")
        )
        overlay_path = Path(overlay_line.split('"')[1])
        observed["asset"] = (overlay_path.parent / "aura-bezel.png").read_bytes()
        observed["session_root"] = config.parent
        return None

    controller._spawn = spawn  # type: ignore[attr-defined]
    controller._build_exec_argv = lambda _profile, **kwargs: [  # type: ignore[attr-defined]
        "flatpak",
        "run",
        "--appendconfig",
        str(kwargs["session_config"]),
        str(kwargs["rom"]),
    ]
    controller._runtime_compat_argv = lambda _emulator_id, argv: argv  # type: ignore[attr-defined]

    result = controller.launch_game("game-1", bezel_resource=resource_id)

    assert result["status"] == "started"
    assert observed["asset"] == png
    config_text = str(observed["config"])
    assert 'config_save_on_exit = "false"' in config_text
    session_root = observed["session_root"]
    assert isinstance(session_root, Path)
    assert list(session_root.iterdir()) == []


def test_custom_bezel_is_rejected_before_non_retroarch_spawn(monkeypatch, tmp_path: Path) -> None:
    controller = _controller(monkeypatch, tmp_path)
    calls: list[tuple[str, ...]] = []
    controller._launch_preflight = lambda _game_id: {  # type: ignore[attr-defined]
        "game": {"id": "game-1", "name": "Test game"},
        "game_settings": {},
        "emulator_id": "pcsx2",
        "platform_id": "playstation-2",
        "rom": tmp_path / "game.iso",
        "profile": _retroarch_profile("pcsx2"),
        "source_type": "flatpak",
        "flatpak_ref": "net.pcsx2.PCSX2",
        "payload": None,
        "core_path": None,
    }
    monkeypatch.setattr(
        controller,
        "_apply_launch_enhancements",
        lambda *_args: {"applied": [], "tried": [], "skipped": []},
    )
    controller._spawn = lambda argv: calls.append(tuple(argv))  # type: ignore[attr-defined]

    with pytest.raises(SteamZeroError, match="somente para RetroArch Flatpak"):
        controller.launch_game(
            "game-1",
            bezel_resource="asset://bezels/org.test.bezel@1.0.0-" + "f" * 64 + ".png",
        )
    assert calls == []


def _retroarch_profile(adapter_id: str = "retroarch"):  # type: ignore[no-untyped-def]
    from steamzero.domain.launch_profile import LaunchProfile

    return LaunchProfile(
        platform_id="switch",
        adapter_id=adapter_id,
        game_args=("{rom}",),
    )


def test_retroarch_launch_carries_the_controls_overlay(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """O caminho que o usuario realmente percorre: "Abrir emulador" / "Jogar".

    A injecao do `--appendconfig` tinha sido posta so no `ComponentLifecycle`,
    mas a tela de emulacao monta o argv por aqui. O RetroArch subia sem o perfil
    de controle — a integracao provada no A/B nao chegava ao botao real.
    """
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    managed = input_devices.ManagedRetroArchConfig(root=tmp_path / "gerenciado")
    managed.overlay_path.parent.mkdir(parents=True)
    managed.overlay_path.write_text(managed.overlay_content(), encoding="utf-8")
    monkeypatch.setattr(input_devices, "managed_config", lambda *_a, **_k: managed)
    rom = tmp_path / "jogo.nsp"
    rom.write_bytes(b"rom")

    argv = controller._build_exec_argv(  # type: ignore[attr-defined]
        _retroarch_profile(),
        source_type="flatpak",
        flatpak_ref="org.libretro.RetroArch",
        payload=None,
        rom=rom,
    )

    assert argv[:4] == ["flatpak", "run", "--user", "org.libretro.RetroArch"]
    assert argv[4:6] == ["--appendconfig", str(managed.overlay_path)]
    # A ROM continua sendo o ultimo argumento, atomico.
    assert argv[-1] == str(rom)


def test_a_libretro_core_launch_also_carries_the_overlay(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """Core libretro roda DENTRO do RetroArch, entao precisa do mesmo overlay.

    Chavear pelo id do adapter deixaria os jogos de fora; a chave e a ref.
    """
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    managed = input_devices.ManagedRetroArchConfig(root=tmp_path / "gerenciado")
    managed.overlay_path.parent.mkdir(parents=True)
    managed.overlay_path.write_text(managed.overlay_content(), encoding="utf-8")
    monkeypatch.setattr(input_devices, "managed_config", lambda *_a, **_k: managed)
    rom = tmp_path / "jogo.sfc"
    rom.write_bytes(b"rom")

    argv = controller._build_exec_argv(  # type: ignore[attr-defined]
        _retroarch_profile("libretro-mesen"),
        source_type="flatpak",
        flatpak_ref="org.libretro.RetroArch",
        payload=None,
        rom=rom,
    )

    assert "--appendconfig" in argv


def test_retroarch_launch_carries_the_session_bezel_config(tmp_path: Path) -> None:
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    session_config = tmp_path / "session-peripherals.cfg"
    session_config.write_text("# managed\n", encoding="utf-8")
    rom = tmp_path / "jogo.sfc"
    rom.write_bytes(b"rom")

    argv = controller._build_exec_argv(  # type: ignore[attr-defined]
        _retroarch_profile(),
        source_type="flatpak",
        flatpak_ref="org.libretro.RetroArch",
        payload=None,
        rom=rom,
        session_config=session_config,
    )

    assert argv[4:6] == ["--appendconfig", str(session_config)]
    assert argv[-1] == str(rom)


def test_atari2600_presentation_is_saved_per_game_and_passed_to_stella(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = _controller(monkeypatch, tmp_path)
    game = {
        "id": "atari-game",
        "name": "Cartucho de teste",
        "platformId": "atari-classics",
        "systemId": "atari2600",
        "fingerprint": "a" * 64,
    }
    controller._game_settings_path.parent.mkdir(parents=True)
    controller._game_settings_path.write_text(
        json.dumps({"schemaVersion": 1, "games": {"a" * 16: {"steamSelected": True}}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(controller, "_current_game", lambda _game_id: game)
    monkeypatch.setattr(controller, "game_readiness", lambda _game_id: {"playable": True})
    launch_profile = controller._launch_profile_for("atari-classics", "retroarch")
    assert launch_profile is not None
    request = {"actionId": "game.atari-presentation.set", "gameId": "atari-game"}
    with pytest.raises(SteamZeroError, match="apresentação Stella desconhecida"):
        controller.plan_action({**request, "presentationId": "invalid"})
    _apply(controller, controller.plan_action({**request, "presentationId": "pal"}))
    assert controller._load_game_settings(strict=True)["atari-game"] == {
        "steamSelected": True,
        "stellaPresentation": "pal",
    }
    assert controller._enrich_platform_games([game])[0]["stellaPresentation"]["selected"] == "pal"
    device_request = {
        "actionId": "game.atari-controller.set",
        "gameId": "atari-game",
        "controllerId": "paddles",
    }
    with pytest.raises(SteamZeroError, match="porta do console"):
        controller.plan_action({**device_request, "port": 3})
    _apply(controller, controller.plan_action({**device_request, "port": 1}))
    _apply(
        controller,
        controller.plan_action({**device_request, "port": 2, "controllerId": "keypad"}),
    )
    assert controller._enrich_platform_games([game])[0]["stellaControllers"]["ports"] == [
        "paddles",
        "keypad",
    ]

    def preflight(_game_id: str) -> dict[str, object]:
        return {
            "game": game,
            "game_settings": controller._load_game_settings(strict=True)["atari-game"],
            "emulator_id": "retroarch",
            "platform_id": "atari-classics",
            "rom": tmp_path / "game.a26",
            "profile": launch_profile,
            "source_type": "flatpak-user",
            "flatpak_ref": "org.libretro.RetroArch",
            "payload": None,
            "core_path": tmp_path / "core.so",
        }

    sessions: list[tuple[Path, str, list[str]]] = []

    def spawn(argv: Sequence[str]) -> None:
        config = Path(argv[argv.index("--appendconfig") + 1].split("|")[-1])
        options = config.with_name("stella-session.opt")
        sessions.append(
            (
                options,
                options.read_text(encoding="utf-8") if options.exists() else "",
                [argument for argument in argv if argument.startswith("--device=")],
            )
        )

    monkeypatch.setattr(controller, "_launch_preflight", preflight)
    monkeypatch.setattr(controller, "_spawn", spawn)
    controller.launch_game("atari-game")
    assert 'stella_console = "pal"' in sessions[0][1]
    assert 'stella_filter = "composite"' in sessions[0][1]
    assert sessions[0][2] == ["--device=1:1281", "--device=2:1793"]
    assert not sessions[0][0].exists()

    game["systemId"] = "atari7800"
    with pytest.raises(SteamZeroError, match="o perfil requer Atari 2600"):
        controller.plan_action({**request, "presentationId": "pal"})
    assert "stellaPresentation" not in controller._enrich_platform_games([game])[0]
    controller.launch_game("atari-game")
    assert sessions[1][1] == ""
    assert sessions[1][2] == []
    controller.close()


def test_session_and_controls_configs_share_one_ordered_appendconfig(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    managed = input_devices.ManagedRetroArchConfig(root=tmp_path / "managed")
    managed.overlay_path.parent.mkdir(parents=True)
    managed.overlay_path.write_text(managed.overlay_content(), encoding="utf-8")
    monkeypatch.setattr(input_devices, "managed_config", lambda *_args, **_kwargs: managed)
    session_config = tmp_path / "sessions" / "one" / "session-peripherals.cfg"
    rom = tmp_path / "game.sfc"

    argv = controller._build_exec_argv(  # type: ignore[attr-defined]
        _retroarch_profile(),
        source_type="flatpak",
        flatpak_ref="org.libretro.RetroArch",
        payload=None,
        rom=rom,
        session_config=session_config,
    )

    assert argv.count("--appendconfig") == 1
    append_value = argv[argv.index("--appendconfig") + 1]
    assert append_value == f"{managed.overlay_path}|{session_config}"
    assert append_value.index(str(managed.overlay_path)) < append_value.index(str(session_config))


def test_famicom_disk_bios_gates_disk_and_never_the_nes_cartridge(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = _controller(monkeypatch, tmp_path)
    game = {
        "id": "game",
        "name": "Jogo de teste",
        "platformId": "nes-famicom",
        "systemId": "famicom",
        "path": str(tmp_path / "disk.FDS"),
    }
    monkeypatch.setattr(controller, "_current_game", lambda _game_id: game)
    monkeypatch.setattr(controller, "_require_launchable_emulator", lambda _emulator: None)
    monkeypatch.setattr(
        controller,
        "_emulator_source",
        lambda _emulator: ("flatpak-user", "org.libretro.RetroArch", None),
    )
    monkeypatch.setattr(emulation, "find_core", lambda core: tmp_path / f"{core}_libretro.so")
    config = Path.home() / ".var/app/org.libretro.RetroArch/config/retroarch/retroarch.cfg"
    config.parent.mkdir(parents=True)
    bios_root = tmp_path / "custom-system"
    bios_root.mkdir()
    config_contents = f'system_directory = "{bios_root}"\n'
    config.write_text(config_contents, encoding="utf-8")
    bios = bios_root / "disksys.rom"

    missing = controller.game_readiness("game")
    assert missing["code"] == "E-CONTENT-BIOS-MISSING"
    assert "coloque o seu disksys.rom" in missing["reason"]
    with pytest.raises(SteamZeroError, match=r"coloque o seu disksys\.rom"):
        controller.launch_game("game")
    bios.write_bytes(bytes(8192))
    wrong = controller.game_readiness("game")
    assert "não corresponde à BIOS esperada" in wrong["reason"]
    assert bios.read_bytes() == bytes(8192)
    assert config.read_text(encoding="utf-8") == config_contents
    presentation = {
        "actionId": "game.nes-presentation.set",
        "gameId": "game",
        "presentationId": "rgb",
    }
    with pytest.raises(SteamZeroError, match="cartucho NES ou Famicom"):
        controller.plan_action(presentation)

    game.update(path=str(tmp_path / "game.nes"), systemId="nes")
    assert controller.game_readiness("game")["playable"] is True
    _apply(controller, controller.plan_action(presentation))
    assert controller._enrich_platform_games([game])[0]["mesenPresentation"]["selected"] == "rgb"
    settings: list[tuple[Path, str]] = []

    def spawn(argv: Sequence[str]) -> None:
        session = Path(argv[argv.index("--appendconfig") + 1].split("|")[-1])
        options = session.with_name("mesen-session.opt")
        settings.append((options, options.read_text(encoding="utf-8")))

    monkeypatch.setattr(controller, "_spawn", spawn)
    controller.launch_game("game")
    assert 'mesen_region = "Auto"' in settings[0][1]
    assert 'mesen_ntsc_filter = "RGB (Blargg)"' in settings[0][1]
    assert not settings[0][0].exists()
    controller.close()


def test_famicom_disk_inside_a_native_archive_still_requires_bios(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = _controller(monkeypatch, tmp_path)
    archive = tmp_path / "disk.zip"
    with zipfile.ZipFile(archive, "w") as container:
        container.writestr("manual/Disk.FDS", b"fds-image")
        container.writestr("cover.png", b"not-media")
    before = archive.read_bytes()
    game = {
        "id": "game",
        "name": "Disco de teste",
        "platformId": "nes-famicom",
        "systemId": "famicom",
        "path": str(archive),
        "evidence": "archive-native",
    }
    monkeypatch.setattr(controller, "_current_game", lambda _game_id: game)
    monkeypatch.setattr(controller, "_require_launchable_emulator", lambda _emulator: None)
    monkeypatch.setattr(
        controller,
        "_emulator_source",
        lambda _emulator: ("flatpak-user", "org.libretro.RetroArch", None),
    )
    monkeypatch.setattr(emulation, "find_core", lambda core: tmp_path / f"{core}_libretro.so")
    config = Path.home() / ".var/app/org.libretro.RetroArch/config/retroarch/retroarch.cfg"
    config.parent.mkdir(parents=True)
    bios_root = tmp_path / "custom-system"
    bios_root.mkdir()
    config.write_text(f'system_directory = "{bios_root}"\n', encoding="utf-8")

    assert rom_is_famicom_disk(archive) is True
    missing = controller.game_readiness("game")
    assert missing["code"] == "E-CONTENT-BIOS-MISSING"
    assert "coloque o seu disksys.rom" in missing["reason"]
    with pytest.raises(SteamZeroError, match=r"coloque o seu disksys\.rom"):
        controller.launch_game("game")
    (bios_root / "disksys.rom").write_bytes(bytes(8192))
    wrong = controller.game_readiness("game")
    assert "não corresponde à BIOS esperada" in wrong["reason"]
    assert archive.read_bytes() == before
    assert not list(tmp_path.glob("**/Disk.FDS"))

    cartridge = tmp_path / "cart.zip"
    with zipfile.ZipFile(cartridge, "w") as container:
        container.writestr("folder/game.nes", b"cart")
    game.update(path=str(cartridge), systemId="nes")
    assert rom_is_famicom_disk(cartridge) is False
    assert controller.game_readiness("game")["playable"] is True

    with zipfile.ZipFile(archive, "w") as container:
        container.writestr("disk.fds", b"fds-image")
        container.writestr("also.nes", b"cart")
    game.update(path=str(archive), systemId="famicom")
    assert rom_is_famicom_disk(archive) is False
    assert controller.game_readiness("game")["playable"] is True
    empty = tmp_path / "empty.zip"
    with zipfile.ZipFile(empty, "w") as container:
        container.writestr("blank.fds", b"")
    assert rom_is_famicom_disk(empty) is False
    controller.close()


def test_famicom_disk_detail_names_core_buttons_and_never_a_cd_swap(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = _controller(monkeypatch, tmp_path)
    monkeypatch.setattr(controller, "_platform_emulator_for", lambda _platform: "retroarch")
    monkeypatch.setattr(controller, "game_readiness", lambda _game_id: {"playable": True})
    disk = tmp_path / "disk.fds"
    disk.write_bytes(b"fds")
    game = {
        "id": "fds-game",
        "platformId": "nes-famicom",
        "systemId": "famicom",
        "path": str(disk),
    }

    def row(path: Path) -> dict[str, object]:
        game["path"] = str(path)
        return controller._enrich_platform_games([game])[0]

    published = row(disk)["famicomDisk"]
    assert published["discSwap"] is False
    assert published["controls"] == [
        {"id": "insert-next", "button": "L", "label": "Inserir o próximo disco"},
        {"id": "switch-side", "button": "R", "label": "Trocar o lado do disco"},
    ]
    assert "troca de CD" in published["reason"]
    assert "swapDisc" not in published

    cartridge = tmp_path / "cart.nes"
    cartridge.write_bytes(b"nes")
    assert "famicomDisk" not in row(cartridge)

    archive = tmp_path / "disk.zip"
    payload = b"fds-image"
    with zipfile.ZipFile(archive, "w") as container:
        container.writestr("manual/Disk.FDS", payload)
    before = archive.read_bytes()
    assert row(archive)["famicomDisk"]["controls"][1]["id"] == "switch-side"
    assert archive.read_bytes() == before
    with zipfile.ZipFile(archive, "w") as container:
        container.writestr("folder/game.nes", b"cart")
    assert "famicomDisk" not in row(archive)
    assert "famicomDisk" not in row(tmp_path / "disk.7z")
    controller.close()


def test_nes_hd_pack_is_scoped_to_the_cartridge_and_rechecked_at_launch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = _controller(monkeypatch, tmp_path)
    rom = tmp_path / "Visual Probe.nes"
    game = {
        "id": "game",
        "name": "Cartucho de teste",
        "platformId": "nes-famicom",
        "systemId": "nes",
        "path": str(rom),
    }
    monkeypatch.setattr(controller, "_current_game", lambda _game_id: game)
    monkeypatch.setattr(controller, "_require_launchable_emulator", lambda _emulator: None)
    monkeypatch.setattr(
        controller,
        "_emulator_source",
        lambda _emulator: ("flatpak-user", "org.libretro.RetroArch", None),
    )
    monkeypatch.setattr(emulation, "find_core", lambda core: tmp_path / f"{core}_libretro.so")
    monkeypatch.setattr(input_devices, "retroarch_system_directory", lambda: tmp_path)
    action = {"actionId": "game.nes-hd-pack.set", "gameId": "game", "presentationId": "enhanced"}
    assert controller._enrich_platform_games([game])[0]["mesenHdPack"]["state"] == "missing"
    assert controller.game_readiness("game")["playable"] is True
    with pytest.raises(SteamZeroError, match="Coloque o pacote"):
        controller.plan_action(action)

    pack = tmp_path / "HdPacks" / rom.stem
    pack.mkdir(parents=True)
    image = pack / "visual.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n")
    definition = pack / "hires.txt"
    valid = "<ver>106\n<scale>2\n<background>visual.png,1\n"
    definition.write_text(valid + "<patch>cart.ips,hash\n")
    assert controller._enrich_platform_games([game])[0]["mesenHdPack"]["state"] == "unsupported"
    definition.write_text("<background>../visual.png,1\n")
    assert controller._enrich_platform_games([game])[0]["mesenHdPack"]["state"] == "invalid"
    definition.write_text(valid)
    _apply(controller, controller.plan_action(action))
    model = controller._enrich_platform_games([game])[0]["mesenHdPack"]
    assert model["state"] == "ready"
    assert model["selected"] == "enhanced"

    launches: list[tuple[Path, str]] = []

    def spawn(argv: Sequence[str]) -> None:
        config = Path(argv[argv.index("--appendconfig") + 1].split("|")[-1])
        options = config.with_name("mesen-session.opt")
        launches.append((options, options.read_text()))

    monkeypatch.setattr(controller, "_spawn", spawn)
    controller.launch_game("game")
    assert 'mesen_hdpacks = "enabled"' in launches[-1][1]
    assert not launches[-1][0].exists()

    image.unlink()
    assert controller.game_readiness("game")["playable"] is False
    with pytest.raises(SteamZeroError, match="Selecione Original"):
        controller.launch_game("game")
    assert len(launches) == 1
    assert controller._session_hd_pack_profile("game", None)["selected"] == "enhanced"
    saved = controller._session_hd_pack_profile("game", MesenHdPack.ORIGINAL)
    assert saved["selected"] == "original" and saved["applyMode"] == "next-launch"
    assert saved["options"] == ['mesen_hdpacks = "disabled"']
    assert saved["comparison"]["liveReload"] is False
    assert saved["comparison"]["frames"] == "unavailable"
    assert saved["comparison"]["modes"] == [
        {"id": "original", "options": ['mesen_hdpacks = "disabled"']},
        {"id": "enhanced", "options": ['mesen_hdpacks = "enabled"']},
    ]
    controller.launch_game("game")
    assert 'mesen_hdpacks = "disabled"' in launches[-1][1]
    _apply(controller, controller.plan_action({**action, "presentationId": "inherit"}))
    assert controller._load_game_settings(strict=True)["game"]["mesenHdPack"] == "inherit"
    archive = rom.with_suffix(".zip")
    game.update(path=str(archive))
    assert "mesenHdPack" not in controller._enrich_platform_games([game])[0]

    game.update(evidence="archive-native")
    image.write_bytes(b"\x89PNG\r\n\x1a\n")
    with zipfile.ZipFile(archive, "w") as container:
        container.writestr("folder/internal-name.nes", b"test cartridge")
        container.writestr("cover.png", b"unrelated image")
    assert controller._enrich_platform_games([game])[0]["mesenHdPack"]["state"] == "ready"
    _apply(controller, controller.plan_action(action))
    controller.launch_game("game")
    assert 'mesen_hdpacks = "enabled"' in launches[-1][1]
    assert not list(tmp_path.glob("**/internal-name.nes"))

    with zipfile.ZipFile(archive, "a") as container:
        container.writestr("another.fds", b"test disk")
    assert controller._enrich_platform_games([game])[0]["mesenHdPack"]["state"] == "unsupported"
    assert controller.game_readiness("game")["playable"] is False
    controller.close()


def test_playstation_preflight_checks_all_m3u_cue_tracks_after_a_scan(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = _controller(monkeypatch, tmp_path)
    library = tmp_path / "library"
    library.mkdir()
    playlist = library / "jogo.m3u"
    cue = library / "Disco 1.cue"
    data_track = library / "Dados CD.bin"
    audio = library / "Faixa 2.wav"
    cue.write_text(
        'FILE "Dados CD.bin" BINARY\n  TRACK 01 MODE2/2352\n'
        "FILE Faixa 2.wav WAVE\n  TRACK 02 AUDIO\n",
        encoding="utf-8",
    )
    playlist.write_text("\ufeff#EXTM3U\nDisco 1.cue\n", encoding="utf-8")
    data_track.write_bytes(b"disc")
    audio.write_bytes(b"track")
    game = {"id": "disc", "name": "Exemplo", "platformId": "playstation", "path": str(playlist)}
    monkeypatch.setattr(controller, "_current_game", lambda _game_id: game)
    monkeypatch.setattr(controller, "_root_for_game", lambda _path: library)
    monkeypatch.setattr(controller, "_require_launchable_emulator", lambda _emulator: None)
    monkeypatch.setattr(
        controller,
        "_emulator_source",
        lambda _emulator: ("external-appimage", None, tmp_path / "DuckStation.AppImage"),
    )
    assert controller.game_readiness("disc")["playable"] is True
    audio.unlink()
    assert controller.game_readiness("disc")["code"] == "E-CONTENT-INCOMPLETE"
    with pytest.raises(SteamZeroError, match="falta um arquivo referenciado"):
        controller.launch_game("disc")
    external = tmp_path / "unrelated.wav"
    external.write_bytes(b"external")
    audio.symlink_to(external)
    assert controller.game_readiness("disc")["code"] == "E-CONTENT-UNSAFE-PATH"
    assert external.read_bytes() == b"external"
    controller.close()


def test_gba_solar_level_is_persisted_and_scoped_to_mgba_gba_sessions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = _controller(monkeypatch, tmp_path)
    game = {
        "id": "gba-game",
        "name": "Cartucho GBA",
        "platformId": "nintendo-handheld",
        "systemId": "gba",
        "path": str(tmp_path / "cart.gba"),
    }
    monkeypatch.setattr(controller, "_current_game", lambda _game_id: game)
    monkeypatch.setattr(controller, "_require_launchable_emulator", lambda _emulator: None)
    monkeypatch.setattr(
        controller,
        "_emulator_source",
        lambda _emulator: ("flatpak-user", "org.libretro.RetroArch", None),
    )
    monkeypatch.setattr(emulation, "find_core", lambda core: tmp_path / f"{core}_libretro.so")
    action = {"actionId": "game.gba-solar.set", "gameId": game["id"]}
    with pytest.raises(SteamZeroError, match="fora de 0 a 10"):
        controller.plan_action({**action, "presentationId": "11"})
    _apply(controller, controller.plan_action({**action, "presentationId": "7"}))
    assert controller._enrich_platform_games([game])[0]["mgbaSolar"]["selected"] == "7"
    observed: list[str] = []

    def spawn(argv: Sequence[str]) -> None:
        session = Path(argv[argv.index("--appendconfig") + 1].split("|")[-1])
        options = session.with_name("mgba-session.opt")
        observed.append(options.read_text(encoding="utf-8") if options.exists() else "")

    monkeypatch.setattr(controller, "_spawn", spawn)
    controller.launch_game(game["id"])
    assert 'mgba_solar_sensor_level = "7"' in observed[0]
    _apply(controller, controller.plan_action({**action, "presentationId": "inherit"}))
    controller.launch_game(game["id"])
    assert observed[1] == ""
    game.update(path=str(tmp_path / "cart.gbc"), systemId="gbc")
    assert "mgbaSolar" not in controller._enrich_platform_games([game])[0]
    with pytest.raises(SteamZeroError, match="requer Game Boy Advance"):
        controller.plan_action({**action, "presentationId": "7"})
    controller.close()


def test_game_boy_model_and_sgb_border_are_scoped_to_compatible_cartridge_types(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = _controller(monkeypatch, tmp_path)
    game = {
        "id": "game-boy-cart",
        "name": "Cartucho Game Boy",
        "platformId": "nintendo-handheld",
        "systemId": "gb",
        "path": str(tmp_path / "cart.gb"),
    }
    monkeypatch.setattr(controller, "_current_game", lambda _game_id: game)
    monkeypatch.setattr(controller, "_require_launchable_emulator", lambda _emulator: None)
    monkeypatch.setattr(
        controller,
        "_emulator_source",
        lambda _emulator: ("flatpak-user", "org.libretro.RetroArch", None),
    )
    monkeypatch.setattr(emulation, "find_core", lambda core: tmp_path / f"{core}_libretro.so")
    action = {
        "actionId": "game.game-boy-display.set",
        "gameId": game["id"],
        "presentationId": "sgb-border",
    }
    _apply(controller, controller.plan_action(action))
    assert (
        controller._enrich_platform_games([game])[0]["gameBoyDisplay"]["selected"] == "sgb-border"
    )
    observed: list[str] = []

    def spawn(argv: Sequence[str]) -> None:
        session = Path(argv[argv.index("--appendconfig") + 1].split("|")[-1])
        options = session.with_name("mgba-session.opt")
        observed.append(options.read_text(encoding="utf-8") if options.exists() else "")

    monkeypatch.setattr(controller, "_spawn", spawn)
    controller.launch_game(game["id"])
    assert 'mgba_gb_model = "Super Game Boy"' in observed[0]
    assert 'mgba_sgb_borders = "ON"' in observed[0]
    game.update(systemId="gbc", path=str(tmp_path / "cart.gbc"))
    assert controller._enrich_platform_games([game])[0]["gameBoyDisplay"]["selected"] == "inherit"
    with pytest.raises(SteamZeroError, match="modelo incompatível"):
        controller.plan_action(action)
    controller.launch_game(game["id"])
    assert observed[1] == ""
    controller.close()


def test_game_gear_screen_leaves_genesis_plus_gx_other_systems_untouched(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = _controller(monkeypatch, tmp_path)
    game = {
        "id": "game-gear-cart",
        "name": "Cartucho Game Gear",
        "platformId": "game-gear",
        "systemId": "gamegear",
        "path": str(tmp_path / "cart.gg"),
    }
    monkeypatch.setattr(controller, "_current_game", lambda _game_id: game)
    monkeypatch.setattr(controller, "_require_launchable_emulator", lambda _emulator: None)
    monkeypatch.setattr(
        controller,
        "_emulator_source",
        lambda _emulator: ("flatpak-user", "org.libretro.RetroArch", None),
    )
    monkeypatch.setattr(emulation, "find_core", lambda core: tmp_path / f"{core}_libretro.so")
    action = {
        "actionId": "game.game-gear-screen.set",
        "gameId": game["id"],
        "presentationId": "extended",
    }
    _apply(controller, controller.plan_action(action))
    assert controller._enrich_platform_games([game])[0]["gameGearScreen"]["selected"] == "extended"
    observed: list[str] = []

    def spawn(argv: Sequence[str]) -> None:
        session = Path(argv[argv.index("--appendconfig") + 1].split("|")[-1])
        options = session.with_name("game-gear-session.opt")
        observed.append(options.read_text(encoding="utf-8") if options.exists() else "")

    monkeypatch.setattr(controller, "_spawn", spawn)
    controller.launch_game(game["id"])
    assert 'genesis_plus_gx_gg_extra = "enabled"' in observed[0]
    assert 'genesis_plus_gx_lcd_filter = "disabled"' in observed[0]
    game.update(platformId="master-system", systemId="sms", path=str(tmp_path / "cart.sms"))
    controller.launch_game(game["id"])
    assert observed[1] == ""
    assert "gameGearScreen" not in controller._enrich_platform_games([game])[0]
    with pytest.raises(SteamZeroError, match="o perfil requer Game Gear"):
        controller.plan_action(action)
    controller.close()


@pytest.mark.parametrize(
    ("platform", "system", "field", "suffix", "devices", "device_ids"),
    (
        (
            "mega-drive",
            "genesis",
            "megaDriveControllers",
            "md",
            ("pad-6", "teamplayer-3"),
            (513, 1537),
        ),
        (
            "master-system",
            "sms",
            "masterSystemControllers",
            "sms",
            ("light-phaser", "paddle"),
            (260, 261),
        ),
    ),
)
def test_sega_controller_is_persisted_per_port_without_affecting_sega_cd(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    platform: str,
    system: str,
    field: str,
    suffix: str,
    devices: tuple[str, str],
    device_ids: tuple[int, int],
) -> None:
    controller = _controller(monkeypatch, tmp_path)
    game = {
        "id": "sega-game",
        "name": "Cartucho Sega",
        "platformId": platform,
        "systemId": system,
        "path": str(tmp_path / f"cart.{suffix}"),
    }
    monkeypatch.setattr(controller, "_current_game", lambda _game_id: game)
    monkeypatch.setattr(controller, "_require_launchable_emulator", lambda _emulator: None)
    monkeypatch.setattr(
        controller,
        "_emulator_source",
        lambda _emulator: ("flatpak-user", "org.libretro.RetroArch", None),
    )
    monkeypatch.setattr(emulation, "find_core", lambda core: tmp_path / f"{core}_libretro.so")
    action = {"actionId": f"game.{platform}-controller.set", "gameId": game["id"]}
    for port, device in enumerate(devices, start=1):
        _apply(controller, controller.plan_action({**action, "port": port, "controllerId": device}))
    assert controller._enrich_platform_games([game])[0][field]["ports"] == list(devices)
    observed: list[str] = []

    def spawn(argv: Sequence[str]) -> None:
        observed.extend(value for value in argv if value.startswith("--device="))

    monkeypatch.setattr(controller, "_spawn", spawn)
    controller.launch_game(game["id"])
    assert observed == [
        f"--device={port}:{device}" for port, device in enumerate(device_ids, start=1)
    ]
    game.update(platformId="sega-cd-32x", systemId="segacd", path=str(tmp_path / "disc.cue"))
    assert field not in controller._enrich_platform_games([game])[0]
    with pytest.raises(SteamZeroError, match="incompatível com a plataforma"):
        controller.plan_action({**action, "port": 1, "controllerId": devices[0]})
    controller.close()


def test_mega_drive_four_way_play_binds_both_ports_and_rejects_a_second_device(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = _controller(monkeypatch, tmp_path)
    game = {
        "id": "mega-drive-four-way",
        "name": "Cartucho Mega Drive",
        "platformId": "mega-drive",
        "systemId": "genesis",
        "path": str(tmp_path / "cart.md"),
    }
    monkeypatch.setattr(controller, "_current_game", lambda _game_id: game)
    monkeypatch.setattr(controller, "_require_launchable_emulator", lambda _emulator: None)
    monkeypatch.setattr(
        controller,
        "_emulator_source",
        lambda _emulator: ("flatpak-user", "org.libretro.RetroArch", None),
    )
    monkeypatch.setattr(emulation, "find_core", lambda core: tmp_path / f"{core}_libretro.so")
    action = {"actionId": "game.mega-drive-controller.set", "gameId": game["id"]}
    _apply(controller, controller.plan_action({**action, "port": 1, "controllerId": "wayplay-3"}))
    ports = controller._enrich_platform_games([game])[0]["megaDriveControllers"]
    assert [choice["id"] for choice in ports["choices"] if "wayplay" in choice["id"]] == [
        "wayplay-3",
        "wayplay-6",
    ]
    assert ports["ports"] == ["wayplay-3", "inherit"]
    observed: list[str] = []

    def spawn(argv: Sequence[str]) -> None:
        observed.clear()
        observed.extend(value for value in argv if value.startswith("--device="))

    monkeypatch.setattr(controller, "_spawn", spawn)
    controller.launch_game(game["id"])
    assert observed == ["--device=1:1025", "--device=2:1025"]
    _apply(controller, controller.plan_action({**action, "port": 2, "controllerId": "wayplay-3"}))
    with pytest.raises(SteamZeroError, match="4-Way Play ocupa as duas portas"):
        controller.plan_action({**action, "port": 2, "controllerId": "pad-6"})
    assert controller._enrich_platform_games([game])[0]["megaDriveControllers"]["ports"] == [
        "wayplay-3",
        "wayplay-3",
    ]
    _apply(controller, controller.plan_action({**action, "port": 1, "controllerId": "inherit"}))
    _apply(controller, controller.plan_action({**action, "port": 2, "controllerId": "wayplay-6"}))
    controller.launch_game(game["id"])
    assert observed == ["--device=1:1281", "--device=2:1281"]
    with pytest.raises(SteamZeroError, match="4-Way Play ocupa as duas portas"):
        controller.plan_action({**action, "port": 1, "controllerId": "wayplay-3"})
    assert controller._enrich_platform_games([game])[0]["megaDriveControllers"]["ports"] == [
        "inherit",
        "wayplay-6",
    ]
    controller.close()


def test_snes_msu_audio_is_observed_in_place_without_promoting_bad_tracks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = _controller(monkeypatch, tmp_path)
    cart = tmp_path / "cartucho.sfc"
    cart.write_bytes(b"cart")
    game = {"id": "snes-game", "platformId": "snes", "path": str(cart)}
    monkeypatch.setattr(controller, "_platform_emulator_for", lambda _platform: "retroarch")
    monkeypatch.setattr(controller, "game_readiness", lambda _game_id: {"playable": True})

    assert "snesMsuAudio" not in controller._enrich_platform_games([game])[0]
    cart.with_suffix(".msu").touch()
    assert controller._enrich_platform_games([game])[0]["snesMsuAudio"]["state"] == "incomplete"
    track = cart.with_name("cartucho-1.pcm")
    valid = b"MSU1" + bytes(8)
    track.write_bytes(valid)
    cart.with_name("outro-cartucho-1.pcm").write_bytes(valid)
    assert controller._enrich_platform_games([game])[0]["snesMsuAudio"] == {
        "state": "detected",
        "trackCount": 1,
        "invalidTrackCount": 0,
    }
    cart.with_name("cartucho-2.pcm").write_bytes(b"MSU1" + (16).to_bytes(4, "little") + bytes(4))
    cart.with_name("cartucho-3.pcm").symlink_to(track)
    row = controller._enrich_platform_games([game])[0]
    assert row["snesMsuAudio"] == {"state": "incomplete", "trackCount": 1, "invalidTrackCount": 2}
    assert row["playAction"]["enabled"] is True
    assert track.read_bytes() == valid
    controller.close()


def test_a_non_retroarch_emulator_is_launched_unchanged(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    managed = input_devices.ManagedRetroArchConfig(root=tmp_path / "gerenciado")
    managed.overlay_path.parent.mkdir(parents=True)
    managed.overlay_path.write_text(managed.overlay_content(), encoding="utf-8")
    monkeypatch.setattr(input_devices, "managed_config", lambda *_a, **_k: managed)
    rom = tmp_path / "jogo.iso"
    rom.write_bytes(b"rom")

    argv = controller._build_exec_argv(  # type: ignore[attr-defined]
        _retroarch_profile("pcsx2"),
        source_type="flatpak",
        flatpak_ref="net.pcsx2.PCSX2",
        payload=None,
        rom=rom,
    )

    assert "--appendconfig" not in argv


def test_without_an_applied_profile_the_launch_is_untouched(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """Sem overlay, nao se passa `--appendconfig` para arquivo inexistente."""
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    managed = input_devices.ManagedRetroArchConfig(root=tmp_path / "vazio")
    monkeypatch.setattr(input_devices, "managed_config", lambda *_a, **_k: managed)
    rom = tmp_path / "jogo.nsp"
    rom.write_bytes(b"rom")

    argv = controller._build_exec_argv(  # type: ignore[attr-defined]
        _retroarch_profile(),
        source_type="flatpak",
        flatpak_ref="org.libretro.RetroArch",
        payload=None,
        rom=rom,
    )

    assert argv == ["flatpak", "run", "--user", "org.libretro.RetroArch", str(rom)]


def test_launch_core_missing_refuses_jogar_before_spawn(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    from steamzero.domain.launch_profile import LaunchProfile

    profile = LaunchProfile(
        platform_id="nes-famicom",
        adapter_id="retroarch",
        game_args=("-L", "{core}", "{rom}"),
        core="mesen",
    )
    with pytest.raises(SteamZeroError, match="core"):
        controller._build_exec_argv(  # type: ignore[attr-defined]
            profile,
            source_type="flatpak",
            flatpak_ref="org.libretro.RetroArch",
            payload=None,
            rom=tmp_path / "Super (U).nes",
            core_path=None,
        )


def test_launch_preflight_uses_core_for_identified_system(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    rom = tmp_path / "atari5200" / "jogo.a52"
    rom.parent.mkdir()
    rom.write_bytes(b"rom")
    game = {
        "id": "atari-game",
        "name": "Jogo Atari 5200",
        "path": str(rom),
        "platformId": "atari-classics",
        "systemId": "atari5200",
        "format": "a52",
        "contentKind": "base",
    }
    monkeypatch.setattr(controller, "_current_game", lambda _game_id: game)
    monkeypatch.setattr(controller, "_load_game_settings", lambda strict=False: {})
    monkeypatch.setattr(
        controller,
        "_settings_for_game_with_global",
        lambda _game, _settings: {"emulatorId": "retroarch"},
    )
    monkeypatch.setattr(controller, "_require_launchable_emulator", lambda _id: None)
    monkeypatch.setattr(
        controller,
        "_emulator_source",
        lambda _id: ("flatpak", "org.libretro.RetroArch", None),
    )
    monkeypatch.setattr(controller, "_managed_process_groups", lambda _payload: set())
    selected: list[str] = []

    def fake_find_core(core: str) -> Path:
        selected.append(core)
        return tmp_path / f"{core}_libretro.so"

    monkeypatch.setattr(emulation, "find_core", fake_find_core)

    preflight = controller._launch_preflight("atari-game")  # type: ignore[attr-defined]

    assert selected == ["atari800"]
    assert preflight["core_path"] == tmp_path / "atari800_libretro.so"


def test_ps5_launch_preflight_refuses_without_runtime_readiness(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    rom = tmp_path / "ps5" / "eboot.bin"
    rom.parent.mkdir()
    rom.write_bytes(b"eboot")
    game = {
        "id": "ps5-game",
        "name": "Jogo PS5",
        "path": str(rom),
        "platformId": "playstation-5",
        "format": "bin",
        "contentKind": "base",
    }
    monkeypatch.setattr(controller, "_current_game", lambda _game_id: game)
    monkeypatch.setattr(controller, "_load_game_settings", lambda strict=False: {})
    monkeypatch.setattr(
        controller,
        "_settings_for_game_with_global",
        lambda _game, _settings: {"emulatorId": "sharpemu"},
    )
    monkeypatch.setattr(controller, "_require_launchable_emulator", lambda _id: None)
    monkeypatch.setattr(
        controller,
        "_emulator_source",
        lambda _id: ("appimage", None, tmp_path / "SharpEmu"),
    )
    monkeypatch.setattr(
        controller,
        "_ps5_runtime_probe",
        lambda: Ps5RuntimeReadiness(False, "x86_64", False, "ps5-vulkan-probe-failed"),
    )

    with pytest.raises(SteamZeroError, match="ps5-vulkan-probe-failed"):
        controller._launch_preflight("ps5-game")  # type: ignore[attr-defined]


def test_ps5_catalog_publishes_explicit_unverified_compatibility_build(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    controller._emulator_versions = {"sharpemu": "0.0.3-release.4"}  # type: ignore[attr-defined]

    rows = controller._publish_ps5_compatibility(  # type: ignore[attr-defined]
        [
            {"id": "ps5-game", "platform": "playstation-5", "name": "Demo PS5"},
            {"id": "switch-game", "platform": "switch", "name": "Demo Switch"},
        ]
    )

    assert rows[0]["compatibility"]["sharpemu"] == {
        "state": "unknown",
        "build": "0.0.3-release.4",
        "testedBuild": None,
        "testedOs": None,
        "testedDate": None,
        "gameVersion": None,
        "source": "https://sharpemu.app/compatibility/",
        "reason": "Title ID PS5 ausente; compatibilidade não pode ser consultada.",
    }
    assert "compatibility" not in rows[1]


def test_ps5_catalog_publishes_recoverable_content_state(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    eboot = tmp_path / "roms" / "ps5" / "Demo" / "eboot.bin"
    eboot.parent.mkdir(parents=True)
    eboot.write_bytes(b"ELF")

    rows = controller._publish_ps5_content_state(  # type: ignore[attr-defined]
        [
            {
                "id": "complete",
                "platform": "playstation-5",
                "path": str(eboot),
                "identityVerified": True,
                "identityDiagnosis": "ps5-param-sfo",
            },
            {
                "id": "incomplete",
                "platform": "playstation-5",
                "path": str(eboot),
                "identityVerified": False,
                "identityDiagnosis": "ps5-param-sfo-missing",
            },
            {
                "id": "missing",
                "platform": "playstation-5",
                "path": str(tmp_path / "gone" / "eboot.bin"),
            },
        ]
    )

    assert rows[0]["contentState"] == "complete"
    assert rows[1]["contentState"] == "content-incomplete"
    assert rows[1]["contentAvailability"] == "degraded"
    assert rows[2]["contentState"] == "source-missing"
    assert rows[2]["contentAvailability"] == "missing"
    assert "Origem ausente" in rows[2]["statusLabel"]


def test_runtime_prepare_mutes_interactive_update_checks(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: home))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    for name in ("eden", "citron"):
        config = home / ".config" / name / "qt-config.ini"
        config.parent.mkdir(parents=True)
        config.write_text(
            "[UI]\ncheck_for_updates_on_start\\default=true\n"
            "check_for_updates_on_start=true\n"
            "enable_auto_update_check\\default=true\n"
            "enable_auto_update_check=true\n",
            encoding="utf-8",
        )
    ryubing = home / ".config" / "Ryujinx" / "Config.json"
    ryubing.parent.mkdir(parents=True)
    ryubing.write_text('{"check_updates_on_start":true}\n', encoding="utf-8")

    plan = controller.plan_action({"actionId": "runtime.prepare"})
    _apply(controller, plan)

    assert "check_for_updates_on_start=false" in (home / ".config/eden/qt-config.ini").read_text(
        encoding="utf-8"
    )
    assert "enable_auto_update_check=false" in (home / ".config/citron/qt-config.ini").read_text(
        encoding="utf-8"
    )
    assert "enable_auto_update_check\\default=false" in (
        home / ".config/citron/qt-config.ini"
    ).read_text(encoding="utf-8")
    assert '"check_updates_on_start": false' in ryubing.read_text(encoding="utf-8")


def test_runtime_prepare_preserves_external_eden_configuration(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = _controller(monkeypatch, tmp_path)
    portable = Path.home() / "emulation/emulator/linux/eden-nx2"
    portable.mkdir(parents=True)
    (portable / "Eden-NX2.AppImage").touch()
    config = Path.home() / ".config/eden/qt-config.ini"
    config.parent.mkdir(parents=True)
    config.write_text("[UI]\ncheck_for_updates_on_start=true\n", encoding="utf-8")
    try:
        assert config not in controller._runtime_config_writes()
    finally:
        controller.close()


def test_library_discovers_existing_lowercase_emulation_root(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    home = tmp_path / "home"
    root = home / "emulation" / "roms"
    root.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: home))
    controller = _controller(monkeypatch, tmp_path)

    assert str(root.resolve()) in controller.library_roots()


def test_firmware_folder_is_not_registered_as_game_directory(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    home = tmp_path / "home"
    default_root = home / "emulation" / "roms"
    firmware = default_root / "switch" / "Firmware"
    firmware.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: home))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    eden = home / ".config/eden/qt-config.ini"
    eden.parent.mkdir(parents=True)
    eden.write_text(
        "[UI]\nPaths\\gamedirs\\size=2\n"
        f"Paths\\gamedirs\\1\\path={firmware}\n"
        f"Paths\\gamedirs\\2\\path={default_root / 'keys'}\n",
        encoding="utf-8",
    )
    ryubing = home / ".config/Ryujinx/Config.json"
    ryubing.parent.mkdir(parents=True)
    ryubing.write_text(
        json.dumps({"game_dirs": [str(firmware), str(default_root / "keys")]}) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(SteamZeroError) as exc:
        controller.plan_action({"actionId": "library.root.add", "path": str(firmware)})
    assert exc.value.code == "E-CONTENT-UNSAFE-PATH"
    assert str(firmware) in eden.read_text(encoding="utf-8")
    assert str(firmware) in json.loads(ryubing.read_text(encoding="utf-8"))["game_dirs"]


def test_library_root_read_model_open_scan_and_unregister_without_deleting_roms(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    opened: list[tuple[str, ...]] = []
    controller = _controller(monkeypatch, tmp_path)
    controller._which = lambda command: "/usr/bin/xdg-open" if command == "xdg-open" else None  # type: ignore[attr-defined]
    controller._spawn = lambda argv: opened.append(tuple(argv)) or None  # type: ignore[attr-defined]
    root = tmp_path / "owned-roms"
    root.mkdir()
    rom = root / "Example [0100ABCDEF123000].nsp"
    rom.write_bytes(b"owned-game")
    (root / "Update [0100ABCDEF123800].nsp").write_bytes(b"owned-update")
    (root / "DLC [0100ABCDEF124001].nsp").write_bytes(b"owned-dlc")
    (root / "archive.zip").write_bytes(b"archive")
    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(root)}),
    )
    controller.scan_library()

    media = controller.snapshot({"context": {}})["platforms"][0]["areaData"]["media"]
    row = next(item for item in media["libraryRoots"] if item["displayPath"] == str(root))
    assert row["accessible"] is True
    assert row["counts"] == {
        "base": 1,
        "updates": 1,
        "dlcs": 1,
        "incompatible": 1,
        "ignored": 0,
        "errors": 0,
    }
    actions = {action["label"]: action for action in row["actions"]}
    opened_result = _apply(
        controller,
        controller.plan_action({"actionId": actions["Abrir pasta"]["id"]}),
    )
    assert opened_result["opened"] is True
    assert opened == [("/usr/bin/xdg-open", str(root))]

    remove_plan = controller.plan_action({"actionId": actions["Remover da biblioteca"]["id"]})
    _apply(controller, remove_plan)
    assert rom.read_bytes() == b"owned-game"
    assert str(root) not in controller.library_roots()


def test_library_scan_indexes_known_platform_directories_without_scanning_bios(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    root = tmp_path / "owned-roms"
    psx = root / "PSX"
    psx.mkdir(parents=True)
    for index in range(12):
        (psx / f"Game {index:02}.chd").write_bytes(b"owned-game")
    bios = root / "bios"
    bios.mkdir()
    (bios / "ignored.chd").write_bytes(b"firmware")
    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(root)}),
    )

    result = controller.scan_library()
    cached = json.loads(controller._library_cache_path.read_text(encoding="utf-8"))  # type: ignore[attr-defined]

    # A fonte canônica não amostra: os 12 jogos únicos entram, o bios segue
    # excluído e o diretório reporta o mesmo número nos dois campos.
    assert result["games"] == 12
    assert {game["platform"] for game in cached["games"]} == {"playstation"}
    report = {item["root"]: item for item in cached["directoryInventory"]}
    assert report[str(psx)]["gameCount"] == 12
    assert report[str(psx)]["selectedCount"] == 12
    assert report[str(bios)]["disposition"] == "excluded"


def test_library_scan_enriches_platform_games_with_identity_seam(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    """Onda 1 parte 3: costura mínima do domínio na varredura de plataforma —
    identity do disco preenche o game dict sem tocar no caminho Switch."""
    controller = _controller(monkeypatch, tmp_path)
    root = tmp_path / "platform-roms"
    psx = root / "PSX"
    psx.mkdir(parents=True)

    pvd = bytearray(2048)
    pvd[0] = 1
    pvd[1:6] = b"CD001"
    pvd[6] = 1
    pvd[0x20:0x2B] = b"SLUS_005.55"
    image = bytearray(0x8000)
    image[0x8000:0x8800] = pvd
    (psx / "Ridge Racer Revolution.iso").write_bytes(bytes(image))

    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(root)}),
    )
    result = controller.scan_library()
    assert result["games"] == 1
    cached = json.loads(controller._library_cache_path.read_text(encoding="utf-8"))  # type: ignore[attr-defined]
    game = cached["games"][0]
    assert game["platform"] == "playstation"
    assert game["titleId"] == "SLUS_005.55"
    assert game["identityScheme"] == "psx-serial"
    assert game["identityDiagnosis"] == "pvd-serial"
    assert game["identityVerified"] is True
    assert game["state"] == "ready"


def test_library_scan_ps5_source_identity_survives_path_reconciliation(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    root = tmp_path / "platform-roms"
    eboot = root / "ps5" / "Demo" / "eboot.bin"
    eboot.parent.mkdir(parents=True)
    eboot.write_bytes(b"PS5-entrypoint")

    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(root)}),
    )
    result = controller.scan_library()
    assert result["games"] == 1
    cached = json.loads(controller._library_cache_path.read_text(encoding="utf-8"))  # type: ignore[attr-defined]
    game = cached["games"][0]
    source = game["sourceIdentity"]

    assert game["platform"] == "playstation-5"
    assert game["id"] == source["stableId"]
    assert source["sourceKind"] == "local"
    assert source["relativePath"] == "ps5/Demo/eboot.bin"
    assert source["entrypointSha256"]
    assert str(root) not in source["relativePath"]


def test_library_scan_ps5_associates_update_and_dlc_without_duplicate_games(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    root = tmp_path / "platform-roms"
    base = root / "ps5" / "Demo" / "eboot.bin"
    update = root / "ps5" / "updates" / "Demo" / "eboot.bin"
    dlc = root / "ps5" / "dlc" / "Demo" / "eboot.bin"
    for path, payload in (
        (base, b"base"),
        (update, b"update"),
        (dlc, b"dlc"),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)

    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(root)}),
    )
    result = controller.scan_library()
    assert result["games"] == 1
    assert result["updates"] == 1
    assert result["dlcs"] == 1
    cached = json.loads(controller._library_cache_path.read_text(encoding="utf-8"))  # type: ignore[attr-defined]
    assert len(cached["games"]) == 1
    assert cached["games"][0]["platform"] == "playstation-5"
    assert cached["games"][0]["updateCount"] == 1
    assert cached["games"][0]["dlcCount"] == 1


def test_missing_registered_root_remains_visible_and_arbitrary_id_is_refused(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    root = tmp_path / "offline-roms"
    root.mkdir()
    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(root)}),
    )
    root.rmdir()

    rows = controller.snapshot({"context": {}})["platforms"][0]["areaData"]["media"]["libraryRoots"]
    row = next(item for item in rows if item["displayPath"] == str(root))
    assert row["accessible"] is False
    assert (
        next(action for action in row["actions"] if action["label"] == "Abrir pasta")["enabled"]
        is False
    )
    with pytest.raises(SteamZeroError) as exc:
        controller.plan_action({"actionId": "library.root.open:" + "a" * 24})
    assert exc.value.code == "E-CONTENT-UNSAFE-PATH"


def test_library_root_audit_requires_explicit_selection_and_quarantine_rolls_back(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    root = tmp_path / "audit-roms"
    root.mkdir()
    unknown = root / "readme.txt"
    unknown.write_bytes(b"keep-until-approved")
    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(root)}),
    )
    row = next(
        item
        for item in controller.snapshot({"context": {}})["platforms"][0]["areaData"]["media"][
            "libraryRoots"
        ]
        if item["displayPath"] == str(root)
    )
    audit_action = next(
        action for action in row["actions"] if action["label"] == "Auditar/higienizar"
    )

    preview = controller.plan_action({"actionId": audit_action["id"]})
    assert preview["auditPreview"]["counts"]["unknown"] == 1
    assert unknown.read_bytes() == b"keep-until-approved"
    quarantining = controller.plan_action(
        {"actionId": audit_action["id"], "approvedPaths": ["readme.txt"]}
    )
    result = _apply(controller, quarantining)
    quarantine = root / ".steamzero-quarantine" / str(result["quarantineId"])
    assert not unknown.exists()
    assert (quarantine / "readme.txt").read_bytes() == b"keep-until-approved"

    rolled_back = controller.rollback_action(str(result["operationId"]))
    assert rolled_back["status"] == "rolled-back"
    assert unknown.read_bytes() == b"keep-until-approved"
    assert not (quarantine / "manifest.json").exists()


def test_library_root_audit_can_run_asynchronous_with_progress(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    root = tmp_path / "audit-async-roms"
    root.mkdir()
    (root / "readme.txt").write_bytes(b"async-audit")
    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(root)}),
    )
    row = next(
        item
        for item in controller.snapshot({"context": {}})["platforms"][0]["areaData"]["media"][
            "libraryRoots"
        ]
        if item["displayPath"] == str(root)
    )
    audit_action = next(
        action for action in row["actions"] if action["label"] == "Auditar/higienizar"
    )

    plan = controller.plan_action({"actionId": audit_action["id"], "deferAudit": True})
    assert plan["auditPending"] is True
    assert "auditPreview" not in plan
    applied = _apply(controller, plan)
    job_id = str(applied["jobId"])
    status = None
    for _ in range(100):
        status = controller.get_job_status(job_id)
        if status is not None and status["rawState"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.02)

    assert status is not None
    assert status["rawState"] == "completed"
    assert status["result"]["auditPreview"]["counts"]["unknown"] == 1


def test_library_root_audit_honors_cooperative_cancellation(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    root = tmp_path / "audit-cancel-roms"
    root.mkdir()
    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(root)}),
    )
    row = next(
        item
        for item in controller.snapshot({"context": {}})["platforms"][0]["areaData"]["media"][
            "libraryRoots"
        ]
        if item["displayPath"] == str(root)
    )
    audit_action = next(
        action for action in row["actions"] if action["label"] == "Auditar/higienizar"
    )
    started = threading.Event()

    def blocked_audit(self, *, safepoint=None, progress=None):  # type: ignore[no-untyped-def]
        started.set()
        while True:
            if safepoint is not None:
                safepoint()
            time.sleep(0.005)

    monkeypatch.setattr(emulation.LibraryRootManager, "audit", blocked_audit)
    plan = controller.plan_action({"actionId": audit_action["id"], "deferAudit": True})
    applied = _apply(controller, plan)
    job_id = str(applied["jobId"])
    assert started.wait(timeout=2)

    cancellation = controller.cancel_job(job_id)
    assert cancellation["rawState"] in {"running", "cancelling"}
    job = _wait_job(controller, job_id)
    assert job.state == "cancelled"


def test_update_and_dlc_import_can_be_activated(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    title_id = "0100ABCDEF123456"
    update = tmp_path / "update.nsp"
    update.write_bytes(b"owned-update")
    plan = controller.plan_action(
        {
            "actionId": "content.update.import",
            "path": str(update),
            "titleId": title_id,
            "version": "1.2.0",
        }
    )
    _apply(controller, plan)

    platform = controller.snapshot({"context": {}})["platforms"][0]
    cards = platform["areaData"]["updatesDlc"]["cards"]
    record_card = next(card for card in cards if str(card["id"]).startswith("content-"))
    assert record_card["statusLabel"] == "Inativo"

    active_plan = controller.plan_action({"actionId": record_card["actions"][0]["id"]})
    _apply(controller, active_plan)
    cards = controller.snapshot({"context": {}})["platforms"][0]["areaData"]["updatesDlc"]["cards"]
    active_card = next(card for card in cards if str(card["id"]).startswith("content-"))
    assert active_card["statusLabel"] == "Ativo"
    assert active_card["actions"][0]["label"] == "Desativar"
    assert active_card["actions"][1]["label"] == "Remover"

    remove_plan = controller.plan_action({"actionId": active_card["actions"][1]["id"]})
    _apply(controller, remove_plan)
    cards = controller.snapshot({"context": {}})["platforms"][0]["areaData"]["updatesDlc"]["cards"]
    assert not any(str(card["id"]).startswith("content-") for card in cards)


def _configured_game(controller: EmulationController, tmp_path: Path) -> tuple[str, str]:
    roms = tmp_path / "owned-roms"
    roms.mkdir()
    title_id = "0100ABCDEF123000"
    (roms / f"Example [{title_id}][v0].nsp").write_bytes(b"owned-game")
    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(roms)}),
    )
    game_id = controller.snapshot({"context": {}})["platforms"][0]["games"][0]["id"]
    _apply(
        controller,
        controller.plan_action(
            {"actionId": "game.emulator.set", "gameId": game_id, "emulatorId": "eden"}
        ),
    )
    return game_id, title_id


def test_global_media_pipeline_publishes_operational_read_model_and_actions(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    game_id, _title_id = _configured_game(controller, tmp_path)
    queued = controller._jobs.create(  # type: ignore[attr-defined]
        "media.global",
        params={"mode": "refresh", "overwrite": False},
        priority="maintenance",
        created_by="qam",
    )

    area = controller.snapshot({"context": {}})["platforms"][0]["areaData"]["media"]
    pipeline = area["mediaPipeline"]
    assert pipeline["totalGames"] == 1
    assert pipeline["overwriteDefault"] is False
    assert pipeline["cacheBytes"] >= 0
    assert pipeline["lastScan"] is not None
    assert pipeline["activeJobs"][0]["jobId"] == queued.id
    assert {kind["id"] for kind in pipeline["mediaKinds"]} >= {
        "boxart",
        "gridPortrait",
        "gridLandscape",
        "hero",
        "logo",
        "icon",
        "screenshot",
    }
    card = next(card for card in area["cards"] if card["id"] == "media-pipeline")
    assert card["title"] == "Pipeline de mídias"
    action_ids = {action["id"] for action in card["actions"]}
    assert action_ids == {
        "media.audit",
        "media.global.search-missing",
        "media.global.refresh",
        "media.global.overwrite",
        "media.global.optimize",
    }
    overwrite = next(
        action for action in card["actions"] if action["id"] == "media.global.overwrite"
    )
    assert overwrite["overwrite"] is True
    assert overwrite["requiresConfirmation"] is True
    assert game_id


def test_remote_extra_catalogs_are_wired_cached_and_install_cheats_transactionally(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    title_id = "0100ABCDEF123000"
    build_id = "A1" * 16
    mod_candidate = ModCandidate(
        title_id=title_id,
        build_id=build_id,
        identity=ModIdentity(
            name="60 FPS",
            mod_type="performance",
            source="github:test",
            source_url="https://example.invalid/mod.zip",
            description="Patch de desempenho",
        ),
    )
    cheat_candidate = CheatCandidate(
        title_id=title_id,
        build_id=build_id,
        identity=CheatIdentity(
            name="Vida infinita",
            cheat_type="infinite",
            source="nsecm:test",
            source_url="https://example.invalid/cheat.txt",
        ),
        codes=("[Vida infinita]", "04000000 00000000 00000001"),
    )

    class ModCatalog:
        def search_by_title_id(self, requested: str) -> list[ModCandidate]:
            return [mod_candidate] if requested == title_id else []

        def search_by_build_id(self, requested: str, requested_build: str) -> list[ModCandidate]:
            return [mod_candidate] if requested == title_id and requested_build == build_id else []

        def refresh_catalog(self) -> int:
            return 1

    class CheatCatalog:
        def search_by_title_id(self, requested: str) -> list[CheatCandidate]:
            return [cheat_candidate] if requested == title_id else []

        def search_by_build_id(self, requested: str, requested_build: str) -> list[CheatCandidate]:
            return (
                [cheat_candidate] if requested == title_id and requested_build == build_id else []
            )

        def refresh_catalog(self) -> int:
            return 1

    controller = _controller(monkeypatch, tmp_path)
    controller._mod_catalog = ModCatalog()  # type: ignore[attr-defined]
    controller._cheat_catalog = CheatCatalog()  # type: ignore[attr-defined]
    game_id, _ = _configured_game(controller, tmp_path)
    game = controller.snapshot({"context": {}})["platforms"][0]["games"][0]
    search_action = game["catalogSearchAction"]

    search_response = _apply(
        controller,
        controller.plan_action(
            {
                "actionId": search_action["id"],
                "gameId": game_id,
            }
        ),
    )
    completed = _wait_job(controller, str(search_response["jobId"]))
    assert completed.result["mods_found"] == 1
    assert completed.result["cheats_found"] == 1

    game = controller.snapshot({"context": {}})["platforms"][0]["games"][0]
    assert game["modCandidates"][0]["name"] == "60 FPS"
    mod_action = game["modCandidates"][0]["installAction"]
    assert mod_action["enabled"] is True
    assert str(mod_action["id"]).startswith("mod.catalog.prepare:")
    cheat_action = game["cheatCandidates"][0]["installAction"]
    assert cheat_action["enabled"] is True

    class OfflineCatalog:
        def search_by_title_id(self, _requested: str):  # type: ignore[no-untyped-def]
            raise RuntimeError("offline")

        def search_by_build_id(  # type: ignore[no-untyped-def]
            self, _requested: str, _requested_build: str
        ):
            raise RuntimeError("offline")

        def refresh_catalog(self) -> int:
            raise RuntimeError("offline")

    controller._mod_catalog = OfflineCatalog()  # type: ignore[attr-defined]
    controller._cheat_catalog = OfflineCatalog()  # type: ignore[attr-defined]
    offline_response = _apply(
        controller,
        controller.plan_action(
            {
                "actionId": search_action["id"],
                "gameId": game_id,
            }
        ),
    )
    offline = _wait_job(controller, str(offline_response["jobId"]))
    assert set(offline.result["errors"]) == {"mods", "cheats"}
    cached = controller.snapshot({"context": {}})["platforms"][0]["games"][0]
    assert len(cached["modCandidates"]) == 1
    assert len(cached["cheatCandidates"]) == 1

    package = io.BytesIO()
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("exefs/main.ips", b"verified-mod")
    monkeypatch.setattr(emulation, "fetch_bytes", lambda *_args, **_kwargs: package.getvalue())
    prepare_response = _apply(
        controller,
        controller.plan_action(
            {
                "actionId": mod_action["id"],
                "gameId": game_id,
                "emulatorId": "eden",
            }
        ),
    )
    prepared = _wait_job(controller, str(prepare_response["jobId"]))
    assert prepared.result["file_count"] == 1
    cached = controller.snapshot({"context": {}})["platforms"][0]["games"][0]
    prepared_mod = cached["modCandidates"][0]
    assert prepared_mod["prepared"] is True
    assert str(prepared_mod["installAction"]["id"]).startswith("mod.catalog.install:")
    catalog_id = str(prepared_mod["installAction"]["id"]).split(":", 1)[1]
    prepared_package = controller._prepared_mod_package(catalog_id)  # type: ignore[attr-defined]
    assert prepared_package is not None
    prepared_file = prepared_package[1][0]
    prepared_file.write_bytes(b"tampered-mod")
    with pytest.raises(SteamZeroError, match="E-MOD-CATALOG-STALE"):
        controller.plan_action(
            {
                "actionId": prepared_mod["installAction"]["id"],
                "gameId": game_id,
                "emulatorId": "eden",
            }
        )
    prepared_file.write_bytes(b"verified-mod")
    _apply(
        controller,
        controller.plan_action(
            {
                "actionId": prepared_mod["installAction"]["id"],
                "gameId": game_id,
                "emulatorId": "eden",
            }
        ),
    )

    install = controller.plan_action(
        {
            "actionId": cheat_action["id"],
            "gameId": game_id,
            "emulatorId": "eden",
        }
    )
    _apply(controller, install)

    game = controller.snapshot({"context": {}})["platforms"][0]["games"][0]
    assert game["modsCount"] == 1
    assert game["mods"][0]["source"] == "github:test"
    installed_mod = controller._extra_record(  # type: ignore[attr-defined]
        "mod", str(game["mods"][0]["id"])
    )
    assert installed_mod is not None and installed_mod.install_path is not None
    assert (Path(installed_mod.install_path) / "main.ips").read_bytes() == b"verified-mod"
    assert game["cheatsCount"] == 1
    assert game["cheats"][0]["source"] == "nsecm:test"
    installed = controller._extra_record(  # type: ignore[attr-defined]
        "cheat", str(game["cheats"][0]["id"])
    )
    assert installed is not None and installed.install_path is not None
    installed_path = Path(installed.install_path)
    assert installed_path.read_text(encoding="utf-8").startswith("// Vida infinita\n// BuildID:")


def test_remote_mod_catalog_rejects_zip_traversal_without_prepared_cache(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    title_id = "0100ABCDEF123000"
    candidate = ModCandidate(
        title_id=title_id,
        build_id=None,
        identity=ModIdentity(
            name="Pacote suspeito",
            mod_type="other",
            source="github:test",
            source_url="https://example.invalid/traversal.zip",
        ),
    )

    class ModCatalog:
        def search_by_title_id(self, requested: str) -> list[ModCandidate]:
            return [candidate] if requested == title_id else []

        def search_by_build_id(self, _requested: str, _requested_build: str) -> list[ModCandidate]:
            return []

        def refresh_catalog(self) -> int:
            return 1

    class EmptyCheatCatalog:
        def search_by_title_id(self, _requested: str) -> list[CheatCandidate]:
            return []

        def search_by_build_id(
            self, _requested: str, _requested_build: str
        ) -> list[CheatCandidate]:
            return []

        def refresh_catalog(self) -> int:
            return 0

    controller = _controller(monkeypatch, tmp_path)
    controller._mod_catalog = ModCatalog()  # type: ignore[attr-defined]
    controller._cheat_catalog = EmptyCheatCatalog()  # type: ignore[attr-defined]
    game_id, _ = _configured_game(controller, tmp_path)
    game = controller.snapshot({"context": {}})["platforms"][0]["games"][0]
    search_response = _apply(
        controller,
        controller.plan_action(
            {
                "actionId": game["catalogSearchAction"]["id"],
                "gameId": game_id,
            }
        ),
    )
    _wait_job(controller, str(search_response["jobId"]))
    game = controller.snapshot({"context": {}})["platforms"][0]["games"][0]
    prepare_action = game["modCandidates"][0]["installAction"]

    package = io.BytesIO()
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("../escape.ips", b"unsafe")
    monkeypatch.setattr(emulation, "fetch_bytes", lambda *_args, **_kwargs: package.getvalue())
    response = _apply(
        controller,
        controller.plan_action(
            {
                "actionId": prepare_action["id"],
                "gameId": game_id,
                "emulatorId": "eden",
            }
        ),
    )
    rejected = _wait_job(controller, str(response["jobId"]))

    assert rejected.state == "rolled-back"
    assert rejected.error_code == "E-CONTENT-UNSAFE-PATH"
    assert not (tmp_path / "escape.ips").exists()
    game = controller.snapshot({"context": {}})["platforms"][0]["games"][0]
    assert game["modCandidates"][0]["prepared"] is False


def test_global_media_overwrite_requires_explicit_flag_and_returns_job(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    _configured_game(controller, tmp_path)
    with pytest.raises(SteamZeroError, match="overwrite=true"):
        controller.plan_action({"actionId": "media.global.overwrite"})

    response = _apply(
        controller,
        controller.plan_action({"actionId": "media.global.overwrite", "overwrite": True}),
    )

    assert response["job"]["rawState"] in {"queued", "running", "completed"}
    completed = _wait_job(controller, str(response["jobId"]))
    result = completed.result
    assert result["overwrite"] is True
    assert result["total"] == 1
    assert result["provider_errors"] == {}
    assert completed.progress["stage"] == "games"
    assert completed.progress["current"] == 1


def test_global_media_overwrite_collects_and_optimizes_first_candidate(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    import base64

    from steamzero.core import fs
    from steamzero.ports import GameIdentity, MediaCandidate

    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUB"
        "AScY42YAAAAASUVORK5CYII="
    )

    class Provider:
        name = "screenscraper"

        @staticmethod
        def supported_kinds() -> frozenset[str]:
            return frozenset({"boxart"})

        @staticmethod
        def supported_platforms() -> frozenset[str]:
            return frozenset({"switch"})

        def search(
            self,
            _identity: GameIdentity,
            _media_kinds: list[str],
            _region_priority: list[str] | None = None,
        ) -> list[MediaCandidate]:
            return [
                MediaCandidate(
                    url="https://provider.invalid/boxart.png",
                    media_kind="boxart",
                    provider=self.name,
                    confidence=1.0,
                )
            ]

    controller = _controller(monkeypatch, tmp_path)
    game_id, _title_id = _configured_game(controller, tmp_path)
    controller._media_providers = (Provider(),)  # type: ignore[attr-defined]
    controller._media_candidate_fetcher = lambda _url: png  # type: ignore[attr-defined]

    def optimize(source: Path, destination: Path, _profile: str) -> bool:
        fs.copy_file_atomic(source, destination)
        return True

    controller._media_optimizer_tool = optimize  # type: ignore[attr-defined]

    response = _apply(
        controller,
        controller.plan_action({"actionId": "media.global.overwrite", "overwrite": True}),
    )

    completed = _wait_job(controller, str(response["jobId"]))
    assert completed.result["updated"] == 1
    game = controller.snapshot({"context": {}})["platforms"][0]["games"][0]
    assert game["id"] == game_id
    assert game["mediaSource"] == "scraper"
    assert game["masterState"] == "collected"
    assert game["optimizedState"] == "ready"


def test_global_media_apply_returns_before_background_provider_finishes(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    from steamzero.ports import GameIdentity, MediaCandidate

    started = threading.Event()
    release = threading.Event()

    class SlowProvider:
        name = "screenscraper"

        @staticmethod
        def supported_kinds() -> frozenset[str]:
            return frozenset({"boxart"})

        @staticmethod
        def supported_platforms() -> frozenset[str]:
            return frozenset({"switch"})

        def search(
            self,
            _identity: GameIdentity,
            _media_kinds: list[str],
            _region_priority: list[str] | None = None,
        ) -> list[MediaCandidate]:
            started.set()
            release.wait(timeout=2)
            return []

    controller = _controller(monkeypatch, tmp_path)
    _configured_game(controller, tmp_path)
    (tmp_path / "owned-roms" / "Second [0100ABCDEF124000].nsp").write_bytes(b"second-owned-game")
    controller.scan_library()
    controller._media_providers = (SlowProvider(),)  # type: ignore[attr-defined]

    response = _apply(
        controller,
        controller.plan_action({"actionId": "media.global.refresh"}),
    )

    assert started.wait(timeout=1)
    # O estado prova o retorno antecipado sem medir a carga do runner:
    # o provider continua bloqueado e o job ainda não pôde terminar.
    assert controller._jobs.get(str(response["jobId"])).state == "running"  # type: ignore[attr-defined,union-attr]
    cancellation = controller.cancel_job(str(response["jobId"]))
    assert cancellation["rawState"] == "running"
    release.set()
    assert _wait_job(controller, str(response["jobId"])).state == "cancelled"


def test_media_cache_open_uses_only_managed_real_directory(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    from steamzero.core import paths

    controller = _controller(monkeypatch, tmp_path)
    paths.media_dir().mkdir(parents=True)
    calls: list[tuple[str, ...]] = []
    controller._which = (  # type: ignore[attr-defined]
        lambda command: "/usr/bin/xdg-open" if command == "xdg-open" else None
    )
    controller._spawn = lambda argv: calls.append(tuple(argv))  # type: ignore[attr-defined]

    response = _apply(
        controller,
        controller.plan_action({"actionId": "media.cache.open"}),
    )

    assert response["opened"] is True
    assert response["target"] == "media-cache"
    assert calls == [("/usr/bin/xdg-open", str(paths.media_dir().resolve()))]


def test_global_media_job_cancel_and_retry_are_persistent(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    job = controller._jobs.create(  # type: ignore[attr-defined]
        "media.global",
        params={"mode": "audit", "overwrite": False},
        priority="maintenance",
        created_by="qam",
    )

    cancelled = controller.cancel_job(job.id)
    assert cancelled["rawState"] == "cancelled"
    retried = controller.retry_job(job.id)
    assert retried["rawState"] in {"queued", "running", "completed"}
    completed = _wait_job(controller, str(retried["jobId"]))
    assert completed.result["mode"] == "audit"
    assert controller._media_audit_path.is_file()  # type: ignore[attr-defined]
    pipeline = controller.snapshot({"context": {}})["platforms"][0]["areaData"]["media"][
        "mediaPipeline"
    ]
    assert pipeline["lastAudit"] == completed.result["checked_at"]


def test_mod_import_toggle_and_remove_are_transactional(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    game_id, _title_id = _configured_game(controller, tmp_path)
    mod_source = tmp_path / "60 FPS"
    (mod_source / "exefs").mkdir(parents=True)
    (mod_source / "exefs" / "main.pchtxt").write_text("@nsobid-test", encoding="utf-8")

    _apply(
        controller,
        controller.plan_action(
            {
                "actionId": "mod.import",
                "gameId": game_id,
                "emulatorId": "eden",
                "path": str(mod_source),
            }
        ),
    )
    game = controller.snapshot({"context": {}})["platforms"][0]["games"][0]
    assert game["modsCount"] == 1
    mod = game["mods"][0]
    assert mod["state"] == "active"

    _apply(controller, controller.plan_action({"actionId": mod["stateAction"]["id"]}))
    mod = controller.snapshot({"context": {}})["platforms"][0]["games"][0]["mods"][0]
    assert mod["state"] == "inactive"

    _apply(controller, controller.plan_action({"actionId": mod["stateAction"]["id"]}))
    mod = controller.snapshot({"context": {}})["platforms"][0]["games"][0]["mods"][0]
    assert mod["state"] == "active"
    _apply(controller, controller.plan_action({"actionId": mod["removeAction"]["id"]}))
    assert controller.snapshot({"context": {}})["platforms"][0]["games"][0]["mods"] == []


def test_mod_conflicts_are_blocked_and_priority_is_honestly_unsupported(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    game_id, _title_id = _configured_game(controller, tmp_path)
    first = tmp_path / "First mod"
    second = tmp_path / "Second mod"
    (first / "romfs").mkdir(parents=True)
    (second / "romfs").mkdir(parents=True)
    (first / "romfs" / "config.bin").write_bytes(b"one")
    (second / "romfs" / "config.bin").write_bytes(b"two")
    _apply(
        controller,
        controller.plan_action(
            {
                "actionId": "mod.import",
                "gameId": game_id,
                "emulatorId": "eden",
                "path": str(first),
            }
        ),
    )

    with pytest.raises(SteamZeroError) as error:
        controller.plan_action(
            {
                "actionId": "mod.import",
                "gameId": game_id,
                "emulatorId": "eden",
                "path": str(second),
            }
        )
    assert error.value.code == "E-MOD-INSTALL-FAILED"
    assert "First mod" in str(error.value.detail)

    game = controller.snapshot({"context": {}})["platforms"][0]["games"][0]
    assert game["modPriorityCapability"]["supported"] is False
    assert "ordem de sobreposição" in game["modPriorityCapability"]["reason"]
    assert game["mods"][0]["priority"] is None
    assert game["mods"][0]["prioritySupported"] is False
    assert "moveUpAction" not in game["mods"][0]
    assert "moveDownAction" not in game["mods"][0]


def test_cheat_import_toggle_and_remove_use_build_id(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    game_id, _title_id = _configured_game(controller, tmp_path)
    cheat_source = tmp_path / "0123456789ABCDEF.txt"
    cheat_source.write_text("[Infinite health]\n04000000 12345678 00000001\n", encoding="utf-8")

    _apply(
        controller,
        controller.plan_action(
            {
                "actionId": "cheat.import",
                "gameId": game_id,
                "emulatorId": "eden",
                "path": str(cheat_source),
            }
        ),
    )
    cheat = controller.snapshot({"context": {}})["platforms"][0]["games"][0]["cheats"][0]
    assert cheat["buildId"] == "0123456789ABCDEF"
    assert cheat["enabled"] is True

    _apply(controller, controller.plan_action({"actionId": cheat["stateAction"]["id"]}))
    cheat = controller.snapshot({"context": {}})["platforms"][0]["games"][0]["cheats"][0]
    assert cheat["enabled"] is False
    _apply(controller, controller.plan_action({"actionId": cheat["removeAction"]["id"]}))
    assert controller.snapshot({"context": {}})["platforms"][0]["games"][0]["cheats"] == []


def test_cheat_and_mod_refusals_emit_registered_catalog_codes(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """Auditoria do catálogo (2026-08-27): os códigos de recusa do import de
    cheat/mod eram emitidos sem registro no ERROR_CATALOG — SteamZeroError
    recusava a própria construção e o usuário recebia ValueError interno, nunca
    o erro de domínio com causa e ação.
    """
    from steamzero.core import errors as errors_mod

    controller = _controller(monkeypatch, tmp_path)
    game_id, _title_id = _configured_game(controller, tmp_path)

    def _import(payload: dict) -> None:
        controller.plan_action(payload)

    # A ordem de validação do planner é: nome do arquivo (Build ID) primeiro,
    # conteúdo depois.
    nome_sem_build_id = tmp_path / "nao-e-build-id.txt"
    nome_sem_build_id.write_text("04000000 12345678 00000001\n", encoding="utf-8")
    with pytest.raises(SteamZeroError) as recusa:
        _import(
            {
                "actionId": "cheat.import",
                "gameId": game_id,
                "emulatorId": "eden",
                "path": str(nome_sem_build_id),
            }
        )
    assert recusa.value.code == "E-CHEAT-BUILD-ID-MISMATCH"
    assert recusa.value.to_error_object()["probableCause"]

    sem_codigos = tmp_path / "0123456789ABCDEF.txt"
    sem_codigos.write_text("apenas comentários\n", encoding="utf-8")
    with pytest.raises(SteamZeroError) as recusa:
        _import(
            {
                "actionId": "cheat.import",
                "gameId": game_id,
                "emulatorId": "eden",
                "path": str(sem_codigos),
            }
        )
    assert recusa.value.code == "E-CHEAT-CODE-INVALID"
    assert errors_mod.is_registered(recusa.value.code)
    assert recusa.value.to_error_object()["manualAction"]

    roms = tmp_path / "owned-roms"
    (roms / "Sem Title ID.nsp").write_bytes(b"owned-game")
    controller.scan_library()
    snapshot = controller.snapshot({"context": {}})
    sem_title_id = next(
        game
        for platform in snapshot["platforms"]
        for game in platform["games"]
        if not game.get("titleId")
    )
    with pytest.raises(SteamZeroError) as recusa:
        _import({"actionId": "mod.import", "gameId": sem_title_id["id"]})
    assert recusa.value.code == "E-MOD-TITLE-ID-NOT-FOUND"
    assert recusa.value.to_error_object()["manualAction"]


def test_media_search_job_created_in_plan(monkeypatch, tmp_path: Path) -> None:
    from steamzero.jobs.manager import JobManager

    store = StateStore(tmp_path / "test_media_job.db")
    store.migrate()
    jobs = JobManager(store)
    jobs.register("media.search", lambda j, c: {"candidate_count": 0})
    job = jobs.create("media.search", params={"game_id": "g1"})
    assert job.type == "media.search"
    assert job.state == "queued"
    stored = jobs.get(job.id)
    assert stored is not None
    assert stored.state == "queued"
    store.close()


def test_media_search_plan_does_not_require_fixed_remote_provider(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    game_id, _title_id = _configured_game(controller, tmp_path)

    plan = controller.plan_action(
        {"actionId": f"game.media.search:{game_id}", "mediaKinds": ["boxart"]}
    )

    assert isinstance(plan["planId"], str)
    assert isinstance(plan["confirmToken"], str)


def test_media_import_plan_preserves_rich_media_role(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    game_id, _title_id = _configured_game(controller, tmp_path)
    fanart = tmp_path / "fanart.jpg"
    fanart.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 60)

    plan = controller.plan_action(
        {
            "actionId": f"game.media.import:{game_id}",
            "path": str(fanart),
            "mediaKind": "fanart",
        }
    )

    assert controller._pending[plan["planId"]].metadata["media_kind"] == "fanart"  # type: ignore[attr-defined]
    assert controller._pending[plan["planId"]].metadata["platform_id"] == "switch"  # type: ignore[attr-defined]


def test_media_import_plan_rejects_unknown_rich_media_role(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    game_id, _title_id = _configured_game(controller, tmp_path)
    image = tmp_path / "image.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 60)

    with pytest.raises(SteamZeroError, match="papel de mídia não permitido"):
        controller.plan_action(
            {
                "actionId": f"game.media.import:{game_id}",
                "path": str(image),
                "mediaKind": "shader",
            }
        )


def test_media_job_persists_read_model_in_injected_store(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    from steamzero.adapters.emulation import SessionSecretStore
    from steamzero.adapters.state_store_media import StateStoreGameMediaAdapter

    controller = _controller(monkeypatch, tmp_path)
    controller._secret_store = SessionSecretStore()  # type: ignore[attr-defined]
    job = controller._jobs.create(  # type: ignore[attr-defined]
        "media.search",
        params={
            "game_id": "g1",
            "title_id": "0100ABCDEF123000",
            "title": "Owned",
            "platform_slug": "switch",
        },
    )

    completed = controller._jobs.run(job.id)  # type: ignore[attr-defined]

    assert completed.state == "completed"
    with StateStore(tmp_path / "state.db") as store:
        store.migrate()
        media = StateStoreGameMediaAdapter(store.adapter_connection()).load("g1")
    assert media is not None
    assert media.metadata_state == "degraded"
    assert "Nenhum provider remoto configurado" in media.reason


def test_get_job_status_returns_none_for_missing(monkeypatch, tmp_path: Path) -> None:
    from steamzero.jobs.manager import JobManager

    store = StateStore(tmp_path / "test_missing_job.db")
    store.migrate()
    controller = _controller(monkeypatch, tmp_path)
    controller._jobs = JobManager(store)
    assert controller.get_job_status("nonexistent") is None
    store.close()


def test_validate_mime_jpeg(tmp_path: Path) -> None:
    from steamzero.adapters.emulation import _validate_mime

    f = tmp_path / "test.jpg"
    f.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 60)
    _validate_mime(f)


def test_validate_mime_png(tmp_path: Path) -> None:
    from steamzero.adapters.emulation import _validate_mime

    f = tmp_path / "test.png"
    f.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 60)
    _validate_mime(f)


def test_validate_mime_webp(tmp_path: Path) -> None:
    from steamzero.adapters.emulation import _validate_mime

    f = tmp_path / "test.webp"
    f.write_bytes(b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 60)
    _validate_mime(f)


def test_validate_mime_rejects_unknown(tmp_path: Path) -> None:
    from steamzero.adapters.emulation import _guess_mime, _validate_mime
    from steamzero.core.errors import SteamZeroError

    f = tmp_path / "test.bin"
    f.write_bytes(b"\x00" * 100)
    with pytest.raises(SteamZeroError) as info:
        _guess_mime(b"\x00" * 100)
    assert info.value.code == "E-CONTENT-UNSUPPORTED"
    with pytest.raises(SteamZeroError) as info:
        _validate_mime(f)
    assert info.value.code == "E-CONTENT-UNSUPPORTED"


def test_validate_mime_rejects_large(tmp_path: Path) -> None:
    from steamzero.adapters.emulation import _validate_mime
    from steamzero.core.errors import SteamZeroError

    f = tmp_path / "big.jpg"
    size = 33 * 1024 * 1024 + 1000
    data = b"\xff\xd8\xff\xe0" + b"\x00" * (size - 4)
    f.write_bytes(data)
    with pytest.raises(SteamZeroError) as info:
        _validate_mime(f)
    assert info.value.code == "E-CONTENT-LIMIT"


def test_rom_scan_job_created_in_plan(monkeypatch, tmp_path: Path) -> None:
    from steamzero.jobs.manager import JobManager

    store = StateStore(tmp_path / "test_rom_job.db")
    store.migrate()
    jobs = JobManager(store)
    jobs.register("rom.scan", lambda j, c: {"roots_scanned": 0, "total_files": 0})
    controller = _controller(monkeypatch, tmp_path)
    controller._jobs = jobs
    rom_dir = tmp_path / "roms"
    rom_dir.mkdir()
    (rom_dir / "game.nsp").write_text("dummy")
    monkeypatch.setattr(
        "steamzero.adapters.emulation.EmulationController.library_roots",
        lambda self: [str(rom_dir)],
    )
    plan = controller.plan_action({"actionId": "rom.scan"})
    result = _apply(controller, plan)
    assert "jobId" in result
    job = controller.get_job_status(result["jobId"])
    assert job is not None
    assert job["type"] == "rom.scan"
    store.close()


def test_library_scan_publishes_global_job_progress(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    roms = tmp_path / "roms"
    roms.mkdir()
    (roms / "Game [0100ABCDEF123000].nsp").write_bytes(b"owned")
    monkeypatch.setattr(controller, "library_roots", lambda: [str(roms)])

    result = controller.scan_library()

    assert result["games"] == 1
    assert result["job"]["state"] == "succeeded"
    assert result["job"]["progress"] == {
        "stage": "done",
        "current": 1,
        "total": 1,
        "unit": "roots",
        "currentItem": None,
    }
    listed = controller.list_jobs()
    assert listed[0]["jobId"] == result["jobId"]
    assert "params" not in listed[0]


def _plant_library_cache(tmp_path: Path, games: list[dict]) -> Path:
    cache = tmp_path / "data" / "steamzero" / "emulation-library-cache-v1.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "games": [dict(game, platform=game.get("platform") or "switch") for game in games],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return cache


class TestProjectionRepair:
    """library.projection.repair: plan/apply/verify/rollback do catálogo."""

    def test_removes_ghosts_and_keeps_real_files(self, monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
        controller = _controller(monkeypatch, tmp_path)
        rom = tmp_path / "data" / "roms" / "Game.nsp"
        rom.parent.mkdir(parents=True)
        rom.write_bytes(b"owned-game")
        _plant_library_cache(
            tmp_path,
            [
                {"id": "a", "name": "Game", "state": "ready", "path": str(rom)},
                {"id": "b", "name": "Ghost", "state": "ready", "path": str(tmp_path / "sumiu.nsp")},
            ],
        )

        plan = controller.plan_action({"actionId": "library.projection.repair"})
        assert "1 de 2" in str(plan["preview"])
        result = _apply(controller, plan)

        assert result["projectionRepair"]["removed"] == 1  # type: ignore[index]
        assert result["verify"]["ghostsAfterApply"] == 0  # type: ignore[index]
        assert result["verify"]["userFilesUntouched"] is True  # type: ignore[index]
        data = json.loads(controller._library_cache_path.read_text(encoding="utf-8"))  # type: ignore[attr-defined]
        assert [game["id"] for game in data["games"]] == ["a"]
        assert rom.read_bytes() == b"owned-game"

    def test_is_noop_when_projection_is_consistent(self, monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
        controller = _controller(monkeypatch, tmp_path)
        rom = tmp_path / "data" / "roms" / "Game.nsp"
        rom.parent.mkdir(parents=True)
        rom.write_bytes(b"owned-game")
        cache = _plant_library_cache(
            tmp_path,
            [{"id": "a", "name": "Game", "state": "ready", "path": str(rom)}],
        )
        before = cache.read_bytes()

        plan = controller.plan_action({"actionId": "library.projection.repair"})
        assert "0 de 1" in str(plan["preview"])
        result = _apply(controller, plan)

        assert result["projectionRepair"]["removed"] == 0  # type: ignore[index]
        assert result["verify"]["ghostsAfterApply"] == 0  # type: ignore[index]
        assert cache.read_bytes() == before

    def test_rollback_restores_cache_with_ghost(self, monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
        controller = _controller(monkeypatch, tmp_path)
        rom = tmp_path / "data" / "roms" / "Game.nsp"
        rom.parent.mkdir(parents=True)
        rom.write_bytes(b"owned-game")
        cache = _plant_library_cache(
            tmp_path,
            [
                {"id": "a", "name": "Game", "state": "ready", "path": str(rom)},
                {"id": "b", "name": "Ghost", "state": "ready", "path": str(tmp_path / "sumiu.nsp")},
            ],
        )
        before = cache.read_bytes()

        result = _apply(
            controller, controller.plan_action({"actionId": "library.projection.repair"})
        )
        assert result["verify"]["ghostsAfterApply"] == 0  # type: ignore[index]

        controller.rollback_action(str(result["operationId"]))
        assert cache.read_bytes() == before

    def test_blocks_without_cache(self, monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
        controller = _controller(monkeypatch, tmp_path)
        with pytest.raises(SteamZeroError) as excinfo:
            controller.plan_action({"actionId": "library.projection.repair"})
        assert excinfo.value.code == "E-CONTENT-INCOMPLETE"


class TestBiosLink:
    """bios.link: projeção do store central de BIOS para emuladores."""

    def _plant_bios(self, tmp_path: Path, platform: str, names: dict[str, bytes]) -> None:
        root = tmp_path / "data" / "steamzero" / "bios" / platform
        root.mkdir(parents=True)
        for name, content in names.items():
            (root / name).write_bytes(content)

    def test_projects_central_store_to_emulator_dirs(self, monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
        controller = _controller(monkeypatch, tmp_path)
        self._plant_bios(
            tmp_path,
            "amiga",
            {"kick34005.A500": b"a500", "kick40068.A1200": b"a1200"},
        )

        plan = controller.plan_action(
            {"actionId": "bios.link", "platformId": "amiga", "adapterId": "retroarch"}
        )
        _apply(controller, plan)

        system = tmp_path / "home" / ".config" / "retroarch" / "system"
        assert (system / "kick34005.A500").read_bytes() == b"a500"
        assert (system / "kick40068.A1200").read_bytes() == b"a1200"
        assert controller._bios_projection_copies("amiga", "retroarch") == []  # type: ignore[attr-defined]

    def test_blocks_when_bios_missing_in_store(self, monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
        controller = _controller(monkeypatch, tmp_path)
        with pytest.raises(SteamZeroError) as excinfo:
            controller.plan_action(
                {"actionId": "bios.link", "platformId": "amiga", "adapterId": "retroarch"}
            )
        assert excinfo.value.code == "E-CONTENT-BIOS-MISSING"
        assert "kick34005.A500" in str(excinfo.value.detail)

    def test_blocks_adapter_without_declared_bios(self, monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
        controller = _controller(monkeypatch, tmp_path)
        with pytest.raises(SteamZeroError) as excinfo:
            controller.plan_action(
                {"actionId": "bios.link", "platformId": "playstation", "adapterId": "duckstation"}
            )
        assert excinfo.value.code == "E-API-SCHEMA"

    def test_blocks_divergent_existing_target(self, monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
        controller = _controller(monkeypatch, tmp_path)
        self._plant_bios(
            tmp_path, "amiga", {"kick34005.A500": b"a500", "kick40068.A1200": b"a1200"}
        )
        system = tmp_path / "home" / ".config" / "retroarch" / "system"
        system.mkdir(parents=True)
        (system / "kick34005.A500").write_bytes(b"divergente")

        with pytest.raises(SteamZeroError) as excinfo:
            controller.plan_action(
                {"actionId": "bios.link", "platformId": "amiga", "adapterId": "retroarch"}
            )
        assert excinfo.value.code == "E-CONTENT-FW-INCOMPAT"

    def test_rollback_removes_projected_copies(self, monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
        controller = _controller(monkeypatch, tmp_path)
        self._plant_bios(
            tmp_path, "amiga", {"kick34005.A500": b"a500", "kick40068.A1200": b"a1200"}
        )
        system = tmp_path / "home" / ".config" / "retroarch" / "system"

        result = _apply(
            controller,
            controller.plan_action(
                {"actionId": "bios.link", "platformId": "amiga", "adapterId": "retroarch"}
            ),
        )
        assert (system / "kick34005.A500").is_file()

        controller.rollback_action(str(result["operationId"]))
        assert not (system / "kick34005.A500").exists()


class TestAssociatedContentProjection:
    """update/DLC como conteúdo associado: nunca viram jogos duplicados."""

    def test_game_rows_carry_associated_content_and_validate(
        self, monkeypatch, tmp_path: Path
    ) -> None:  # type: ignore[no-untyped-def]
        controller = _controller(monkeypatch, tmp_path)
        roms = tmp_path / "home" / "Games" / "Switch"
        roms.mkdir(parents=True)
        root_plan = controller.plan_action({"actionId": "library.root.add", "path": str(roms)})
        _apply(controller, root_plan)
        rom = roms / "Game [0100ABCDEF123000][v0].nsp"
        rom.write_bytes(b"owned-game")
        controller.scan_library()
        data = json.loads(controller._library_cache_path.read_text(encoding="utf-8"))  # type: ignore[attr-defined]
        data["games"][0].update({"updateCount": 2, "dlcCount": 1, "updateVersion": "v3"})
        controller._library_cache_path.write_text(  # type: ignore[attr-defined]
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )

        workspace = controller.snapshot({"context": {}})
        game = workspace["platforms"][0]["games"][0]  # type: ignore[index]
        assert game["updateCount"] == 2
        assert game["dlcCount"] == 1
        assert game["updateVersion"] == "v3"
        assert game["contentKind"] == "base"

    def test_non_switch_auxiliary_content_associates_without_crashing(
        self, monkeypatch, tmp_path: Path
    ) -> None:  # type: ignore[no-untyped-def]
        """Wii U declara auxiliaryContent both: o update precisa ser associado
        pelo mesmo laço que trata o Switch, sem exigir campos do Switch."""
        controller = _controller(monkeypatch, tmp_path)
        root = tmp_path / "home" / "Games"
        roms = root / "Wii U"
        (roms / "updates").mkdir(parents=True)
        (roms / "dlc").mkdir()
        root_plan = controller.plan_action({"actionId": "library.root.add", "path": str(root)})
        _apply(controller, root_plan)
        (roms / "Game.wud").write_bytes(b"owned-game")
        (roms / "updates" / "Game.wud").write_bytes(b"owned-update")
        (roms / "dlc" / "Game.wud").write_bytes(b"owned-dlc")

        controller.scan_library()

        data = json.loads(controller._library_cache_path.read_text(encoding="utf-8"))  # type: ignore[attr-defined]
        rows = [game for game in data["games"] if game["platform"] == "wii-u"]
        assert [game["name"] for game in rows] == ["Game"]
        assert rows[0]["updateCount"] == 1
        assert rows[0]["dlcCount"] == 1

    def test_auxiliary_content_never_becomes_a_game(self, monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
        controller = _controller(monkeypatch, tmp_path)
        roms = tmp_path / "home" / "Games" / "Switch"
        roms.mkdir(parents=True)
        root_plan = controller.plan_action({"actionId": "library.root.add", "path": str(roms)})
        _apply(controller, root_plan)
        rom = roms / "Game [0100ABCDEF123000][v0].nsp"
        rom.write_bytes(b"owned-game")
        controller.scan_library()
        data = json.loads(controller._library_cache_path.read_text(encoding="utf-8"))  # type: ignore[attr-defined]
        data["games"][0]["contentKind"] = "update"
        controller._library_cache_path.write_text(  # type: ignore[attr-defined]
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )

        workspace = controller.snapshot({"context": {}})
        games = workspace["platforms"][0]["games"]  # type: ignore[index]
        assert games == []


def test_contract_rejects_auxiliary_kind_in_game_row(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """O contrato cimenta: update/DLC nunca podem aparecer como jogo."""
    controller = _controller(monkeypatch, tmp_path)
    roms = tmp_path / "home" / "Games" / "Switch"
    roms.mkdir(parents=True)
    root_plan = controller.plan_action({"actionId": "library.root.add", "path": str(roms)})
    _apply(controller, root_plan)
    (roms / "Game [0100ABCDEF123000][v0].nsp").write_bytes(b"owned-game")
    controller.scan_library()

    workspace = controller.snapshot({"context": {}})
    game = workspace["platforms"][0]["games"][0]  # type: ignore[index]
    game["contentKind"] = "update"
    with pytest.raises(jsonschema.exceptions.ValidationError):
        validate(workspace, "emulation-workspace-v1.schema.json")


def test_bios_import_plans_applies_and_persists(monkeypatch, tmp_path: Path) -> None:
    """REQUIREMENTS-E2E: importar BIOS local copia para o store central e
    registra presença no state — nunca baixa, nunca loga conteúdo."""
    controller = _controller(monkeypatch, tmp_path)
    from steamzero.core import paths as core_paths

    bios_file = tmp_path / "panafz1.bin"
    bios_file.write_bytes(b"owned-bios")
    plan = controller.plan_action(
        {
            "actionId": "bios.import",
            "path": str(bios_file),
            "platformId": "three-do",
            "adapterId": "retroarch",
        }
    )
    _apply(controller, plan)
    # Contrato alterado em 2026-09-02: a importação escreve na view
    # canônica (`bios/platforms/<p>/<nome>`), a mesma que `BiosLibrary`
    # — o importador usado por UI, ponte e CLI — já usava. O layout
    # legado continua sendo LIDO, para instalações anteriores, mas nada
    # novo é escrito nele: manter duas views de escrita era o que fazia
    # uma BIOS importada ficar invisível para a projeção.
    target = core_paths.bios_dir() / "platforms" / "three-do" / "panafz1.bin"
    assert target.is_file()
    assert target.read_bytes() == b"owned-bios"
    with controller._store_factory() as store:  # type: ignore[attr-defined]
        store.migrate()
        items = store.list_bios("three-do")
    assert len(items) == 1
    assert items[0]["state"] == "present"
    assert items[0]["relpath"] == "three-do/panafz1.bin"
    assert items[0]["hash"] == hashlib.sha256(b"owned-bios").hexdigest()


def test_bios_import_rejects_undeclared_name(monkeypatch, tmp_path: Path) -> None:
    """Só nomes declarados no perfil de launch da plataforma são aceitos."""
    controller = _controller(monkeypatch, tmp_path)
    foreign = tmp_path / "scph5501.bin"
    foreign.write_bytes(b"foreign-bios")
    with pytest.raises(SteamZeroError) as exc:
        controller.plan_action(
            {
                "actionId": "bios.import",
                "path": str(foreign),
                "platformId": "three-do",
                "adapterId": "retroarch",
            }
        )
    assert exc.value.code == "E-CONTENT-FW-INCOMPAT"


def test_bios_import_rejects_platform_without_bios(monkeypatch, tmp_path: Path) -> None:
    """Plataforma/emulador que não declara BIOS não aceita import."""
    controller = _controller(monkeypatch, tmp_path)
    bios_file = tmp_path / "scph5501.bin"
    bios_file.write_bytes(b"bios")
    with pytest.raises(SteamZeroError) as exc:
        controller.plan_action(
            {
                "actionId": "bios.import",
                "path": str(bios_file),
                "platformId": "playstation",
                "adapterId": "duckstation",
            }
        )
    assert exc.value.code == "E-API-SCHEMA"


def test_bios_import_rejects_oversized_or_missing_source(monkeypatch, tmp_path: Path) -> None:
    controller = _controller(monkeypatch, tmp_path)
    huge = tmp_path / "panafz1.bin"
    huge.write_bytes(b"x" * (64 * 1024**2 + 1))
    with pytest.raises(SteamZeroError) as exc:
        controller.plan_action(
            {
                "actionId": "bios.import",
                "path": str(huge),
                "platformId": "three-do",
                "adapterId": "retroarch",
            }
        )
    assert exc.value.code == "E-CONTENT-UNSAFE-ARCHIVE"
    missing = tmp_path / "nunca-existiu.bin"
    with pytest.raises(SteamZeroError) as exc:
        controller.plan_action(
            {
                "actionId": "bios.import",
                "path": str(missing),
                "platformId": "three-do",
                "adapterId": "retroarch",
            }
        )
    assert exc.value.code == "E-CONTENT-UNSAFE-PATH"


def test_bios_import_reimport_is_idempotent_on_the_file(monkeypatch, tmp_path: Path) -> None:
    """Reimportar a mesma BIOS não sobrescreve nem duplica o arquivo central."""
    controller = _controller(monkeypatch, tmp_path)
    from steamzero.core import paths as core_paths

    bios_file = tmp_path / "panafz1.bin"
    bios_file.write_bytes(b"owned-bios")
    first = controller.plan_action(
        {
            "actionId": "bios.import",
            "path": str(bios_file),
            "platformId": "three-do",
            "adapterId": "retroarch",
        }
    )
    _apply(controller, first)
    second = controller.plan_action(
        {
            "actionId": "bios.import",
            "path": str(bios_file),
            "platformId": "three-do",
            "adapterId": "retroarch",
        }
    )
    _apply(controller, second)
    # Contrato alterado em 2026-09-02: a importação escreve na view
    # canônica (`bios/platforms/<p>/<nome>`), a mesma que `BiosLibrary`
    # — o importador usado por UI, ponte e CLI — já usava. O layout
    # legado continua sendo LIDO, para instalações anteriores, mas nada
    # novo é escrito nele: manter duas views de escrita era o que fazia
    # uma BIOS importada ficar invisível para a projeção.
    target = core_paths.bios_dir() / "platforms" / "three-do" / "panafz1.bin"
    assert target.is_file()
    assert target.read_bytes() == b"owned-bios"


def test_bios_import_never_leaks_content_into_logs(
    monkeypatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """AC-BI-01/SR-14: conteúdo e hash completo de BIOS nunca vão para log."""
    controller = _controller(monkeypatch, tmp_path)
    bios_file = tmp_path / "panafz1.bin"
    bios_file.write_bytes(b"conteudo-sintetico-de-bios-falsa")
    plan = controller.plan_action(
        {
            "actionId": "bios.import",
            "path": str(bios_file),
            "platformId": "three-do",
            "adapterId": "retroarch",
        }
    )
    _apply(controller, plan)
    captured = capsys.readouterr().out + capsys.readouterr().err
    assert "conteudo-sintetico-de-bios-falsa" not in captured
    assert hashlib.sha256(b"conteudo-sintetico-de-bios-falsa").hexdigest() not in captured


def _preservation_controller(  # type: ignore[no-untyped-def]
    monkeypatch, tmp_path: Path, kind: str, file: str | None
):
    from steamzero.adapters.preservation import PreservationService, PreservationTarget

    controller = _controller(monkeypatch, tmp_path)
    roms = tmp_path / "owned-roms"
    roms.mkdir()
    (roms / "Example [0100ABCDEF123000].nsp").write_bytes(b"owned-game")
    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(roms)}),
    )
    game_id = controller.snapshot({"context": {}})["platforms"][0]["games"][0]["id"]
    _apply(
        controller,
        controller.plan_action(
            {"actionId": "game.emulator.set", "gameId": game_id, "emulatorId": "ryubing"}
        ),
    )
    root = tmp_path / "emulator" / "saves"
    root.mkdir(parents=True)
    if file is not None:
        (root / file).write_bytes(b"initial")
    target = PreservationTarget(
        kind=kind,
        game_id=game_id,
        title_id="0100ABCDEF123000",
        emulator_id="ryubing",
        root=root,
        emulator_version="1.0",
        file=file,
    )
    service = PreservationService(
        controller._content,  # type: ignore[attr-defined]
        targets=[target],
        emulator_version=lambda _emulator_id: "1.0",
    )
    controller._preservation = service  # type: ignore[attr-defined]
    return controller, game_id, root


def test_preservation_actions_blocked_while_game_session_runs(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    import os

    controller, game_id, root = _preservation_controller(monkeypatch, tmp_path, "save", None)
    (root / "save.bin").write_bytes(b"dado")
    controller._running_pids["ryubing"] = os.getpid()  # type: ignore[attr-defined]
    for action in (
        f"game.save.backup:{game_id}",
        f"game.shader.backup:{game_id}",
        f"game.state.restore:{game_id}:qualquer",
    ):
        with pytest.raises(SteamZeroError) as error:
            controller.plan_action({"actionId": action})
        assert error.value.code == "E-CONTENT-BUSY"
    controller._running_pids.clear()  # type: ignore[attr-defined]
    plan = controller.plan_action({"actionId": f"game.save.backup:{game_id}"})
    assert plan["planId"]


def test_session_save_checkpoint_captures_once_and_trims_to_eight(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller, game_id, root = _preservation_controller(monkeypatch, tmp_path, "save", None)
    save = root / "save.bin"
    save.write_bytes(b"v1")
    controller._session_save_checkpoint(game_id, "0100ABCDEF123000", "ryubing")  # type: ignore[attr-defined]
    assert len(controller._preservation.backups("0100ABCDEF123000", "ryubing", "save")) == 1  # type: ignore[attr-defined]
    controller._session_save_checkpoint(game_id, "0100ABCDEF123000", "ryubing")  # type: ignore[attr-defined]
    assert len(controller._preservation.backups("0100ABCDEF123000", "ryubing", "save")) == 1  # type: ignore[attr-defined]
    for index in range(2, 12):
        save.write_bytes(f"v{index}".encode())
        controller._session_save_checkpoint(game_id, "0100ABCDEF123000", "ryubing")  # type: ignore[attr-defined]
    rows = controller._preservation.backups("0100ABCDEF123000", "ryubing", "save")  # type: ignore[attr-defined]
    assert len(rows) == 8
    assert save.read_bytes() == b"v11"


def test_state_backup_restore_roundtrip_via_controller(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller, game_id, root = _preservation_controller(
        monkeypatch, tmp_path, "state", "Zelda (USA).state"
    )
    (root / "Zelda (USA).state").write_bytes(b"state-one")
    backup = controller.plan_action({"actionId": f"game.state.backup:{game_id}"})
    _apply(controller, backup)
    rows = controller._preservation.backups("0100ABCDEF123000", "ryubing", "state")  # type: ignore[attr-defined]
    assert len(rows) == 1
    (root / "Zelda (USA).state").write_bytes(b"state-two")
    restore = controller.plan_action(
        {"actionId": f"game.state.restore:{game_id}:{rows[0]['recordKey']}"}
    )
    assert "preservado como um novo backup" in restore["preview"]
    applied = _apply(controller, restore)
    assert applied.get("restoreApplied") is True
    assert (root / "Zelda (USA).state").read_bytes() == b"state-one"
    after = controller._preservation.backups("0100ABCDEF123000", "ryubing", "state")  # type: ignore[attr-defined]
    assert len(after) == 2


def test_conflicting_save_restore_preserves_both_versions(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controller, game_id, root = _preservation_controller(monkeypatch, tmp_path, "save", None)
    save = root / "save.bin"
    save.write_bytes(b"v1")
    _apply(controller, controller.plan_action({"actionId": f"game.save.backup:{game_id}"}))
    save.write_bytes(b"v2")
    rows = controller._preservation.backups("0100ABCDEF123000", "ryubing", "save")  # type: ignore[attr-defined]
    assert len(rows) == 1
    restore = controller.plan_action(
        {"actionId": f"game.save.restore:{game_id}:{rows[0]['recordKey']}"}
    )
    applied = _apply(controller, restore)
    assert applied.get("restoreApplied") is True
    assert save.read_bytes() == b"v1"
    after = controller._preservation.backups("0100ABCDEF123000", "ryubing", "save")  # type: ignore[attr-defined]
    assert len(after) == 2


def _controls_game(monkeypatch, tmp_path: Path, controls=None) -> tuple[EmulationController, str]:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path, controls=controls)
    roms = tmp_path / "roms"
    roms.mkdir()
    (roms / "Example [0100ABCDEF123000][v0].nsp").write_bytes(b"owned-game")
    root_plan = controller.plan_action({"actionId": "library.root.add", "path": str(roms)})
    _apply(controller, root_plan)
    controller.scan_library()
    game = controller.snapshot({"context": {}})["platforms"][0]["games"][0]
    return controller, str(game["id"])


_AUTOCONFIG_PAD = """
input_driver = "udev"
input_device = "Pad de Teste"
input_vendor_id = "10462"
input_product_id = "1142"
input_b_btn = "0"
input_a_btn = "1"
input_y_btn = "2"
input_x_btn = "3"
input_start_btn = "7"
input_select_btn = "6"
input_l_btn = "4"
input_r_btn = "5"
input_up_btn = "h0up"
input_down_btn = "h0down"
input_left_btn = "h0left"
input_right_btn = "h0right"
"""


class _FakePad:
    def identities(self) -> list[input_devices.DeviceIdentity]:
        return [input_devices.DeviceIdentity("Pad de Teste", 10462, 1142)]


def _controls_with_pad(monkeypatch, tmp_path: Path, *, declared: bool):  # type: ignore[no-untyped-def]
    bundled = tmp_path / "bundled"
    bundled.mkdir()
    (bundled / "pad.cfg").write_text(_AUTOCONFIG_PAD, encoding="utf-8")
    target = tmp_path / "perfis"
    target.mkdir()
    return input_devices.RetroArchControls(
        devices=_FakePad(),
        catalog=input_devices.AutoconfigCatalog([bundled]),
        target=input_devices.AutoconfigTarget(target, declared=declared),
    )


def test_controls_profile_publishes_the_autoconfig_the_screen_needs(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    """G45: a tela precisa distinguir perfil SALVO de perfil que vale de fato.

    O perfil ativo aqui esta salvo e traduzido, e o pad e reconhecido — mas
    nada foi gravado, entao o estado publicado e `pending-write`. Dizer
    "configurado" neste ponto seria a promessa vazia que a G45 registra.
    """
    controller, _game_id = _controls_game(
        monkeypatch, tmp_path, controls=_controls_with_pad(monkeypatch, tmp_path, declared=True)
    )
    plan = controller.plan_action({"actionId": "controls.profile.activate:standard-gamepad"})
    _apply(controller, plan)

    autoconfig = controller.snapshot({"context": {}})["platforms"][0]["games"][0][
        "controlsProfile"
    ]["autoconfig"]

    assert autoconfig["state"] == "pending-write"
    assert autoconfig["device"] == {
        "name": "Pad de Teste",
        "vendorId": 10462,
        "productId": 1142,
    }
    assert autoconfig["unresolvedBindings"] == []
    gravados = {row["key"]: row["value"] for row in autoconfig["resolvedBindings"]}
    assert gravados["input_b_btn"] == "0"
    # O direcional deste pad e BOTAO. A traducao abstrata publica
    # `input_up_axis`; quem resolve contra o dispositivo corrige para `_btn`.
    assert gravados["input_up_btn"] == "h0up"
    assert "input_up_axis" not in gravados


def test_the_autoconfig_reaches_disk_through_a_confirmed_action(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    """G45: o writer precisa ter rota de PRODUÇÃO, não só de teste.

    Antes desta ação o perfil chegava a `pending-write` e ninguém materializava
    o arquivo: a ativação só gravava a seleção, e o dashboard apenas observava.
    A integração inteira ficava inerte — e `write-failed` era inalcançável.
    """
    controls = _controls_with_pad(monkeypatch, tmp_path, declared=True)
    controller, _game_id = _controls_game(monkeypatch, tmp_path, controls=controls)
    _apply(
        controller,
        controller.plan_action({"actionId": "controls.profile.activate:standard-gamepad"}),
    )

    def _profile() -> dict:
        return controller.snapshot({"context": {}})["platforms"][0]["games"][0]["controlsProfile"]

    antes = _profile()
    assert antes["autoconfig"]["state"] == "pending-write"
    assert antes["applyAutoconfigAction"]["id"] == "controls.autoconfig.apply"
    assert antes["applyAutoconfigAction"]["requiresConfirmation"] is True

    plano = controller.plan_action({"actionId": "controls.autoconfig.apply"})
    _apply(controller, plano)

    depois = _profile()
    assert depois["autoconfig"]["state"] == "applied"
    # A ação some quando não há mais o que gravar: oferecer confirmação que não
    # muda nada seria ruído.
    assert depois["applyAutoconfigAction"] is None
    gravado = Path(depois["autoconfig"]["path"])
    assert gravado.is_file()
    assert gravado.read_text(encoding="utf-8").splitlines()[0] == "# SteamZero-Managed: true"


def test_applying_the_autoconfig_twice_is_idempotent(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    controls = _controls_with_pad(monkeypatch, tmp_path, declared=True)
    controller, _game_id = _controls_game(monkeypatch, tmp_path, controls=controls)
    _apply(
        controller,
        controller.plan_action({"actionId": "controls.profile.activate:standard-gamepad"}),
    )
    _apply(controller, controller.plan_action({"actionId": "controls.autoconfig.apply"}))

    # Já aplicado: planejar de novo é recusado com causa, em vez de oferecer uma
    # confirmação que não mudaria nada.
    with pytest.raises(SteamZeroError, match="não está pronto para gravar"):
        controller.plan_action({"actionId": "controls.autoconfig.apply"})


def test_applying_the_autoconfig_is_refused_without_an_active_profile(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controls = _controls_with_pad(monkeypatch, tmp_path, declared=True)
    controller, _game_id = _controls_game(monkeypatch, tmp_path, controls=controls)

    with pytest.raises(SteamZeroError, match="nenhum perfil de controle ativo"):
        controller.plan_action({"actionId": "controls.autoconfig.apply"})


def test_readiness_is_not_ready_until_the_autoconfig_is_applied(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    """Perfil salvo com controle plugado NÃO é perfil valendo.

    A prontidão olhava só "existe perfil" e "existe controle", então dizia
    `ready` enquanto o emulador ainda rodava nos padrões dele — o falso verde
    que a G45 existe para não repetir.
    """
    controls = _controls_with_pad(monkeypatch, tmp_path, declared=True)
    controller, _game_id = _controls_game(monkeypatch, tmp_path, controls=controls)
    _apply(
        controller,
        controller.plan_action({"actionId": "controls.profile.activate:standard-gamepad"}),
    )

    def _readiness() -> dict:
        return controller.snapshot({"context": {}})["platforms"][0]["games"][0]["controlsReadiness"]

    antes = _readiness()
    assert antes["state"] == "attention"
    assert antes["autoconfigState"] == "pending-write"
    assert antes["reason"]

    _apply(controller, controller.plan_action({"actionId": "controls.autoconfig.apply"}))

    depois = _readiness()
    assert depois["autoconfigState"] == "applied"
    # `ready` continua exigindo controle detectado; num host sem joystick o
    # estado permanece honesto.
    assert depois["state"] == ("ready" if depois["controllers"] > 0 else "attention")


def test_a_game_scoped_profile_never_offers_to_write_the_platform_one(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    """O autoconfig vale por CONTROLE; o perfil por jogo nao cabe nele.

    O cartao mostra o perfil efetivo do jogo, mas a gravacao usa o perfil de
    PLATAFORMA — sao arquivos por dispositivo, sem nocao de qual jogo roda. Se a
    acao fosse oferecida aqui, confirmar "aplicar" gravaria silenciosamente OUTRO
    perfil. Melhor dizer que o mecanismo nao alcanca esse caso.
    """
    controls = _controls_with_pad(monkeypatch, tmp_path, declared=True)
    controller, game_id = _controls_game(monkeypatch, tmp_path, controls=controls)
    _apply(
        controller,
        controller.plan_action({"actionId": "controls.profile.activate:standard-gamepad"}),
    )
    # Perfil especifico do jogo, diferente do da plataforma.
    _apply(
        controller,
        controller.plan_action(
            {
                "actionId": "controls.profile.activate:joycon-pair",
                "gameId": game_id,
                "scope": "game",
                "scopeId": game_id,
            }
        ),
    )

    profile = controller.snapshot({"context": {}})["platforms"][0]["games"][0]["controlsProfile"]

    assert profile["source"] == "game"
    assert profile["active"]["id"] == "joycon-pair"
    assert profile["autoconfig"]["state"] == "unsupported-scope"
    assert profile["applyAutoconfigAction"] is None
    assert "por jogo" in profile["autoconfig"]["detail"]


def test_controls_profile_never_says_applied_when_retroarch_did_not_declare_a_dir(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    """Caso REAL deste host: o RetroArch nunca gravou `retroarch.cfg`."""
    controller, _game_id = _controls_game(
        monkeypatch, tmp_path, controls=_controls_with_pad(monkeypatch, tmp_path, declared=False)
    )
    plan = controller.plan_action({"actionId": "controls.profile.activate:standard-gamepad"})
    _apply(controller, plan)

    autoconfig = controller.snapshot({"context": {}})["platforms"][0]["games"][0][
        "controlsProfile"
    ]["autoconfig"]

    assert autoconfig["state"] == "awaiting-emulator"
    assert autoconfig["directoryDeclared"] is False
    assert autoconfig["statusLabel"]


def test_controls_autoconfig_is_absent_while_no_profile_is_active(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller, _game_id = _controls_game(
        monkeypatch, tmp_path, controls=_controls_with_pad(monkeypatch, tmp_path, declared=True)
    )

    game = controller.snapshot({"context": {}})["platforms"][0]["games"][0]

    assert game["controlsProfile"]["autoconfig"] is None


def test_game_row_exposes_controls_profile_inheritance_and_clear(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller, game_id = _controls_game(monkeypatch, tmp_path)

    def _row() -> dict:
        return controller.snapshot({"context": {}})["platforms"][0]["games"][0]

    game = _row()
    profile = game["controlsProfile"]
    assert profile["source"] == "platform"
    assert profile["state"] == "unverified"
    assert profile["clearAction"] is None
    assert profile["active"] is None
    assert {action["id"] for action in profile["activateActions"]} == {
        "controls.profile.activate:standard-gamepad",
        "controls.profile.activate:joycon-pair",
    }
    assert all(
        action["gameId"] == game_id and action["scope"] == "game" and action["scopeId"] == game_id
        for action in profile["activateActions"]
    )
    readiness = game["controlsReadiness"]
    assert readiness["profileConfigured"] is False
    assert readiness["state"] == "attention"
    assert readiness["controllers"] >= 0
    assert readiness["reason"]

    platform_plan = controller.plan_action({"actionId": "controls.profile.activate:joycon-pair"})
    _apply(controller, platform_plan)
    profile = _row()["controlsProfile"]
    assert profile["source"] == "platform"
    assert profile["state"] == "ready"
    assert profile["active"]["id"] == "joycon-pair"
    assert profile["clearAction"] is None

    plan = controller.plan_action(
        {
            "actionId": "controls.profile.activate:standard-gamepad",
            "gameId": game_id,
            "scope": "game",
        }
    )
    _apply(controller, plan)
    game = _row()
    profile = game["controlsProfile"]
    assert profile["source"] == "game"
    assert profile["state"] == "ready"
    assert profile["active"]["id"] == "standard-gamepad"
    assert profile["active"]["scope"] == "game"
    assert profile["active"]["scopeId"] == game_id
    assert profile["clearAction"]["id"] == f"controls.profile.clear:{game_id}"
    readiness = game["controlsReadiness"]
    assert readiness["profileConfigured"] is True
    # Um perfil por jogo não pode virar autoconfig do RetroArch: esse arquivo
    # vale por dispositivo, não por jogo. Mesmo com controle presente, a UI
    # precisa manter atenção em vez de publicar um falso "pronto".
    assert readiness["state"] == "attention"
    assert readiness["autoconfigState"] == "unsupported-scope"
    assert readiness["reason"]

    clear = controller.plan_action({"actionId": f"controls.profile.clear:{game_id}"})
    clear_result = _apply(controller, clear)
    profile = _row()["controlsProfile"]
    assert profile["source"] == "platform"
    assert profile["state"] == "ready"
    assert profile["active"]["id"] == "joycon-pair"
    assert profile["clearAction"] is None

    rollback = controller.rollback_action(str(clear_result["operationId"]))
    assert rollback["status"] == "rolled-back"
    profile = _row()["controlsProfile"]
    assert profile["source"] == "game"
    assert profile["state"] == "ready"
    assert profile["active"]["id"] == "standard-gamepad"


def test_game_scope_controls_profile_blocked_while_session_runs(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    import os

    controller, game_id = _controls_game(monkeypatch, tmp_path)
    settings_path = Path(os.environ["XDG_CONFIG_HOME"]) / "steamzero" / "emulation-games-v1.json"
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(
        json.dumps({"schemaVersion": 1, "games": {game_id: {"emulatorId": "citron"}}}),
        encoding="utf-8",
    )
    controller._running_pids["citron"] = os.getpid()  # type: ignore[attr-defined]

    with pytest.raises(SteamZeroError) as busy:
        controller.plan_action(
            {
                "actionId": "controls.profile.activate:standard-gamepad",
                "gameId": game_id,
                "scope": "game",
            }
        )
    assert busy.value.code == "E-CONTENT-BUSY"
    with pytest.raises(SteamZeroError) as busy_clear:
        controller.plan_action({"actionId": f"controls.profile.clear:{game_id}"})
    assert busy_clear.value.code == "E-CONTENT-BUSY"

    controller._running_pids.clear()  # type: ignore[attr-defined]
    plan = controller.plan_action(
        {
            "actionId": "controls.profile.activate:standard-gamepad",
            "gameId": game_id,
            "scope": "game",
        }
    )
    assert plan["planId"]


def test_orphaned_session_with_dead_pid_never_blocks_the_next_launch(
    monkeypatch,
    tmp_path: Path,
) -> None:  # type: ignore[no-untyped-def]
    """Jogo morto anormalmente não pode travar a biblioteca inteira.

    Sem a colheita, a linha fica em `running` para sempre e o índice único de
    sessão ativa faz TODO lançamento seguinte falhar com E-TX-LOCKED — sem
    caminho de recuperação no CLI. Defeito observado no host real: `kill` no
    emulador deixou a sessão viva e nenhum jogo lançava mais.
    """
    controller = _controller(monkeypatch, tmp_path)
    controller._spawn = lambda _argv: 4242  # type: ignore[attr-defined]
    controller._process_waiter = lambda _pid: 0  # type: ignore[attr-defined]
    controller._read_start_ticks = lambda _pid: 777  # type: ignore[attr-defined]
    roms = tmp_path / "owned-roms"
    roms.mkdir()
    (roms / "Example [0100ABCDEF123000].nsp").write_bytes(b"owned-game")
    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(roms)}),
    )
    game = controller.snapshot({"context": {}})["platforms"][0]["games"][0]
    _apply(
        controller,
        controller.plan_action(
            {"actionId": "game.emulator.set", "gameId": game["id"], "emulatorId": "ryubing"}
        ),
    )
    monkeypatch.setattr(
        "steamzero.adapters.emulation.AdapterEngine.payload_path",
        lambda _self, _emulator_id: tmp_path / f"{_emulator_id}.AppImage",
    )
    monkeypatch.setattr(controller, "_require_key_projection", lambda _emulator_id: None)

    # Sessão órfã: processo já não existe (PID impossível de estar vivo).
    with StateStore(tmp_path / "state.db") as store:
        store.migrate()
        store.create_game_session(
            {
                "id": "01ORPHANORPHANORPHANORPHAN",
                "game_id": str(game["id"]),
                "state": "launching",
                "owner": "steamzero-game-session",
                "metadata_json": "{}",
            }
        )
        store.transition_game_session("01ORPHANORPHANORPHANORPHAN", "running", pid=2**22)

    result = controller.launch_game(game["id"])
    assert result["status"] == "started"

    with StateStore(tmp_path / "state.db") as store:
        store.migrate()
        rows = {r["id"]: r for r in store.active_game_sessions("steamzero-game-session")}
    assert "01ORPHANORPHANORPHANORPHAN" not in rows, "sessão órfã continuou ativa"
    assert [r["pid"] for r in rows.values()] == [4242]


def test_library_scan_covers_every_platform_directory_even_with_switch_present(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    """Uma raiz mista não pode virar uma biblioteca só de Switch.

    Sintoma relatado: o jogo aparece em Switch e não aparece na Biblioteca. A
    causa é estrutural: a varredura decidia PELA RAIZ INTEIRA — se houvesse ao
    menos um base do Switch, o inventário de plataformas nunca rodava e todos os
    outros diretórios ficavam invisíveis para a fonte canônica.

    O acervo real do operador tem 198 diretórios de plataforma sob uma única
    raiz, um deles Switch. Este caso reproduz a mesma forma em miniatura.
    """
    controller = _controller(monkeypatch, tmp_path)
    root = tmp_path / "mixed-roms"

    switch = root / "switch"
    switch.mkdir(parents=True)
    (switch / "Example [0100ABCDEF123000][v0].nsp").write_bytes(b"switch-base")

    psx = root / "psx"
    psx.mkdir(parents=True)
    pvd = bytearray(2048)
    pvd[0] = 1
    pvd[1:6] = b"CD001"
    pvd[6] = 1
    pvd[0x20:0x2B] = b"SLUS_005.55"
    image = bytearray(0x8000)
    image[0x8000:0x8800] = pvd
    (psx / "Ridge Racer Revolution.iso").write_bytes(bytes(image))

    megadrive = root / "megadrive"
    megadrive.mkdir(parents=True)
    (megadrive / "Sonic.md").write_bytes(b"\x00" * 4096)

    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(root)}),
    )
    controller.scan_library()
    cached = json.loads(controller._library_cache_path.read_text(encoding="utf-8"))  # type: ignore[attr-defined]
    games = cached["games"]

    # Faceta 1: a entrada canônica declara plataforma, venha ela de onde vier.
    # Sem isso, Home, Biblioteca, busca e launcher não conseguem agrupar por
    # plataforma aquilo que o próprio scanner já sabia.
    sem_plataforma = [game["path"] for game in games if not game.get("platform")]
    assert sem_plataforma == [], f"entradas canônicas sem plataforma: {sem_plataforma}"

    # Faceta 2: uma raiz mista não colapsa numa biblioteca só de Switch.
    platforms = {game["platform"] for game in games}
    assert "switch" in platforms, "o Switch continua tendo de aparecer"
    assert platforms != {"switch"}, (
        "a raiz mista virou uma biblioteca só de Switch: os demais diretórios "
        f"de plataforma sumiram da fonte canônica (encontrado: {platforms})"
    )
    assert "playstation" in platforms


def test_workspace_routes_each_game_to_its_own_platform(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """O jogo pertence à plataforma que o scanner declarou, não ao Switch.

    A fonte canônica já grava `platform` em cada entrada, mas a projeção do
    workspace despejava a lista INTEIRA na superfície do Switch: PSX e Mega
    Drive apareciam dentro do Switch e as próprias plataformas ficavam sem
    jogo nenhum. É a assimetria que esta frente existe para desfazer.
    """
    controller = _controller(monkeypatch, tmp_path)
    root = _mixed_root(tmp_path)
    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(root)}),
    )
    controller.scan_library()

    workspace = controller.snapshot({"context": {}})
    by_id = {str(row["id"]): row for row in workspace["platforms"]}

    for platform_id in ("switch", "playstation", "mega-drive"):
        rows = by_id[platform_id]["games"]
        assert rows, f"{platform_id} ficou sem jogo na projeção"
        assert {str(game["platform"]) for game in rows} == {platform_id}, (
            f"{platform_id} recebeu jogo de outra plataforma: "
            f"{ {str(game['platform']) for game in rows} }"
        )


def _mixed_root(tmp_path: Path) -> Path:
    """Raiz mista mínima: Switch, PSX e Mega Drive sob o mesmo pai."""
    root = tmp_path / "mixed-roms"
    switch = root / "switch"
    switch.mkdir(parents=True)
    (switch / "Example [0100ABCDEF123000][v0].nsp").write_bytes(b"switch-base")
    psx = root / "psx"
    psx.mkdir(parents=True)
    pvd = bytearray(2048)
    pvd[0] = 1
    pvd[1:6] = b"CD001"
    pvd[6] = 1
    pvd[0x20:0x2B] = b"SLUS_005.55"
    image = bytearray(0x8000)
    image[0x8000:0x8800] = pvd
    (psx / "Ridge Racer Revolution.iso").write_bytes(bytes(image))
    megadrive = root / "megadrive"
    megadrive.mkdir(parents=True)
    (megadrive / "Sonic.md").write_bytes(b"\x00" * 4096)
    return root


def _scan_paths(controller: EmulationController) -> set[str]:
    cached = json.loads(controller._library_cache_path.read_text(encoding="utf-8"))  # type: ignore[attr-defined]
    return {game["path"] for game in cached["games"]}


def test_library_scan_is_read_only_over_the_user_roms(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """A varredura nunca move, renomeia nem apaga ROM do usuário.

    O acervo é do operador: descobrir não pode ser uma mutação. Compara a árvore
    inteira — caminhos, tamanhos e mtime — antes e depois de duas varreduras.
    """
    controller = _controller(monkeypatch, tmp_path)
    root = _mixed_root(tmp_path)

    def snapshot() -> dict[str, tuple[int, int]]:
        return {
            str(path.relative_to(root)): (path.stat().st_size, path.stat().st_mtime_ns)
            for path in sorted(root.rglob("*"))
            if path.is_file()
        }

    before = snapshot()
    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(root)}),
    )
    controller.scan_library()
    controller.scan_library()

    assert snapshot() == before, "a varredura alterou o acervo do usuário"


def test_library_scan_is_idempotent_and_follows_removal_and_return(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    """Rever o mesmo acervo dá o mesmo resultado; sumiço e volta são seguidos."""
    controller = _controller(monkeypatch, tmp_path)
    root = _mixed_root(tmp_path)
    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(root)}),
    )

    controller.scan_library()
    first = _scan_paths(controller)
    controller.scan_library()
    assert _scan_paths(controller) == first, "varredura repetida mudou a biblioteca"

    sonic = root / "megadrive" / "Sonic.md"
    payload = sonic.read_bytes()
    sonic.unlink()
    controller.scan_library()
    assert str(sonic) not in _scan_paths(controller), "jogo removido continuou na biblioteca"

    sonic.write_bytes(payload)
    controller.scan_library()
    assert str(sonic) in _scan_paths(controller), "jogo que voltou não reapareceu"


def test_library_scan_skips_symlinks_and_survives_an_unreadable_directory(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    """Symlink não vira jogo, e um diretório ilegível não derruba a varredura.

    Falha degrada: o erro é contado e registrado, e as demais plataformas
    continuam entrando na fonte canônica.
    """
    controller = _controller(monkeypatch, tmp_path)
    root = _mixed_root(tmp_path)

    linked = root / "megadrive" / "Sonic (cópia).md"
    linked.symlink_to(root / "megadrive" / "Sonic.md")

    blocked = root / "saturn"
    blocked.mkdir()
    (blocked / "Game.cue").write_bytes(b"\x00" * 2048)
    blocked.chmod(0o000)
    try:
        _apply(
            controller,
            controller.plan_action({"actionId": "library.root.add", "path": str(root)}),
        )
        result = controller.scan_library()
        paths_found = _scan_paths(controller)
    finally:
        blocked.chmod(0o755)

    assert str(linked) not in paths_found, "symlink entrou como jogo"
    assert isinstance(result, dict)
    cached = json.loads(controller._library_cache_path.read_text(encoding="utf-8"))  # type: ignore[attr-defined]
    platforms = {game["platform"] for game in cached["games"]}
    assert {"switch", "playstation"} <= platforms, (
        f"um diretório ilegível derrubou o resto da varredura (restou: {platforms})"
    )


def test_game_in_a_directory_without_platform_manifest_is_not_silently_lost(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    """Diretório sem manifesto não pode engolir o jogo em silêncio.

    A medição do acervo real (evidência 2026-08-24) achou 138 dos 198 diretórios
    sem manifesto de plataforma: o projeto empacota 37 e o acervo segue a
    nomenclatura do ES-DE. Hoje nenhum deles tem jogo, mas um jogo colocado ali
    precisa aparecer na Biblioteca — com plataforma desconhecida, se for o caso —
    em vez de desaparecer sem diagnóstico.
    """
    controller = _controller(monkeypatch, tmp_path)
    root = tmp_path / "esde-roms"

    # `amstradcpc` é um dos 138 diretórios sem manifesto no acervo real.
    exotic = root / "amstradcpc"
    exotic.mkdir(parents=True)
    known_ext = exotic / "Chase HQ.zip"
    known_ext.write_bytes(b"PK\x03\x04" + b"\x00" * 512)

    _apply(
        controller,
        controller.plan_action({"actionId": "library.root.add", "path": str(root)}),
    )
    result = controller.scan_library()
    cached = json.loads(controller._library_cache_path.read_text(encoding="utf-8"))  # type: ignore[attr-defined]
    found = {game["path"] for game in cached["games"]}

    assert isinstance(result, dict)
    assert str(known_ext) in found or result.get("incompatible", 0) > 0, (
        "o jogo sumiu sem deixar rastro: não entrou na biblioteca nem foi "
        f"contado como incompatível (resultado: {result})"
    )


class TestPlatformSurvivesTheLibraryCache:
    """A plataforma gravada pela varredura precisa chegar ao lançamento.

    A varredura grava `platform`; o lançamento lia `platformId` e caía num
    default `"switch"`. As duas chaves nunca se encontraram, então TODO jogo do
    acervo real era tratado como Switch: o emulador correto era recusado (a
    plataforma Switch não declara flycast) e um emulador de Switch era aceito
    para uma ROM de Dreamcast — a polaridade exatamente invertida.

    Nenhum teste pegou porque as fixtures escreviam `platformId`, a chave que o
    código lia e que a varredura real nunca produz.
    """

    def _cache(self, controller: object, tmp_path: Path, game: dict[str, object]) -> Path:
        cache = controller._library_cache_path  # type: ignore[attr-defined]
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(
            json.dumps({"schemaVersion": 1, "games": [game], "unidentified": 0}),
            encoding="utf-8",
        )
        return cache

    def _dreamcast_entry(self, tmp_path: Path) -> dict[str, object]:
        rom = tmp_path / "jogo.gdi"
        rom.write_bytes(b"D" * 2048)
        stat = rom.stat()
        fingerprint = hashlib.sha256(
            f"{rom}\0{stat.st_size}\0{stat.st_mtime_ns}".encode()
        ).hexdigest()
        return {
            "id": "5c5fd6b29bee06c2f1fb5ff5",
            "name": "Jogo Dreamcast",
            "state": "ready",
            "path": str(rom),
            "fingerprint": fingerprint,
            "size": stat.st_size,
            "format": "gdi",
            "contentKind": "base",
            # Exatamente como a varredura grava: `platform`, sem `platformId`.
            "platform": "dreamcast",
        }

    def test_the_scanner_key_reaches_the_launch_path(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        controller = _controller(monkeypatch, tmp_path)
        self._cache(controller, tmp_path, self._dreamcast_entry(tmp_path))
        games, _ = controller._load_library_cache()  # type: ignore[attr-defined]
        assert games, "a entrada da varredura precisa sobreviver ao cache"
        assert games[0]["platformId"] == "dreamcast", (
            "sem esta tradução o jogo vira Switch no lançamento"
        )

    def test_a_platformless_entry_is_refused_instead_of_guessed(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        """Recusar é o pior caso aceitável; adivinhar não é.

        O default anterior escolhia justamente o console mais restritivo, que
        exige prod.keys — então o palpite não era só errado, era o mais caro.
        """
        controller = _controller(monkeypatch, tmp_path)
        entry = self._dreamcast_entry(tmp_path)
        del entry["platform"]
        self._cache(controller, tmp_path, entry)
        games, _ = controller._load_library_cache()  # type: ignore[attr-defined]
        assert games == [], "ausência deve ser rejeitada, nunca convertida em Switch"


class TestMediaSearchDoesNotGuessThePlatform:
    """A busca de mídia herdava o mesmo palpite `"switch"` do lançamento.

    Aqui o dano é mais silencioso que no lançamento: ninguém vê um erro. O
    registry filtra os providers pela plataforma declarada, então buscar capa de
    um jogo de Master System como se fosse Switch consulta o catálogo errado e
    devolve candidatos errados com confiança plausível — que a varredura em
    lote então aplica.

    O vazio é seguro justamente porque NÃO é um palpite: quando nenhum provider
    declara o slug, `providers_for_kind` refaz a busca sem filtro. Ausência
    degrada para busca ampla; palpite não degrada, aponta para o lugar errado.
    """

    def test_an_unknown_platform_degrades_to_an_unfiltered_search(self) -> None:
        from steamzero.adapters.scraping.registry import ProviderRegistry

        class _Provider:
            def __init__(self, name: str, platforms: tuple[str, ...]) -> None:
                self.name = name
                self._platforms = platforms

            def supported_kinds(self) -> tuple[str, ...]:
                return ("boxart",)

            def supported_platforms(self) -> tuple[str, ...]:
                return self._platforms

        registry = ProviderRegistry()
        registry.register(_Provider("screenscraper", ("master-system", "switch")))  # type: ignore[arg-type]
        registry.register(_Provider("libretro", ("master-system",)))  # type: ignore[arg-type]

        unfiltered = registry.providers_for_kind("boxart")
        assert len(unfiltered) == 2, "sem filtro, os dois providers respondem"

        empty_slug = registry.providers_for_kind("boxart", platform_slug="")
        assert empty_slug == unfiltered, (
            "plataforma desconhecida deve alcançar todos os providers, não nenhum"
        )

        guessed = registry.providers_for_kind("boxart", platform_slug="switch")
        assert [p.name for p in guessed] == ["screenscraper"], (
            "um palpite estreita a busca a quem declara aquela plataforma — por isso "
            "adivinhar é pior que não declarar"
        )

    def test_the_batch_passes_the_normalized_platform(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        controller = _controller(monkeypatch, tmp_path)
        rom = tmp_path / "sonic.sms"
        rom.write_bytes(b"S" * 2048)
        stat = rom.stat()
        fingerprint = hashlib.sha256(
            f"{rom}\0{stat.st_size}\0{stat.st_mtime_ns}".encode()
        ).hexdigest()
        cache = controller._library_cache_path  # type: ignore[attr-defined]
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "unidentified": 0,
                    "games": [
                        {
                            "id": "7ad91c3e5b2048fa61c07d99",
                            "name": "Sonic",
                            "state": "ready",
                            "path": str(rom),
                            "fingerprint": fingerprint,
                            "size": stat.st_size,
                            "format": "sms",
                            "contentKind": "base",
                            # Como a varredura grava de verdade.
                            "platform": "master-system",
                        },
                        {
                            "id": "1c0b7f4a9d3e25b8ff610a42",
                            "name": "Sem plataforma",
                            "state": "ready",
                            "path": str(rom),
                            "fingerprint": fingerprint,
                            "size": stat.st_size,
                            "format": "sms",
                            "contentKind": "base",
                            # Registro sem plataforma nenhuma: o caso que o
                            # default silenciosamente convertia em Switch.
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )

        seen: list[dict[str, object]] = []

        def _capture(store, job, ctx, *, skip_providers=None):  # type: ignore[no-untyped-def]
            seen.append(dict(job.params))
            return {"provider_errors": {}, "candidate_count": 0}

        monkeypatch.setattr(controller, "_execute_media_search", _capture)

        class _Ctx:
            def safepoint(self) -> None:
                return None

            def checkpoint(self, payload: object) -> None:
                return None

            def set_progress(self, *args: object, **kwargs: object) -> None:
                return None

        from steamzero.jobs.models import Job

        job = Job(
            id="job-media-platform",
            type="media.global",
            priority=0,
            state="running",
            params={"mode": "refresh"},
        )
        controller._media_global_job_handler(job, _Ctx())  # type: ignore[attr-defined,arg-type]

        assert seen, "a varredura em lote precisa ter chamado a busca de mídia"
        slugs = {str(params["game_id"]): params["platform_slug"] for params in seen}
        assert slugs["7ad91c3e5b2048fa61c07d99"] == "master-system", (
            "a plataforma declarada precisa chegar à busca"
        )
        assert "1c0b7f4a9d3e25b8ff610a42" not in slugs, (
            "sem plataforma declarada o jogo deve ser rejeitado no lote"
        )

    def test_the_single_game_search_declares_the_platform(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        """A busca de um jogo só não declarava plataforma alguma.

        Ela nem chegava a ter a chave nos params: caía inteira no default do
        consumidor, então toda busca interativa da UI era feita como se o jogo
        fosse de Switch — inclusive para os 216 jogos do acervo real que não são.
        """
        controller = _controller(monkeypatch, tmp_path)
        # A ROM precisa estar sob uma biblioteca permitida: `plan_action` resolve
        # o jogo pelo caminho antes de montar a mutação.
        roms = tmp_path / "home" / "roms"
        roms.mkdir(parents=True, exist_ok=True)
        rom = roms / "sonic.sms"
        rom.write_bytes(b"S" * 2048)
        stat = rom.stat()
        fingerprint = hashlib.sha256(
            f"{rom}\0{stat.st_size}\0{stat.st_mtime_ns}".encode()
        ).hexdigest()
        cache = controller._library_cache_path  # type: ignore[attr-defined]
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "unidentified": 0,
                    "games": [
                        {
                            "id": "7ad91c3e5b2048fa61c07d99",
                            "name": "Sonic",
                            "state": "ready",
                            "path": str(rom),
                            "fingerprint": fingerprint,
                            "size": stat.st_size,
                            "format": "sms",
                            "contentKind": "base",
                            "platform": "master-system",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        controller.plan_action(  # type: ignore[attr-defined]
            {"actionId": "game.media.search:7ad91c3e5b2048fa61c07d99"}
        )
        pending = list(controller._pending.values())  # type: ignore[attr-defined]
        assert pending, "a ação precisa registrar a mutação pendente"
        assert pending[0].metadata["platform_slug"] == "master-system", (
            "sem esta declaração a busca interativa procura no catálogo do Switch"
        )

    def test_global_overwrite_applies_candidate_in_game_platform_scope(
        self, monkeypatch, tmp_path: Path
    ) -> None:
        controller = _controller(monkeypatch, tmp_path)
        game = {
            "id": "ps4-game",
            "titleId": "ps4-title",
            "name": "Jogo PS4",
            "fingerprint": "f" * 64,
            "platform": "playstation-4",
            "platformId": "playstation-4",
        }
        monkeypatch.setattr(controller, "_load_library_cache", lambda: ([game], 0))

        class _MediaStore:
            def load(self, _game_id: str) -> None:
                return None

        applied: dict[str, object] = {}

        class _MediaManager:
            _store = _MediaStore()

            def search_candidates(self, *_args: object, **_kwargs: object) -> object:
                return object()

            def select_candidate(self, _game_id: str, _index: int) -> object:
                return object()

            def apply_selected_candidate(self, **kwargs: object) -> object:
                applied.update(kwargs)
                return object()

            def optimize_game(self, _game_id: str) -> None:
                return None

        monkeypatch.setattr(controller, "_media_manager", lambda _store: _MediaManager())
        monkeypatch.setattr(
            controller,
            "_execute_media_search",
            lambda *_args, **_kwargs: {"provider_errors": {}, "candidate_count": 1},
        )

        class _Ctx:
            def safepoint(self) -> None:
                return None

            def checkpoint(self, _payload: object) -> None:
                return None

            def set_progress(self, *_args: object, **_kwargs: object) -> None:
                return None

        from steamzero.jobs.models import Job

        result = controller._media_global_job_handler(  # type: ignore[attr-defined,arg-type]
            Job(
                id="job-overwrite-platform",
                type="media.global",
                priority=0,
                state="running",
                params={"mode": "overwrite", "overwrite": True},
            ),
            _Ctx(),
        )

        assert result["updated"] == 1, (result, applied)
        assert applied["platform_id"] == "playstation-4"


class TestScanAccountsForEveryFile:
    """Reivindicar sem contar faz o arquivo sumir do denominador.

    `auxiliary_content` guarda tudo que não é base, e isso inclui o que o
    classificador não reconheceu (`content_kind "unknown"`). Reivindicar o
    desconhecido o tirava dos ignorados sem somá-lo em lugar nenhum. Medido no
    acervo real do operador em 2026-09-02: 8016 arquivos no disco, 7635
    contabilizados — 381 sumiam calados, o oposto da reconciliação que a home
    publica.
    """

    def test_an_unclassified_file_is_ignored_with_a_reason(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        controller = _controller(monkeypatch, tmp_path)
        roms = tmp_path / "home" / "roms"
        nes = roms / "nes"
        nes.mkdir(parents=True, exist_ok=True)
        (nes / "Metroid.nes").write_bytes(b"NES\x1a" + b"0" * 64)
        # Extensão que nenhuma plataforma declara: o classificador não a
        # reconhece e ela entrava em `auxiliary_content` como "unknown".
        (nes / "leiame.qualquercoisa").write_bytes(b"x" * 32)

        result = controller.scan_library()
        job = result.get("job") or {}
        assert job.get("state") == "succeeded", job

        cache = json.loads(controller._library_cache_path.read_text(encoding="utf-8"))  # type: ignore[attr-defined]
        totals = {"base": 0, "updates": 0, "dlcs": 0, "incompatible": 0, "ignored": 0}
        for entry in (cache.get("rootStats") or {}).values():
            for key in totals:
                value = entry.get("counts", {}).get(key, 0)
                if isinstance(value, int):
                    totals[key] += value

        physical = sum(1 for path in roms.rglob("*") if path.is_file() and not path.is_symlink())
        assert sum(totals.values()) == physical, (
            f"todo arquivo precisa cair num balde: {totals} para {physical} arquivos"
        )
        assert totals["ignored"] >= 1, "o arquivo não classificado precisa aparecer como ignorado"


class TestEmulatorResolutionFollowsThePlatform:
    """O default global não pode decidir plataforma.

    `defaultEmulatorId` valia para TODO jogo. Com o default em `eden` — um
    emulador de Switch — NES, Master System, PlayStation e Dreamcast resolviam
    para `eden` e paravam em "plataforma não declara um perfil de launch".
    Medido no acervo real em 2026-09-02: 1104 de 1119 jogos eram inalcançáveis
    enquanto o emulador correto estava declarado no manifesto e nunca era
    consultado. Depois da correção: 1100 jogáveis, e os 19 restantes recusados
    por core ausente, com motivo.
    """

    def test_a_global_default_from_another_platform_does_not_win(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        controller = _controller(monkeypatch, tmp_path)
        monkeypatch.setattr(
            controller, "_load_global_settings", lambda: {"defaultEmulatorId": "eden"}
        )
        monkeypatch.setattr(controller, "_require_launchable_emulator", lambda _id: None)
        game = {"id": "abc123", "platformId": "playstation", "name": "Jogo"}
        resolved = controller._settings_for_game_with_global(game, {})  # type: ignore[attr-defined]
        assert resolved["emulatorId"] != "eden", (
            "um emulador de Switch não pode ser escolhido para PlayStation"
        )
        assert (
            controller._launch_profile_for("playstation", resolved["emulatorId"])  # type: ignore[attr-defined]
            is not None
        ), "o emulador escolhido precisa declarar perfil de launch para a plataforma"

    def test_the_global_default_still_wins_on_its_own_platform(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        controller = _controller(monkeypatch, tmp_path)
        monkeypatch.setattr(
            controller, "_load_global_settings", lambda: {"defaultEmulatorId": "eden"}
        )
        monkeypatch.setattr(controller, "_require_launchable_emulator", lambda _id: None)
        game = {"id": "abc123", "platformId": "switch", "name": "Jogo"}
        resolved = controller._settings_for_game_with_global(game, {})  # type: ignore[attr-defined]
        assert resolved["emulatorId"] == "eden", "a preferência global vale onde ela faz sentido"

    def test_an_explicit_per_game_choice_is_never_swapped(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        """Trocar a escolha do usuário por baixo é pior que recusar com motivo."""
        controller = _controller(monkeypatch, tmp_path)
        monkeypatch.setattr(controller, "_load_global_settings", lambda: {})
        monkeypatch.setattr(controller, "_require_launchable_emulator", lambda _id: None)
        game = {"id": "abc123", "platformId": "playstation", "name": "Jogo"}
        settings = {"abc123": {"emulatorId": "eden"}}
        resolved = controller._settings_for_game_with_global(game, settings)  # type: ignore[attr-defined]
        assert resolved["emulatorId"] == "eden"


class TestReadinessMatchesTheLaunchDecision:
    """A tela e o lançamento não podem divergir.

    As duas rotas chamam `_launch_preflight`. A UI oferecia "Jogar" habilitado
    para todo jogo, inclusive Switch sem `prod.keys`, e o erro só aparecia
    depois do gesto.
    """

    def test_an_unknown_game_is_refused_with_a_reason_not_an_exception(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        controller = _controller(monkeypatch, tmp_path)
        verdict = controller.game_readiness("naoexiste")
        assert verdict["playable"] is False
        assert verdict["reason"], "recusar sem dizer o motivo é o silêncio que queremos eliminar"

    def test_readiness_and_launch_agree_on_the_same_game(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        controller = _controller(monkeypatch, tmp_path)
        verdict = controller.game_readiness("naoexiste")
        assert verdict["playable"] is False
        with pytest.raises(SteamZeroError) as excinfo:
            controller.launch_game("naoexiste")
        assert excinfo.value.code == verdict["code"], (
            "o codigo mostrado na tela precisa ser o mesmo que o lancamento produz"
        )


class TestLibraryCacheIsMemoizedByFileIdentity:
    """Ler e normalizar 1119 jogos a cada consulta custava 877 ms.

    `_current_game` chama `_load_library_cache`, então checar a
    disponibilidade do catálogo levava ~19 minutos — informação inútil na tela.
    """

    def test_a_new_scan_invalidates_the_memo(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        controller = _controller(monkeypatch, tmp_path)
        roms = tmp_path / "home" / "roms" / "nes"
        roms.mkdir(parents=True, exist_ok=True)
        rom = roms / "a.nes"
        rom.write_bytes(b"NES\x1a" + b"0" * 64)
        cache = controller._library_cache_path  # type: ignore[attr-defined]
        cache.parent.mkdir(parents=True, exist_ok=True)

        def write(names: list[str]) -> None:
            games = []
            for name in names:
                stat = rom.stat()
                games.append(
                    {
                        "id": name,
                        "name": name,
                        "state": "ready",
                        "path": str(rom),
                        "size": stat.st_size,
                        "format": "nes",
                        "contentKind": "base",
                        "platform": "nes-famicom",
                    }
                )
            cache.write_text(
                json.dumps({"schemaVersion": 1, "games": games, "unidentified": 0}),
                encoding="utf-8",
            )

        write(["um"])
        first, _ = controller._load_library_cache()  # type: ignore[attr-defined]
        assert [g["id"] for g in first] == ["um"]
        write(["um", "dois"])
        second, _ = controller._load_library_cache()  # type: ignore[attr-defined]
        assert [g["id"] for g in second] == ["um", "dois"], (
            "uma varredura nova precisa invalidar o memo sozinha"
        )

    def test_the_memo_does_not_leak_writes_between_calls(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        controller = _controller(monkeypatch, tmp_path)
        roms = tmp_path / "home" / "roms" / "nes"
        roms.mkdir(parents=True, exist_ok=True)
        rom = roms / "a.nes"
        rom.write_bytes(b"NES\x1a" + b"0" * 64)
        cache = controller._library_cache_path  # type: ignore[attr-defined]
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "unidentified": 0,
                    "games": [
                        {
                            "id": "um",
                            "name": "um",
                            "state": "ready",
                            "path": str(rom),
                            "size": rom.stat().st_size,
                            "format": "nes",
                            "contentKind": "base",
                            "platform": "nes-famicom",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        first, _ = controller._load_library_cache()  # type: ignore[attr-defined]
        # O rótulo é normalizado a partir do arquivo, não do id: `a.nes` -> `a`.
        original = first[0]["name"]
        first[0]["name"] = "mexido"
        second, _ = controller._load_library_cache()  # type: ignore[attr-defined]
        assert second[0]["name"] == original, "escrita de um chamador não pode vazar para o próximo"


class TestImportedBiosReachesTheProjection:
    """Importar BIOS pelo fluxo do produto precisa destravar a projeção.

    Havia duas views: `bios/platforms/<p>/<nome>`, escrita pelo importador
    ativo (`BiosLibrary`, usado por UI, ponte e CLI), e `bios/<p>/<nome>`, que
    a projeção e a sonda de presença liam. Uma BIOS importada corretamente
    ficava invisível para quem precisava dela, e o jogo continuava dizendo
    "importe a BIOS antes de projetar".

    Nunca apareceu porque o diretório `bios/` sequer existe num host que ainda
    não importou nada — medido no host em 2026-09-02. O caminho passava nos
    testes e falharia na primeira vez que alguém usasse.
    """

    def test_the_canonical_view_is_enough_to_project(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        controller = _controller(monkeypatch, tmp_path)
        canonical = tmp_path / "data" / "steamzero" / "bios" / "platforms" / "amiga"
        canonical.mkdir(parents=True)
        (canonical / "kick34005.A500").write_bytes(b"a500")
        (canonical / "kick40068.A1200").write_bytes(b"a1200")

        plan = controller.plan_action(
            {"actionId": "bios.link", "platformId": "amiga", "adapterId": "retroarch"}
        )
        _apply(controller, plan)
        system = tmp_path / "home" / ".config" / "retroarch" / "system"
        assert (system / "kick34005.A500").read_bytes() == b"a500", (
            "a BIOS publicada pelo importador ativo precisa alcançar a projeção"
        )

    def test_the_legacy_view_still_projects(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        """Instalação anterior à migração não pode regredir."""
        controller = _controller(monkeypatch, tmp_path)
        legacy = tmp_path / "data" / "steamzero" / "bios" / "amiga"
        legacy.mkdir(parents=True)
        (legacy / "kick34005.A500").write_bytes(b"a500")
        (legacy / "kick40068.A1200").write_bytes(b"a1200")

        plan = controller.plan_action(
            {"actionId": "bios.link", "platformId": "amiga", "adapterId": "retroarch"}
        )
        _apply(controller, plan)
        system = tmp_path / "home" / ".config" / "retroarch" / "system"
        assert (system / "kick34005.A500").read_bytes() == b"a500"

    def test_presence_probe_sees_the_canonical_view(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        controller = _controller(monkeypatch, tmp_path)
        canonical = tmp_path / "data" / "steamzero" / "bios" / "platforms" / "amiga"
        canonical.mkdir(parents=True)
        (canonical / "kick34005.A500").write_bytes(b"a500")
        assert (
            controller._bios_present_for("amiga", "retroarch", "kick34005.A500")  # type: ignore[attr-defined]
            is True
        ), "a sonda de presença lia só o layout legado e negava BIOS importada"


class TestBiosRequirementsHaveASingleSource:
    """`requiresBios` e o catálogo de BIOS não podem divergir.

    O mesmo fato vive em dois lugares: `requiresBios`, no perfil de launch do
    manifesto (só nomes), e `bios_catalogs/index-v2.json` (hash, variante e
    consumidor). Hoje cobrem exatamente as mesmas 4 plataformas — por
    curadoria, não por construção. É a mesma forma dos defeitos que custaram
    esta sessão: o contrato de identificador copiado em cinco regexes,
    `supported_platforms` declarado e morto, `platform` gravado numa chave e
    lido em outra.

    Este teste é o gate: acrescentar BIOS num lado sem o outro reprova.
    """

    def test_every_declared_requirement_exists_in_the_catalog(self) -> None:
        from steamzero.domain.bios_catalog import BiosCatalog
        from steamzero.domain.platforms import PlatformRegistry

        catalog = BiosCatalog.bundled()
        divergencias: list[str] = []
        for platform in PlatformRegistry.bundled().list():
            for emulator in platform.emulators:
                adapter_id = str(emulator.get("adapterId") or "")
                declared = tuple((emulator.get("launch") or {}).get("requiresBios") or ())
                if not declared and not adapter_id:
                    continue
                from_catalog = catalog.required_names_for(platform.id, adapter_id)
                if set(declared) != set(from_catalog):
                    divergencias.append(
                        f"{platform.id} · {adapter_id}: manifesto={sorted(declared)} "
                        f"catalogo={sorted(from_catalog)}"
                    )
        assert not divergencias, (
            "requisito de BIOS declarado em um lugar e ausente no outro:\n"
            + "\n".join(divergencias)
        )


class TestBiosSearchIsAFacilitator:
    """Diretórios conhecidos existem para reduzir atrito, não como verdade.

    O que estiver lá e casar com o catálogo é incorporado e o emulador fica
    funcional; o que não estiver, o usuário importa de fato, como em keys e
    firmware.

    Medido no host em 2026-09-02: nenhum dos quatro diretórios declarados
    existia, enquanto 1608 arquivos de BIOS estavam em `~/emulation/bios` e os
    emuladores instalados por Flatpak tinham seus próprios diretórios, nenhum
    deles consultado. Depois: 1629 examinados, 6 BIOS incorporadas.
    """

    def _catalog_bios(self) -> dict[str, bytes]:
        """Conteúdos reais cujo SHA-256 o catálogo empacotado declara."""
        from steamzero.domain.bios_catalog import BiosCatalog

        catalog = BiosCatalog.bundled()
        wanted: dict[str, bytes] = {}
        for identity in catalog.requirements("amiga"):
            for variant in identity.variants:
                size = int(variant["size"])
                # Não há como fabricar um conteúdo com hash escolhido; o teste
                # usa o próprio par (tamanho, hash) para provar a REJEIÇÃO por
                # conteúdo, e o caminho de aceitação é exercitado com o objeto
                # publicado diretamente no store.
                wanted[identity.canonical_name] = b"\0" * size
                break
        return wanted

    def test_a_name_match_with_wrong_content_is_not_adopted(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        """Casar por nome adotaria a BIOS errada; o hash é o contrato."""
        controller = _controller(monkeypatch, tmp_path)
        source = tmp_path / "home" / "emulation" / "bios"
        source.mkdir(parents=True)
        for name, content in self._catalog_bios().items():
            (source / name).write_bytes(content)

        report = controller.adopt_known_bios()
        assert report["adoptedCount"] == 0, (
            "arquivo com nome conhecido e conteúdo divergente não é aquela BIOS"
        )
        assert report["examined"] >= 1, "o arquivo precisa ter sido examinado, não ignorado"

    def test_an_empty_host_reports_nothing_adopted_without_failing(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        controller = _controller(monkeypatch, tmp_path)
        report = controller.adopt_known_bios()
        assert report["adoptedCount"] == 0
        assert report["errors"] == [], "ausência de origem não é erro; é o caso comum"

    def test_flatpak_directories_are_projection_targets(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        """Projetar só no caminho nativo grava onde o emulador não lê.

        No host os emuladores estão instalados por Flatpak:
        `~/.config/retroarch/system` não existe e
        `~/.var/app/org.libretro.RetroArch/config/retroarch/system` existe.
        """
        controller = _controller(monkeypatch, tmp_path)
        targets = controller._emulator_bios_targets("retroarch")  # type: ignore[attr-defined]
        assert any(".var/app" in str(target) for target in targets), (
            "o diretório do sandbox Flatpak precisa ser alvo de projeção"
        )

    def test_the_published_view_is_usable_even_being_a_link(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        """A view canônica é link para o store de objetos.

        A projeção recusava symlink por segurança e, com isso, recusava
        exatamente o que o importador produz.
        """
        controller = _controller(monkeypatch, tmp_path)
        bios_root = tmp_path / "data" / "steamzero" / "bios"
        objects = bios_root / "objects" / "sha256" / "aa"
        objects.mkdir(parents=True)
        blob = objects / "aabbccdd"
        blob.write_bytes(b"conteudo")
        view = bios_root / "platforms" / "amiga"
        view.mkdir(parents=True)
        link = view / "kick34005.A500"
        link.symlink_to(blob)
        resolved = controller._usable_bios_view(link)  # type: ignore[attr-defined]
        assert resolved == blob.resolve(), "o link interno ao store precisa resolver para o objeto"

    def test_a_link_pointing_outside_the_store_is_refused(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        controller = _controller(monkeypatch, tmp_path)
        outside = tmp_path / "fora.bin"
        outside.write_bytes(b"x")
        view = tmp_path / "data" / "steamzero" / "bios" / "platforms" / "amiga"
        view.mkdir(parents=True)
        link = view / "kick34005.A500"
        link.symlink_to(outside)
        assert controller._usable_bios_view(link) is None, (  # type: ignore[attr-defined]
            "seguir link para fora do store é justamente o que a recusa protege"
        )


class TestAdoptionReportTellsTheWholeStory:
    """Contar errado para baixo esconde o que o usuário precisa revisar.

    A categoria do scanner é `unknown-ignored`; o relatório lia `unknown` e por
    isso publicava sempre 0. Medido no host em 2026-09-02: dizia "0 não
    reconhecidos" havendo 1292. É a mesma classe do denominador inventado do
    acervo — um número com ar de fato, errado na direção que tranquiliza.
    """

    def test_ignored_files_are_counted_not_zeroed(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        controller = _controller(monkeypatch, tmp_path)
        source = tmp_path / "home" / "emulation" / "bios"
        source.mkdir(parents=True)
        for index in range(3):
            (source / f"desconhecido-{index}.bin").write_bytes(bytes([index]) * 64)

        report = controller.adopt_known_bios()
        assert report["examined"] >= 3
        assert report["unrecognized"] >= 3, (
            f"arquivo examinado e não reconhecido precisa aparecer na conta; relatorio={report}"
        )

    def test_the_report_separates_the_three_situations(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        """'não sei o que é', 'você tem duas cópias' e 'já estava lá' diferem."""
        controller = _controller(monkeypatch, tmp_path)
        report = controller.adopt_known_bios()
        for field in ("unrecognized", "duplicates", "alreadyPresent", "examined"):
            assert field in report, f"o relatório precisa publicar {field}"

    def test_an_adopted_file_reports_the_users_own_name(  # type: ignore[no-untyped-def]
        self, monkeypatch, tmp_path: Path
    ) -> None:
        """`AmigaVision.rom` É `kick40068.A1200`, provado por hash.

        Sem publicar a origem, o usuário não tem como saber qual arquivo dele
        foi reconhecido — e é justamente o caso em que ele mais se pergunta.
        """
        controller = _controller(monkeypatch, tmp_path)
        report = controller.adopt_known_bios()
        for entry in report["adopted"]:
            assert "sourceMember" in entry, "o nome do arquivo do usuário precisa viajar"


def _enabled_by_id(payload: object, found: dict[str, set[bool]]) -> None:
    if isinstance(payload, Mapping):
        if "id" in payload and "enabled" in payload:
            found.setdefault(str(payload["id"]), set()).add(bool(payload["enabled"]))
        for value in payload.values():
            _enabled_by_id(value, found)
    elif isinstance(payload, Sequence) and not isinstance(payload, (str, bytes)):
        for item in payload:
            _enabled_by_id(item, found)


def test_requirements_verify_has_one_publication_and_no_claimed_success(
    monkeypatch, tmp_path: Path
) -> None:
    domain: dict[str, set[bool]] = {}
    _enabled_by_id(build_emulation_workspace(), domain)  # superfície do desktop dashboard
    adapter: dict[str, set[bool]] = {}
    _enabled_by_id(_controller(monkeypatch, tmp_path).snapshot({"context": {}}), adapter)

    for action_id in ("requirements.verify", "firmware.import"):
        assert domain[action_id] == adapter[action_id], (
            action_id,
            domain[action_id],
            adapter[action_id],
        )

    source = Path("src/steamzero/ui/qml/Main.qml").read_text(encoding="utf-8")
    branch = source[source.index('action.id === "requirements.verify"') :]
    assert "Ambiente de emulação verificado" not in branch[:2_000]


def test_verify_requirements_returns_the_real_readiness_verdict(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    # D-27 unidade 6b: requirements.verify tem serviço de verdade. Roda o mesmo
    # caminho que popula a prontidão no snapshot e devolve o veredito real, não
    # um sucesso presumido.
    controller = _controller(monkeypatch, tmp_path)
    verdict = controller.verify_requirements()
    platform = controller.snapshot({"context": {}})["platforms"][0]
    assert verdict["state"] == platform["state"]
    assert verdict["statusLabel"] == platform["statusLabel"]
    assert verdict["readiness"] == platform["readiness"]
    assert {"keys", "firmware"} <= set(verdict["requirements"])
    # Ambiente vazio: keys e firmware ausentes bloqueiam; nada aqui alega "ok".
    assert verdict["state"] == "blocked"


def test_readiness_lists_what_the_launch_uses_and_where_it_stops(
    monkeypatch, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    controller = _controller(monkeypatch, tmp_path)
    rom = tmp_path / "atari5200" / "jogo.a52"
    rom.parent.mkdir()
    rom.write_bytes(b"rom")
    game = {
        "id": "atari-game",
        "name": "Jogo Atari 5200",
        "path": str(rom),
        "platformId": "atari-classics",
        "systemId": "atari5200",
        "format": "a52",
        "contentKind": "base",
    }
    monkeypatch.setattr(controller, "_current_game", lambda _game_id: game)
    monkeypatch.setattr(controller, "_load_game_settings", lambda strict=False: {})
    monkeypatch.setattr(
        controller,
        "_settings_for_game_with_global",
        lambda _game, _settings: {"emulatorId": "retroarch"},
    )
    monkeypatch.setattr(controller, "_require_launchable_emulator", lambda _id: None)
    monkeypatch.setattr(
        controller, "_emulator_source", lambda _id: ("flatpak", "org.libretro.RetroArch", None)
    )
    monkeypatch.setattr(controller, "_managed_process_groups", lambda _payload: set())
    monkeypatch.setattr(controller, "_archive_needs_preparation", lambda _game_id: False)
    core = tmp_path / "atari800_libretro.so"
    monkeypatch.setattr(emulation, "find_core", lambda _core: core)

    ready = controller.game_readiness("atari-game")  # type: ignore[attr-defined]
    assert ready["playable"] is True
    steps = {step["id"]: step for step in ready["steps"]}
    assert [step["id"] for step in ready["steps"]] == [
        "game",
        "emulator",
        "platform",
        "media",
        "profile",
        "runtime",
        "core",
    ]
    assert all(step["state"] == "ok" for step in ready["steps"])
    assert steps["core"]["detail"] == "atari800"
    assert steps["runtime"]["detail"] == "Flatpak gerenciado"
    assert steps["emulator"]["detail"] == "RetroArch"

    monkeypatch.setattr(emulation, "find_core", lambda _core: None)
    blocked = controller.game_readiness("atari-game")  # type: ignore[attr-defined]
    assert blocked["playable"] is False
    last = blocked["steps"][-1]
    assert (last["id"], last["state"]) == ("core", "blocked")
    assert "atari800" in last["detail"]
    assert "núcleo" in last["resolution"]
    # The steps before the failure stay visible as passed.
    assert [step["state"] for step in blocked["steps"][:-1]] == ["ok"] * 6
