# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors

from __future__ import annotations

import json
import os
import shlex
import subprocess
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import pytest

from steamzero.adapters import flatpak as flatpak_module
from steamzero.adapters.component_jobs import ComponentJobService
from steamzero.adapters.flatpak import (
    CommandResult,
    FlatpakCLI,
    FlatpakExecutor,
    FlatpakOperation,
    FlatpakState,
    flatpak_operation_observer,
)
from steamzero.adapters.lifecycle import ComponentLifecycle
from steamzero.adapters.minecraft_journey import MinecraftJourney
from steamzero.adapters.minecraft_profiles import (
    _BEDROCK_URI_SHIM,
    JavaDestination,
    MinecraftProfiles,
)
from steamzero.adapters.registry import AdapterRegistry
from steamzero.core import fs, ids, paths
from steamzero.core.errors import SteamZeroError
from steamzero.core.state import StateStore
from steamzero.jobs.manager import JobCancelled, JobManager
from steamzero.jobs.models import Job

JAVA = "minecraft-java"
ANDROID = "minecraft-bedrock"
PREVIOUS_COMMIT = "a" * 64
_NETWORK_FAILURE = (
    "error: Não foi possível instalar: While fetching https://repo.example/objects/app: "
    "[18] Transferred a partial file"
)


class FlatpakFixture:
    def __init__(self, ref: str, target: str) -> None:
        self.ref = ref
        self.target = target
        self.user: str | None = None
        self.system: str | None = None
        self.race = False
        self.smoke_fails = False
        self.on_smoke: Callable[[], None] | None = None
        self.mutations: list[str] = []

    def run(self, argv: Sequence[str], _timeout: float) -> CommandResult:
        command = argv[1]
        if command == "list":
            if "--user" in argv:
                return CommandResult(0, f"{self.ref}\tflathub\n" if self.user else "")
            if "--system" in argv:
                return CommandResult(0, f"{self.ref}\tflathub\n" if self.system else "")
            if self.race:
                self.user = PREVIOUS_COMMIT
            return CommandResult(0, f"{self.ref}\n" if self.user or self.system else "")
        if command == "info":
            commit = self.user if "--user" in argv else self.system
            assert commit is not None
            return CommandResult(0, commit)
        if command == "remote-info":
            return CommandResult(0, next(arg[9:] for arg in argv if arg.startswith("--commit=")))
        if command == "install":
            self.mutations.append(command)
            self.user = self.target
        elif command == "update":
            self.mutations.append(command)
            self.user = next(arg[9:] for arg in argv if arg.startswith("--commit="))
        elif command == "uninstall":
            self.mutations.append(command)
            self.user = None
        else:
            assert command == "run"
            assert argv[-2:] == (self.ref, "--help")
            assert "--env=QT_QPA_PLATFORM=offscreen" in argv
            self.mutations.append("smoke")
            if self.on_smoke is not None:
                self.on_smoke()
            if self.smoke_fails:
                return CommandResult(1, "", "fixture: inicialização rejeitada")
            help_text = (
                "Minecraft Linux Launcher UI\n"
                if self.ref == "io.mrarm.mcpelauncher"
                else "--launch instance\n"
            )
            return CommandResult(0, help_text)
        return CommandResult(0, "")


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[StateStore]:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    with StateStore() as database:
        database.migrate()
        yield database


def lifecycle_fixture(
    store: StateStore,
    adapter: str,
    *,
    native: str | None = None,
    spawned: list[tuple[str, ...]] | None = None,
) -> tuple[ComponentLifecycle, FlatpakFixture]:
    registry = AdapterRegistry.bundled()
    source = registry.get(adapter).preferred_source("flatpak")
    assert source.ref is not None
    fixture = FlatpakFixture(source.ref, source.version)
    available = {"flatpak": "/usr/bin/flatpak"}
    if native is not None:
        available[native] = f"/usr/bin/{native}"

    def spawn(argv: Sequence[str]) -> int:
        assert spawned is not None
        spawned.append(tuple(argv))
        return 100

    lifecycle = ComponentLifecycle(
        store,
        registry,
        flatpak_factory=lambda: FlatpakCLI(runner=fixture.run),
        which=available.get,
        spawn=spawn,
    )
    return lifecycle, fixture


@pytest.mark.parametrize("adapter", [JAVA, ANDROID])
def test_managed_install_uses_pinned_flatpak_and_rolls_back_failed_smoke(
    store: StateStore, adapter: str
) -> None:
    lifecycle, flatpak = lifecycle_fixture(store, adapter)

    def assert_pending_deployment_is_hidden() -> None:
        assert lifecycle.status(adapter)["state"] == "unavailable"
        assert lifecycle.verify(adapter)["verified"] is False
        with pytest.raises(SteamZeroError, match="concluir a verificação"):
            lifecycle.launch(adapter)
        prior_mutations = flatpak.mutations.copy()
        assert lifecycle.recover() == []
        assert lifecycle._apply_status(plan.plan_id) == "pending"
        assert flatpak.mutations == prior_mutations
        assert lifecycle.status(adapter)["state"] == "unavailable"

    flatpak.on_smoke = assert_pending_deployment_is_hidden
    plan = lifecycle.plan(adapter)
    assert flatpak.mutations == []
    assert lifecycle.apply(plan.plan_id, plan.confirm_token)["status"] == "ok"
    assert flatpak.user == flatpak.target
    assert lifecycle.verify(adapter)["verified"] is True
    assert flatpak.mutations == ["install", "update", "smoke"]

    flatpak.user = PREVIOUS_COMMIT
    flatpak.smoke_fails = True
    plan = lifecycle.plan(adapter, "update")
    with pytest.raises(SteamZeroError, match="inicialização rejeitada"):
        lifecycle.apply(plan.plan_id, plan.confirm_token)
    assert flatpak.user == PREVIOUS_COMMIT
    assert flatpak.mutations == ["install", "update", "smoke", "update", "smoke", "update"]
    assert lifecycle.status(adapter)["state"] == "outdated"

    flatpak.smoke_fails = False
    plan = lifecycle.plan(adapter, "repair")

    def preserve_running_repair() -> None:
        active = lifecycle._active_repair_operation(adapter)
        assert active is not None and active.state == "applying"
        assert lifecycle.recover() == []
        assert lifecycle._active_repair_operation(adapter) == active
        assert lifecycle._apply_status(plan.plan_id) == "pending"

    flatpak.on_smoke = preserve_running_repair
    assert lifecycle.apply(plan.plan_id, plan.confirm_token)["status"] == "ok"
    assert lifecycle.status(adapter)["state"] == "installed"


@pytest.mark.parametrize("adapter", [JAVA, ANDROID])
def test_minecraft_transfer_retries_only_the_interrupted_command(
    store: StateStore, monkeypatch: pytest.MonkeyPatch, adapter: str
) -> None:
    lifecycle, fixture = lifecycle_fixture(store, adapter)
    original = fixture.run
    calls: list[str] = []
    stages: list[str] = []
    monkeypatch.setattr(flatpak_module, "_TRANSFER_RETRY_DELAYS", (0.0, 0.0))

    def interrupted(argv: Sequence[str], timeout: float) -> CommandResult:
        if argv[1] == "install":
            calls.append(argv[1])
            if len(calls) == 1:
                return CommandResult(1, "", _NETWORK_FAILURE)
        return original(argv, timeout)

    monkeypatch.setattr(fixture, "run", interrupted)
    plan = lifecycle.plan(adapter)
    with flatpak_operation_observer(
        progress=lambda stage, *_: stages.append(stage),
        cancel_check=lambda: None,
        retry_downloads=True,
    ):
        applied = lifecycle.apply(plan.plan_id, plan.confirm_token)
    assert applied["status"] == "ok" and lifecycle.verify(adapter)["verified"] is True
    assert calls == ["install", "install"]
    assert fixture.mutations == ["install", "update", "smoke"]
    assert stages == [
        "resolving-source",
        "installing",
        "waiting-network",
        "retrying-download",
        "deploying",
        "verifying",
        "smoke",
        "persisting",
    ]


@pytest.mark.parametrize(
    ("adapter", "recovers", "native"),
    [
        (JAVA, True, None),
        (ANDROID, True, None),
        (JAVA, False, None),
        (JAVA, True, "prismlauncher"),
        (ANDROID, True, "mcpelauncher-ui-qt"),
        (ANDROID, False, "mcpelauncher-ui-qt"),
    ],
)
def test_minecraft_preparation_tracks_the_job_during_pinned_remote_resolution(
    store: StateStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    adapter: str,
    recovers: bool,
    native: str | None,
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    _, fixture = lifecycle_fixture(store, adapter)
    original = fixture.run
    first_lookup = threading.Event()
    restore_network = threading.Event()
    failed_visible = threading.Event()
    finish_rollback = threading.Event()
    lookups: list[tuple[str, ...]] = []
    opened: list[tuple[str, str | None]] = []
    available = {"flatpak": "/usr/bin/flatpak"}
    if native is not None:
        available[native] = f"/usr/bin/{native}"
    monkeypatch.setattr(flatpak_module, "_TRANSFER_RETRY_DELAYS", (0.0,))
    original_transition = JobManager._transition

    def pause_after_failure(manager: JobManager, job: Job, new_state: str) -> None:
        original_transition(manager, job, new_state)
        if not recovers and new_state == "failed" and not failed_visible.is_set():
            failed_visible.set()
            assert finish_rollback.wait(5)

    monkeypatch.setattr(JobManager, "_transition", pause_after_failure)

    def remote(argv: Sequence[str], timeout: float) -> CommandResult:
        if argv[1] == "remote-info":
            lookups.append(tuple(argv))
            if len(lookups) == 1:
                first_lookup.set()
                assert restore_network.wait(5)
            if len(lookups) == 1 or not recovers:
                return CommandResult(
                    1,
                    "",
                    "error: Unable to load summary from remote flathub: Server returned status 503",
                )
        return original(argv, timeout)

    def open_fixture(component_id: str, profile_id: str | None) -> dict[str, object]:
        opened.append((component_id, profile_id))
        assert profile_id is not None
        return {
            "status": "requested",
            "profile": MinecraftProfiles().get(component_id, profile_id).public_view(),
        }

    def lifecycle(database: StateStore) -> ComponentLifecycle:
        return ComponentLifecycle(
            database,
            AdapterRegistry.bundled(),
            flatpak_factory=lambda: FlatpakCLI(runner=remote),
            which=available.get,
        )

    def fresh_store() -> StateStore:
        return StateStore(store.path)

    jobs = ComponentJobService(store_factory=fresh_store, lifecycle_factory=lifecycle)
    journey = MinecraftJourney(
        store_factory=fresh_store, lifecycle_factory=lifecycle, component_jobs=jobs
    )
    monkeypatch.setattr(journey, "_open_profile", open_fixture)
    create = {"action": "create", "componentId": adapter}
    try:
        edition = next(row for row in journey.view()["editions"] if row["id"] == adapter)
        assert edition["canPrepare"] and not edition["available"]
        if native is not None:
            assert lifecycle(store).status(adapter)["origin"] == "native"
        initial = journey.request(create)
        assert initial["status"] == "preparing"
        assert first_lookup.wait(3)
        poll = {**create, "action": "prepare-profile", "jobId": initial["jobId"]}
        assert journey.request(poll)["progress"]["stage"] == "resolving-source"
        assert not fixture.mutations and not opened and not MinecraftProfiles().list(adapter)
    finally:
        restore_network.set()
    if not recovers:
        try:
            assert failed_visible.wait(3)
            waiting = journey.request(poll)
            assert waiting["status"] == "preparing"
            assert waiting["progress"] == {"stage": "rolling-back"}
            assert len(lookups) == 2
        finally:
            finish_rollback.set()
    deadline = time.monotonic() + 5
    while (result := journey.request(poll))[
        "status"
    ] == "preparing" and time.monotonic() < deadline:
        time.sleep(0.03)
    assert len(lookups) == (2 if recovers else 4)
    assert all(argv == lookups[0] for argv in lookups)
    assert f"--commit={fixture.target}" in lookups[0]
    if recovers:
        assert result["status"] == "requested"
        (profile,) = MinecraftProfiles().list(adapter)
        assert fixture.mutations == ["install", "update", "smoke"]
        assert opened == [(adapter, profile.id)]
        assert journey.request(poll) == result and len(opened) == 1
    else:
        assert result == {
            "status": "preparation-failed",
            "message": "O repositório não respondeu. Tente de novo em instantes.",
        }
        assert not fixture.mutations and not opened and not MinecraftProfiles().list(adapter)


@pytest.mark.parametrize(
    ("failure", "expected_attempts", "error_code"),
    [
        (_NETWORK_FAILURE, 3, "E-NET-OFFLINE"),
        (
            "error: While fetching https://repo.example/object: Server returned HTTP 401",
            1,
            "E-COMPONENT-UPDATE-ROLLEDBACK",
        ),
        (
            f"Warning: {_NETWORK_FAILURE}\nerror: Invalid checksum",
            1,
            "E-COMPONENT-UPDATE-ROLLEDBACK",
        ),
    ],
)
def test_minecraft_failed_update_keeps_its_previous_deployment_without_another_pull(
    store: StateStore,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
    expected_attempts: int,
    error_code: str,
) -> None:
    lifecycle, fixture = lifecycle_fixture(store, JAVA)
    plan = lifecycle.plan(JAVA)
    lifecycle.apply(plan.plan_id, plan.confirm_token)
    fixture.user = PREVIOUS_COMMIT
    fixture.mutations.clear()
    original = fixture.run
    attempts: list[tuple[str, ...]] = []
    monkeypatch.setattr(flatpak_module, "_TRANSFER_RETRY_DELAYS", (0.0, 0.0))

    def interrupted(argv: Sequence[str], timeout: float) -> CommandResult:
        if argv[1] == "update":
            attempts.append(tuple(argv))
            return CommandResult(1, "", failure)
        return original(argv, timeout)

    monkeypatch.setattr(fixture, "run", interrupted)
    plan = lifecycle.plan(JAVA, "update")
    with (
        flatpak_operation_observer(
            progress=lambda *_: None, cancel_check=lambda: None, retry_downloads=True
        ),
        pytest.raises(SteamZeroError, match=error_code),
    ):
        lifecycle.apply(plan.plan_id, plan.confirm_token)
    assert len(attempts) == expected_attempts
    assert all(f"--commit={fixture.target}" in argv for argv in attempts)
    assert fixture.user == PREVIOUS_COMMIT and fixture.mutations == []


@pytest.mark.parametrize("adapter", [JAVA, ANDROID])
def test_failed_minecraft_update_reports_confirmed_flatpak_rollback(
    store: StateStore, adapter: str
) -> None:
    initial_lifecycle, fixture = lifecycle_fixture(store, adapter)
    install = initial_lifecycle.plan(adapter)
    initial_lifecycle.apply(install.plan_id, install.confirm_token)
    fixture.user = PREVIOUS_COMMIT
    fixture.smoke_fails = True
    fixture.mutations.clear()

    def lifecycle(database: StateStore) -> ComponentLifecycle:
        return ComponentLifecycle(
            database,
            AdapterRegistry.bundled(),
            flatpak_factory=lambda: FlatpakCLI(runner=fixture.run),
            which=lambda program: "/usr/bin/flatpak" if program == "flatpak" else None,
        )

    plan = lifecycle(store).plan(adapter, "update")
    service = ComponentJobService(
        store_factory=lambda: StateStore(store.path), lifecycle_factory=lifecycle
    )
    started = service.start(plan.plan_id, plan.confirm_token)
    deadline = time.monotonic() + 5
    while (job := service.get(started["jobId"])) and job["rawState"] in {
        "queued",
        "running",
        "failed",
        "rolling-back",
    }:
        assert time.monotonic() < deadline
        time.sleep(0.03)

    assert job is not None
    assert job["rawState"] == "rolled-back"
    assert job["errorCode"] == "E-COMPONENT-UPDATE-ROLLEDBACK"
    assert job["canRetry"] is True
    journal_path = paths.component_operations_dir() / f"{job['operationId']}.json"
    assert json.loads(journal_path.read_text())["status"] == job["rawState"]
    assert fixture.user == PREVIOUS_COMMIT
    assert fixture.mutations == ["update", "smoke", "update"]

    fixture.smoke_fails = False
    retry = service.retry(started["jobId"])
    assert retry["jobId"] != started["jobId"]
    deadline = time.monotonic() + 5
    while (replacement := service.get(retry["jobId"])) and replacement["rawState"] in {
        "queued",
        "running",
    }:
        assert time.monotonic() < deadline
        time.sleep(0.03)
    assert replacement is not None and replacement["rawState"] == "completed"
    assert fixture.user == fixture.target


@pytest.mark.parametrize("adapter", [JAVA, ANDROID])
def test_minecraft_profile_preparation_retries_after_flatpak_restores_a_failed_install(
    store: StateStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, adapter: str
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    _, fixture = lifecycle_fixture(store, adapter)
    installs: list[tuple[str, ...]] = []
    opened: list[str] = []
    monkeypatch.setattr(flatpak_module, "_TRANSFER_RETRY_DELAYS", (0.0,))

    def transfer(argv: Sequence[str], timeout: float) -> CommandResult:
        if argv[1] == "install":
            installs.append(tuple(argv))
            if len(installs) <= 2:
                if len(installs) == 2:
                    fixture.run(argv, timeout)
                return CommandResult(1, "", _NETWORK_FAILURE)
        return fixture.run(argv, timeout)

    def fresh_store() -> StateStore:
        return StateStore(store.path)

    def lifecycle(database: StateStore) -> ComponentLifecycle:
        return ComponentLifecycle(
            database,
            AdapterRegistry.bundled(),
            flatpak_factory=lambda: FlatpakCLI(runner=transfer),
            which=lambda program: "/usr/bin/flatpak" if program == "flatpak" else None,
        )

    def open_profile(component_id: str, profile_id: str) -> dict[str, object]:
        opened.append(profile_id)
        return {
            "status": "requested",
            "profile": MinecraftProfiles().get(component_id, profile_id).public_view(),
        }

    jobs = ComponentJobService(store_factory=fresh_store, lifecycle_factory=lifecycle)
    journey = MinecraftJourney(
        store_factory=fresh_store, lifecycle_factory=lifecycle, component_jobs=jobs
    )
    monkeypatch.setattr(journey, "_open_profile", open_profile)
    initial = journey.request({"action": "create", "componentId": adapter})
    poll = {"action": "prepare-profile", "componentId": adapter, "jobId": initial["jobId"]}
    deadline = time.monotonic() + 5
    while (result := journey.request(poll))[
        "status"
    ] == "preparing" and time.monotonic() < deadline:
        assert result["jobId"] == initial["jobId"]
        time.sleep(0.03)
    assert result["status"] == "requested"
    first = jobs.get(initial["jobId"])
    assert first is not None and first["rawState"] == "rolled-back"
    assert first["errorCode"] == "E-NET-OFFLINE"
    assert first["operationId"] and any(
        row.get("failure", {}).get("operationId") == first["operationId"]
        for row in first["diagnostics"]
    )
    assert len(installs) == 3 and all(argv == installs[0] for argv in installs)
    assert fixture.mutations == ["install", "uninstall", "install", "update", "smoke"]
    assert opened == [result["profile"]["id"]]


def test_minecraft_update_can_restore_prior_commit_after_cancel(
    store: StateStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    lifecycle, fixture = lifecycle_fixture(store, JAVA)
    plan = lifecycle.plan(JAVA)
    lifecycle.apply(plan.plan_id, plan.confirm_token)
    fixture.user = PREVIOUS_COMMIT
    fixture.mutations.clear()
    original = fixture.run
    cancelled = False

    def check_cancel() -> None:
        if cancelled:
            raise JobCancelled

    def cancel_after_deploy(argv: Sequence[str], timeout: float) -> CommandResult:
        nonlocal cancelled
        if (observer := flatpak_module._FLATPAK_OPERATION_OBSERVER.get()) is not None:
            observer.cancel_check()
        result = original(argv, timeout)
        if argv[1] == "update" and f"--commit={fixture.target}" in argv:
            cancelled = True
        return result

    monkeypatch.setattr(fixture, "run", cancel_after_deploy)
    plan = lifecycle.plan(JAVA, "update")
    with (
        flatpak_operation_observer(
            progress=lambda *_: None, cancel_check=check_cancel, retry_downloads=True
        ),
        pytest.raises(JobCancelled),
    ):
        lifecycle.apply(plan.plan_id, plan.confirm_token)
    assert fixture.user == PREVIOUS_COMMIT and fixture.mutations == ["update", "update"]
    assert lifecycle._apply_status(plan.plan_id) == "aborted"


@pytest.mark.parametrize("action", ["install", "update"])
def test_minecraft_retry_preserves_a_deployment_created_during_the_transfer(
    store: StateStore, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    lifecycle, fixture = lifecycle_fixture(store, JAVA)
    if action == "update":
        initial = lifecycle.plan(JAVA)
        lifecycle.apply(initial.plan_id, initial.confirm_token)
        fixture.user = PREVIOUS_COMMIT
        fixture.mutations.clear()
    original = fixture.run
    replacement = "b" * 64
    attempts = 0
    monkeypatch.setattr(flatpak_module, "_TRANSFER_RETRY_DELAYS", (0.0,))

    def drifted(argv: Sequence[str], timeout: float) -> CommandResult:
        nonlocal attempts
        if argv[1] == action:
            attempts += 1
            fixture.user = replacement
            return CommandResult(1, "", _NETWORK_FAILURE)
        return original(argv, timeout)

    monkeypatch.setattr(fixture, "run", drifted)
    plan = lifecycle.plan(JAVA, action)
    with (
        flatpak_operation_observer(
            progress=lambda *_: None, cancel_check=lambda: None, retry_downloads=True
        ),
        pytest.raises(SteamZeroError, match=r"já está instalado|deployment mudou"),
    ):
        lifecycle.apply(plan.plan_id, plan.confirm_token)
    assert attempts == 1
    assert fixture.user == replacement and fixture.mutations == []


def test_offline_rollback_bundle_is_scoped_to_the_verified_deployment(
    store: StateStore, tmp_path: Path
) -> None:
    ref = "org.prismlauncher.PrismLauncher"
    full_ref = f"app/{ref}/x86_64/stable"
    origin = "flathub"
    url = "https://repo.example"
    local_repo = tmp_path / "flatpak"
    location = local_repo / full_ref / PREVIOUS_COMMIT
    before = FlatpakState(True, ref, origin, PREVIOUS_COMMIT)
    operation = FlatpakOperation(
        ids.new_ulid(),
        ids.new_ulid(),
        JAVA,
        ref,
        origin,
        "b" * 64,
        before,
        "applying",
        "2026-12-08T00:00:00+00:00",
    )
    external_commands: list[tuple[str, ...]] = []
    installs: list[tuple[str, ...]] = []
    applied = False

    def flatpak(argv: Sequence[str], _timeout: float) -> CommandResult:
        nonlocal applied
        if argv[1] == "list":
            return CommandResult(0, f"{ref}\t{origin}\n")
        if argv[1] == "info":
            if "--show-commit" in argv:
                return CommandResult(0, PREVIOUS_COMMIT if applied else "b" * 64)
            output = full_ref if "--show-ref" in argv else str(location)
            return CommandResult(0, output + "\n")
        if argv[1] == "remotes":
            return CommandResult(0, f"{origin}\t{url}\n")
        installs.append(tuple(argv))
        applied = True
        return CommandResult(0, "")

    def capture(argv: Sequence[str], _timeout: float) -> CommandResult:
        external_commands.append(tuple(argv))
        if argv[:2] == ("flatpak", "build-bundle"):
            Path(argv[-3]).write_bytes(b"verified prior content")
        return CommandResult(0, "")

    cli = FlatpakCLI(runner=flatpak, rollback_runner=capture)
    FlatpakExecutor(store, AdapterRegistry.bundled(), flatpak=cli)._save_operation(operation)
    cli.capture_rollback_bundle(operation)
    assert not installs
    assert external_commands[1][2:] == ("pull-local", str(local_repo / "repo"), PREVIOUS_COMMIT)
    assert external_commands[2][-2:] == (f"--create={full_ref}", PREVIOUS_COMMIT)
    bundle = flatpak_module._rollback_bundle_path(operation) / "previous.flatpak"
    assert bundle.stat().st_mode & 0o777 == 0o600
    assert cli.restore_rollback_bundle(operation)
    assert len(installs) == 1
    assert {"--user", "--no-pull", "--bundle", "--or-update"} <= set(installs[0])
    bundle.write_bytes(b"modified after capture")
    with pytest.raises(SteamZeroError, match="cópia de rollback Flatpak inválida"):
        cli.restore_rollback_bundle(operation)
    assert len(installs) == 1
    root = bundle.parent.parent
    interrupted = fs.ensure_private_child(root, f".{operation.operation_id}-fixture")
    other = fs.ensure_private_child(root, f".{ids.new_ulid()}-fixture")
    flatpak_module._discard_rollback_bundle(operation)
    assert not bundle.exists() and not interrupted.exists() and other.exists()


@pytest.mark.parametrize("state", ["interrupted", "missing", "external-change", "wrong-ref"])
@pytest.mark.parametrize(
    ("component", "ref"),
    [
        (JAVA, "org.prismlauncher.PrismLauncher"),
        (ANDROID, "io.mrarm.mcpelauncher"),
    ],
)
def test_minecraft_ostree_rollback_reconciles_local_deployment(
    store: StateStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    state: str,
    component: str,
    ref: str,
) -> None:
    full_ref = f"app/{ref}/x86_64/stable"
    installation = tmp_path / "flatpak"
    monkeypatch.setenv("FLATPAK_USER_DIR", str(installation))
    target = "b" * 64
    external = "c" * 64
    installed = PREVIOUS_COMMIT
    imported = False
    digest = PREVIOUS_COMMIT
    commands: list[tuple[str, ...]] = []
    operation = FlatpakOperation(
        ids.new_ulid(),
        ids.new_ulid(),
        component,
        ref,
        "flathub",
        target,
        FlatpakState(True, ref, "flathub", PREVIOUS_COMMIT),
        "rolling-back",
        "2026-12-12T00:00:00+00:00",
    )

    def flatpak(argv: Sequence[str], _timeout: float) -> CommandResult:
        nonlocal installed
        match argv[1]:
            case "list":
                content = f"{ref}\tflathub\n" if installed and "--user" in argv else ""
                return CommandResult(0, content)
            case "info" if "--show-ref" in argv:
                return CommandResult(0, full_ref)
            case "info" if "--show-location" in argv:
                return CommandResult(0, str(installation / full_ref / installed))
            case "info":
                return CommandResult(0, installed)
            case "remotes":
                return CommandResult(0, "flathub\thttps://repo.example\n")
            case "install" | "update":
                assert imported and "--no-pull" in argv
                assert argv[1] == ("install" if state == "missing" else "update")
                commands.append(tuple(argv))
                installed = PREVIOUS_COMMIT
                return CommandResult(0, "")
            case _:
                pytest.fail(f"comando Flatpak inesperado: {argv}")

    def ostree(argv: Sequence[str], _timeout: float) -> CommandResult:
        nonlocal imported, installed
        commands.append(tuple(argv))
        if argv[2] == "rev-parse":
            return CommandResult(0, PREVIOUS_COMMIT if argv[-1].startswith("flathub:") else digest)
        if "--gpg-verify" in argv:
            assert "--untrusted" in argv and argv[-1] == full_ref
            imported = True
            if state == "external-change":
                installed = external
        return CommandResult(0, "")

    cli = FlatpakCLI(runner=flatpak, rollback_runner=ostree)
    executor = FlatpakExecutor(store, AdapterRegistry.bundled(), flatpak=cli)
    executor._save_operation(operation)
    cli.capture_rollback_bundle(operation)
    directory = flatpak_module._rollback_bundle_path(operation)
    assert (directory / "ostree").is_dir()
    assert any(argv[2] == "fsck" for argv in commands)
    assert all(argv[0] == "ostree" for argv in commands)
    commands.clear()
    installed = "" if state == "missing" else target
    if state == "interrupted":
        # A importação já ocorreu antes da queda. O journal ainda exige rollback.
        imported = True
        assert cli.restore_rollback_bundle(operation)
        assert cli.restore_rollback_bundle(operation)
        assert sum(argv[0] == "flatpak" for argv in commands) == 1
    elif state == "missing":
        assert cli.restore_rollback_bundle(operation)
    elif state == "external-change":
        with pytest.raises(SteamZeroError, match="mudou enquanto a cópia era reimportada"):
            cli.restore_rollback_bundle(operation)
        assert installed == external
        assert all(argv[0] == "ostree" for argv in commands)
    else:
        digest = external
        with pytest.raises(SteamZeroError, match="cópia de rollback Flatpak inválida"):
            cli.restore_rollback_bundle(operation)
        assert not imported and installed == target


@pytest.mark.parametrize("scope", ["user", "system"])
def test_existing_flatpak_is_reused_in_its_original_scope(store: StateStore, scope: str) -> None:
    spawned: list[tuple[str, ...]] = []
    lifecycle, flatpak = lifecycle_fixture(store, JAVA, spawned=spawned)
    setattr(flatpak, scope, PREVIOUS_COMMIT)
    status = lifecycle.status(JAVA)
    assert status["origin"] == f"flatpak-{scope}"
    assert status["state"] == "installed"
    assert status["installable"] is False
    assert lifecycle.verify(JAVA)["verified"] is False
    for action in ("install", "update", "uninstall", "repair"):
        with pytest.raises(SteamZeroError, match="instalação é externa"):
            lifecycle.plan(JAVA, action)
    assert lifecycle.launch(JAVA)["status"] == "started"
    assert spawned == [("/usr/bin/flatpak", "run", f"--{scope}", flatpak.ref)]
    assert flatpak.mutations == []


@pytest.mark.parametrize(
    ("adapter", "native"), [(JAVA, "prismlauncher"), (ANDROID, "mcpelauncher-ui-qt")]
)
def test_existing_system_flatpak_supports_profiles_even_with_a_native_launcher(
    store: StateStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, adapter: str, native: str
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "profiles"))
    spawned: list[tuple[str, ...]] = []
    lifecycle, flatpak = lifecycle_fixture(store, adapter, native=native, spawned=spawned)
    flatpak.system = PREVIOUS_COMMIT
    status = lifecycle.status(adapter)
    assert status["origin"] == "flatpak-system" and status["state"] == "installed"
    profile = lifecycle.open_minecraft_profile(adapter)["profile"]
    home = MinecraftProfiles().get(adapter, profile["id"]).directory
    (argv,) = spawned
    assert {"--system", "--nofilesystem=host:reset", f"--filesystem={home}", flatpak.ref} <= set(
        argv
    )
    assert f"/usr/bin/{native}" not in argv
    assert not flatpak.mutations


@pytest.mark.parametrize(
    ("adapter", "native"),
    [(JAVA, "prismlauncher"), (JAVA, "minecraft-launcher"), (ANDROID, "mcpelauncher-ui-qt")],
)
def test_existing_native_launcher_is_reused(store: StateStore, adapter: str, native: str) -> None:
    spawned: list[tuple[str, ...]] = []
    lifecycle, flatpak = lifecycle_fixture(store, adapter, native=native, spawned=spawned)
    status = lifecycle.status(adapter)
    assert status["origin"] == "native" and status["installable"]
    for action in ("update", "uninstall", "repair"):
        with pytest.raises(SteamZeroError, match="instalação é externa"):
            lifecycle.plan(adapter, action)
    assert lifecycle.launch(adapter)["status"] == "started"
    assert spawned == [(f"/usr/bin/{native}",)]
    assert flatpak.mutations == []


def test_failed_system_flatpak_query_keeps_the_existing_native_launcher(
    store: StateStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    spawned: list[tuple[str, ...]] = []
    lifecycle, flatpak = lifecycle_fixture(store, JAVA, native="prismlauncher", spawned=spawned)
    run = flatpak.run

    def fail_system_query(argv: Sequence[str], timeout: float) -> CommandResult:
        if argv[1:4] == ("list", "--system", "--app"):
            return CommandResult(1, "", "fixture: system installation unavailable")
        return run(argv, timeout)

    monkeypatch.setattr(flatpak, "run", fail_system_query)
    status = lifecycle.status(JAVA)
    assert status["origin"] == "native" and not status["installable"]
    with pytest.raises(SteamZeroError, match="instalação é externa"):
        lifecycle.plan(JAVA)
    assert lifecycle.launch(JAVA)["status"] == "started"
    assert spawned == [("/usr/bin/prismlauncher",)]
    assert not flatpak.mutations


def test_flatpak_appearing_during_install_preflight_survives_recovery(store: StateStore) -> None:
    lifecycle, flatpak = lifecycle_fixture(store, JAVA)
    plan = lifecycle.plan(JAVA)
    flatpak.race = True
    with pytest.raises(SteamZeroError, match="já está instalado"):
        lifecycle.apply(plan.plan_id, plan.confirm_token)
    lifecycle.recover()
    assert flatpak.user == PREVIOUS_COMMIT
    assert flatpak.mutations == []
    assert lifecycle.status(JAVA)["management"] == "external"


def test_minecraft_install_does_not_update_a_flatpak_revealed_by_the_deferred_plan(
    store: StateStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    lifecycle, flatpak = lifecycle_fixture(store, JAVA, native="prismlauncher")
    plan = lifecycle.plan(JAVA)
    assert plan.action == "install"
    delegate = FlatpakExecutor.plan_install

    def observe_concurrent_deployment(executor: FlatpakExecutor, adapter_id: str):
        flatpak.user = PREVIOUS_COMMIT
        return delegate(executor, adapter_id)

    monkeypatch.setattr(FlatpakExecutor, "plan_install", observe_concurrent_deployment)
    with pytest.raises(SteamZeroError, match="deployment Flatpak mudou"):
        lifecycle.apply(plan.plan_id, plan.confirm_token)
    assert flatpak.mutations == [] and flatpak.user == PREVIOUS_COMMIT
    assert lifecycle.status(JAVA)["management"] == "external"


def test_opening_a_saved_profile_reuses_its_home_and_never_exports_credentials(
    store: StateStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "private"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setenv("FLATPAK_USER_DIR", str(tmp_path / "installed-flatpaks"))
    spawned: list[tuple[str, ...]] = []
    lifecycle, flatpak = lifecycle_fixture(store, JAVA, spawned=spawned)
    flatpak.user = PREVIOUS_COMMIT

    first = lifecycle.open_minecraft_profile(JAVA)["profile"]
    second = lifecycle.open_minecraft_profile(JAVA)["profile"]
    profiles = MinecraftProfiles()
    home = profiles.get(JAVA, first["id"]).directory
    other = profiles.get(JAVA, second["id"]).directory
    assert home != other
    assert first["accountState"] == "sign-in"
    assert spawned[0][-3:] == (flatpak.ref, "--dir", str(home / "launcher"))
    assert f"HOME={home}" in spawned[0]
    assert f"--filesystem={home}" in spawned[0]
    assert "--nofilesystem=host:reset" in spawned[0]
    assert all(str(other) not in part for part in spawned[0])
    assert f"FLATPAK_USER_DIR={tmp_path / 'installed-flatpaks'}" in spawned[0]
    assert "--unset-env=FLATPAK_USER_DIR" in spawned[0]

    accounts = home / "launcher/accounts.json"
    accounts.write_text(
        json.dumps(
            {
                "formatVersion": 3,
                "accounts": [{"type": "MSA", "profile": {"name": "Jogador1"}, "ygg": "private"}],
            }
        ),
        encoding="utf-8",
    )
    accounts.chmod(0o600)
    result = lifecycle.open_minecraft_profile(JAVA, first["id"])
    assert result["profile"] == {
        **first,
        "playerName": "Jogador1",
        "accountState": "remembered",
    }
    assert spawned[0] == spawned[2]
    assert profiles.get(JAVA, second["id"]).public_view() == second
    assert flatpak.mutations == []
    (home / ".var").symlink_to(other, target_is_directory=True)
    with pytest.raises(SteamZeroError, match="Flatpak inseguro"):
        lifecycle.open_minecraft_profile(JAVA, first["id"])
    assert len(spawned) == 3


def test_profile_rejects_symlink_and_cross_edition_selection(tmp_path: Path) -> None:
    profiles = MinecraftProfiles(tmp_path / "private")
    java = profiles.create(JAVA)
    android = profiles.create(ANDROID)
    link = java.directory.with_name(android.id)
    link.symlink_to(android.directory, target_is_directory=True)
    assert profiles.list(JAVA) == [java]
    with pytest.raises(SteamZeroError, match="indisponível"):
        profiles.get(JAVA, android.id)
    with pytest.raises(SteamZeroError, match="indisponível"):
        profiles.get(ANDROID, java.id)


def test_java_profiles_reject_shared_account_files_before_launch(
    store: StateStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "private"))
    spawned: list[tuple[str, ...]] = []
    lifecycle, flatpak = lifecycle_fixture(store, JAVA, spawned=spawned)
    flatpak.user = PREVIOUS_COMMIT
    profiles = MinecraftProfiles()
    first, second = profiles.create(JAVA), profiles.create(JAVA)
    provider = first.directory / "launcher/accounts.json"
    fs.write_atomic_text(
        provider,
        json.dumps(
            {
                "formatVersion": 3,
                "accounts": [{"type": "MSA", "profile": {"name": "Jogador1"}}],
            }
        ),
    )
    assert first.public_view()["accountState"] == "remembered"
    os.link(provider, second.directory / "launcher/accounts.json")
    for profile in (first, second):
        public = profile.public_view()
        assert public["accountState"] == "sign-in" and public["playerName"] is None
        with pytest.raises(SteamZeroError, match="Arquivo de contas do perfil Prism inseguro"):
            lifecycle.open_minecraft_profile(JAVA, profile.id)
    assert spawned == []


def test_prism_distinguishes_several_accounts_from_a_missing_login(tmp_path: Path) -> None:
    profiles = MinecraftProfiles(tmp_path / "private")
    java = profiles.create(JAVA)
    accounts = java.directory / "launcher/accounts.json"
    first = {"type": "MSA", "profile": {"name": "PrimeiraConta", "id": "a" * 32}}
    second = {
        "type": "MSA",
        "active": True,
        "profile": {"name": "SegundaConta", "id": "b" * 32},
    }
    fs.write_atomic_text(accounts, json.dumps({"formatVersion": 3, "accounts": [first, second]}))
    assert java.public_view()["accountState"] == "multiple-accounts"
    assert java.public_view()["playerName"] is None
    assert java.java_identity() == (None, None)
    with pytest.raises(SteamZeroError, match="Mantenha uma conta"):
        JavaDestination("Minecraft Java").flags(java)

    fs.write_atomic_text(accounts, json.dumps({"formatVersion": 3, "accounts": [second]}))
    assert java.public_view()["accountState"] == "remembered"
    assert java.java_identity() == ("SegundaConta", "b" * 32)
    assert profiles.create(JAVA).public_view()["accountState"] == "sign-in"


def test_prism_uses_play_access_without_requiring_permanent_ownership(tmp_path: Path) -> None:
    profiles = MinecraftProfiles(tmp_path / "private")
    first, second = profiles.create(JAVA), profiles.create(JAVA)
    destination = JavaDestination("Minecraft Java")
    records = (
        (first, "PrimeiraConta", False, "license-required"),
        (second, "SegundaConta", True, "remembered"),
    )
    for profile, name, can_play, expected in records:
        accounts = profile.directory / "launcher/accounts.json"
        account = {
            "type": "MSA",
            "msa-client-id": "fixture",
            "msa": {"refresh_token": "fixture", "exp": 1},
            "profile": {"name": name, "id": "a" * 32 if not can_play else "b" * 32},
            "entitlement": {"ownsMinecraft": False, "canPlayMinecraft": can_play},
        }
        fs.write_atomic_text(accounts, json.dumps({"formatVersion": 3, "accounts": [account]}))
        assert profile.public_view()["accountState"] == expected
    assert first.java_identity() == (None, None)
    with pytest.raises(SteamZeroError, match="acesso ao Minecraft Java"):
        destination.flags(first)
    assert "--profile=SegundaConta" in destination.flags(second)


@pytest.mark.parametrize("interrupted_file", ["prismlauncher.cfg", "mmc-pack.json"])
def test_interrupted_java_profile_creation_leaves_no_partial_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, interrupted_file: str
) -> None:
    profiles = MinecraftProfiles(tmp_path / "private")
    write = fs.write_atomic_text

    def fail_on_initial_profile(path: Path, text: str, **kwargs: int) -> None:
        if path.name == interrupted_file:
            raise OSError("fixture")
        write(path, text, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(fs, "write_atomic_text", fail_on_initial_profile)
        with pytest.raises(OSError, match="fixture"):
            profiles.create(JAVA)
        assert profiles.list(JAVA) == []
        assert list((tmp_path / "private/minecraft/profiles" / JAVA).iterdir()) == []

    profile = profiles.create(JAVA)
    assert profiles.list(JAVA) == [profile]
    assert profile.java_release("Minecraft Java") == "26.3"
    settings = profile.directory / "launcher/prismlauncher.cfg"
    assert settings.read_text().splitlines()[:3] == [
        "[General]",
        "ApplicationTheme=system",
        "IconTheme=pe_colored",
    ]
    assert not (settings.parent / "accounts.json").exists()
    settings.write_text("[General]\nApplicationTheme=dark\nIconTheme=flat_white\n")
    assert profiles.create(JAVA, reserved_id=profile.id) == profile
    assert "ApplicationTheme=dark" in settings.read_text()


def test_android_profile_uses_its_own_home_without_java_arguments(
    store: StateStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "private"))
    spawned: list[tuple[str, ...]] = []
    lifecycle, flatpak = lifecycle_fixture(store, ANDROID, spawned=spawned)
    flatpak.system = PREVIOUS_COMMIT
    profile = lifecycle.open_minecraft_profile(ANDROID)["profile"]
    assert profile["accountState"] == "provider"
    assert "--system" in spawned[0]
    assert spawned[0][-1] == flatpak.ref
    assert "--dir" not in spawned[0]


@pytest.mark.parametrize(
    "uri",
    ["minecraft://?load=Ab%2Bc%3D%3D", "minecraft://connect?serverUrl=127.0.0.1&serverPort=19132"],
)
def test_bedrock_shim_corrects_cold_uri_without_changing_other_arguments(
    tmp_path: Path, uri: str
) -> None:
    client = tmp_path / "client"
    fs.write_atomic_text(client, "#!/bin/sh\nprintf '%s\\n' \"$@\"\n", mode=0o700)
    shim = tmp_path / "shim"
    fs.write_atomic_text(
        shim,
        _BEDROCK_URI_SHIM.replace("/app/bin/mcpelauncher-client", shlex.quote(str(client))),
        mode=0o700,
    )

    def run(*argv: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            (shim, *argv),
            env={**os.environ, "STEAMZERO_BEDROCK_URI": uri},
            capture_output=True,
            text=True,
            check=False,
            timeout=2,
        )

    probe = run(uri)
    assert probe.returncode == 1 and not probe.stdout

    common = ("-dg", "/fixture/version", "--free-only", "-dd", "/fixture/game data")
    launch = run(*common[:2], "--import-file-path", uri, *common[2:])
    assert launch.returncode == 0
    assert launch.stdout.splitlines() == [*common[:2], "--uri", uri, *common[2:]]

    normal = run(*common, "--import-file-path", "/fixture/Map.mcworld")
    assert normal.returncode == 0
    assert normal.stdout.splitlines() == [*common, "--import-file-path", "/fixture/Map.mcworld"]


@pytest.mark.parametrize("mode", ["auto", "0", "1", "2"])
def test_bedrock_mode_takes_precedence_over_advanced_provider_input_settings(
    tmp_path: Path, mode: str
) -> None:
    client = tmp_path / "client"
    fs.write_atomic_text(
        client,
        """#!/bin/sh
printf '%s\n' "${MCPELAUNCHER_CLIENT_FORCED_INPUT_MODE-unset}"
printf '%s\n' "${MCPELAUNCHER_CLIENT_RAW_INPUT-unset}"
printf '%s\n' "${SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS-unset}"
printf '%s\n' "${STEAMZERO_BEDROCK_INPUT_MODE-unset}"
""",
        mode=0o700,
    )
    shim = tmp_path / "shim"
    fs.write_atomic_text(
        shim,
        _BEDROCK_URI_SHIM.replace("/app/bin/mcpelauncher-client", shlex.quote(str(client))),
        mode=0o700,
    )
    result = subprocess.run(
        (shim, "--free-only"),
        env={
            "STEAMZERO_BEDROCK_INPUT_MODE": mode,
            "STEAMZERO_BEDROCK_BACKGROUND": "1",
            "MCPELAUNCHER_CLIENT_FORCED_INPUT_MODE": "9",
            "MCPELAUNCHER_CLIENT_RAW_INPUT": "1",
            "SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS": "0",
        },
        capture_output=True,
        text=True,
        check=True,
        timeout=2,
    )
    assert result.stdout.splitlines() == [
        "unset" if mode == "auto" else mode,
        "unset",
        "1",
        "unset",
    ]
