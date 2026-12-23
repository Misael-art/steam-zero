# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Launcher-owned local Java world and its supervised client processes."""

from __future__ import annotations

import fcntl
import hashlib
import json
import logging
import math
import os
import re
import socket
import stat
import subprocess
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, ExitStack, contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO
from uuid import UUID

from steamzero.adapters import minecraft_server_runtime as runtime
from steamzero.adapters.launcher_process import spawn_supervised, terminate_child
from steamzero.adapters.minecraft_avatar_overlay import MinecraftAvatarOverlay
from steamzero.adapters.minecraft_bedrock_server_probe import RunningBedrockServer
from steamzero.adapters.minecraft_bedrock_world import has_shared_bedrock_world, serve_world
from steamzero.adapters.minecraft_controller_relay import ControllerRelay
from steamzero.adapters.minecraft_frame_timing import FrameTiming, FrameTimingReader
from steamzero.adapters.minecraft_input import InputChoice
from steamzero.adapters.minecraft_profiles import (
    BedrockIdentity,
    BedrockServer,
    BedrockWorld,
    JavaDestination,
    MinecraftProfile,
    _safe_segment,
    valid_gamertag,
)
from steamzero.adapters.minecraft_server_console import AllowlistReload
from steamzero.adapters.minecraft_tiling import KWinTiling, _child_tree
from steamzero.adapters.minecraft_touch_channel import TouchChannel
from steamzero.adapters.minecraft_world_snapshot import (
    confirmed_save_time,
    import_world,
    record_confirmed_save,
    record_pending_save,
    world_has_data,
)
from steamzero.adapters.resource_probe import parse_status_memory
from steamzero.core import fs, ids, net, paths
from steamzero.core.errors import SteamZeroError

JAVA_EULA = "https://www.minecraft.net/en-us/eula"
_MICROSOFT_PRIVACY = "https://www.microsoft.com/en-us/privacy/privacystatement"
_HOST = "127.0.0.1"
_LIMIT = 4
_STARTUP_TIMEOUT = 120
_CLIENT_JOIN_TIMEOUT = 180
_CLIENT_EXIT_RETRY = 2.0
_SAVE_TIMEOUT = 25
_MENU_SECONDS = 5
_GAMEPAD_CONTROL_MODES = ("auto", "gamepad", "keyboard-mouse")
LIVE_CONTROL_MODES = (*_GAMEPAD_CONTROL_MODES, "touch")
_LOG_PREFIX = rb"(?:\[\d\d:\d\d:\d\d\] )?\[Server thread/INFO\]: "
_LOGIN = re.compile(
    _LOG_PREFIX + rb"([A-Za-z0-9_]{1,16}) ?\[(?:localhost)?/127\.0\.0\.1:\d{1,5}\]:? "
    rb"logged in with entity id -?\d+ at \([^)\r\n]+\)"
)
_JAVA_ALLOWLIST_RELOADED = re.compile(_LOG_PREFIX + rb"Reloaded the whitelist\r?\n")
_LOGOUT = re.compile(
    _LOG_PREFIX + rb"([A-Za-z0-9_]{1,16}) (?:lost connection: [^\r\n]*|left the game)"
)
_BEDROCK_PREFIX = rb"(?:\[[^\r\n]* INFO\] )?"
_BEDROCK_SPAWN = re.compile(
    _BEDROCK_PREFIX + rb"Player Spawned: (.+?) xuid: ([0-9]+)(?:, pfid: .+)?"
)
_BEDROCK_LOGOUT = re.compile(
    _BEDROCK_PREFIX + rb"Player disconnected: (.+?), xuid: ([0-9]+)(?:, .+)?"
)
_MAX_LOG_LINE = 2048
_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class ClientLaunch:
    argv: tuple[str, ...]
    mode: str = "keyboard-mouse"
    relay: ControllerRelay | None = None
    touch: TouchChannel | None = None
    native_touch: bool = False
    frame_channel: FrameTimingReader | None = None
    desktop_input: TouchChannel | None = None
    native_mode_restart: bool = False
    device_id: str | None = None
    auto_keyboard: bool = False
    auto_touch: bool = False
    can_attach_gamepad: Callable[[], bool] | None = None

    def uses_keyboard(self, mode: str) -> bool:
        return mode == "keyboard-mouse" or (mode == "auto" and self.auto_keyboard)

    def uses_touch(self, mode: str) -> bool:
        return mode == "touch" or (mode == "auto" and self.auto_touch)

    def allows_desktop(self, mode: str) -> bool:
        return self.uses_keyboard(mode) or self.uses_touch(mode)

    def gamepad_menu(self) -> str | None:
        if self.relay is not None:
            return self.relay.state
        return "unavailable" if self.mode == "gamepad" else None

    def control_modes(self) -> tuple[str, ...]:
        gamepad_state = self.gamepad_menu()
        if self.native_mode_restart:
            gamepad = (
                gamepad_state == "available"
                if self.device_id is not None
                else self.can_attach_gamepad is not None and self.can_attach_gamepad()
            )
            return tuple(
                mode
                for mode in LIVE_CONTROL_MODES
                if (mode != "gamepad" or gamepad) and (mode != "touch" or self.native_touch)
            )
        gamepad = gamepad_state in {"available", "disconnected"}
        late_gamepad = (
            ("gamepad",)
            if self.relay is None
            and self.can_attach_gamepad is not None
            and self.can_attach_gamepad()
            else ()
        )
        auto = ("auto",) if self.auto_keyboard or self.auto_touch else ()
        if self.native_touch or (self.touch is not None and self.touch.ready()):
            return (
                LIVE_CONTROL_MODES if gamepad else (*auto, *late_gamepad, "keyboard-mouse", "touch")
            )
        if gamepad:
            return _GAMEPAD_CONTROL_MODES
        if self.desktop_input is not None and self.desktop_input.desktop_ready():
            return (*auto, *late_gamepad, "keyboard-mouse")
        return (*auto, *late_gamepad)


@dataclass(frozen=True)
class LocalPlayer:
    profile: MinecraftProfile
    instance: str
    version: str
    name: str
    command: Callable[[JavaDestination, str], AbstractContextManager[ClientLaunch]]
    account_id: str | None = None
    avatar: Callable[[], str | None] | None = None
    verify_profile: Callable[[], None] | None = None
    command_for_mode: (
        Callable[[JavaDestination, str, InputChoice], AbstractContextManager[ClientLaunch]] | None
    ) = None
    prepare_client: Callable[[], None] | None = None
    input_choice: InputChoice | None = None
    prepare_gamepad: Callable[[InputChoice], None] | None = None


@dataclass(frozen=True)
class BedrockLocalPlayer:
    profile: MinecraftProfile
    version: str
    name: str
    command: Callable[[BedrockServer, str], AbstractContextManager[ClientLaunch]]
    xuid: str | None = None
    avatar: Callable[[], str | None] | None = None
    command_for_mode: (
        Callable[[BedrockServer, str, InputChoice], AbstractContextManager[ClientLaunch]] | None
    ) = None
    verify_profile: Callable[[], None] | None = None
    input_choice: InputChoice | None = None

    @property
    def account_id(self) -> str | None:
        return BedrockIdentity(self.name, self.xuid).avatar_account_id


_Player = LocalPlayer | BedrockLocalPlayer


@dataclass
class _PendingControlSwitch:
    choice: InputChoice
    id: str = field(default_factory=ids.new_ulid)
    cancel: net.CancellationToken = field(default_factory=net.CancellationToken)


@dataclass
class _Client:
    player: _Player
    process: subprocess.Popen[bytes]
    launch: ClientLaunch
    resources: ExitStack
    control_mode: str
    log_offset: int
    requested_at: float
    join_until: float | None
    connection: str = "connecting"
    reconnect_id: str | None = None
    join_ms: int | None = None
    reconnect_started_at: float | None = None
    reconnect_ms: int | None = None
    reported_name: str | None = None
    rss_bytes: int | None = None
    peak_rss_bytes: int | None = None
    frame_timing: FrameTiming | None = None
    pending_control_switch: _PendingControlSwitch | None = None
    control_error: str = ""
    mode_fallback: InputChoice | None = None
    hold_pane: bool = False
    pane_order: int = 0


@dataclass(frozen=True)
class _PlayerRecovery:
    preference: InputChoice | None
    controls: InputChoice
    pane_order: int


@dataclass
class _PendingJoin:
    player: LocalPlayer
    id: str = field(default_factory=ids.new_ulid)
    cancel: net.CancellationToken = field(default_factory=net.CancellationToken)
    progress: dict[str, int] | None = None


@dataclass
class _Match:
    host: _Player
    tiling: KWinTiling
    split_screen: bool = False
    source_world: str | None = None
    bedrock_archive: Path | None = None
    requested_at: float = field(default_factory=time.monotonic)
    id: str = field(default_factory=ids.new_ulid)
    cancel: net.CancellationToken = field(default_factory=net.CancellationToken)
    stopping: threading.Event = field(default_factory=threading.Event)
    phase: str = "starting"
    preparation: str = "server-package"
    preparation_progress: dict[str, int] | None = None
    bedrock_archive_required: bool = False
    bedrock_archive_prepared: bool = False
    port: int = 0
    log: Path | None = None
    server_ready_ms: int | None = None
    first_play_ms: int | None = None
    server_rss_bytes: int | None = None
    server_peak_rss_bytes: int | None = None
    message: str = ""
    failed_profile_id: str | None = None
    clients: dict[str, _Client] = field(default_factory=dict)
    pending_join: _PendingJoin | None = None
    guest_accounts: dict[str, tuple[str | None, str]] = field(default_factory=dict)
    recovery_players: dict[str, _PlayerRecovery] = field(default_factory=dict)
    next_pane_order: int = 0
    empty_recovery_until: float | None = None
    avatars: MinecraftAvatarOverlay = field(default_factory=MinecraftAvatarOverlay)
    menu_token: str | None = None
    menu_until: float = 0.0
    menu_profile_id: str | None = None
    bedrock: RunningBedrockServer | None = None
    java_allowlist: AllowlistReload | None = None
    compositor_lost: bool = False
    recovery_ready: bool = False
    target_player_count: int | None = None
    allowlist_pending: bool = False


class MinecraftLocal:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._match: _Match | None = None
        self._worker: threading.Thread | None = None

    @property
    def wayland(self) -> bool | None:
        with self._lock:
            return self._match.tiling.wayland if self._match else None

    def view(self) -> dict[str, Any]:
        with self._lock:
            match = self._match
            panes = (
                {
                    client.player.profile.id: index
                    for index, client in enumerate(_pane_clients(match), 1)
                }
                if match
                else {}
            )
            return {
                "state": match.phase if match else "idle",
                "sessionId": match.id if match else None,
                "componentId": match.host.profile.component_id if match else None,
                "version": match.host.version if match else None,
                "hostProfileId": match.host.profile.id if match else None,
                "instance": (
                    match.host.instance if match and isinstance(match.host, LocalPlayer) else None
                ),
                "players": [
                    {
                        "profileId": identifier,
                        "pane": panes.get(identifier),
                        "name": client.reported_name or client.player.name,
                        "accountId": client.player.account_id,
                        "gamepadMenu": client.launch.gamepad_menu(),
                        "gamepadGuide": (
                            client.launch.relay.guide_supported if client.launch.relay else None
                        ),
                        "controlMode": client.control_mode,
                        # The controller board identity, so a join prompt skips seats in use.
                        "deviceId": client.launch.device_id,
                        "controlModes": [
                            mode
                            for mode in client.launch.control_modes()
                            if not client.launch.uses_keyboard(mode)
                            or not _keyboard_reserved(match, identifier)
                        ],
                        "preparingControls": client.pending_control_switch is not None,
                        "controlPreparationId": client.pending_control_switch.id
                        if client.pending_control_switch
                        else None,
                        "controlPreparationCancelling": bool(
                            client.pending_control_switch
                            and client.pending_control_switch.cancel.cancelled
                        ),
                        "controlError": client.control_error,
                        "switchingControls": client.mode_fallback is not None,
                        "keyboardReserved": _uses_keyboard(client),
                        "connection": client.connection,
                        "reconnectId": client.reconnect_id,
                        "joinMs": client.join_ms,
                        "reconnectMs": client.reconnect_ms,
                        "rssBytes": client.rss_bytes,
                        "peakRssBytes": client.peak_rss_bytes,
                        "frameTiming": client.frame_timing.public_view()
                        if client.frame_timing
                        else None,
                    }
                    for identifier, client in (match.clients.items() if match else ())
                ],
                "maxPlayers": _LIMIT,
                "recoverySecondsRemaining": max(
                    0, math.ceil(match.empty_recovery_until - time.monotonic())
                )
                if match
                and match.phase == "running"
                and not match.clients
                and match.empty_recovery_until is not None
                else None,
                "preparingProfileId": match.pending_join.player.profile.id
                if match and match.pending_join
                else None,
                "joinPreparationId": match.pending_join.id
                if match and match.pending_join
                else None,
                "guestJoinCancelling": bool(
                    match and match.pending_join and match.pending_join.cancel.cancelled
                ),
                "guestPreparationProgress": (
                    match.pending_join.progress if match and match.pending_join else None
                ),
                "soloPending": bool(match and match.target_player_count == 1),
                "targetPlayerCount": match.target_player_count if match else None,
                "allowlistPending": bool(match and match.allowlist_pending),
                "message": match.message if match else "",
                "failedProfileId": match.failed_profile_id if match else None,
                "eulaUrl": JAVA_EULA,
                "privacyUrl": _MICROSOFT_PRIVACY,
                "eulaAccepted": _license_accepted(),
                "layout": match.tiling.state if match else "idle",
                "layoutBackend": match.tiling.backend if match else None,
                "wayland": match.tiling.wayland if match else None,
                "splitScreen": match.split_screen if match else False,
                "displayRecovery": bool(
                    match and match.phase == "stopped" and match.recovery_ready
                ),
                "serverReadyMs": match.server_ready_ms if match else None,
                "firstPlayMs": match.first_play_ms if match else None,
                "serverRssBytes": (
                    match.server_rss_bytes if match and match.phase == "running" else None
                ),
                "serverPeakRssBytes": (
                    match.server_peak_rss_bytes if match and match.phase == "running" else None
                ),
                "preparation": match.preparation if match and match.phase == "starting" else None,
                "bedrockArchiveRequired": bool(match and match.bedrock_archive_required),
                "bedrockArchivePrepared": bool(match and match.bedrock_archive_prepared),
                "preparationProgress": (
                    match.preparation_progress if match and match.phase == "starting" else None
                ),
            }

    def start(
        self,
        player: _Player,
        prism: tuple[str, ...],
        *,
        accept_license: bool,
        split_screen: bool = False,
        resume_saved: bool = False,
        source_world: str | None = None,
        display_environment: Mapping[str, str] | None = None,
        compose: bool = True,
        bedrock_archive: Path | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                raise SteamZeroError(
                    "E-TX-LOCKED", detail="Já existe um mundo local em preparação ou jogo."
                )
            if not (_license_accepted() or accept_license):
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail="Leia e aceite a licença do servidor Minecraft."
                )
            if bedrock_archive is not None and not isinstance(player, BedrockLocalPlayer):
                raise SteamZeroError(
                    "E-API-SCHEMA", detail="O ZIP é exclusivo do servidor Bedrock."
                )
            if source_world is not None and (
                not (
                    _safe_segment(source_world)
                    if isinstance(player, LocalPlayer)
                    else BedrockWorld.valid_id(source_world)
                )
            ):
                raise SteamZeroError("E-API-SCHEMA", detail="Mundo original inválido.")
            if (
                resume_saved
                and isinstance(player, LocalPlayer)
                and not has_shared_java_world(
                    player.profile, player.instance, player.version, source_world
                )
            ):
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail="Mundo compartilhado salvo indisponível."
                )
            if (
                resume_saved
                and isinstance(player, BedrockLocalPlayer)
                and not has_shared_bedrock_world(player.profile.id, source_world)
            ):
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail="Mundo compartilhado Bedrock salvo indisponível."
                )
            preparation = "server-package"
            if bedrock_archive is not None:
                preparation = "local-server-package"
            elif isinstance(player, LocalPlayer) and player.prepare_client is not None:
                preparation = "client-preparation"
            match = _Match(
                player,
                KWinTiling(
                    enabled=split_screen and compose, display_environment=display_environment
                ),
                split_screen=split_screen,
                source_world=source_world,
                bedrock_archive=bedrock_archive,
                preparation=preparation,
                avatars=MinecraftAvatarOverlay(inherit_display=display_environment is None),
            )
            worker = threading.Thread(
                target=self._run,
                args=(match, prism, accept_license, resume_saved),
                name="steamzero-minecraft-local",
                daemon=True,
            )
            self._match, self._worker = match, worker
            worker.start()
            return self.view()

    def display_recovery(
        self, component_id: str, profile_id: str, session_id: str
    ) -> dict[str, Any]:
        with self._lock:
            self._check_session(session_id)
            match = self._match
            if (
                match is None
                or match.phase != "stopped"
                or not match.recovery_ready
                or match.host.profile.id != profile_id
                or match.host.profile.component_id != component_id
            ):
                raise SteamZeroError(
                    "E-TX-STALE-PLAN", detail="A retomada desta partida não está disponível."
                )
            if match.host.verify_profile is not None:
                match.host.verify_profile()
            payload: dict[str, Any] = {
                "action": "local-start",
                "componentId": component_id,
                "profileId": profile_id,
                "acceptLicense": False,
                "splitScreen": match.split_screen,
            }
            if match.source_world is not None:
                payload["sourceWorld"] = match.source_world
            if isinstance(match.host, LocalPlayer):
                payload.update(instance=match.host.instance, resumeVersion=match.host.version)
            else:
                payload["resumeSaved"] = True
            return payload

    def join(self, player: _Player, *, session_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            match = self._running(session_id)
            self._remove_exited(match)
            if self._finish_empty_recovery(match):
                raise SteamZeroError("E-TX-STALE-PLAN", detail=match.message)
            self._require_stable_player_count(match)
            if player.profile.component_id != match.host.profile.component_id:
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail="Use a edição da partida atual."
                )
            if player.version != match.host.version:
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED",
                    detail=f"Use uma instância da versão {match.host.version}.",
                )
            identifier = player.profile.id
            active = match.clients.get(identifier)
            expected = match.guest_accounts.get(identifier)
            if identifier == match.host.profile.id:
                expected = (match.host.account_id, match.host.name)
            elif active is not None:
                expected = (active.player.account_id, active.player.name)
            if expected is not None and not _matches_active_account(expected, player):
                raise SteamZeroError(
                    "E-TX-STALE-PLAN",
                    detail="A conta deste perfil mudou. Use a mesma conta para voltar à partida.",
                )
            if active is not None:
                return self.view()
            pending = match.pending_join
            if pending is not None:
                if (
                    pending.player.profile.id == identifier
                    and _matches_active_account(
                        (pending.player.account_id, pending.player.name), player
                    )
                    and isinstance(player, LocalPlayer)
                    and pending.player.instance == player.instance
                ):
                    return self.view()
                raise SteamZeroError("E-TX-LOCKED", detail="Outro jogador está se preparando.")
            if (identifier != match.host.profile.id and _same_account(match.host, player)) or any(
                _same_account(client.player, player) for client in match.clients.values()
            ):
                raise SteamZeroError(
                    "E-TX-LOCKED", detail="Esta conta Microsoft já está no mundo local."
                )
            if len(match.clients) >= _LIMIT:
                raise SteamZeroError("E-TX-LOCKED", detail="O mundo já tem quatro clientes.")
            if isinstance(player, LocalPlayer) and player.prepare_client is not None:
                task = _PendingJoin(player)
                worker = threading.Thread(
                    target=self._prepare_join,
                    args=(match, task, player.prepare_client),
                    name="steamzero-minecraft-guest",
                    daemon=True,
                )
                match.pending_join = task
                try:
                    worker.start()
                except RuntimeError as exc:
                    match.pending_join = None
                    raise SteamZeroError(
                        "E-COMPONENT-DEGRADED", detail="Não foi possível preparar o convidado."
                    ) from exc
            else:
                self._join_ready(match, player)
            return self.view()

    def _join_ready(self, match: _Match, player: _Player) -> None:
        identifier = player.profile.id
        recovery = match.recovery_players.get(identifier)
        choice = (
            recovery.controls
            if recovery is not None and recovery.preference == player.input_choice
            else None
        )
        try:
            self._sync_allowlist(match, pending=player)
            if choice is None:
                self._spawn_client(match, player)
            else:
                self._spawn_client(match, player, choice=choice)
        except BaseException:
            self._refresh_allowlist(match)
            raise
        match.allowlist_pending = False
        if match.failed_profile_id == identifier:
            match.message = ""
            match.failed_profile_id = None

    def _prepare_join(self, match: _Match, task: _PendingJoin, prepare: Callable[[], None]) -> None:
        def progress(current: int, total: int | None) -> None:
            if total:
                with self._lock:
                    task.progress = {"current": current, "total": total}

        ready = False
        failure: Exception | None = None
        try:
            task.cancel.raise_if_cancelled()
            with net.transfer_observer(
                progress=progress, cancel_check=task.cancel.raise_if_cancelled
            ):
                prepare()
            ready = True
        except (SteamZeroError, net.NetworkFailure, OSError, RuntimeError) as exc:
            failure = exc
        finally:
            with self._lock:
                self._finish_join(match, task, ready, failure)

    def _finish_join(
        self, match: _Match, task: _PendingJoin, ready: bool, failure: Exception | None
    ) -> None:
        if self._match is not match or match.pending_join is not task:
            return
        match.pending_join = None
        if match.phase != "running" or task.cancel.cancelled or self._finish_empty_recovery(match):
            return
        if ready:
            try:
                if task.player.verify_profile is not None:
                    task.player.verify_profile()
                self._join_ready(match, task.player)
            except (SteamZeroError, OSError, RuntimeError) as exc:
                failure = exc
        if failure is not None:
            detail = (
                failure.detail if isinstance(failure, SteamZeroError | net.NetworkFailure) else ""
            )
            match.failed_profile_id = task.player.profile.id
            match.message = (
                f"{task.player.name}: {detail or 'Não foi possível preparar ou abrir o cliente.'}"
            )

    @staticmethod
    def _cancel_join(match: _Match) -> None:
        if match.pending_join is not None:
            match.pending_join.cancel.cancel()

    def leave(
        self,
        profile_id: str,
        *,
        session_id: str | None = None,
        join_preparation_id: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            match = self._running(session_id)
            self._require_stable_player_count(match)
            task = match.pending_join
            if join_preparation_id is not None and (
                task is None
                or task.id != join_preparation_id
                or task.player.profile.id != profile_id
            ):
                raise SteamZeroError("E-TX-STALE-PLAN", detail="A preparação deste jogador mudou.")
            if task is not None and task.player.profile.id == profile_id:
                self._cancel_join(match)
                return self.view()
            removed = self._leave_client(match, profile_id)
            match.recovery_players.pop(profile_id, None)
            if removed and not match.clients:
                self._request_stop(match)
            elif removed:
                self._refresh_allowlist(match)
            return self.view()

    def release_for_recovery(
        self, profile_id: str, *, session_id: str, reconnect_id: str
    ) -> dict[str, Any]:
        with self._lock:
            match = self._running(session_id)
            self._require_stable_player_count(match)
            client = match.clients.get(profile_id)
            if (
                client is None
                or client.connection != "reconnecting"
                or client.reconnect_id != reconnect_id
            ):
                raise SteamZeroError("E-TX-STALE-PLAN", detail="A conexão deste jogador mudou.")
            self._leave_client(match, profile_id)
            self._remember_recovery(match, client)
            self._refresh_allowlist(match)
            return self.view()

    @staticmethod
    def _remember_recovery(
        match: _Match, client: _Client, *, controls: InputChoice | None = None
    ) -> None:
        identifier = client.player.profile.id
        choice = controls or InputChoice(client.control_mode, client.launch.device_id)
        match.recovery_players[identifier] = _PlayerRecovery(
            client.player.input_choice, choice, client.pane_order
        )
        match.failed_profile_id = identifier
        if not match.clients and match.empty_recovery_until is None:
            match.empty_recovery_until = time.monotonic() + _CLIENT_JOIN_TIMEOUT

    @staticmethod
    def _finish_empty_recovery(match: _Match) -> bool:
        until = match.empty_recovery_until
        if match.clients or until is None or time.monotonic() < until:
            return False
        match.message = "O tempo para recuperar a conta terminou. Retome o mundo compartilhado."
        MinecraftLocal._request_stop(match)
        return True

    def return_to_solo(self, profile_id: str, *, session_id: str) -> dict[str, Any]:
        return self.resize_players(profile_id, session_id=session_id, player_count=1)

    def resize_players(
        self, profile_id: str, *, session_id: str, player_count: int
    ) -> dict[str, Any]:
        if type(player_count) is not int or not 1 <= player_count <= _LIMIT:
            raise SteamZeroError("E-API-SCHEMA", detail="Escolha entre um e quatro jogadores.")
        with self._lock:
            match = self._running(session_id)
            if profile_id != match.host.profile.id:
                raise SteamZeroError(
                    "E-TX-STALE-PLAN",
                    detail="Selecione o perfil anfitrião para ajustar o número de jogadores.",
                )
            if match.target_player_count == player_count:
                return self.view()
            self._require_stable_player_count(match)
            if not self._resize_host_ready(match):
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail="Aguarde o anfitrião voltar ao mundo."
                )
            if player_count > len(match.clients):
                raise SteamZeroError(
                    "E-TX-STALE-PLAN", detail="Para aumentar a partida, adicione um perfil."
                )
            self._cancel_join(match)
            if player_count < len(match.clients):
                match.target_player_count = player_count
            return self.view()

    @staticmethod
    def _require_stable_player_count(match: _Match) -> None:
        if match.target_player_count is not None:
            detail = (
                "Aguarde o retorno a um jogador."
                if match.target_player_count == 1
                else "Aguarde o ajuste do número de jogadores."
            )
            raise SteamZeroError("E-TX-LOCKED", detail=detail)

    @staticmethod
    def _resize_host_ready(match: _Match) -> bool:
        host = match.clients.get(match.host.profile.id)
        return bool(host and host.connection == "connected" and host.process.poll() is None)

    @staticmethod
    def _departing_guests(match: _Match) -> tuple[str, ...]:
        target = match.target_player_count
        if target is None or not MinecraftLocal._resize_host_ready(match):
            return ()
        host_id = match.host.profile.id
        guests = tuple(identifier for identifier in match.clients if identifier != host_id)
        return guests[target - 1 :]

    def _require_retained_player(self, match: _Match, profile_id: str) -> None:
        if profile_id in self._departing_guests(match):
            raise SteamZeroError(
                "E-TX-LOCKED", detail="Aguarde o encerramento do painel deste jogador."
            )

    def _apply_player_count(self, match: _Match) -> None:
        target = match.target_player_count
        departing = self._departing_guests(match)
        match.target_player_count = None
        if target is None:
            return
        if not self._resize_host_ready(match):
            match.message = "Aguarde o anfitrião voltar ao mundo."
            return
        profile_id = match.host.profile.id
        if target == 1:
            match.recovery_players.clear()
        for identifier in departing:
            try:
                self._leave_client(match, identifier)
            except (OSError, SteamZeroError):
                continue
            match.recovery_players.pop(identifier, None)
        if match.menu_token is not None and match.menu_profile_id not in match.clients:
            match.menu_profile_id = profile_id
            self._set_menu_until(match, match.menu_until)
        if len(match.clients) > target:
            match.message = "Alguns convidados ainda estão encerrando. Você pode tentar de novo."
        else:
            match.message = ""
            match.failed_profile_id = None

    @staticmethod
    def _leave_client(match: _Match, profile_id: str) -> bool:
        client = match.clients.get(profile_id)
        if client is None:
            return False
        terminate_child(client.process, grace_seconds=1)
        if client.process.poll() is None:
            raise SteamZeroError("E-COMPONENT-DEGRADED", detail="O cliente ainda está encerrando.")
        match.clients.pop(profile_id, None)
        if match.bedrock is not None or match.java_allowlist is not None:
            match.allowlist_pending = True
        _close_client_resources(client)
        return True

    def reconnect(self, profile_id: str, *, session_id: str, reconnect_id: str) -> dict[str, Any]:
        with self._lock:
            match = self._running(session_id)
            self._require_retained_player(match, profile_id)
            client = match.clients.get(profile_id)
            if client is None:
                raise SteamZeroError(
                    "E-TX-STALE-PLAN", detail="Este jogador já saiu. Adicione o perfil novamente."
                )
            if client.connection != "reconnecting":
                return self.view()
            if reconnect_id != client.reconnect_id:
                raise SteamZeroError("E-TX-STALE-PLAN", detail="A conexão deste jogador mudou.")
            if client.control_mode == "gamepad" and client.launch.gamepad_menu() == "disconnected":
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail="Reconecte o gamepad deste jogador para voltar."
                )
            if client.player.verify_profile is not None:
                client.player.verify_profile()
            terminate_child(client.process, grace_seconds=1)
            if client.process.poll() is None:
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail="O cliente anterior ainda está encerrando."
                )
            try:
                _close_client_resources(client)
                self._spawn_client(
                    match,
                    client.player,
                    choice=InputChoice(client.control_mode, client.launch.device_id),
                    hold_pane=True,
                )
            except BaseException:
                match.clients.pop(profile_id, None)
                self._remember_recovery(match, client)
                match.message = f"{client.player.name} não reconectou. Adicione o perfil novamente."
                self._refresh_allowlist(match)
                raise
            return self.view()

    def stop(self, *, session_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            self._check_session(session_id)
            if self._match is not None and self._match.phase in {"starting", "running"}:
                self._request_stop(self._match)
            return self.view()

    def close(self) -> None:
        self.stop()
        if self._worker is not None:
            self._worker.join(timeout=_SAVE_TIMEOUT + 10)

    def capture_menu(
        self, session_id: str, token: str, *, profile_id: str | None = None
    ) -> dict[str, Any]:
        with self._lock:
            match = self._running(session_id)
            now = time.monotonic()
            if match.menu_until > now and match.menu_token not in (None, token):
                raise SteamZeroError("E-TX-LOCKED", detail="O menu já está aberto nesta partida.")
            if match.menu_token != token:
                match.menu_token = token
                match.menu_profile_id = profile_id
            self._set_menu_until(match, now + _MENU_SECONDS)
        return {"accepted": True, "sessionId": session_id}

    def read_menu(self, session_id: str, token: str) -> dict[str, Any]:
        with self._lock:
            match = self._running(session_id)
            if match.menu_token != token or time.monotonic() >= match.menu_until:
                raise SteamZeroError("E-TX-STALE-PLAN", detail="O menu da partida mudou.")
            client = match.clients.get(match.menu_profile_id or "")
            if _menu_controller_state(client) != "available":
                self._set_menu_until(match, match.menu_until)
                client = match.clients.get(match.menu_profile_id or "")
            relay = (
                client.launch.relay
                if client is not None and _menu_controller_state(client) == "available"
                else None
            )
            commands = relay.read_menu(token) if relay is not None else ()
        return {"sessionId": session_id, "commands": list(commands)}

    def set_controls(self, session_id: str, profile_id: str, mode: str) -> dict[str, Any]:
        with self._lock:
            match = self._running(session_id)
            self._remove_exited(match)
            self._require_retained_player(match, profile_id)
            client = match.clients.get(profile_id)
            if client is not None and client.pending_control_switch is not None:
                if client.pending_control_switch.choice.mode == mode:
                    return self.view()
                raise SteamZeroError("E-TX-LOCKED", detail="Aguarde a preparação do controle.")
            if client is None or mode not in client.launch.control_modes():
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED",
                    detail="Este modo de controle ainda não está disponível para o jogador.",
                )
            if client.launch.uses_keyboard(mode):
                _require_keyboard_available(match, profile_id)
            attach_gamepad = mode == "gamepad" and client.launch.relay is None
            if client.launch.native_mode_restart or attach_gamepad:
                if mode != client.control_mode:
                    if client.connection != "connected":
                        raise SteamZeroError(
                            "E-TX-LOCKED", detail="Aguarde o jogador voltar ao mundo."
                        )
                    saved = client.player.input_choice
                    choice = InputChoice(
                        mode, client.launch.device_id or (saved.device_id if saved else None)
                    )
                    if isinstance(client.player, LocalPlayer) and client.player.prepare_gamepad:
                        self._start_control_preparation(
                            match, client, choice, client.player.prepare_gamepad
                        )
                    else:
                        self._switch_client_controls(match, client, choice)
                return self.view()
            touch = client.launch.touch
            desktop = client.launch.desktop_input
            desktop_allowed = client.launch.allows_desktop(mode)
            previous_desktop = client.launch.allows_desktop(client.control_mode)
            if desktop is not None and desktop_allowed != previous_desktop:
                desktop.switch_desktop(desktop_allowed)
            try:
                new_touch = client.launch.uses_touch(mode)
                if touch is not None and new_touch != client.launch.uses_touch(client.control_mode):
                    touch.switch(new_touch)
            except SteamZeroError:
                if desktop is not None and desktop_allowed != previous_desktop:
                    desktop.switch_desktop(previous_desktop)
                raise
            if client.launch.relay is not None:
                client.launch.relay.set_gameplay(mode in {"auto", "gamepad"})
            client.control_mode = mode
            focused = time.monotonic() >= match.menu_until and (
                (client.launch.uses_keyboard(mode) and match.split_screen)
                or (
                    isinstance(client.player, BedrockLocalPlayer)
                    and mode in {"keyboard-mouse", "touch"}
                )
            )
        if focused:
            match.tiling.focus_game((client.process,))
        return self.view()

    def _start_control_preparation(
        self,
        match: _Match,
        client: _Client,
        choice: InputChoice,
        prepare: Callable[[InputChoice], None],
    ) -> None:
        task = _PendingControlSwitch(choice)
        worker = threading.Thread(
            target=self._prepare_client_controls,
            args=(match, client, task, prepare),
            name="steamzero-minecraft-controls",
            daemon=True,
        )
        client.pending_control_switch = task
        client.control_error = ""
        try:
            worker.start()
        except RuntimeError as exc:
            client.pending_control_switch = None
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="Não foi possível preparar o gamepad."
            ) from exc

    def cancel_control_preparation(
        self, session_id: str, profile_id: str, preparation_id: str
    ) -> dict[str, Any]:
        with self._lock:
            match = self._running(session_id)
            client = match.clients.get(profile_id)
            task = client.pending_control_switch if client is not None else None
            if task is None or task.id != preparation_id:
                raise SteamZeroError("E-TX-STALE-PLAN", detail="A preparação do controle mudou.")
            task.cancel.cancel()
            return self.view()

    def _prepare_client_controls(
        self,
        match: _Match,
        client: _Client,
        task: _PendingControlSwitch,
        prepare: Callable[[InputChoice], None],
    ) -> None:
        failure: Exception | None = None
        try:
            task.cancel.raise_if_cancelled()
            with net.transfer_observer(
                progress=lambda *_: None, cancel_check=task.cancel.raise_if_cancelled
            ):
                prepare(task.choice)
        except (SteamZeroError, net.NetworkFailure, OSError, RuntimeError) as exc:
            failure = exc
        with self._lock:
            if client.pending_control_switch is not task:
                return
            client.pending_control_switch = None
            if (
                self._match is not match
                or match.phase != "running"
                or task.cancel.cancelled
                or match.clients.get(client.player.profile.id) is not client
                or client.player.profile.id in self._departing_guests(match)
                or client.connection != "connected"
                or client.process.poll() is not None
            ):
                return
            if failure is None:
                try:
                    if task.choice.mode not in client.launch.control_modes():
                        raise SteamZeroError(
                            "E-COMPONENT-DEGRADED", detail="Reconecte o gamepad deste jogador."
                        )
                    self._switch_client_controls(match, client, task.choice)
                except (OSError, SteamZeroError) as exc:
                    failure = exc
            if failure is not None:
                detail = failure.detail if isinstance(failure, SteamZeroError) else ""
                client.control_error = (
                    detail or "Não foi possível trocar para o gamepad."
                ) + " O controle anterior continua ativo."

    def focus_game(
        self, session_id: str, *, menu_token: str | None = None, profile_id: str | None = None
    ) -> dict[str, Any]:
        with self._lock:
            match = self._running(session_id)
            if menu_token is not None and match.menu_token not in (None, menu_token):
                raise SteamZeroError("E-TX-STALE-PLAN", detail="O menu da partida mudou.")
            self._remove_exited(match)
            preferred = match.clients.get(profile_id) if profile_id is not None else None
            if menu_token is not None and match.split_screen:
                preferred = next(
                    (
                        client
                        for client in match.clients.values()
                        if client.connection == "connected" and _uses_keyboard(client)
                    ),
                    preferred,
                )
            clients = tuple(client.process for client in match.clients.values())
        if profile_id is not None and menu_token is None:
            # An ordinary Launcher resume must never focus another profile's client.
            return {
                "accepted": preferred is not None and match.tiling.focus_game((preferred.process,)),
                "sessionId": session_id,
            }
        accepted = (
            preferred is not None and match.tiling.focus_game((preferred.process,))
        ) or match.tiling.focus_game(clients)
        if menu_token is not None:
            with self._lock:
                if match.menu_token == menu_token:
                    match.menu_token = None
                    match.menu_profile_id = None
                    self._set_menu_until(match, 0.0)
        return {"accepted": accepted, "sessionId": session_id}

    @staticmethod
    def _set_menu_until(match: _Match, deadline: float) -> None:
        match.menu_until = deadline
        if match.menu_token is not None:
            target = match.clients.get(match.menu_profile_id or "")
            state = _menu_controller_state(target)
            if state != "available":
                match.menu_profile_id = next(
                    (
                        identifier
                        for identifier, client in match.clients.items()
                        if _menu_controller_state(client) == "available"
                    ),
                    match.menu_profile_id if state == "disconnected" else None,
                )
        for identifier, client in match.clients.items():
            if client.launch.relay is not None:
                token = match.menu_token if identifier == match.menu_profile_id else None
                client.launch.relay.set_menu_until(deadline, navigation_token=token)

    def _check_session(self, session_id: str | None) -> None:
        if session_id is not None and (self._match is None or self._match.id != session_id):
            raise SteamZeroError("E-TX-STALE-PLAN", detail="A partida Minecraft mudou.")

    def _running(self, session_id: str | None = None) -> _Match:
        self._check_session(session_id)
        if self._match is None or self._match.phase != "running":
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="O mundo local ainda não está pronto."
            )
        return self._match

    @staticmethod
    def _request_stop(match: _Match) -> None:
        match.phase = "stopping"
        match.target_player_count = None
        match.allowlist_pending = False
        match.stopping.set()
        match.cancel.cancel()
        MinecraftLocal._cancel_join(match)
        for client in match.clients.values():
            if client.pending_control_switch is not None:
                client.pending_control_switch.cancel.cancel()

    @staticmethod
    def _sync_allowlist(match: _Match, *, pending: _Player | None = None) -> None:
        players = tuple(client.player for client in match.clients.values())
        if pending is not None:
            players = (*players, pending)
        if match.java_allowlist is not None:
            allowlist = match.java_allowlist
            allowlist.apply(lambda: _write_java_allowlist(allowlist.log.parent, players))
        elif match.bedrock is not None:
            match.bedrock.update_allowlist(
                tuple(player.name for player in players),
                xuids={
                    player.name: player.xuid
                    for player in players
                    if isinstance(player, BedrockLocalPlayer) and player.xuid is not None
                },
            )

    @staticmethod
    def _refresh_allowlist(match: _Match) -> None:
        try:
            MinecraftLocal._sync_allowlist(match)
        except (OSError, SteamZeroError):
            match.allowlist_pending = True
        else:
            match.allowlist_pending = False

    @staticmethod
    def _client_command(
        match: _Match, player: _Player, choice: InputChoice | None
    ) -> AbstractContextManager[ClientLaunch]:
        address = f"{_HOST}:{match.port}"
        if isinstance(player, LocalPlayer):
            destination = JavaDestination(player.instance, "server", address)
            if choice is not None and player.command_for_mode is not None:
                return player.command_for_mode(destination, match.id, choice)
            return player.command(destination, match.id)
        target = BedrockServer.parse(address)
        if choice is not None and player.command_for_mode is not None:
            return player.command_for_mode(target, match.id, choice)
        return player.command(target, match.id)

    @staticmethod
    def _spawn_client(
        match: _Match,
        player: _Player,
        *,
        choice: InputChoice | None = None,
        fallback: InputChoice | None = None,
        hold_pane: bool = False,
    ) -> None:
        requested_at = time.monotonic()
        identifier = player.profile.id
        previous = match.clients.get(identifier) if hold_pane else None
        recovery = match.recovery_players.get(identifier)
        with ExitStack() as resources:
            launch = resources.enter_context(MinecraftLocal._client_command(match, player, choice))
            if (
                launch.mode == "auto"
                and launch.auto_keyboard
                and (launch.touch is not None or launch.native_touch)
                and player.command_for_mode is not None
                and _keyboard_reserved(match, identifier)
            ):
                preference = choice or player.input_choice or InputChoice()
                resources.close()
                launch = resources.enter_context(
                    MinecraftLocal._client_command(
                        match, player, InputChoice("touch", preference.device_id)
                    )
                )
            if launch.uses_keyboard(launch.mode):
                _require_keyboard_available(match, identifier)
            if launch.relay is not None:
                launch.relay.set_menu_until(match.menu_until)
            log_offset = match.log.stat().st_size if match.log is not None else 0
            if player.verify_profile is not None:
                player.verify_profile()
            try:
                child = spawn_supervised(
                    launch.argv, env=match.tiling.client_environment, stdout=subprocess.DEVNULL
                )
            except OSError as exc:
                launcher = "Prism" if isinstance(player, LocalPlayer) else "Bedrock"
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail=f"O cliente {launcher} não abriu."
                ) from exc
            pane_order = match.next_pane_order
            if previous is not None:
                pane_order = previous.pane_order
            elif recovery is not None:
                pane_order = recovery.pane_order
            else:
                match.next_pane_order += 1
            match.clients[identifier] = _Client(
                player,
                child,
                launch,
                resources.pop_all(),
                launch.mode,
                log_offset,
                requested_at,
                time.monotonic() + _CLIENT_JOIN_TIMEOUT,
                join_ms=previous.join_ms if previous is not None else None,
                reconnect_started_at=previous.reconnect_started_at
                if previous is not None
                else None,
                reconnect_ms=previous.reconnect_ms if previous is not None else None,
                peak_rss_bytes=previous.peak_rss_bytes if previous is not None else None,
                mode_fallback=fallback,
                hold_pane=hold_pane,
                pane_order=pane_order,
            )
            if recovery is not None:
                match.clients = dict(
                    sorted(match.clients.items(), key=lambda row: row[1].pane_order)
                )
            if match.menu_token is not None:
                MinecraftLocal._set_menu_until(match, match.menu_until)

    @staticmethod
    def _switch_client_controls(match: _Match, client: _Client, requested: InputChoice) -> None:
        if client.player.verify_profile is not None:
            client.player.verify_profile()
        previous_mode = client.control_mode
        if isinstance(client.player, LocalPlayer) and previous_mode == "auto":
            if client.launch.auto_keyboard:
                previous_mode = "keyboard-mouse"
            elif client.launch.auto_touch:
                previous_mode = "touch"
        previous_device = client.launch.device_id if client.launch.relay is not None else None
        previous = InputChoice(previous_mode, previous_device)
        terminate_child(client.process, grace_seconds=1)
        if client.process.poll() is None:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="O cliente anterior ainda está encerrando."
            )
        try:
            _close_client_resources(client)
            MinecraftLocal._spawn_client(
                match, client.player, choice=requested, fallback=previous, hold_pane=True
            )
        except (SteamZeroError, OSError):
            MinecraftLocal._restore_client_controls(match, client, previous)

    @staticmethod
    def _restore_client_controls(match: _Match, client: _Client, previous: InputChoice) -> None:
        try:
            MinecraftLocal._spawn_client(match, client.player, choice=previous, hold_pane=True)
        except (SteamZeroError, OSError):
            identifier = client.player.profile.id
            match.clients.pop(identifier, None)
            match.failed_profile_id = identifier
            if client.join_ms is not None:
                MinecraftLocal._remember_recovery(match, client, controls=previous)
            match.message = f"{client.player.name} não reconectou. Adicione o perfil novamente."
            MinecraftLocal._refresh_allowlist(match)
        else:
            match.message = (
                f"A troca falhou para {client.player.name}. Retomando o controle anterior."
            )

    @staticmethod
    def _remove_exited(match: _Match) -> None:
        for identifier, client in tuple(match.clients.items()):
            if client.process.poll() is not None:
                departing = identifier in MinecraftLocal._departing_guests(match)
                _close_client_resources(client)
                if client.mode_fallback is not None and not departing:
                    MinecraftLocal._restore_client_controls(match, client, client.mode_fallback)
                    continue
                match.clients.pop(identifier)
                if match.bedrock is not None or match.java_allowlist is not None:
                    match.allowlist_pending = True
                if departing:
                    match.recovery_players.pop(identifier, None)
                    continue
                if client.join_ms is not None and (
                    client.connection != "connected" or client.process.returncode
                ):
                    MinecraftLocal._remember_recovery(match, client)
                if client.connection != "connected" or client.process.returncode:
                    match.failed_profile_id = identifier
                    match.message = (
                        f"O cliente de {client.player.name} encerrou. "
                        "Tente adicionar o perfil novamente."
                    )

    def _run(
        self, match: _Match, prism: tuple[str, ...], accept_license: bool, resume_saved: bool
    ) -> None:
        error = ""
        archive_required = False
        try:
            if isinstance(match.host, BedrockLocalPlayer):
                self._run_bedrock(match, match.host, accept_license, resume_saved)
            else:
                self._run_java(match, match.host, prism, accept_license, resume_saved)
        except SteamZeroError as exc:
            archive_required = (
                isinstance(match.host, BedrockLocalPlayer)
                and match.preparation == "server-package"
                and exc.code == "E-NET-CONTENT-LIMIT"
            )
            if exc.code != "E-NET-CANCELLED" or not match.stopping.is_set():
                error = exc.detail or "Não foi possível iniciar o mundo local."
        except net.NetworkFailure as exc:
            if not match.stopping.is_set():
                error = exc.detail or "A preparação do servidor foi interrompida."
        except (OSError, RuntimeError):
            error = "Não foi possível preparar os arquivos ou o processo do mundo local."
        finally:
            try:
                match.avatars.close()
            except (OSError, RuntimeError) as exc:
                _LOGGER.warning("Falha ao fechar os avatares Minecraft (%s).", type(exc).__name__)
            with self._lock:
                self._cancel_join(match)
                match.pending_join = None
                for client in match.clients.values():
                    terminate_child(client.process, grace_seconds=1)
                    _close_client_resources(client)
                match.clients.clear()
                match.target_player_count = None
                match.allowlist_pending = False
                match.tiling.close()
                if match.compositor_lost and not error:
                    if match.recovery_ready:
                        match.message = "A tela dividida encerrou. O mundo foi salvo."
                    else:
                        error = "A tela dividida encerrou e a gravação do mundo não foi confirmada."
                match.phase = "failed" if error else "stopped"
                match.bedrock_archive_required = archive_required
                match.message = error or match.message

    def _run_java(
        self,
        match: _Match,
        host: LocalPlayer,
        prism: tuple[str, ...],
        accept_license: bool,
        resume_saved: bool,
    ) -> None:
        def java_progress(current: int, total: int | None) -> None:
            if total:
                with self._lock:
                    match.preparation_progress = {"current": current, "total": total}

        with _locked_world(host, match.source_world) as (root, world, lock):
            save_directory = world / "world"
            saved = _save_time(save_directory)
            if resume_saved and saved is None:
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail="Mundo compartilhado salvo indisponível."
                )
            if saved is None and world_has_data(save_directory):
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED",
                    detail="O mundo Java está incompleto. Escolha outro mundo ou restaure o save.",
                )
            if accept_license and not _license_accepted():
                fs.write_atomic_text(root / "eula.accepted", JAVA_EULA + "\n")
            if not _license_accepted():
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail="Licença do servidor indisponível."
                )
            if host.prepare_client is not None:
                match.cancel.raise_if_cancelled()
                with net.transfer_observer(
                    progress=java_progress, cancel_check=match.cancel.raise_if_cancelled
                ):
                    host.prepare_client()
            match.cancel.raise_if_cancelled()
            if saved is None:
                record_pending_save(world)
            if match.source_world is not None and saved is None:
                source = host.profile.java_world_directory(
                    JavaDestination(host.instance, "world", match.source_world)
                )
                if source is None:
                    raise SteamZeroError(
                        "E-COMPONENT-DEGRADED", detail="Mundo Java original indisponível."
                    )
                with self._lock:
                    match.preparation = "copying-world"
                    match.preparation_progress = None
                import_world(
                    host.profile.directory,
                    source,
                    save_directory,
                    match.cancel,
                    java_host_account=host.account_id,
                )
            with self._lock:
                match.preparation = "server-package"
                match.preparation_progress = None

            release, jar = runtime.prepare_server(
                host.version, match.cancel, progress=java_progress
            )
            match.cancel.raise_if_cancelled()
            with self._lock:
                match.preparation = "java-runtime"
                match.preparation_progress = None
            java = runtime.server_java(
                release.java_major,
                prism,
                host.profile.directory / "launcher",
                world,
                jar,
                match.cancel,
                progress=java_progress,
            )
            match.cancel.raise_if_cancelled()
            with self._lock:
                match.preparation = "loading-world"
                match.preparation_progress = None
            match.port = _loopback_port()
            _write_server_config(world, match.port)
            _write_java_allowlist(world, (host,))
            with _server_process(java, jar, world, lock) as (process, output):
                _wait_ready(process, output, match.stopping)
                match.java_allowlist = AllowlistReload(
                    process, output, b"whitelist reload\n", _JAVA_ALLOWLIST_RELOADED
                )
                self._serve(match, process, output)
            save_present = _save_time(save_directory) is not None
            if save_present and match.server_ready_ms is not None:
                record_confirmed_save(world)
            if match.compositor_lost:
                match.recovery_ready = save_present

    def _run_bedrock(
        self, match: _Match, host: BedrockLocalPlayer, accept_license: bool, resume_saved: bool
    ) -> None:
        if accept_license and not _license_accepted():
            root = paths.data_home()
            if not root.exists():
                fs.ensure_dir(root)
            common = fs.ensure_private_child(root, "minecraft-worlds")
            fs.write_atomic_text(common / "eula.accepted", JAVA_EULA + "\n")

        def set_preparation(stage: str) -> None:
            with self._lock:
                match.preparation_progress = None
                if stage == "package-ready":
                    match.bedrock_archive_prepared = match.bedrock_archive is not None
                else:
                    match.preparation = stage

        def package_progress(current: int, total: int | None) -> None:
            if total:
                with self._lock:
                    match.preparation_progress = {"current": current, "total": total}

        with (
            net.transfer_observer(
                progress=package_progress, cancel_check=match.cancel.raise_if_cancelled
            ),
            serve_world(
                host.profile.id,
                (host.name,),
                match.cancel,
                accept_license=_license_accepted(),
                archive=match.bedrock_archive,
                xuids={host.name: host.xuid} if host.xuid is not None else None,
                source_world=match.source_world,
                resume_saved=resume_saved,
                preparation=set_preparation,
            ) as server,
        ):
            match.bedrock = server
            match.port = server.port
            self._serve(match, server.process, server.log)
        if match.compositor_lost and server.process.returncode == 0:
            match.recovery_ready = has_shared_bedrock_world(host.profile.id, match.source_world)

    def _serve(self, match: _Match, process: subprocess.Popen[bytes], output: Path) -> None:
        with self._lock:
            if match.stopping.is_set():
                return
            match.server_ready_ms = _elapsed_ms(match.requested_at, time.monotonic())
            if match.tiling.backend == "gamescope" and match.tiling.state == "unavailable":
                match.preparation = "split-display"
        match.tiling.prepare(match.stopping)
        overlay_environment = match.tiling.overlay_environment
        if overlay_environment is not None:
            match.avatars.use_display(overlay_environment)
        with self._lock:
            if match.stopping.is_set():
                return
            match.log = output
            self._spawn_client(match, match.host)
            match.phase = "running"
        with output.open("rb") as source:
            self._observe(match, process, source)

    def _observe(self, match: _Match, process: subprocess.Popen[bytes], source: BinaryIO) -> None:
        dropping = False
        next_memory_sample = 0.0
        memory_roster: tuple[int, ...] = ()
        while not match.stopping.wait(0.75):
            if process.poll() is not None:
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED",
                    detail="O servidor Minecraft encerrou durante a partida.",
                )
            if match.tiling.lost:
                with self._lock:
                    match.compositor_lost = True
                    match.message = "A tela dividida encerrou. Gravando o mundo…"
                    self._request_stop(match)
                return
            with self._lock:
                dropping = _read_player_connections(match, source, dropping)
                before = len(match.clients)
                self._remove_exited(match)
                self._expire_join(match)
                if match.target_player_count is not None:
                    self._apply_player_count(match)
                if self._finish_empty_recovery(match):
                    return
                if not match.clients and match.empty_recovery_until is None:
                    self._request_stop(match)
                    return
                if before != len(match.clients) or match.allowlist_pending:
                    self._refresh_allowlist(match)
                clients = tuple(
                    client for client in match.clients.values() if client.connection == "connected"
                )
                peers = tuple(match.clients.items())
                panes = (
                    ()
                    if any(client.hold_pane for _, client in peers)
                    else tuple(client.process for client in _pane_clients(match))
                )
                keyboard = (
                    next(
                        (client.process for client in clients if _uses_keyboard(client)),
                        None,
                    )
                    if match.split_screen and time.monotonic() >= match.menu_until
                    else None
                )
                gamepads = (
                    tuple(
                        client.process
                        for _, client in peers
                        if not client.launch.allows_desktop(client.control_mode)
                    )
                    if keyboard is not None
                    else ()
                )
            if not match.stopping.is_set():
                now = time.monotonic()
                roster = tuple(client.process.pid for _, client in peers)
                if now >= next_memory_sample or roster != memory_roster:
                    next_memory_sample = now + 4
                    memory_roster = roster
                    self._sample_client_diagnostics(match, process, peers)
                match.tiling.sync(panes, keyboard=keyboard, gamepads=gamepads)
                if match.avatars.available:
                    match.avatars.sync(
                        tuple((client.process, _player_avatar(client.player)) for client in clients)
                    )

    def _sample_client_diagnostics(
        self,
        match: _Match,
        server: subprocess.Popen[bytes],
        peers: tuple[tuple[str, _Client], ...],
    ) -> None:
        server_rss = _process_tree_rss(server)
        samples = []
        for profile_id, client in peers:
            channel = client.launch.frame_channel
            timing = channel.frame_timing() if channel is not None else None
            samples.append((profile_id, client, _process_tree_rss(client.process), timing))
        with self._lock:
            match.server_rss_bytes = server_rss
            if server_rss is not None:
                match.server_peak_rss_bytes = max(match.server_peak_rss_bytes or 0, server_rss)
            for profile_id, client, rss, timing in samples:
                if match.clients.get(profile_id) is client:
                    client.rss_bytes = rss
                    if rss is not None:
                        client.peak_rss_bytes = max(client.peak_rss_bytes or 0, rss)
                    client.frame_timing = timing if client.connection == "connected" else None

    @staticmethod
    def _expire_join(match: _Match) -> None:
        now = time.monotonic()
        departing = MinecraftLocal._departing_guests(match)
        expired = (
            (deadline, identifier, client)
            for identifier, client in match.clients.items()
            if (deadline := client.join_until) is not None
            and deadline <= now
            and identifier not in departing
        )
        pending = min(expired, key=lambda entry: entry[0], default=None)
        if pending is None:
            return
        _, identifier, client = pending
        terminate_child(client.process, grace_seconds=1)
        if client.process.poll() is None:
            # Keep the panel reserved, but allow other expired clients to close.
            client.join_until = time.monotonic() + _CLIENT_EXIT_RETRY
            return
        _close_client_resources(client)
        if client.mode_fallback is not None:
            MinecraftLocal._restore_client_controls(match, client, client.mode_fallback)
            return
        match.clients.pop(identifier)
        if client.join_ms is not None:
            MinecraftLocal._remember_recovery(match, client)
        match.failed_profile_id = identifier
        match.message = (
            f"{client.player.name} não entrou no mundo a tempo. Tente adicionar o perfil novamente."
        )


def _menu_controller_state(client: _Client | None) -> str | None:
    if client is None or client.process.poll() is not None:
        return None
    return client.launch.gamepad_menu()


def _player_avatar(player: _Player) -> str | None:
    if player.avatar is not None:
        with suppress(OSError, SteamZeroError, ValueError):
            return player.avatar()
    return None


def _close_client_resources(client: _Client) -> None:
    if client.pending_control_switch is not None:
        client.pending_control_switch.cancel.cancel()
    try:
        client.resources.close()
    except (OSError, SteamZeroError) as exc:
        _LOGGER.warning("Falha ao liberar recursos do cliente Minecraft (%s).", type(exc).__name__)


def _matches_active_account(expected: tuple[str | None, str], incoming: _Player) -> bool:
    account, name = expected
    if account is not None:
        return account == incoming.account_id
    return name.casefold() == incoming.name.casefold()


def _same_account(first: _Player, second: _Player) -> bool:
    if first.name.casefold() == second.name.casefold():
        return True
    if isinstance(first, LocalPlayer) and isinstance(second, LocalPlayer):
        return first.account_id is not None and first.account_id == second.account_id
    return (
        isinstance(first, BedrockLocalPlayer)
        and isinstance(second, BedrockLocalPlayer)
        and first.xuid is not None
        and first.xuid == second.xuid
    )


def _keyboard_reserved(match: _Match | None, profile_id: str) -> bool:
    return (
        match is not None
        and match.split_screen
        and any(
            identifier != profile_id and _uses_keyboard(client)
            for identifier, client in match.clients.items()
        )
    )


def _uses_keyboard(client: _Client) -> bool:
    return client.launch.uses_keyboard(client.control_mode)


def _pane_clients(match: _Match) -> tuple[_Client, ...]:
    return tuple(client for client in match.clients.values() if client.join_ms is not None)


def _require_keyboard_available(match: _Match, profile_id: str) -> None:
    if _keyboard_reserved(match, profile_id):
        raise SteamZeroError(
            "E-TX-LOCKED",
            detail=(
                "O teclado e mouse já estão reservados a outro jogador. "
                "Escolha um gamepad ou toque compatível para este perfil."
            ),
        )


def _process_tree_rss(process: subprocess.Popen[bytes]) -> int | None:
    if process.poll() is not None:
        return None
    samples = []
    for pid in _child_tree(process.pid):
        try:
            status = (Path("/proc") / str(pid) / "status").read_text()
        except (OSError, UnicodeError):
            continue
        rss, _ = parse_status_memory(status)
        if rss is not None:
            samples.append(rss)
    return sum(samples) if samples and process.poll() is None else None


def _elapsed_ms(start: float, end: float) -> int:
    return round((end - start) * 1000)


def _read_player_connections(match: _Match, source: BinaryIO, dropping: bool) -> bool:
    for _ in range(32):
        offset = source.tell()
        line = source.readline(_MAX_LOG_LINE)
        if not line:
            break
        if not line.endswith(b"\n"):
            if len(line) < _MAX_LOG_LINE:
                source.seek(offset)
                break
            dropping = True
            continue
        if dropping:
            dropping = False
            continue
        line = line.rstrip(b"\r\n")
        if isinstance(match.host, BedrockLocalPlayer):
            login, logout = _BEDROCK_SPAWN.fullmatch(line), _BEDROCK_LOGOUT.fullmatch(line)
        else:
            login, logout = _LOGIN.fullmatch(line), _LOGOUT.fullmatch(line)
        event = login or logout
        if event is None:
            continue
        name = event[1].decode("utf-8", errors="replace")
        for client in match.clients.values():
            player = client.player
            if offset < client.log_offset:
                continue
            if isinstance(player, BedrockLocalPlayer) and player.xuid is not None:
                if event[2] != player.xuid.encode("ascii"):
                    continue
            elif name.casefold() != player.name.casefold():
                continue
            if login is not None:
                match.empty_recovery_until = None
                match.recovery_players.pop(player.profile.id, None)
                if player.profile.id != match.host.profile.id:
                    match.guest_accounts[player.profile.id] = (player.account_id, player.name)
                if client.connection != "connected" and client.launch.frame_channel is not None:
                    client.launch.frame_channel.discard_frame_timing()
                if isinstance(player, BedrockLocalPlayer) and valid_gamertag(name):
                    client.reported_name = name
                now = time.monotonic()
                if client.join_ms is None:
                    client.join_ms = _elapsed_ms(client.requested_at, now)
                    if match.first_play_ms is None:
                        match.first_play_ms = _elapsed_ms(match.requested_at, now)
                if client.reconnect_started_at is not None:
                    client.reconnect_ms = _elapsed_ms(client.reconnect_started_at, now)
                    client.reconnect_started_at = None
                client.connection = "connected"
                client.join_until = None
                client.reconnect_id = None
                client.mode_fallback = None
                client.hold_pane = False
            elif client.connection == "connected":
                now = time.monotonic()
                client.connection = "reconnecting"
                client.reconnect_id = ids.new_ulid()
                client.frame_timing = None
                client.reconnect_started_at = now
                client.reconnect_ms = None
                client.join_until = now + _CLIENT_JOIN_TIMEOUT
            break
    return dropping


def _license_accepted() -> bool:
    try:
        path = paths.data_home() / "minecraft-worlds" / "eula.accepted"
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            return (
                stat.S_ISREG(info.st_mode)
                and info.st_uid == os.getuid()
                and info.st_mode & 0o077 == 0
                and source.read(128) == (JAVA_EULA + "\n").encode()
            )
    except OSError:
        return False


def _world_identity(instance: str) -> str:
    return hashlib.sha256(instance.encode()).hexdigest()[:32]


def _saved_server_directory(
    profile: MinecraftProfile, instance: str, version: str, source_world: str | None = None
) -> Path | None:
    directory = paths.data_home()
    parts: tuple[str, ...] = ("minecraft-worlds", profile.id, _world_identity(instance), version)
    if source_world is not None:
        if not _safe_segment(source_world):
            return None
        parts = (*parts, "imports", source_world)
    try:
        for part in parts:
            directory /= part
            state = directory.lstat()
            if (
                not stat.S_ISDIR(state.st_mode)
                or state.st_uid != os.getuid()
                or state.st_mode & 0o077
            ):
                return None
    except OSError:
        return None
    return directory


def saved_world_time(
    profile: MinecraftProfile, instance: str, version: str, source_world: str | None = None
) -> int | None:
    directory = _saved_server_directory(profile, instance, version, source_world)
    if directory is None:
        return None
    saved = _save_time(directory / "world")
    return confirmed_save_time(directory, saved) if saved is not None else None


def has_shared_java_world(
    profile: MinecraftProfile, instance: str, version: str, source_world: str | None = None
) -> bool:
    directory = _saved_server_directory(profile, instance, version, source_world)
    return directory is not None and _save_time(directory / "world") is not None


def imported_worlds(profile: MinecraftProfile, instance: str, version: str) -> list[str]:
    directory = _saved_server_directory(profile, instance, version)
    if directory is None:
        return []
    imports = directory / "imports"
    try:
        info = imports.lstat()
        if stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and info.st_mode & 0o077 == 0:
            return [child.name for child in imports.iterdir() if _safe_segment(child.name)]
    except OSError:
        pass
    return []


def _save_time(world: Path) -> int | None:
    try:
        state = world.lstat()
        if not stat.S_ISDIR(state.st_mode) or state.st_uid != os.getuid() or state.st_mode & 0o022:
            return None
        for name in ("level.dat", "level.dat_old"):
            try:
                state = (world / name).lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(state.st_mode) or state.st_uid != os.getuid():
                return None
            if state.st_size > 0:
                return state.st_mtime_ns
    except OSError:
        pass
    return None


@contextmanager
def _locked_world(
    player: LocalPlayer, source_world: str | None = None
) -> Iterator[tuple[Path, Path, int]]:
    data = paths.data_home()
    if not data.exists():
        fs.ensure_dir(data)
    root = fs.ensure_private_child(data, "minecraft-worlds")
    lock = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SteamZeroError(
                "E-TX-LOCKED", detail="Já existe um servidor local em execução."
            ) from exc
        profile = fs.ensure_private_child(root, player.profile.id)
        identity = _world_identity(player.instance)
        instance = fs.ensure_private_child(profile, identity)
        directory = fs.ensure_private_child(instance, player.version)
        if source_world is not None:
            imports = fs.ensure_private_child(directory, "imports")
            directory = fs.ensure_private_child(imports, source_world)
        yield root, directory, lock
    finally:
        os.close(lock)


def _loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((_HOST, 0))
        return int(probe.getsockname()[1])


def _write_java_allowlist(world: Path, players: tuple[_Player, ...]) -> None:
    entries = []
    for player in players:
        if not isinstance(player, LocalPlayer) or player.account_id is None:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail="Confira a conta Microsoft deste perfil no Prism antes de entrar.",
            )
        entries.append({"uuid": str(UUID(player.account_id)), "name": player.name})
    fs.write_atomic_text(world / "whitelist.json", json.dumps(entries))


def _write_server_config(world: Path, port: int) -> None:
    fs.write_atomic_text(world / "eula.txt", f"# {JAVA_EULA}\neula=true\n")
    fs.write_atomic_text(
        world / "server.properties",
        f"server-ip={_HOST}\nserver-port={port}\nmax-players={_LIMIT}\n"
        "level-name=world\nonline-mode=true\nwhite-list=true\nenforce-whitelist=true\n"
        "enable-rcon=false\nenable-query=false\n"
        "view-distance=6\nsimulation-distance=4\n",
    )


@contextmanager
def _server_process(
    java: tuple[str, ...], jar: Path, world: Path, lock: int
) -> Iterator[tuple[subprocess.Popen[bytes], Path]]:
    log = world / "steamzero-server.log"
    fs.write_atomic(log, b"")
    with fs.AppendWriter(log) as output:
        process = spawn_supervised(
            (*java, "-Xms256M", "-Xmx1G", "-jar", str(jar), "nogui"),
            env=runtime.java_environment(),
            cwd=world,
            stdin=subprocess.PIPE,
            stdout=output.fileno(),
            pass_fds=(lock,),
        )
        try:
            yield process, log
        except BaseException:
            with suppress(SteamZeroError):
                _stop_server(process)
            raise
        else:
            _stop_server(process)


def _wait_ready(process: subprocess.Popen[bytes], log: Path, stopping: threading.Event) -> None:
    limit = time.monotonic() + _STARTUP_TIMEOUT
    recent = b""
    with log.open("rb") as source:
        while not stopping.is_set() and time.monotonic() < limit:
            if process.poll() is not None:
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED",
                    detail="O servidor Java encerrou antes de preparar o mundo.",
                )
            recent += source.read(65_536)
            if any(
                b"Done (" in line and b'! For help, type "help"' in line
                for line in recent.splitlines()
            ):
                return
            recent = recent[-256:]
            stopping.wait(0.2)
    if not stopping.is_set():
        raise SteamZeroError(
            "E-COMPONENT-DEGRADED", detail="O servidor Java não ficou pronto a tempo."
        )


def _stop_server(process: subprocess.Popen[bytes]) -> None:
    try:
        if process.poll() is None and process.stdin is not None:
            process.stdin.write(b"stop\n")
            process.stdin.flush()
            if process.wait(timeout=_SAVE_TIMEOUT) == 0:
                return
    except (OSError, subprocess.TimeoutExpired):
        pass
    finally:
        if process.stdin is not None:
            with suppress(OSError):
                process.stdin.close()
    terminate_child(process)
    raise SteamZeroError(
        "E-COMPONENT-DEGRADED", detail="O servidor Java encerrou sem confirmar a gravação do mundo."
    )
