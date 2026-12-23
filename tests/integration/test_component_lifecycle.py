# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""G27: fachada ComponentLifecycle — roteamento, verdade de estado e planos v2.

A matriz AppImage/Flatpak x missing/installed/degraded/EOL é o contrato: nenhum
estado pode colapsar em outro, falha de um adapter não derruba os demais, e o
plano v2 sobrevive a processos diferentes. Nenhum teste executa flatpak real
nem toca o host.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Iterator, Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest

import steamzero.adapters.lifecycle as lifecycle_module
from fixtures.eol_adapter import EOL_ID, EOL_REF, eol_registry
from steamzero.adapters import input_devices
from steamzero.adapters.flatpak import FlatpakExecutor, FlatpakPlan, FlatpakState
from steamzero.adapters.lifecycle import ComponentLifecycle, route_for
from steamzero.adapters.registry import (
    AdapterRegistry,
    AdapterSource,
    load_manifest,
    load_retired_catalog,
)
from steamzero.core import fs, paths, state
from steamzero.core.errors import SteamZeroError
from steamzero.core.transaction import SimulatedKill, set_crash_hook

TARGET = "a" * 64


class FakeFlatpak:
    """Porta Flatpak determinística: instala, deploya e resolve commits pinados."""

    def __init__(self, initial: FlatpakState | None = None) -> None:
        self.current = initial or FlatpakState(False, "org.libretro.RetroArch")
        self.available = {TARGET}
        self.blocked: set[str] = set()
        self.fail_status: Exception | None = None
        self.smoke_error: Exception | None = None
        self.calls: list[tuple[object, ...]] = []

    def status(self, ref: str) -> FlatpakState:
        self.calls.append(("status", ref))
        if self.fail_status is not None:
            raise self.fail_status
        if self.current.ref != ref:
            return FlatpakState(False, ref)
        return self.current

    def resolve(self, remote: str, ref: str, commit: str) -> str:
        self.calls.append(("resolve", remote, ref, commit))
        if commit in self.blocked:
            raise SteamZeroError("E-SUPPLY-UPSTREAM-GONE")
        return commit

    def install(self, remote: str, ref: str) -> None:
        self.calls.append(("install", remote, ref))
        self.current = FlatpakState(True, ref, remote, "f" * 64)

    def deploy(self, ref: str, commit: str) -> None:
        self.calls.append(("deploy", ref, commit))
        self.current = FlatpakState(True, ref, self.current.origin or "flathub", commit)

    def uninstall(self, ref: str) -> None:
        self.calls.append(("uninstall", ref))
        self.current = FlatpakState(False, ref)

    def smoke(
        self,
        ref: str,
        arguments: Sequence[str],
        environment: Sequence[tuple[str, str]] = (),
        exit_codes: Sequence[int] = (0,),
        match: str | None = None,
        mode: str = "application",
    ) -> None:
        self.calls.append(("smoke", ref, arguments, environment, exit_codes, match))
        if self.smoke_error is not None:
            raise self.smoke_error


class FakeArtifacts:
    def __init__(self, artifacts: dict[str, bytes]) -> None:
        self.artifacts = artifacts
        self.requests: list[str] = []

    def fetch(self, source: AdapterSource) -> bytes:
        assert source.url is not None
        self.requests.append(source.url)
        return self.artifacts[source.url]


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[state.StateStore]:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    fs.ensure_state_layout()
    opened = state.open_state()
    yield opened
    opened.close()


def portable_manifest(
    version: str,
    payload: bytes,
    *,
    capabilities: list[str] | None = None,
    source_type: str = "appimage",
) -> dict:
    return {
        "schemaVersion": 1,
        "id": "demo-emulator",
        "kind": "emulator",
        "platforms": ["demo"],
        "capabilities": capabilities
        or ["detect", "status", "install", "update", "verify", "uninstall"],
        "sources": [
            {
                "type": source_type,
                "version": version,
                "priority": 1,
                "url": f"https://fixtures.invalid/demo-{version}.AppImage",
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
        ],
        "verify": {"smokeTest": ["--version"]},
        "license": "MIT",
        "upstream": "https://example.invalid/demo",
    }


def executable_payload(body: str = "#!/bin/sh\necho ok\n") -> bytes:
    return body.encode()


def portable_registry(
    version: str, payload: bytes, *, capabilities: list[str] | None = None
) -> AdapterRegistry:
    return AdapterRegistry(
        [load_manifest(portable_manifest(version, payload, capabilities=capabilities))]
    )


def retired_registry(version: str, payload: bytes) -> AdapterRegistry:
    legacy = portable_manifest(version, payload)
    tombstones = load_retired_catalog(
        {
            "schemaVersion": 1,
            "tombstones": [
                {
                    "adapterId": "demo-emulator",
                    "retiredAt": "2026-08-06",
                    "lastSupportedVersion": version,
                    "reason": "fixture de retirada explícita",
                    "deploymentPolicy": "uninstall-only",
                    "dataPolicy": "preserve",
                    "legacyManifest": legacy,
                }
            ],
        }
    )
    return AdapterRegistry([], retired=tombstones)


def bundled_with_fake(flatpak: FakeFlatpak, store: state.StateStore) -> ComponentLifecycle:
    registry = AdapterRegistry.bundled()
    return ComponentLifecycle(
        store,
        registry,
        flatpak_factory=lambda: flatpak,  # type: ignore[arg-type]
    )


def _retroarch_lifecycle(
    store: state.StateStore,
    spawned: list[tuple[object, ...]],
    managed: input_devices.ManagedRetroArchConfig,
) -> ComponentLifecycle:
    """Lifecycle com o RetroArch reportado como instalado."""
    registry = AdapterRegistry.bundled()
    source = registry.get("retroarch").preferred_source("flatpak", allow_eol=True)
    assert source.ref is not None
    fake = FakeFlatpak(FlatpakState(True, source.ref, source.remote, source.version))
    return ComponentLifecycle(
        store,
        registry,
        flatpak_factory=lambda: fake,  # type: ignore[arg-type]
        which=lambda _name: "/usr/bin/flatpak",
        spawn=lambda argv: spawned.append(tuple(argv)) or 0,  # type: ignore[return-value]
        retroarch_config=managed,
    )


def eol_with_fake(flatpak: FakeFlatpak, store: state.StateStore) -> ComponentLifecycle:
    return ComponentLifecycle(
        store,
        eol_registry(),
        flatpak_factory=lambda: flatpak,  # type: ignore[arg-type]
    )


class TestRoutingMatrix:
    """AppImage/Flatpak x missing/installed/degraded/EOL sem colapso de estado."""

    def test_portable_missing(self, store: state.StateStore, tmp_path: Path) -> None:
        registry = portable_registry("1.0.0", executable_payload())
        lifecycle = ComponentLifecycle(store, registry, artifacts=FakeArtifacts({}))
        status = lifecycle.status("demo-emulator")
        assert status["state"] == "missing"
        assert status["installed"] is False
        assert status["executor"] == "engine"
        assert status["sourceType"] == "appimage"
        assert status["targetVersion"] == "1.0.0"


class TestRetiredAdapters:
    def test_explicit_tombstone_preserves_deployment_for_safe_uninstall(
        self, store: state.StateStore
    ) -> None:
        payload = executable_payload()
        active = ComponentLifecycle(
            store,
            portable_registry("1.0.0", payload),
            artifacts=FakeArtifacts({"https://fixtures.invalid/demo-1.0.0.AppImage": payload}),
        )
        install = active.plan("demo-emulator", "install")
        active.apply(install.plan_id, install.confirm_token)
        preserved = paths.config_home() / "demo-emulator" / "preferences.json"
        preserved.parent.mkdir(parents=True, exist_ok=True)
        preserved.write_text("{}", encoding="utf-8")

        lifecycle = ComponentLifecycle(store, retired_registry("1.0.0", payload))
        status = lifecycle.status("demo-emulator")
        assert status["state"] == "retired"
        assert status["deploymentState"] == "installed"
        assert status["replacementAdapterId"] is None
        assert [row["id"] for row in lifecycle.status_all()] == ["demo-emulator"]

        with pytest.raises(SteamZeroError) as error:
            lifecycle.plan("demo-emulator", "install")
        assert error.value.code == "E-COMPONENT-DEGRADED"

        uninstall = lifecycle.plan("demo-emulator", "uninstall")
        result = lifecycle.apply(uninstall.plan_id, uninstall.confirm_token)
        assert result["status"] == "ok"
        assert lifecycle.status("demo-emulator")["deploymentState"] == "missing"
        assert preserved.read_text(encoding="utf-8") == "{}"

    def test_absent_manifest_without_explicit_tombstone_is_not_retired(
        self, store: state.StateStore
    ) -> None:
        lifecycle = ComponentLifecycle(store, AdapterRegistry([]))

        with pytest.raises(SteamZeroError) as error:
            lifecycle.status("demo-emulator")
        assert error.value.code == "E-COMPONENT-DEGRADED"

    def test_tombstone_catalog_rejects_duplicate_and_unknown_replacement(self) -> None:
        payload = executable_payload()
        tombstone = {
            "adapterId": "demo-emulator",
            "retiredAt": "2026-08-06",
            "lastSupportedVersion": "1.0.0",
            "reason": "fixture de retirada explícita",
            "deploymentPolicy": "uninstall-only",
            "dataPolicy": "preserve",
            "legacyManifest": portable_manifest("1.0.0", payload),
        }
        duplicate = load_retired_catalog({"schemaVersion": 1, "tombstones": [tombstone, tombstone]})
        with pytest.raises(SteamZeroError) as duplicate_error:
            AdapterRegistry([], retired=duplicate)
        assert duplicate_error.value.code == "E-API-SCHEMA"

        unknown = {**tombstone, "replacementAdapterId": "missing-adapter"}
        with pytest.raises(SteamZeroError) as replacement_error:
            AdapterRegistry(
                [], retired=load_retired_catalog({"schemaVersion": 1, "tombstones": [unknown]})
            )
        assert replacement_error.value.code == "E-API-SCHEMA"

    def test_portable_installed(self, store: state.StateStore, tmp_path: Path) -> None:
        payload = executable_payload()
        registry = portable_registry("1.0.0", payload)
        lifecycle = ComponentLifecycle(
            store,
            registry,
            artifacts=FakeArtifacts({"https://fixtures.invalid/demo-1.0.0.AppImage": payload}),
        )
        envelope = lifecycle.plan("demo-emulator", "install")
        result = lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        assert result["executor"] == "engine"
        status = lifecycle.status("demo-emulator")
        assert status["state"] == "installed"
        assert status["installed"] is True
        assert status["version"] == "1.0.0"

    def test_portable_degraded_preserves_version_and_origin(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        payload = executable_payload()
        registry = portable_registry("1.0.0", payload)
        lifecycle = ComponentLifecycle(
            store,
            registry,
            artifacts=FakeArtifacts({"https://fixtures.invalid/demo-1.0.0.AppImage": payload}),
        )
        envelope = lifecycle.plan("demo-emulator", "install")
        lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        root = store_paths_component_root(tmp_path)
        current = root / "demo-emulator" / "current.json"
        metadata = json.loads(current.read_text(encoding="utf-8"))
        metadata["manifestHash"] = "0" * 64
        fs.write_atomic_text(current, json.dumps(metadata))

        status = lifecycle.status("demo-emulator")
        assert status["state"] == "degraded", "drift de manifesto não pode virar 'não instalado'"
        assert status["installed"] is False
        assert status["version"] == "1.0.0", "versão do drift precisa ser preservada"
        assert status["origin"] == "appimage"
        assert status["detail"]

    def test_flatpak_missing(self, store: state.StateStore) -> None:
        lifecycle = bundled_with_fake(
            FakeFlatpak(FlatpakState(False, "org.libretro.RetroArch")), store
        )
        status = lifecycle.status("retroarch")
        assert status["state"] == "missing"
        assert status["executor"] == "flatpak"
        assert status["sourceType"] == "flatpak"
        expected = AdapterRegistry.bundled().get("retroarch").preferred_source("flatpak").version
        assert status["targetVersion"] == expected

    def test_flatpak_installed(self, store: state.StateStore) -> None:
        expected = AdapterRegistry.bundled().get("retroarch").preferred_source("flatpak").version
        fake = FakeFlatpak(FlatpakState(True, "org.libretro.RetroArch", "flathub", expected))
        lifecycle = bundled_with_fake(fake, store)
        status = lifecycle.status("retroarch")
        assert status["state"] == "installed"
        assert status["version"] == expected
        assert status["origin"] == "flatpak"

    def test_bundled_eol_source_not_installed_stays_honest(self, store: state.StateStore) -> None:
        lifecycle = eol_with_fake(FakeFlatpak(FlatpakState(False, EOL_REF)), store)
        status = lifecycle.status(EOL_ID)
        assert status["state"] == "missing"
        assert status["endOfLife"] is True
        assert status["installable"] is False
        assert "fim de vida" in status["detail"]

    def test_bundled_eol_source_installed_preserves_observed_truth(
        self, store: state.StateStore
    ) -> None:
        source = eol_registry().get(EOL_ID).preferred_source("flatpak", allow_eol=True)
        fake = FakeFlatpak(FlatpakState(True, source.ref, source.remote, source.version))
        lifecycle = eol_with_fake(fake, store)
        status = lifecycle.status(EOL_ID)
        assert status["state"] == "installed"
        assert status["version"] == source.version
        assert status["origin"] == "flatpak"
        assert status["endOfLife"] is True
        assert status["installable"] is False

    def test_flatpak_commit_drift_is_outdated_and_preserves_commit(
        self, store: state.StateStore
    ) -> None:
        fake = FakeFlatpak(FlatpakState(True, "org.libretro.RetroArch", "flathub", "b" * 64))
        lifecycle = bundled_with_fake(fake, store)
        status = lifecycle.status("retroarch")
        assert status["state"] == "outdated", (
            "drift de commit é deployment íntegro fora do pin, não artefato corrompido"
        )
        assert status["version"] == "b" * 64, "commit do drift precisa ser preservado"
        assert status["detail"], "a divergência precisa continuar nomeada"

    def test_commit_drift_stays_launchable(self, store: state.StateStore) -> None:
        """Drift de pin não pode tornar inexecutável um emulador que funciona.

        Incidente 2026-08-27: um `flatpak update` no host deixou retroarch e
        dolphin em commits mais novos que os fixados. O RetroArch 1.22.2 abria
        normalmente pela linha de comando, mas `launch` recusava com
        E-COMPONENT-DEGRADED porque o gate só aceita {installed, outdated} e o
        drift era publicado como `degraded`. O usuário ficava sem os dois
        emuladores, e a única saída oferecida era downgrade para o pin.
        """
        spawned: list[tuple[object, ...]] = []
        fake = FakeFlatpak(FlatpakState(True, "org.libretro.RetroArch", "flathub", "b" * 64))
        lifecycle = bundled_with_fake(fake, store)
        lifecycle._which = lambda name: "/usr/bin/flatpak"  # type: ignore[method-assign]
        lifecycle._spawn = lambda argv: (spawned.append(argv), 4242)[1]  # type: ignore[method-assign]

        assert lifecycle.status("retroarch")["state"] == "outdated"

        result = lifecycle.launch("retroarch")

        assert result["pid"] == 4242
        assert spawned, "o componente com drift precisa de fato ser lançado"
        assert "org.libretro.RetroArch" in spawned[0]

    def test_healthy_libretro_core_is_not_reported_as_degraded(
        self, store: state.StateStore
    ) -> None:
        """Core sadio sem launch próprio não é avaria.

        Core Libretro é carregado pelo frontend, por design. Enquanto a recusa
        reusava E-COMPONENT-DEGRADED, a tela anunciava "componente degradado /
        execute reparo do componente" para uma instalação perfeita — convidando
        o usuário a reparar o que não estava quebrado. Observado no host em
        2026-08-27 com libretro-snes9x instalado e verificado.
        """
        lifecycle = bundled_with_fake(FakeFlatpak(), store)

        with pytest.raises(SteamZeroError) as error:
            lifecycle.launch("libretro-snes9x")

        assert error.value.code == "E-COMPONENT-NO-LAUNCH"
        assert error.value.code != "E-COMPONENT-DEGRADED"
        assert "RetroArch" in str(error.value.detail)

    def test_eol_source_not_installed_is_missing_with_reason(self, store: state.StateStore) -> None:
        lifecycle = eol_with_fake(FakeFlatpak(), store)
        status = lifecycle.status(EOL_ID)
        assert status["state"] == "missing"
        assert status["endOfLife"] is True
        assert status["installable"] is False
        assert "fim de vida" in (status["detail"] or "")

    def test_no_bundled_emulator_ships_an_eol_source(self) -> None:
        """Nenhum emulador ativo pode depender de fonte descontinuada.

        É o critério de conclusão da Etapa 1 virado gate: se um manifesto voltar
        a apontar para fonte EOL, o adapter cai em ``executor=none`` e a ação
        aparece na UI como possível quando não é.
        """
        eol = [
            manifest.id
            for manifest in AdapterRegistry.bundled().list()
            if manifest.kind == "emulator" and route_for(manifest).end_of_life
        ]
        assert eol == [], f"emuladores com fonte EOL: {eol}"


class TestFailureAggregation:
    def test_status_all_isolates_failing_adapter(self, store: state.StateStore) -> None:
        fake = FakeFlatpak()
        fake.fail_status = SteamZeroError("E-COMPONENT-DEGRADED", detail="flatpak quebrado")
        registry = AdapterRegistry.bundled()
        lifecycle = ComponentLifecycle(store, registry, flatpak_factory=lambda: fake)  # type: ignore[arg-type]
        rows = lifecycle.status_all()
        by_id = {row["id"]: row for row in rows}
        assert len(rows) == len(registry.list())
        failed = by_id["retroarch"]
        assert failed["state"] == "unavailable"
        assert "flatpak quebrado" in (failed["detail"] or "")
        assert by_id["eden"]["state"] == "missing", "falha de um adapter não derruba os demais"

    def test_status_never_raises_for_adapter_failure(self, store: state.StateStore) -> None:
        fake = FakeFlatpak()
        fake.fail_status = RuntimeError("boom")
        lifecycle = bundled_with_fake(fake, store)
        status = lifecycle.status("retroarch")
        assert status["state"] == "unavailable"
        assert "boom" in (status["detail"] or "")


class TestMetadataOnlyPlanning:
    """Planejar congela intenção e metadados; aquisição começa só no apply."""

    @pytest.mark.parametrize("source_type", ["appimage", "native"])
    def test_portable_plan_never_fetches_remote_payload(
        self, store: state.StateStore, source_type: str
    ) -> None:
        payload = executable_payload()
        artifacts = FakeArtifacts({})
        registry = AdapterRegistry(
            [load_manifest(portable_manifest("1.0.0", payload, source_type=source_type))]
        )
        lifecycle = ComponentLifecycle(store, registry, artifacts=artifacts)

        plan = lifecycle.plan("demo-emulator", "install")

        assert plan.status == "pending"
        assert plan.executor == "engine"
        assert artifacts.requests == []

    def test_flatpak_plan_never_resolves_remote_commit(self, store: state.StateStore) -> None:
        flatpak = FakeFlatpak()
        lifecycle = bundled_with_fake(flatpak, store)

        plan = lifecycle.plan("retroarch", "install")

        assert plan.status == "pending"
        assert not [call for call in flatpak.calls if call[0] == "resolve"]

    def test_apply_refuses_flatpak_installed_externally_after_plan(
        self, store: state.StateStore
    ) -> None:
        fake = FakeFlatpak()
        lifecycle = bundled_with_fake(fake, store)
        planned = lifecycle.plan("retroarch")
        fake.current = FlatpakState(True, "org.libretro.RetroArch", "flathub", "f" * 64)
        with pytest.raises(SteamZeroError, match="origem externa"):
            lifecycle.apply(planned.plan_id, planned.confirm_token)
        assert not any(call[0] in {"install", "deploy", "uninstall"} for call in fake.calls)
        assert store.get_component("retroarch") is None

    @pytest.mark.parametrize("updating", [False, True])
    def test_flatpak_failed_smoke_preserves_external_deployment(
        self, store: state.StateStore, monkeypatch: pytest.MonkeyPatch, updating: bool
    ) -> None:
        adapter = "minecraft-java"
        ref = "org.prismlauncher.PrismLauncher"
        previous = FlatpakState(True, ref, "flathub", "b" * 64) if updating else None
        external = FlatpakState(True, ref, "flathub", "c" * 64)
        fake = FakeFlatpak(previous)
        executor = bundled_with_fake(fake, store)._flatpak()
        plan = executor.plan_install(adapter)
        assert plan.action == ("update" if updating else "install")

        def failed_smoke(*_args: object) -> None:
            fake.current = external
            fake.calls.clear()
            raise RuntimeError("opening failed")

        monkeypatch.setattr(fake, "smoke", failed_smoke)
        with pytest.raises(SteamZeroError) as error:
            executor.apply(plan.plan_id, plan.confirm_token)
        assert error.value.code == "E-TX-STALE-PLAN"
        assert fake.current == external
        assert all(call[0] == "status" for call in fake.calls)
        assert not executor.deployment_pending(adapter)
        assert executor.recover_plan(plan.plan_id) == "aborted"
        assert executor.recover() == []

    def test_flatpak_commit_crash_rolls_outer_plan_and_job_fact_forward(
        self,
        store: state.StateStore,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        flatpak = FakeFlatpak()
        lifecycle = bundled_with_fake(flatpak, store)
        envelope = lifecycle.plan("retroarch", "install")
        save_plan = FlatpakExecutor._save_plan

        def lose_power_before_plan(self: FlatpakExecutor, candidate: FlatpakPlan) -> None:
            if candidate.status == "applied":
                raise SimulatedKill()
            save_plan(self, candidate)

        monkeypatch.setattr(FlatpakExecutor, "_save_plan", lose_power_before_plan)
        with pytest.raises(SimulatedKill):
            lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        monkeypatch.setattr(FlatpakExecutor, "_save_plan", save_plan)

        outer_before = json.loads(paths.plan_path(envelope.plan_id).read_text(encoding="utf-8"))
        delegated_id = outer_before["delegated"]["flatpakPlanId"]
        assert outer_before["status"] == "pending"
        assert (
            json.loads(paths.plan_path(delegated_id).read_text(encoding="utf-8"))["status"]
            == "pending"
        )

        recovered = lifecycle.recover()

        assert any(item.get("planId") == envelope.plan_id for item in recovered)
        assert lifecycle._apply_status(envelope.plan_id) == "applied"
        assert (
            json.loads(paths.plan_path(delegated_id).read_text(encoding="utf-8"))["status"]
            == "applied"
        )

    def test_libretro_plan_never_downloads_archive(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        artifacts = FakeArtifacts({})
        lifecycle = ComponentLifecycle(
            store,
            AdapterRegistry.bundled(),
            artifacts=artifacts,
            libretro_core_root=tmp_path / "cores",
        )

        plan = lifecycle.plan("libretro-genesis-plus-gx", "install")

        assert plan.status == "pending"
        assert plan.executor == "libretro"
        assert artifacts.requests == []

    def test_all_bundled_components_plan_below_two_seconds_without_remote_io(
        self, store: state.StateStore
    ) -> None:
        registry = AdapterRegistry.bundled()
        manifests = registry.list()
        # O catálogo passa de 36 a 38 com Minecraft Java e Bedrock, a 39 com o
        # núcleo TGB Dual e a 40 com o mGBA (GBA em grupo).
        assert len(manifests) == 40
        assert {"minecraft-java", "minecraft-bedrock"} <= {manifest.id for manifest in manifests}
        artifacts = FakeArtifacts({})
        flatpak = FakeFlatpak()
        lifecycle = ComponentLifecycle(
            store,
            registry,
            artifacts=artifacts,
            flatpak_factory=lambda: flatpak,  # type: ignore[arg-type]
        )

        durations: dict[str, float] = {}
        for manifest in manifests:
            started = time.monotonic()
            plan = lifecycle.plan(manifest.id, "install")
            durations[manifest.id] = time.monotonic() - started
            assert plan.status == "pending"

        assert max(durations.values()) < 2.0, durations
        assert artifacts.requests == []
        assert all(call[0] == "status" for call in flatpak.calls)

    def test_apply_validation_is_read_only_and_rejects_wrong_token(
        self, store: state.StateStore
    ) -> None:
        flatpak = FakeFlatpak()
        lifecycle = bundled_with_fake(flatpak, store)
        plan = lifecycle.plan("retroarch", "install")

        metadata = lifecycle.validate_apply(plan.plan_id, plan.confirm_token)

        assert metadata["adapterId"] == "retroarch"
        assert metadata["action"] == "install"
        assert metadata["executor"] == "flatpak"
        assert metadata["artifactSource"] == "flatpak"
        assert metadata["artifact"]
        assert metadata["sourceRevision"]
        assert metadata["targetVersion"] == metadata["sourceRevision"]
        assert "artifactDigest" not in metadata
        assert flatpak.calls == [("status", "org.libretro.RetroArch")] * 2
        with pytest.raises(SteamZeroError) as error:
            lifecycle.validate_apply(plan.plan_id, "token-incorreto")
        assert error.value.code == "E-TX-CONFIRM-REQUIRED"

    def test_expired_confirmation_aborts_plan_without_effect(self, store: state.StateStore) -> None:
        from dataclasses import replace as dataclass_replace

        payload = executable_payload()
        lifecycle = ComponentLifecycle(
            store,
            portable_registry("1.0.0", payload),
            artifacts=FakeArtifacts({}),
        )
        plan = lifecycle.plan("demo-emulator", "install")
        lifecycle._save_plan(dataclass_replace(plan, expires_at="2020-01-01T00:00:00+00:00"))

        with pytest.raises(SteamZeroError) as error:
            lifecycle.validate_apply(plan.plan_id, plan.confirm_token)

        assert error.value.code == "E-TX-CONFIRM-REQUIRED"
        saved = json.loads(paths.plan_path(plan.plan_id).read_text(encoding="utf-8"))
        assert saved["status"] == "aborted"
        assert lifecycle.status("demo-emulator")["state"] == "missing"

    def test_recovery_aborts_expired_outer_plan_without_delegated_effect(
        self, store: state.StateStore
    ) -> None:
        lifecycle = bundled_with_fake(FakeFlatpak(), store)
        plan = lifecycle.plan("azahar", "install")
        raw = json.loads(paths.plan_path(plan.plan_id).read_text(encoding="utf-8"))
        raw["expiresAt"] = "2000-01-01T00:00:00+00:00"
        fs.write_atomic_text(paths.plan_path(plan.plan_id), json.dumps(raw, sort_keys=True))

        recovered = lifecycle.recover()

        assert any(
            item.get("planId") == plan.plan_id
            and item.get("executor") == "component-plan"
            and item.get("state") == "aborted"
            for item in recovered
        )
        assert lifecycle._apply_status(plan.plan_id) == "aborted"

    def test_recovery_preserves_fresh_outer_plan_without_effect(
        self, store: state.StateStore
    ) -> None:
        lifecycle = bundled_with_fake(FakeFlatpak(), store)
        plan = lifecycle.plan("azahar", "install")

        assert lifecycle.recover() == []
        assert lifecycle._apply_status(plan.plan_id) == "pending"


class TestPlanSurvivesProcess:
    """Envelope persistido: plan e apply em instâncias/processos diferentes."""

    def _install(self, store: state.StateStore, payload: bytes, version: str = "1.0.0"):
        url = f"https://fixtures.invalid/demo-{version}.AppImage"
        registry = portable_registry(version, payload)
        first = ComponentLifecycle(store, registry, artifacts=FakeArtifacts({url: payload}))
        envelope = first.plan("demo-emulator", "install")
        return first, envelope

    def test_engine_plan_applies_from_a_new_instance(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        payload = executable_payload()
        _first, envelope = self._install(store, payload)
        assert envelope.executor == "engine"
        assert envelope.schema_version == 3
        assert envelope.delegated == {}

        second = ComponentLifecycle(
            store,
            portable_registry("1.0.0", payload),
            artifacts=FakeArtifacts({"https://fixtures.invalid/demo-1.0.0.AppImage": payload}),
        )
        result = second.apply(envelope.plan_id, envelope.confirm_token)
        assert result["status"] == "ok"
        assert second.status("demo-emulator")["state"] == "installed"

    def test_validated_worker_reloads_confirmation_from_protected_plan(
        self, store: state.StateStore
    ) -> None:
        payload = executable_payload()
        _first, envelope = self._install(store, payload)
        worker = ComponentLifecycle(
            store,
            portable_registry("1.0.0", payload),
            artifacts=FakeArtifacts({"https://fixtures.invalid/demo-1.0.0.AppImage": payload}),
        )

        result = worker._apply_validated(envelope.plan_id)

        assert result["status"] == "ok"
        assert worker.status("demo-emulator")["state"] == "installed"

    def test_flatpak_plan_applies_from_a_new_instance(self, store: state.StateStore) -> None:
        """Contrato v3: planejar é metadata-only; o delegado nasce no apply.

        A versão anterior deste teste exigia ``delegated["flatpakPlanId"]`` já em
        ``plan()``, que é o contrato v2. No v3 ``plan()`` congela apenas intenção
        e metadados confiáveis do manifesto, e ``delegated`` num envelope pendente
        significa outra coisa: tentativa interrompida esperando recovery.

        O ``planId`` externo continua sendo a identidade observável da operação —
        é por ele que UI e CLI seguem o job. Se o apply publicasse a operação sob
        o id do plano Flatpak delegado, o acompanhamento ficaria órfão.
        """
        fake = FakeFlatpak()
        first = bundled_with_fake(fake, store)
        envelope = first.plan("retroarch", "install")
        assert envelope.executor == "flatpak"
        assert envelope.schema_version == 3
        assert envelope.delegated == {}, "v3 não delega nada antes da confirmação"

        # Metadata-only vale também no que foi PERSISTIDO, não só no objeto.
        persisted = json.loads(paths.plan_path(envelope.plan_id).read_text(encoding="utf-8"))
        assert persisted["schemaVersion"] == 3
        assert persisted["delegated"] == {}
        assert persisted["status"] == "pending"

        # Só a sondagem local para impedir uma segunda instalação.
        assert fake.calls == [("status", "org.libretro.RetroArch")]

        second = bundled_with_fake(fake, store)
        result = second.apply(envelope.plan_id, envelope.confirm_token)
        assert result["status"] == "ok"
        assert result["executor"] == "flatpak"
        assert result["planVersion"] == 3
        assert result["operationId"] == envelope.plan_id

        # O plano Flatpak delegado só existe depois da confirmação, e é outro id.
        applied = json.loads(paths.plan_path(envelope.plan_id).read_text(encoding="utf-8"))
        delegated_id = applied["delegated"]["flatpakPlanId"]
        assert delegated_id
        assert delegated_id != envelope.plan_id

        assert store.get_operation(envelope.plan_id)["state"] == "committed"  # type: ignore[index]
        events, _more = store.events_page(
            after_seq=0,
            limit=10,
            kinds=["operation.state"],
            entities=[f"operation:{envelope.plan_id}"],
        )
        assert [json.loads(event["payload_json"]) for event in events] == [
            {"state": "applying"},
            {"state": "committed"},
        ]
        assert second.status("retroarch")["state"] == "installed"

    def test_repeated_confirmation_yields_one_operation(self, store: state.StateStore) -> None:
        """Uma requisição, uma operação: reconfirmar o mesmo envelope não repete efeito."""
        fake = FakeFlatpak()
        lifecycle = bundled_with_fake(fake, store)
        envelope = lifecycle.plan("retroarch", "install")

        first = lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        assert first["operationId"] == envelope.plan_id
        installs_after_first = [call for call in fake.calls if call[0] in {"install", "deploy"}]

        with pytest.raises(SteamZeroError) as raised:
            lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        assert raised.value.code in {"E-TX-STALE-PLAN", "E-API-SCHEMA", "E-STATE-INTEGRITY"}

        # Nem efeito repetido no executor, nem segunda operação publicada.
        assert [call for call in fake.calls if call[0] in {"install", "deploy"}] == (
            installs_after_first
        )
        events, _more = store.events_page(
            after_seq=0,
            limit=20,
            kinds=["operation.state"],
            entities=[f"operation:{envelope.plan_id}"],
        )
        assert [json.loads(event["payload_json"]) for event in events] == [
            {"state": "applying"},
            {"state": "committed"},
        ]

    def test_confirmed_job_publishes_the_operation_under_the_external_plan_id(
        self, store: state.StateStore
    ) -> None:
        """Cadeia plano -> job -> operação fecha pelo mesmo id.

        Este é o caminho que o usuário percorre: a UI confirma um envelope e
        acompanha o job. O job guarda ``params["planId"]`` e adota como
        ``operationId`` o que o lifecycle devolve. Se o apply publicasse a
        operação sob o id do plano Flatpak delegado, o job apontaria para uma
        operação que a UI não sabe procurar.
        """
        from steamzero.adapters.component_jobs import ComponentJobService
        from steamzero.jobs.manager import JobManager

        fake = FakeFlatpak()
        envelope = bundled_with_fake(fake, store).plan("retroarch", "install")
        service = ComponentJobService(
            lifecycle_factory=lambda opened: ComponentLifecycle(
                opened,
                AdapterRegistry.bundled(),
                flatpak_factory=lambda: fake,  # type: ignore[arg-type]
            )
        )

        started = service.start(envelope.plan_id, envelope.confirm_token)
        deadline = time.monotonic() + 15
        observed: dict[str, object] | None = None
        while time.monotonic() < deadline:
            observed = service.get(str(started["jobId"]))
            assert observed is not None
            if observed["rawState"] in {"completed", "cancelled", "rolled-back", "rollback-failed"}:
                break
            time.sleep(0.01)
        assert observed is not None
        assert observed["rawState"] == "completed", observed
        assert observed["result"]["operationId"] == envelope.plan_id  # type: ignore[index]

        persisted = JobManager(store).get(str(started["jobId"]))
        assert persisted is not None
        assert persisted.params["planId"] == envelope.plan_id
        assert persisted.operation_id == envelope.plan_id
        assert store.get_operation(envelope.plan_id)["state"] == "committed"  # type: ignore[index]

    def test_legacy_flatpak_v1_plan_still_applies(self, store: state.StateStore) -> None:
        fake = FakeFlatpak()
        lifecycle = bundled_with_fake(fake, store)
        v1 = lifecycle._flatpak().plan_install("retroarch")  # type: ignore[attr-defined]
        result = lifecycle.apply(v1.plan_id, v1.confirm_token)
        assert result["status"] == "ok"
        assert result["planVersion"] == 1

    def test_legacy_component_v2_plan_still_applies(self, store: state.StateStore) -> None:
        payload = executable_payload()
        url = "https://fixtures.invalid/demo-1.0.0.AppImage"
        lifecycle = ComponentLifecycle(
            store,
            portable_registry("1.0.0", payload),
            artifacts=FakeArtifacts({url: payload}),
        )
        envelope = lifecycle.plan("demo-emulator", "install")
        prepared = lifecycle._engine().plan_install("demo-emulator")  # type: ignore[attr-defined]
        plan_path = paths.plan_path(envelope.plan_id)
        raw = json.loads(plan_path.read_text(encoding="utf-8"))
        raw["schemaVersion"] = 2
        raw["confirmToken"] = prepared.plan.confirm_token
        raw["delegated"] = {"transactionPlanId": prepared.plan.plan_id}
        plan_path.write_text(json.dumps(raw), encoding="utf-8")

        result = lifecycle.apply(envelope.plan_id, prepared.plan.confirm_token)

        assert result["status"] == "ok"
        assert result["planVersion"] == 2

    def test_manifest_change_yields_stale_plan(self, store: state.StateStore) -> None:
        payload = executable_payload()
        _first, envelope = self._install(store, payload)
        updated = portable_registry("2.0.0", executable_payload("#!/bin/sh\necho v2\n"))
        second = ComponentLifecycle(
            store,
            updated,
            artifacts=FakeArtifacts(
                {
                    "https://fixtures.invalid/demo-2.0.0.AppImage": executable_payload(
                        "#!/bin/sh\necho v2\n"
                    )
                }
            ),
        )
        with pytest.raises(SteamZeroError) as error:
            second.apply(envelope.plan_id, envelope.confirm_token)
        assert error.value.code == "E-TX-STALE-PLAN"
        assert second.status("demo-emulator")["state"] == "missing", (
            "plano stale não pode ter efeito"
        )
        saved = json.loads(paths.plan_path(envelope.plan_id).read_text(encoding="utf-8"))
        assert saved["status"] == "aborted"

    def test_corrupt_v2_plan_is_rejected_before_deserialization(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        plan_id = "01J000000000000000000000CC"
        plan_path = paths.plan_path(plan_id)
        plan_path.parent.mkdir(parents=True, exist_ok=True)
        plan_path.write_text(
            json.dumps({"schemaVersion": 2, "planId": plan_id, "executor": "engine"}),
            encoding="utf-8",
        )
        lifecycle = bundled_with_fake(FakeFlatpak(), store)
        with pytest.raises(SteamZeroError) as error:
            lifecycle.apply(plan_id, "confirm")
        assert error.value.code == "E-STATE-INTEGRITY"

    def test_corrupt_v2_plan_without_schema_version_is_stale(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        plan_id = "01J000000000000000000000CD"
        plan_path = paths.plan_path(plan_id)
        plan_path.parent.mkdir(parents=True, exist_ok=True)
        plan_path.write_text(json.dumps({"planId": plan_id}), encoding="utf-8")
        lifecycle = bundled_with_fake(FakeFlatpak(), store)
        with pytest.raises(SteamZeroError) as error:
            lifecycle.apply(plan_id, "confirm")
        assert error.value.code == "E-TX-STALE-PLAN"

    def test_wrong_confirm_token_is_rejected(self, store: state.StateStore) -> None:
        payload = executable_payload()
        _first, envelope = self._install(store, payload)
        second = ComponentLifecycle(
            store, portable_registry("1.0.0", payload), artifacts=FakeArtifacts({})
        )
        with pytest.raises(SteamZeroError) as error:
            second.apply(envelope.plan_id, "token-errado")
        assert error.value.code == "E-TX-CONFIRM-REQUIRED"

    def test_corrupt_v2_plan_with_wrong_delegated_key_is_rejected(
        self, store: state.StateStore
    ) -> None:
        fake = FakeFlatpak()
        lifecycle = bundled_with_fake(fake, store)
        envelope = lifecycle.plan("retroarch", "install")
        plan_path = paths.plan_path(envelope.plan_id)
        raw = json.loads(plan_path.read_text(encoding="utf-8"))
        raw["delegated"] = {"wrongKey": "x"}
        plan_path.write_text(json.dumps(raw), encoding="utf-8")
        with pytest.raises(SteamZeroError) as error:
            lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        assert error.value.code == "E-STATE-INTEGRITY"

    def test_corrupt_v2_plan_with_non_object_root_is_rejected(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        fake = FakeFlatpak()
        lifecycle = bundled_with_fake(fake, store)
        envelope = lifecycle.plan("retroarch", "install")
        plan_path = paths.plan_path(envelope.plan_id)
        plan_path.write_text("[1, 2, 3]", encoding="utf-8")
        with pytest.raises(SteamZeroError) as error:
            lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        assert error.value.code == "E-STATE-INTEGRITY"

    def test_v2_plan_rejects_executor_delegated_mismatch(self, store: state.StateStore) -> None:
        payload = executable_payload()
        _first, envelope = self._install(store, payload)
        plan_path = paths.plan_path(envelope.plan_id)
        raw = json.loads(plan_path.read_text(encoding="utf-8"))
        raw["delegated"] = {"flatpakPlanId": "01J000000000000000000000CC"}
        plan_path.write_text(json.dumps(raw), encoding="utf-8")
        with pytest.raises(SteamZeroError) as error:
            _first.apply(envelope.plan_id, envelope.confirm_token)
        assert error.value.code == "E-STATE-INTEGRITY"

    def test_v2_plan_rejects_flatpak_delegated_mismatch(self, store: state.StateStore) -> None:
        fake = FakeFlatpak()
        lifecycle = bundled_with_fake(fake, store)
        envelope = lifecycle.plan("retroarch", "install")
        plan_path = paths.plan_path(envelope.plan_id)
        raw = json.loads(plan_path.read_text(encoding="utf-8"))
        raw["delegated"] = {"transactionPlanId": "01J000000000000000000000CC"}
        plan_path.write_text(json.dumps(raw), encoding="utf-8")
        with pytest.raises(SteamZeroError) as error:
            lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        assert error.value.code == "E-STATE-INTEGRITY"

    def test_v2_plan_rejects_non_ulid_delegated_id(self, store: state.StateStore) -> None:
        fake = FakeFlatpak()
        lifecycle = bundled_with_fake(fake, store)
        envelope = lifecycle.plan("retroarch", "install")
        plan_path = paths.plan_path(envelope.plan_id)
        raw = json.loads(plan_path.read_text(encoding="utf-8"))
        raw["delegated"] = {"flatpakPlanId": "nao-ulid"}
        plan_path.write_text(json.dumps(raw), encoding="utf-8")
        with pytest.raises(SteamZeroError) as error:
            lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        assert error.value.code == "E-STATE-INTEGRITY"

    def test_v2_plan_rejects_non_ascii_confirm_token(self, store: state.StateStore) -> None:
        fake = FakeFlatpak()
        lifecycle = bundled_with_fake(fake, store)
        envelope = lifecycle.plan("retroarch", "install")
        with pytest.raises(SteamZeroError) as error:
            lifecycle.apply(envelope.plan_id, "token-ç")
        assert error.value.code == "E-STATE-INTEGRITY"

    def test_v2_plan_rejects_expiry_without_timezone(self, store: state.StateStore) -> None:
        fake = FakeFlatpak()
        lifecycle = bundled_with_fake(fake, store)
        envelope = lifecycle.plan("retroarch", "install")
        plan_path = paths.plan_path(envelope.plan_id)
        raw = json.loads(plan_path.read_text(encoding="utf-8"))
        raw["expiresAt"] = "2026-08-01T00:00:00"
        plan_path.write_text(json.dumps(raw), encoding="utf-8")
        with pytest.raises(SteamZeroError) as error:
            lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        assert error.value.code == "E-STATE-INTEGRITY"


class TestLaunchRouting:
    """launch roteia pela família da fonte, inclusive EOL instalado."""

    def test_flatpak_eol_installed_launches_through_flatpak(self, store: state.StateStore) -> None:
        source = eol_registry().get(EOL_ID).preferred_source("flatpak", allow_eol=True)
        fake = FakeFlatpak(FlatpakState(True, source.ref, source.remote, source.version))
        spawned: list[tuple[object, ...]] = []
        lifecycle = ComponentLifecycle(
            store,
            eol_registry(),
            flatpak_factory=lambda: fake,  # type: ignore[arg-type]
            which=lambda _name: "/usr/bin/flatpak",
            spawn=lambda argv: spawned.append(tuple(argv)) or 0,  # type: ignore[return-value]
        )
        result = lifecycle.launch(EOL_ID)
        assert result["status"] == "started"
        assert spawned == [("/usr/bin/flatpak", "run", "--user", source.ref)]

    def test_retroarch_launch_injects_the_managed_appendconfig(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        """A ponte entre o perfil gravado e o emulador que vai le-lo.

        O RetroArch procura perfis de controle em `/app/share/libretro/
        autoconfig`, interno ao sandbox Flatpak e inalcancavel do host.
        `--appendconfig` aponta o emulador para a arvore gerenciada do SteamZero
        sem tocar no `retroarch.cfg` do usuario.
        """
        managed = input_devices.ManagedRetroArchConfig(root=tmp_path / "gerenciado")
        managed.overlay_path.parent.mkdir(parents=True)
        managed.overlay_path.write_text(managed.overlay_content(), encoding="utf-8")
        spawned: list[tuple[object, ...]] = []
        lifecycle = _retroarch_lifecycle(store, spawned, managed)

        lifecycle.launch("retroarch")

        assert spawned[0][-2:] == ("--appendconfig", str(managed.overlay_path))

    def test_retroarch_launch_is_unchanged_while_no_profile_was_applied(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        """Sem overlay, o lancamento continua exatamente como era.

        Injetar `--appendconfig` apontando para arquivo inexistente faria o
        RetroArch reclamar de config ausente sem que o usuario tivesse pedido
        nada.
        """
        managed = input_devices.ManagedRetroArchConfig(root=tmp_path / "vazio")
        spawned: list[tuple[object, ...]] = []
        lifecycle = _retroarch_lifecycle(store, spawned, managed)

        lifecycle.launch("retroarch")

        assert "--appendconfig" not in spawned[0]

    def test_stop_flatpak_eol_is_not_supported(self, store: state.StateStore) -> None:
        source = eol_registry().get(EOL_ID).preferred_source("flatpak", allow_eol=True)
        fake = FakeFlatpak(FlatpakState(True, source.ref, source.remote, source.version))
        lifecycle = eol_with_fake(fake, store)
        result = lifecycle.stop(EOL_ID)
        assert result["status"] == "not-supported"
        assert "Flatpak" in result["detail"]

    def test_stop_requires_component_plan_and_confirmation(self, store: state.StateStore) -> None:
        payload = executable_payload()
        url = "https://fixtures.invalid/demo-1.0.0.AppImage"
        lifecycle = ComponentLifecycle(
            store, portable_registry("1.0.0", payload), artifacts=FakeArtifacts({url: payload})
        )
        install = lifecycle.plan("demo-emulator", "install")
        lifecycle.apply(install.plan_id, install.confirm_token)

        planned = lifecycle.plan("demo-emulator", "stop")
        assert planned.action == "stop"
        assert planned.rollback_guarantee == "G-NONE"
        with pytest.raises(SteamZeroError) as error:
            lifecycle.apply(planned.plan_id, "token-incorreto")
        assert error.value.code == "E-TX-CONFIRM-REQUIRED"

        stopped = lifecycle.apply(planned.plan_id, planned.confirm_token)
        assert stopped["status"] == "not-running"
        assert stopped["executor"] == "engine"

    def test_stop_plan_refuses_flatpak_ownership(self, store: state.StateStore) -> None:
        lifecycle = bundled_with_fake(FakeFlatpak(), store)

        with pytest.raises(SteamZeroError) as error:
            lifecycle.plan("retroarch", "stop")
        assert error.value.code == "E-COMPONENT-DEGRADED"

    def test_recovery_inspection_is_empty_and_read_only(self, store: state.StateStore) -> None:
        lifecycle = bundled_with_fake(FakeFlatpak(), store)

        assert lifecycle.recovery_inspect() == []

    def test_recovery_requires_a_confirmed_current_plan(self, store: state.StateStore) -> None:
        lifecycle = bundled_with_fake(FakeFlatpak(), store)
        plan = lifecycle.plan_recovery()

        with pytest.raises(SteamZeroError) as error:
            lifecycle.apply_recovery(plan["planId"], "token-incorreto")
        assert error.value.code == "E-TX-CONFIRM-REQUIRED"

        result = lifecycle.apply_recovery(plan["planId"], plan["confirmToken"])
        assert result["status"] == "ok"
        assert result["operations"] == []

    def test_recovery_refuses_plan_when_pending_operations_change(
        self, store: state.StateStore
    ) -> None:
        lifecycle = bundled_with_fake(FakeFlatpak(), store)
        plan = lifecycle.plan_recovery()
        operation_path = paths.component_operations_dir() / "pending.json"
        operation_path.parent.mkdir(parents=True, exist_ok=True)
        operation_path.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "operationId": "pending-operation",
                    "adapterId": "retroarch",
                    "state": "recovery-required",
                }
            ),
            encoding="utf-8",
        )

        with pytest.raises(SteamZeroError) as error:
            lifecycle.apply_recovery(plan["planId"], plan["confirmToken"])
        assert error.value.code == "E-TX-STALE-PLAN"


class TestRollbackRouting:
    def test_flatpak_rollback_uses_operation_file(self, store: state.StateStore) -> None:
        fake = FakeFlatpak()
        lifecycle = bundled_with_fake(fake, store)
        envelope = lifecycle.plan("retroarch", "install")
        applied = lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        assert lifecycle._operation_adapter_id(str(applied["operationId"])) == "retroarch"
        rolled = lifecycle.rollback(str(applied["operationId"]))
        assert rolled["executor"] == "flatpak"
        assert rolled["status"] == "rolled-back"

    def test_engine_rollback_uses_transaction(self, store: state.StateStore) -> None:
        payload = executable_payload()
        url = "https://fixtures.invalid/demo-1.0.0.AppImage"
        lifecycle = ComponentLifecycle(
            store, portable_registry("1.0.0", payload), artifacts=FakeArtifacts({url: payload})
        )
        envelope = lifecycle.plan("demo-emulator", "install")
        applied = lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        assert lifecycle._operation_adapter_id(str(applied["operationId"])) == "demo-emulator"
        rolled = lifecycle.rollback(str(applied["operationId"]))
        assert rolled["executor"] == "engine"
        assert rolled["status"] == "rolled-back"
        assert rolled["adapterId"] == "demo-emulator"
        assert lifecycle.status("demo-emulator")["state"] == "missing"


def store_paths_component_root(tmp_path: Path) -> Path:
    from steamzero.core import paths

    return paths.data_home() / "components"


class TestVerifyAndRepair:
    """Etapa 1: verify é leitura; repair só existe para o que já reprovou."""

    def _installed(self, store: state.StateStore, tmp_path: Path) -> ComponentLifecycle:
        payload = executable_payload()
        registry = portable_registry("1.0.0", payload)
        lifecycle = ComponentLifecycle(
            store,
            registry,
            artifacts=FakeArtifacts({"https://fixtures.invalid/demo-1.0.0.AppImage": payload}),
        )
        envelope = lifecycle.plan("demo-emulator", "install")
        lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        return lifecycle

    def test_verify_is_read_only_and_confirms_intact_deployment(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        lifecycle = self._installed(store, tmp_path)
        before = lifecycle.status("demo-emulator")
        report = lifecycle.verify("demo-emulator")
        assert report["verified"] is True
        assert report["repairable"] is False
        assert report["state"] == "installed"
        # Verificar não pode mudar nada.
        assert lifecycle.status("demo-emulator") == before

    def test_verify_refuses_to_call_a_drifted_payload_intact(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        lifecycle = self._installed(store, tmp_path)
        root = store_paths_component_root(tmp_path)
        payload = root / "demo-emulator" / "releases" / "1.0.0" / "payload"
        payload.write_bytes(b"corrompido")

        report = lifecycle.verify("demo-emulator")
        assert report["verified"] is False
        assert report["state"] == "degraded"
        assert report["repairable"] is True
        assert report["detail"]

    def test_repair_is_refused_on_an_intact_component(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        """Botão que rebaixa artefato íntegro e não conserta nada não existe."""
        lifecycle = self._installed(store, tmp_path)
        with pytest.raises(SteamZeroError) as error:
            lifecycle.plan("demo-emulator", "repair")
        assert error.value.code == "E-API-SCHEMA"
        assert "installed" in (error.value.detail or "")

    def test_repair_restores_a_drifted_payload_and_marks_repairing(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        lifecycle = self._installed(store, tmp_path)
        root = store_paths_component_root(tmp_path)
        payload = root / "demo-emulator" / "releases" / "1.0.0" / "payload"
        payload.write_bytes(b"corrompido")
        assert lifecycle.status("demo-emulator")["state"] == "degraded"

        envelope = lifecycle.plan("demo-emulator", "repair")
        assert envelope.action == "repair"

        # `repairing` precisa estar persistido ANTES do efeito: uma interrupção
        # no meio tem de ser distinguível de corrupção nova.
        marked: list[str] = []
        original = store.save_component

        def spy(component: dict[str, object]) -> None:
            marked.append(str(component["state"]))
            original(component)

        store.save_component = spy  # type: ignore[method-assign]
        try:
            lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        finally:
            store.save_component = original  # type: ignore[method-assign]

        assert "repairing" in marked, "reparo precisa declarar-se em curso antes de mutar"
        assert lifecycle.status("demo-emulator")["state"] == "installed"


class TestExecutablePayloadInvariant:
    """Payload engine commitado precisa ser executável; checksum certo não basta.

    Incidente físico 2026-08-17: o deployment do Citron no host terminou com
    payload ``0o600`` (replay de recovery re-copia o artefato sem o smoke que
    aplicaria o bit de execução). ``verify`` reportava ``verified=true`` e o
    ``launch`` morria com ``PermissionError`` cru — falso verde na verificação,
    erro indizível no uso.
    """

    URL = "https://fixtures.invalid/demo-1.0.0.AppImage"

    @staticmethod
    def _payload_path() -> Path:
        return paths.data_home() / "components" / "demo-emulator" / "releases" / "1.0.0" / "payload"

    def _installed(self, store: state.StateStore) -> ComponentLifecycle:
        payload = executable_payload()
        lifecycle = ComponentLifecycle(
            store,
            portable_registry("1.0.0", payload),
            artifacts=FakeArtifacts({self.URL: payload}),
        )
        envelope = lifecycle.plan("demo-emulator", "install")
        lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        return lifecycle

    def test_non_executable_payload_is_degraded_and_repairable(
        self, store: state.StateStore
    ) -> None:
        lifecycle = self._installed(store)
        payload = self._payload_path()
        payload.chmod(0o600)

        status = lifecycle.status("demo-emulator")
        assert status["state"] == "degraded"
        assert "execução" in str(status["detail"])
        assert status["version"] == "1.0.0"

        verified = lifecycle.verify("demo-emulator")
        assert verified["verified"] is False
        assert verified["repairable"] is True

    def test_launch_refuses_non_executable_payload_with_structured_error(
        self, store: state.StateStore
    ) -> None:
        lifecycle = self._installed(store)
        self._payload_path().chmod(0o600)

        with pytest.raises(SteamZeroError) as error:
            lifecycle.launch("demo-emulator")
        assert error.value.code == "E-COMPONENT-DEGRADED"
        assert "execução" in str(error.value.detail)

    def test_repair_restores_executable_payload(self, store: state.StateStore) -> None:
        lifecycle = self._installed(store)
        payload = self._payload_path()
        payload.chmod(0o600)
        assert lifecycle.status("demo-emulator")["state"] == "degraded"

        envelope = lifecycle.plan("demo-emulator", "repair")
        assert envelope.action == "repair"
        lifecycle.apply(envelope.plan_id, envelope.confirm_token)

        assert lifecycle.status("demo-emulator")["state"] == "installed"
        assert payload.stat().st_mode & 0o111, "payload reparado precisa ser executável"


class TestRepairTransactionality:
    """Commit 1: `repairing` durável, reversível e recuperável após crash.

    O marcador repairing nasce com um arquivo de operação (schemaVersion 2) em
    applying ANTES do efeito; falha de persistência aborta; interrupção em
    qualquer etapa é reconciliada pelo estado observado; reaplicar o mesmo
    plano reusa a operação existente (idempotência).
    """

    URL = "https://fixtures.invalid/demo-1.0.0.AppImage"

    @staticmethod
    def _payload_path(tmp_path: Path) -> Path:
        root = store_paths_component_root(tmp_path)
        return root / "demo-emulator" / "releases" / "1.0.0" / "payload"

    def _corrupted(self, store: state.StateStore, tmp_path: Path) -> ComponentLifecycle:
        payload = executable_payload()
        lifecycle = ComponentLifecycle(
            store,
            portable_registry("1.0.0", payload),
            artifacts=FakeArtifacts({self.URL: payload}),
        )
        envelope = lifecycle.plan("demo-emulator", "install")
        lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        self._payload_path(tmp_path).write_bytes(b"corrompido")
        assert lifecycle.status("demo-emulator")["state"] == "degraded"
        return lifecycle

    def _repair_plan(self, lifecycle: ComponentLifecycle):
        envelope = lifecycle.plan("demo-emulator", "repair")
        assert envelope.action == "repair"
        return envelope

    def _crash_at(self, stage: str) -> None:
        def hook(current: str) -> None:
            if current == stage:
                raise SimulatedKill(current)

        set_crash_hook(hook)

    def test_persistence_failure_of_repairing_aborts_before_effect(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        lifecycle = self._corrupted(store, tmp_path)
        envelope = self._repair_plan(lifecycle)
        corrupted = self._payload_path(tmp_path).read_bytes()

        original = store.save_component

        def failing(component: dict[str, object]) -> None:
            if component.get("state") == "repairing":
                raise SteamZeroError("E-STATE-INTEGRITY", detail="banco indisponível")
            original(component)

        store.save_component = failing  # type: ignore[method-assign]
        try:
            with pytest.raises(SteamZeroError) as error:
                lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        finally:
            store.save_component = original  # type: ignore[method-assign]

        assert error.value.code == "E-STATE-INTEGRITY"
        assert self._payload_path(tmp_path).read_bytes() == corrupted, (
            "efeito não pode começar sem intent durável"
        )
        assert lifecycle.status("demo-emulator")["state"] == "degraded"

    def test_interruption_before_effect_is_reconciled_to_real_state(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        lifecycle = self._corrupted(store, tmp_path)
        envelope = self._repair_plan(lifecycle)
        self._crash_at("apply.begin")
        try:
            with pytest.raises(SimulatedKill):
                lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        finally:
            set_crash_hook(None)

        row = store.get_component("demo-emulator")
        assert row is not None and row["state"] == "repairing"
        operation_id = row["operation_id"]
        assert operation_id
        assert lifecycle.status("demo-emulator")["state"] == "repairing", (
            "marcador com operação válida em applying é exposto"
        )

        recovered = lifecycle.recover()
        assert any(item["executor"] == "repair" for item in recovered)
        repair = next(item for item in recovered if item["executor"] == "repair")
        assert repair["state"] == "rolled-back"
        assert repair["observedState"] == "degraded"
        row = store.get_component("demo-emulator")
        assert row is not None and row["state"] == "degraded"
        assert row["operation_id"] is None
        assert lifecycle.status("demo-emulator")["state"] == "degraded"

    def test_interruption_before_commit_is_rolled_back_and_idempotent(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        lifecycle = self._corrupted(store, tmp_path)
        envelope = self._repair_plan(lifecycle)
        self._crash_at("apply.commit")
        try:
            with pytest.raises(SimulatedKill):
                lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        finally:
            set_crash_hook(None)

        assert lifecycle.status("demo-emulator")["state"] == "repairing"
        recovered = lifecycle.recover()
        repair = next(item for item in recovered if item["executor"] == "repair")
        assert repair["state"] == "rolled-back"
        assert repair["observedState"] == "degraded"
        assert lifecycle.status("demo-emulator")["state"] == "degraded"
        saved = json.loads(paths.plan_path(envelope.plan_id).read_text(encoding="utf-8"))
        assert saved["status"] == "aborted"
        assert lifecycle.recover() == [], "recovery é idempotente"

    def test_interruption_after_durable_commit_is_kept_and_idempotent(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        lifecycle = self._corrupted(store, tmp_path)
        envelope = self._repair_plan(lifecycle)
        self._crash_at("apply.after-commit")
        try:
            with pytest.raises(SimulatedKill):
                lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        finally:
            set_crash_hook(None)

        recovered = lifecycle.recover()
        repair = next(item for item in recovered if item["executor"] == "repair")
        assert repair["state"] == "committed"
        assert repair["observedState"] == "installed"
        assert lifecycle.status("demo-emulator")["state"] == "installed"
        saved = json.loads(paths.plan_path(envelope.plan_id).read_text(encoding="utf-8"))
        assert saved["status"] == "applied"
        assert lifecycle.recover() == []

    def test_restart_requires_recovery_and_retry_uses_new_plan(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        lifecycle = self._corrupted(store, tmp_path)
        envelope = self._repair_plan(lifecycle)
        self._crash_at("apply.begin")
        try:
            with pytest.raises(SimulatedKill):
                lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        finally:
            set_crash_hook(None)

        first_id = str(store.get_component("demo-emulator")["operation_id"])  # type: ignore[index]

        with pytest.raises(SteamZeroError) as interrupted:
            lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        assert interrupted.value.code == "E-TX-STALE-PLAN"

        recovered = lifecycle.recover()
        assert any(item["executor"] == "transaction" for item in recovered)
        assert any(item["executor"] == "repair" for item in recovered)
        saved = json.loads(paths.plan_path(envelope.plan_id).read_text(encoding="utf-8"))
        assert saved["status"] == "aborted"

        replacement = lifecycle._retry_apply(envelope.plan_id)
        assert replacement["planId"] != envelope.plan_id
        result = lifecycle._apply_validated(replacement["planId"])
        assert result["status"] == "ok"

        operation_files = sorted(paths.component_operations_dir().glob("*.json"))
        assert first_id in {path.stem for path in operation_files}
        states = {json.loads(path.read_text(encoding="utf-8"))["state"] for path in operation_files}
        assert states == {"rolled-back", "committed"}
        row = store.get_component("demo-emulator")
        assert row is not None and row["state"] == "installed"
        assert row["operation_id"] is None
        assert lifecycle.status("demo-emulator")["state"] == "installed"

    def test_orphan_marker_without_operation_file_is_reconciled_by_status(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        lifecycle = self._corrupted(store, tmp_path)
        envelope = self._repair_plan(lifecycle)
        self._crash_at("apply.begin")
        try:
            with pytest.raises(SimulatedKill):
                lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        finally:
            set_crash_hook(None)

        operation_id = str(store.get_component("demo-emulator")["operation_id"])  # type: ignore[index]
        paths.component_operation_path(operation_id).unlink()

        status = lifecycle.status("demo-emulator")
        assert status["state"] == "degraded", "marcador órfão volta ao estado observado"
        row = store.get_component("demo-emulator")
        assert row is not None and row["state"] == "degraded"
        assert row["operation_id"] is None

    def test_orphan_marker_without_db_row_is_recovered_by_scan(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        lifecycle = self._corrupted(store, tmp_path)
        envelope = self._repair_plan(lifecycle)
        self._crash_at("apply.begin")
        try:
            with pytest.raises(SimulatedKill):
                lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        finally:
            set_crash_hook(None)

        operation_id = str(store.get_component("demo-emulator")["operation_id"])  # type: ignore[index]
        store.save_component(
            {
                "id": "demo-emulator",
                "adapter_id": "demo-emulator",
                "kind": "emulator",
                "version": None,
                "origin": None,
                "state": "degraded",
                "manifest_hash": lifecycle._registry.get("demo-emulator").manifest_hash,  # type: ignore[attr-defined]
                "operation_id": None,
            }
        )

        recovered = lifecycle.recover()
        repair = next(item for item in recovered if item["executor"] == "repair")
        assert repair["state"] == "rolled-back"
        operation_file = paths.component_operation_path(operation_id)
        assert json.loads(operation_file.read_text(encoding="utf-8"))["state"] == "rolled-back"

    def test_flatpak_repair_is_transactional_and_commits(self, store: state.StateStore) -> None:
        expected = AdapterRegistry.bundled().get("retroarch").preferred_source("flatpak").version
        fake = FakeFlatpak(FlatpakState(True, "org.libretro.RetroArch", "flathub", "b" * 64))
        lifecycle = bundled_with_fake(fake, store)
        lifecycle._flatpak()._persist(AdapterRegistry.bundled().get("retroarch"), fake.current)
        assert lifecycle.status("retroarch")["state"] == "outdated"

        envelope = lifecycle.plan("retroarch", "repair")
        assert envelope.action == "repair"
        result = lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        assert result["status"] == "ok"

        row = store.get_component("retroarch")
        assert row is not None and row["state"] == "installed"
        assert row["operation_id"] is None
        assert lifecycle.status("retroarch")["state"] == "installed"
        assert lifecycle.status("retroarch")["version"] == expected
        assert lifecycle.recover() == []

    def test_flatpak_repair_failure_restores_previous_state(self, store: state.StateStore) -> None:
        fake = FakeFlatpak(FlatpakState(True, "org.libretro.RetroArch", "flathub", "b" * 64))
        fake.smoke_error = RuntimeError("não iniciou")
        lifecycle = bundled_with_fake(fake, store)
        lifecycle._flatpak()._persist(AdapterRegistry.bundled().get("retroarch"), fake.current)
        envelope = lifecycle.plan("retroarch", "repair")

        with pytest.raises(SteamZeroError) as error:
            lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        assert error.value.code == "E-COMPONENT-UPDATE-ROLLEDBACK"

        row = store.get_component("retroarch")
        assert row is not None and row["state"] == "outdated", (
            "falha do reparo restaura o estado observado antes da mutação"
        )
        assert row["operation_id"] is None
        assert lifecycle.status("retroarch")["state"] == "outdated"
        statuses = {
            path.name: json.loads(path.read_text(encoding="utf-8"))["status"]
            for path in paths.plans_dir().glob("*.json")
        }
        assert statuses[paths.plan_path(envelope.plan_id).name] == "aborted"
        assert set(statuses.values()) == {"aborted"}


class TestAdversarialLifecycleClosure:
    """Cenários 13--15: contratos adversos comuns aos dois executores."""

    @staticmethod
    def _degraded(
        executor: str, store: state.StateStore, tmp_path: Path
    ) -> tuple[ComponentLifecycle, str, Path]:
        """Cria drift real e uma configuração deliberadamente fora do payload."""
        config = tmp_path / "config" / executor / "sentinel.ini"
        config.parent.mkdir(parents=True)
        sentinel = b"user-setting=preserve-byte-for-byte\n"
        config.write_bytes(sentinel)
        if executor == "engine":
            payload = executable_payload()
            lifecycle = ComponentLifecycle(
                store,
                portable_registry("1.0.0", payload),
                artifacts=FakeArtifacts({"https://fixtures.invalid/demo-1.0.0.AppImage": payload}),
            )
            install = lifecycle.plan("demo-emulator", "install")
            lifecycle.apply(install.plan_id, install.confirm_token)
            root = store_paths_component_root(tmp_path)
            (root / "demo-emulator" / "releases" / "1.0.0" / "payload").write_bytes(
                b"deployment-drift"
            )
            adapter_id = "demo-emulator"
        else:
            target = AdapterRegistry.bundled().get("retroarch").preferred_source("flatpak").version
            fake = FakeFlatpak(
                FlatpakState(True, "org.libretro.RetroArch", "flathub", "b" * len(target))
            )
            lifecycle = bundled_with_fake(fake, store)
            adapter_id = "retroarch"
            lifecycle._flatpak()._persist(AdapterRegistry.bundled().get(adapter_id), fake.current)
        assert lifecycle.status(adapter_id)["state"] in {"degraded", "outdated"}
        return lifecycle, adapter_id, config

    @pytest.mark.parametrize("executor", ("engine", "flatpak"))
    def test_scenario_13_repair_preserves_external_configuration(
        self, executor: str, store: state.StateStore, tmp_path: Path
    ) -> None:
        lifecycle, adapter_id, config = self._degraded(executor, store, tmp_path)
        before = config.read_bytes()

        plan = lifecycle.plan(adapter_id, "repair")
        result = lifecycle.apply(plan.plan_id, plan.confirm_token)

        assert result["operationId"]
        assert config.read_bytes() == before
        assert lifecycle.status(adapter_id)["state"] == "installed"
        row = store.get_component(adapter_id)
        assert row is not None and row["state"] == "installed"
        saved_plan = json.loads(paths.plan_path(plan.plan_id).read_text(encoding="utf-8"))
        assert saved_plan["status"] == "applied"
        with pytest.raises(SteamZeroError) as error:
            lifecycle.plan(adapter_id, "repair")
        assert error.value.code == "E-API-SCHEMA"

    @pytest.mark.parametrize("executor", ("engine", "flatpak"))
    def test_scenario_14_rollback_is_auditable_and_preserves_configuration(
        self, executor: str, store: state.StateStore, tmp_path: Path
    ) -> None:
        lifecycle, adapter_id, config = self._degraded(executor, store, tmp_path)
        before_config = config.read_bytes()
        plan = lifecycle.plan(adapter_id, "repair")
        applied = lifecycle.apply(plan.plan_id, plan.confirm_token)
        operation_id = str(applied["operationId"])

        rolled = lifecycle.rollback(operation_id)

        assert rolled["status"] == "rolled-back"
        assert rolled["operationId"] == operation_id
        assert config.read_bytes() == before_config
        assert lifecycle.status(adapter_id)["state"] in {"degraded", "outdated", "missing"}
        row = store.get_component(adapter_id)
        assert row is not None and row["state"] == lifecycle.status(adapter_id)["state"]
        # A mesma operação tem semântica explícita e estável, nunca best-effort.
        again = lifecycle.rollback(operation_id)
        assert again["status"] == "rolled-back"
        with pytest.raises(SteamZeroError) as error:
            lifecycle.rollback("01J000000000000000000000ZZ")
        assert error.value.code == "E-TX-STALE-PLAN"

    def test_scenario_15_interrupted_engine_recovery_is_idempotent(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        lifecycle, adapter_id, config = self._degraded("engine", store, tmp_path)
        before_config = config.read_bytes()
        plan = lifecycle.plan(adapter_id, "repair")

        def crash_after_durable_intent(stage: str) -> None:
            if stage == "apply.begin":
                raise SimulatedKill(stage)

        set_crash_hook(crash_after_durable_intent)
        try:
            with pytest.raises(SimulatedKill):
                lifecycle.apply(plan.plan_id, plan.confirm_token)
        finally:
            set_crash_hook(None)

        # Uma nova instância representa o próximo processo após o crash.
        restarted = ComponentLifecycle(
            store,
            portable_registry("1.0.0", executable_payload()),
            artifacts=FakeArtifacts(
                {"https://fixtures.invalid/demo-1.0.0.AppImage": executable_payload()}
            ),
        )
        first = restarted.recover()
        second = restarted.recover()

        assert any(item["executor"] == "repair" for item in first)
        assert second == []
        assert restarted.status(adapter_id)["state"] == "degraded"
        assert config.read_bytes() == before_config
        assert (
            json.loads(paths.plan_path(plan.plan_id).read_text(encoding="utf-8"))["status"]
            == "aborted"
        )


class TestZipWrappedPayload:
    """Fonte nativa com membro declarado: o payload implantado é o membro.

    O shadPS4 distribui Linux como zip contendo um único AppImage. O pin do
    manifesto é o checksum do zip inteiro; o deployment registra o checksum
    do membro extraído e aponta o artefato em artifactSha256, para que
    installed/outdated/degraded continuem dizendo a verdade.
    """

    MEMBER = "Shadps4-sdl.AppImage"

    @staticmethod
    def _zip_artifact(member_body: bytes) -> bytes:
        import io
        import zipfile

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as bundle:
            bundle.writestr(TestZipWrappedPayload.MEMBER, member_body)
        return buffer.getvalue()

    @staticmethod
    def _zip_registry(version: str, member_body: bytes) -> AdapterRegistry:
        artifact = TestZipWrappedPayload._zip_artifact(member_body)
        manifest = portable_manifest(version, artifact, source_type="native")
        manifest["sources"][0]["payloadPath"] = TestZipWrappedPayload.MEMBER
        manifest["sources"][0]["url"] = f"https://fixtures.invalid/demo-{version}.zip"
        return AdapterRegistry([load_manifest(manifest)])

    def test_install_deploys_the_member_and_records_both_checksums(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        member_body = executable_payload()
        artifact = self._zip_artifact(member_body)
        registry = self._zip_registry("0.18.0", member_body)
        lifecycle = ComponentLifecycle(
            store,
            registry,
            artifacts=FakeArtifacts({"https://fixtures.invalid/demo-0.18.0.zip": artifact}),
        )
        envelope = lifecycle.plan("demo-emulator", "install")
        result = lifecycle.apply(envelope.plan_id, envelope.confirm_token)
        assert result["executor"] == "engine"

        root = store_paths_component_root(tmp_path)
        payload = root / "demo-emulator" / "releases" / "0.18.0" / "payload"
        assert payload.read_bytes() == member_body, "o payload deve ser o membro, não o zip"

        metadata = json.loads((root / "demo-emulator" / "current.json").read_text(encoding="utf-8"))
        assert metadata["sha256"] == hashlib.sha256(member_body).hexdigest()
        assert metadata["artifactSha256"] == hashlib.sha256(artifact).hexdigest()

        status = lifecycle.status("demo-emulator")
        assert status["state"] == "installed"
        assert status["origin"] == "native"
        assert status["version"] == "0.18.0"

    def test_reinstall_after_install_is_idempotent(self, store: state.StateStore) -> None:
        member_body = executable_payload()
        artifact = self._zip_artifact(member_body)
        registry = self._zip_registry("0.18.0", member_body)
        lifecycle = ComponentLifecycle(
            store,
            registry,
            artifacts=FakeArtifacts({"https://fixtures.invalid/demo-0.18.0.zip": artifact}),
        )
        first = lifecycle.plan("demo-emulator", "install")
        lifecycle.apply(first.plan_id, first.confirm_token)

        second = lifecycle.plan("demo-emulator", "install")
        lifecycle.apply(second.plan_id, second.confirm_token)
        assert lifecycle.status("demo-emulator")["state"] == "installed"

    def test_tampered_payload_requires_repair_and_repair_restores(
        self, store: state.StateStore, tmp_path: Path
    ) -> None:
        member_body = executable_payload()
        artifact = self._zip_artifact(member_body)
        registry = self._zip_registry("0.18.0", member_body)
        lifecycle = ComponentLifecycle(
            store,
            registry,
            artifacts=FakeArtifacts({"https://fixtures.invalid/demo-0.18.0.zip": artifact}),
        )
        envelope = lifecycle.plan("demo-emulator", "install")
        lifecycle.apply(envelope.plan_id, envelope.confirm_token)

        root = store_paths_component_root(tmp_path)
        payload = root / "demo-emulator" / "releases" / "0.18.0" / "payload"
        payload.write_bytes(b"adulterado")

        assert lifecycle.status("demo-emulator")["state"] == "degraded"

        # O planejamento é metadata-only e nasce idempotente; o apply revalida
        # o deployment sob lock e reprova o plano stale antes de chegar ao
        # check de divergência do engine.
        with pytest.raises(SteamZeroError, match="deployment mudou"):
            applied = lifecycle.plan("demo-emulator", "install")
            lifecycle.apply(applied.plan_id, applied.confirm_token)

        repair = lifecycle.plan("demo-emulator", "repair")
        lifecycle.apply(repair.plan_id, repair.confirm_token)
        assert payload.read_bytes() == member_body
        assert lifecycle.status("demo-emulator")["state"] == "installed"

    def test_missing_member_refuses_the_plan(self, store: state.StateStore) -> None:
        member_body = executable_payload()
        artifact = self._zip_artifact(member_body)
        manifest = portable_manifest("0.18.0", artifact, source_type="native")
        manifest["sources"][0]["payloadPath"] = "Inexistente.AppImage"
        manifest["sources"][0]["url"] = "https://fixtures.invalid/demo-0.18.0.zip"
        registry = AdapterRegistry([load_manifest(manifest)])
        lifecycle = ComponentLifecycle(
            store,
            registry,
            artifacts=FakeArtifacts({"https://fixtures.invalid/demo-0.18.0.zip": artifact}),
        )
        with pytest.raises(SteamZeroError, match="não contém o membro"):
            envelope = lifecycle.plan("demo-emulator", "install")
            lifecycle.apply(envelope.plan_id, envelope.confirm_token)

    def test_non_zip_artifact_with_declared_member_refuses(self, store: state.StateStore) -> None:
        member_body = executable_payload()
        manifest = portable_manifest("0.18.0", member_body, source_type="native")
        manifest["sources"][0]["payloadPath"] = self.MEMBER
        manifest["sources"][0]["url"] = "https://fixtures.invalid/demo-0.18.0.zip"
        registry = AdapterRegistry([load_manifest(manifest)])
        lifecycle = ComponentLifecycle(
            store,
            registry,
            artifacts=FakeArtifacts({"https://fixtures.invalid/demo-0.18.0.zip": member_body}),
        )
        with pytest.raises(SteamZeroError, match="não é o zip declarado"):
            envelope = lifecycle.plan("demo-emulator", "install")
            lifecycle.apply(envelope.plan_id, envelope.confirm_token)

    def test_uninstall_works_for_native_source(self, store: state.StateStore) -> None:
        member_body = executable_payload()
        artifact = self._zip_artifact(member_body)
        registry = self._zip_registry("0.18.0", member_body)
        lifecycle = ComponentLifecycle(
            store,
            registry,
            artifacts=FakeArtifacts({"https://fixtures.invalid/demo-0.18.0.zip": artifact}),
        )
        envelope = lifecycle.plan("demo-emulator", "install")
        lifecycle.apply(envelope.plan_id, envelope.confirm_token)

        removal = lifecycle.plan("demo-emulator", "uninstall")
        lifecycle.apply(removal.plan_id, removal.confirm_token)
        assert lifecycle.status("demo-emulator")["state"] == "missing"


def test_payloadpath_is_rejected_on_flatpak_and_unsafe_paths() -> None:
    member_body = executable_payload()
    artifact = TestZipWrappedPayload._zip_artifact(member_body)

    flatpak = portable_manifest("1.0.0", artifact, source_type="flatpak")
    flatpak["sources"][0]["payloadPath"] = "demo.AppImage"
    flatpak["sources"][0]["ref"] = "org.demo.Emulator"
    flatpak["sources"][0]["remote"] = "flathub"
    # O schema recusa a combinação flatpak+payloadPath antes do loader.
    with pytest.raises(SteamZeroError, match="inválido"):
        load_manifest(flatpak)

    traversal = portable_manifest("1.0.0", artifact, source_type="native")
    traversal["sources"][0]["payloadPath"] = "../escape.AppImage"
    with pytest.raises(SteamZeroError, match="payloadPath inseguro"):
        load_manifest(traversal)


def test_appimage_extract_smoke_runs_inner_apprun_in_private_directory(
    store: state.StateStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing_home = tmp_path / "missing-home"
    monkeypatch.setenv("HOME", str(missing_home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(missing_home / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(missing_home / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(missing_home / "state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(missing_home / "cache"))
    payload = tmp_path / "demo.AppImage"
    payload.write_text(
        "#!/bin/sh\n"
        'if [ "${1:-}" = --appimage-extract ]; then\n'
        '  test -d "$HOME" && test -d "$XDG_CONFIG_HOME" && '
        'test -d "$XDG_DATA_HOME" && test -d "$XDG_STATE_HOME" && '
        'test -d "$XDG_CACHE_HOME" || exit 66\n'
        "  mkdir -p squashfs-root\n"
        "  printf '%s\\n' '#!/bin/sh' 'test -d \"$HOME\"' 'test -d \"$XDG_CONFIG_HOME\"' 'test -d \"$XDG_DATA_HOME\"' 'test -d \"$XDG_STATE_HOME\"' 'test -d \"$XDG_CACHE_HOME\"' 'test \"${1:-}\" = --help' > squashfs-root/AppRun\n"  # noqa: E501
        "  chmod 700 squashfs-root/AppRun\n"
        "  exit 0\n"
        "fi\n"
        "exit 99\n",
        encoding="utf-8",
    )
    payload.chmod(0o700)
    manifest = portable_manifest("1.0.0", payload.read_bytes(), source_type="native")
    manifest["verify"] = {
        "smokeTest": ["--help"],
        "smokeMode": "appimage-extract",
    }
    loaded = load_manifest(manifest)
    engine = SimpleNamespace(payload_path=lambda _adapter_id: payload)

    ComponentLifecycle._engine_smoke(None, engine, loaded)  # type: ignore[arg-type]


def test_daemon_component_handoff_preserves_hardening_and_allowlists_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STEAMZERO_CLASS", "daemon")
    monkeypatch.setenv("STEAMZERO_SECRET_SHOULD_NOT_LEAK", "redacted")
    captured: dict[str, object] = {}

    def fake_popen(argv: Sequence[str], **kwargs: object) -> SimpleNamespace:
        captured["argv"] = tuple(argv)
        captured["kwargs"] = kwargs
        return SimpleNamespace(pid=4242)

    monkeypatch.setattr(lifecycle_module.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(
        lifecycle_module.shutil,
        "which",
        lambda name: "/usr/bin/systemd-run" if name == "systemd-run" else None,
    )

    assert lifecycle_module.spawn_detached(("/opt/components/shadps4", "--help")) == 4242

    argv = captured["argv"]
    assert isinstance(argv, tuple)
    assert "--property=MemoryDenyWriteExecute=false" in argv
    assert "--property=NoNewPrivileges=true" in argv
    assert "--property=ProtectSystem=strict" in argv
    assert "--property=PrivateTmp=true" in argv
    assert "--setenv=APPIMAGELAUNCHER_DISABLE=true" in argv
    assert not any("STEAMZERO_SECRET_SHOULD_NOT_LEAK" in item for item in argv)


def test_daemon_smoke_uses_runtime_path_and_transient_jit_unit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("STEAMZERO_CLASS", "daemon")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    captured: list[tuple[Sequence[str], dict[str, object]]] = []

    def fake_run(command: Sequence[str], **kwargs: object) -> SimpleNamespace:
        captured.append((command, kwargs))
        if "--appimage-extract" in command:
            working_directory = next(
                item.split("=", 2)[2]
                for item in command
                if item.startswith("--property=WorkingDirectory=")
            )
            app_run = Path(working_directory) / "squashfs-root" / "AppRun"
            app_run.parent.mkdir()
            app_run.write_text("#!/bin/sh\n", encoding="utf-8")
            app_run.chmod(0o700)
        return SimpleNamespace(returncode=0, stdout="ok\n")

    monkeypatch.setattr(lifecycle_module.subprocess, "run", fake_run)
    monkeypatch.setattr(
        lifecycle_module.shutil,
        "which",
        lambda name: "/usr/bin/systemd-run" if name == "systemd-run" else None,
    )
    payload = tmp_path / "demo.AppImage"
    manifest_data = portable_manifest("1.0.0", b"payload", source_type="native")
    manifest_data["verify"]["smokeMode"] = "appimage-extract"
    manifest = load_manifest(manifest_data)
    engine = SimpleNamespace(payload_path=lambda _adapter_id: payload)

    ComponentLifecycle._engine_smoke(None, engine, manifest)  # type: ignore[arg-type]

    assert len(captured) == 2
    command, kwargs = captured[0]
    assert "--wait" in command
    assert "--pipe" in command
    assert "--property=MemoryDenyWriteExecute=false" in command
    assert any(item.startswith("--property=WorkingDirectory=") for item in command)
    assert kwargs["cwd"] is None
    assert "--setenv=APPIMAGELAUNCHER_DISABLE=1" in command


def test_appimage_launch_uses_extract_and_run_when_smoke_uses_extraction(
    store: state.StateStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = executable_payload()
    # shadPS4 é o caso real: fonte declarada como native porque o download é
    # um ZIP, enquanto o payload implantado e executado é um AppImage.
    manifest_data = portable_manifest("1.0.0", payload, source_type="native")
    manifest_data["verify"]["smokeMode"] = "appimage-extract"
    manifest_data["launch"] = {"arguments": ["-b"]}
    manifest = load_manifest(manifest_data)
    spawned: list[list[str]] = []
    lifecycle = ComponentLifecycle(
        store,
        AdapterRegistry([manifest]),
        spawn=lambda argv: (spawned.append(list(argv)), 4242)[1],
    )
    monkeypatch.setattr(lifecycle, "status", lambda _adapter_id: {"state": "installed"})
    monkeypatch.setattr(
        lifecycle,
        "_engine",
        lambda: SimpleNamespace(payload_path=lambda _adapter_id: Path("/opt/demo.AppImage")),
    )

    lifecycle.launch("demo-emulator")

    assert spawned == [["/opt/demo.AppImage", "--appimage-extract-and-run", "-b"]]
