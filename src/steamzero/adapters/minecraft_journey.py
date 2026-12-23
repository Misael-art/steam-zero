# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Provider-backed Minecraft profiles and destinations for the Launcher."""

from __future__ import annotations

import fcntl
import hmac
import json
import os
import re
import stat
import tempfile
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, ExitStack, contextmanager, suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from time import time_ns
from typing import Any

from steamzero.adapters.component_jobs import ComponentJobService
from steamzero.adapters.lifecycle import ComponentLifecycle
from steamzero.adapters.minecraft_bedrock_assets import BedrockAssetReuse
from steamzero.adapters.minecraft_bedrock_server_runtime import PACKAGE as BEDROCK_PACKAGE
from steamzero.adapters.minecraft_bedrock_server_runtime import selected_archive
from steamzero.adapters.minecraft_bedrock_world import (
    recent_shared_bedrock_world,
    shared_bedrock_copies,
)
from steamzero.adapters.minecraft_frame_timing import FrameTiming, mesa_frame_timing
from steamzero.adapters.minecraft_input import InputChoice, MinecraftInputs, PreparedInput
from steamzero.adapters.minecraft_input_mods import (
    bridge_supports_background_gamepad,
    bridge_supports_desktop_isolation,
    bundled_touch_bridge,
    managed_input_flags,
)
from steamzero.adapters.minecraft_java_assets import reuse_java_assets, reuse_java_client
from steamzero.adapters.minecraft_local import (
    LIVE_CONTROL_MODES,
    BedrockLocalPlayer,
    ClientLaunch,
    LocalPlayer,
    MinecraftLocal,
    has_shared_java_world,
    imported_worlds,
    saved_world_time,
)
from steamzero.adapters.minecraft_profiles import (
    BedrockIdentity,
    BedrockServer,
    BedrockWorld,
    JavaDestination,
    MinecraftProfile,
    MinecraftProfiles,
    valid_gamertag,
)
from steamzero.adapters.minecraft_session import LOCAL_ACTIONS, RemoteMinecraftSession
from steamzero.adapters.minecraft_touch_channel import TouchChannel
from steamzero.adapters.registry import AdapterRegistry
from steamzero.core import fs, ids, paths
from steamzero.core.errors import SteamZeroError
from steamzero.core.state import StateStore, open_state

_EDITIONS = {"minecraft-java": "Java", "minecraft-bedrock": "Bedrock (Android)"}
_MAX_FAVORITES = 128
_MAX_STATE_BYTES = 192_000
_MENU_TOKEN = re.compile(r"[a-z0-9-]{1,48}\Z")
_ACTIVE_PREPARATION = {"queued", "running", "blocked", "paused"}
_CLIENT_PREPARATION_ACTIONS = {"install", "update"}
_UNCONFIRMED_RUNTIME = {"unavailable", "unknown"}
_TRANSIENT_DOWNLOAD_FAILURES = {"E-NET-OFFLINE", "E-NET-TIMEOUT"}


def minecraft_profile_summaries(component_id: str) -> list[dict[str, Any]]:
    profiles = []
    for profile in MinecraftProfiles().list(component_id):
        row = profile.public_view()
        if component_id == "minecraft-bedrock":
            row["bedrockLocalReadiness"] = "unavailable"
            with suppress(SteamZeroError):
                identity = _bedrock_identity(profile, _read_selection(profile))
                row["playerName"] = identity.gamertag if identity else None
                row["bedrockLocalReadiness"] = _bedrock_local_readiness(
                    profile, profile.bedrock_version(), identity
                )
        profiles.append(row)
    return profiles


@dataclass
class _ProfilePreparation:
    job_id: str
    profile_id: str | None
    opened: dict[str, Any] | None = None
    created_profile_id: str | None = None
    opening: bool = False
    opening_only: bool = False
    retry_job_id: str | None = None
    awaiting_runtime: bool = False
    initial_job_id: str | None = None

    @property
    def runtime_job_id(self) -> str:
        return self.retry_job_id or self.initial_job_id or self.job_id


def _runtime_interrupted(job: dict[str, Any]) -> bool:
    return job.get("rawState") == "cancelled" and job.get("errorCode") == "E-SESSION-INTERRUPTED"


def _can_retry_runtime(job: dict[str, Any]) -> bool:
    return (
        job.get("action") == "install"
        and job.get("retryOfJobId") is None
        and (
            _runtime_interrupted(job)
            or (
                job.get("rawState") == "rolled-back"
                and job.get("errorCode") in _TRANSIENT_DOWNLOAD_FAILURES
            )
        )
    )


def profile_runtime_available(status: dict[str, Any]) -> bool:
    return status["state"] in {"installed", "outdated"} and status.get("origin") in {
        "flatpak",
        "flatpak-user",
        "flatpak-system",
    }


def profile_runtime_installable(status: dict[str, Any]) -> bool:
    return (
        (status["state"] == "missing" or status.get("origin") == "native")
        and status.get("installable") is True
        and status.get("executor") == "flatpak"
    )


@dataclass(frozen=True)
class _Selection:
    favorites: list[JavaDestination]
    recent: JavaDestination | None = None
    controls: InputChoice = field(default_factory=InputChoice)
    avatar_account_id: str | None = None
    bedrock_servers: tuple[BedrockServer, ...] = ()
    bedrock_recent: BedrockServer | None = None
    bedrock_world_favorites: tuple[str, ...] = ()
    bedrock_gamertag: str | None = None
    bedrock_recent_world_request: tuple[str, int] | None = None
    bedrock_recent_server_at: int | None = None
    java_recent_launch: tuple[JavaDestination, int] | None = None

    def java_recent(self, profile: MinecraftProfile) -> JavaDestination | None:
        if self.java_recent_launch is not None:
            target, requested_at = self.java_recent_launch
            if target.kind == "instance":
                return profile.java_world_saved_since(target.instance, requested_at) or self.recent
            if profile.java_world_saved_at(target) > requested_at:
                return target
        return self.recent


class MinecraftJourney:
    def __init__(
        self,
        *,
        store_factory: Callable[[], StateStore] = open_state,
        lifecycle_factory: Callable[[StateStore], ComponentLifecycle] | None = None,
        inputs: MinecraftInputs | None = None,
        local: MinecraftLocal | None = None,
        component_jobs: ComponentJobService | None = None,
        persist_preparations: bool = False,
    ) -> None:
        self._store_factory = store_factory
        self._lifecycle_factory = lifecycle_factory or (
            lambda store: ComponentLifecycle(store, AdapterRegistry.bundled())
        )
        self._component_jobs = component_jobs or ComponentJobService(
            store_factory=store_factory, lifecycle_factory=self._lifecycle_factory
        )
        self._preparation_lock = threading.Lock()
        self._preparations: dict[str, _ProfilePreparation] = {}
        self._persist_preparations = persist_preparations
        self._running_runtime_jobs: set[str] = set()
        self._profiles = MinecraftProfiles()
        self._avatar_revision_key = os.urandom(32)
        self._inputs = inputs if inputs is not None else MinecraftInputs()
        self._bedrock_assets = BedrockAssetReuse()
        self._local = local
        self._remote = RemoteMinecraftSession()
        self._detached_preparation = (
            local is None
            and component_jobs is None
            and lifecycle_factory is None
            and store_factory is open_state
        )

    def view(self) -> dict[str, Any]:
        editions: list[dict[str, Any]] = []
        previous, preferences = _profile_preferences()
        with self._store_factory() as store:
            lifecycle = self._lifecycle_factory(store)
            for component_id, label in _EDITIONS.items():
                status = lifecycle.status(component_id)
                preparing = self.profile_preparing(component_id)
                available = not preparing and profile_runtime_available(status)
                installable = preparing or profile_runtime_installable(status)
                message = (
                    ""
                    if available or installable
                    else str(status.get("detail") or "Prepare a edição na Central Desktop.")
                )
                try:
                    profiles = minecraft_profile_summaries(component_id)
                except OSError:
                    available = False
                    installable = False
                    preparing = False
                    message = "Os perfis privados desta edição estão indisponíveis."
                    profiles = []
                preferred_id = preferences.get(component_id)
                if not any(profile["id"] == preferred_id for profile in profiles):
                    preferred_id = None
                editions.append(
                    {
                        "id": component_id,
                        "label": label,
                        "available": available,
                        "canPrepare": installable,
                        "preparing": preparing,
                        "message": message,
                        "profiles": profiles,
                        "preferredProfileId": preferred_id,
                    }
                )
        if previous is not None and not any(
            edition["id"] == previous["componentId"]
            and edition["preferredProfileId"] == previous["profileId"]
            for edition in editions
        ):
            previous = None
        return {
            "editions": editions,
            "preferredProfile": previous,
            "pendingProfilePreparation": self.pending_profile_preparation(),
        }

    def pending_profile_preparation(self, component_id: str | None = None) -> dict[str, Any] | None:
        with self._preparation_lock:
            preparations = self._preparations
            if self._persist_preparations:
                preparations = {}
                with suppress(OSError, SteamZeroError):
                    preparations = _read_profile_preparations()
            return next(
                (
                    {
                        "componentId": edition,
                        "jobId": task.job_id,
                        "profileId": task.profile_id or task.created_profile_id,
                    }
                    for edition, task in reversed(preparations.items())
                    if task.opened is None and (component_id is None or edition == component_id)
                ),
                None,
            )

    def profile_preparing(self, component_id: str) -> bool:
        if self._detached_preparation:
            with suppress(SteamZeroError):
                return self._pending_runtime_job(component_id) is not None
        return False

    def _require_verified_client(self, component_id: str) -> None:
        if self.profile_preparing(component_id):
            raise SteamZeroError(
                "E-TX-LOCKED", detail="Aguarde a verificação da instalação desta edição."
            )

    def control_preferences(self, component_id: str, profile_id: str) -> dict[str, Any]:
        profile = self._profiles.get(component_id, profile_id)
        return {
            "controls": _read_selection(profile).controls.public_view(),
            "inputDevices": self._inputs.view(),
        }

    def save_control_preferences(
        self, component_id: str, profile_id: str, controls: object
    ) -> None:
        profile = self._profiles.get(component_id, profile_id)
        choice = InputChoice.parse(controls)
        with _selection_lock(profile):
            _write_selection(profile, replace(_read_selection(profile), controls=choice))

    def profile_view(self, component_id: str, profile_id: str) -> dict[str, Any]:
        profile = self._profiles.get(component_id, profile_id)
        selected = _read_selection(profile)
        java_recent = selected.java_recent(profile)
        summary, account_id = profile.public_view_with_java_account()
        destinations = profile.java_destinations()
        local_instances = {
            target.instance: release
            for target in destinations
            if target.kind == "instance" and (release := profile.java_release(target.instance))
        }
        client_version = profile.bedrock_version()
        downloaded = client_version is not None
        identity = (
            _bedrock_identity(profile, selected) if component_id == "minecraft-bedrock" else None
        )
        if identity is not None:
            account_id = identity.avatar_account_id
            summary["playerName"] = identity.gamertag
        worlds = profile.bedrock_worlds()
        recent_world = worlds[0] if worlds else None
        if downloaded and selected.bedrock_recent_world_request is not None:
            level_id, requested_at = selected.bedrock_recent_world_request
            if recent_world is None or recent_world.level_id != level_id:
                # The requested world may be outside the bounded directory listing.
                observed = profile.bedrock_world(level_id)
                saved_at = recent_world.saved_at if recent_world is not None else 0
                if observed is not None and observed.saved_at > max(saved_at, requested_at):
                    recent_world = observed
        bedrock_resume_kind = None
        if downloaded:
            if selected.bedrock_recent is not None and (
                recent_world is None
                or (selected.bedrock_recent_server_at or 0) > recent_world.saved_at
            ):
                bedrock_resume_kind = "server"
            elif recent_world is not None:
                bedrock_resume_kind = "world"
        favorite_ids = selected.bedrock_world_favorites
        favorites = {world.level_id: world for world in worlds if world.level_id in favorite_ids}
        for level_id in favorite_ids:
            if level_id not in favorites and (favorite := profile.bedrock_world(level_id)):
                favorites[level_id] = favorite
        return {
            **summary,
            "destinations": [target.public_view() for target in destinations],
            "localInstances": [
                {"instance": instance, "version": release}
                for instance, release in local_instances.items()
            ],
            "favorites": [target.public_view() for target in selected.favorites],
            "recent": java_recent.public_view() if java_recent else None,
            "sharedRecent": _latest_shared_world(profile, local_instances),
            "sharedCopies": shared_bedrock_copies(profile.id)
            if component_id == "minecraft-bedrock"
            else [
                {"instance": instance, "sourceWorld": source, "name": source}
                for instance, version in local_instances.items()
                for source in imported_worlds(profile, instance, version)
                if has_shared_java_world(profile, instance, version, source)
            ],
            "controls": selected.controls.public_view(),
            "inputDevices": self._inputs.view(),
            "avatarSupported": account_id is not None,
            "avatarEnabled": account_id is not None and selected.avatar_account_id == account_id,
            "avatarRevision": self._avatar_revision(profile, account_id)
            if account_id is not None
            else None,
            "bedrockDownloaded": downloaded,
            "bedrockClientVersion": client_version,
            "bedrockServerVersion": BEDROCK_PACKAGE.version
            if component_id == "minecraft-bedrock"
            else None,
            "bedrockCompatible": BEDROCK_PACKAGE.supports_client(client_version),
            "bedrockLocalReadiness": _bedrock_local_readiness(profile, client_version, identity)
            if component_id == "minecraft-bedrock"
            else None,
            "bedrockGamertag": identity.gamertag if identity else None,
            "bedrockGamertagAutomatic": identity is not None and identity.xuid is not None,
            "bedrockRecentWorld": (
                recent_world.public_view() if downloaded and recent_world is not None else None
            ),
            "bedrockSharedRecent": (
                recent_shared_bedrock_world(profile.id)
                if component_id == "minecraft-bedrock"
                else None
            ),
            "bedrockWorlds": [
                {
                    "id": level_id,
                    "name": favorites[level_id].name if level_id in favorites else "",
                    "favorite": True,
                    "available": level_id in favorites,
                }
                for level_id in favorite_ids
            ]
            + [
                {**world.public_view(), "favorite": False, "available": True}
                for world in worlds
                if world.level_id not in favorites
            ],
            "bedrockServers": [server.address for server in selected.bedrock_servers],
            "bedrockRecent": selected.bedrock_recent.address if selected.bedrock_recent else None,
            "bedrockResumeKind": bedrock_resume_kind,
        }

    def _avatar_revision(self, profile: MinecraftProfile, account_id: str) -> str:
        observation = f"{profile.component_id}:{profile.id}:{account_id}".encode("ascii")
        return hmac.digest(self._avatar_revision_key, observation, "sha256").hex()

    def local_view(self, *, include_avatars: bool = True) -> dict[str, Any]:
        world = self._local.view() if self._local is not None else self._remote.view()
        return self._with_avatars(world, include_avatars=include_avatars)

    def _with_avatars(
        self, world: dict[str, Any], *, include_avatars: bool = True
    ) -> dict[str, Any]:
        players = world.get("players")
        if not isinstance(players, list):
            return world
        component_id = world.get("componentId") or "minecraft-java"
        visible = []
        for player in players[:4]:
            if not isinstance(player, dict):
                continue
            identifier, name = player.get("profileId"), player.get("name")
            if not isinstance(identifier, str) or not isinstance(name, str):
                continue
            avatar = None
            account_id = player.get("accountId")
            connection = player.get("connection")
            if include_avatars and isinstance(account_id, str) and connection == "connected":
                try:
                    profile = self._profiles.get(component_id, identifier)
                    avatar = _opted_avatar(profile, name, account_id)
                except (OSError, SteamZeroError):
                    pass  # A missing avatar cannot hide or interrupt the match.
            row: dict[str, Any] = {"profileId": identifier, "name": name, "avatar": avatar}
            pane = player.get("pane")
            if type(pane) is int and 1 <= pane <= 4:
                row["pane"] = pane
            elif "pane" in player:
                row["pane"] = None
            if connection in ("connecting", "connected", "reconnecting"):
                row["connection"] = connection
            if player.get("switchingControls") is True:
                row["switchingControls"] = True
            preparation_id = player.get("controlPreparationId")
            if player.get("preparingControls") is True:
                row["preparingControls"] = True
                if isinstance(preparation_id, str) and ids.is_ulid(preparation_id):
                    row["controlPreparationId"] = preparation_id
                if player.get("controlPreparationCancelling") is True:
                    row["controlPreparationCancelling"] = True
            error = player.get("controlError")
            if isinstance(error, str) and error:
                row["controlError"] = error[:240]
            if player.get("keyboardReserved") is True:
                row["keyboardReserved"] = True
            reconnect_id = player.get("reconnectId")
            if (
                connection == "reconnecting"
                and isinstance(reconnect_id, str)
                and ids.is_ulid(reconnect_id)
            ):
                row["reconnectId"] = reconnect_id
            join_ms = player.get("joinMs")
            if type(join_ms) is int and join_ms >= 0:
                row["joinMs"] = join_ms
            reconnect_ms = player.get("reconnectMs")
            if connection == "connected" and type(reconnect_ms) is int and reconnect_ms >= 0:
                row["reconnectMs"] = reconnect_ms
            for memory_field in ("rssBytes", "peakRssBytes"):
                rss = player.get(memory_field)
                if type(rss) is int and rss >= 0:
                    row[memory_field] = rss
            timing = FrameTiming.parse(player.get("frameTiming"))
            if timing is not None and connection == "connected":
                row["frameTiming"] = timing.public_view()
            gamepad_menu = player.get("gamepadMenu")
            if gamepad_menu in ("available", "unavailable", "disconnected"):
                row["gamepadMenu"] = gamepad_menu
            guide = player.get("gamepadGuide")
            if isinstance(guide, bool):
                row["gamepadGuide"] = guide
            mode, modes = player.get("controlMode"), player.get("controlModes")
            if isinstance(mode, str) and mode in LIVE_CONTROL_MODES:
                row["controlMode"] = mode
            if isinstance(modes, list):
                row["controlModes"] = [option for option in LIVE_CONTROL_MODES if option in modes]
            visible.append(row)
        return {**world, "players": visible}

    def request(
        self,
        payload: dict[str, Any],
        *,
        private_session: bool = False,
        display_environment: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        action, component_id = payload.get("action"), payload.get("componentId")
        if not isinstance(component_id, str) or component_id not in _EDITIONS:
            raise SteamZeroError("E-API-SCHEMA", detail="Edição de Minecraft inválida.")
        base = {"action", "componentId"}
        if isinstance(action, str) and action.startswith("local-"):
            if action in LOCAL_ACTIONS and action != "local-start":
                session_id = payload.get("sessionId")
                if not isinstance(session_id, str) or not ids.is_ulid(session_id):
                    raise SteamZeroError(
                        "E-API-SCHEMA", detail="Identidade da partida Minecraft inválida."
                    )
            if action == "local-recover-display":
                world = self._recover_display(component_id, payload, display_environment)
            elif action in {"local-start", "local-join"}:
                world = (
                    self._bedrock_local_launch(action, payload, display_environment)
                    if component_id == "minecraft-bedrock"
                    else self._local_launch_request(action, payload, display_environment)
                )
            elif self._local is None:
                world = self._remote.request(payload)
            else:
                world = self._local_request(self._local, action, payload)
            profile_id = payload.get("profileId")
            if (
                not private_session
                and action in {"local-start", "local-recover-display"}
                and isinstance(profile_id, str)
                and world.get("state") in {"starting", "running"}
                and world.get("hostProfileId") == profile_id
                and world.get("componentId") == component_id
            ):
                _remember_profile(component_id, profile_id)
            return world if private_session else self._with_avatars(world)
        if action == "create" and set(payload) == base:
            return self._open_or_prepare(component_id)
        if action == "prepare-profile":
            fields = base | {"jobId"}
            retry = set(payload) == fields | {"retryOpening"} and payload["retryOpening"] is True
            if set(payload) == fields or retry:
                return self._finish_profile_preparation(component_id, payload["jobId"], retry=retry)
        profile_id = payload.get("profileId")
        if not isinstance(profile_id, str):
            raise SteamZeroError("E-API-SCHEMA", detail="Escolha um perfil de Minecraft.")
        base.add("profileId")
        if action == "controls" and set(payload) == base | {"controls"}:
            self.save_control_preferences(component_id, profile_id, payload["controls"])
            return {"status": "saved", "profile": self.profile_view(component_id, profile_id)}
        profile = self._profiles.get(component_id, profile_id)
        if action == "open" and set(payload) == base:
            return self._open_or_prepare(component_id, profile)
        if action == "recover-profile":
            return self._recover_profile(profile, payload, base)
        with _selection_lock(profile):
            if action == "avatar" and set(payload) in (
                base | {"enabled"},
                base | {"enabled", "avatarRevision"},
            ):
                enabled = payload["enabled"]
                if not isinstance(enabled, bool):
                    raise SteamZeroError("E-API-SCHEMA", detail="Preferência de avatar inválida.")
                selected = _read_selection(profile)
                if component_id == "minecraft-bedrock":
                    identity = _bedrock_identity(profile, selected)
                    account_id = identity.avatar_account_id if identity is not None else None
                    sign_in = "Entre na conta Xbox pelo Bedrock."
                else:
                    _, account_id = profile.java_identity()
                    sign_in = "Entre na conta pelo Prism."
                if enabled:
                    if account_id is None:
                        raise SteamZeroError("E-COMPONENT-DEGRADED", detail=sign_in)
                    if payload.get("avatarRevision") != self._avatar_revision(profile, account_id):
                        raise SteamZeroError(
                            "E-TX-STALE-PLAN",
                            detail="A conta exibida mudou. Confira o perfil e tente novamente.",
                        )
                _write_selection(
                    profile, replace(selected, avatar_account_id=account_id if enabled else None)
                )
                return {"status": "saved", "profile": self.profile_view(component_id, profile_id)}
            if component_id == "minecraft-bedrock":
                return self._bedrock_request(profile, action, base, payload)
            return self._destination_request(profile, action, base, payload)

    def _recover_profile(
        self, profile: MinecraftProfile, payload: dict[str, Any], base: set[str]
    ) -> dict[str, Any]:
        session_id = payload.get("sessionId")
        reconnect_id = payload.get("reconnectId")
        if (
            not base <= payload.keys() <= base | {"sessionId", "reconnectId"}
            or (
                "sessionId" in payload
                and (not isinstance(session_id, str) or not ids.is_ulid(session_id))
            )
            or (
                "reconnectId" in payload
                and (
                    not isinstance(session_id, str)
                    or not isinstance(reconnect_id, str)
                    or not ids.is_ulid(reconnect_id)
                )
            )
        ):
            raise SteamZeroError("E-API-SCHEMA", detail="Pedido de recuperação do perfil inválido.")
        world = self._local.view() if self._local is not None else self._remote.view()
        same_edition = world.get("componentId") == profile.component_id
        match_state = world.get("state")
        if session_id is not None and (
            world.get("sessionId") != session_id or not same_edition or match_state != "running"
        ):
            raise SteamZeroError("E-TX-STALE-PLAN", detail="A partida Minecraft mudou.")
        if isinstance(session_id, str) and isinstance(reconnect_id, str):
            if self._local is None:
                self._remote.request({**payload, "action": "local-leave"})
            else:
                self._local.release_for_recovery(
                    profile.id, session_id=session_id, reconnect_id=reconnect_id
                )
        elif same_edition and (
            (match_state == "starting" and world.get("hostProfileId") == profile.id)
            or world.get("preparingProfileId") == profile.id
            or any(player.get("profileId") == profile.id for player in world["players"])
        ):
            raise SteamZeroError("E-TX-LOCKED", detail="Este perfil ainda está em jogo.")
        return self._open(
            profile.component_id, profile.id, choice=InputChoice("keyboard-mouse"), remember=False
        )

    def _bedrock_request(
        self, profile: MinecraftProfile, action: object, base: set[str], payload: dict[str, Any]
    ) -> dict[str, Any]:
        selection = _read_selection(profile)
        if action == "bedrock-gamertag" and set(payload) == base | {"gamertag"}:
            tag = payload["gamertag"]
            if tag is not None and not valid_gamertag(tag):
                raise SteamZeroError("E-API-SCHEMA", detail="Gamertag Xbox inválido.")
            _write_selection(profile, replace(selection, bedrock_gamertag=tag))
            return {
                "status": "saved",
                "profile": self.profile_view(profile.component_id, profile.id),
            }
        if action == "play-bedrock" and set(payload) == base:
            return self._open(
                profile.component_id, profile.id, choice=selection.controls, bedrock_play=True
            )
        if action == "resume-bedrock-world" and set(payload) == base | {"worldId"}:
            world = profile.bedrock_world(payload["worldId"])
            if world is None:
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail="Mundo indisponível neste perfil Bedrock."
                )
            requested_at = time_ns()
            result = self._open(
                profile.component_id, profile.id, choice=selection.controls, bedrock_target=world
            )
            try:
                _write_selection(
                    profile,
                    replace(selection, bedrock_recent_world_request=(world.level_id, requested_at)),
                )
            except (OSError, SteamZeroError):
                result["message"] = "Pedido enviado ao cliente. A solicitação não foi registrada."
            return result
        if action == "bedrock-world-favorite" and set(payload) == base | {"worldId", "enabled"}:
            level_id, enabled = payload["worldId"], payload["enabled"]
            if not BedrockWorld.valid_id(level_id) or not isinstance(enabled, bool):
                raise SteamZeroError("E-API-SCHEMA", detail="Pedido de favorito inválido.")
            favorites = selection.bedrock_world_favorites
            if enabled:
                if profile.bedrock_world(level_id) is None:
                    raise SteamZeroError(
                        "E-COMPONENT-DEGRADED", detail="Mundo indisponível neste perfil Bedrock."
                    )
                if level_id not in favorites and len(favorites) >= _MAX_FAVORITES:
                    raise SteamZeroError("E-API-SCHEMA", detail="Limite de favoritos atingido.")
                favorites = tuple(dict.fromkeys((*favorites, level_id)))
            else:
                favorites = tuple(saved for saved in favorites if saved != level_id)
            _write_selection(profile, replace(selection, bedrock_world_favorites=favorites))
            return {
                "status": "saved",
                "profile": self.profile_view(profile.component_id, profile.id),
            }
        if action == "bedrock-favorite" and set(payload) == base | {"address", "enabled"}:
            server = BedrockServer.parse(payload["address"])
            if payload["enabled"] is True and server not in selection.bedrock_servers:
                if len(selection.bedrock_servers) >= _MAX_FAVORITES:
                    raise SteamZeroError("E-API-SCHEMA", detail="Limite de favoritos atingido.")
                selection = replace(selection, bedrock_servers=(*selection.bedrock_servers, server))
            elif payload["enabled"] is False:
                selection = replace(
                    selection,
                    bedrock_servers=tuple(
                        row for row in selection.bedrock_servers if row != server
                    ),
                )
            elif payload["enabled"] is not True:
                raise SteamZeroError("E-API-SCHEMA", detail="Pedido de favorito inválido.")
            _write_selection(profile, selection)
            return {
                "status": "saved",
                "profile": self.profile_view(profile.component_id, profile.id),
            }
        if action == "bedrock-server" and set(payload) == base | {"address"}:
            server = BedrockServer.parse(payload["address"])
            if server not in selection.bedrock_servers and server != selection.bedrock_recent:
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail="Servidor indisponível neste perfil."
                )
            result = self._open(
                profile.component_id, profile.id, choice=selection.controls, bedrock_target=server
            )
            try:
                _write_selection(
                    profile,
                    replace(selection, bedrock_recent=server, bedrock_recent_server_at=time_ns()),
                )
            except (OSError, SteamZeroError):
                result["message"] = "Pedido enviado ao cliente. O servidor recente não foi salvo."
            return result
        raise SteamZeroError("E-API-SCHEMA", detail="Ação Bedrock inválida.")

    def _local_request(
        self, local: MinecraftLocal, action: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        base = {"action", "componentId"}
        edition = local.view().get("componentId")
        if edition is not None and payload["componentId"] != edition:
            raise SteamZeroError("E-TX-STALE-PLAN", detail="A edição da partida mudou.")
        session_id = payload.get("sessionId")
        if "sessionId" in payload:
            if not isinstance(session_id, str) or not ids.is_ulid(session_id):
                raise SteamZeroError(
                    "E-API-SCHEMA", detail="Identidade da partida Minecraft inválida."
                )
            base.add("sessionId")
        if action == "local-stop" and set(payload) == base:
            return local.stop(session_id=session_id)
        if action in {
            "local-menu",
            "local-menu-input",
            "local-focus",
            "local-controls",
            "local-cancel-controls",
        } and isinstance(session_id, str):
            token = payload.get("menuToken")
            player_id = payload.get("profileId")
            if "menuToken" in payload and not (
                isinstance(token, str) and _MENU_TOKEN.fullmatch(token)
            ):
                raise SteamZeroError(
                    "E-API-SCHEMA", detail="Identidade do menu Minecraft inválida."
                )
            if "profileId" in payload and not (
                isinstance(player_id, str) and ids.is_ulid(player_id)
            ):
                raise SteamZeroError("E-API-SCHEMA", detail="Escolha um perfil de Minecraft Java.")
            if (
                action == "local-menu"
                and set(payload) in (base | {"menuToken"}, base | {"menuToken", "profileId"})
                and isinstance(token, str)
            ):
                return local.capture_menu(session_id, token, profile_id=player_id)
            if (
                action == "local-menu-input"
                and set(payload) == base | {"menuToken"}
                and isinstance(token, str)
            ):
                return local.read_menu(session_id, token)
            if action == "local-focus" and set(payload) <= base | {"menuToken", "profileId"}:
                return local.focus_game(session_id, menu_token=token, profile_id=player_id)
            if action == "local-controls" and set(payload) == base | {"profileId", "mode"}:
                mode = payload["mode"]
                if (
                    isinstance(player_id, str)
                    and ids.is_ulid(player_id)
                    and mode in LIVE_CONTROL_MODES
                ):
                    return local.set_controls(session_id, player_id, mode)
            if action == "local-cancel-controls" and set(payload) == base | {
                "profileId",
                "controlPreparationId",
            }:
                preparation_id = payload["controlPreparationId"]
                if (
                    isinstance(player_id, str)
                    and isinstance(preparation_id, str)
                    and ids.is_ulid(preparation_id)
                ):
                    return local.cancel_control_preparation(session_id, player_id, preparation_id)
            raise SteamZeroError("E-API-SCHEMA", detail="Pedido de controle da partida inválido.")
        identifier = payload.get("profileId")
        if not isinstance(identifier, str):
            raise SteamZeroError("E-API-SCHEMA", detail="Escolha um perfil de Minecraft Java.")
        profile = self._profiles.get(payload["componentId"], identifier)
        base.add("profileId")
        if action == "local-leave" and set(payload) == base:
            return local.leave(profile.id, session_id=session_id)
        if action == "local-cancel-join" and set(payload) == base | {"joinPreparationId"}:
            preparation_id = payload["joinPreparationId"]
            if isinstance(preparation_id, str) and ids.is_ulid(preparation_id):
                return local.leave(
                    profile.id, session_id=session_id, join_preparation_id=preparation_id
                )
        if (
            action == "local-leave"
            and isinstance(session_id, str)
            and set(payload) == base | {"reconnectId"}
        ):
            reconnect_id = payload["reconnectId"]
            if isinstance(reconnect_id, str) and ids.is_ulid(reconnect_id):
                return local.release_for_recovery(
                    profile.id, session_id=session_id, reconnect_id=reconnect_id
                )
        if action == "local-solo" and isinstance(session_id, str) and set(payload) == base:
            return local.return_to_solo(profile.id, session_id=session_id)
        if (
            action == "local-resize"
            and isinstance(session_id, str)
            and set(payload) == base | {"playerCount"}
        ):
            return local.resize_players(
                profile.id, session_id=session_id, player_count=payload["playerCount"]
            )
        if (
            action == "local-reconnect"
            and isinstance(session_id, str)
            and set(payload) == base | {"reconnectId"}
        ):
            reconnect_id = payload["reconnectId"]
            if not isinstance(reconnect_id, str) or not ids.is_ulid(reconnect_id):
                raise SteamZeroError("E-API-SCHEMA", detail="Reconexão do jogador inválida.")
            return local.reconnect(profile.id, session_id=session_id, reconnect_id=reconnect_id)
        raise SteamZeroError("E-API-SCHEMA", detail="Ação de mundo local desconhecida.")

    def _recover_display(
        self,
        component_id: str,
        payload: dict[str, Any],
        display_environment: Mapping[str, str] | None,
    ) -> dict[str, Any]:
        profile_id, session_id = payload.get("profileId"), payload.get("sessionId")
        if (
            set(payload) != {"action", "componentId", "profileId", "sessionId"}
            or not isinstance(profile_id, str)
            or not ids.is_ulid(profile_id)
            or not isinstance(session_id, str)
            or not ids.is_ulid(session_id)
        ):
            raise SteamZeroError("E-API-SCHEMA", detail="Pedido de retomada inválido.")
        if self._local is None:
            return self._remote.request(payload)
        target = self._local.display_recovery(component_id, profile_id, session_id)
        if component_id == "minecraft-bedrock":
            return self._bedrock_local_launch(
                "local-start", target, display_environment, compose=False
            )
        return self._local_launch_request("local-start", target, display_environment, compose=False)

    def _bedrock_local_launch(
        self,
        action: str,
        payload: dict[str, Any],
        display_environment: Mapping[str, str] | None,
        *,
        compose: bool = True,
    ) -> dict[str, Any]:
        base = {"action", "componentId", "profileId"}
        source_world = payload.get("sourceWorld")
        resume_saved = payload.get("resumeSaved", False)
        archive = None
        if action == "local-start":
            required = base | {"acceptLicense", "splitScreen"}
            valid = (
                required
                <= payload.keys()
                <= required | {"sourceWorld", "resumeSaved", "bedrockArchive"}
                and isinstance(payload["acceptLicense"], bool)
                and isinstance(payload["splitScreen"], bool)
                and isinstance(resume_saved, bool)
                and ("sourceWorld" not in payload or BedrockWorld.valid_id(source_world))
            )
        else:
            session_id = payload.get("sessionId")
            valid = (
                set(payload) == base | {"sessionId"}
                and isinstance(session_id, str)
                and ids.is_ulid(session_id)
            )
        if not valid or not isinstance(payload.get("profileId"), str):
            raise SteamZeroError("E-API-SCHEMA", detail="Pedido de partida Bedrock inválido.")
        self._require_verified_client("minecraft-bedrock")
        if "bedrockArchive" in payload:
            archive = selected_archive(payload["bedrockArchive"])
        profile = self._profiles.get("minecraft-bedrock", payload["profileId"])
        data_directory = profile.require_bedrock_data_directory()
        installation = profile.bedrock_installation()
        if installation is None:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail="Abra o Bedrock e prepare o jogo pelo Google Play deste perfil.",
            )
        if not BEDROCK_PACKAGE.supports_client(installation.version):
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail=(
                    f"Bedrock {installation.version} incompatível com "
                    f"o servidor {BEDROCK_PACKAGE.version}."
                ),
            )
        selection = _read_selection(profile)
        identity = _bedrock_identity(profile, selection)
        if identity is None:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail="Abra o Bedrock e entre com a conta Xbox deste perfil.",
            )
        if self._local is None:
            return self._remote.request(payload)

        choice = selection.controls
        wayland = (
            self._local.wayland
            if action == "local-join"
            else (
                bool(display_environment.get("WAYLAND_DISPLAY"))
                if display_environment is not None
                else None
            )
        )

        def verify_profile() -> None:
            if profile.bedrock_installation() != installation:
                raise SteamZeroError(
                    "E-TX-STALE-PLAN",
                    detail="A versão do cliente Bedrock mudou. Atualize o perfil.",
                )
            if profile.require_bedrock_data_directory() != data_directory:
                raise SteamZeroError(
                    "E-TX-STALE-PLAN",
                    detail="A pasta de dados do Bedrock mudou. Confira o perfil e tente novamente.",
                )
            current = _bedrock_identity(profile, _read_selection(profile))
            if current is None or (
                current.xuid != identity.xuid
                if identity.xuid is not None
                else current.gamertag.casefold() != identity.gamertag.casefold()
            ):
                raise SteamZeroError(
                    "E-TX-STALE-PLAN", detail="A conta Xbox do perfil mudou. Confira-a no Bedrock."
                )

        @contextmanager
        def launch_mode(
            target: BedrockServer, session_id: str, requested: InputChoice
        ) -> Iterator[ClientLaunch]:
            mode = requested.mode
            verify_profile()
            prepared = self._inputs.prepare(
                requested, profile.component_id, standby_gamepad=True, wayland=wayland
            )
            observed = self._inputs.view()
            native_touch = (
                observed["wayland"] if wayland is None else wayland
            ) is True and observed["touchDetected"] is True
            with ExitStack() as resources:
                controls, relay = resources.enter_context(
                    self._inputs.local_gamepad(
                        prepared, session_id, profile_id=profile.id, requested_mode=requested.mode
                    )
                )
                if mode in {"keyboard-mouse", "touch"}:
                    if relay is not None:
                        relay.set_gameplay(False)
                    elif controls.mode != mode:
                        controls = self._inputs.prepare(
                            InputChoice(mode), profile.component_id, wayland=wayland
                        )
                controls = controls.for_bedrock(requested, live=True, native_touch=native_touch)
                frames = None
                if "GALLIUM_HUD" not in os.environ:
                    with suppress(OSError):
                        frames = resources.enter_context(mesa_frame_timing(profile.directory))
                if frames is not None:
                    controls = replace(
                        controls, flatpak_flags=(*controls.flatpak_flags, *frames.flags())
                    )
                with self._store_factory() as store:
                    _, argv = self._lifecycle_factory(store).minecraft_profile_launch(
                        profile.component_id, profile.id, bedrock_target=target, controls=controls
                    )
                self._reuse_bedrock_assets(profile)
                yield ClientLaunch(
                    argv,
                    mode,
                    relay,
                    native_touch=native_touch,
                    frame_channel=frames,
                    native_mode_restart=True,
                    device_id=controls.device_id,
                    auto_keyboard=mode == "auto" and controls.mode == "keyboard-mouse",
                    auto_touch=mode == "auto" and controls.mode == "touch",
                    can_attach_gamepad=lambda: self._inputs.can_attach_gamepad(
                        requested.device_id or choice.device_id
                    ),
                )

        def launch(target: BedrockServer, session_id: str) -> AbstractContextManager[ClientLaunch]:
            return launch_mode(target, session_id, choice)

        account_id = identity.avatar_account_id
        player = BedrockLocalPlayer(
            profile,
            BEDROCK_PACKAGE.version,
            identity.gamertag,
            launch,
            xuid=identity.xuid,
            avatar=lambda: _opted_avatar(profile, identity.gamertag, account_id),
            command_for_mode=launch_mode,
            verify_profile=verify_profile,
            input_choice=choice,
        )
        if action == "local-start":
            return self._local.start(
                player,
                (),
                accept_license=payload["acceptLicense"],
                split_screen=payload["splitScreen"],
                source_world=source_world,
                resume_saved=resume_saved,
                display_environment=display_environment,
                compose=compose,
                bedrock_archive=archive,
            )
        return self._local.join(player, session_id=payload["sessionId"])

    def _local_launch_request(
        self,
        action: str,
        payload: dict[str, Any],
        display_environment: Mapping[str, str] | None,
        *,
        compose: bool = True,
    ) -> dict[str, Any]:
        required = {"action", "componentId", "profileId", "instance"}
        session_id = payload.get("sessionId")
        split_screen = payload.get("splitScreen", False)
        resume_version = payload.get("resumeVersion")
        source_world = payload.get("sourceWorld")
        if action == "local-start":
            required.add("acceptLicense")
            if (
                not required
                <= payload.keys()
                <= required | {"splitScreen", "resumeVersion", "sourceWorld"}
                or not isinstance(payload.get("acceptLicense"), bool)
                or not isinstance(split_screen, bool)
                or ("resumeVersion" in payload and not isinstance(resume_version, str))
                or ("sourceWorld" in payload and not isinstance(source_world, str))
            ):
                raise SteamZeroError("E-API-SCHEMA", detail="Pedido de mundo local inválido.")
        elif set(payload) != required | {"sessionId"}:
            raise SteamZeroError(
                "E-API-SCHEMA", detail="Pedido para entrar no mundo local inválido."
            )
        identifier = payload["profileId"]
        if not isinstance(identifier, str):
            raise SteamZeroError("E-API-SCHEMA", detail="Escolha um perfil de Minecraft Java.")
        self._require_verified_client("minecraft-java")
        profile = self._profiles.get("minecraft-java", identifier)
        instance = payload["instance"]
        if source_world is not None:
            JavaDestination.from_payload(
                {"instance": instance, "kind": "world", "value": source_world}
            )
        if resume_version is not None and (
            not isinstance(instance, str) or profile.java_release(instance) != resume_version
        ):
            raise SteamZeroError(
                "E-TX-STALE-PLAN", detail="A instância do mundo compartilhado mudou."
            )
        if resume_version is not None and not has_shared_java_world(
            profile, instance, resume_version, source_world
        ):
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="Mundo compartilhado salvo indisponível."
            )
        local = self._local
        if local is None:
            return self._remote.request(payload)
        wayland = (
            local.wayland
            if action == "local-join"
            else (
                bool(display_environment.get("WAYLAND_DISPLAY"))
                if display_environment is not None
                else None
            )
        )
        player = self._local_player(profile, instance, wayland=wayland, defer_preparation=True)
        if resume_version is not None and player.version != resume_version:
            raise SteamZeroError(
                "E-TX-STALE-PLAN", detail="A instância do mundo compartilhado mudou."
            )
        if action == "local-start":
            with self._store_factory() as store:
                prism = self._lifecycle_factory(store).minecraft_flatpak(profile.component_id)
            return local.start(
                player,
                prism,
                accept_license=payload["acceptLicense"],
                split_screen=split_screen,
                resume_saved=resume_version is not None,
                display_environment=display_environment,
                compose=compose,
                **({"source_world": source_world} if source_world is not None else {}),
            )
        return local.join(player, session_id=session_id)

    def _local_player(
        self,
        profile: MinecraftProfile,
        instance: object,
        *,
        wayland: bool | None = None,
        defer_preparation: bool = False,
    ) -> LocalPlayer:
        if not isinstance(instance, str):
            raise SteamZeroError("E-API-SCHEMA", detail="Selecione uma instância Minecraft Java.")
        version = profile.java_release(instance)
        name, account_id = profile.java_identity(require_playable=True)
        if name is None or account_id is None:
            raise SteamZeroError("E-COMPONENT-DEGRADED", detail="Entre na conta pelo Prism.")
        if version is None:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail="Selecione uma instância Java estável a partir da 1.20.",
            )

        choice = _read_selection(profile).controls
        destination = JavaDestination(instance)
        supports_gamepad = profile.java_managed_input_release(
            destination
        ) is not None or "controlify" in profile.java_input_mods(destination)

        def prepare(requested: InputChoice, *, download: bool = False) -> PreparedInput:
            return self._prepare_controls(
                profile.component_id,
                profile.id,
                destination,
                requested,
                standby_gamepad=True,
                download_mods=download,
                wayland=wayland,
            )

        prepared = None if defer_preparation else prepare(choice)

        def verify_profile() -> None:
            if profile.java_release(instance) != version or profile.java_identity() != (
                name,
                account_id,
            ):
                raise SteamZeroError(
                    "E-TX-STALE-PLAN",
                    detail="O perfil ou a versão da instância mudou. Tente novamente.",
                )

        def prepare_client() -> None:
            nonlocal prepared
            verify_profile()
            self._reuse_java_assets(profile, destination)
            prepared = prepare(choice, download=True)

        def prepare_gamepad(requested: InputChoice) -> None:
            verify_profile()
            prepare(requested, download=True)

        @contextmanager
        def launch_mode(
            target: JavaDestination, session_id: str, requested: InputChoice
        ) -> Iterator[ClientLaunch]:
            verify_profile()
            candidate = (
                prepare(requested)
                if prepared is None or requested != choice or requested.mode in {"auto", "gamepad"}
                else prepared
            )
            with ExitStack() as resources:
                controls, relay = resources.enter_context(
                    self._inputs.local_gamepad(
                        candidate, session_id, profile_id=profile.id, requested_mode=requested.mode
                    )
                )
                if relay is not None and requested.mode in {"keyboard-mouse", "touch"}:
                    relay.set_gameplay(False)
                if (
                    relay is None
                    and requested.mode == "keyboard-mouse"
                    and controls.mode != "keyboard-mouse"
                ):
                    controls = self._prepare_controls(
                        profile.component_id,
                        profile.id,
                        target,
                        InputChoice("keyboard-mouse"),
                        standby_gamepad=True,
                        download_mods=False,
                        wayland=wayland,
                    )
                mode = (
                    requested.mode
                    if relay is not None or requested.mode in {"touch", "auto"}
                    else controls.mode
                )
                auto_keyboard = (
                    mode == "auto" and relay is None and controls.mode == "keyboard-mouse"
                )
                auto_touch = mode == "auto" and relay is None and controls.mode == "touch"
                channel = None
                if relay is not None and controls.background_gamepad:
                    controls = replace(
                        controls,
                        flatpak_flags=(
                            *controls.flatpak_flags,
                            "--env=STEAMZERO_GAMEPAD_BACKGROUND=1",
                        ),
                    )
                if controls.touch_bridge or controls.frame_timing or controls.desktop_isolation:
                    directory = resources.enter_context(
                        tempfile.TemporaryDirectory(
                            prefix=".touch-" if controls.touch_bridge else ".frames-",
                            dir=profile.directory,
                        )
                    )
                    channel = TouchChannel(Path(directory))
                    support_flags = (
                        channel.flags(initially_enabled=mode == "touch" or auto_touch)
                        if controls.touch_bridge
                        else ()
                    )
                    if controls.frame_timing:
                        support_flags = (
                            *support_flags,
                            f"--env=STEAMZERO_FRAME_CHANNEL={directory}",
                        )
                    if controls.desktop_isolation:
                        support_flags = (
                            *support_flags,
                            *channel.desktop_flags(
                                initially_allowed=mode not in {"auto", "gamepad"}
                                or auto_keyboard
                                or auto_touch
                            ),
                        )
                    controls = replace(
                        controls,
                        flatpak_flags=(*controls.flatpak_flags, *support_flags),
                    )
                with self._store_factory() as store:
                    _, argv = self._lifecycle_factory(store).minecraft_profile_launch(
                        profile.component_id, profile.id, destination=target, controls=controls
                    )
                yield ClientLaunch(
                    argv,
                    mode,
                    relay,
                    touch=channel if controls.touch_bridge else None,
                    frame_channel=channel if controls.frame_timing else None,
                    desktop_input=channel if controls.desktop_isolation else None,
                    device_id=controls.device_id
                    or (requested.device_id if mode == "auto" else None),
                    auto_keyboard=auto_keyboard,
                    auto_touch=auto_touch,
                    can_attach_gamepad=(
                        (
                            lambda: self._inputs.can_attach_gamepad(
                                requested.device_id or choice.device_id
                            )
                        )
                        if supports_gamepad
                        else None
                    ),
                )

        def launch(
            target: JavaDestination, session_id: str
        ) -> AbstractContextManager[ClientLaunch]:
            return launch_mode(target, session_id, choice)

        return LocalPlayer(
            profile,
            instance,
            version,
            name,
            launch,
            account_id,
            avatar=lambda: _opted_avatar(profile, name, account_id),
            verify_profile=verify_profile,
            command_for_mode=launch_mode,
            prepare_client=prepare_client if defer_preparation else None,
            input_choice=choice,
            prepare_gamepad=prepare_gamepad if supports_gamepad else None,
        )

    def _destination_request(
        self, profile: MinecraftProfile, action: object, base: set[str], payload: dict[str, Any]
    ) -> dict[str, Any]:
        if profile.component_id != "minecraft-java":
            raise SteamZeroError(
                "E-API-SCHEMA", detail="Abra o perfil Bedrock pelo próprio cliente."
            )
        selected = _read_selection(profile)
        favorites, recent = selected.favorites, selected.java_recent(profile)
        if action == "resume" and set(payload) == base:
            if recent is None:
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail="Nenhum destino recente neste perfil."
                )
            requested_at = time_ns()
            result = self._open(
                profile.component_id, profile.id, destination=recent, choice=selected.controls
            )
            if recent != selected.recent or recent.kind == "instance":
                try:
                    _write_selection(
                        profile,
                        replace(
                            selected,
                            recent=recent,
                            java_recent_launch=(recent, requested_at)
                            if recent.kind == "instance"
                            else None,
                        ),
                    )
                except (OSError, SteamZeroError):
                    result["message"] = "Pedido enviado ao Prism. O destino recente não foi salvo."
            return result
        target = JavaDestination.from_payload(payload.get("destination"))
        if action == "play" and set(payload) == base | {"destination"}:
            requested_at = time_ns()
            result = self._open(
                profile.component_id, profile.id, destination=target, choice=selected.controls
            )
            try:
                fallback = recent
                if target.kind == "server" or (
                    target.kind == "instance" and (recent is None or recent.kind == "instance")
                ):
                    fallback = target
                updated = replace(
                    selected,
                    recent=fallback,
                    java_recent_launch=(target, requested_at) if target.kind != "server" else None,
                )
                _write_selection(profile, updated)
                observed = updated.java_recent(profile)
                result["recent"] = observed.public_view() if observed else None
            except (OSError, SteamZeroError):
                result["message"] = "Pedido enviado ao Prism. O destino recente não foi salvo."
            return result
        enabled = payload.get("enabled")
        if (
            action != "favorite"
            or set(payload) != base | {"destination", "enabled"}
            or not isinstance(enabled, bool)
        ):
            raise SteamZeroError("E-API-SCHEMA", detail="Ação de destino Minecraft inválida.")
        if enabled and target not in favorites:
            if not profile.has_java_destination(target):
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail="Destino indisponível neste perfil."
                )
            if len(favorites) >= _MAX_FAVORITES:
                raise SteamZeroError(
                    "E-API-SCHEMA", detail="Limite de favoritos deste perfil atingido."
                )
            favorites.append(target)
        elif not enabled and target in favorites:
            favorites.remove(target)
        _write_selection(profile, selected)
        return {"status": "saved", "profile": self.profile_view(profile.component_id, profile.id)}

    def _open(
        self,
        component_id: str,
        profile_id: str | None = None,
        *,
        destination: JavaDestination | None = None,
        choice: InputChoice,
        bedrock_play: bool = False,
        bedrock_target: BedrockServer | BedrockWorld | None = None,
        remember: bool = True,
    ) -> dict[str, Any]:
        self._require_verified_client(component_id)
        playing_bedrock = component_id == "minecraft-bedrock" and (
            bedrock_play or bedrock_target is not None
        )
        verify_account = None
        if profile_id is not None and (destination is not None or playing_bedrock):
            profile = self._profiles.get(component_id, profile_id)
            verify_account = _verify_direct_account(profile)
            if destination is not None:
                self._reuse_java_assets(profile, destination)
        prepared = self._prepare_controls(component_id, profile_id, destination, choice)
        if playing_bedrock:
            prepared = prepared.for_bedrock(choice, live=False)
        with self._store_factory() as store:
            lifecycle = self._lifecycle_factory(store)
            result = lifecycle.open_minecraft_profile(
                component_id,
                profile_id,
                destination=destination,
                controls=prepared,
                bedrock_play=bedrock_play,
                bedrock_target=bedrock_target,
                verify_account=verify_account,
            )
        identifier = result["profile"]["id"]
        if remember and isinstance(identifier, str):
            _remember_profile(component_id, identifier)
        if playing_bedrock:
            with suppress(OSError, SteamZeroError):
                self._reuse_bedrock_assets(self._profiles.get(component_id, identifier))
        return {
            "status": "requested",
            "profile": result["profile"],
            "requestedInput": prepared.public_view(),
        }

    def _open_or_prepare(
        self, component_id: str, profile: MinecraftProfile | None = None
    ) -> dict[str, Any]:
        profile_id = profile.id if profile else None
        with self._profile_preparation_write():
            current = self._preparations.get(component_id)
            if current is not None and current.opened is None:
                resumed: dict[str, Any] | None = None
                try:
                    job = (
                        None
                        if current.opening_only or current.opening or current.awaiting_runtime
                        else self._runtime_job_status(component_id, current.runtime_job_id)
                    )
                except SteamZeroError as exc:
                    if exc.code != "E-SESSION-RESUME-DEGRADED":
                        raise
                    resumed = {"jobId": current.job_id, "progress": {"stage": "waiting-bridge"}}
                else:
                    if current.opening:
                        resumed = {"progress": {"stage": "opening-interrupted"}}
                    elif current.awaiting_runtime:
                        resumed = {"progress": {"stage": "waiting-bridge"}}
                    elif job is not None and (
                        job["state"] in _ACTIVE_PREPARATION | {"succeeded"}
                        or job.get("errorCode") == "E-TX-STALE-PLAN"
                        or (current.retry_job_id is None and _can_retry_runtime(job))
                    ):
                        resumed = job
                    elif (
                        job is None
                        or job["state"] != "cancelled"
                        or job["action"] == "update"
                        or _runtime_interrupted(job)
                    ):
                        status = self._profile_runtime_status(component_id)
                        if (
                            profile_runtime_available(status)
                            or status["state"] in _UNCONFIRMED_RUNTIME
                        ):
                            resumed = {"jobId": current.job_id}
                if resumed is not None:
                    if current.profile_id == profile_id:
                        return self._preparation_view(resumed, request_id=current.job_id)
                    raise SteamZeroError(
                        "E-TX-LOCKED", detail="Esta edição já tem um perfil aguardando abertura."
                    )
                self._preparations.pop(component_id, None)
                self._persist_profile_preparations()
            try:
                job = (
                    self._pending_runtime_job(component_id) if self._detached_preparation else None
                )
            except SteamZeroError as exc:
                if exc.code != "E-SESSION-RESUME-DEGRADED" or not profile_runtime_available(
                    self._profile_runtime_status(component_id)
                ):
                    raise
                return self._open_installed_profile(component_id, profile_id)
            if job is None:
                status = self._profile_runtime_status(component_id)
                if profile_runtime_available(status):
                    return self._open_installed_profile(component_id, profile_id)
                self._require_installable_runtime(status)
                if self._detached_preparation:
                    # Record the profile before the owner can create a task whose reply is lost.
                    pending = _ProfilePreparation(ids.new_ulid(), profile_id, awaiting_runtime=True)
                    self._preparations[component_id] = pending
                    self._persist_profile_preparations()
                    try:
                        job = self._remote.preparation(component_id)
                    except SteamZeroError as exc:
                        if exc.code == "E-SESSION-RESUME-DEGRADED":
                            return self._preparation_view(
                                {"progress": {"stage": "waiting-bridge"}}, request_id=pending.job_id
                            )
                        self._preparations.pop(component_id)
                        self._persist_profile_preparations()
                        raise
                    if job["state"] == "available":
                        pending.awaiting_runtime = False
                        return self._open_prepared_profile(component_id, pending)
                else:
                    job = self._start_runtime_job(component_id)
                if job["state"] == "available":
                    return self._open_installed_profile(component_id, profile_id)
            self._preparations.pop(component_id, None)
            self._preparations[component_id] = _ProfilePreparation(job["jobId"], profile_id)
            self._persist_profile_preparations()
            return self._preparation_view(job)

    def _finish_profile_preparation(
        self, component_id: str, job_id: object, *, retry: bool
    ) -> dict[str, Any]:
        with self._profile_preparation_write(poll=True) as acquired:
            preparations = self._preparations if acquired else _read_profile_preparations()
            pending = preparations.get(component_id)
            if pending is None or pending.job_id != job_id:
                raise SteamZeroError(
                    "E-TX-STALE-PLAN", detail="Preparação deste perfil indisponível."
                )
            if pending.opened is not None:
                identifier = pending.profile_id or pending.created_profile_id
                if identifier is not None and "profile" not in pending.opened:
                    with suppress(OSError, SteamZeroError):
                        profile = self._profiles.get(component_id, identifier)
                        return {**pending.opened, "profile": profile.public_view()}
                return pending.opened
            if not acquired:
                return {
                    "status": "preparing",
                    "jobId": pending.job_id,
                    "progress": {"stage": "opening-in-progress"},
                }
            if pending.opening and not retry:
                return {
                    "status": "preparing",
                    "jobId": pending.job_id,
                    "progress": {"stage": "opening-interrupted"},
                }
            job: dict[str, Any] | None
            try:
                if pending.awaiting_runtime:
                    job = self._remote.preparation(component_id)
                    pending.awaiting_runtime = False
                    if job["state"] == "available":
                        job = None
                    else:
                        pending.initial_job_id = job["jobId"]
                    self._persist_profile_preparations()
                else:
                    job = (
                        None
                        if pending.opening_only or pending.opening
                        else self._runtime_job_status(component_id, pending.runtime_job_id)
                    )
            except SteamZeroError as exc:
                if exc.code != "E-SESSION-RESUME-DEGRADED":
                    if pending.awaiting_runtime:
                        self._preparations.pop(component_id)
                        self._persist_profile_preparations()
                    raise
                return {
                    "status": "preparing",
                    "jobId": pending.job_id,
                    "progress": {"stage": "waiting-bridge"},
                }
            if job is not None and job["state"] in _ACTIVE_PREPARATION:
                return self._preparation_view(job, request_id=pending.job_id)
            interrupted = job is not None and _runtime_interrupted(job)
            cancelled = (
                job is not None
                and job["state"] == "cancelled"
                and job["action"] == "install"
                and not interrupted
            )
            deployment_changed = job is not None and job.get("errorCode") == "E-TX-STALE-PLAN"
            status = (
                None
                if cancelled or deployment_changed
                else self._profile_runtime_status(component_id)
            )
            if status is not None and status["state"] in _UNCONFIRMED_RUNTIME:
                return {
                    "status": "preparing",
                    "jobId": pending.job_id,
                    "progress": {
                        "stage": "opening-interrupted" if pending.opening else "waiting-client"
                    },
                    "message": "Aguardando confirmação da instalação do cliente.",
                }
            if (
                status is not None
                and profile_runtime_installable(status)
                and pending.retry_job_id is None
                and job is not None
                and _can_retry_runtime(job)
            ):
                return self._restart_client_preparation(component_id, pending)
            if status is None or not profile_runtime_available(status):
                self._preparations.pop(component_id, None)
                self._persist_profile_preparations()
                if job is not None and job["state"] == "succeeded":
                    raise SteamZeroError(
                        "E-TX-VERIFY-FAILED", detail="O cliente preparado não está disponível."
                    )
                if cancelled:
                    return {
                        "status": "preparation-failed",
                        "message": "A preparação foi cancelada.",
                    }
                if deployment_changed:
                    return {
                        "status": "preparation-failed",
                        "message": "O cliente mudou durante a preparação. Tente novamente.",
                    }
                if job is not None and job.get("errorCode") in _TRANSIENT_DOWNLOAD_FAILURES:
                    return {
                        "status": "preparation-failed",
                        "message": "O repositório não respondeu. Tente de novo em instantes.",
                    }
                if interrupted:
                    return {
                        "status": "preparation-failed",
                        "message": "A preparação foi interrompida. Você pode tentar de novo.",
                    }
                return {
                    "status": "preparation-failed",
                    "message": "O cliente não ficou pronto. Você pode tentar preparar de novo.",
                }
            return self._open_prepared_profile(component_id, pending)

    def _restart_client_preparation(
        self, component_id: str, pending: _ProfilePreparation
    ) -> dict[str, Any]:
        initial_job_id = pending.initial_job_id or pending.job_id
        try:
            job = (
                self._remote.preparation(component_id, job_id=initial_job_id, retry=True)
                if self._detached_preparation
                else self._retry_runtime_job(component_id, initial_job_id)
            )
        except SteamZeroError as exc:
            if exc.code != "E-SESSION-RESUME-DEGRADED":
                raise
            return {
                "status": "preparing",
                "jobId": pending.job_id,
                "progress": {"stage": "waiting-bridge"},
            }
        pending.retry_job_id = job["jobId"]
        self._persist_profile_preparations()
        return {
            "status": "preparing",
            "jobId": pending.job_id,
            "progress": {"stage": "retrying-download"},
        }

    def _open_installed_profile(self, component_id: str, profile_id: str | None) -> dict[str, Any]:
        if profile_id is not None:
            return self._open_profile(component_id, profile_id)
        pending = _ProfilePreparation(ids.new_ulid(), None, opening_only=True)
        self._preparations[component_id] = pending
        return self._open_prepared_profile(component_id, pending)

    def _open_prepared_profile(
        self, component_id: str, pending: _ProfilePreparation
    ) -> dict[str, Any]:
        launch_profile_id = pending.profile_id
        if launch_profile_id is None and pending.created_profile_id is None:
            pending.created_profile_id = ids.new_ulid()
        pending.opening = True
        self._persist_profile_preparations()
        try:
            if launch_profile_id is None:
                launch_profile_id = self._profiles.create(
                    component_id, reserved_id=pending.created_profile_id
                ).id
            pending.opened = self._open_profile(component_id, launch_profile_id)
        except (OSError, SteamZeroError) as exc:
            if isinstance(exc, SteamZeroError):
                message = exc.detail or str(exc)
            elif launch_profile_id is None:
                message = "Não foi possível preparar o perfil da conta."
            else:
                message = "Não foi possível abrir o cliente da conta."
            return {
                "status": "preparing",
                "jobId": pending.job_id,
                "progress": {"stage": "opening-interrupted"},
                "message": message,
            }
        self._persist_profile_preparations()
        return pending.opened

    @contextmanager
    def _profile_preparation_write(self, *, poll: bool = False) -> Iterator[bool]:
        with self._preparation_lock:
            if not self._persist_preparations:
                yield True
                return
            root = _selection_directory(create=True)
            lock = fs.ensure_private_child(root, "launcher-preparation-lock")
            fd = os.open(lock, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            try:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    if poll:
                        yield False
                        return
                    raise SteamZeroError(
                        "E-TX-LOCKED", detail="O Launcher já está abrindo este perfil."
                    ) from exc
                completed = {
                    (edition, task.job_id): task
                    for edition, task in self._preparations.items()
                    if task.opened is not None
                }
                self._preparations = {
                    edition: completed.get((edition, task.job_id), task)
                    if task.opened is not None
                    else task
                    for edition, task in _read_profile_preparations().items()
                }
                yield True
            finally:
                os.close(fd)

    def _persist_profile_preparations(self) -> None:
        if not self._persist_preparations:
            return
        rows = {
            edition: {
                "jobId": task.job_id,
                "profileId": task.profile_id,
                "createdProfileId": task.created_profile_id,
                "opening": task.opening,
                **({"awaitingRuntime": True} if task.awaiting_runtime else {}),
                **(
                    {"initialJobId": task.initial_job_id} if task.initial_job_id is not None else {}
                ),
                **({"retryJobId": task.retry_job_id} if task.retry_job_id is not None else {}),
                **({"openingOnly": True} if task.opening_only else {}),
                **({"opened": True} if task.opened is not None else {}),
            }
            for edition, task in self._preparations.items()
        }
        path = _selection_directory(create=True) / "launcher-preparation.json"
        fs.write_atomic_text(path, json.dumps({"schemaVersion": 1, "editions": rows}))

    def runtime_preparation(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Dispatch only Minecraft client preparation in the detached session owner."""
        action = payload.get("action")
        component_id = payload.get("componentId")
        base = {"action", "componentId"}
        if isinstance(component_id, str) and component_id in _EDITIONS:
            with self._preparation_lock:
                if action == "prepare-runtime" and payload.keys() == base:
                    return self._start_runtime_job(component_id)
                if action == "active-runtime-preparation" and payload.keys() == base:
                    return self._active_runtime_job(component_id) or {}
                job_id = payload.get("jobId")
                if (
                    action in {"runtime-preparation", "retry-runtime"}
                    and payload.keys() == base | {"jobId"}
                    and isinstance(job_id, str)
                    and ids.is_ulid(job_id)
                ):
                    if action == "retry-runtime":
                        return self._retry_runtime_job(component_id, job_id)
                    job = self._runtime_job_status(component_id, job_id)
                    if job and job["state"] in _ACTIVE_PREPARATION:
                        self._running_runtime_jobs.add(job_id)
                    return job or {}
        raise SteamZeroError("E-API-SCHEMA", detail="Preparação de cliente Minecraft inválida.")

    def has_runtime_preparation(self) -> bool:
        with self._preparation_lock:
            for job_id in tuple(self._running_runtime_jobs):
                job = self._component_jobs.get(job_id)
                if job is None or job["state"] not in _ACTIVE_PREPARATION:
                    self._running_runtime_jobs.discard(job_id)
            return bool(self._running_runtime_jobs)

    def _runtime_job_status(self, component_id: str, job_id: str) -> dict[str, Any] | None:
        job = (
            self._remote.preparation(component_id, job_id=job_id)
            if self._detached_preparation
            else self._component_jobs.get(job_id)
        )
        if (
            job
            and job.get("adapterId") == component_id
            and job.get("action") in _CLIENT_PREPARATION_ACTIONS
        ):
            return job
        return None

    def _pending_runtime_job(self, component_id: str) -> dict[str, Any] | None:
        return self._active_runtime_job(
            component_id, recover=False
        ) or self._remote.active_preparation(component_id)

    def _active_runtime_job(
        self, component_id: str, *, recover: bool = True
    ) -> dict[str, Any] | None:
        jobs = self._component_jobs.list() if recover else self._component_jobs.list(recover=False)
        for job in jobs:
            if (
                job.get("adapterId") == component_id
                and job.get("action") in _CLIENT_PREPARATION_ACTIONS
                and job.get("state") in _ACTIVE_PREPARATION
            ):
                if recover:
                    self._running_runtime_jobs.add(job["jobId"])
                return job
        return None

    def _start_runtime_job(self, component_id: str) -> dict[str, Any]:
        job = self._active_runtime_job(component_id)
        if job is not None:
            return job
        with self._store_factory() as store:
            lifecycle = self._lifecycle_factory(store)
            status = lifecycle.status(component_id)
            if profile_runtime_available(status):
                return {"state": "available"}
            self._require_installable_runtime(status)
            plan = lifecycle.plan(component_id, "install")
            job = self._component_jobs.start(plan.plan_id, plan.confirm_token)
            if job["state"] in _ACTIVE_PREPARATION:
                self._running_runtime_jobs.add(job["jobId"])
            return job

    def _retry_runtime_job(self, component_id: str, job_id: str) -> dict[str, Any]:
        previous = self._component_jobs.get(job_id)
        if (
            previous is None
            or previous.get("adapterId") != component_id
            or not _can_retry_runtime(previous)
        ):
            raise SteamZeroError("E-TX-STALE-PLAN", detail="Esta preparação já mudou.")
        job = next(
            (
                candidate
                for candidate in self._component_jobs.list()
                if candidate.get("retryOfJobId") == job_id
                and candidate.get("adapterId") == component_id
            ),
            None,
        )
        if job is None:
            job = self._component_jobs.retry(job_id)
        if job["state"] in _ACTIVE_PREPARATION:
            self._running_runtime_jobs.add(job["jobId"])
        return job

    @staticmethod
    def _require_installable_runtime(status: dict[str, Any]) -> None:
        if not profile_runtime_installable(status):
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail="O cliente Flatpak desta edição está indisponível.",
            )

    def _profile_runtime_status(self, component_id: str) -> dict[str, Any]:
        with self._store_factory() as store:
            return self._lifecycle_factory(store).status(component_id)

    def _open_profile(self, component_id: str, profile_id: str | None) -> dict[str, Any]:
        return self._open(component_id, profile_id, choice=InputChoice("keyboard-mouse"))

    @staticmethod
    def _preparation_view(job: dict[str, Any], *, request_id: str | None = None) -> dict[str, Any]:
        return {
            "status": "preparing",
            "jobId": request_id or job["jobId"],
            "progress": {"stage": "rolling-back"}
            if job.get("rawState") in {"failed", "rolling-back"}
            else job.get("progress"),
        }

    def _reuse_java_assets(self, profile: MinecraftProfile, target: JavaDestination) -> None:
        release = profile.java_release(target.instance)
        if release is not None:
            with suppress(OSError):
                donors = self._profiles.list(profile.component_id)
                reuse_java_client(profile, release, donors)
                reuse_java_assets(profile, release, donors)

    def _reuse_bedrock_assets(self, profile: MinecraftProfile) -> None:
        with suppress(OSError):
            self._bedrock_assets.schedule(profile, self._profiles.list(profile.component_id))

    def _prepare_controls(
        self,
        component_id: str,
        profile_id: str | None,
        destination: JavaDestination | None,
        choice: InputChoice,
        *,
        standby_gamepad: bool = False,
        download_mods: bool = True,
        wayland: bool | None = None,
    ) -> PreparedInput:
        mods: frozenset[str] = frozenset()
        fabric_release = None
        if (
            profile_id is not None
            and destination is not None
            and (choice.mode != "keyboard-mouse" or standby_gamepad)
        ):
            profile = self._profiles.get(component_id, profile_id)
            mods = profile.java_input_mods(destination)
            fabric_release = profile.java_managed_input_release(destination)
        available_mods = (
            mods | {"touchcontroller", "controlify"} if fabric_release is not None else mods
        )
        prepared = self._inputs.prepare(
            choice,
            component_id,
            mods=available_mods,
            standby_gamepad=standby_gamepad,
            wayland=wayland,
        )
        if standby_gamepad and fabric_release is not None and "steamzero_touch_bridge" not in mods:
            bridge = bundled_touch_bridge()
            if bridge is not None:
                observed = self._inputs.view()
                bridge_touch = (
                    "touchcontroller" not in mods
                    and (observed["wayland"] if wayland is None else wayland)
                    and observed["touchDetected"]
                )
                background_gamepad = (
                    prepared.mode == "gamepad" and bridge_supports_background_gamepad(bridge)
                )
                if (
                    bridge_touch
                    or background_gamepad
                    or prepared.mode in {"keyboard-mouse", "touch"}
                ):
                    try:
                        options = {} if bridge_touch else {"bridge_touch": False}
                        flags = managed_input_flags(
                            fabric_release,
                            mods,
                            mode=prepared.mode,
                            download=download_mods,
                            bridge=bridge,
                            **options,
                        )
                        if bridge_touch:
                            prepared = prepared.with_touch_bridge(flags)
                        else:
                            prepared = replace(
                                prepared, flatpak_flags=(*prepared.flatpak_flags, *flags)
                            )
                        return replace(
                            prepared,
                            background_gamepad=background_gamepad,
                            frame_timing=True,
                            desktop_isolation=bridge_supports_desktop_isolation(bridge),
                        )
                    except SteamZeroError as exc:
                        # The original input mode can still start without the companion.
                        if exc.code == "E-NET-CANCELLED":
                            raise
        if prepared.mode in {"touch", "gamepad"} and fabric_release is not None:
            try:
                flags = managed_input_flags(
                    fabric_release, mods, mode=prepared.mode, download=download_mods
                )
            except SteamZeroError as exc:
                if exc.code == "E-NET-CANCELLED" or choice.mode in {"touch", "gamepad"}:
                    raise
                return self._inputs.prepare(
                    choice,
                    component_id,
                    mods=mods,
                    standby_gamepad=standby_gamepad,
                    wayland=wayland,
                )
            prepared = replace(prepared, flatpak_flags=(*prepared.flatpak_flags, *flags))
        return prepared


def _latest_shared_world(
    profile: MinecraftProfile, instances: Mapping[str, str]
) -> dict[str, str] | None:
    latest: tuple[int, str, str, str] | None = None
    for instance, version in instances.items():
        for source in [None, *imported_worlds(profile, instance, version)]:
            saved = saved_world_time(profile, instance, version, source)
            if saved is not None:
                candidate = (saved, instance, version, source or "")
                if latest is None or candidate > latest:
                    latest = candidate
    if latest is None:
        return None
    result = {"instance": latest[1], "version": latest[2]}
    if latest[3]:
        result["sourceWorld"] = latest[3]
    return result


def _verify_direct_account(
    profile: MinecraftProfile,
) -> Callable[[tuple[str, ...]], None]:
    read_identity = (
        profile.java_identity
        if profile.component_id == "minecraft-java"
        else profile.bedrock_identity
    )
    expected = read_identity()
    prism_name = expected[0] if isinstance(expected, tuple) else None

    def verify(argv: tuple[str, ...]) -> None:
        if read_identity() != expected or (
            prism_name is not None and f"--profile={prism_name}" not in argv
        ):
            raise SteamZeroError(
                "E-TX-STALE-PLAN",
                detail="A conta deste perfil mudou durante a abertura. Escolha o destino de novo.",
            )

    return verify


def _opted_avatar(profile: MinecraftProfile, name: str, account_id: str | None) -> str | None:
    if account_id is None:
        return None
    try:
        selected = _read_selection(profile)
        if selected.avatar_account_id != account_id:
            return None
        if profile.component_id == "minecraft-java":
            return profile.java_avatar(account_id, name)
        identity = _bedrock_identity(profile, selected)
        if identity is not None and identity.avatar_account_id == account_id:
            return profile.bedrock_emblem()
    except (OSError, SteamZeroError):
        pass
    return None


def _selection_directory(*, create: bool = False) -> Path:
    root = paths.state_home()
    if create and not root.exists():
        fs.ensure_dir(root)
    directory = root / "minecraft-destinations"
    if create:
        directory = fs.ensure_private_child(root, directory.name)
    else:
        state = directory.lstat()
        if (
            not stat.S_ISDIR(state.st_mode)
            or state.st_uid != os.getuid()
            or stat.S_IMODE(state.st_mode) != 0o700
        ):
            raise PermissionError("Diretório de destinos Minecraft inválido.")
    return directory


def _selection_path(profile: MinecraftProfile, *, create: bool = False) -> Path:
    return _selection_directory(create=create) / f"{profile.id}.json"


def _read_private_state(path: Path, limit: int) -> object:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as source:
        state = os.fstat(source.fileno())
        if not stat.S_ISREG(state.st_mode) or state.st_uid != os.getuid() or state.st_mode & 0o077:
            raise ValueError("Arquivo de destinos inseguro")
        payload = source.read(limit + 1)
    if len(payload) > limit:
        raise ValueError("Arquivo de destinos excede o limite")
    return json.loads(payload)


def _read_profile_preparations() -> dict[str, _ProfilePreparation]:
    try:
        document = _read_private_state(_selection_directory() / "launcher-preparation.json", 4096)
        if not isinstance(document, dict) or document.get("schemaVersion") != 1:
            raise ValueError("Formato de preparação inválido.")
        rows = document.get("editions")
        if not isinstance(rows, dict) or not rows.keys() <= _EDITIONS.keys():
            raise ValueError("Edições de preparação inválidas.")
        tasks = {}
        for edition, row in rows.items():
            if not isinstance(row, dict):
                raise ValueError("Preparação inválida.")
            job_id, profile_id = row.get("jobId"), row.get("profileId")
            created_id, opening = row.get("createdProfileId"), row.get("opening")
            opened = row.get("opened", False)
            opening_only = row.get("openingOnly", False)
            awaiting_runtime = row.get("awaitingRuntime", False)
            initial_job_id = row.get("initialJobId")
            retry_job_id = row.get("retryJobId")
            if (
                not isinstance(job_id, str)
                or not ids.is_ulid(job_id)
                or any(
                    identifier is not None
                    and (not isinstance(identifier, str) or not ids.is_ulid(identifier))
                    for identifier in (profile_id, created_id, initial_job_id, retry_job_id)
                )
                or (profile_id is not None and created_id is not None)
                or not isinstance(opening, bool)
                or not isinstance(opened, bool)
                or not isinstance(opening_only, bool)
                or not isinstance(awaiting_runtime, bool)
                or (opening_only and profile_id is not None)
                or (initial_job_id is not None and (initial_job_id == job_id or opening_only))
                or (
                    retry_job_id is not None
                    and (retry_job_id in {job_id, initial_job_id} or opening_only)
                )
                or (
                    awaiting_runtime and (opening or opening_only or initial_job_id or retry_job_id)
                )
                or (opened and not opening)
                or (opening and profile_id is None and created_id is None)
            ):
                raise ValueError("Identificadores de preparação inválidos.")
            tasks[edition] = _ProfilePreparation(
                job_id,
                profile_id,
                created_profile_id=created_id,
                opening=opening,
                opening_only=opening_only,
                retry_job_id=retry_job_id,
                awaiting_runtime=awaiting_runtime,
                initial_job_id=initial_job_id,
                opened={"status": "requested"} if opened else None,
            )
        return tasks
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as exc:
        raise SteamZeroError(
            "E-STATE-INTEGRITY", detail="O estado da preparação do Launcher está indisponível."
        ) from exc


def _profile_preferences() -> tuple[dict[str, str] | None, dict[str, str]]:
    try:
        value = _read_private_state(_selection_directory() / "preferred-profile.json", 512)
    except (OSError, ValueError, RecursionError):
        return None, {}
    if not isinstance(value, dict):
        return None, {}
    preferences = {}
    saved = value.get("byEdition")
    if isinstance(saved, dict):
        preferences = {
            edition: identifier
            for edition, identifier in saved.items()
            if edition in _EDITIONS and isinstance(identifier, str) and ids.is_ulid(identifier)
        }
    component, profile = value.get("componentId"), value.get("profileId")
    if (
        isinstance(component, str)
        and component in _EDITIONS
        and isinstance(profile, str)
        and ids.is_ulid(profile)
    ):
        preferences[component] = profile
        return {"componentId": component, "profileId": profile}, preferences
    return None, preferences


def _remember_profile(component: str, profile: str) -> None:
    with suppress(OSError, SteamZeroError):
        directory = _selection_directory(create=True)
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            _, preferences = _profile_preferences()
            preferences[component] = profile
            document = {"componentId": component, "profileId": profile, "byEdition": preferences}
            fs.write_atomic_text(
                directory / "preferred-profile.json",
                json.dumps(document),
            )
        finally:
            os.close(fd)


def _bedrock_identity(profile: MinecraftProfile, selection: _Selection) -> BedrockIdentity | None:
    observed = profile.bedrock_identity()
    if observed is not None or selection.bedrock_gamertag is None:
        return observed
    return BedrockIdentity(selection.bedrock_gamertag, None)


def _bedrock_local_readiness(
    profile: MinecraftProfile, client_version: str | None, identity: BedrockIdentity | None
) -> str:
    try:
        profile.require_bedrock_data_directory()
    except SteamZeroError:
        return "data-directory"
    if client_version is None:
        return "download-required"
    if not BEDROCK_PACKAGE.supports_client(client_version):
        return "incompatible"
    return "ready" if identity is not None else "xbox-required"


def _read_selection(profile: MinecraftProfile) -> _Selection:
    try:
        document = _read_private_state(_selection_path(profile), _MAX_STATE_BYTES)
        if not isinstance(document, dict) or document.get("schemaVersion") != 1:
            raise ValueError("Versão de destinos inválida")
        saved = document.get("favorites")
        if not isinstance(saved, list) or len(saved) > _MAX_FAVORITES:
            raise ValueError("Favoritos inválidos")
        favorites = list(dict.fromkeys(JavaDestination.from_payload(item) for item in saved))
        last = document.get("recent")
        java_request = document.get("javaRecentLaunch", document.get("javaRecentWorldRequest"))
        java_launch = None
        if java_request is not None:
            if (
                not isinstance(java_request, list)
                or len(java_request) != 2
                or type(java_request[1]) is not int
                or java_request[1] <= 0
            ):
                raise ValueError("Último pedido de abertura Java inválido")
            target = JavaDestination.from_payload(java_request[0])
            if target.kind not in {"instance", "world"}:
                raise ValueError("Último pedido de abertura Java inválido")
            java_launch = (target, java_request[1])
        servers = document.get("bedrockServers", [])
        worlds = document.get("bedrockWorldFavorites", [])
        gamertag = document.get("bedrockGamertag")
        if gamertag is not None and not valid_gamertag(gamertag):
            raise ValueError("Gamertag Bedrock inválido")
        bedrock_recent = document.get("bedrockRecent")
        bedrock_recent_server_at = document.get("bedrockRecentServerAt")
        if bedrock_recent_server_at is not None and (
            type(bedrock_recent_server_at) is not int
            or bedrock_recent_server_at <= 0
            or bedrock_recent is None
        ):
            raise ValueError("Último pedido de servidor Bedrock inválido")
        recent_world_request = document.get("bedrockRecentWorldRequest")
        if recent_world_request is not None and (
            not isinstance(recent_world_request, list)
            or len(recent_world_request) != 2
            or not BedrockWorld.valid_id(recent_world_request[0])
            or type(recent_world_request[1]) is not int
            or recent_world_request[1] <= 0
        ):
            raise ValueError("Último pedido de mundo Bedrock inválido")
        if not isinstance(servers, list) or len(servers) > _MAX_FAVORITES:
            raise ValueError("Favoritos Bedrock inválidos")
        if (
            not isinstance(worlds, list)
            or len(worlds) > _MAX_FAVORITES
            or not all(BedrockWorld.valid_id(level_id) for level_id in worlds)
        ):
            raise ValueError("Mundos favoritos Bedrock inválidos")
        controls = document.get("controls", InputChoice().public_view())
        avatar_account_id = document.get("avatarAccountId")
        if avatar_account_id is not None and (
            not isinstance(avatar_account_id, str) or len(avatar_account_id) != 32
        ):
            raise ValueError("Identidade de avatar inválida.")
        return _Selection(
            favorites,
            JavaDestination.from_payload(last) if last is not None else None,
            InputChoice.parse(controls),
            avatar_account_id,
            tuple(dict.fromkeys(BedrockServer.parse(server) for server in servers)),
            BedrockServer.parse(bedrock_recent) if bedrock_recent is not None else None,
            tuple(dict.fromkeys(worlds)),
            gamertag,
            (recent_world_request[0], recent_world_request[1])
            if recent_world_request is not None
            else None,
            bedrock_recent_server_at,
            java_launch,
        )
    except FileNotFoundError:
        return _Selection([])
    except (OSError, ValueError, RecursionError, SteamZeroError) as exc:
        raise SteamZeroError(
            "E-STATE-INTEGRITY", detail="Destinos deste perfil indisponíveis."
        ) from exc


@contextmanager
def _selection_lock(profile: MinecraftProfile) -> Iterator[None]:
    fd = os.open(profile.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SteamZeroError(
                "E-TX-LOCKED", detail="Outro pedido está atualizando este perfil do Minecraft."
            ) from exc
        yield
    finally:
        os.close(fd)


def _write_selection(profile: MinecraftProfile, selected: _Selection) -> None:
    java_request = selected.java_recent_launch
    document = {
        "schemaVersion": 1,
        "favorites": [target.public_view() for target in selected.favorites],
        "recent": selected.recent.public_view() if selected.recent else None,
        "javaRecentLaunch": (java_request[0].public_view(), java_request[1])
        if java_request is not None
        else None,
        "controls": selected.controls.public_view(),
        "avatarAccountId": selected.avatar_account_id,
        "bedrockServers": [server.address for server in selected.bedrock_servers],
        "bedrockRecent": selected.bedrock_recent.address if selected.bedrock_recent else None,
        "bedrockRecentServerAt": selected.bedrock_recent_server_at,
        "bedrockWorldFavorites": selected.bedrock_world_favorites,
        "bedrockGamertag": selected.bedrock_gamertag,
        "bedrockRecentWorldRequest": selected.bedrock_recent_world_request,
    }
    fs.write_atomic_text(
        _selection_path(profile, create=True), json.dumps(document, ensure_ascii=False)
    )
