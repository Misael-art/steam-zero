# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Ponte entre o processo do AURA Launcher e a cena QML.

Segue o mesmo desenho já usado pela central: servidor em loopback, token por
execução e o QML como processo separado. O token não é formalidade — sem ele,
qualquer processo local poderia disparar jogos na máquina do usuário.

Vive num adapter porque abre socket e cria processo; o domínio resolve foco e
página, e nada aqui decide navegação.
"""

from __future__ import annotations

import importlib.resources
import json
import os
import re
import secrets
import shutil
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from steamzero.adapters.controller_board import ControllerBoard
from steamzero.adapters.launcher_menu_trigger import publish_menu_endpoint
from steamzero.adapters.launcher_process import supervised_child
from steamzero.adapters.launcher_receipt import LaunchAttempt
from steamzero.adapters.minecraft_journey import MinecraftJourney
from steamzero.adapters.minecraft_tiling import KWinTiling
from steamzero.adapters.roblox_favorites import RobloxFavorites
from steamzero.adapters.save_journal import SaveJournal
from steamzero.adapters.session_overlay import SessionOverlayAdapter
from steamzero.core import ids, log, paths
from steamzero.core.errors import ERROR_CATALOG, SteamZeroError
from steamzero.core.title_variants import (
    TITLE_VARIANT_MODES,
    normalize_title_variants,
    select_title_variant,
)
from steamzero.core.title_variants import (
    title_variants as build_title_variants,
)
from steamzero.domain.catalog_search import CatalogSearchQuery, search_records
from steamzero.domain.experience_journey import SESSION_STAGES
from steamzero.domain.nes_famicom import MesenHdPack
from steamzero.domain.scene_layout import LayoutBounds, LayoutRecipe
from steamzero.domain.session_overlay import resolve_session_overlay
from steamzero.launcher.cinema import resolve_cinema_covers
from steamzero.launcher.journey_runtime import JourneyRuntime
from steamzero.launcher.launch import forget_context, read_recovery_context, recovery_context
from steamzero.launcher.navigation import HomeSection, resolve_home_focus
from steamzero.launcher.session import restore_context

if TYPE_CHECKING:
    from subprocess import Popen

#: Devolve a tentativa com recibo (ou ``None`` na rota Steam, sem recibo).
LaunchCallback = Callable[[str, str], LaunchAttempt | None]
LaunchBezelCallback = Callable[[str, str, str], LaunchAttempt | None]
# AURA Launcher deve usar o backend acelerado do host.  O caminho software
# continua disponível como degradação explícita para hosts sem RHI utilizável;
# valores vindos do ambiente nunca são repassados diretamente ao QML.
_QT_QUICK_BACKEND = "opengl"
_ALLOWED_QT_QUICK_BACKENDS = frozenset({"opengl", "software"})
_QSG_RENDER_LOOP = "basic"
_ALLOWED_QSG_RENDER_LOOPS = frozenset({"basic", "threaded"})

#: Comprimento máximo do detalhe do erro persistido no journal (D-17): o
#: texto cru pode conter caminhos locais, mas o rastro resolúvel precisa
#: caber numa linha JSONL e continuar legível para o suporte.
MAX_LAUNCH_DETAIL = 240


def _valid_client_request_id(value: object) -> bool:
    return (
        isinstance(value, str)
        and 1 <= len(value) <= 128
        and value.isascii()
        and all(character.isalnum() or character in "-_." for character in value)
    )


def _valid_checkpoint_id(value: object) -> bool:
    return (
        isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)
    )


def _retained_terminal(result: Mapping[str, Any]) -> bool:
    return result.get("state") == "closed" or (
        result.get("state") == "failed" and result.get("failureCode") == "E-SESSION-ORPHANED"
    )


@dataclass(frozen=True)
class _LaunchRequest:
    client_id: str
    game_id: str
    focus_id: str
    checkpoint_id: str | None
    attempt: LaunchAttempt | None


def _resolve_qt_quick_backend() -> str:
    requested = os.environ.get("STEAMZERO_QT_QUICK_BACKEND", _QT_QUICK_BACKEND)
    return requested if requested in _ALLOWED_QT_QUICK_BACKENDS else _QT_QUICK_BACKEND


def _resolve_qsg_render_loop() -> str:
    requested = os.environ.get(
        "STEAMZERO_QSG_RENDER_LOOP", os.environ.get("QSG_RENDER_LOOP", _QSG_RENDER_LOOP)
    )
    return requested if requested in _ALLOWED_QSG_RENDER_LOOPS else _QSG_RENDER_LOOP


def _performance_report_url() -> str:
    value = os.environ.get("STEAMZERO_PERF_REPORT_URL", "")
    if value.startswith("http://127.0.0.1:") and " " not in value and "\n" not in value:
        return value
    return ""


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    @property
    def _bridge(self) -> LauncherBridge:
        bridge = getattr(self.server, "bridge", None)
        if not isinstance(bridge, LauncherBridge):
            raise RuntimeError("servidor sem ponte associada")
        return bridge

    def _authorized(self) -> bool:
        return secrets.compare_digest(self.headers.get("X-SteamZero-Token", ""), self._bridge.token)

    def do_GET(self) -> None:
        if not self._authorized():
            self._send(403, {"error": "token inválido"})
            return
        if self.path == "/model":
            self._send(200, self._bridge.model())
            return
        if self.path in {"/minecraft", "/minecraft/local", "/roblox"} or self.path.startswith(
            "/minecraft/profile?"
        ):
            self._platform_request()
            return
        if self.path == "/controllers":
            board = self._bridge.controllers
            self._send(200, board.view() if board else {"available": False, "devices": []})
            return
        if self.path == "/readiness" or self.path.startswith("/readiness?"):
            game_id = self._query_param("gameId")
            if not game_id:
                self._send(400, {"error": "gameId ausente"})
                return
            try:
                result = self._bridge.readiness(game_id)
            except KeyError:
                self._send(404, {"error": "LAUNCHER-GAME-NOT-FOUND-001"})
                return
            self._send(200, result)
            return
        if self.path == "/checkpoints" or self.path.startswith("/checkpoints?"):
            try:
                checkpoints = self._bridge.checkpoints(self._query_param("gameId") or "")
            except (KeyError, ValueError, OSError, RuntimeError, SteamZeroError):
                self._send(409, {"error": "checkpoints indisponíveis"})
                return
            self._send(200, dict(checkpoints))
            return
        if self.path == "/journey/launch-stages":
            self._send(200, self._bridge.journey_launch_stages())
            return
        if self.path == "/journey/current":
            self._send(200, self._bridge.journey_current())
            return
        if self.path == "/session/menu":
            self._send(200, self._bridge.minecraft_menu())
            return
        if self.path.startswith("/session?"):
            client_id = self._query_param("clientRequestId")
            if client_id is not None and not _valid_client_request_id(client_id):
                self._send(400, {"error": "LAUNCHER-CLIENT-REQUEST-INVALID-001"})
                return
            stage = self._query_param("stage")
            if stage is not None and stage not in SESSION_STAGES:
                self._send(400, {"error": "JOURNEY-STAGE-REFERENCE-MISSING"})
                return
            self._send(
                200,
                self._bridge.session(
                    self._query_param("gameId") or "",
                    include_overlay=self._query_param("overlay") == "1",
                    journey_stage=stage,
                    client_request_id=client_id,
                ),
            )
            return
        if self.path.startswith("/cinema?"):
            try:
                body = self._bridge.cinema(
                    self._query_param("focus") or "",
                    width=float(self._query_param("width") or "0"),
                    height=float(self._query_param("height") or "0"),
                )
            except ValueError:
                self._send(400, {"error": "LAUNCHER-CINEMA-REQUEST-001"})
                return
            self._send(200, body)
            return
        if self.path.startswith("/search?"):
            params = self._query_params()
            query = params.get("query", params.get("q"))
            if query is None:
                self._send(400, {"error": "parâmetro query/q ausente"})
                return
            payload: dict[str, str] = {"query": query}
            for canonical, aliases in (
                ("platformId", ("platformId", "platform")),
                ("systemId", ("systemId", "system")),
                ("mediaKind", ("mediaKind", "kind")),
            ):
                for alias in aliases:
                    if alias in params:
                        payload[canonical] = params[alias]
                        break
            self._send(200, self._bridge.search(payload))
            return
        self._send(404, {"error": "rota desconhecida"})

    def do_POST(self) -> None:
        if not self._authorized():
            self._send(403, {"error": "token inválido"})
            return
        if self.path not in {
            "/launch",
            "/prepare",
            "/session/action",
            "/session/recover",
            "/journey/event",
            "/controllers",
            "/input/focus",
            "/split/start",
            "/library/open",
            "/central/open",
            "/library/refresh",
            "/session/checkpoint",
            "/checkpoints/recover",
            "/checkpoints/native/restore",
            "/session/transmission",
            "/session/hd-pack",
            "/session/menu",
            "/session/menu/focus",
            "/minecraft",
            "/roblox",
        }:
            self._send(404, {"error": "rota desconhecida"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if not 0 < length <= 4096:
            self.close_connection = True
            self._send(400, {"error": "LAUNCHER-REQUEST-SIZE-001"})
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._send(400, {"error": "corpo inválido"})
            return
        if not isinstance(payload, dict):
            self._send(400, {"error": "corpo inválido"})
            return
        if self.path in {"/minecraft", "/roblox"}:
            self._platform_request(payload)
            return
        if self.path == "/checkpoints/recover":
            status, result = self._bridge.recover_checkpoint(payload)
            self._send(status, result)
            return
        if self.path == "/split/start":
            status, result = self._bridge.start_group(payload)
            self._send(status, result)
            return
        if self.path == "/input/focus":
            status, result = self._bridge.input_focus(payload)
            self._send(status, result)
            return
        if self.path == "/checkpoints/native/restore":
            status, result = self._bridge.restore_native_save(payload)
            self._send(status, result)
            return
        if self.path == "/session/menu":
            session_id = payload.get("minecraftSessionId")
            profile_id = payload.get("profileId")
            accepted = (
                self._bridge.request_session_menu()
                if not payload
                else set(payload) in ({"minecraftSessionId"}, {"minecraftSessionId", "profileId"})
                and isinstance(session_id, str)
                and ids.is_ulid(session_id)
                and (
                    "profileId" not in payload
                    or (isinstance(profile_id, str) and ids.is_ulid(profile_id))
                )
                and self._bridge.request_minecraft_menu(session_id, profile_id)
            )
            self._send(200 if accepted else 409, {"accepted": accepted})
            return
        if self.path == "/session/menu/focus":
            status, focused = self._bridge.focus_minecraft_menu(payload)
            self._send(status, focused)
            return
        if self.path == "/controllers":
            board = self._bridge.controllers
            status, result = (
                board.assign(payload) if board else (503, {"available": False, "devices": []})
            )
            self._send(status, result)
            return
        if self.path == "/session/transmission":
            status, result = self._bridge.open_session_transmission(payload)
            self._send(status, result)
            return
        if self.path == "/central/open":
            status, result = self._bridge.open_central(payload)
            self._send(status, result)
            return
        if self.path == "/library/open":
            status, result = self._bridge.open_library(payload)
            self._send(status, result)
            return
        if self.path == "/library/refresh":
            status, result = self._bridge.refresh_library(payload)
            self._send(status, result)
            return
        if self.path == "/session/hd-pack":
            status, result = self._bridge.session_hd_pack(payload)
            self._send(status, result)
            return
        if self.path == "/session/checkpoint":
            status, result = self._bridge.annotate_checkpoint(payload)
            self._send(status, result)
            return
        if self.path == "/prepare":
            game_id = payload.get("gameId")
            if not isinstance(game_id, str) or not game_id:
                self._send(400, {"error": "gameId inválido"})
                return
            try:
                result = self._bridge.prepare_game(game_id)
            except KeyError:
                self._send(404, {"error": "LAUNCHER-GAME-NOT-FOUND-001"})
                return
            state = result["state"]
            self._send(202 if state == "preparing" else 200 if state == "ready" else 409, result)
            return
        if self.path == "/journey/event":
            result = self._bridge.journey_event(payload)
            self._send(200, result)
            return
        if self.path == "/session/recover":
            game_id = payload.get("gameId")
            session_id = payload.get("sessionId")
            if (
                not isinstance(game_id, str)
                or not game_id
                or not isinstance(session_id, str)
                or not ids.is_ulid(session_id)
                or set(payload) != {"gameId", "sessionId"}
            ):
                self._send(400, {"error": "LAUNCHER-SESSION-RECOVERY-IDENTITY-001"})
                return
            result = self._bridge.recover_session(game_id, session_id)
            self._send(200 if result["accepted"] else 409, result)
            return
        if self.path == "/session/action":
            game_id = payload.get("gameId")
            session_id = payload.get("sessionId")
            action_id = payload.get("actionId")
            slot = payload.get("slot")
            checkpoint_id = payload.get("checkpointId")
            disc_id = payload.get("discId")
            confirmed = payload.get("confirmed", False)
            request_id = payload.get("requestId")
            if (
                not isinstance(game_id, str)
                or not game_id
                or not isinstance(session_id, str)
                or not session_id
                or not isinstance(action_id, str)
                or not action_id
                or not isinstance(confirmed, bool)
                or not isinstance(request_id, str)
                or not 1 <= len(request_id) <= 128
                or any(character in request_id for character in "\x00\r\n")
            ):
                self._send(400, {"error": "AURA-OSD-REQUEST-001"})
                return
            if slot is not None and (
                isinstance(slot, bool) or not isinstance(slot, int) or not 0 <= slot <= 999
            ):
                self._send(400, {"error": "AURA-SAVE-STATE-REQUEST-002"})
                return
            if action_id == "resumeCheckpoint" and (
                not isinstance(checkpoint_id, str) or len(checkpoint_id) != 64
            ):
                self._send(400, {"error": "AURA-CHECKPOINT-IDENTITY"})
                return
            if disc_id is not None and (not isinstance(disc_id, str) or not 0 < len(disc_id) <= 64):
                self._send(400, {"error": "AURA-DISC-REQUEST-003"})
                return
            result = self._bridge.session_action(
                game_id,
                session_id,
                action_id,
                request_id=request_id,
                slot=slot,
                checkpoint_id=checkpoint_id,
                disc_id=disc_id,
                confirmed=confirmed,
            )
            self._send(200 if result["accepted"] else 409, result)
            return
        game_id = str(payload.get("gameId", ""))
        focus_id = str(payload.get("focusId", ""))
        client_id = payload.get("clientRequestId")
        checkpoint_id = payload.get("checkpointId")
        if "checkpointId" in payload and not _valid_checkpoint_id(checkpoint_id):
            self._send(400, {"error": "checkpoint inválido"})
            return
        if "clientRequestId" in payload and not _valid_client_request_id(client_id):
            self._send(400, {"error": "LAUNCHER-CLIENT-REQUEST-INVALID-001"})
            return
        if not game_id:
            self._send(400, {"error": "gameId ausente"})
            return
        try:
            attempt = self._bridge.launch(
                game_id,
                focus_id,
                client_request_id=cast(str | None, client_id),
                checkpoint_id=cast(str | None, checkpoint_id),
            )
        except LaunchBlocked as blocked:
            # Falha comprovadamente anterior ao spawn: o motivo já é escrito
            # para o usuário e dá a ação que resolve.
            self._send(
                409,
                {
                    "error": {
                        "code": blocked.code,
                        "detail": blocked.reason,
                        "impact": "O jogo não foi iniciado.",
                        "canPrepare": blocked.can_prepare,
                    }
                },
            )
            return
        except (OSError, ValueError, SteamZeroError) as exc:
            # Exception text can contain local paths or credentials. Publish a
            # stable recovery contract, never an unfiltered traceback/detail.
            # D-17: o code genérico não pode ser beco sem saída — o
            # diagnosticId amarra o corpo 409 à linha do journal onde a causa
            # existe (ADR-0011), sem vazar o texto da exceção para a UI.
            diagnostic_id = log.new_correlation_id()
            log.get_logger(correlation_id=diagnostic_id).error(
                "launcher.launch.failed",
                gameId=game_id,
                errorType=type(exc).__name__,
                errorCode=getattr(exc, "code", ""),
                errorDetail=str(exc)[:MAX_LAUNCH_DETAIL],
            )
            self._send(
                409,
                {
                    "error": {
                        "code": getattr(exc, "code", None) or "LAUNCHER-LAUNCH-FAILED-001",
                        "cause": "Não foi possível preparar o lançamento.",
                        "impact": "O Launcher não confirmou o início do jogo.",
                        "diagnosticId": diagnostic_id,
                        "nextAction": (
                            f"Consulte o diagnóstico {diagnostic_id} em "
                            f"{paths.core_log()} e tente novamente."
                        ),
                    }
                },
            )
            return
        # O requestId publica a tentativa criada: é ele que o shell exige de
        # volta numa falha sem sessionId, para que resposta de tentativa antiga
        # nunca altere um pedido novo. Sem recibo (rota Steam), requestId nulo.
        acknowledgment = {"requestId": attempt.request_id if attempt is not None else None}
        if client_id is not None:
            acknowledgment["clientRequestId"] = client_id
        self._send(200, acknowledgment)

    def _query_param(self, name: str) -> str | None:
        return self._query_params().get(name)

    def _query_params(self) -> dict[str, str]:
        from urllib.parse import parse_qs, urlsplit

        parsed = urlsplit(self.path)
        return {
            name: values[0]
            for name, values in parse_qs(parsed.query, keep_blank_values=True).items()
            if values
        }

    def _platform_request(self, payload: dict[str, Any] | None = None) -> None:
        service = self._bridge.roblox if self.path == "/roblox" else self._bridge.minecraft
        if service is None:
            self._send(404, {"error": "Plataforma indisponível neste Launcher."})
            return
        try:
            if payload is not None:
                result = service.request(payload)
            elif isinstance(service, MinecraftJourney) and self.path == "/minecraft/local":
                result = service.local_view()
            elif isinstance(service, MinecraftJourney) and self.path.startswith(
                "/minecraft/profile?"
            ):
                result = service.profile_view(
                    self._query_param("componentId") or "", self._query_param("profileId") or ""
                )
            else:
                result = service.view()
        except SteamZeroError as exc:
            self._send(400 if exc.code == "E-API-SCHEMA" else 409, {"error": str(exc)})
            return
        except OSError:
            self._send(503, {"error": "Não foi possível acessar o perfil ou abrir o launcher."})
            return
        self._send(200, result)

    def _send(self, status: int, body: dict[str, Any]) -> None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        with suppress(BrokenPipeError, ConnectionResetError):
            self.end_headers()
            self.wfile.write(payload)

    def log_message(self, *_: Any) -> None:
        """Silencia o log HTTP: ele carregaria o token na linha de requisição."""


class _Server(ThreadingHTTPServer):
    bridge: LauncherBridge


class LaunchBlocked(Exception):
    """Prontidão negou o lançamento antes de qualquer spawn."""

    def __init__(self, code: str, reason: str, can_prepare: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.reason = reason
        self.can_prepare = can_prepare


def _public_reason(reason: str) -> str:
    """Motivo acionável sem caminho local: o home vira ``~``."""
    home = str(Path.home())
    return reason.replace(home, "~")[:240]


_STEP_ID = re.compile(r"[a-z]{1,24}")


def _public_steps(value: object) -> list[dict[str, str]]:
    """Preparation steps the product observed, bounded and without local paths."""
    if not isinstance(value, list):
        return []
    steps: list[dict[str, str]] = []
    for row in value[:16]:
        if not isinstance(row, Mapping) or row.get("state") not in {"ok", "blocked"}:
            continue
        step_id = row.get("id")
        if not isinstance(step_id, str) or not _STEP_ID.fullmatch(step_id):
            continue
        step = {"id": step_id, "state": str(row["state"])}
        for key in ("label", "detail", "resolution"):
            text = row.get(key)
            if isinstance(text, str) and text:
                step[key] = _public_reason(text)[:240]
        steps.append(step)
    return steps


class LauncherBridge:
    """Serve o modelo resolvido e recebe o pedido de lançamento."""

    def __init__(
        self,
        *,
        sections: Sequence[HomeSection],
        context_path: Path,
        on_launch: LaunchCallback,
        on_launch_bezel: LaunchBezelCallback | None = None,
        on_launch_checkpoint: Callable[[str, str, str], LaunchAttempt | None] | None = None,
        checkpoints: Callable[[str], Mapping[str, Any]] | None = None,
        recover_checkpoint: Callable[[str, str, str], Mapping[str, Any]] | None = None,
        restore_native_save: Callable[[str, str, str], Mapping[str, Any]] | None = None,
        checkpoint_game_ids: Sequence[str] = (),
        titles: Mapping[str, str] | None = None,
        covers: Mapping[str, str] | None = None,
        title_variants: Mapping[str, Sequence[str]] | None = None,
        title_mode: str = "full",
        accessibility: Mapping[str, Any] | None = None,
        return_context: Mapping[str, Any] | None = None,
        catalog_summary: Mapping[str, Any] | None = None,
        catalog_records: Sequence[Mapping[str, Any]] | None = None,
        metadata: Mapping[str, Mapping[str, Any]] | None = None,
        session_observer: Callable[[str], dict[str, Any]] | None = None,
        session_by_id: Callable[[str, str], dict[str, Any]] | None = None,
        recover_session: Callable[[str, str], Mapping[str, Any]] | None = None,
        session_overlay: SessionOverlayAdapter | None = None,
        journey_runtime: JourneyRuntime | None = None,
        journey_diagnostic: Mapping[str, Any] | None = None,
        readiness: Callable[[str], Mapping[str, Any]] | None = None,
        prepare: Callable[[str], Mapping[str, Any]] | None = None,
        readiness_observer: Callable[[str], Mapping[str, Any]] | None = None,
        controllers: ControllerBoard | None = None,
        gamepad_navigator: Any | None = None,
        group_play: Callable[[str], Mapping[str, Any]] | None = None,
        group_active: Callable[[], bool] | None = None,
        group_game_ids: Sequence[str] = (),
        open_transmission: Callable[[], None] | None = None,
        open_library: Callable[[], None] | None = None,
        open_central: Callable[[], None] | None = None,
        library_window_open: Callable[[], bool] | None = None,
        refresh_library: Callable[[], None] | None = None,
        hd_pack_profile: Callable[[str, str, MesenHdPack | None], Mapping[str, Any]] | None = None,
        minecraft: MinecraftJourney | None = None,
        roblox: RobloxFavorites | None = None,
    ) -> None:
        self.controllers = controllers
        self._gamepad_navigator = gamepad_navigator
        self._group_play = group_play
        self._group_active = group_active
        self._group_game_ids = frozenset(group_game_ids)
        self.minecraft = minecraft
        self.roblox = roblox
        self._open_transmission = open_transmission
        self._open_library = open_library
        self._open_central = open_central
        self._library_window_open = library_window_open
        self._refresh_library = refresh_library
        self._hd_pack_profile = hd_pack_profile
        self._session_menu_sequence = 0
        self._minecraft_menu_sequence = 0
        self._minecraft_menu_session: str | None = None
        self._minecraft_menu_profile: str | None = None
        self._menu_renderer: Popen[bytes] | None = None
        self._save_journal = SaveJournal(paths.state_home() / "save-journal")
        self._readiness = readiness
        self._readiness_observer = (
            readiness_observer if readiness_observer is not None else readiness
        )
        self._prepare = prepare
        self._preparing: dict[str, threading.Thread] = {}
        self._prepare_failures: dict[str, str] = {}
        self._sections = tuple(sections)
        self._game_ids = frozenset(game for section in self._sections for game in section.items)
        self._titles = dict(titles or {})
        self._covers = dict(covers or {})
        self._metadata = {key: dict(value) for key, value in (metadata or {}).items()}
        self._catalog_records = {
            str(record.get("id")): dict(record)
            for record in (catalog_records or ())
            if isinstance(record, Mapping) and record.get("id")
        }
        self._session_observer = session_observer
        self._session_by_id = session_by_id
        self._recover_session = recover_session
        self._session_overlay = session_overlay
        self._journey_runtime = journey_runtime
        self._journey_diagnostic = dict(journey_diagnostic or {})
        self._previous_sessions: dict[str, str | None] = {}
        self._pending_game: str | None = None
        self._attempts: dict[str, LaunchAttempt] = {}
        # One retained request, bounded by the current bridge lifetime. A lost
        # HTTP reply must not consume the only proof of a terminal receipt.
        self._launch_request: _LaunchRequest | None = None
        self._session_lock = threading.RLock()
        # Catalog fields are replaced together by a library reload. The model
        # reads them under this short lock so a slow launch callback, which
        # holds the session lock, never blocks the catalog.
        self._catalog_lock = threading.Lock()
        self._journey_request_results: dict[str, tuple[str, dict[str, Any]]] = {}
        self._session_action_results: dict[str, tuple[str, dict[str, Any]]] = {}
        self._last_recovery: tuple[str, str, dict[str, Any]] | None = None
        if title_mode not in TITLE_VARIANT_MODES:
            raise ValueError(f"modo de título desconhecido: {title_mode}")
        self._title_mode = title_mode
        supplied_variants = title_variants or {}
        self._title_variants = {
            game_id: normalize_title_variants(supplied_variants.get(game_id, ()))
            or build_title_variants(title)
            for game_id, title in self._titles.items()
        }
        self._context_path = Path(context_path)
        self._on_launch = on_launch
        self._on_launch_bezel = on_launch_bezel
        self._on_launch_checkpoint = on_launch_checkpoint
        self._checkpoints = checkpoints
        self._recover_checkpoint = recover_checkpoint
        self._restore_native_save = restore_native_save
        self._backup_lock = threading.Lock()
        self._backup_results: dict[str, tuple[tuple[str, str, str], int, dict[str, Any]]] = {}
        self._checkpoint_game_ids = frozenset(checkpoint_game_ids)
        self._accessibility = dict(accessibility or {})
        self._return_context = dict(return_context or {}) or None
        self._recovery = recovery_context(self._return_context)
        if self._recovery is not None:
            self._pending_game = self._recovery["gameId"]
        self._catalog_summary = dict(catalog_summary or {})
        self.token = secrets.token_urlsafe(32)
        self._focus = resolve_home_focus(self._sections)

    def model(self) -> dict[str, Any]:
        journey = self.journey_current()
        with self._catalog_lock:
            return self._model_locked(journey)

    def _model_locked(self, journey: dict[str, Any]) -> dict[str, Any]:
        return_focus, return_diagnostics = (
            restore_context(self._return_context, self._focus)
            if self._return_context is not None
            else (self._focus.initial, ())
        )
        return {
            "launchCorrelation": {"clientRequestId": True},
            "minecraftAvailable": self.minecraft is not None,
            "robloxFavoritesAvailable": self.roblox is not None,
            "titleMode": self._title_mode,
            "accessibility": {
                "highContrast": bool(self._accessibility.get("highContrast", False)),
                "visualScale": float(self._accessibility.get("visualScale", 1.0)),
                "reducedMotion": bool(self._accessibility.get("reducedMotion", False)),
            },
            "focusMap": self._focus.to_qml_object(),
            # Keep persisted identity separate from its current visual target.
            # A removed card may resolve to a neighbour without rewriting v2.
            "returnContext": self._return_context,
            "returnFocus": return_focus,
            "returnDiagnostics": [entry.to_dict() for entry in return_diagnostics],
            "launchRecovery": self._recovery,
            "catalogSummary": self._catalog_summary,
            "journey": journey,
            "sections": [
                {
                    "id": section.id,
                    "title": section.title,
                    "items": [
                        {
                            **self._metadata.get(item, {}),
                            "id": item,
                            "checkpointBrowser": self._checkpoints is not None
                            and item in self._checkpoint_game_ids,
                            "groupPlay": self._group_play is not None
                            and item in self._group_game_ids,
                            "title": self._display_title(item),
                            "titleVariants": list(self._variants_for(item)),
                            "coverUrl": self._covers.get(item)
                            or self._metadata.get(item, {}).get("coverUrl", ""),
                        }
                        for item in section.items
                    ],
                }
                for section in self._sections
            ],
        }

    def journey_current(self) -> dict[str, Any]:
        """Return the active saved journey or a visible safe fallback diagnostic."""
        if self._journey_runtime is not None:
            return self._decorate_journey_view(self._journey_runtime.current())
        return {
            "active": False,
            "journeyId": None,
            "diagnosticCode": str(self._journey_diagnostic.get("code", "JOURNEY-NOT-ACTIVE")),
            "diagnosticMessage": str(
                self._journey_diagnostic.get(
                    "message", "Nenhuma Jornada foi ativada; a Home AURA continua disponível."
                )
            ),
            "recoveryAction": str(
                self._journey_diagnostic.get("recoveryAction", "activate-in-studio")
            ),
        }

    def journey_launch_stages(self) -> dict[str, Any]:
        runtime = self._journey_runtime
        if runtime is None:
            return {}
        declared = {
            assignment["stageId"]
            for assignment in runtime.document.data["sessionStages"]
            if assignment.get("appearance", {}).get("mode")
            in {"authored-scene", "imported-scene", "custom"}
        }
        return {
            stage: runtime.stage_appearance(stage)
            for stage in ("entryFade", "loading", "exitFade")
            if stage in declared
        }

    def journey_event(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Run a typed event against the active navigator and session adapters."""
        required = {"requestId", "event", "menuId", "generation"}
        optional = {
            "recordId",
            "connectionId",
            "scrollPosition",
            "focusId",
            "fieldId",
            "clear",
            "unknown",
            "value",
            "slot",
            "confirmed",
            "saveBeforeExit",
            "outcome",
            "operationToken",
        }
        request_id = payload.get("requestId")
        if (
            not required <= set(payload)
            or not set(payload) <= required | optional
            or not isinstance(request_id, str)
            or not 1 <= len(request_id) <= 128
            or any(character in request_id for character in "\x00\r\n")
        ):
            return {
                "requestId": request_id if isinstance(request_id, str) else None,
                "state": "rejected",
                "diagnosticCode": "JOURNEY-REQUEST-INVALID",
                "diagnosticMessage": "O pedido da Jornada contém campos inválidos.",
                "recoveryAction": "review-request",
            }
        slot = payload.get("slot")
        if "saveBeforeExit" in payload and (
            payload.get("event") != "exit" or type(payload["saveBeforeExit"]) is not bool
        ):
            return {
                "requestId": request_id,
                "state": "rejected",
                "diagnosticCode": "JOURNEY-EXIT-REQUEST-INVALID",
                "diagnosticMessage": "A opção de salvar só é aceita ao encerrar a sessão.",
                "recoveryAction": "review-request",
            }
        if "slot" in payload and (
            isinstance(slot, bool) or not isinstance(slot, int) or not 0 <= slot <= 999
        ):
            return {
                "requestId": request_id,
                "state": "rejected",
                "diagnosticCode": "JOURNEY-SAVE-SLOT-INVALID",
                "diagnosticMessage": "O slot de save-state deve estar entre 0 e 999.",
                "recoveryAction": "choose-valid-slot",
            }
        try:
            fingerprint = json.dumps(
                dict(payload),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
        except (TypeError, ValueError):
            return {
                "requestId": request_id,
                "state": "rejected",
                "diagnosticCode": "JOURNEY-REQUEST-INVALID",
                "diagnosticMessage": "O pedido da Jornada não contém valores JSON válidos.",
                "recoveryAction": "review-request",
            }
        with self._session_lock:
            cached = self._journey_request_results.get(request_id)
            if cached is not None:
                prior_fingerprint, prior_result = cached
                if prior_fingerprint != fingerprint:
                    return {
                        "requestId": request_id,
                        "state": "rejected",
                        "diagnosticCode": "JOURNEY-REQUEST-ID-REUSED",
                        "diagnosticMessage": "Este requestId já foi usado para outro evento.",
                        "recoveryAction": "create-request-id",
                    }
                return cast(
                    dict[str, Any], json.loads(json.dumps(prior_result, ensure_ascii=False))
                )
            runtime = self._journey_runtime
            if runtime is None:
                result = self.journey_current()
                result.update(
                    requestId=request_id,
                    state="inactive",
                    diagnosticCode="JOURNEY-NOT-ACTIVE",
                    recoveryAction="activate-in-studio",
                )
            else:
                result = runtime.handle(payload)
                operation = result.get("operationRequest")
                if isinstance(operation, dict):
                    action = operation.get("action")
                    game_id = operation.get("gameId")
                    if action == "launch" and isinstance(game_id, str):
                        focus_id = self._focus_id_for_game(game_id)
                        if focus_id is None:
                            result.update(
                                state="operation-unavailable",
                                diagnosticCode="JOURNEY-LAUNCH-FOCUS-UNAVAILABLE",
                                diagnosticMessage=(
                                    "O jogo não possui um alvo de retorno no catálogo atual."
                                ),
                                recoveryAction="refresh-library",
                            )
                        else:
                            operation["focusId"] = focus_id
                    elif action in {"pause", "resume"}:
                        result = self._dispatch_journey_session_action(
                            result,
                            operation,
                            request_id=request_id,
                        )
                    elif action == "open-saves":
                        result = self._resolve_journey_saves(result, operation)
                    elif action in {"save", "load", "exit"}:
                        result = self._dispatch_journey_session_action(
                            result,
                            operation,
                            request_id=request_id,
                        )
                    else:
                        result.update(
                            state="operation-unavailable",
                            diagnosticCode="JOURNEY-OPERATION-UNAVAILABLE",
                            diagnosticMessage=(
                                "O runtime desta sessão não publica esta operação. "
                                "A aparência personalizada não altera a capability."
                            ),
                            recoveryAction="choose-supported-path",
                        )
                    result["view"] = runtime.current()
                if isinstance(result.get("view"), Mapping):
                    result["view"] = self._decorate_journey_view(result["view"])
            self._journey_request_results[request_id] = (fingerprint, dict(result))
            if len(self._journey_request_results) > 128:
                self._journey_request_results.pop(next(iter(self._journey_request_results)))
            return result

    def _decorate_journey_view(self, view: Mapping[str, Any]) -> dict[str, Any]:
        """Attach only the selected game's published session capabilities."""
        result = dict(view)
        items = result.get("items", [])
        selected_id = result.get("selectedItemId")
        selected = (
            next(
                (
                    item
                    for item in items
                    if isinstance(item, Mapping) and item.get("id") == selected_id
                ),
                None,
            )
            if isinstance(items, list)
            else None
        )
        game_id = selected.get("gameId") if isinstance(selected, Mapping) else None
        if not (isinstance(game_id, str) and game_id):
            # D-22: a sessão acompanhada por esta ponte é a sessão observada do
            # usuário mesmo quando a vista não tem seleção (ex.: retorno ao
            # Launcher sem foco em jogo). O rodapé usa a sessão observada, não
            # a seleção; sem sessão acompanhada o motivo histórico permanece.
            game_id = self._pending_game
        declared = {
            str(item.get("event"))
            for item in result.get("availableEvents", [])
            if isinstance(item, Mapping) and isinstance(item.get("event"), str)
        }
        capabilities: dict[str, dict[str, Any]] = {}
        unavailable = "Selecione um jogo com uma sessão observável."
        model: Mapping[str, Any] = {}
        session: Mapping[str, Any] = {}
        gallery: Mapping[str, Any] = {}
        if isinstance(game_id, str) and self._session_overlay is not None:
            candidate = self._session_overlay.read_model(game_id, visible=True)
            if isinstance(candidate, Mapping):
                model = candidate
                raw_session = model.get("session")
                raw_gallery = model.get("saveStates")
                session = raw_session if isinstance(raw_session, Mapping) else {}
                gallery = raw_gallery if isinstance(raw_gallery, Mapping) else {}
                unavailable = "Nenhuma sessão controlável publicou esta capability."
        state = str(session.get("state", "unknown"))
        osd = model.get("osd", {})
        raw_capabilities = osd.get("capabilities", {}) if isinstance(osd, Mapping) else {}
        raw_capabilities = raw_capabilities if isinstance(raw_capabilities, Mapping) else {}

        def declared_capability(key: str) -> tuple[bool, str]:
            raw = raw_capabilities.get(key)
            if not isinstance(raw, Mapping) or raw.get("available") is not True:
                reason = raw.get("reason") if isinstance(raw, Mapping) else None
                return False, str(reason or unavailable)[:240]
            return True, ""

        for event in ("pause", "resume", "open-saves", "save", "load", "exit", "retry"):
            if event not in declared:
                continue
            if event == "pause":
                available, reason = declared_capability("pause")
                available = available and state == "running"
                if not available and not reason:
                    reason = "A sessão precisa estar confirmada em execução para pausar."
            elif event == "resume":
                available, reason = declared_capability("pause")
                available = available and state == "suspended"
                if not available and not reason:
                    reason = "A sessão precisa estar confirmada como pausada para retomar."
            elif event == "open-saves":
                available = any(
                    gallery.get(field) is True
                    for field in ("available", "saveAvailable", "loadAvailable")
                )
                reason = str(gallery.get("reason") or unavailable)[:240] if not available else ""
            elif event == "save":
                available, reason = declared_capability("saveState")
            elif event == "load":
                available, reason = declared_capability("loadState")
            elif event == "exit":
                available, reason = declared_capability("exit")
                available = available and state in {"running", "suspended", "closing"}
                if not available and not reason:
                    reason = "A sessão precisa estar ativa para pedir encerramento."
            else:
                available = False
                reason = "O adapter desta sessão ainda não publica esta operação."
            capabilities[event] = {"available": available, "reason": reason}
        result["sessionCapabilities"] = capabilities
        result["saveBeforeExitAvailable"] = (
            state == "running"
            and gallery.get("saveAvailable") is True
            and type(gallery.get("nextSlot")) is int
            and capabilities.get("exit", {}).get("available") is True
        )
        if session:
            result["session"] = {
                "gameId": str(session.get("gameId", "")),
                "sessionId": session.get("sessionId"),
                "state": state,
            }
        if gallery:
            result["saveStates"] = dict(gallery)
        return result

    def _focus_id_for_game(self, game_id: str) -> str | None:
        for section in self._sections:
            candidate = f"{section.id}:{game_id}"
            node = self._focus.nodes.get(candidate)
            if node is not None and node.action is None:
                return candidate
        return None

    def _dispatch_journey_session_action(
        self,
        result: dict[str, Any],
        operation: Mapping[str, Any],
        *,
        request_id: str,
    ) -> dict[str, Any]:
        game_id = operation.get("gameId")
        action = operation.get("action")
        confirmed_exit = operation.get("confirmed") is True
        if not isinstance(game_id, str) or self._session_overlay is None:
            return {
                **result,
                "state": "operation-unavailable",
                "diagnosticCode": "JOURNEY-SESSION-CAPABILITY-UNKNOWN",
                "diagnosticMessage": "Nenhuma sessão controlável publicou esta capability.",
                "recoveryAction": "keep-session-safe",
            }
        observed = self.session(game_id)
        session_id = observed.get("sessionId")
        state = observed.get("state")
        if action in {"pause", "save", "load"}:
            expected_current = "running" if action == "pause" else state
        elif action == "exit":
            expected_current = "running, suspended ou closing"
        else:
            expected_current = "suspended"
        valid_current = (
            state == expected_current
            if action in {"pause", "resume"}
            else state in {"running", "suspended", "closing"}
            if action == "exit"
            else state in {"running", "suspended"}
        )
        if not isinstance(session_id, str) or not valid_current:
            return {
                **result,
                "state": "operation-unavailable",
                "diagnosticCode": "JOURNEY-SESSION-CAPABILITY-UNAVAILABLE",
                "diagnosticMessage": (
                    f"A operação {action} exige uma sessão confirmada em {expected_current}; "
                    f"estado observado: {state or 'unknown'}."
                ),
                "recoveryAction": "refresh-session",
                "operationResult": {
                    "requestId": request_id,
                    "gameId": game_id,
                    "sessionId": session_id,
                    "state": state or "unknown",
                    "confirmed": False,
                },
            }
        if action == "exit" and not confirmed_exit:
            return {
                **result,
                "state": "confirmation-required",
                "diagnosticCode": "JOURNEY-EXIT-CONFIRMATION-REQUIRED",
                "diagnosticMessage": (
                    "Confirme que o jogo não tem progresso pendente antes de sair."
                ),
                "recoveryAction": "confirm-exit",
            }
        read_model = self._session_overlay.read_model(game_id, visible=True)
        capability_id = {
            "pause": "pause",
            "resume": "pause",
            "save": "saveState",
            "load": "loadState",
            "exit": "exit",
        }.get(str(action), "")
        capability = read_model.get("osd", {}).get("capabilities", {}).get(capability_id, {})
        if not isinstance(capability, Mapping) or capability.get("available") is not True:
            return {
                **result,
                "state": "operation-unavailable",
                "diagnosticCode": "JOURNEY-SESSION-CAPABILITY-UNAVAILABLE",
                "diagnosticMessage": str(
                    capability.get("reason")
                    if isinstance(capability, Mapping)
                    else "capability unknown"
                ),
                "recoveryAction": "choose-supported-path",
            }
        adapter_action = (
            "pause"
            if action in {"pause", "resume"}
            else "saveAndExit"
            if action == "exit" and operation.get("saveBeforeExit") is True
            else {
                "save": "saveState",
                "load": "loadState",
                "exit": "exit",
            }.get(str(action), "")
        )
        slot = operation.get("slot")
        if action in {"save", "load"} and (
            isinstance(slot, bool) or not isinstance(slot, int) or not 0 <= slot <= 999
        ):
            return {
                **result,
                "state": "operation-unavailable",
                "diagnosticCode": "JOURNEY-SAVE-SLOT-INVALID",
                "diagnosticMessage": "Escolha um slot de save-state entre 0 e 999.",
                "recoveryAction": "choose-valid-slot",
            }
        dispatched = self.session_action(
            game_id,
            session_id,
            adapter_action,
            request_id=request_id,
            slot=slot if isinstance(slot, int) else None,
            confirmed=action == "exit" and confirmed_exit,
        )
        expected_result = (
            "suspended" if action == "pause" else "running" if action == "resume" else state
        )
        expected_operation = {
            "pause": "pause",
            "resume": "resume",
            "save": "saveState",
            "load": "loadState",
            "exit": "exit",
        }.get(str(action))
        if action == "exit":
            pending = (
                dispatched.get("accepted") is True
                and dispatched.get("gameId") == game_id
                and dispatched.get("sessionId") == session_id
                and dispatched.get("operation") == "exit"
                and dispatched.get("state") == "closing"
                and dispatched.get("requestId") == request_id
                and dispatched.get("confirmed") is False
            )
            confirmed = (
                dispatched.get("accepted") is True
                and dispatched.get("gameId") == game_id
                and dispatched.get("sessionId") == session_id
                and dispatched.get("operation") == "exit"
                and dispatched.get("state") == "closed"
                and dispatched.get("confirmed") is True
                and dispatched.get("requestId") == request_id
            )
            return {
                **result,
                "state": "operation-confirmed"
                if confirmed
                else "operation-pending"
                if pending
                else "operation-failed",
                "operationResult": {
                    **dispatched,
                    "confirmed": confirmed,
                    "expectedState": "closed",
                },
                "diagnosticCode": ""
                if confirmed
                else "JOURNEY-SESSION-EXIT-PENDING"
                if pending
                else str(dispatched.get("diagnostic") or "JOURNEY-SESSION-OPERATION-FAILED"),
                "diagnosticMessage": ""
                if confirmed
                else str(dispatched.get("detail") or "Aguarde a confirmação da sessão."),
                "recoveryAction": "refresh-session" if not confirmed else "",
            }
        matches_request = (
            dispatched.get("accepted") is True
            and dispatched.get("gameId") == game_id
            and dispatched.get("sessionId") == session_id
            and dispatched.get("state") == expected_result
            and dispatched.get("operation") == expected_operation
            and (action not in {"save", "load"} or dispatched.get("slot") == slot)
            and dispatched.get("requestId") == request_id
        )
        if matches_request and action == "load" and dispatched.get("confirmed") is not True:
            return {
                **result,
                "state": "operation-pending",
                "operationResult": {
                    **dispatched,
                    "confirmed": False,
                    "expectedState": expected_result,
                },
                "diagnosticCode": "JOURNEY-SESSION-LOAD-PENDING",
                "diagnosticMessage": dispatched["detail"],
                "recoveryAction": "refresh-session",
            }
        confirmed = matches_request and dispatched.get("confirmed") is True
        return {
            **result,
            "state": "operation-confirmed" if confirmed else "operation-failed",
            "operationResult": {
                **dispatched,
                "confirmed": confirmed,
                "expectedState": expected_result,
            },
            "diagnosticCode": ""
            if confirmed
            else str(dispatched.get("diagnostic") or "JOURNEY-SESSION-OPERATION-FAILED"),
            "diagnosticMessage": ""
            if confirmed
            else str(dispatched.get("detail") or "A operação não foi confirmada pelo adapter."),
            "recoveryAction": "refresh-session" if not confirmed else "",
        }

    def _resolve_journey_saves(
        self,
        result: dict[str, Any],
        operation: Mapping[str, Any],
    ) -> dict[str, Any]:
        game_id = operation.get("gameId")
        if not isinstance(game_id, str) or self._session_overlay is None:
            return {
                **result,
                "state": "operation-unavailable",
                "diagnosticCode": "JOURNEY-SAVES-CAPABILITY-UNKNOWN",
                "diagnosticMessage": "O adapter de sessão não publica a galeria de saves.",
                "recoveryAction": "choose-supported-path",
            }
        model = self._session_overlay.read_model(game_id, visible=True)
        session = model.get("session", {})
        gallery = self._save_journal.decorate(game_id, model.get("saveStates", {}))
        can_open = isinstance(gallery, Mapping) and any(
            gallery.get(field) is True for field in ("available", "saveAvailable", "loadAvailable")
        )
        return {
            **result,
            "state": "operation-confirmed" if can_open else "operation-unavailable",
            "saveStates": gallery,
            "saveGameId": game_id,
            "saveAppearance": self._journey_runtime.stage_appearance("saves")
            if self._journey_runtime is not None
            else {},
            "sessionId": session.get("sessionId"),
            "diagnosticCode": "" if can_open else "JOURNEY-SAVES-CAPABILITY-UNAVAILABLE",
            "diagnosticMessage": ""
            if can_open
            else str(gallery.get("reason") or "A galeria não está disponível."),
            "recoveryAction": "refresh-session" if not can_open else "",
        }

    def search(self, query: str | Mapping[str, Any]) -> dict[str, Any]:
        """Busca catálogo e mídia pelo contrato canônico do domínio.

        A ponte continua sendo a dona do mapa id->título, mas não replica as
        regras de normalização. ``query`` aceita a string legada do QML ou o
        envelope com filtros independentes da rota HTTP.
        """
        search_query = (
            CatalogSearchQuery.from_mapping(query)
            if isinstance(query, Mapping)
            else CatalogSearchQuery(text=query)
        )
        raw_query = query.get("query", query.get("q", "")) if isinstance(query, Mapping) else query
        records = tuple(self._search_record(game_id) for game_id in self._titles)
        matches = (
            ()
            if not search_query.text and search_query.is_global
            else search_records(records, search_query)
        )
        projected = [self._search_result(record) for record in matches]
        projected.sort(key=lambda row: str(row["title"]).casefold())
        return {"query": str(raw_query), "games": projected}

    def _search_record(self, game_id: str) -> dict[str, Any]:
        """Join catalog identity and published media for one search record."""
        record = dict(self._catalog_records.get(game_id, {}))
        record["id"] = game_id
        record.setdefault("title", self._titles.get(game_id, game_id))
        record.setdefault("titleVariants", list(self._variants_for(game_id)))
        if not record.get("platformId") and not record.get("platform"):
            record["platform"] = record.get("systemId") or record.get("system") or ""
        if not record.get("systemId") and not record.get("system"):
            record["system"] = record.get("platformId") or record.get("platform") or ""

        media = record.get("media")
        roles = dict(media) if isinstance(media, Mapping) else {}
        metadata = self._metadata.get(game_id, {})
        for role, key in (
            ("cover", "coverUrl"),
            ("fanart", "fanartUrl"),
            ("screenshot", "screenshotUrls"),
            ("marquee", "marqueeUrl"),
            ("video", "videoUrl"),
            ("icon", "iconUrl"),
        ):
            if (
                metadata.get(key)
                or record.get(key)
                or (self._covers.get(game_id) and role == "cover")
            ):
                roles.setdefault(role, True)
        record["media"] = roles
        return record

    def _search_result(self, record: Mapping[str, Any]) -> dict[str, Any]:
        game_id = str(record.get("id", ""))
        variants = self._variants_for(game_id)
        row: dict[str, Any] = {
            "id": game_id,
            "title": self._display_title(game_id),
            "titleVariants": list(variants),
            "coverUrl": self._covers.get(game_id, "")
            or self._metadata.get(game_id, {}).get("coverUrl", "")
            or record.get("coverUrl", ""),
        }
        for key in (
            "fanartUrl",
            "logoUrl",
            "iconUrl",
            "marqueeUrl",
            "videoUrl",
            "screenshotUrls",
            "releaseDate",
            "genres",
            "platform",
            "platformId",
            "platformLabel",
            "system",
            "systemId",
        ):
            value = self._metadata.get(game_id, {}).get(key, record.get(key))
            if value not in (None, "", [], {}):
                row[key] = value
        return row

    def cinema(self, focus_id: str, *, width: float, height: float) -> dict[str, Any]:
        """Resolve only the focused collection; no navigation decision is made here."""
        bounds = LayoutBounds(width, height)
        if self._journey_runtime is not None:
            view = self._journey_runtime.current()
            if view.get("active") is True:
                return self._journey_cinema(
                    view, focus_id, bounds=bounds, width=width, height=height
                )
        node = self._focus.nodes.get(focus_id)
        if node is None:
            raise ValueError("unknown focus")
        section = next((row for row in self._sections if row.id == node.section), None)
        if section is None:
            return {"layouts": {}, "sourceIndices": [], "selected": 0, "focusId": focus_id}
        items = [
            {
                **self._metadata.get(game, {}),
                "id": game,
                "title": self._titles.get(game, game),
                "coverUrl": self._covers.get(game)
                or self._metadata.get(game, {}).get("coverUrl", ""),
            }
            for game in section.items
        ]
        cover_height = min(height * 0.72, 640)
        recipe = LayoutRecipe.from_dict(
            "covers",
            {
                "source": "cinema.items",
                "kind": "coverFlow",
                "item": {"width": max(1, cover_height * 2 / 3), "height": max(1, cover_height)},
                "template": {
                    "kind": "image",
                    "id": "cover",
                    "properties": {"source": {"binding": "item.coverUrl", "fallback": ""}},
                },
                "offset": {
                    "scaleStep": 0.18,
                    "opacityStep": 0.2,
                    "minScale": 0.5,
                    "minOpacity": 0.35,
                    "rotationStep": 0,
                    "overlap": 0.65,
                },
                "highlight": {"scale": 1, "opacity": 1, "outlineWidth": 3},
            },
        )
        result = resolve_cinema_covers(recipe, items, node.column, bounds=bounds)
        result.update(
            focusId=focus_id,
            collection=section.title,
            performanceTier="balanced",
            connectionState="connected",
            viewport={"width": width, "height": height},
            items=[items[index] for index in result["sourceIndices"]],
        )
        return result

    def _journey_cinema(
        self,
        view: Mapping[str, Any],
        focus_id: str,
        *,
        bounds: LayoutBounds,
        width: float,
        height: float,
    ) -> dict[str, Any]:
        raw_rows = view.get("items")
        rows = raw_rows if isinstance(raw_rows, list) else []
        items: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            game_id = str(row.get("gameId") or "")
            metadata = dict(self._metadata.get(game_id, {})) if game_id else {}
            title = row.get("title") or row.get("name") or row.get("platformName") or row.get("id")
            items.append(
                {
                    **metadata,
                    **dict(row),
                    "id": game_id or str(row.get("id", "")),
                    "title": str(title or ""),
                    "coverUrl": row.get("coverUrl")
                    or self._covers.get(game_id, "")
                    or metadata.get("coverUrl", ""),
                    "journeyRecordId": str(row.get("id", "")),
                }
            )
        selected_id = str(view.get("selectedItemId") or "")
        focus_prefix = f"journey:{view.get('menuId', '')}:"
        if focus_id.startswith(focus_prefix):
            focused_record_id = focus_id[len(focus_prefix) :]
            if any(
                str(row.get("id", "")) == focused_record_id
                for row in rows
                if isinstance(row, Mapping)
            ):
                selected_id = focused_record_id
        selected = next(
            (index for index, row in enumerate(items) if row.get("journeyRecordId") == selected_id),
            0,
        )
        recipe, layout_state, layout_diagnostic = self._journey_cinema_recipe(view, height)
        raw_theme = view.get("theme")
        theme = raw_theme if isinstance(raw_theme, Mapping) else {}
        tokens = theme.get("resolved")
        performance = tokens.get("performance", {}) if isinstance(tokens, Mapping) else {}
        selection = theme.get("assetRecipeSelection")
        tier = selection.get("tier") if isinstance(selection, Mapping) else None
        if tier is None and isinstance(performance, Mapping):
            tier = performance.get("defaultTier")
        if not isinstance(tier, str) or tier not in {
            "cinematic",
            "balanced",
            "economy",
            "accessible",
        }:
            tier = "balanced"
        result = resolve_cinema_covers(recipe, items, selected, bounds=bounds, theme=theme)
        result["resourceResolutionState"] = "partial" if result["diagnostics"] else "resolved"
        if result["diagnostics"]:
            # Missing catalog artwork does not change which authored layout
            # was selected. Keep its resource loss explicit and independent.
            if any(
                diagnostic["code"] != "THEME-LAYOUT-MEDIA-007"
                for diagnostic in result["diagnostics"]
            ):
                layout_state = "partial"
            layout_diagnostic = "; ".join(
                str(diagnostic["reason"]) for diagnostic in result["diagnostics"]
            )
        source_indices = result["sourceIndices"]
        result.update(
            focusId=focus_id,
            collection=str(view.get("menuName") or "Jornada"),
            journeyId=str(view.get("journeyId") or ""),
            menuId=str(view.get("menuId") or ""),
            journeyGeneration=int(view.get("generation", 0)),
            resultState=str(view.get("resultState") or "unknown"),
            diagnosticCode=str(view.get("diagnosticCode") or ""),
            diagnosticMessage=str(view.get("diagnosticMessage") or ""),
            recoveryAction=str(view.get("recoveryAction") or ""),
            theme=view.get("theme"),
            layoutId=recipe.id,
            themeResolutionState=str(
                view.get("theme", {}).get("resolutionState", "fallback")
                if isinstance(view.get("theme"), Mapping)
                else "fallback"
            ),
            layoutResolutionState=layout_state,
            layoutDiagnostic=layout_diagnostic,
            performanceTier=tier,
            connectionState="connected",
            viewport={"width": width, "height": height},
            items=[items[index] for index in source_indices],
        )
        return result

    @staticmethod
    def _journey_cinema_recipe(
        view: Mapping[str, Any], height: float
    ) -> tuple[LayoutRecipe, str, str]:
        theme = view.get("theme")
        book = theme.get("sceneLayouts") if isinstance(theme, Mapping) else None
        raw_layouts = book.get("layouts") if isinstance(book, Mapping) else None
        if isinstance(raw_layouts, Mapping):
            for layout_id, raw in raw_layouts.items():
                if not isinstance(layout_id, str) or not isinstance(raw, Mapping):
                    continue
                if raw.get("kind") not in {"coverFlow", "wheel", "carousel", "stack"}:
                    continue
                try:
                    recipe = LayoutRecipe.from_dict(layout_id, raw)
                except ValueError:
                    continue
                return recipe, "theme", ""
        cover_height = min(height * 0.72, 640)
        fallback = LayoutRecipe.from_dict(
            "covers",
            {
                "source": "cinema.items",
                "kind": "coverFlow",
                "item": {"width": max(1, cover_height * 2 / 3), "height": max(1, cover_height)},
                "template": {
                    "kind": "image",
                    "id": "cover",
                    "properties": {"source": {"binding": "item.coverUrl", "fallback": ""}},
                },
                "offset": {
                    "scaleStep": 0.18,
                    "opacityStep": 0.2,
                    "minScale": 0.5,
                    "minOpacity": 0.35,
                    "rotationStep": 0,
                    "overlap": 0.65,
                },
                "highlight": {"scale": 1, "opacity": 1, "outlineWidth": 3},
            },
        )
        diagnostic = (
            "O tema da etapa não publica uma composição com seleção central compatível; "
            "o Cinema usa a composição AURA."
            if isinstance(book, Mapping)
            else "A etapa não declara layout; o Cinema usa a composição AURA."
        )
        return fallback, "aura-fallback", diagnostic

    def checkpoints(self, game_id: str) -> Mapping[str, Any]:
        if (
            game_id not in self._game_ids
            or game_id not in self._checkpoint_game_ids
            or self._checkpoints is None
        ):
            raise KeyError("checkpoints indisponíveis para este jogo")
        return self._checkpoints(game_id)

    def recover_checkpoint(self, payload: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        game, checkpoint, revision, request = (
            payload.get(key) for key in ("gameId", "checkpointId", "backupRevision", "requestId")
        )
        if (
            set(payload) != {"gameId", "checkpointId", "backupRevision", "requestId", "confirmed"}
            or payload.get("confirmed") is not True
            or not isinstance(game, str)
            or game not in self._game_ids
            or game not in self._checkpoint_game_ids
            or not _valid_checkpoint_id(checkpoint)
            or not _valid_checkpoint_id(revision)
            or not _valid_client_request_id(request)
            or self._recover_checkpoint is None
        ):
            return 400, {"error": "pedido de recuperação inválido"}
        identity = (game, cast(str, checkpoint), cast(str, revision))
        request_id = cast(str, request)
        with self._backup_lock:
            previous = self._backup_results.get(request_id)
            if previous is not None:
                return (
                    (previous[1], previous[2])
                    if previous[0] == identity
                    else (409, {"error": "pedido alterado"})
                )
            try:
                result = dict(self._recover_checkpoint(*identity))
                status = 200
            except (OSError, ValueError, RuntimeError, SteamZeroError):
                status, result = 409, {"error": "Confira a galeria antes de repetir a recuperação."}
            self._backup_results[request_id] = (identity, status, result)
            if len(self._backup_results) > 128:
                self._backup_results.pop(next(iter(self._backup_results)))
            return status, result

    def start_group(self, payload: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        """Open a group game; more players join with Start on their controllers."""
        game = payload.get("gameId")
        if set(payload) != {"gameId"} or not isinstance(game, str):
            return 400, {"error": "Pedido de jogo em grupo inválido."}
        if (
            self._group_play is None
            or game not in self._game_ids
            or game not in self._group_game_ids
        ):
            return 409, {"error": "Este jogo não pode ser jogado em grupo."}
        with self._session_lock:
            if self._pending_game is not None:
                return 409, {"error": "Feche o jogo em andamento antes de jogar em grupo."}
        try:
            return 200, dict(self._group_play(game))
        except SteamZeroError as exc:
            return 409, {"error": _public_reason(exc.detail or exc.code)}
        except (OSError, ValueError):
            return 503, {"error": "O jogo em grupo não pôde ser aberto."}

    def input_focus(self, payload: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        """Heartbeat of the Launcher window; answers with the controller in use."""
        if set(payload) != {"active"} or type(payload.get("active")) is not bool:
            return 400, {"error": "pedido de foco inválido"}
        navigator = self._gamepad_navigator
        if navigator is None:
            return 200, {"navigation": {"state": "unavailable", "reason": ""}, "controller": None}
        with self._session_lock:
            # A game owns the screen until its session is confirmed closed.
            blocked = self._pending_game is not None or (
                self._group_active is not None and self._group_active()
            )
        navigator.heartbeat(payload["active"], blocked=blocked)
        status = dict(navigator.status())
        board = self.controllers
        controller = board.describe(status.pop("lastControllerId", None)) if board else None
        status.pop("lastControllerName", None)
        return 200, {"navigation": status, "controller": controller}

    def restore_native_save(self, payload: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        """Restore one native save backup once per request identity."""
        game, key, backup, request = (
            payload.get(name) for name in ("gameId", "saveKey", "backupId", "requestId")
        )
        if (
            set(payload) != {"gameId", "saveKey", "backupId", "requestId", "confirmed"}
            or payload.get("confirmed") is not True
            or not isinstance(game, str)
            or game not in self._game_ids
            or game not in self._checkpoint_game_ids
            or not _valid_checkpoint_id(key)
            or not _valid_checkpoint_id(backup)
            or not _valid_client_request_id(request)
            or self._restore_native_save is None
        ):
            return 400, {"error": "pedido de restauração inválido"}
        identity = (game, cast(str, key), cast(str, backup))
        request_id = "native:" + cast(str, request)
        with self._backup_lock:
            previous = self._backup_results.get(request_id)
            if previous is not None:
                return (
                    (previous[1], previous[2])
                    if previous[0] == identity
                    else (409, {"error": "pedido alterado"})
                )
            try:
                result = dict(self._restore_native_save(*identity))
                status = 200
            except (OSError, ValueError, RuntimeError, SteamZeroError):
                status, result = 409, {"error": "Confira os saves do jogo antes de repetir."}
            self._backup_results[request_id] = (identity, status, result)
            if len(self._backup_results) > 128:
                self._backup_results.pop(next(iter(self._backup_results)))
            return status, result

    def launch(
        self,
        game_id: str,
        focus_id: str,
        *,
        client_request_id: str | None = None,
        checkpoint_id: str | None = None,
    ) -> LaunchAttempt | None:
        """Lança o jogo e devolve a tentativa com requestId correlacionado.

        ``None`` significa rota sem recibo (Steam): falha sem sessionId não é
        aceita para ela — não há como confirmar o que aconteceu.
        """
        # Connections are concurrent; validation, spawn and reservation form
        # one critical section so two clients cannot both launch the game.
        with self._session_lock:
            if checkpoint_id is not None and (
                not _valid_checkpoint_id(checkpoint_id)
                or game_id not in self._checkpoint_game_ids
                or self._on_launch_checkpoint is None
            ):
                raise ValueError("checkpoint indisponível ou inválido")
            if client_request_id is not None:
                if not _valid_client_request_id(client_request_id):
                    raise ValueError("invalid client request identity")
                previous = self._launch_request
                if previous is not None and previous.client_id == client_request_id:
                    if (previous.game_id, previous.focus_id, previous.checkpoint_id) != (
                        game_id,
                        focus_id,
                        checkpoint_id,
                    ):
                        raise ValueError("client request identity already used for another launch")
                    return previous.attempt
            attempt = self._launch_locked(game_id, focus_id, checkpoint_id)
            self._launch_request = (
                _LaunchRequest(client_request_id, game_id, focus_id, checkpoint_id, attempt)
                if client_request_id is not None
                else None
            )
            return attempt

    def readiness(self, game_id: str) -> dict[str, Any]:
        """Observe the existing preparation, without starting or consuming it."""
        if game_id not in self._game_ids:
            raise KeyError(game_id)

        def activity() -> dict[str, Any] | None:
            running = self._preparing.get(game_id)
            if running is not None and running.is_alive():
                return {
                    "gameId": game_id,
                    "state": "preparing",
                    "playable": False,
                    "preparing": True,
                    "canPrepare": False,
                    "code": "LAUNCHER-PREPARING-001",
                    "reason": "Preparando o jogo (extraindo o arquivo).",
                }
            failure = self._prepare_failures.get(game_id)
            if failure is not None:
                return {
                    "gameId": game_id,
                    "state": "failed",
                    "playable": False,
                    "preparing": False,
                    "canPrepare": self._prepare is not None,
                    "code": "LAUNCHER-PREPARE-FAILED-001",
                    "reason": failure,
                }
            return None

        with self._session_lock:
            current = activity()
        if current is not None:
            return current
        try:
            verdict = self._readiness_observer(game_id) if self._readiness_observer else None
        except Exception:
            # A failed observation is not evidence that the game is ready.
            verdict = None
        with self._session_lock:
            current = activity()
        if current is not None:
            return current
        playable = verdict.get("playable") if isinstance(verdict, Mapping) else None
        if not isinstance(verdict, Mapping) or not isinstance(playable, bool):
            return {
                "gameId": game_id,
                "state": "unknown",
                "playable": None,
                "preparing": False,
                "canPrepare": False,
                "code": "LAUNCHER-READINESS-UNAVAILABLE-001",
                "reason": (
                    "Prontidão não verificada. Tente verificar novamente ou consulte a Central."
                ),
            }
        reason = verdict.get("reason")
        code = verdict.get("code")
        public_code = (
            code
            if isinstance(code, str)
            and 1 <= len(code) <= 96
            and code.isascii()
            and all(character.isalnum() or character in "-_" for character in code)
            else "LAUNCHER-NOT-READY-001"
        )
        return {
            "gameId": game_id,
            "state": "ready" if playable else "blocked",
            "playable": playable,
            "preparing": False,
            "canPrepare": not playable
            and verdict.get("canPrepare") is True
            and self._prepare is not None,
            "code": "" if playable else public_code,
            "reason": _public_reason(reason) if isinstance(reason, str) else "",
            "steps": _public_steps(verdict.get("steps")),
            "resolveInCentral": not playable and self._open_central is not None,
        }

    def prepare_game(self, game_id: str) -> dict[str, Any]:
        """Use the existing preparation worker; this operation never launches."""
        with self._session_lock:
            if game_id not in self._game_ids:
                raise KeyError(game_id)
            running = self._preparing.get(game_id)
            if running is not None and running.is_alive():
                return self.readiness(game_id)
            # An explicit retry observes current requirements again. A past
            # failure cannot authorize another extraction after an external
            # repair or after this operation became inapplicable.
            self._prepare_failures.pop(game_id, None)
            current = self.readiness(game_id)
            if current["canPrepare"] is not True:
                return current
            with suppress(LaunchBlocked):
                self._auto_prepare(game_id, {"canPrepare": True})
            return self.readiness(game_id)

    def _auto_prepare(self, game_id: str, verdict: Mapping[str, Any]) -> None:
        """Inicia, em segundo plano, o que o jogo precisa para abrir.

        Extrair um archive leva minutos, mais que o prazo de uma requisição da
        UI. Então o primeiro "Jogar" dispara a preparação e responde na hora com
        o que está acontecendo; o seguinte já encontra o jogo pronto. Nada é
        iniciado enquanto isso.
        """
        if self._prepare is None or verdict.get("canPrepare") is not True:
            return
        running = self._preparing.get(game_id)
        if running is not None and running.is_alive():
            raise LaunchBlocked(
                "LAUNCHER-PREPARING-001",
                "Preparando o jogo (extraindo o arquivo). Tente Jogar de novo em instantes.",
            )
        failure = self._prepare_failures.pop(game_id, None)
        if failure is not None:
            raise LaunchBlocked("LAUNCHER-PREPARE-FAILED-001", failure)
        prepare = self._prepare

        def work() -> None:
            try:
                result = prepare(game_id)
                if result.get("prepared") is not True:
                    with self._session_lock:
                        self._prepare_failures[game_id] = _public_reason(
                            str(result.get("reason") or "a preparação não foi concluída")
                        )
            except Exception as exc:  # qualquer falha vira motivo ao usuário
                with self._session_lock:
                    self._prepare_failures[game_id] = _public_reason(
                        str(getattr(exc, "detail", "") or "a preparação falhou")
                    )

        thread = threading.Thread(target=work, name=f"prepare-{game_id}", daemon=True)
        self._preparing[game_id] = thread
        thread.start()
        raise LaunchBlocked(
            "LAUNCHER-PREPARING-001",
            "Preparando o jogo (extraindo o arquivo). Tente Jogar de novo em instantes.",
        )

    def _launch_locked(
        self, game_id: str, focus_id: str, checkpoint_id: str | None = None
    ) -> LaunchAttempt | None:
        if self._pending_game is not None:
            self.session(self._pending_game)
            if self._pending_game is not None:
                raise ValueError("a launch is still active or unconfirmed")
        node = self._focus.nodes.get(focus_id)
        if node is None or node.action is not None:
            raise ValueError("launch requires a current game focus")
        section = next((row for row in self._sections if row.id == node.section), None)
        if (
            section is None
            or not 0 <= node.column < len(section.items)
            or section.items[node.column] != game_id
        ):
            raise ValueError("launch game does not match its return focus")
        if self._readiness is not None:
            verdict = self._readiness(game_id)
            if verdict.get("playable") is False:
                self._auto_prepare(game_id, verdict)
                raise LaunchBlocked(
                    str(verdict.get("code") or "E-CONTENT-UNSUPPORTED"),
                    _public_reason(str(verdict.get("reason") or "")),
                    can_prepare=verdict.get("canPrepare") is True,
                )
        previous_session_id = None
        if self._session_observer is not None:
            previous = self._session_observer(game_id)
            if previous.get("state") in {
                "launching",
                "running",
                "suspending",
                "suspended",
                "resuming",
                "closing",
            }:
                raise ValueError("the game already has an active canonical session")
            previous_session_id = previous.get("sessionId")
        bezel_resource = "aura-default"
        if self._journey_runtime is not None:
            selection = self._journey_runtime.stage_bezel("bezel")
            bezel_resource = str(selection.get("resourceId") or "aura-default")
        if self._recovery is not None:
            recovered = self._recovery
            prior = self._session_locked(recovered["gameId"])
            refusal = prior.get("attempt", {}).get("state") == "notStarted"
            terminal = prior.get("sessionId") == recovered["sessionId"] and _retained_terminal(
                prior
            )
            if not refusal and not terminal:
                raise ValueError("recovery has no proven retryable terminal state")
            if read_recovery_context(self._context_path) != recovered and (
                self._context_path.exists() or self._context_path.is_symlink()
            ):
                raise ValueError("recovery context changed; refusing to replace it")
            if not forget_context(self._context_path, recovered["requestId"]) and (
                self._context_path.exists() or self._context_path.is_symlink()
            ):
                raise ValueError("recovery context changed; refusing to replace it")
            self._attempts.pop(recovered["gameId"], None)
            self._recovery = None
        if self._session_observer is not None:
            self._previous_sessions[game_id] = previous_session_id
        if checkpoint_id is not None and self._on_launch_checkpoint is not None:
            attempt = self._on_launch_checkpoint(game_id, focus_id, checkpoint_id)
        else:
            attempt = (
                self._on_launch_bezel(game_id, focus_id, bezel_resource)
                if self._on_launch_bezel is not None
                else self._on_launch(game_id, focus_id)
            )
        if attempt is not None:
            # Uma tentativa substitui a anterior do mesmo jogo; respostas da
            # antiga deixam de ser consultáveis pelo caminho da ponte.
            self._attempts[game_id] = attempt
        if self._session_observer is not None:
            self._pending_game = game_id
        self._last_recovery = None
        return attempt

    def session(
        self,
        game_id: str,
        *,
        include_overlay: bool = False,
        journey_stage: str | None = None,
        client_request_id: str | None = None,
    ) -> dict[str, Any]:
        with self._session_lock:
            request = self._launch_request if client_request_id is not None else None
            if client_request_id is not None and (
                request is None
                or request.client_id != client_request_id
                or request.game_id != game_id
            ):
                return {"gameId": game_id, "state": "unknown", "sessionId": None}
            result = self._session_locked(
                game_id, retained_attempt=request.attempt if request is not None else None
            )
            if request is not None:
                result = {**result, "clientRequestId": request.client_id}
            if self._session_menu_sequence:
                result = {**result, "sessionMenuRequest": self._session_menu_sequence}
            if include_overlay:
                result["overlay"] = self._overlay_locked(
                    game_id, result, journey_stage=journey_stage
                )
            return result

    def request_session_menu(self) -> bool:
        with self._session_lock:
            if self._pending_game is not None:
                session = self._session_locked(self._pending_game)
                if session.get("state") in {"running", "suspended"}:
                    self._session_menu_sequence += 1
                    return True
        return self.request_minecraft_menu()

    def request_minecraft_menu(
        self, expected_session_id: str | None = None, profile_id: str | None = None
    ) -> bool:
        session_id = self._observed_minecraft_session(profile_id)
        if session_id is None or (
            expected_session_id is not None and expected_session_id != session_id
        ):
            return False
        with self._session_lock:
            if self._minecraft_menu_session != session_id:
                self._minecraft_menu_sequence = 0
            self._minecraft_menu_sequence += 1
            self._minecraft_menu_session = session_id
            self._minecraft_menu_profile = profile_id
        return True

    def _observed_minecraft_session(self, profile_id: str | None = None) -> str | None:
        if self.minecraft is None:
            return None
        try:
            world = self.minecraft.local_view()
        except (OSError, SteamZeroError):
            return None
        identifier = world.get("sessionId")
        if profile_id is not None:
            players = world.get("players")
            if not isinstance(players, list) or not any(
                isinstance(row, dict) and row.get("profileId") == profile_id for row in players
            ):
                return None
        if (
            world.get("state") == "running"
            and isinstance(identifier, str)
            and ids.is_ulid(identifier)
        ):
            return identifier
        return None

    def minecraft_menu(self) -> dict[str, Any]:
        with self._session_lock:
            return {
                "sessionId": self._minecraft_menu_session,
                "sequence": self._minecraft_menu_sequence,
                **(
                    {"profileId": self._minecraft_menu_profile}
                    if self._minecraft_menu_profile
                    else {}
                ),
            }

    def set_menu_renderer(self, process: Popen[bytes] | None) -> None:
        with self._session_lock:
            self._menu_renderer = process

    def focus_minecraft_menu(self, payload: Mapping[str, Any]) -> tuple[int, dict[str, bool]]:
        sequence, session_id = payload.get("sequence"), payload.get("sessionId")
        if (
            set(payload) != {"sessionId", "sequence"}
            or type(sequence) is not int
            or not isinstance(session_id, str)
            or not ids.is_ulid(session_id)
        ):
            return 400, {"accepted": False}
        if self._observed_minecraft_session() != session_id:
            return 409, {"accepted": False}
        with self._session_lock:
            if (
                self._minecraft_menu_session != session_id
                or sequence != self._minecraft_menu_sequence
            ):
                return 409, {"accepted": False}
            renderer = self._menu_renderer
        return 200, {
            "accepted": renderer is not None and KWinTiling(enabled=True).focus_launcher(renderer)
        }

    def replace_catalog(
        self,
        *,
        sections: Sequence[HomeSection],
        titles: Mapping[str, str],
        covers: Mapping[str, str],
        metadata: Mapping[str, Mapping[str, Any]],
        records: Sequence[Mapping[str, Any]],
        variants: Mapping[str, Sequence[str]],
        summary: Mapping[str, Any],
        checkpoint_game_ids: Sequence[str] | None = None,
        group_game_ids: Sequence[str] | None = None,
    ) -> None:
        """Substitui o catálogo publicado depois de reler a biblioteca canônica."""
        with self._session_lock, self._catalog_lock:
            self._sections = tuple(sections)
            self._game_ids = frozenset(game for section in sections for game in section.items)
            if checkpoint_game_ids is not None:
                self._checkpoint_game_ids = frozenset(checkpoint_game_ids)
            if group_game_ids is not None:
                self._group_game_ids = frozenset(group_game_ids)
            self._titles = dict(titles)
            self._covers = dict(covers)
            self._metadata = {key: dict(value) for key, value in metadata.items()}
            self._catalog_records = {str(record["id"]): dict(record) for record in records}
            self._title_variants = {
                key: normalize_title_variants(variants.get(key, ())) or build_title_variants(title)
                for key, title in titles.items()
            }
            self._catalog_summary = dict(summary)
            self._focus = resolve_home_focus(self._sections)

    def refresh_library(self, payload: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        if payload:
            return 400, {"error": "Solicitação de biblioteca inválida."}
        if self._refresh_library is None:
            return 409, {"error": "A atualização da biblioteca está indisponível."}
        try:
            self._refresh_library()
        except (OSError, ValueError):
            return 503, {"error": "A biblioteca não pôde ser atualizada."}
        return 200, {
            "refreshed": True,
            "windowOpen": self._library_window_open is not None and self._library_window_open(),
        }

    def open_central(self, payload: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        """Open the Central on emulation, where launch requirements are solved."""
        if payload:
            return 400, {"error": "Solicitação inválida."}
        if self._open_central is None:
            return 409, {"error": "A Central está indisponível."}
        try:
            self._open_central()
        except OSError:
            return 503, {"error": "A Central não pôde ser aberta."}
        return 200, {"opened": True}

    def open_library(self, payload: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        if payload:
            return 400, {"error": "Solicitação de biblioteca inválida."}
        if self._open_library is None:
            return 409, {"error": "A Central da biblioteca está indisponível."}
        try:
            self._open_library()
        except OSError:
            return 503, {"error": "A Central da biblioteca não pôde ser aberta."}
        return 200, {"settingsOpened": True}

    def open_session_transmission(self, payload: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        game_id = payload.get("gameId")
        session_id = payload.get("sessionId")
        if (
            set(payload) != {"gameId", "sessionId"}
            or not isinstance(game_id, str)
            or not isinstance(session_id, str)
            or not ids.is_ulid(session_id)
        ):
            return 400, {"error": "Identidade da sessão inválida."}
        with self._session_lock:
            session = self._session_locked(game_id)
            if (
                self._open_transmission is None
                or session.get("sessionId") != session_id
                or session.get("state") not in {"running", "suspended"}
            ):
                return 409, {"error": "Transmissão indisponível nesta sessão."}
            try:
                self._open_transmission()
            except OSError:
                return 503, {"error": "A Central de transmissão não pôde ser aberta."}
        return 200, {"settingsOpened": True}

    def session_hd_pack(self, payload: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        game_id = payload.get("gameId")
        session_id = payload.get("sessionId")
        if (
            set(payload).difference({"gameId", "sessionId", "mode"})
            or not isinstance(game_id, str)
            or not 1 <= len(game_id) <= 128
            or not isinstance(session_id, str)
            or not ids.is_ulid(session_id)
        ):
            return 400, {"error": "Identidade da sessão inválida."}
        try:
            mode = MesenHdPack(payload["mode"]) if "mode" in payload else None
        except ValueError:
            return 400, {"error": "Modo de HD Pack desconhecido."}
        with self._session_lock:
            session = self._session_locked(game_id)
            if (
                self._hd_pack_profile is None
                or session.get("sessionId") != session_id
                or session.get("state") not in {"running", "suspended"}
                or session.get("hdPackNextLaunch") is not True
            ):
                return 409, {"error": "HD Pack indisponível nesta sessão."}
            try:
                return 200, dict(self._hd_pack_profile(game_id, session_id, mode))
            except RuntimeError as exc:
                return 409, {"error": str(exc)[:240]}

    def session_action(
        self,
        game_id: str,
        session_id: str,
        action_id: str,
        *,
        request_id: str | None = None,
        slot: int | None = None,
        checkpoint_id: str | None = None,
        disc_id: str | None = None,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """Dispatch one idempotent action and return its confirmed session state."""

        with self._session_lock:
            identity = request_id or ids.new_ulid()
            if not 1 <= len(identity) <= 128 or any(char in identity for char in "\x00\r\n"):
                return {
                    "accepted": False,
                    "requestId": identity,
                    "gameId": game_id,
                    "sessionId": session_id,
                    "operation": None,
                    "state": "unknown",
                    "diagnostic": "AURA-OSD-REQUEST-001",
                    "detail": "requestId inválido.",
                }
            request_body = {
                "gameId": game_id,
                "sessionId": session_id,
                "actionId": action_id,
                "slot": slot,
                "checkpointId": checkpoint_id,
                "discId": disc_id,
                "confirmed": confirmed,
            }
            fingerprint = json.dumps(
                request_body, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            )
            cached = self._session_action_results.get(identity)
            if cached is not None:
                prior_fingerprint, prior_result = cached
                if prior_fingerprint != fingerprint:
                    return {
                        "accepted": False,
                        "requestId": identity,
                        "gameId": game_id,
                        "sessionId": session_id,
                        "operation": None,
                        "state": "unknown",
                        "diagnostic": "AURA-OSD-REQUEST-ID-REUSED-006",
                        "detail": "Este requestId já foi usado para outra ação.",
                    }
                return cast(
                    dict[str, Any], json.loads(json.dumps(prior_result, ensure_ascii=False))
                )
            if self._session_overlay is None:
                result = {
                    "accepted": False,
                    "gameId": game_id,
                    "sessionId": session_id,
                    "operation": None,
                    "state": "unknown",
                    "diagnostic": "AURA-OSD-ADAPTER-UNAVAILABLE-005",
                    "detail": "O adapter de sessão ainda não está conectado ao runtime.",
                }
            elif action_id == "saveAndExit":
                if confirmed is not True:
                    result = {
                        "accepted": False,
                        "gameId": game_id,
                        "sessionId": session_id,
                        "operation": "exit",
                        "state": "unknown",
                        "detail": "Salvar e sair exige confirmação explícita.",
                    }
                else:
                    saved = self._checkpoint_action(
                        self._session_overlay, game_id, session_id, "newCheckpoint", None, None
                    )
                    if saved.get("accepted") is not True or saved.get("confirmed") is not True:
                        result = {
                            **saved,
                            "accepted": False,
                            "detail": saved.get("detail")
                            or "A gravação não foi confirmada. A sessão permanece aberta.",
                        }
                    else:
                        result = self._session_overlay.dispatch(
                            game_id, session_id, "exit", confirmed=True
                        ).to_dict()
                        result["recoverySlot"] = saved["slot"]
                        if result.get("accepted") is not True:
                            result["detail"] = f"Progresso salvo no slot {saved['slot']}. " + str(
                                result.get("detail") or "O encerramento não foi confirmado."
                            )
            elif action_id in {"newCheckpoint", "resumeCheckpoint", "loadState"}:
                result = self._checkpoint_action(
                    self._session_overlay, game_id, session_id, action_id, slot, checkpoint_id
                )
            else:
                result = self._session_overlay.dispatch(
                    game_id,
                    session_id,
                    action_id,
                    slot=slot,
                    disc_id=disc_id,
                    confirmed=confirmed,
                ).to_dict()
            result["requestId"] = identity
            self._session_action_results[identity] = (fingerprint, dict(result))
            if len(self._session_action_results) > 128:
                self._session_action_results.pop(next(iter(self._session_action_results)))
            return result

    def _checkpoint_action(
        self,
        overlay: SessionOverlayAdapter,
        game_id: str,
        session_id: str,
        action_id: str,
        slot: int | None,
        checkpoint_id: str | None,
    ) -> dict[str, Any]:
        model = overlay.read_model(game_id, visible=True)
        session = model["session"]
        gallery = model["saveStates"]
        if action_id == "loadState" and not gallery.get("checkpoints"):
            return overlay.dispatch(
                game_id, session_id, "loadState", slot=slot, expected_gallery=gallery
            ).to_dict()
        next_slot = gallery.get("nextSlot")
        refusal = {
            "accepted": False,
            "gameId": game_id,
            "sessionId": session_id,
            "state": session.get("state", "unknown"),
            "operation": None,
            "diagnostic": "AURA-CHECKPOINT-UNAVAILABLE",
        }
        if session.get("sessionId") != session_id:
            return {**refusal, "detail": "A sessão mudou. Abra novamente os checkpoints."}
        if session.get("state") != "running":
            return {**refusal, "detail": "Retome a sessão para usar o canal de checkpoints."}
        if type(next_slot) is not int:
            return {**refusal, "detail": "Não há um slot livre para preservar um novo checkpoint."}

        def selected_version(snapshot: Mapping[str, Any]) -> str | None:
            if snapshot.get("loadAvailable") is not True or type(slot) is not int:
                return None
            versions = [
                row["checkpointId"]
                for row in self._save_journal.decorate(game_id, snapshot)["entries"]
                if row["slot"] == slot and row["available"] is True
            ]
            if len(versions) != 1 or not isinstance(versions[0], str):
                return None
            return versions[0]

        if action_id != "newCheckpoint":
            version = selected_version(gallery)
            if not version or (action_id == "resumeCheckpoint" and version != checkpoint_id):
                return {**refusal, "detail": "Este checkpoint não está mais disponível."}
        saved = overlay.dispatch(
            game_id, session_id, "saveState", slot=next_slot, expected_gallery=gallery
        ).to_dict()
        if not saved.get("accepted") or action_id == "newCheckpoint":
            return saved

        # A save can take several command polls. Re-read both versions before loading.
        refreshed = overlay.read_model(game_id, visible=True)
        current = refreshed["session"]
        states = refreshed["saveStates"]
        if (
            current.get("sessionId") != session_id
            or current.get("state") != "running"
            or saved.get("confirmed") is not True
            or not any(row["slot"] == next_slot and row["available"] for row in states["entries"])
        ):
            return {
                **refusal,
                "state": current.get("state", "unknown"),
                "detail": "Proteção não verificada. Confira os saves antes de retomar.",
            }
        if selected_version(states) != version:
            return {
                **refusal,
                "recoverySlot": next_slot,
                "detail": f"O checkpoint mudou. Proteção no slot {next_slot}. Reabra a galeria.",
            }
        restored = overlay.dispatch(
            game_id, session_id, "loadState", slot=slot, expected_gallery=states
        ).to_dict()
        restored["recoverySlot"] = next_slot
        if restored.get("accepted"):
            restored["confirmed"] = False
            restored["detail"] = (
                f"Carregamento solicitado. Progresso anterior salvo no slot {next_slot}."
            )
        return restored

    def annotate_checkpoint(self, payload: Mapping[str, Any]) -> tuple[int, dict[str, Any]]:
        game = payload.get("gameId")
        session = payload.get("sessionId")
        checkpoint = payload.get("checkpointId")
        values = payload.get("changes")
        if set(payload) != {"gameId", "sessionId", "checkpointId", "changes"} or not (
            isinstance(game, str)
            and game
            and len(game) <= 128
            and isinstance(session, str)
            and session
            and len(session) <= 128
            and isinstance(checkpoint, str)
            and len(checkpoint) == 64
            and isinstance(values, Mapping)
        ):
            return 400, {"error": "Pedido de anotação inválido."}
        with self._session_lock:
            if self._session_overlay is None:
                return 503, {"error": "Sessão indisponível."}
            model = self._session_overlay.read_model(game, visible=True)
            gallery = self._save_journal.decorate(game, model["saveStates"])
            selected = next(
                (
                    row
                    for row in gallery.get("entries", [])
                    if row.get("checkpointId") == checkpoint
                ),
                None,
            )
            if model["session"].get("sessionId") != session or selected is None:
                return 409, {"error": "O checkpoint mudou. Atualize a lista e tente novamente."}
            try:
                legacy = self._save_journal.legacy_identity(
                    game, selected["slot"], selected["timestamp"]
                )
                self._save_journal.update(game, checkpoint, values, legacy_identity=legacy)
            except (OSError, SteamZeroError):
                return 503, {
                    "error": "Não foi possível guardar a anotação. Atualize e tente novamente."
                }
            except ValueError as exc:
                return 400, {"error": str(exc)}
            return 200, self._save_journal.decorate(game, model["saveStates"])

    def _overlay_locked(
        self,
        game_id: str,
        session: Mapping[str, Any],
        *,
        journey_stage: str | None = None,
    ) -> dict[str, Any]:
        if self._session_overlay is None:
            result = {
                "sessionId": session.get("sessionId"),
                "gameId": game_id,
                "state": session.get("state", "unknown"),
                "visible": False,
                "focusedAction": "",
                "actions": [],
                "saveStates": {
                    "schemaVersion": 1,
                    "state": "unavailable",
                    "available": False,
                    "saveAvailable": False,
                    "loadAvailable": False,
                    "reason": "O adapter de sessão ainda não está conectado ao runtime.",
                    "entries": [],
                },
                "peripherals": {
                    "schemaVersion": 1,
                    "state": "unavailable",
                    "available": False,
                    "discs": [],
                    "activeDisc": None,
                    "bezels": [],
                    "fade": {
                        "phase": "idle",
                        "progress": 0.0,
                        "durationMs": 180,
                        "reducedMotion": False,
                    },
                    "reason": "O adapter de sessão ainda não está conectado ao runtime.",
                },
                "criticalError": None,
                "diagnostic": "AURA-OSD-ADAPTER-UNAVAILABLE-005",
            }
        else:
            model = self._session_overlay.read_model(game_id, visible=True)
            result = resolve_session_overlay(model).to_qml_object()
            result["saveStates"] = self._save_journal.decorate(game_id, model["saveStates"])
            result["sessionMenuCatalog"] = True
            result["transmissionSettingsAvailable"] = (
                self._open_transmission is not None
                and session.get("state") in {"running", "suspended"}
            )
            result["hdPackNextLaunch"] = (
                self._hd_pack_profile is not None
                and session.get("hdPackNextLaunch") is True
                and session.get("state") in {"running", "suspended"}
            )
        if self._journey_runtime is not None:
            state = str(session.get("state", "unknown"))
            selected_stage = journey_stage or {
                "suspended": "pause",
                "running": "osd",
                "launching": "loading",
                "suspending": "pause",
                "resuming": "osd",
                "closing": "exitFade",
                "failed": "error",
            }.get(state, "osd")
            result["journeyAppearance"] = self._journey_runtime.stage_appearance(selected_stage)
            result["journeyBezel"] = self._journey_runtime.stage_bezel("bezel")
        return result

    def recover_session(self, game_id: str, session_id: str) -> dict[str, Any]:
        """An explicit mutation; GET observation never reaps canonical state."""
        with self._session_lock:
            denied = {
                "accepted": False,
                "gameId": game_id,
                "sessionId": session_id,
                "state": "unknown",
                "diagnostic": "LAUNCHER-SESSION-RECOVERY-UNPROVEN-001",
            }
            previous = self._last_recovery
            if previous is not None and previous[:2] == (game_id, session_id):
                return dict(previous[2])
            if not ids.is_ulid(session_id) or self._recover_session is None:
                return denied
            attempt = self._attempts.get(game_id)
            request = self._launch_request
            if attempt is None and request is not None and request.game_id == game_id:
                attempt = request.attempt
            identity = (
                self._recovery.get("sessionId")
                if self._recovery and self._recovery["gameId"] == game_id
                else None
            )
            if identity is None and attempt is not None and attempt.state == "confirmed":
                identity = attempt.outcome().get("sessionId")
            if identity != session_id:
                return denied
            current = self._session_locked(game_id, retained_attempt=attempt)
            if current.get("sessionId") != session_id:
                return denied
            if current.get("state") in {"failed", "closed"}:
                return {**current, "accepted": True}
            if not current.get("recovery", {}).get("available"):
                return denied
            try:
                result = self._recover_session(game_id, session_id)
            except (SteamZeroError, OSError):
                return denied
            if result.get("gameId") != game_id or result.get("sessionId") != session_id:
                return denied
            accepted = result.get("status") in {"recovered", "clean"} and result.get("state") in {
                "failed",
                "closed",
            }
            public = {
                key: result[key]
                for key in ("gameId", "sessionId", "status", "state", "failureCode", "diagnostic")
                if key in result
            }
            public["accepted"] = accepted
            if accepted:
                self._last_recovery = (game_id, session_id, dict(public))
            return public

    def _session_locked(
        self, game_id: str, *, retained_attempt: LaunchAttempt | None = None
    ) -> dict[str, Any]:
        recovered = (
            self._recovery if self._recovery and self._recovery["gameId"] == game_id else None
        )
        if recovered is not None:
            result = (
                self._session_by_id(game_id, recovered["sessionId"])
                if self._session_by_id is not None
                else {}
            )
            if result.get("sessionId") != recovered["sessionId"] or result.get("gameId") != game_id:
                return {"gameId": game_id, "state": "awaiting", "sessionId": None}
        elif self._session_observer is None or not any(
            game_id in section.items for section in self._sections
        ):
            return {"gameId": game_id, "state": "unknown", "sessionId": None}
        else:
            result = self._session_observer(game_id)
        attempt = retained_attempt if retained_attempt is not None else self._attempts.get(game_id)
        outcome = attempt.outcome() if attempt is not None else None
        if (
            recovered is not None
            and result.get("state") == "failed"
            and result.get("launchAcknowledgment") == "notStarted"
            and isinstance(result.get("failureCode"), str)
            and result["failureCode"] in ERROR_CATALOG
        ):
            error = SteamZeroError(result["failureCode"]).to_error_object()
            outcome = {
                "requestId": recovered["requestId"],
                "state": "notStarted",
                "error": {key: error[key] for key in ("code", "what", "impact", "manualAction")},
            }
        if outcome is not None and outcome.get("state") == "notStarted":
            if recovered is None:
                forget_context(self._context_path, str(outcome["requestId"]))
            # A restored refusal survives lost GET replies and another restart.
            # Only the next explicit, validated launch consumes its context.
            # Falha comprovadamente anterior ao spawn, confirmada pelo requestId
            # do pedido atual: nada foi criado, a tentativa é liberada e Jogar
            # volta a ser elegível. O erro viaja na projeção da tentativa.
            self._attempts.pop(game_id, None)
            if self._pending_game == game_id:
                self._pending_game = None
            return {**result, "state": "failed", "sessionId": None, "attempt": outcome}
        if outcome is not None:
            receipt_state = outcome.get("state")
            receipt_session = outcome.get("sessionId")
            if receipt_state != "confirmed" or result.get("sessionId") != receipt_session:
                # A observação só pertence a ESTE pedido depois que o recibo
                # confirmar o sessionId exato. Uma sessão diferente do mesmo
                # jogo pode ter sido criada externamente; pending/delayed ou
                # unconfirmed também nunca fabricam essa correlação.
                return {
                    "gameId": game_id,
                    "state": "awaiting",
                    "sessionId": None,
                    "attempt": outcome,
                }
        if (
            game_id in self._previous_sessions
            and result.get("sessionId") == self._previous_sessions[game_id]
        ):
            awaiting: dict[str, Any] = {"gameId": game_id, "state": "awaiting", "sessionId": None}
            if outcome is not None:
                awaiting["attempt"] = outcome
            return awaiting
        if _retained_terminal(result):
            if recovered is None and outcome is not None and attempt is not None:
                pending = read_recovery_context(self._context_path)
                if pending is not None and (
                    pending["gameId"] == game_id
                    and pending["sessionId"] == result.get("sessionId")
                    and pending["requestId"] == attempt.request_id
                ):
                    self._recovery = pending
            if recovered is not None or outcome is not None:
                if self._pending_game == game_id:
                    self._pending_game = None
                # Delivery is unconfirmed. Preserve context/receipt until the
                # next explicit, validated launch; this is NOT notStarted.
                return {**result, "attempt": outcome} if outcome is not None else result
        if self._pending_game == game_id and result.get("state") in {"closed", "failed"}:
            self._pending_game = None
            identity = (
                recovered["requestId"]
                if recovered is not None
                else (attempt.request_id if attempt is not None else "")
            )
            forget_context(self._context_path, identity)
            self._recovery = None
            # Terminalização canônica encerra a tentativa; retenção liberada.
            self._attempts.pop(game_id, None)
        if outcome is not None:
            result = {**result, "attempt": outcome}
        return result

    def _variants_for(self, game_id: str) -> tuple[str, ...]:
        return self._title_variants.get(game_id, ()) or build_title_variants(
            self._titles.get(game_id, game_id)
        )

    def _display_title(self, game_id: str) -> str:
        return select_title_variant(self._titles.get(game_id, game_id), self._title_mode)

    @contextmanager
    def serving(self) -> Iterator[str]:
        server = _Server(("127.0.0.1", 0), _Handler)
        server.bridge = self
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            server.server_close()


def launch_launcher_ui(bridge: LauncherBridge, *, desktop_return: str | None = None) -> int:
    """Abre a cena do Launcher e espera o processo terminar.

    Runtime Qt ausente é condição esperada num host sem sessão gráfica, e vira
    código de saída com mensagem — não traceback.
    """
    executable = shutil.which("qml6") or shutil.which("qml")
    if executable is None:
        return 3
    resource = importlib.resources.files("steamzero.ui").joinpath("qml/launcher/LauncherMain.qml")
    with (
        bridge.serving() as base,
        importlib.resources.as_file(resource) as scene,
        publish_menu_endpoint(base, bridge.token),
    ):
        argv: tuple[str, ...] = (
            executable,
            str(scene),
            "--",
            "--steamzero-api",
            base,
            "--steamzero-token",
            bridge.token,
        )
        report_url = _performance_report_url()
        if report_url:
            argv += ("--steamzero-perf-url", report_url)
        if desktop_return is not None:
            argv += ("--steamzero-desktop-return", desktop_return)
        environment = {
            **os.environ,
            "QT_QUICK_BACKEND": _resolve_qt_quick_backend(),
            "QSG_RENDER_LOOP": _resolve_qsg_render_loop(),
            "STEAMZERO_CLASS": "launcher",
        }
        # A cena vive sob supervisão: quando este processo acabar — por retorno,
        # exceção ou sinal — o `qml6` acaba junto. Sobrevivendo, ele mantinha uma
        # janela com o título e a classe da sessão viva, já sem a ponte HTTP.
        with supervised_child(argv, env=environment) as process:
            bridge.set_menu_renderer(process)
            try:
                status = process.wait()
            finally:
                bridge.set_menu_renderer(None)
    # Morte por sinal chega como código negativo, que não é código de saída
    # válido; a convenção de shell (128+sinal) preserva a causa.
    return 128 - status if status < 0 else int(status)
