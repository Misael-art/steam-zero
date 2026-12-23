# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit
from zipfile import ZipFile

import pytest
from PIL import Image

from steamzero.adapters import minecraft_journey, minecraft_local, minecraft_session
from steamzero.adapters.component_jobs import ComponentJobService
from steamzero.adapters.desktop_dashboard import DesktopDashboard
from steamzero.adapters.desktop_kde import LinuxDesktopContext
from steamzero.adapters.desktop_ui import DesktopControlServer
from steamzero.adapters.launcher_menu_trigger import publish_menu_endpoint, request_session_menu
from steamzero.adapters.launcher_process import terminate_child
from steamzero.adapters.launcher_ui import LauncherBridge
from steamzero.adapters.lifecycle import ComponentLifecycle
from steamzero.adapters.minecraft_frame_timing import FrameTiming, MesaFrameTiming
from steamzero.adapters.minecraft_input import InputChoice, MinecraftInputs, PreparedInput
from steamzero.adapters.minecraft_input_mods import bundled_touch_bridge
from steamzero.adapters.minecraft_journey import MinecraftJourney, minecraft_profile_summaries
from steamzero.adapters.minecraft_local import (
    BedrockLocalPlayer,
    ClientLaunch,
    LocalPlayer,
    MinecraftLocal,
)
from steamzero.adapters.minecraft_profiles import (
    JavaDestination,
    MinecraftProfile,
    MinecraftProfiles,
)
from steamzero.adapters.minecraft_tiling import KWinTiling
from steamzero.adapters.minecraft_world_snapshot import record_confirmed_save, record_pending_save
from steamzero.adapters.registry import AdapterRegistry
from steamzero.adapters.roblox_favorites import RobloxFavorites
from steamzero.core import fs, ids, net, paths
from steamzero.core.errors import SteamZeroError
from steamzero.core.state import StateStore
from steamzero.domain.desktop import ExperienceCoordinator
from steamzero.jobs.manager import JobManager
from steamzero.launcher.navigation import HomeSection

JAVA = "minecraft-java"
ANDROID = "minecraft-bedrock"


class _InstalledRuntime(ComponentLifecycle):
    def _observe_state(self, adapter_id: str) -> dict[str, Any]:
        return {"state": "installed", "origin": "flatpak", "installed": True}

    def _external_minecraft_runtime(self, adapter_id: str, observed: dict[str, Any]) -> None:
        return None


def _call(
    base: str, token: str, route: str, payload: dict[str, Any] | None = None
) -> tuple[int, dict[str, Any]]:
    address = urlsplit(base)
    assert address.scheme == "http" and address.hostname == "127.0.0.1"
    connection = HTTPConnection("127.0.0.1", address.port, timeout=5)
    try:
        connection.request(
            "POST" if payload is not None else "GET",
            route,
            json.dumps(payload).encode() if payload is not None else None,
            {"X-SteamZero-Token": token, "Content-Type": "application/json"},
        )
        with connection.getresponse() as response:
            return response.status, json.load(response)
    finally:
        connection.close()


def test_central_and_launcher_share_controls_per_private_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profiles = MinecraftProfiles()
    first = profiles.create(JAVA)
    second = profiles.create(JAVA)
    android = profiles.create(ANDROID)
    journey = MinecraftJourney()
    touch = {"mode": "touch", "deviceId": None}
    automatic = {"mode": "auto", "deviceId": None}
    first_request = {"componentId": JAVA, "profileId": first.id}
    route = "/minecraft/profile/controls"

    with StateStore(tmp_path / "central.db") as store:
        coordinator = ExperienceCoordinator(LinuxDesktopContext(which=lambda _: None), (), store)
        with DesktopControlServer(coordinator, "fixture", DesktopDashboard()) as central:
            thread = threading.Thread(target=central.serve_forever, kwargs={"poll_interval": 0.02})
            thread.start()
            try:
                url = f"http://127.0.0.1:{central.server_port}"
                update = {**first_request, "controls": touch}
                assert _call(url, "wrong", route + "/save", update)[0] == 403
                assert _call(url, central.token, route + "/save", update) == (
                    200,
                    {"status": "saved"},
                )
                assert journey.profile_view(JAVA, first.id)["controls"] == touch
                for profile in (second, android):
                    source = {"componentId": profile.component_id, "profileId": profile.id}
                    status, preferences = _call(url, central.token, route, source)
                    assert status == 200 and preferences["controls"] == automatic
                automatic_gamepad = {"mode": "gamepad", "deviceId": None}
                bedrock_request = {"componentId": ANDROID, "profileId": android.id}
                assert _call(
                    url,
                    central.token,
                    route + "/save",
                    {**bedrock_request, "controls": automatic_gamepad},
                ) == (200, {"status": "saved"})
                assert journey.profile_view(ANDROID, android.id)["controls"] == automatic_gamepad
                journey.request(
                    {"action": "controls", **first_request, "controls": automatic_gamepad}
                )
                preferences = _call(url, central.token, route, first_request)[1]
                assert preferences["controls"] == automatic_gamepad
                assert journey.profile_view(JAVA, second.id)["controls"] == automatic

                keyboard = {"mode": "keyboard-mouse", "deviceId": None}
                journey.request({"action": "controls", **first_request, "controls": keyboard})
                assert _call(url, central.token, route + "/save", first_request)[0] == 400
                assert (
                    _call(url, central.token, route + "/save", {**update, "extra": True})[0] == 400
                )
                status, preferences = _call(url, central.token, route, first_request)
                assert status == 200 and preferences["controls"] == keyboard
            finally:
                central.shutdown()
                thread.join()


def test_central_reads_match_diagnostics_without_profile_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sample = {"samples": 180, "durationNs": 3_000_000_000, "p95Ns": 18_000_000}
    player = {
        "name": "Jogador",
        "pane": 1,
        "profileId": ids.new_ulid(),
        "accountId": "private",
        "connection": "connected",
        "joinMs": 5400,
        "reconnectMs": 1600,
        "rssBytes": 258_000_000,
        "peakRssBytes": 310_000_000,
        "frameTiming": sample,
    }
    match = {
        "state": "running",
        "sessionId": ids.new_ulid(),
        "componentId": JAVA,
        "version": "26.3",
        "layout": "unavailable",
        "layoutBackend": "gamescope",
        "serverReadyMs": 1800,
        "firstPlayMs": 7200,
        "serverRssBytes": 408_000_000,
        "serverPeakRssBytes": 530_000_000,
        "players": [player],
    }
    local = MinecraftLocal()
    monkeypatch.setattr(local, "view", lambda: match)
    dashboard = DesktopDashboard()
    monkeypatch.setattr(dashboard, "_minecraft", MinecraftJourney(local=local))
    monkeypatch.setattr(
        MinecraftProfiles, "get", lambda *_: pytest.fail("diagnóstico não abre o sandbox")
    )
    route = "/minecraft/match/diagnostics"
    with StateStore(tmp_path / "central.db") as store:
        coordinator = ExperienceCoordinator(LinuxDesktopContext(which=lambda _: None), (), store)
        with DesktopControlServer(coordinator, "fixture", dashboard) as central:
            thread = threading.Thread(target=central.serve_forever, kwargs={"poll_interval": 0.02})
            thread.start()
            try:
                url = f"http://127.0.0.1:{central.server_port}"
                assert _call(url, "wrong", route)[0] == 403
                assert _call(url, central.token, route, {})[0] == 404
                code, result = _call(url, central.token, route)
                assert code == 200
                assert {key: value for key, value in result.items() if key != "players"} == {
                    key: value
                    for key, value in match.items()
                    if key not in {"sessionId", "players"}
                }
                assert result["players"] == [
                    {
                        key: value
                        for key, value in player.items()
                        if key not in {"profileId", "accountId"}
                    }
                ]
                player["connection"] = "reconnecting"
                reconnecting = _call(url, central.token, route)[1]["players"][0]
                assert "frameTiming" not in reconnecting and "reconnectMs" not in reconnecting
                assert reconnecting["joinMs"] == 5400
                assert reconnecting["pane"] == 1 and reconnecting["peakRssBytes"] == 310_000_000
            finally:
                central.shutdown()
                thread.join()


@pytest.mark.parametrize("edition", [JAVA, ANDROID])
@pytest.mark.parametrize("finished_job_state", ["succeeded", "failed", "missing"])
def test_first_account_prepares_client_then_opens_provider_once(
    edition: str, finished_job_state: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    installed = False
    job: dict[str, Any] = {}
    opened: list[tuple[str, str | None]] = []
    attempts: list[str] = []
    launch_attempts: list[str | None] = []
    service_unavailable = False
    runtime_unavailable = False
    job_ids = [ids.new_ulid(), ids.new_ulid()]
    provider_interrupted = False

    class LauncherInterrupted(BaseException):
        pass

    class Runtime:
        def status(self, adapter_id: str) -> dict[str, Any]:
            state = "installed" if adapter_id == edition and installed else "missing"
            if adapter_id == edition and runtime_unavailable:
                state = "unavailable"
            return {
                "state": state,
                "origin": "flatpak",
                "executor": "flatpak",
                "installable": True,
            }

        def plan(self, adapter_id: str, action: str) -> SimpleNamespace:
            assert (adapter_id, action) == (edition, "install")
            return SimpleNamespace(plan_id="plan", confirm_token="confirm")

    class Jobs:
        def list(self) -> list[dict[str, Any]]:
            return [job] if job else []

        def get(self, job_id: str) -> dict[str, Any] | None:
            if service_unavailable:
                raise SteamZeroError("E-SESSION-RESUME-DEGRADED")
            return job if job.get("jobId") == job_id else None

        def start(self, plan_id: str, token: str) -> dict[str, Any]:
            assert (plan_id, token) == ("plan", "confirm")
            attempts.append(plan_id)
            job.update(
                jobId=job_ids[len(attempts) - 1],
                adapterId=edition,
                action="install",
                state="running",
                progress={"current": 1, "total": 3, "unit": "bytes"},
            )
            return job

    def open_profile(component_id: str, profile_id: str | None) -> dict[str, Any]:
        launch_attempts.append(profile_id)
        if len(launch_attempts) == 1:
            raise SteamZeroError("E-COMPONENT-DEGRADED", detail="O provedor não abriu.")
        if provider_interrupted:
            raise LauncherInterrupted()
        concurrent = journey_with_persisted_preparation()
        assert concurrent.request(poll) == {
            "status": "preparing",
            "jobId": poll["jobId"],
            "progress": {"stage": "opening-in-progress"},
        }
        with pytest.raises(SteamZeroError, match="Preparação deste perfil indisponível"):
            concurrent.request({**poll, "jobId": ids.new_ulid()})
        opened.append((component_id, profile_id))
        assert profile_id is not None
        return {
            "status": "requested",
            "profile": MinecraftProfiles().get(component_id, profile_id).public_view(),
        }

    def journey_with_persisted_preparation() -> MinecraftJourney:
        service = MinecraftJourney(
            lifecycle_factory=lambda _: Runtime(),
            component_jobs=Jobs(),
            persist_preparations=True,
        )
        monkeypatch.setattr(service, "_open_profile", open_profile)
        return service

    journey = journey_with_persisted_preparation()
    bridge = LauncherBridge(
        sections=(HomeSection("library", "Biblioteca", ("fixture",)),),
        context_path=tmp_path / "context.json",
        on_launch=lambda *_: None,
        minecraft=journey,
    )
    create = {"action": "create", "componentId": edition}
    poll = {**create, "action": "prepare-profile", "jobId": job_ids[0]}
    with bridge.serving() as url:
        status, view = _call(url, bridge.token, "/minecraft")
        assert status == 200
        assert view["pendingProfilePreparation"] is None
        assert next(row for row in view["editions"] if row["id"] == edition)["canPrepare"]
        status, preparing = _call(url, bridge.token, "/minecraft", create)
        assert status == 200 and preparing["status"] == "preparing"
        assert preparing["jobId"] == job_ids[0] and preparing["progress"]["current"] == 1
        assert _call(url, bridge.token, "/minecraft")[1]["pendingProfilePreparation"] == {
            "componentId": edition,
            "jobId": job_ids[0],
            "profileId": None,
        }
        assert _call(url, bridge.token, "/minecraft", create) == (200, preparing)
        service_unavailable = True
        waiting_bridge = {
            "status": "preparing",
            "jobId": job_ids[0],
            "progress": {"stage": "waiting-bridge"},
        }
        assert _call(url, bridge.token, "/minecraft", poll) == (200, waiting_bridge)
        assert journey_with_persisted_preparation().request(create) == waiting_bridge
        assert len(attempts) == 1 and not opened
        service_unavailable = False
        assert _call(url, bridge.token, "/minecraft", poll) == (200, preparing)
        assert _call(url, bridge.token, "/minecraft", {**poll, "jobId": "unrelated"})[0] == 409
        job["state"] = "failed" if finished_job_state == "succeeded" else "cancelled"
        installed = True
        if job["state"] == "failed":
            job["errorCode"] = "E-TX-STALE-PLAN"
            assert journey_with_persisted_preparation().request(create)["jobId"] == poll["jobId"]
        status, failed = _call(url, bridge.token, "/minecraft", poll)
        assert status == 200 and failed["status"] == "preparation-failed"
        if job["state"] == "failed":
            assert failed["message"] == "O cliente mudou durante a preparação. Tente novamente."
        assert _call(url, bridge.token, "/minecraft")[1]["pendingProfilePreparation"] is None
        assert not opened

        installed = False
        job.clear()
        status, preparing = _call(url, bridge.token, "/minecraft", create)
        assert status == 200 and preparing["jobId"] == job_ids[1]
        poll["jobId"] = job_ids[1]
        installed = True
        assert _call(url, bridge.token, "/minecraft", poll) == (200, preparing)
        assert not launch_attempts
        if finished_job_state == "missing":
            job.clear()
        else:
            job["state"] = finished_job_state
        runtime_unavailable = True
        waiting = {
            "status": "preparing",
            "jobId": job_ids[1],
            "progress": {"stage": "waiting-client"},
            "message": "Aguardando confirmação da instalação do cliente.",
        }
        assert _call(url, bridge.token, "/minecraft", poll) == (200, waiting)
        assert journey_with_persisted_preparation().request(create)["jobId"] == job_ids[1]
        assert not MinecraftProfiles().list(edition)
        assert len(attempts) == 2 and not launch_attempts
        runtime_unavailable = False
        status, resumed = _call(url, bridge.token, "/minecraft", create)
        assert status == 200 and resumed["status"] == "preparing"
        assert resumed["jobId"] == preparing["jobId"]
        assert len(attempts) == 2 and not launch_attempts
        assert _call(url, bridge.token, "/minecraft", poll) == (
            200,
            {
                "status": "preparing",
                "jobId": job_ids[1],
                "progress": {"stage": "opening-interrupted"},
                "message": "O provedor não abriu.",
            },
        )
        assert _call(url, bridge.token, "/minecraft", poll)[1]["progress"] == {
            "stage": "opening-interrupted"
        }
        assert len(launch_attempts) == 1
        assert (
            _call(url, bridge.token, "/minecraft")[1]["pendingProfilePreparation"]["jobId"]
            == job_ids[1]
        )
        runtime_unavailable = True
        retried = {**poll, "retryOpening": True}
        assert _call(url, bridge.token, "/minecraft", retried) == (
            200,
            {**waiting, "progress": {"stage": "opening-interrupted"}},
        )
        assert _call(url, bridge.token, "/minecraft", poll)[1]["progress"] == {
            "stage": "opening-interrupted"
        }
        assert len(launch_attempts) == 1
        runtime_unavailable = False

    provider_interrupted = True
    with pytest.raises(LauncherInterrupted):
        journey_with_persisted_preparation().request({**poll, "retryOpening": True})
    provider_interrupted = False
    reopened = journey_with_persisted_preparation()
    profiles = MinecraftProfiles().list(edition)
    assert len(profiles) == 1
    assert reopened.view()["pendingProfilePreparation"] == {
        "componentId": edition,
        "jobId": job_ids[1],
        "profileId": profiles[0].id,
    }
    assert reopened.request(poll)["progress"] == {"stage": "opening-interrupted"}
    assert not opened
    journal = tmp_path / "state/steamzero/minecraft-destinations/launcher-preparation.json"
    assert journal.stat().st_mode & 0o777 == 0o600
    assert set(json.loads(journal.read_text())["editions"][edition]) == {
        "jobId",
        "profileId",
        "createdProfileId",
        "opening",
    }
    service_unavailable = True
    assert reopened.request(create) == {
        "status": "preparing",
        "jobId": job_ids[1],
        "progress": {"stage": "opening-interrupted"},
    }
    confirmation = {"status": "requested", "profile": profiles[0].public_view()}
    assert reopened.request({**poll, "retryOpening": True}) == confirmation
    assert reopened.request(poll) == confirmation
    following = journey_with_persisted_preparation()
    assert following.view()["pendingProfilePreparation"] is None
    assert following.request(poll) == confirmation
    assert following.request({**poll, "retryOpening": True}) == confirmation
    if edition == JAVA:
        _prism_fixture(profiles[0], name="UpdatedPlayer")
        observed = journey_with_persisted_preparation().request(poll)
        assert observed["profile"] == {
            **confirmation["profile"],
            "playerName": "UpdatedPlayer",
            "accountState": "remembered",
        }
    profiles[0].directory.rename(tmp_path / "profile-removed")
    assert journey_with_persisted_preparation().request(poll) == {"status": "requested"}
    assert json.loads(journal.read_text())["editions"][edition]["opened"] is True
    assert launch_attempts == [profiles[0].id] * 3
    assert opened == [(edition, profiles[0].id)] and len(attempts) == 2


def _prism_fixture(profile: MinecraftProfile, *, name: str) -> Path:
    home = profile.directory / "launcher"
    account_file = home / "accounts.json"
    account_file.write_text(
        json.dumps(
            {
                "formatVersion": 3,
                "accounts": [
                    {
                        "type": "MSA",
                        "profile": {
                            "name": name,
                            "id": hashlib.sha256(name.encode()).hexdigest()[:32],
                        },
                        "msa-client-id": "fixture",
                        "msa": {"refresh_token": "private"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    account_file.chmod(0o600)
    game = home / "instances" / "Instância A" / ".minecraft" / "saves" / "Meu Mundo"
    game.mkdir(parents=True)
    (game / "level.dat").touch()
    (game.parents[2] / "instance.cfg").touch()
    _set_minecraft_version(game, "26.1")
    return game


def _set_minecraft_version(world: Path, version: str) -> None:
    (world.parents[2] / "mmc-pack.json").write_text(
        json.dumps({"components": [{"uid": "net.minecraft", "version": version}]}), encoding="utf-8"
    )


@pytest.mark.parametrize("edition", [JAVA, ANDROID])
def test_minecraft_retries_a_reverted_download_without_losing_the_profile_request(
    edition: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    initial_id, replacement_id = ids.new_ulid(), ids.new_ulid()
    jobs: dict[str, dict[str, Any]] = {}
    started: list[str] = []
    retries: list[str] = []
    opened: list[str] = []
    installed = False
    lost_retry_reply = True

    class Runtime:
        def status(self, adapter_id: str) -> dict[str, Any]:
            assert adapter_id == edition
            return {
                "state": "installed" if installed else "missing",
                "origin": "flatpak",
                "executor": "flatpak",
                "installable": True,
            }

        def plan(self, adapter_id: str, action: str) -> SimpleNamespace:
            assert (adapter_id, action) == (edition, "install")
            return SimpleNamespace(plan_id="plan", confirm_token="confirm")

    class Jobs:
        def get(self, job_id: str) -> dict[str, Any] | None:
            return jobs.get(job_id)

        def list(self) -> list[dict[str, Any]]:
            return list(jobs.values())

        def start(self, plan_id: str, token: str) -> dict[str, Any]:
            assert (plan_id, token) == ("plan", "confirm")
            started.append(plan_id)
            job = {
                "jobId": initial_id,
                "state": "running",
                "adapterId": edition,
                "action": "install",
            }
            jobs[initial_id] = job
            return job

        def retry(self, job_id: str) -> dict[str, Any]:
            assert job_id == initial_id
            retries.append(job_id)
            job = {
                **jobs[job_id],
                "jobId": replacement_id,
                "retryOfJobId": job_id,
                "state": "running",
                "rawState": "running",
                "errorCode": None,
                "progress": {"stage": "downloading", "current": 2, "total": 3},
            }
            jobs[replacement_id] = job
            return job

    owner = MinecraftJourney(
        local=MinecraftLocal(), lifecycle_factory=lambda _: Runtime(), component_jobs=Jobs()
    )

    def open_profile(component_id: str, profile_id: str) -> dict[str, Any]:
        opened.append(profile_id)
        return {
            "status": "requested",
            "profile": MinecraftProfiles().get(component_id, profile_id).public_view(),
        }

    def remote_call(payload, **_):
        nonlocal lost_retry_reply
        result = owner.runtime_preparation(payload)
        if payload["action"] == "retry-runtime" and lost_retry_reply:
            lost_retry_reply = False
            raise TimeoutError("fixture: confirmação da nova tarefa se perdeu")
        return result

    def client() -> MinecraftJourney:
        service = MinecraftJourney(persist_preparations=True)
        monkeypatch.setattr(service, "_lifecycle_factory", lambda _: Runtime())
        monkeypatch.setattr(service, "_open_profile", open_profile)
        monkeypatch.setattr(service._remote, "_ensure_owner", lambda: None)
        monkeypatch.setattr(service._remote, "_call", remote_call)
        return service

    create = {"action": "create", "componentId": edition}
    poll = {**create, "action": "prepare-profile", "jobId": initial_id}
    launcher = client()
    assert launcher.request(create)["jobId"] == initial_id
    jobs[initial_id].update(state="failed", rawState="rolled-back", errorCode="E-NET-TIMEOUT")
    assert client().request(create)["jobId"] == initial_id
    assert launcher.request(poll)["progress"] == {"stage": "waiting-bridge"}
    assert retries == [initial_id]
    assert client().request(poll) == {
        "status": "preparing",
        "jobId": initial_id,
        "progress": {"stage": "retrying-download"},
    }
    assert client().request(poll) == {
        "status": "preparing",
        "jobId": initial_id,
        "progress": jobs[replacement_id]["progress"],
    }
    assert retries == [initial_id] and started == ["plan"] and not opened
    if edition == JAVA:
        jobs[replacement_id].update(state="succeeded", rawState="completed")
        installed = True
        ready = client().request(poll)
        assert ready["status"] == "requested" and opened == [ready["profile"]["id"]]
        assert client().request(poll) == ready
    else:
        jobs[replacement_id].update(
            state="failed", rawState="rolled-back", errorCode="E-NET-OFFLINE"
        )
        assert client().request(poll)["status"] == "preparation-failed"
        assert not opened
    assert client().pending_profile_preparation() is None
    assert retries == [initial_id] and started == ["plan"]


@pytest.mark.parametrize("edition", [JAVA, ANDROID])
@pytest.mark.parametrize("completed_before_reopen", [False, True])
def test_lost_first_install_reply_recovers_requested_profile_after_reopening(
    edition: str, completed_before_reopen: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    profile = MinecraftProfiles().create(edition)
    install_id = ids.new_ulid()
    job = {"jobId": install_id, "adapterId": edition, "action": "install", "state": "running"}
    install_starts = []
    opened = []
    installed = False

    def launch_game(component_id, profile_id):
        opened.append(profile_id)
        return {
            "status": "requested",
            "profile": MinecraftProfiles().get(component_id, profile_id).public_view(),
        }

    def prepare_runtime(component_id, *, job_id=None, retry=False):
        assert component_id == edition and not retry
        if job_id is not None:
            assert job_id == install_id
            return job
        if not install_starts:
            install_starts.append(install_id)
            raise SteamZeroError("E-SESSION-RESUME-DEGRADED", detail="Resposta inicial perdida.")
        return {"state": "available"} if installed else job

    def launcher():
        journey = MinecraftJourney(persist_preparations=True)
        monkeypatch.setattr(journey._remote, "active_preparation", lambda _: None)
        monkeypatch.setattr(journey._remote, "preparation", prepare_runtime)
        monkeypatch.setattr(journey, "_open_profile", launch_game)
        monkeypatch.setattr(
            journey,
            "_profile_runtime_status",
            lambda _: {
                "state": "installed" if installed else "missing",
                "origin": "flatpak",
                "executor": "flatpak",
                "installable": not installed,
            },
        )
        return journey

    request = {"action": "open", "componentId": edition, "profileId": profile.id}
    first = launcher().request(request)
    assert first["status"] == "preparing" and first["progress"]["stage"] == "waiting-bridge"
    assert launcher().pending_profile_preparation() == {
        "componentId": edition,
        "jobId": first["jobId"],
        "profileId": profile.id,
    }
    poll = {"action": "prepare-profile", "componentId": edition, "jobId": first["jobId"]}
    if not completed_before_reopen:
        assert launcher().request(poll)["jobId"] == first["jobId"]
    installed = True
    job["state"] = "succeeded"
    ready = launcher().request(poll)
    assert ready["status"] == "requested" and ready["profile"]["id"] == profile.id
    assert launcher().request(poll)["status"] == "requested"
    assert install_starts == [install_id] and opened == [profile.id]


@pytest.mark.parametrize("edition", [JAVA, ANDROID])
def test_restarted_owner_discovers_install_before_client_activation(
    edition: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    installed = False
    starts: list[str] = []

    class Runtime:
        def status(self, component_id: str) -> dict[str, Any]:
            available = installed and component_id == edition
            return {
                "state": "installed" if available else "missing",
                "origin": "flatpak",
                "executor": "flatpak",
                "installable": not available,
            }

        def plan(self, component_id: str, action: str) -> SimpleNamespace:
            assert (component_id, action) == (edition, "install")
            return SimpleNamespace(plan_id="plan", confirm_token="confirm")

        def validate_apply(self, plan_id: str, confirm_token: str) -> dict[str, str]:
            assert (plan_id, confirm_token) == ("plan", "confirm")
            return {"adapterId": edition, "action": "install", "executor": "flatpak"}

        def recover(self) -> list[dict[str, Any]]:
            return []

    def owner() -> MinecraftJourney:
        jobs = ComponentJobService(lifecycle_factory=lambda _: Runtime())
        monkeypatch.setattr(jobs, "_start_background", starts.append)
        return MinecraftJourney(lifecycle_factory=lambda _: Runtime(), component_jobs=jobs)

    original = owner().runtime_preparation({"action": "prepare-runtime", "componentId": edition})
    job_id = original["jobId"]
    assert original["state"] == "queued"
    installed = True

    launcher = MinecraftJourney(persist_preparations=True)
    monkeypatch.setattr(launcher, "_lifecycle_factory", lambda _: Runtime())
    monkeypatch.setattr(launcher._remote, "active_preparation", lambda _: None)
    row = next(item for item in launcher.view()["editions"] if item["id"] == edition)
    assert row["preparing"] and not row["available"]
    central = DesktopDashboard()
    monkeypatch.setattr(central, "_minecraft", launcher)
    manifest = AdapterRegistry.bundled().get(edition)
    row = central._component_row(manifest, Runtime(), conflicts=False)
    assert row["profilesPreparing"] and not row["profilesAvailable"]
    with pytest.raises(SteamZeroError, match="Aguarde a verificação"):
        launcher._open(edition, choice=InputChoice("keyboard-mouse"))
    local_start = {
        "action": "local-start",
        "componentId": edition,
        "profileId": ids.new_ulid(),
        "acceptLicense": True,
        "splitScreen": True,
    }
    if edition == JAVA:
        local_start["instance"] = "Fabric"
    with pytest.raises(SteamZeroError, match="Aguarde a verificação"):
        launcher.request(local_start)
    assert launcher.request({"action": "create", "componentId": edition})["jobId"] == job_id
    assert starts == [job_id]
    assert not MinecraftProfiles().list(edition)

    restarted = owner()
    assert (
        restarted.runtime_preparation(
            {"action": "active-runtime-preparation", "componentId": edition}
        )
        == original
    )
    assert (
        restarted.runtime_preparation({"action": "prepare-runtime", "componentId": edition})
        == original
    )
    assert restarted.has_runtime_preparation()

    monkeypatch.setattr(
        launcher._remote, "_call", lambda payload, **_: restarted.runtime_preparation(payload)
    )
    monkeypatch.setattr(launcher._remote, "_ensure_owner", lambda: None)
    assert launcher.request({"action": "create", "componentId": edition})["jobId"] == job_id
    assert (
        launcher.request({"action": "prepare-profile", "componentId": edition, "jobId": job_id})[
            "status"
        ]
        == "preparing"
    )
    assert starts == [job_id, job_id]
    assert not MinecraftProfiles().list(edition)


@pytest.mark.parametrize(
    ("edition", "worker_state", "replacement_state"),
    [(JAVA, "running", "completed"), (ANDROID, "running", "running"), (JAVA, "cancelling", None)],
)
def test_minecraft_recovers_only_unintentionally_interrupted_installation(
    edition: str,
    worker_state: str,
    replacement_state: str | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    installed = False
    retried: list[str] = []
    metadata = {"adapterId": edition, "action": "install", "executor": "flatpak"}

    class Runtime:
        def status(self, component_id: str) -> dict[str, Any]:
            return {
                "state": "installed" if installed else "missing",
                "origin": "flatpak",
                "executor": "flatpak",
                "installable": True,
            }

        def plan(self, component_id: str, action: str) -> SimpleNamespace:
            return SimpleNamespace(plan_id="original", confirm_token="confirm")

        def validate_apply(self, plan_id: str, confirm_token: str) -> dict[str, str]:
            return metadata

        def recover(self) -> list[dict[str, Any]]:
            return []

        def _apply_status(self, plan_id: str) -> str:
            return "aborted"

        def _abort_apply(self, plan_id: str) -> None:
            assert plan_id in {"original", "replacement"}

        def _retry_apply(self, plan_id: str) -> dict[str, str]:
            retried.append(plan_id)
            return {**metadata, "planId": "replacement"}

    def service() -> MinecraftJourney:
        jobs = ComponentJobService(lifecycle_factory=lambda _: Runtime())
        monkeypatch.setattr(jobs, "_start_background", lambda _identifier: None)
        journey = MinecraftJourney(
            lifecycle_factory=lambda _: Runtime(), component_jobs=jobs, persist_preparations=True
        )
        monkeypatch.setattr(
            journey,
            "_open_profile",
            lambda component_id, identifier: {
                "status": "requested",
                "profile": MinecraftProfiles().get(component_id, identifier).public_view(),
            },
        )
        return journey

    create = {"action": "create", "componentId": edition}
    original = service().request(create)
    poll = {**create, "action": "prepare-profile", "jobId": original["jobId"]}
    with StateStore() as store:
        worker = JobManager(store).get(original["jobId"])
        assert worker is not None
        worker.state = worker_state
        store.save_job(worker.to_row())

    recovered = service().request(poll)
    if worker_state == "cancelling":
        assert recovered == {
            "status": "preparation-failed",
            "message": "A preparação foi cancelada.",
        }
        assert retried == []
        return
    assert recovered == {
        "status": "preparing",
        "jobId": original["jobId"],
        "progress": {"stage": "retrying-download"},
    }
    with StateStore() as store:
        [replacement] = JobManager(store).list_jobs(states=["queued"])
        assert replacement_state is not None
        replacement.state = replacement_state
        store.save_job(replacement.to_row())
    if replacement_state == "running":
        assert service().request(poll) == {
            "status": "preparation-failed",
            "message": "A preparação foi interrompida. Você pode tentar de novo.",
        }
        assert retried == ["original"]
        assert not MinecraftProfiles().list(edition)
        return
    installed = True
    opened = service().request(poll)
    assert opened["status"] == "requested"
    assert retried == ["original"]
    [profile] = MinecraftProfiles().list(edition)
    assert profile.id == opened["profile"]["id"]


@pytest.mark.parametrize("edition", [JAVA, ANDROID])
@pytest.mark.parametrize("result", ["updated", "rolled-back", "cancelled", "external-change"])
def test_profile_requested_during_client_update_waits_for_same_job(
    edition: str, result: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    profile = MinecraftProfiles().create(edition)
    job_id = ids.new_ulid()
    job = {
        "jobId": job_id,
        "adapterId": edition,
        "action": "update",
        "state": "running",
        "progress": {"stage": "smoke"},
    }
    opened: list[str] = []
    started: list[str] = []
    available: dict[str, Any] = {
        "state": "unavailable",
        "origin": "flatpak",
        "executor": "flatpak",
        "installable": False,
    }

    class Jobs:
        def list(self) -> list[dict[str, Any]]:
            return [job]

        def get(self, identifier: str) -> dict[str, Any] | None:
            return job if identifier == job_id else None

    owner = MinecraftJourney(component_jobs=Jobs())  # type: ignore[arg-type]

    def open_profile(component_id: str, identifier: str) -> dict[str, Any]:
        assert component_id == edition
        opened.append(identifier)
        return {"status": "requested", "profile": profile.public_view()}

    def start_runtime(component_id: str) -> dict[str, Any]:
        started.append(component_id)
        raise AssertionError("already waiting for a managed client update")

    def client() -> MinecraftJourney:
        journey = MinecraftJourney(persist_preparations=True)
        monkeypatch.setattr(journey._remote, "_ensure_owner", lambda: None)
        monkeypatch.setattr(
            journey._remote, "_call", lambda payload, **_: owner.runtime_preparation(payload)
        )
        monkeypatch.setattr(journey, "_profile_runtime_status", lambda _: available)
        monkeypatch.setattr(journey, "_open_profile", open_profile)
        return journey

    monkeypatch.setattr(owner, "_start_runtime_job", start_runtime)
    opening = {"action": "open", "componentId": edition, "profileId": profile.id}
    poll = {"action": "prepare-profile", "componentId": edition, "jobId": job_id}
    pending = {"status": "preparing", "jobId": job_id, "progress": job["progress"]}
    assert client().request(opening) == pending
    assert client().request(poll) == pending
    assert opened == []
    if result == "updated":
        job.update(state="succeeded", rawState="completed")
        available["state"] = "installed"
    elif result == "rolled-back":
        job.update(state="failed", rawState="rolled-back", errorCode="E-NET-OFFLINE")
        available["state"] = "outdated"
    elif result == "cancelled":
        job.update(state="cancelled", rawState="cancelled")
        available["state"] = "outdated"
    else:
        job.update(state="failed", rawState="rolled-back", errorCode="E-TX-STALE-PLAN")
        available["state"] = "outdated"

    assert client().request(opening)["jobId"] == job_id
    outcome = client().request(poll)
    if result == "external-change":
        assert outcome["status"] == "preparation-failed"
        assert opened == []
    else:
        assert outcome == {"status": "requested", "profile": profile.public_view()}
        assert client().request(poll) == outcome
        assert opened == [profile.id]
    assert not started
    assert client().pending_profile_preparation() is None


def test_profile_can_open_during_preparation_timeout_with_an_installed_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    profile = MinecraftProfiles().create(JAVA)
    service = MinecraftJourney(persist_preparations=True)
    launches = []

    def spawn(argv: Sequence[str]) -> int:
        launches.append(tuple(argv))
        return 246

    monkeypatch.setattr(
        service,
        "_lifecycle_factory",
        lambda store: _InstalledRuntime(
            store, AdapterRegistry.bundled(), which=lambda _: "/usr/bin/flatpak", spawn=spawn
        ),
    )

    def timed_out(*args: object, **kwargs: object) -> dict[str, Any]:
        raise TimeoutError("serviço indisponível")

    monkeypatch.setattr(service._remote, "_call", timed_out)
    request = {"action": "open", "componentId": JAVA, "profileId": profile.id}
    result = service.request(request)
    assert result["status"] == "requested" and result["profile"]["id"] == profile.id
    assert len(launches) == 1 and f"HOME={profile.directory}" in launches[0]

    monkeypatch.setattr(service, "_profile_runtime_status", lambda _: {"state": "unknown"})
    with pytest.raises(SteamZeroError, match="O serviço de preparação do Minecraft não respondeu"):
        service.request(request)
    assert len(launches) == 1


def test_installed_client_retries_opening_the_same_new_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    attempts = []

    def spawn(argv: Sequence[str]) -> int:
        attempts.append(tuple(argv))
        if len(attempts) == 1:
            raise OSError("cliente indisponível")
        return 246

    def journey() -> MinecraftJourney:
        return MinecraftJourney(
            lifecycle_factory=lambda store: _InstalledRuntime(
                store, AdapterRegistry.bundled(), which=lambda _: "/usr/bin/flatpak", spawn=spawn
            ),
            persist_preparations=True,
        )

    create = {"action": "create", "componentId": JAVA}
    first = journey().request(create)
    assert first["progress"] == {"stage": "opening-interrupted"}
    (profile,) = MinecraftProfiles().list(JAVA)
    assert journey().request(create)["jobId"] == first["jobId"]
    poll = {**create, "action": "prepare-profile", "jobId": first["jobId"]}
    assert journey().request(poll)["progress"] == first["progress"]
    assert len(attempts) == 1
    reopened = journey().request({**poll, "retryOpening": True})
    assert reopened["status"] == "requested" and reopened["profile"]["id"] == profile.id
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    assert MinecraftProfiles().list(JAVA) == [profile]


def test_installed_client_recovers_profile_creation_without_reserving_another_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    reservations: list[str | None] = []
    launches: list[tuple[str, ...]] = []
    create_profile = MinecraftProfiles.create

    def interrupted_create(
        profiles: MinecraftProfiles, component_id: str, *, reserved_id: str | None = None
    ) -> MinecraftProfile:
        reservations.append(reserved_id)
        if len(reservations) == 1:
            raise OSError("escrita temporariamente indisponível")
        return create_profile(profiles, component_id, reserved_id=reserved_id)

    monkeypatch.setattr(MinecraftProfiles, "create", interrupted_create)

    def spawn(argv: Sequence[str]) -> int:
        launches.append(tuple(argv))
        return 246

    def journey() -> MinecraftJourney:
        return MinecraftJourney(
            lifecycle_factory=lambda store: _InstalledRuntime(
                store, AdapterRegistry.bundled(), which=lambda _: "/usr/bin/flatpak", spawn=spawn
            ),
            persist_preparations=True,
        )

    opening = journey().request({"action": "create", "componentId": JAVA})
    assert opening["progress"] == {"stage": "opening-interrupted"}
    assert "preparar o perfil da conta" in opening["message"]
    assert not launches and MinecraftProfiles().list(JAVA) == []
    poll = {"action": "prepare-profile", "componentId": JAVA, "jobId": opening["jobId"]}
    assert journey().request(poll)["progress"] == opening["progress"]
    assert len(reservations) == 1

    opened = journey().request({**poll, "retryOpening": True})
    assert opened["status"] == "requested"
    (profile,) = MinecraftProfiles().list(JAVA)
    assert reservations == [profile.id, profile.id]
    assert opened["profile"]["id"] == profile.id
    assert len(launches) == 1 and f"HOME={profile.directory}" in launches[0]


def test_shared_client_only_exposes_its_own_companion_channel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    profiles = MinecraftProfiles()
    player, guest = profiles.create(JAVA), profiles.create(JAVA)
    _prism_fixture(player, name="HostUser")
    _prism_fixture(guest, name="GuestUser")
    companion = bundled_touch_bridge()
    assert companion is not None
    flag = f"--filesystem={companion}:ro"
    keyboard_detected = True
    expected_mode = "keyboard-mouse"
    expected_bridge_touch = True

    def package(
        release: str,
        _mods: frozenset[str],
        *,
        mode: str,
        download: bool,
        bridge: Path,
        bridge_touch: bool = True,
    ) -> tuple[str, ...]:
        assert release == "26.3" and mode == expected_mode
        assert not download and bridge == companion and bridge_touch == expected_bridge_touch
        return (flag,)

    monkeypatch.setattr(minecraft_journey, "managed_input_flags", package)
    inputs = MinecraftInputs()
    monkeypatch.setattr(inputs, "_devices", lambda: [])
    monkeypatch.setattr(
        inputs,
        "view",
        lambda: {
            "wayland": True,
            "touchDetected": True,
            "keyboardDetected": keyboard_detected,
            "pointerDetected": False,
        },
    )
    journey = MinecraftJourney(
        inputs=inputs,
        lifecycle_factory=lambda store: _InstalledRuntime(
            store, AdapterRegistry.bundled(), which=lambda _: "/usr/bin/flatpak"
        ),
    )
    local = journey._local_player(player, "Minecraft Java")
    without_gamepad = local
    destination = JavaDestination("Minecraft Java", "server", "127.0.0.1:25565")
    with local.command(destination, ids.new_ulid()) as launch:
        assert launch.mode == "auto" and launch.auto_keyboard
        assert launch.touch is not None and flag in launch.argv
        directory = launch.touch.directory
        assert directory.parent == player.directory and directory.is_dir()
        assert f"--env=STEAMZERO_TOUCH_CHANNEL={directory}" in launch.argv
        assert f"--env=STEAMZERO_FRAME_CHANNEL={directory}" in launch.argv
        assert launch.frame_channel == launch.touch
        assert launch.desktop_input == launch.touch
        assert f"--env=STEAMZERO_DESKTOP_INPUT_CHANNEL={directory}" in launch.argv
        assert "--env=STEAMZERO_DESKTOP_INPUT_INITIAL=allow" in launch.argv
        assert "--env=STEAMZERO_TOUCH_INITIAL=disable" in launch.argv
        assert not list(guest.directory.glob(".touch-*"))
    assert not directory.exists()
    assert local.command_for_mode is not None
    remembered_pad = "a" * 24
    with local.command_for_mode(
        destination, ids.new_ulid(), InputChoice("auto", remembered_pad)
    ) as launch:
        assert launch.auto_keyboard and launch.device_id == remembered_pad
    expected_mode = "touch"
    with local.command_for_mode(destination, ids.new_ulid(), InputChoice("touch")) as reconnect:
        assert reconnect.mode == "touch" and reconnect.touch is not None
        assert "--env=STEAMZERO_TOUCH_INITIAL=enable" in reconnect.argv
        assert "--env=STEAMZERO_DESKTOP_INPUT_INITIAL=allow" in reconnect.argv
    keyboard_detected = False
    with local.command_for_mode(destination, ids.new_ulid(), InputChoice()) as launch:
        assert launch.mode == "auto" and launch.auto_touch and not launch.auto_keyboard
        assert "--env=STEAMZERO_TOUCH_INITIAL=enable" in launch.argv
        assert "--env=STEAMZERO_DESKTOP_INPUT_INITIAL=allow" in launch.argv
    background = "--env=STEAMZERO_GAMEPAD_BACKGROUND=1"
    monkeypatch.setattr(minecraft_journey, "bridge_supports_background_gamepad", lambda _: True)
    monkeypatch.setattr(inputs, "view", lambda: {"wayland": True, "touchDetected": False})
    monkeypatch.setattr(inputs, "_devices", lambda: [{"id": "a" * 24}])
    monkeypatch.setattr(
        inputs,
        "_prepare_gamepad",
        lambda identity, _nodes: PreparedInput("gamepad", ("--device=input",), device_id=identity),
    )
    expected_mode = "gamepad"
    expected_bridge_touch = False

    gameplay: list[bool] = []

    @contextmanager
    def reserved(controls, _session_id, **_opts):
        yield controls, SimpleNamespace(set_gameplay=gameplay.append)

    @contextmanager
    def unavailable(controls, _session_id, **_opts):
        yield controls, None

    monkeypatch.setattr(inputs, "local_gamepad", unavailable)
    local = journey._local_player(player, "Minecraft Java")
    with local.command(destination, ids.new_ulid()) as launch:
        assert background not in launch.argv and launch.touch is None
    monkeypatch.setattr(inputs, "local_gamepad", reserved)
    assert without_gamepad.command_for_mode is not None
    with without_gamepad.command_for_mode(
        destination, ids.new_ulid(), InputChoice("auto", remembered_pad)
    ) as launch:
        assert launch.mode == "auto" and not launch.auto_keyboard
        assert launch.device_id == remembered_pad and launch.relay is not None
    with without_gamepad.command_for_mode(
        destination, ids.new_ulid(), InputChoice("gamepad", "a" * 24)
    ) as launch:
        assert launch.mode == "gamepad" and launch.device_id == "a" * 24
    with local.command(destination, ids.new_ulid()) as launch:
        assert background in launch.argv and flag in launch.argv and launch.touch is None
        assert launch.frame_channel is not None and launch.frame_channel.directory.is_dir()
        assert f"--env=STEAMZERO_FRAME_CHANNEL={launch.frame_channel.directory}" in launch.argv
        assert launch.mode == "auto"
        assert "--env=STEAMZERO_DESKTOP_INPUT_INITIAL=block" in launch.argv

    expected_bridge_touch = True
    monkeypatch.setattr(
        inputs,
        "view",
        lambda: {
            "wayland": True,
            "touchDetected": True,
            "keyboardDetected": True,
            "pointerDetected": False,
        },
    )
    local = journey._local_player(player, "Minecraft Java")
    assert local.command_for_mode is not None
    with local.command_for_mode(
        destination, ids.new_ulid(), InputChoice("touch", "a" * 24)
    ) as launch:
        assert launch.mode == "touch" and launch.device_id == "a" * 24
        assert "--env=STEAMZERO_TOUCH_INITIAL=enable" in launch.argv
    assert gameplay == [False]


def test_bedrock_lists_pending_shared_copy_even_without_the_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    profiles = MinecraftProfiles()
    owner, guest = profiles.create(ANDROID), profiles.create(ANDROID)
    copies = paths.data_home() / "minecraft-bedrock-worlds" / owner.id / "imports"
    for directory in (copies.parent.parent, copies.parent, copies):
        directory.mkdir(mode=0o700)
    for level_id in ("Ab+c==", "Incomplete"):
        saved = copies / level_id
        world = saved / "worlds/world"
        for directory in (saved, world.parent, world, world / "db"):
            directory.mkdir(mode=0o700)
        (world / "level.dat").write_text("metadata")
        (world / "levelname.txt").write_text("Mundo recuperado")
        if level_id == "Ab+c==":
            (world / "db/CURRENT").write_text("MANIFEST-000001\n")
            (world / "db/MANIFEST-000001").write_text("fixture")
            record_pending_save(saved)

    journey = MinecraftJourney()
    state = journey.profile_view(ANDROID, owner.id)
    assert state["bedrockWorlds"] == [] and state["bedrockSharedRecent"] is None
    assert state["sharedCopies"] == [{"sourceWorld": "Ab+c==", "name": "Mundo recuperado"}]
    assert journey.profile_view(ANDROID, guest.id)["sharedCopies"] == []


def test_launcher_resumes_only_the_saved_shared_world_of_the_selected_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    profiles = MinecraftProfiles()
    owner, guest = profiles.create(JAVA), profiles.create(JAVA)
    world = _prism_fixture(owner, name="HostUser")
    _prism_fixture(guest, name="GuestUser")
    instance = world.parents[2].name
    identity = hashlib.sha256(instance.encode()).hexdigest()[:32]
    directory = paths.data_home()
    for segment in ("minecraft-worlds", owner.id, identity, "26.1", "world"):
        directory /= segment
        directory.mkdir(mode=0o700)
    level = directory / "level.dat"
    level.write_bytes(b"fixture")
    expected = {"instance": instance, "version": "26.1"}
    journey = MinecraftJourney()
    outgoing = []

    def request(payload: dict[str, Any]) -> dict[str, Any]:
        outgoing.append(payload)
        return {"state": "starting", "componentId": JAVA, "hostProfileId": owner.id}

    monkeypatch.setattr(journey._remote, "request", request)
    assert journey.profile_view(JAVA, owner.id)["sharedRecent"] == expected
    assert journey.profile_view(JAVA, guest.id)["sharedRecent"] is None
    command = {
        "action": "local-start",
        "componentId": JAVA,
        "profileId": owner.id,
        "instance": instance,
        "resumeVersion": "26.1",
        "acceptLicense": False,
        "splitScreen": True,
    }
    assert journey.request(command)["state"] == "starting"
    assert journey.view()["preferredProfile"] == {"componentId": JAVA, "profileId": owner.id}
    assert outgoing == [command]
    with pytest.raises(SteamZeroError, match="salvo indisponível"):
        journey.request({**command, "profileId": guest.id})
    _set_minecraft_version(world, "26.2")
    assert journey.profile_view(JAVA, owner.id)["sharedRecent"] is None
    with pytest.raises(SteamZeroError, match="instância do mundo compartilhado mudou"):
        journey.request(command)
    _set_minecraft_version(world, "26.1")
    level.unlink()
    level.symlink_to(world / "level.dat")
    assert journey.profile_view(JAVA, owner.id)["sharedRecent"] is None
    with pytest.raises(SteamZeroError, match="salvo indisponível"):
        journey.request(command)
    assert outgoing == [command]
    copy = {key: value for key, value in command.items() if key != "resumeVersion"}
    copy["sourceWorld"] = "Meu Mundo"
    assert journey.request(copy)["state"] == "starting"
    assert outgoing[-1] == copy
    join = {
        "action": "local-join",
        "componentId": JAVA,
        "profileId": guest.id,
        "instance": instance,
        "sessionId": ids.new_ulid(),
    }
    assert journey.request(join)["hostProfileId"] == owner.id
    assert MinecraftJourney().view()["preferredProfile"] == {
        "componentId": JAVA,
        "profileId": owner.id,
    }
    with pytest.raises(SteamZeroError, match="Destino Minecraft Java inválido"):
        journey.request({**copy, "sourceWorld": "../outro"})
    imported = directory.parent / "imports"
    for segment in ("", "Meu Mundo", "world"):
        imported /= segment
        imported.mkdir(mode=0o700)
    (imported / "level.dat").write_bytes(b"shared copy")
    record_pending_save(imported.parent)
    assert journey.profile_view(JAVA, owner.id)["sharedRecent"] is None
    assert journey.profile_view(JAVA, owner.id)["sharedCopies"] == [
        {"instance": instance, "sourceWorld": "Meu Mundo", "name": "Meu Mundo"}
    ]
    assert journey.profile_view(JAVA, guest.id)["sharedCopies"] == []
    assert journey.request({**command, "sourceWorld": "Meu Mundo"})["state"] == "starting"
    record_confirmed_save(imported.parent)
    assert journey.profile_view(JAVA, owner.id)["sharedRecent"] == {
        **expected,
        "sourceWorld": "Meu Mundo",
    }
    assert journey.request({**command, "sourceWorld": "Meu Mundo"})["state"] == "starting"

    local = MinecraftLocal()
    session_id = ids.new_ulid()
    fixed = {**command, "sourceWorld": "Meu Mundo"}
    captured = []

    def saved_match(component_id, profile_id, current_session):
        assert (component_id, profile_id, current_session) == (JAVA, owner.id, session_id)
        return fixed

    def open_world(player, _prism, **options):
        assert player.profile.id == owner.id and player.version == "26.1"
        captured.append(options)
        return {"state": "starting"}

    monkeypatch.setattr(local, "display_recovery", saved_match)
    monkeypatch.setattr(local, "start", open_world)
    recovery = MinecraftJourney(
        local=local,
        lifecycle_factory=lambda store: _InstalledRuntime(
            store, AdapterRegistry.bundled(), which=lambda _: "/usr/bin/flatpak"
        ),
    )
    retry = {
        "action": "local-recover-display",
        "componentId": JAVA,
        "profileId": owner.id,
        "sessionId": session_id,
    }
    bridge = LauncherBridge(
        sections=(HomeSection("library", "Biblioteca", ("fixture",)),),
        context_path=tmp_path / "context.json",
        on_launch=lambda *_: None,
        minecraft=recovery,
    )
    with bridge.serving() as url:
        assert _call(url, bridge.token, "/minecraft", {**retry, "sourceWorld": "Outro"})[0] == 400
        assert _call(url, bridge.token, "/minecraft", retry) == (200, {"state": "starting"})
    assert captured == [
        {
            "compose": False,
            "source_world": "Meu Mundo",
            "split_screen": True,
            "accept_license": False,
            "resume_saved": True,
            "display_environment": None,
        }
    ]


def test_bedrock_play_uses_the_selected_sandbox_and_provider_shortcut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GALLIUM_HUD", raising=False)
    monkeypatch.delenv("STEAMZERO_CLASS", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    profiles = MinecraftProfiles()
    prepared, empty = profiles.create(ANDROID), profiles.create(ANDROID)
    versions = prepared.directory / ".var/app/io.mrarm.mcpelauncher/data/mcpelauncher/versions"
    arch = versions / "1.26.60.8/lib/x86_64"
    arch.mkdir(parents=True)
    (versions / "versions.ini").write_text(
        "[1.26.60.8]\nversionName=1.26.60.8\n"
        "codes\\size=1\ncodes\\1\\arch=x86_64\ncodes\\1\\code=1266008\n",
        encoding="utf-8",
    )
    spawned: list[tuple[str, ...]] = []
    reject_launch = False
    refused = tmp_path / "flatpak-fixture"
    reached = refused.with_suffix(".reached")
    refused.write_text('#!/bin/sh\n: > "$0.reached"\nexit 75\n')
    refused.chmod(0o700)

    def lifecycle(store: StateStore) -> ComponentLifecycle:
        if reject_launch:
            return _InstalledRuntime(store, AdapterRegistry.bundled(), which=lambda _: str(refused))

        def spawn(argv: Sequence[str]) -> int:
            spawned.append(tuple(argv))
            return 123

        return _InstalledRuntime(
            store, AdapterRegistry.bundled(), which=lambda _: "/usr/bin/flatpak", spawn=spawn
        )

    local = MinecraftLocal()
    xbox_identities: list[str | None] = []
    started_players: list[BedrockLocalPlayer] = []
    world_requests: list[tuple[str | None, bool]] = []
    server_archives: list[Path | None] = []
    inputs = MinecraftInputs(sys_class=tmp_path / "input", which=lambda _: None)

    def start_bedrock(
        player,
        _prism,
        *,
        accept_license,
        split_screen,
        source_world=None,
        resume_saved=False,
        display_environment=None,
        compose=True,
        bedrock_archive=None,
    ):
        assert player.profile.id == prepared.id and player.name == "Xbox Guest"
        assert accept_license and split_screen
        assert display_environment is None
        assert compose is True
        xbox_identities.append(player.xuid)
        started_players.append(player)
        world_requests.append((source_world, resume_saved))
        server_archives.append(bedrock_archive)
        target = minecraft_journey.BedrockServer.parse("127.0.0.1:19197")
        with player.command(target, "match") as launch:
            assert launch.argv[-2:] == (
                "--profile=",
                "minecraft://connect?serverUrl=127.0.0.1&serverPort=19197",
            )
            assert f"HOME={prepared.directory}" in launch.argv
            assert "--unset-env=MCPELAUNCHER_CLIENT_FORCED_INPUT_MODE" in launch.argv
            timing = launch.frame_channel
            if "GALLIUM_HUD" in os.environ:
                assert timing is None
                assert all(not arg.startswith("--env=GALLIUM_HUD") for arg in launch.argv)
            else:
                assert isinstance(timing, MesaFrameTiming)
                assert timing.directory.parent == prepared.directory
                assert all(flag in launch.argv for flag in timing.flags())
                assert not list(empty.directory.glob(".frames-*"))
                (timing.directory / "steamzero_frame_ms").write_bytes(b"16.5\n17.25\n")
                assert timing.frame_timing() == FrameTiming(2, 33_750_000, 17_250_000)
        if timing is not None:
            assert not timing.directory.exists()
        assert player.command_for_mode is not None
        with player.command_for_mode(target, "match", InputChoice("keyboard-mouse")) as changed:
            assert "--env=MCPELAUNCHER_CLIENT_FORCED_INPUT_MODE=1" in changed.argv
            assert "--unset-env=MCPELAUNCHER_CLIENT_RAW_INPUT" in changed.argv
            assert changed.argv[-2:] == launch.argv[-2:]
            assert changed.mode == "keyboard-mouse" and changed.native_mode_restart
            assert "gamepad" not in changed.control_modes()
            with monkeypatch.context() as hotplug:
                hotplug.setattr(inputs, "can_attach_gamepad", lambda preferred: preferred is None)
                assert "gamepad" in changed.control_modes()
        return {"state": "starting", "componentId": ANDROID, "hostProfileId": player.profile.id}

    monkeypatch.setattr(local, "start", start_bedrock)
    bridge = LauncherBridge(
        sections=(HomeSection("library", "Biblioteca", ("fixture",)),),
        context_path=tmp_path / "context.json",
        on_launch=lambda *_: None,
        minecraft=MinecraftJourney(
            lifecycle_factory=lifecycle,
            local=local,
            inputs=inputs,
        ),
    )
    request = {"action": "play-bedrock", "componentId": ANDROID, "profileId": prepared.id}
    view = f"/minecraft/profile?componentId={ANDROID}&profileId={prepared.id}"
    with bridge.serving() as url:
        assert _call(url, bridge.token, view)[1]["bedrockDownloaded"] is False
        assert _call(url, bridge.token, view)[1]["bedrockLocalReadiness"] == "download-required"
        assert _call(url, bridge.token, "/minecraft", request)[0] == 409
        assert spawned == []
        (arch / "libminecraftpe.so").symlink_to(tmp_path / "elsewhere")
        assert _call(url, bridge.token, view)[1]["bedrockDownloaded"] is False
        (arch / "libminecraftpe.so").unlink()
        (arch / "libminecraftpe.so").write_bytes(b"fixture")
        assert _call(url, bridge.token, view)[1]["bedrockDownloaded"] is True
        assert _call(url, bridge.token, view)[1]["bedrockLocalReadiness"] == "xbox-required"
        assert _call(url, bridge.token, "/minecraft", request)[0] == 200
        assert spawned[-1][-2:] == ("io.mrarm.mcpelauncher", "--profile=")
        assert not any(arg.startswith("--env=STEAMZERO_BEDROCK_URI=") for arg in spawned[-1])
        assert "--env=STEAMZERO_BEDROCK_INPUT_MODE=auto" in spawned[-1]
        assert (
            f"--env=PATH={prepared.directory / '.steamzero-bedrock-uri'}:/app/bin:/usr/bin"
            in spawned[-1]
        )
        assert f"HOME={prepared.directory}" in spawned[-1]
        assert _call(url, bridge.token, "/minecraft", {**request, "profileId": empty.id})[0] == 409
        assert len(spawned) == 1
        controls = {**request, "action": "controls"}
        disconnected = {"mode": "gamepad", "deviceId": "a" * 24}
        assert (
            _call(url, bridge.token, "/minecraft", {**controls, "controls": disconnected})[0] == 200
        )
        status, opening = _call(url, bridge.token, "/minecraft", {**request, "action": "open"})
        assert status == 200 and opening["requestedInput"]["mode"] == "keyboard-mouse"
        assert spawned[-1][-1] == "io.mrarm.mcpelauncher"
        assert _call(url, bridge.token, view)[1]["controls"] == disconnected
        automatic = {"mode": "auto", "deviceId": None}
        assert _call(url, bridge.token, "/minecraft", {**controls, "controls": automatic})[0] == 200
        favorite = {
            **request,
            "action": "bedrock-favorite",
            "address": "PLAY.Example.org",
            "enabled": True,
        }
        assert _call(url, bridge.token, "/minecraft", favorite)[1]["profile"]["bedrockServers"] == [
            "play.example.org:19132"
        ]
        connect = {**request, "action": "bedrock-server", "address": "play.example.org:19132"}
        assert _call(url, bridge.token, "/minecraft", {**connect, "profileId": empty.id})[0] == 409
        assert (
            _call(url, bridge.token, "/minecraft", {**favorite, "address": "x.test?token=private"})[
                0
            ]
            == 400
        )
        recorded_at = 25_000_000_000
        monkeypatch.setattr(minecraft_journey, "time_ns", lambda: recorded_at)
        assert _call(url, bridge.token, "/minecraft", connect)[0] == 200
        assert spawned[-1][-2:] == (
            "--profile=",
            "minecraft://connect?serverUrl=play.example.org&serverPort=19132",
        )
        assert _call(url, bridge.token, view)[1]["bedrockRecent"] == "play.example.org:19132"
        worlds = versions.parent / "games/com.mojang/minecraftWorlds"
        for level_id, name, saved_at in (("older", "Antigo", 10), ("Ab+c==", "Meu mundo", 20)):
            world = worlds / level_id
            world.mkdir(parents=True)
            (world / "levelname.txt").write_text(name, encoding="utf-8")
            metadata = world / "level.dat"
            metadata.write_bytes(b"fixture")
            os.utime(metadata, (saved_at, saved_at))
        (worlds / "outside").symlink_to(worlds / "Ab+c==", target_is_directory=True)
        existing = _call(url, bridge.token, view)[1]
        assert existing["bedrockResumeKind"] == "server"
        assert existing["bedrockRecentWorld"] == {
            "id": "Ab+c==",
            "name": "Meu mundo",
        }
        empty_view = f"/minecraft/profile?componentId={ANDROID}&profileId={empty.id}"
        assert _call(url, bridge.token, empty_view)[1]["bedrockResumeKind"] is None
        selection_file = minecraft_journey._selection_path(prepared)
        old_selection = json.loads(selection_file.read_text())
        old_selection.pop("bedrockRecentServerAt")
        selection_file.write_text(json.dumps(old_selection))
        migrated = _call(url, bridge.token, view)[1]
        assert migrated["bedrockResumeKind"] == "world"
        assert migrated["bedrockRecent"] == connect["address"]
        assert _call(url, bridge.token, "/minecraft", connect)[0] == 200
        resume = {**request, "action": "resume-bedrock-world", "worldId": "Ab+c=="}
        before = len(spawned)
        assert _call(url, bridge.token, "/minecraft", {**resume, "profileId": empty.id})[0] == 409
        assert _call(url, bridge.token, "/minecraft", {**resume, "worldId": "outside"})[0] == 409
        assert _call(url, bridge.token, "/minecraft", {**resume, "worldId": "../Ab+c=="})[0] == 409
        assert len(spawned) == before
        recorded_at = 30_000_000_000

        older = {**resume, "worldId": "older"}
        reject_launch = True

        def assert_preserved() -> None:
            current = _call(url, bridge.token, view)[1]
            assert current["bedrockRecentWorld"]["id"] == "Ab+c=="
            assert current["bedrockResumeKind"] == "server"

        # A session without Bubblewrap must fail closed before the provider.
        with monkeypatch.context() as unavailable:
            unavailable.setenv("PATH", str(tmp_path / "empty-bin"))
            status, failure = _call(url, bridge.token, "/minecraft", older)
            assert (
                status == 409 and "Não foi possível abrir o cliente Minecraft" in failure["error"]
            )
            assert not reached.exists()
            assert_preserved()

        def assert_provider_refusal() -> None:
            status, failure = _call(url, bridge.token, "/minecraft", older)
            assert status == 409 and "recusou a abertura (código 75)" in failure["error"]
            assert reached.is_file()
            reached.unlink()
            assert_preserved()

        # Keep the real namespace path on hosts with Bubblewrap. Also exercise
        # the supported sessionless path (per-profile GLib cache) on every host.
        if shutil.which("bwrap"):
            assert_provider_refusal()
        with monkeypatch.context() as sessionless:
            sessionless.delenv("XDG_RUNTIME_DIR", raising=False)
            assert_provider_refusal()
        reject_launch = False

        def fail_preferences_write(*_args):
            raise OSError("fixture: armazenamento indisponível")

        with monkeypatch.context() as patch:
            patch.setattr(minecraft_journey, "_write_selection", fail_preferences_write)
            status, result = _call(url, bridge.token, "/minecraft", older)
            assert status == 200 and result["status"] == "requested"
            assert "A solicitação não foi registrada" in result["message"]
        assert spawned[-1][-1] == "minecraft://?load=older" and len(spawned) == before + 1
        assert _call(url, bridge.token, view)[1]["bedrockRecentWorld"]["id"] == "Ab+c=="
        assert _call(url, bridge.token, "/minecraft", {**resume, "worldId": "older"})[0] == 200
        assert spawned[-1][-1] == "minecraft://?load=older"
        awaiting_save = _call(url, bridge.token, view)[1]
        assert awaiting_save["bedrockResumeKind"] == "server"
        assert awaiting_save["bedrockRecentWorld"]["id"] == "Ab+c=="
        os.utime(worlds / "older" / "level.dat", (31, 31))
        opened_world = _call(url, bridge.token, view)[1]
        assert opened_world["bedrockResumeKind"] == "world"
        assert opened_world["bedrockRecentWorld"] == {
            "id": "older",
            "name": "Antigo",
        }
        list_worlds = MinecraftProfile.bedrock_worlds
        with monkeypatch.context() as limited:
            limited.setattr(
                MinecraftProfile,
                "bedrock_worlds",
                lambda profile: [row for row in list_worlds(profile) if row.level_id != "older"],
            )
            limited_view = _call(url, bridge.token, view)[1]
            assert limited_view["bedrockRecentWorld"] == opened_world["bedrockRecentWorld"]
        recorded_at = 35_000_000_000
        reject_launch = True
        assert _call(url, bridge.token, "/minecraft", connect)[0] == 409
        assert _call(url, bridge.token, view)[1]["bedrockResumeKind"] == "world"
        reject_launch = False
        assert _call(url, bridge.token, "/minecraft", connect)[0] == 200
        assert _call(url, bridge.token, view)[1]["bedrockResumeKind"] == "server"
        os.utime(worlds / "Ab+c==" / "level.dat", (40, 40))
        latest_save = _call(url, bridge.token, view)[1]
        assert latest_save["bedrockResumeKind"] == "world"
        assert latest_save["bedrockRecentWorld"]["id"] == "Ab+c=="
        recorded_at = 45_000_000_000
        assert _call(url, bridge.token, "/minecraft", resume)[0] == 200
        assert spawned[-1][-2:] == ("--profile=", "minecraft://?load=Ab%2Bc%3D%3D")
        assert "--env=STEAMZERO_BEDROCK_URI=minecraft://?load=Ab%2Bc%3D%3D" in spawned[-1]
        shim = prepared.directory / ".steamzero-bedrock-uri/mcpelauncher-client"
        assert shim.stat().st_mode & 0o777 == 0o700
        assert f"--env=PATH={shim.parent}:/app/bin:/usr/bin" in spawned[-1]
        assert not (empty.directory / shim.parent.name).exists()
        pin = {**resume, "action": "bedrock-world-favorite", "enabled": True}
        assert _call(url, bridge.token, "/minecraft", {**pin, "profileId": empty.id})[0] == 409
        assert _call(url, bridge.token, "/minecraft", {**pin, "worldId": "outside"})[0] == 409
        assert _call(url, bridge.token, "/minecraft", pin)[0] == 200
        assert _call(url, bridge.token, "/minecraft", pin)[0] == 200
        assert _call(url, bridge.token, view)[1]["bedrockWorlds"] == [
            {"id": "Ab+c==", "name": "Meu mundo", "favorite": True, "available": True},
            {"id": "older", "name": "Antigo", "favorite": False, "available": True},
        ]
        (worlds / "Ab+c==" / "level.dat").unlink()
        before = len(spawned)
        assert _call(url, bridge.token, "/minecraft", resume)[0] == 409
        assert len(spawned) == before
        view_body = _call(url, bridge.token, view)[1]
        assert view_body["bedrockRecentWorld"]["name"] == "Antigo"
        assert view_body["bedrockWorlds"][0] == {
            "id": "Ab+c==",
            "name": "",
            "favorite": True,
            "available": False,
        }
        assert _call(url, bridge.token, "/minecraft", {**pin, "enabled": False})[0] == 200
        assert [row["id"] for row in _call(url, bridge.token, view)[1]["bedrockWorlds"]] == [
            "older"
        ]

        settings = versions.parent / "profiles/profiles.ini"
        settings.parent.mkdir()
        custom_data = prepared.directory / "dados do quarto, Deck"
        custom_worlds = custom_data / "games/com.mojang/minecraftWorlds"
        custom_worlds.mkdir(parents=True)
        (worlds / "older").rename(custom_worlds / "older")
        profile_header = (
            '[General]\nselected="Jogador \\"Deck\\", ação ✔"\n\n'
            "[Jogador%20%22Deck%22%2C%20a%E7%E3o%20%U2714]\n"
        )
        custom_settings = f'dataDirCustom=true\ndataDir="{custom_data}"\narch=x86_64\n'
        settings.write_text(profile_header + "version=lock 42\n" + custom_settings)
        assert _call(url, bridge.token, view)[1]["bedrockDownloaded"] is False
        assert _call(url, bridge.token, "/minecraft", request)[0] == 409
        settings.write_text(profile_header + "version=dir 1.26.60.7\n" + custom_settings)
        assert _call(url, bridge.token, view)[1]["bedrockDownloaded"] is False
        settings.write_text(profile_header + "version=dir 1.26.60.8\n" + custom_settings)
        view_body = _call(url, bridge.token, view)[1]
        assert view_body["bedrockDownloaded"] is True
        assert view_body["bedrockRecentWorld"] == {"id": "older", "name": "Antigo"}
        assert _call(url, bridge.token, "/minecraft", {**resume, "worldId": "older"})[0] == 200
        with settings.open("a") as duplicate:
            duplicate.write("\n[%4Aogador%20%22Deck%22%2C%20a%E7%E3o%20%U2714]\n")
            duplicate.write("version=dir 1.26.60.8\n")
        assert _call(url, bridge.token, view)[1]["bedrockDownloaded"] is False
        assert _call(url, bridge.token, "/minecraft", request)[0] == 409
        settings.write_text(
            profile_header
            + "version=lock 1266008\n"
            + custom_settings.replace(str(custom_data), str(empty.directory))
        )
        view_body = _call(url, bridge.token, view)[1]
        assert view_body["bedrockDownloaded"] is True
        assert view_body["bedrockRecentWorld"] is None
        assert _call(url, bridge.token, "/minecraft", {**resume, "worldId": "older"})[0] == 409
        start = {**request, "action": "local-start", "acceptLicense": True, "splitScreen": True}
        status, error = _call(url, bridge.token, "/minecraft", {**start, "profileId": empty.id})
        assert status == 409 and "prepare o jogo pelo Google Play" in error["error"]
        before = len(spawned)
        status, error = _call(url, bridge.token, "/minecraft", request)
        assert status == 409 and "pasta de dados dentro deste perfil" in error["error"]
        assert len(spawned) == before
        alias = prepared.directory / "atalho"
        alias.symlink_to(empty.directory, target_is_directory=True)
        settings.write_text(
            profile_header
            + "version=lock 1266008\n"
            + custom_settings.replace(str(custom_data), str(alias))
        )
        name = {**request, "action": "bedrock-gamertag", "gamertag": "Xbox Guest"}
        status, reply = _call(url, bridge.token, "/minecraft", name)
        assert status == 200 and reply["profile"]["bedrockGamertag"] == "Xbox Guest"
        assert _call(url, bridge.token, "/minecraft", {**name, "gamertag": "BAD\nname"})[0] == 400
        status, error = _call(url, bridge.token, "/minecraft", start)
        assert status == 409 and "pasta de dados dentro deste perfil" in error["error"]
        assert _call(url, bridge.token, view)[1]["bedrockLocalReadiness"] == "data-directory"
        assert xbox_identities == []
        assert _call(url, bridge.token, "/minecraft", {**request, "action": "open"})[0] == 200
        settings.write_text(profile_header + "version=lock 1266008\n" + custom_settings)
        minecraft_journey._remember_profile(ANDROID, empty.id)
        assert _call(url, bridge.token, "/minecraft", start)[1] == {
            "state": "starting",
            "componentId": ANDROID,
            "hostProfileId": prepared.id,
        }
        assert _call(url, bridge.token, "/minecraft")[1]["preferredProfile"] == {
            "componentId": ANDROID,
            "profileId": prepared.id,
        }
        assert xbox_identities == [None]
        avatar = {**request, "action": "avatar", "enabled": True}
        assert _call(url, bridge.token, "/minecraft", avatar)[0] == 409
        settings.write_text(profile_header + "version=lock 1266008\n" + custom_settings)
        options = custom_worlds.parent / "minecraftpe/options.txt"
        options.parent.mkdir()
        options.write_text("mp_username:Xbox Guest\nlast_xuid:2533274800000123\n")
        summary = next(
            row for row in minecraft_profile_summaries(ANDROID) if row["id"] == prepared.id
        )
        assert summary["playerName"] == "Xbox Guest"
        assert summary["bedrockLocalReadiness"] == "ready"
        assert "2533274800000123" not in json.dumps(summary)
        view_body = _call(url, bridge.token, view)[1]
        assert view_body["bedrockGamertag"] == "Xbox Guest"
        assert view_body["playerName"] == summary["playerName"]
        assert view_body["bedrockGamertagAutomatic"] is True
        assert view_body["avatarSupported"] is True and view_body["avatarEnabled"] is False
        avatar["avatarRevision"] = view_body["avatarRevision"]
        assert "2533274800000123" not in json.dumps(view_body)
        original_launch = ComponentLifecycle.minecraft_profile_launch

        def switch_xbox_after_building_command(lifecycle, *args, **kwargs):
            prepared_launch = original_launch(lifecycle, *args, **kwargs)
            options.write_text("mp_username:Xbox Guest\nlast_xuid:2533274800000124\n")
            return prepared_launch

        before = len(spawned)
        selection_path = minecraft_journey._selection_path(prepared)
        previous_selection = selection_path.read_bytes()
        with monkeypatch.context() as account_change:
            account_change.setattr(
                ComponentLifecycle, "minecraft_profile_launch", switch_xbox_after_building_command
            )
            status, error = _call(url, bridge.token, "/minecraft", connect)
        assert status == 409 and "A conta deste perfil mudou" in error["error"]
        assert len(spawned) == before
        assert selection_path.read_bytes() == previous_selection
        options.write_text("mp_username:Xbox Guest\nlast_xuid:2533274800000123\n")
        assert _call(url, bridge.token, "/minecraft", start)[0] == 200
        assert xbox_identities == [None, "2533274800000123"]
        archive = tmp_path / "Servidor Bedrock.zip"
        for invalid in (
            None,
            "https://example.net/bedrock.zip",
            "file://other/bedrock.zip",
            "file:///package.tar",
        ):
            assert (
                _call(url, bridge.token, "/minecraft", {**start, "bedrockArchive": invalid})[0]
                == 400
            )
        request_with_zip = {**start, "bedrockArchive": archive.as_uri()}
        assert _call(url, bridge.token, "/minecraft", request_with_zip)[0] == 200
        assert server_archives == [None, None, archive]
        with monkeypatch.context() as patch:
            patch.setenv("GALLIUM_HUD", "fps")
            assert _call(url, bridge.token, "/minecraft", start)[0] == 200
        assert (
            _call(url, bridge.token, "/minecraft", {**start, "sourceWorld": "../other"})[0] == 400
        )
        assert _call(url, bridge.token, "/minecraft", {**start, "sourceWorld": "older"})[0] == 200
        assert (
            _call(
                url,
                bridge.token,
                "/minecraft",
                {**start, "sourceWorld": "older", "resumeSaved": True},
            )[0]
            == 200
        )
        assert world_requests[-2:] == [("older", False), ("older", True)]
        active = started_players[-1]
        assert active.avatar is not None and active.avatar() is None
        public_player = {
            "profileId": prepared.id,
            "name": "Xbox Guest",
            "connection": "connecting",
            "accountId": active.account_id,
            "rssBytes": 4096,
        }
        monkeypatch.setattr(
            local,
            "view",
            lambda: {
                "state": "running",
                "componentId": ANDROID,
                "serverRssBytes": 16384,
                "players": [
                    public_player,
                    {
                        "profileId": empty.id,
                        "name": "Another",
                        "connection": "connected",
                        "rssBytes": -1,
                    },
                ],
            },
        )
        assert _call(url, bridge.token, "/minecraft", avatar)[1]["profile"]["avatarEnabled"]
        route = "/minecraft/local"
        assert _call(url, bridge.token, route)[1]["players"][0]["avatar"] is None
        public_player["connection"] = "connected"
        public = _call(url, bridge.token, route)[1]
        first, second = public["players"]
        assert first["rssBytes"] == 4096 and public["serverRssBytes"] == 16384
        assert "rssBytes" not in second
        assert first["avatar"] == active.avatar() == prepared.bedrock_emblem()
        raw = base64.b64decode(first["avatar"].split(",", 1)[1], validate=True)
        assert raw[:24] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x08\x00\x00\x00\x08"
        with Image.open(io.BytesIO(raw)) as emblem:
            assert emblem.size == (8, 8)
            assert emblem.tobytes() == emblem.transpose(Image.Transpose.FLIP_LEFT_RIGHT).tobytes()
        assert empty.bedrock_emblem() != first["avatar"]
        assert second["avatar"] is None
        assert "accountId" not in first and xbox_identities[-1] not in json.dumps(public)
        assert active.verify_profile is not None
        version_index = versions / "versions.ini"
        previous_index = version_index.read_text()
        previous_settings = settings.read_text()
        alternate_data = prepared.directory / "outra pasta privada"
        options_copy = alternate_data / options.relative_to(custom_data)
        options_copy.parent.mkdir(parents=True)
        options_copy.write_bytes(options.read_bytes())
        try:
            version_index.write_text(previous_index.replace("1266008", "1266009"))
            settings.write_text(previous_settings.replace("lock 1266008", "lock 1266009"))
            assert prepared.bedrock_version() == "1.26.60.8"
            with pytest.raises(SteamZeroError, match="A versão do cliente Bedrock mudou"):
                active.verify_profile()

            version_index.write_text(previous_index)
            settings.write_text(previous_settings.replace(str(custom_data), str(alternate_data)))
            assert prepared.bedrock_version() == "1.26.60.8"
            with pytest.raises(SteamZeroError, match="A pasta de dados do Bedrock mudou"):
                active.verify_profile()
        finally:
            version_index.write_text(previous_index)
            settings.write_text(previous_settings)
        active.verify_profile()
        assert active.command_for_mode is not None
        target = minecraft_journey.BedrockServer.parse("127.0.0.1:19197")
        with monkeypatch.context() as touch:
            touch.setattr(
                inputs,
                "view",
                lambda: {
                    "wayland": True,
                    "touchDetected": True,
                    "keyboardDetected": False,
                    "pointerDetected": False,
                },
            )
            with active.command_for_mode(target, "match", InputChoice()) as touch_launch:
                assert touch_launch.uses_touch("auto") and not touch_launch.uses_keyboard("auto")
                assert "--nosocket=x11" in touch_launch.argv

        options.write_text("mp_username:Xbox Guest\nlast_xuid:2533274800000124\n")
        with pytest.raises(SteamZeroError, match="A conta Xbox do perfil mudou"):
            active.verify_profile()
        with (
            pytest.raises(SteamZeroError, match="A conta Xbox do perfil mudou"),
            active.command_for_mode(target, "match", InputChoice("keyboard-mouse")),
        ):
            pytest.fail("não deve abrir o provedor para outra conta")
        options.write_text("mp_username:Xbox Joined\nlast_xuid:2533274800000124\n")
        changed_identity = _call(url, bridge.token, view)[1]
        assert changed_identity["bedrockGamertag"] == "Xbox Joined"
        assert changed_identity["playerName"] == "Xbox Joined"
        assert changed_identity["bedrockGamertagAutomatic"] is True
        assert changed_identity["avatarEnabled"] is False
        assert changed_identity["avatarRevision"] != avatar["avatarRevision"]
        assert _call(url, bridge.token, "/minecraft", avatar)[0] == 409
        assert not _call(url, bridge.token, view)[1]["avatarEnabled"]
        assert (
            next(row for row in minecraft_profile_summaries(ANDROID) if row["id"] == prepared.id)[
                "playerName"
            ]
            == "Xbox Joined"
        )
        assert active.avatar() is None
        assert _call(url, bridge.token, route)[1]["players"][0]["avatar"] is None
        options.write_text("mp_username:Steve\nlast_xuid:0\n")
        fallback_identity = _call(url, bridge.token, view)[1]
        assert fallback_identity["bedrockGamertag"] == "Xbox Guest"
        assert fallback_identity["bedrockGamertagAutomatic"] is False
        assert _call(url, bridge.token, "/minecraft", {**name, "gamertag": None})[0] == 200
        assert _call(url, bridge.token, "/minecraft", start)[0] == 409
        options.unlink()
        external = tmp_path / "outside-options.txt"
        external.write_text("mp_username:Xbox Guest\nlast_xuid:2533274800000123\n")
        options.symlink_to(external)
        assert _call(url, bridge.token, view)[1]["bedrockGamertag"] is None
        options.unlink()
        os.link(external, options)
        assert _call(url, bridge.token, view)[1]["bedrockGamertag"] is None

        older = versions / "1.26.51.1/lib/x86_64"
        older.mkdir(parents=True)
        (older / "libminecraftpe.so").write_bytes(b"fixture")
        index = versions / "versions.ini"
        with index.open("a") as output:
            output.write("\n[1.26.51.1]\nversionName=1.26.51.1\nversionCode=1265101\n")
        settings.write_text(profile_header + "version=googleplay\n" + custom_settings)
        prefs = (
            versions.parents[2] / "config/Minecraft Linux Launcher/Minecraft Linux Launcher UI.conf"
        )
        prefs.parent.mkdir(parents=True)
        prefs.write_text("[googleversionchannel]\nlatest_version_code=1265101\n")
        status, incompatible = _call(url, bridge.token, "/minecraft", start)
        assert status == 409 and "Bedrock 1.26.51.1 incompatível" in incompatible["error"]
        assert _call(url, bridge.token, "/minecraft", name)[0] == 200
        compatible = _call(url, bridge.token, view)[1]
        assert compatible["bedrockDownloaded"] is True
        assert compatible["bedrockClientVersion"] == "1.26.51.1"
        assert compatible["bedrockCompatible"] is False
        assert compatible["bedrockLocalReadiness"] == "incompatible"
        assert _call(url, bridge.token, "/minecraft", start)[0] == 409
        prefs.write_text("[googleversionchannel]\nlatest_version_code=9999999\n")
        compatible = _call(url, bridge.token, view)[1]
        assert compatible["bedrockClientVersion"] == "1.26.60.8"
        assert compatible["bedrockCompatible"] is True


def test_touch_preparation_for_java_direct_launch_and_shared_world(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(minecraft_journey, "bundled_touch_bridge", lambda: None)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-fixture")
    profiles = MinecraftProfiles()
    profile, second = profiles.create(JAVA), profiles.create(JAVA)
    world = _prism_fixture(profile, name="TouchUser")
    vanilla = _prism_fixture(second, name="OtherUser")
    instance = world.parents[2]
    pack = instance / "mmc-pack.json"
    components = [
        {"uid": "net.minecraft", "version": "26.3"},
        {"uid": "net.fabricmc.fabric-loader", "version": "0.19.5"},
    ]
    pack.write_text(json.dumps({"components": components}), encoding="utf-8")
    mods = world.parents[1] / "mods"
    mods.mkdir()
    with ZipFile(mods / "renamed-api.jar", "w") as artifact:
        artifact.writestr("fabric.mod.json", '{"id":"fabric-api"}')
    seen: list[tuple[str, frozenset[str], bool]] = []
    spawned: list[tuple[str, ...]] = []
    flag = "--filesystem=/cache/touchcontroller.jar:ro"

    def prepare(
        release: str, installed: frozenset[str], *, mode: str, download: bool
    ) -> tuple[str, ...]:
        assert mode == "touch"
        seen.append((release, installed, download))
        return (flag,)

    def spawn(argv: Sequence[str]) -> int:
        spawned.append(tuple(argv))
        return 100

    def lifecycle(store: StateStore) -> ComponentLifecycle:
        return _InstalledRuntime(
            store, AdapterRegistry.bundled(), which=lambda _: "/usr/bin/flatpak", spawn=spawn
        )

    inputs = MinecraftInputs()
    monkeypatch.setattr(
        inputs,
        "view",
        lambda: {
            "wayland": True,
            "touchDetected": True,
            "keyboardDetected": False,
            "pointerDetected": False,
        },
    )
    monkeypatch.setattr(minecraft_journey, "managed_input_flags", prepare)
    journey = MinecraftJourney(inputs=inputs, lifecycle_factory=lifecycle)
    local = MinecraftLocal()
    owner = MinecraftJourney(inputs=inputs, local=local, lifecycle_factory=lifecycle)
    bridge = LauncherBridge(
        sections=(HomeSection("library", "Biblioteca", ("fixture",)),),
        context_path=tmp_path / "context.json",
        on_launch=lambda *_: None,
        minecraft=journey,
    )
    base = {"componentId": JAVA, "profileId": profile.id}
    destination = {"instance": instance.name, "kind": "world", "value": world.name}
    prepared = ("26.3", frozenset({"fabric-api"}), True)
    reuse_requests = []
    expected_reuse = (profile.id, "26.3", {profile.id, second.id})

    def share_assets(selected, release, available) -> int:
        reuse_requests.append((selected.id, release, {row.id for row in available}))
        return 0

    monkeypatch.setattr(minecraft_journey, "reuse_java_assets", share_assets)

    def start(player: LocalPlayer, _prism: tuple[str, ...], **_options: object) -> dict[str, Any]:
        assert seen == [prepared] and reuse_requests == [expected_reuse]
        assert player.prepare_client is not None
        player.prepare_client()
        with player.command(JavaDestination(instance.name), ids.new_ulid()) as client:
            assert client.mode == "touch" and flag in client.argv
        return {"state": "starting"}

    def send_to_owner(payload: dict[str, Any]) -> dict[str, Any]:
        assert payload["instance"] == instance.name
        assert seen == [prepared] and reuse_requests == [expected_reuse]
        return owner.request(payload, private_session=True)

    monkeypatch.setattr(local, "start", start)
    monkeypatch.setattr(journey._remote, "request", send_to_owner)
    with bridge.serving() as url:
        assert (
            _call(
                url,
                bridge.token,
                "/minecraft",
                {**base, "action": "controls", "controls": {"mode": "touch", "deviceId": None}},
            )[0]
            == 200
        )
        status, reply = _call(
            url,
            bridge.token,
            "/minecraft",
            {**base, "action": "play", "destination": destination},
        )
        assert status == 200 and reply["requestedInput"]["mode"] == "touch"
        assert flag in spawned[-1] and seen == [prepared]
        assert _call(
            url,
            bridge.token,
            "/minecraft",
            {**base, "action": "local-start", "instance": instance.name, "acceptLicense": True},
        ) == (200, {"state": "starting"})
        assert seen == [prepared, prepared]
        assert reuse_requests == [expected_reuse, expected_reuse]
        assert (
            _call(
                url,
                bridge.token,
                "/minecraft",
                {**base, "action": "controls", "controls": {"mode": "auto", "deviceId": None}},
            )[0]
            == 200
        )

        def offline(*_args: object, **_options: object) -> tuple[str, ...]:
            raise SteamZeroError("E-NET-OFFLINE")

        monkeypatch.setattr(minecraft_journey, "managed_input_flags", offline)
        status, reply = _call(
            url, bridge.token, "/minecraft", {**base, "action": "play", "destination": destination}
        )
        assert status == 200 and reply["requestedInput"]["mode"] == "keyboard-mouse"
        assert flag not in spawned[-1]

        pad = "a" * 24
        requests = []
        monkeypatch.setattr(inputs, "_devices", lambda: [{"id": pad}])
        monkeypatch.setattr(
            inputs,
            "_prepare_gamepad",
            lambda identity, _nodes: PreparedInput(
                "gamepad", ("--device=input",), device_id=identity
            ),
        )
        controller_flag = "--filesystem=/cache/controlify.jar:ro"

        def prepare_gamepad(
            release: str, installed: frozenset[str], *, mode: str, download: bool
        ) -> tuple[str, ...]:
            requests.append((release, installed, mode, download))
            return (controller_flag,)

        monkeypatch.setattr(minecraft_journey, "managed_input_flags", prepare_gamepad)
        status, reply = _call(
            url, bridge.token, "/minecraft", {**base, "action": "play", "destination": destination}
        )
        assert status == 200 and reply["requestedInput"]["mode"] == "gamepad"
        assert controller_flag in spawned[-1] and flag not in spawned[-1]
        assert requests == [("26.3", frozenset({"fabric-api"}), "gamepad", True)]

        @contextmanager
        def virtual_gamepad(controls, _session, **_options):
            yield controls, None

        late = owner._local_player(profile, instance.name, defer_preparation=True)
        gamepad = InputChoice("gamepad", pad)
        assert late.prepare_gamepad is not None and late.command_for_mode is not None
        with monkeypatch.context() as virtual:
            virtual.setattr(inputs, "local_gamepad", virtual_gamepad)
            late.prepare_gamepad(gamepad)
            with late.command_for_mode(
                JavaDestination(instance.name), ids.new_ulid(), gamepad
            ) as launch:
                assert launch.mode == "gamepad" and controller_flag in launch.argv
        assert requests[-2:] == [
            ("26.3", frozenset({"fabric-api"}), "gamepad", True),
            ("26.3", frozenset({"fabric-api"}), "gamepad", False),
        ]
    assert pack.read_text(encoding="utf-8") == json.dumps({"components": components})
    assert [jar.name for jar in mods.iterdir()] == ["renamed-api.jar"]
    assert not (vanilla.parents[1] / "mods").exists()


def test_avatar_is_scoped_to_the_opted_in_account_and_never_copies_provider_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    host = MinecraftProfiles().create(JAVA)
    guest = MinecraftProfiles().create(JAVA)
    png = io.BytesIO()
    fixture = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    fixture.paste((200, 10, 20, 255), (8, 8, 16, 16))
    fixture.putpixel((40, 8), (20, 20, 200, 255))
    fixture.save(png, format="PNG")
    encoded = base64.b64encode(png.getvalue()).decode()

    def remember(profile: MinecraftProfile, name: str, account_id: str) -> None:
        _prism_fixture(profile, name=name)
        account_file = profile.directory / "launcher/accounts.json"
        data = json.loads(account_file.read_text())
        data["accounts"][0]["profile"].update(
            id=account_id,
            skin={"data": encoded, "url": "https://untrusted.invalid/skin"},
        )
        account_file.write_text(json.dumps(data))

    first_id, second_id = "1" * 32, "2" * 32
    remember(host, "JogadorA", first_id)
    remember(guest, "JogadorB", second_id)
    journey = MinecraftJourney()
    host_view = {
        "profileId": host.id,
        "name": "JogadorA",
        "accountId": first_id,
        "connection": "connected",
        "pane": 1,
    }
    monkeypatch.setattr(
        journey._remote,
        "view",
        lambda: {
            "state": "running",
            "players": [
                host_view,
                {
                    "profileId": guest.id,
                    "name": "JogadorB",
                    "accountId": second_id,
                    "connection": "connecting",
                    "pane": None,
                },
            ],
        },
    )
    bridge = LauncherBridge(
        sections=(HomeSection("library", "Biblioteca", ("fixture",)),),
        context_path=tmp_path / "context.json",
        on_launch=lambda *_: None,
        minecraft=journey,
    )
    control = {"action": "avatar", "componentId": JAVA, "profileId": host.id}
    with bridge.serving() as url:
        route, token = "/minecraft/local", bridge.token
        profile_path = f"/minecraft/profile?componentId={JAVA}&profileId={host.id}"
        observed = _call(url, token, profile_path)[1]
        assert observed["avatarEnabled"] is False
        assert all(row["avatar"] is None for row in _call(url, token, route)[1]["players"])
        assert _call(url, token, "/minecraft", {**control, "enabled": True})[0] == 409
        enable = {**control, "enabled": True, "avatarRevision": observed["avatarRevision"]}
        result = _call(url, token, "/minecraft", enable)[1]
        assert result["profile"]["avatarEnabled"] is True
        state = _call(url, token, route)[1]
        first, second = state["players"]
        assert second == {
            "profileId": guest.id,
            "name": "JogadorB",
            "avatar": None,
            "pane": None,
            "connection": "connecting",
        }
        assert first["profileId"] == host.id and first["avatar"].startswith(
            "data:image/png;base64,"
        )
        assert first["pane"] == 1
        assert all(
            value not in json.dumps(state) for value in (first_id, second_id, "untrusted", encoded)
        )
        face = Image.open(io.BytesIO(base64.b64decode(first["avatar"].split(",", 1)[1])))
        assert face.size == (8, 8)
        assert face.getpixel((0, 0)) == (20, 20, 200, 255)
        assert face.getpixel((1, 0)) == (200, 10, 20, 255)
        host_view["connection"] = "reconnecting"
        waiting = _call(url, token, route)[1]["players"][0]
        assert waiting["pane"] == 1 and waiting["avatar"] is None
        host_view["connection"] = "connected"

        file = host.directory / "launcher/accounts.json"
        original = file.read_text()
        file.write_text(original.replace(first_id, "3" * 32))
        replacement = _call(url, token, profile_path)[1]
        assert not replacement["avatarEnabled"]
        assert replacement["avatarRevision"] != enable["avatarRevision"]
        assert _call(url, token, "/minecraft", enable)[0] == 409
        assert not _call(url, token, profile_path)[1]["avatarEnabled"]
        assert _call(url, token, route)[1]["players"][0]["avatar"] is None
        file.write_text(original)
        assert _call(url, token, profile_path)[1]["avatarEnabled"]
        assert _call(url, token, "/minecraft", {**control, "enabled": False})[0] == 200
        assert _call(url, token, route)[1]["players"][0]["avatar"] is None


def test_minecraft_local_owner_remains_reachable_across_launcher_bridges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = tmp_path / "run"
    runtime.mkdir(mode=0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    owners: list[subprocess.Popen[bytes]] = []
    observed_match = tmp_path / "observed-match.json"
    program = """
import json
import sys
from pathlib import Path
from steamzero.adapters import minecraft_session

snapshot = Path(sys.argv[1])
original = minecraft_session.MinecraftLocal.view

def view(self):
    result = original(self)
    try:
        return {**result, **json.loads(snapshot.read_text(encoding="utf-8"))}
    except FileNotFoundError:
        return result

minecraft_session.MinecraftLocal.view = view
raise SystemExit(minecraft_session._serve())
"""

    def spawn(argv: tuple[str, ...]) -> int:
        owner = subprocess.Popen(
            (argv[0], "-c", program, str(observed_match)),
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")},
        )
        owners.append(owner)
        return owner.pid

    def bridge() -> LauncherBridge:
        return LauncherBridge(
            sections=(HomeSection("library", "Biblioteca", ("fixture",)),),
            context_path=tmp_path / "context.json",
            on_launch=lambda *_: None,
            minecraft=MinecraftJourney(),
        )

    monkeypatch.setattr(minecraft_session, "spawn_detached", spawn)
    profile = MinecraftProfiles().create(JAVA)
    _prism_fixture(profile, name="JogadorA")
    start = {
        "action": "local-start",
        "componentId": JAVA,
        "profileId": profile.id,
        "instance": "missing",
        "acceptLicense": False,
    }
    try:
        initial = bridge()
        with initial.serving() as url:
            assert _call(url, initial.token, "/minecraft/local")[1]["state"] == "idle"
            assert _call(url, initial.token, "/minecraft", start)[0] == 409
        assert len(owners) == 1 and owners[0].poll() is None

        reopened = bridge()
        with reopened.serving() as url:
            assert _call(url, "invalid", "/minecraft/local")[0] == 403
            response, session = _call(url, reopened.token, "/minecraft/local")
            assert response == 200 and session["state"] == "idle"
            assert session["eulaAccepted"] is False
            assert session["eulaUrl"] == "https://www.minecraft.net/en-us/eula"
            assert (
                session["privacyUrl"] == "https://www.microsoft.com/en-us/privacy/privacystatement"
            )
            assert _call(url, reopened.token, "/minecraft", start)[0] == 409
            players = [
                {
                    "profileId": ids.new_ulid(),
                    "name": f"Jogador {slot} Étoile",
                    "accountId": str(slot) * 32,
                    "gamepadMenu": "available",
                    "gamepadGuide": slot % 2 == 0,
                    "controlMode": "gamepad",
                    "controlModes": ["gamepad", "keyboard-mouse", "touch"],
                    "connection": "reconnecting" if slot <= 2 else "connected",
                    "reconnectId": ids.new_ulid(),
                    "joinMs": 12_345,
                    "rssBytes": 1_234_567_890,
                    "frameTiming": {
                        "samples": 180,
                        "durationNs": 3_000_000_001,
                        "p95Ns": 18_009_001,
                    },
                }
                for slot in range(1, 5)
            ]
            match = {
                "state": "running",
                "sessionId": ids.new_ulid(),
                "componentId": JAVA,
                "version": "26.3",
                "instance": "Fabric-26.3",
                "hostProfileId": players[0]["profileId"],
                "layout": "requested",
                "layoutBackend": "gamescope",
                "splitScreen": True,
                "players": players,
            }
            observed_match.write_text(json.dumps(match), encoding="utf-8")
            remote = minecraft_session.RemoteMinecraftSession()
            private = remote.view()
            assert (
                len(json.dumps(private, ensure_ascii=False, separators=(",", ":")).encode()) > 2048
            )
            assert private["players"] == players
            response, current = _call(url, reopened.token, "/minecraft/local")
            assert response == 200 and current["sessionId"] == match["sessionId"]
            assert current["players"] == [
                {
                    **{
                        key: value
                        for key, value in item.items()
                        if key != "accountId"
                        and (key != "frameTiming" or item["connection"] == "connected")
                        and (key != "reconnectId" or item["connection"] == "reconnecting")
                    },
                    "avatar": None,
                }
                for item in players
            ]
            observed_match.write_text(
                json.dumps({**match, "message": "é" * 4096}), encoding="utf-8"
            )
            with pytest.raises(SteamZeroError, match=r"A resposta da sessão excedeu o limite\."):
                remote.view()
            observed_match.unlink()
            assert _call(url, reopened.token, "/minecraft/local")[1]["state"] == "idle"
        assert len(owners) == 1 and owners[0].poll() is None
        assert minecraft_session._endpoint().is_socket()
    finally:
        for owner in owners:
            terminate_child(owner)
    assert not minecraft_session._endpoint().exists()


@pytest.mark.parametrize("edition", [JAVA, ANDROID])
def test_minecraft_owner_uses_the_starting_launchers_display_for_each_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edition: str
) -> None:
    runtime = tmp_path / "run"
    runtime.mkdir(mode=0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setenv("DISPLAY", ":41")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("GAMESCOPE_WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("STEAMZERO_GAMEMODE_SESSION", raising=False)
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/desktop-fixture/bus")
    started = tmp_path / "client-environment.json"
    profile = MinecraftProfiles().create(edition)
    if edition == JAVA:
        world = _prism_fixture(profile, name="FixtureA")
        target = {"instance": world.parents[2].name}
    else:
        versions = profile.directory / ".var/app/io.mrarm.mcpelauncher/data/mcpelauncher/versions"
        library = versions / "1.26.60.8/lib/x86_64/libminecraftpe.so"
        library.parent.mkdir(parents=True)
        library.write_bytes(b"fixture")
        (versions / "versions.ini").write_text(
            "[1.26.60.8]\nversionName=1.26.60.8\n"
            "codes\\size=1\ncodes\\1\\arch=x86_64\ncodes\\1\\code=1266008\n",
            encoding="utf-8",
        )
        MinecraftJourney().request(
            {
                "action": "bedrock-gamertag",
                "componentId": edition,
                "profileId": profile.id,
                "gamertag": "Fixture Bedrock",
            }
        )
        archive = tmp_path / "Servidor Bedrock.zip"
        archive.write_bytes(b"fixture selecionada")
        target = {"bedrockArchive": archive.as_uri()}
    owners = []
    program = r"""
import json
import os
import subprocess
import sys
from pathlib import Path
from steamzero.adapters import minecraft_local, minecraft_session
from steamzero.adapters.lifecycle import ComponentLifecycle

output = Path(sys.argv[1])
minecraft_local._license_accepted = lambda: True
ComponentLifecycle.minecraft_flatpak = lambda *_: ("fixture",)

def run(self, match, *_):
    client = (
        "import json,os,sys;"
        "print(json.dumps({key: os.environ.get(key) for key in sys.argv[1:]}))"
    )
    snapshot = subprocess.check_output(
        (sys.executable, "-c", client, "DISPLAY", "WAYLAND_DISPLAY", "GDK_BACKEND",
         "DBUS_SESSION_BUS_ADDRESS", "WAYLAND_SOCKET", "FIXTURE_LAUNCHER_SECRET"),
        env=match.tiling.client_environment,
        timeout=2,
        text=True,
    )
    with self._lock:
        output.write_text(json.dumps({
            "backend": match.tiling.backend,
            "client": json.loads(snapshot),
            "ownerDisplay": os.environ["DISPLAY"],
            "profileId": match.host.profile.id,
            "archive": str(match.bedrock_archive) if match.bedrock_archive is not None else None,
        }), encoding="utf-8")
        match.phase = "running"
    match.stopping.wait(15)
    with self._lock:
        match.phase = "stopped"

minecraft_local.MinecraftLocal._run = run
raise SystemExit(minecraft_session._serve())
"""

    def spawn(argv: tuple[str, ...]) -> int:
        owner = subprocess.Popen(
            (argv[0], "-c", program, str(started)),
            start_new_session=True,
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")},
        )
        owners.append(owner)
        return owner.pid

    def wait_for(state: str) -> dict[str, Any]:
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            status, view = _call(url, bridge.token, "/minecraft/local")
            assert status == 200
            if view["state"] == state:
                return view
            time.sleep(0.025)
        pytest.fail(f"Minecraft did not reach {state}")

    monkeypatch.setattr(minecraft_session, "spawn_detached", spawn)
    bridge = LauncherBridge(
        sections=(HomeSection("library", "Biblioteca", ("fixture",)),),
        context_path=tmp_path / "context.json",
        on_launch=lambda *_: None,
        minecraft=MinecraftJourney(),
    )
    request = {
        "action": "local-start",
        "componentId": edition,
        "profileId": profile.id,
        "acceptLicense": False,
        "splitScreen": True,
        **target,
    }
    try:
        with bridge.serving() as url:
            status, observed = _call(url, bridge.token, "/minecraft", request)
            assert status == 200, observed
            first = wait_for("running")
            first_client = json.loads(started.read_text())
            assert first_client["client"]["DISPLAY"] == ":41"
            assert first["componentId"] == edition and first_client["profileId"] == profile.id
            monkeypatch.setenv("XDG_CURRENT_DESKTOP", "gamescope")
            monkeypatch.setenv("DISPLAY", ":55")
            monkeypatch.setenv("WAYLAND_DISPLAY", "gamescope-fixture")
            monkeypatch.setenv("GAMESCOPE_WAYLAND_DISPLAY", "gamescope-fixture")
            monkeypatch.setenv("GDK_BACKEND", "wayland")
            monkeypatch.setenv("WAYLAND_SOCKET", "14")
            monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/game-fixture/bus")
            monkeypatch.setenv("FIXTURE_LAUNCHER_SECRET", "private")
            assert _call(url, bridge.token, "/minecraft", request)[0] == 409
            assert wait_for("running")["sessionId"] == first["sessionId"]
            assert json.loads(started.read_text())["backend"] == "kwin-x11"
            stop = {"action": "local-stop", "componentId": edition, "sessionId": first["sessionId"]}
            assert _call(url, bridge.token, "/minecraft", stop)[0] == 200
            wait_for("stopped")
            forged = {**request, "displayEnvironment": {"DISPLAY": ":99"}}
            assert _call(url, bridge.token, "/minecraft", forged)[0] == 400
            with pytest.raises(SteamZeroError) as rejected:
                minecraft_session.RemoteMinecraftSession()._call(
                    {**request, "displayEnvironment": {"LD_PRELOAD": str(tmp_path / "invalid")}}
                )
            assert rejected.value.code == "E-API-SCHEMA"
            assert _call(url, bridge.token, "/minecraft", request)[0] == 200
            second = wait_for("running")
            assert second["sessionId"] != first["sessionId"] and second["wayland"]
            assert len(owners) == 1 and owners[0].poll() is None
            assert json.loads(started.read_text()) == {
                "backend": "gamescope",
                "ownerDisplay": ":41",
                "profileId": profile.id,
                "archive": str(tmp_path / "Servidor Bedrock.zip") if edition == ANDROID else None,
                "client": {
                    "DISPLAY": ":55",
                    "WAYLAND_DISPLAY": "gamescope-fixture",
                    "GDK_BACKEND": "wayland",
                    "DBUS_SESSION_BUS_ADDRESS": "unix:path=/game-fixture/bus",
                    "WAYLAND_SOCKET": None,
                    "FIXTURE_LAUNCHER_SECRET": None,
                },
            }
    finally:
        for owner in owners:
            terminate_child(owner)


def test_client_preparation_survives_closing_central_and_resumes_in_launcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = tmp_path / "run"
    runtime.mkdir(mode=0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    ready, release, installed = (tmp_path / name for name in ("ready", "release", "installed"))
    owner_fixture = tmp_path / "owner.py"
    owner_fixture.write_text(
        """
import time
from pathlib import Path
from types import SimpleNamespace
from steamzero.adapters import minecraft_journey, minecraft_session

root = Path(__file__).parent

class Runtime:
    def __init__(self, *_):
        pass

    def status(self, component_id):
        assert component_id in {"minecraft-java", "minecraft-bedrock"}
        return {
            "state": "installed" if (root / "installed").exists() else "missing",
            "origin": "flatpak", "executor": "flatpak", "installable": True,
        }

    def plan(self, component_id, action):
        assert (component_id, action) == ("minecraft-java", "install")
        return SimpleNamespace(plan_id="plan", confirm_token="confirm")

    def recover(self):
        return []

    def validate_apply(self, plan_id, token):
        assert (plan_id, token) == ("plan", "confirm")
        return {"adapterId": "minecraft-java", "action": "install", "executor": "flatpak"}

    def _apply_validated(self, plan_id):
        assert plan_id == "plan"
        (root / "ready").write_text("deployed, verification still running")
        deadline = time.monotonic() + 6
        while not (root / "release").exists():
            if time.monotonic() >= deadline:
                raise RuntimeError("fixture release did not arrive")
            time.sleep(0.03)
        (root / "installed").touch()
        return {"status": "ok"}

    def _abort_apply(self, plan_id):
        pass

minecraft_journey.ComponentLifecycle = Runtime
minecraft_session._IDLE_SECONDS = 0.5
raise SystemExit(minecraft_session._serve())
"""
    )
    owners: list[subprocess.Popen[bytes]] = []
    opened: list[tuple[str, str | None]] = []
    opening_attempts: list[str | None] = []

    def spawn(_argv: tuple[str, ...]) -> int:
        owner = subprocess.Popen(
            [sys.executable, str(owner_fixture)],
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "src")},
            start_new_session=True,
        )
        owners.append(owner)
        return owner.pid

    def make_journey() -> MinecraftJourney:
        journey = MinecraftJourney(persist_preparations=True)
        monkeypatch.setattr(
            journey,
            "_lifecycle_factory",
            lambda _: SimpleNamespace(
                status=lambda _: {
                    "state": (
                        "installed"
                        if installed.exists()
                        else "unavailable"
                        if ready.exists()
                        else "missing"
                    ),
                    "origin": "flatpak",
                    "executor": "flatpak",
                    "installable": True,
                }
            ),
        )

        def open_profile(component_id: str, profile_id: str | None) -> dict[str, Any]:
            opening_attempts.append(profile_id)
            if len(opening_attempts) == 1:
                raise SteamZeroError("E-COMPONENT-DEGRADED", detail="O provedor não abriu.")
            opened.append((component_id, profile_id))
            assert profile_id is not None
            return {
                "status": "requested",
                "profile": MinecraftProfiles().get(component_id, profile_id).public_view(),
            }

        monkeypatch.setattr(journey, "_open_profile", open_profile)
        return journey

    @contextmanager
    def central_bridge(dashboard: DesktopDashboard):
        with StateStore(tmp_path / "central.db") as store:
            store.migrate()
            coordinator = ExperienceCoordinator(
                LinuxDesktopContext(which=lambda _: None), (), store
            )
            with DesktopControlServer(coordinator, "fixture", dashboard) as central:
                thread = threading.Thread(
                    target=central.serve_forever, kwargs={"poll_interval": 0.02}
                )
                thread.start()
                try:
                    yield f"http://127.0.0.1:{central.server_port}", central.token
                finally:
                    central.shutdown()
                    thread.join()

    monkeypatch.setattr(minecraft_session, "spawn_detached", spawn)
    endpoint = "/minecraft"
    selected = MinecraftProfiles().create(JAVA)
    request = {"componentId": JAVA, "profileId": selected.id}
    try:
        dashboard = DesktopDashboard()
        monkeypatch.setattr(dashboard, "_minecraft", make_journey())
        with central_bridge(dashboard) as (url, token):
            status, pending = _call(url, token, "/minecraft/profile/open", request)
            assert status == 200 and pending["status"] == "preparing"
            assert ids.is_ulid(pending["jobId"])
            poll_payload = {"componentId": JAVA, "jobId": pending["jobId"]}
            status, response = _call(url, token, "/minecraft/profile/prepare", poll_payload)
            assert status == 200 and response["jobId"] == pending["jobId"]
            assert response["status"] == "preparing"
        deadline = time.monotonic() + 3
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.03)
        assert ready.exists()
        time.sleep(1)
        assert len(owners) == 1 and owners[0].poll() is None
        assert not opened and not installed.exists()
        edition = AdapterRegistry.bundled().get(JAVA)
        with StateStore(tmp_path / "central.db") as store:
            # The client can temporarily look unavailable during its verification.
            runtime_status = dashboard._minecraft._lifecycle_factory(store)
            row = dashboard._component_row(edition, runtime_status, conflicts=False)
        assert row["profilesPreparing"] and row["profilesCanPrepare"]
        assert not row["profilesAvailable"]
        expected_preparation = {**poll_payload, "profileId": selected.id}
        assert row["profilePreparation"] == expected_preparation

        reopened = LauncherBridge(
            sections=(HomeSection("library", "Biblioteca", ("fixture",)),),
            context_path=tmp_path / "context.json",
            on_launch=lambda *_: None,
            minecraft=make_journey(),
        )
        with reopened.serving() as url:
            status, catalog = _call(url, reopened.token, endpoint)
            assert status == 200
            java = next(row for row in catalog["editions"] if row["id"] == JAVA)
            assert java["preparing"] and java["canPrepare"] and not java["available"]
            assert catalog["pendingProfilePreparation"] == expected_preparation
            assert (
                _call(url, reopened.token, endpoint, {"componentId": JAVA, "action": "create"})[0]
                == 409
            )
            status, resumed = _call(
                url,
                reopened.token,
                endpoint,
                {**request, "action": "open"},
            )
            assert status == 200 and resumed["jobId"] == pending["jobId"]
            assert _call(url, reopened.token, endpoint)[1]["pendingProfilePreparation"] == {
                "componentId": JAVA,
                "jobId": pending["jobId"],
                "profileId": selected.id,
            }
            with pytest.raises(SteamZeroError, match="Preparação de cliente Minecraft inválida"):
                minecraft_session.RemoteMinecraftSession().preparation("retroarch")

        restarted = LauncherBridge(
            sections=(HomeSection("library", "Biblioteca", ("fixture",)),),
            context_path=tmp_path / "context.json",
            on_launch=lambda *_: None,
            minecraft=make_journey(),
        )
        with restarted.serving() as url:
            assert _call(url, restarted.token, endpoint)[1]["pendingProfilePreparation"] == {
                "componentId": JAVA,
                "jobId": pending["jobId"],
                "profileId": selected.id,
            }
            release.touch()
            poll = {**poll_payload, "action": "prepare-profile"}
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                status, result = _call(url, restarted.token, endpoint, poll)
                assert status == 200
                if result.get("progress") == {"stage": "opening-interrupted"}:
                    break
                time.sleep(0.05)
            assert result.get("progress") == {"stage": "opening-interrupted"}
            assert opening_attempts == [selected.id] and not opened
        central = DesktopDashboard()
        monkeypatch.setattr(central, "_minecraft", make_journey())
        with central_bridge(central) as (url, token):
            route = "/minecraft/profile/prepare"
            assert _call(url, token, route, {**poll_payload, "retryOpening": 1})[0] == 400
            assert _call(url, token, route, poll_payload)[1]["progress"] == {
                "stage": "opening-interrupted"
            }
            assert opening_attempts == [selected.id]
            confirmation = {"status": "requested", "profile": selected.public_view()}
            assert _call(url, token, route, {**poll_payload, "retryOpening": True}) == (
                200,
                confirmation,
            )
            assert _call(url, token, route, poll_payload) == (200, confirmation)
            assert len(MinecraftProfiles().list(JAVA)) == 1
            assert installed.exists() and opened == [(JAVA, selected.id)]
            assert opening_attempts == [selected.id, selected.id]
        continued = LauncherBridge(
            sections=(HomeSection("library", "Biblioteca", ("fixture",)),),
            context_path=tmp_path / "context.json",
            on_launch=lambda *_: None,
            minecraft=make_journey(),
        )
        with continued.serving() as url:
            assert _call(url, continued.token, endpoint, poll) == (200, confirmation)
        assert opening_attempts == [selected.id, selected.id]
        assert len(owners) == 1
    finally:
        release.touch()
        for owner in owners:
            terminate_child(owner)


@pytest.mark.parametrize("edition", [JAVA, ANDROID])
def test_profile_recovery_is_scoped_to_the_observed_match_and_keeps_the_preference(
    edition: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    members = MinecraftProfiles()
    host, guest = members.create(edition), members.create(edition)
    if edition == JAVA:
        _prism_fixture(host, name="HostUser")
        _prism_fixture(guest, name="GuestUser")
        accounts = guest.directory / "launcher/accounts.json"
        revoked = json.loads(accounts.read_text())
        revoked["accounts"][0].pop("msa")
        revoked["accounts"][0]["ygg"] = {"exp": 1}
        accounts.write_text(json.dumps(revoked))
        assert guest.public_view()["playerName"] == "GuestUser"
        assert guest.public_view()["accountState"] == "sign-in"
        assert guest.java_identity() == (None, None)
    session = ids.new_ulid()
    local = MinecraftLocal()
    world = {
        "state": "running",
        "sessionId": session,
        "componentId": edition,
        "hostProfileId": host.id,
        "players": [{"profileId": host.id, "name": "Anfitrião"}],
    }
    monkeypatch.setattr(local, "view", lambda: world)
    launches = []

    def spawn(argv):
        launches.append(tuple(argv))
        return 123

    journey = MinecraftJourney(
        local=local,
        lifecycle_factory=lambda store: _InstalledRuntime(
            store, AdapterRegistry.bundled(), which=lambda _: "/usr/bin/flatpak", spawn=spawn
        ),
    )
    journey.request({"action": "open", "componentId": edition, "profileId": host.id})
    bridge = LauncherBridge(
        sections=(HomeSection("library", "Biblioteca", ("fixture",)),),
        context_path=tmp_path / "context.json",
        on_launch=lambda *_: None,
        minecraft=journey,
    )
    request = {
        "action": "recover-profile",
        "componentId": edition,
        "profileId": guest.id,
        "sessionId": session,
    }
    with bridge.serving() as url:
        assert (
            _call(url, bridge.token, "/minecraft", {**request, "sessionId": ids.new_ulid()})[0]
            == 409
        )
        assert _call(url, bridge.token, "/minecraft", {**request, "profileId": host.id})[0] == 409
        without_session = {key: value for key, value in request.items() if key != "sessionId"}
        host_recovery = {**without_session, "profileId": host.id}
        assert _call(url, bridge.token, "/minecraft", host_recovery)[0] == 409
        players = world["players"]
        world.update(state="starting", players=[])
        assert _call(url, bridge.token, "/minecraft", host_recovery)[0] == 409
        world.update(state="running", players=players)
        assert len(launches) == 1
        status, response = _call(url, bridge.token, "/minecraft", request)
        assert status == 200 and response["profile"]["id"] == guest.id
        assert len(launches) == 2 and f"HOME={guest.directory}" in launches[-1]
        assert _call(url, bridge.token, "/minecraft")[1]["preferredProfile"]["profileId"] == host.id
        assert _call(url, bridge.token, "/minecraft/local")[1]["sessionId"] == session
        assert world["players"] == [{"profileId": host.id, "name": "Anfitrião"}]
        if edition == JAVA:
            assert response["profile"]["accountState"] == "sign-in"
            path = f"/minecraft/profile?componentId={edition}&profileId={guest.id}"
            for invalid_refresh in ("", " ", None, 123):
                revoked["accounts"][0]["msa"] = {"refresh_token": invalid_refresh, "exp": 1}
                accounts.write_text(json.dumps(revoked))
                assert _call(url, bridge.token, path)[1]["accountState"] == "sign-in"
            revoked["accounts"][0]["msa"] = {"refresh_token": "fixture-not-published", "exp": 1}
            accounts.write_text(json.dumps(revoked))
            state = _call(url, bridge.token, path)[1]
            assert state["accountState"] == "remembered"
            assert "fixture-not-published" not in json.dumps(state)
            revoked["accounts"][0]["entitlement"] = {
                "ownsMinecraft": False,
                "canPlayMinecraft": False,
            }
            accounts.write_text(json.dumps(revoked))
            assert _call(url, bridge.token, path)[1]["accountState"] == "license-required"
            status, blocked = _call(
                url,
                bridge.token,
                "/minecraft",
                {**request, "action": "local-join", "instance": "Instância A"},
            )
            assert status == 409 and "acesso ao Minecraft Java" in blocked["error"]
            host_path = f"/minecraft/profile?componentId={edition}&profileId={host.id}"
            assert _call(url, bridge.token, host_path)[1]["accountState"] == "remembered"
            assert world["players"] == [{"profileId": host.id, "name": "Anfitrião"}]
            assert len(launches) == 2


@pytest.mark.parametrize("edition", [JAVA, ANDROID])
def test_solo_request_reaches_only_the_matching_local_session(
    edition: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = MinecraftProfiles().create(edition)
    session = ids.new_ulid()
    local = MinecraftLocal()
    view = {"state": "running", "sessionId": session, "componentId": edition, "players": []}
    monkeypatch.setattr(local, "view", lambda: view)
    calls = []

    def solo(profile_id, *, session_id):
        calls.append((profile_id, session_id))
        return {**view, "soloPending": True}

    monkeypatch.setattr(local, "return_to_solo", solo)
    owner = MinecraftJourney(local=local)
    journey = MinecraftJourney()
    monkeypatch.setattr(
        journey._remote, "_call", lambda payload, **_: owner.request(payload, private_session=True)
    )
    bridge = LauncherBridge(
        sections=(HomeSection("library", "Biblioteca", ("fixture",)),),
        context_path=tmp_path / "context.json",
        on_launch=lambda *_: None,
        minecraft=journey,
    )
    payload = {"action": "local-solo", "componentId": edition, "profileId": profile.id}
    with bridge.serving() as url:
        assert _call(url, bridge.token, "/minecraft", payload)[0] == 400
        status, result = _call(url, bridge.token, "/minecraft", {**payload, "sessionId": session})
        assert status == 200 and result["soloPending"] is True
    assert calls == [(profile.id, session)]


def test_launcher_changes_java_roster_only_in_the_selected_world(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    launch = ClientLaunch(("fixture-client",))
    release_guest = threading.Event()
    guest_finished = threading.Event()
    transfer_seen = threading.Event()
    offline = False

    def prepare_guest() -> None:
        observer = net._TRANSFER_OBSERVER.get()
        assert observer is not None
        observer.progress(4, 8)
        transfer_seen.set()
        assert release_guest.wait(timeout=8)
        if offline:
            raise SteamZeroError("E-NET-OFFLINE", detail="Rede indisponível no teste.")

    players = [
        LocalPlayer(
            MinecraftProfiles().create(JAVA),
            "Vanilla",
            "26.3",
            f"Fixture_{index}",
            lambda *_: pytest.fail("The launcher test does not start a Minecraft client."),
            prepare_client=prepare_guest if index else None,
        )
        for index in range(4)
    ]
    by_profile = {player.profile.id: player for player in players}
    local = MinecraftLocal()
    match = minecraft_local._Match(
        players[0], KWinTiling(enabled=False), split_screen=True, phase="running"
    )

    restored_controls = []

    def connect_client(match, player, *, choice=None):
        process = SimpleNamespace(returncode=None)
        process.poll = lambda: process.returncode
        if choice is not None:
            restored_controls.append(choice)
        match.clients[player.profile.id] = minecraft_local._Client(
            player,
            process,
            launch,
            ExitStack(),
            choice.mode if choice is not None else launch.mode,
            0,
            time.monotonic(),
            None,
            "connected",
        )

    def close_fixture_client(process, **_):
        process.returncode = 0

    monkeypatch.setattr(local, "_spawn_client", connect_client)
    monkeypatch.setattr(minecraft_local, "terminate_child", close_fixture_client)
    local._match = match
    connect_client(match, players[0])
    original_host = match.clients[players[0].profile.id]
    prepare_join = local._prepare_join

    def observe_preparation(*args):
        try:
            prepare_join(*args)
        finally:
            guest_finished.set()

    monkeypatch.setattr(local, "_prepare_join", observe_preparation)
    owner = MinecraftJourney(local=local)
    monkeypatch.setattr(owner, "_local_player", lambda profile, *_, **__: by_profile[profile.id])
    provider_launches = []

    def launch_provider(argv):
        provider_launches.append(tuple(argv))
        return 123

    journey = MinecraftJourney(
        lifecycle_factory=lambda store: _InstalledRuntime(
            store,
            AdapterRegistry.bundled(),
            which=lambda _: "/usr/bin/flatpak",
            spawn=launch_provider,
        )
    )
    owner_calls = []

    def call_owner(payload, **_):
        owner_calls.append(payload["action"])
        if payload == {"action": "view"}:
            return local.view()
        return owner.request(payload, private_session=True)

    monkeypatch.setattr(journey._remote, "_call", call_owner)
    bridge = LauncherBridge(
        sections=(HomeSection("library", "Biblioteca", ("fixture",)),),
        context_path=tmp_path / "context.json",
        on_launch=lambda *_: None,
        minecraft=journey,
    )
    with bridge.serving() as url:

        def request(action, **fields):
            return _call(
                url, bridge.token, "/minecraft", {"action": action, "componentId": JAVA, **fields}
            )

        for action, fields in (
            ("local-join", {"profileId": players[1].profile.id, "instance": "Vanilla"}),
            ("local-leave", {"profileId": players[0].profile.id}),
            ("local-stop", {}),
        ):
            assert request(action, **fields)[0] == 400
            assert request(action, sessionId="malformed", **fields)[0] == 400
        assert not owner_calls
        stale_session = ids.new_ulid()
        status, _ = request(
            "local-join",
            sessionId=stale_session,
            profileId=players[1].profile.id,
            instance="Vanilla",
        )
        assert status == 409
        assert request("local-stop", sessionId=stale_session)[0] == 409
        assert (
            request("local-leave", sessionId=stale_session, profileId=players[0].profile.id)[0]
            == 409
        )
        assert len(local.view()["players"]) == 1
        first_guest = players[1].profile.id
        guest_fields = {"sessionId": match.id, "profileId": first_guest, "instance": "Vanilla"}
        offline = True
        status, world = request("local-join", **guest_fields)
        assert status == 200 and world["preparingProfileId"] == first_guest
        failed_attempt = world["joinPreparationId"]
        assert ids.is_ulid(failed_attempt)
        assert len(world["players"]) == 1
        assert world["players"][0]["connection"] == "connected"
        assert transfer_seen.wait(timeout=5)
        polled = _call(url, bridge.token, "/minecraft/local")[1]
        assert polled["guestPreparationProgress"] == {"current": 4, "total": 8}
        assert polled["sessionId"] == match.id
        assert request("recover-profile", sessionId=match.id, profileId=first_guest)[0] == 409
        assert request("local-join", **guest_fields)[1]["preparingProfileId"] == first_guest
        assert (
            request("local-join", **{**guest_fields, "profileId": players[2].profile.id})[0] == 409
        )
        release_guest.set()
        assert guest_finished.wait(timeout=5)
        failed = local.view()
        assert failed["failedProfileId"] == first_guest
        assert "Rede indisponível" in failed["message"]
        assert len(failed["players"]) == 1
        assert failed["guestPreparationProgress"] is None
        offline = False

        guest_finished.clear()
        release_guest.clear()
        _, new_attempt = request("local-join", **guest_fields)
        assert new_attempt["preparingProfileId"] == first_guest
        cancelled_attempt = new_attempt["joinPreparationId"]
        assert ids.is_ulid(cancelled_attempt) and cancelled_attempt != failed_attempt
        cancel_fields = {"sessionId": match.id, "profileId": first_guest}
        assert request("local-cancel-join", **cancel_fields, joinPreparationId="invalid")[0] == 400
        assert (
            request("local-cancel-join", **cancel_fields, joinPreparationId=failed_attempt)[0]
            == 409
        )
        assert not local.view()["guestJoinCancelling"]
        status, world = request(
            "local-cancel-join", **cancel_fields, joinPreparationId=cancelled_attempt
        )
        assert status == 200 and world["guestJoinCancelling"]
        release_guest.set()
        assert guest_finished.wait(timeout=5)
        cancelled = local.view()
        assert cancelled["preparingProfileId"] is None and len(cancelled["players"]) == 1
        assert cancelled["guestPreparationProgress"] is None

        guest_finished.clear()
        release_guest.clear()
        status, pending = request("local-join", **guest_fields)
        assert status == 200 and pending["preparingProfileId"] == first_guest
        status, kept = request(
            "local-resize", sessionId=match.id, profileId=players[0].profile.id, playerCount=1
        )
        assert status == 200 and kept["guestJoinCancelling"]
        assert kept["targetPlayerCount"] is None and kept["sessionId"] == match.id
        release_guest.set()
        assert guest_finished.wait(timeout=5)
        assert local.view()["preparingProfileId"] is None
        assert list(match.clients.values()) == [original_host]

        for count, player in enumerate(players[1:], start=2):
            release_guest.clear()
            guest_finished.clear()
            status, world = request(
                "local-join", sessionId=match.id, profileId=player.profile.id, instance="Vanilla"
            )
            assert status == 200
            assert world["sessionId"] == match.id and world["splitScreen"]
            assert world["preparingProfileId"] == player.profile.id
            if player.profile.id == first_guest:
                assert (
                    request(
                        "local-cancel-join", **cancel_fields, joinPreparationId=cancelled_attempt
                    )[0]
                    == 409
                )
                assert not local.view()["guestJoinCancelling"]
            release_guest.set()
            assert guest_finished.wait(timeout=5)
            world = _call(url, bridge.token, "/minecraft/local")[1]
            assert world["preparingProfileId"] is None and world["failedProfileId"] is None
            assert [row["profileId"] for row in world["players"]] == [
                joined.profile.id for joined in players[:count]
            ]
        assert (
            request("local-cancel-join", **cancel_fields, joinPreparationId=cancelled_attempt)[0]
            == 409
        )
        assert len(local.view()["players"]) == 4
        disconnected = match.clients[first_guest]
        disconnected.connection = "reconnecting"
        disconnected.reconnect_id = ids.new_ulid()
        disconnected.control_mode = "touch"
        recovery = {"sessionId": match.id, "profileId": first_guest}
        assert request("recover-profile", **recovery, reconnectId=ids.new_ulid())[0] == 409
        assert not provider_launches and disconnected.process.poll() is None
        status, result = request(
            "recover-profile", **recovery, reconnectId=disconnected.reconnect_id
        )
        assert status == 200 and result["profile"]["id"] == first_guest
        assert len(provider_launches) == 1
        assert f"HOME={players[1].profile.directory}" in provider_launches[0]
        assert disconnected.process.poll() == 0 and first_guest not in match.clients
        assert match.clients[players[0].profile.id] is original_host
        assert len(match.clients) == 3 and original_host.process.poll() is None
        assert (
            request("recover-profile", **recovery, reconnectId=disconnected.reconnect_id)[0] == 409
        )

        guest_finished.clear()
        status, world = request("local-join", **guest_fields)
        assert status == 200 and world["preparingProfileId"] == first_guest
        assert guest_finished.wait(timeout=5)
        assert len(match.clients) == 4 and restored_controls == [InputChoice("touch")]
        resize_fields = {"sessionId": match.id, "profileId": players[0].profile.id}
        assert request("local-resize", **resize_fields, playerCount=True)[0] == 400
        assert request("local-resize", **resize_fields, playerCount=5)[0] == 400
        assert request("local-resize", **recovery, playerCount=2)[0] == 409
        status, world = request("local-resize", **resize_fields, playerCount=2)
        assert status == 200 and world["targetPlayerCount"] == 2 and not world["soloPending"]
        local._apply_player_count(match)
        assert len(match.clients) == 2 and match.clients[players[0].profile.id] is original_host
        assert request("local-resize", **resize_fields, playerCount=3)[0] == 409
        status, world = request("local-solo", sessionId=match.id, profileId=players[0].profile.id)
        assert status == 200 and world["soloPending"]
        local._apply_player_count(match)
        world = local.view()
        assert world["sessionId"] == match.id and world["state"] == "running"
        assert len(match.clients) == 1 and match.clients[players[0].profile.id] is original_host
        assert original_host.process.poll() is None


@pytest.mark.parametrize("edition", [JAVA, ANDROID])
def test_reconnect_routes_only_the_selected_profile_to_its_game_session(
    edition: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    player = MinecraftProfiles().create(edition)
    session_id = ids.new_ulid()
    reconnect_id = ids.new_ulid()
    local = MinecraftLocal()
    world: dict[str, Any] = {
        "state": "running",
        "sessionId": session_id,
        "componentId": edition,
        "players": [
            {
                "profileId": player.id,
                "name": "Jogador",
                "connection": "reconnecting",
                "reconnectId": reconnect_id,
            }
        ],
    }
    calls: list[tuple[str, str, str]] = []
    monkeypatch.setattr(local, "view", lambda: world)

    def reconnect(profile_id: str, *, session_id: str, reconnect_id: str) -> dict[str, Any]:
        calls.append((profile_id, session_id, reconnect_id))
        world["players"][0].update(connection="connecting")
        return world

    monkeypatch.setattr(local, "reconnect", reconnect)
    owner = MinecraftJourney(local=local)
    journey = MinecraftJourney()
    monkeypatch.setattr(
        journey._remote,
        "_call",
        lambda payload, **_: (
            local.view()
            if payload["action"] == "view"
            else owner.request(payload, private_session=True)
        ),
    )
    bridge = LauncherBridge(
        sections=(HomeSection("library", "Biblioteca", ("fixture",)),),
        context_path=tmp_path / "context.json",
        on_launch=lambda *_: None,
        minecraft=journey,
    )
    request = {"action": "local-reconnect", "componentId": edition, "profileId": player.id}
    with bridge.serving() as url:
        status, view = _call(url, bridge.token, "/minecraft/local")
        assert status == 200 and view["players"][0]["reconnectId"] == reconnect_id
        assert _call(url, bridge.token, "/minecraft", request)[0] == 400
        request["sessionId"] = session_id
        assert _call(url, bridge.token, "/minecraft", request)[0] == 400
        request["reconnectId"] = reconnect_id
        assert _call(url, bridge.token, "/minecraft", {**request, "extra": True})[0] == 400
        status, view = _call(url, bridge.token, "/minecraft", request)
        assert status == 200 and view["sessionId"] == session_id
        assert view["players"][0]["connection"] == "connecting"
        assert "reconnectId" not in view["players"][0]
    assert calls == [(player.id, session_id, reconnect_id)]


def test_external_menu_routes_to_the_observed_minecraft_match_and_rejects_stale_focus(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    world: dict[str, Any] = {"state": "idle", "sessionId": None}
    journey = MinecraftJourney()
    monkeypatch.setattr(journey, "local_view", lambda: world.copy())
    bridge = LauncherBridge(
        sections=(HomeSection("library", "Biblioteca", ("fixture",)),),
        context_path=tmp_path / "context.json",
        on_launch=lambda *_: None,
        minecraft=journey,
    )
    first_id, next_id = ids.new_ulid(), ids.new_ulid()
    with bridge.serving() as base, publish_menu_endpoint(base, bridge.token):
        assert not request_session_menu()
        assert _call(base, "wrong", "/session/menu")[0] == 403
        assert _call(base, bridge.token, "/session/menu") == (
            200,
            {"sequence": 0, "sessionId": None},
        )

        world.update(state="running", sessionId=first_id)
        assert request_session_menu() and request_session_menu()
        first_intent = {"sequence": 2, "sessionId": first_id}
        assert _call(base, bridge.token, "/session/menu") == (200, first_intent)
        assert _call(base, bridge.token, "/session/menu/focus", first_intent) == (
            200,
            {"accepted": False},
        )
        assert (
            _call(base, bridge.token, "/session/menu/focus", {**first_intent, "sequence": True})[0]
            == 400
        )
        assert (
            _call(base, bridge.token, "/session/menu/focus", {**first_intent, "sequence": 1})[0]
            == 409
        )

        world.update(sessionId=next_id)
        assert _call(base, bridge.token, "/session/menu/focus", first_intent)[0] == 409
        assert not request_session_menu(first_id)
        assert request_session_menu(next_id)
        assert _call(base, bridge.token, "/session/menu") == (
            200,
            {"sequence": 1, "sessionId": next_id},
        )
        player = ids.new_ulid()
        world["players"] = [{"profileId": player}]
        assert not request_session_menu(next_id, ids.new_ulid())
        assert request_session_menu(next_id, player)
        assert _call(base, bridge.token, "/session/menu") == (
            200,
            {"sequence": 2, "sessionId": next_id, "profileId": player},
        )
        world.update(state="stopped")
        assert not request_session_menu(next_id)


def test_launcher_uses_saved_profiles_destinations_and_favorites_over_its_bridge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    spawned: list[tuple[str, ...]] = []

    def spawn(argv: Sequence[str]) -> int:
        spawned.append(tuple(argv))
        return 246

    def lifecycle(store: StateStore) -> ComponentLifecycle:
        return _InstalledRuntime(
            store, AdapterRegistry.bundled(), which=lambda _: "/usr/bin/flatpak", spawn=spawn
        )

    journey = MinecraftJourney(lifecycle_factory=lifecycle)
    bridge = LauncherBridge(
        sections=(HomeSection("library", "Biblioteca", ("fixture",)),),
        context_path=tmp_path / "context.json",
        on_launch=lambda *_: None,
        minecraft=journey,
        roblox=RobloxFavorites(which=lambda _: None),
    )
    with bridge.serving() as url:
        assert _call(url, "bad", "/minecraft")[0] == 403
        model = _call(url, bridge.token, "/model")[1]
        assert model["minecraftAvailable"] is True
        assert model["robloxFavoritesAvailable"] is True
        assert _call(url, bridge.token, "/roblox") == (
            200,
            {
                "favorites": [],
                "canOpenPage": False,
                "discovery": {"state": "unavailable", "shelves": []},
            },
        )
        status, catalog = _call(url, bridge.token, "/minecraft")
        assert status == 200
        assert [edition["id"] for edition in catalog["editions"]] == [JAVA, ANDROID]

        create = {"action": "create", "componentId": JAVA}
        status, requested = _call(url, bridge.token, "/minecraft", create)
        assert status == 200 and requested["status"] == "requested"
        profile_id = requested["profile"]["id"]
        profile = MinecraftProfiles().get(JAVA, profile_id)
        assert profile.java_identity() == (None, None)
        starter = JavaDestination("Minecraft Java")
        assert profile.java_destinations() == [starter]
        assert profile.java_managed_input_release(starter) == "26.3"
        world = _prism_fixture(profile, name="JogadorA")
        second_id = _call(url, bridge.token, "/minecraft", create)[1]["profile"]["id"]
        second = MinecraftProfiles().get(JAVA, second_id)
        second_world = _prism_fixture(second, name="JogadorB")
        assert spawned[0][-2:] == ("--dir", str(profile.directory / "launcher"))

        route = f"/minecraft/profile?componentId={JAVA}&profileId={profile_id}"
        data = _call(url, bridge.token, route)[1]
        assert data["playerName"] == "JogadorA" and "private" not in json.dumps(data)
        target = {"instance": "Instância A", "kind": "world", "value": "Meu Mundo"}
        assert target in data["destinations"]
        assert data["localInstances"] == [
            {"instance": "Instância A", "version": "26.1"},
            {"instance": "Minecraft Java", "version": "26.3"},
        ]
        assert data["recent"] is None
        _set_minecraft_version(world, "1.19.4")
        updated = _call(url, bridge.token, route)[1]
        assert updated["destinations"] == [
            {"instance": "Instância A", "kind": "instance", "value": ""},
            starter.public_view(),
        ]
        assert updated["localInstances"] == [{"instance": "Minecraft Java", "version": "26.3"}]
        _set_minecraft_version(world, "1.20.1")

        identity = {"componentId": JAVA, "profileId": profile_id}
        chosen = {"mode": "keyboard-mouse", "deviceId": None}
        status, selected = _call(
            url, bridge.token, "/minecraft", {**identity, "action": "controls", "controls": chosen}
        )
        assert status == 200 and selected["profile"]["controls"] == chosen
        second_route = f"/minecraft/profile?componentId={JAVA}&profileId={second_id}"
        assert _call(url, bridge.token, second_route)[1]["controls"]["mode"] == "auto"
        favorite = {**identity, "action": "favorite", "destination": target, "enabled": True}
        assert _call(url, bridge.token, "/minecraft", favorite)[1]["profile"]["favorites"] == [
            target
        ]
        with minecraft_journey._selection_lock(profile):
            assert _call(url, bridge.token, "/minecraft", {**favorite, "enabled": False})[0] == 409
            assert _call(url, bridge.token, route)[1]["favorites"] == [target]
            status, updated = _call(
                url,
                bridge.token,
                "/minecraft",
                {**identity, "profileId": second_id, "action": "controls", "controls": chosen},
            )
            assert status == 200 and updated["profile"]["controls"] == chosen
        level_data = world / "level.dat"
        os.utime(level_data, (10, 10))
        with monkeypatch.context() as clock:
            clock.setattr(minecraft_journey, "time_ns", lambda: 25_000_000_000)
            status, result = _call(
                url,
                bridge.token,
                "/minecraft",
                {**identity, "action": "play", "destination": target},
            )
        assert status == 200 and result["status"] == "requested"
        assert result["requestedInput"] == chosen
        assert "--nodevice=input" in spawned[-1]
        assert spawned[-1][-3:] == (
            "--launch=Instância A",
            "--profile=JogadorA",
            "--world=Meu Mundo",
        )
        assert _call(url, bridge.token, route)[1]["recent"] is None
        preference = minecraft_journey._selection_path(profile)
        legacy = json.loads(preference.read_text(encoding="utf-8"))
        legacy["javaRecentWorldRequest"] = legacy.pop("javaRecentLaunch")
        preference.write_text(json.dumps(legacy), encoding="utf-8")
        level_data.write_bytes(b"fixture save")
        os.utime(level_data, (26, 26))
        assert _call(url, bridge.token, route)[1]["recent"] == target

        resume = {**identity, "action": "resume"}
        assert _call(url, bridge.token, "/minecraft", resume)[0] == 200
        assert spawned[-1] == spawned[-2]
        assert _call(url, bridge.token, "/minecraft", {**resume, "profileId": second_id})[0] == 409
        assert _call(url, bridge.token, "/minecraft", {**resume, "componentId": ANDROID})[0] == 409
        assert len(spawned) == 4

        accounts = profile.directory / "launcher/accounts.json"
        previous_accounts = accounts.read_text(encoding="utf-8")
        original_launch = ComponentLifecycle.minecraft_profile_launch

        def switch_prism_after_building_command(lifecycle, *args, **kwargs):
            prepared_launch = original_launch(lifecycle, *args, **kwargs)
            account_data = json.loads(previous_accounts)
            account_data["accounts"][0]["profile"]["id"] = "c" * 32
            accounts.write_text(json.dumps(account_data), encoding="utf-8")
            return prepared_launch

        with monkeypatch.context() as account_change:
            account_change.setattr(
                ComponentLifecycle, "minecraft_profile_launch", switch_prism_after_building_command
            )
            status, error = _call(url, bridge.token, "/minecraft", resume)
        assert status == 409 and "A conta deste perfil mudou" in error["error"]
        assert len(spawned) == 4
        assert _call(url, bridge.token, route)[1]["recent"] == target
        accounts.write_text(previous_accounts, encoding="utf-8")

        (world / "level.dat").unlink()
        assert _call(url, bridge.token, "/minecraft", resume)[0] == 409
        assert len(spawned) == 4
        status, removed = _call(url, bridge.token, "/minecraft", {**favorite, "enabled": False})
        assert status == 200
        assert removed["profile"]["favorites"] == []
        assert removed["profile"]["recent"] == target
        assert _call(url, bridge.token, "/minecraft", favorite)[0] == 409
        manual = JavaDestination(starter.instance, "world", "Visita")
        manual_world = (
            second.directory
            / "launcher"
            / "instances"
            / starter.instance
            / ".minecraft"
            / "saves"
            / manual.value
        )
        manual_world.mkdir(parents=True)
        manual_save = manual_world / "level.dat"
        manual_save.write_bytes(b"old save")
        os.utime(manual_save, (20, 20))
        other_save = second_world / "level.dat"
        other_save.write_bytes(b"save in another instance")
        os.utime(other_save, (60, 60))
        with monkeypatch.context() as clock:
            clock.setattr(minecraft_journey, "time_ns", lambda: 50_000_000_000)
            status, opened = _call(
                url,
                bridge.token,
                "/minecraft",
                {
                    **identity,
                    "profileId": second_id,
                    "action": "play",
                    "destination": starter.public_view(),
                },
            )
        assert status == 200 and opened["recent"] == starter.public_view()
        assert spawned[-1][-2:] == ("--launch=Minecraft Java", "--profile=JogadorB")
        assert _call(url, bridge.token, second_route)[1]["recent"] == starter.public_view()
        manual_save.write_bytes(b"manually selected save")
        os.utime(manual_save, (55, 55))
        assert _call(url, bridge.token, second_route)[1]["recent"] == manual.public_view()
        status, waiting = _call(
            url,
            bridge.token,
            "/minecraft",
            {**identity, "profileId": second_id, "action": "play", "destination": target},
        )
        assert status == 200 and waiting["recent"] == manual.public_view()
        assert _call(url, bridge.token, second_route)[1]["recent"] == manual.public_view()
        assert _call(url, bridge.token, "/minecraft", {**resume, "profileId": second_id})[0] == 200
        assert spawned[-1][-3:] == (
            "--launch=Minecraft Java",
            "--profile=JogadorB",
            "--world=Visita",
        )
        other_instance = JavaDestination(target["instance"])
        with monkeypatch.context() as clock:
            clock.setattr(minecraft_journey, "time_ns", lambda: 70_000_000_000)
            status, pending = _call(
                url,
                bridge.token,
                "/minecraft",
                {
                    **identity,
                    "profileId": second_id,
                    "action": "play",
                    "destination": other_instance.public_view(),
                },
            )
        assert status == 200 and pending["recent"] == manual.public_view()
        assert spawned[-1][-2:] == ("--launch=Instância A", "--profile=JogadorB")
        restarted = MinecraftJourney(lifecycle_factory=lifecycle)
        assert restarted.profile_view(JAVA, second_id)["recent"] == manual.public_view()
        other_save.write_bytes(b"save after opening the other instance")
        os.utime(other_save, (75, 75))
        assert restarted.profile_view(JAVA, second_id)["recent"] == target

        status, recovery = _call(
            url, bridge.token, "/minecraft", {**identity, "action": "recover-profile"}
        )
        assert status == 200 and recovery["profile"]["id"] == profile_id
        assert spawned[-1][-2:] == ("--dir", str(profile.directory / "launcher"))
        assert _call(url, bridge.token, "/minecraft")[1]["preferredProfile"] == {
            "componentId": JAVA,
            "profileId": second_id,
        }

    assert (
        MinecraftJourney(lifecycle_factory=lifecycle).profile_view(JAVA, profile_id)["recent"]
        == target
    )
    assert MinecraftJourney(lifecycle_factory=lifecycle).view()["preferredProfile"] == {
        "componentId": JAVA,
        "profileId": second_id,
    }
    preference = paths.state_home() / "minecraft-destinations/preferred-profile.json"
    preference.chmod(0o644)
    view = MinecraftJourney(lifecycle_factory=lifecycle).view()
    assert view["preferredProfile"] is None
    assert all(row["preferredProfileId"] is None for row in view["editions"])


def test_launcher_remembers_the_last_opened_profile_in_each_minecraft_edition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    profiles = MinecraftProfiles()
    java = profiles.create(JAVA)
    bedrock = profiles.create(ANDROID)
    directory = minecraft_journey._selection_directory(create=True)
    fs.write_atomic_text(
        directory / "preferred-profile.json",
        json.dumps({"componentId": JAVA, "profileId": java.id}),
    )

    def lifecycle(store: StateStore) -> ComponentLifecycle:
        return _InstalledRuntime(
            store,
            AdapterRegistry.bundled(),
            which=lambda _: "/usr/bin/flatpak",
            spawn=lambda _: 246,
        )

    def preferences() -> tuple[dict[str, str] | None, dict[str, str | None]]:
        view = MinecraftJourney(lifecycle_factory=lifecycle).view()
        return view["preferredProfile"], {
            row["id"]: row["preferredProfileId"] for row in view["editions"]
        }

    assert preferences() == (
        {"componentId": JAVA, "profileId": java.id},
        {JAVA: java.id, ANDROID: None},
    )
    opened = MinecraftJourney(lifecycle_factory=lifecycle).request(
        {"action": "open", "componentId": ANDROID, "profileId": bedrock.id}
    )
    assert opened["status"] == "requested"
    assert preferences() == (
        {"componentId": ANDROID, "profileId": bedrock.id},
        {JAVA: java.id, ANDROID: bedrock.id},
    )

    bedrock.directory.rename(tmp_path / "retired-profile")
    assert preferences() == (None, {JAVA: java.id, ANDROID: None})


@pytest.mark.parametrize(
    "value", ["..", "https://host/game", "host@localhost", "host:65536", "[::1]:0", "[::1]extra"]
)
def test_minecraft_ignores_invalid_server_authorities(value: str) -> None:
    with pytest.raises(SteamZeroError, match="Destino Minecraft Java inválido"):
        JavaDestination.from_payload({"instance": "Vanilla", "kind": "server", "value": value})


@pytest.mark.parametrize("value", ["localhost", "example.org:25565", "[::1]:25565"])
def test_minecraft_accepts_servers_by_authority(value: str) -> None:
    assert (
        JavaDestination.from_payload(
            {"instance": "Vanilla", "kind": "server", "value": value}
        ).value
        == value
    )
