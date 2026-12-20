# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Central Qt/QML com bridge HTTP efêmera, loopback-only e allowlisted."""

from __future__ import annotations

import contextlib
import importlib.resources
import json
import logging
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
from collections.abc import Mapping
from dataclasses import replace
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast
from urllib.parse import parse_qs, urlparse

from jsonschema import ValidationError

from steamzero.adapters.controller_board import ControllerBoard
from steamzero.adapters.desktop_contracts import handheld_ui_contracts
from steamzero.adapters.desktop_dashboard import DesktopDashboard
from steamzero.adapters.desktop_kde import (
    KDEPanelEffect,
    activate_virtual_keyboard,
    apply_maliit_comfort,
    launch_ashyterm,
    logout_desktop_session,
    toggle_virtual_keyboard,
)
from steamzero.adapters.journey_public import (
    JOURNEY_LIBRARY_SOURCES,
    JOURNEY_MEMBERSHIP_FIELDS,
    game_record_public_field_types,
    journey_collection_stamp,
    journey_library_sources,
    journey_public_field_types,
    project_game_row,
    project_public_media,
)
from steamzero.adapters.journey_studio import (
    JOURNEY_TEMPLATES,
    MAX_PREVIEW_ROWS,
    MAX_PUBLIC_RECORDS,
    JourneyStudioService,
)
from steamzero.adapters.launcher_media import launcher_media_metadata
from steamzero.adapters.scene_studio import SceneStudioService
from steamzero.adapters.steam_session import readiness as session_readiness
from steamzero.adapters.steam_session import request_target
from steamzero.adapters.theme_catalog import list_bezel_resources
from steamzero.core import paths, transaction
from steamzero.core.errors import SteamZeroError, build_error
from steamzero.core.state import StateStore
from steamzero.domain.desktop import (
    DesktopContext,
    DisplayState,
    ExperienceCoordinator,
    automatic_profile,
    profile_for,
)
from steamzero.domain.experience_journey import JOURNEY_ROUTE_FIELDS, JOURNEY_ROUTE_MODEL
from steamzero.domain.scene_authoring import SceneAuthoringError
from steamzero.domain.theme_scene import resolve_journey_esde_scene
from steamzero.ports import CaptureConsent

_MAX_BODY = 64 * 1024
_LOG = logging.getLogger(__name__)
# A central QML precisa continuar disponível mesmo quando o driver gráfico do
# host falha. O backend software é o mesmo caminho certificado pelo gate visual
# e evita que um SIGSEGV do renderer encerre a unidade transitória do Plasma.
_QT_QUICK_BACKEND = "software"
_QT_QUICK_EFFECTS_MINIMUM = (6, 5)
_QML_VERSION_PATTERN = re.compile(r"(?:Qml Runtime|Qt)\s+(\d+)\.(\d+)")
_launcher_catalog_lock = threading.Lock()
_launcher_catalog_memo: tuple[tuple[str, int, int], list[dict[str, Any]]] | None = None

# Status HTTP por código do catálogo. O default é CONFLICT: erro de domínio que
# recusa a operação no estado atual. Só o que é de fato malformado vira 400 e só
# rota inexistente vira 404 — o cliente distingue "corrija o pedido" de
# "o pedido está certo, o estado é que não permite".
_STATUS_BY_CODE = {
    "E-API-SCHEMA": HTTPStatus.BAD_REQUEST,
    "E-API-UNKNOWN-ACTION": HTTPStatus.NOT_FOUND,
}

_JOURNEY_FIELD_LABELS = {
    "id": "Identificador",
    "gameId": "ID do jogo",
    "title": "Título",
    "name": "Nome",
    "source": "Origem",
    "platformId": "Plataforma",
    "platformName": "Nome da plataforma",
    "shortName": "Nome curto",
    "gameCount": "Quantidade de jogos",
    "state": "Estado publicado",
    "year": "Ano de lançamento",
    "genre": "Gênero principal",
    "sortTitle": "Título para ordenação",
    "aliases": "Outros nomes",
    "systemId": "Sistema",
    "family": "Família de sistemas",
    "region": "Região",
    "language": "Idioma",
    "container": "Formato do arquivo",
    "size": "Tamanho",
    "developer": "Desenvolvedora",
    "publisher": "Publicadora",
    "releaseDate": "Data de lançamento",
    "genres": "Gêneros publicados",
    "series": "Série",
    "franchise": "Franquia",
    "description": "Descrição",
    "rating": "Classificação",
    "ageRating": "Classificação etária",
    "players": "Jogadores",
    "features": "Recursos publicados",
    "runtime": "Runtime publicado",
    "core": "Core de emulação",
    "availability": "Disponibilidade",
    "emulatorId": "Emulador",
}
_JOURNEY_OPERATION_FIELDS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "rename-journey": (frozenset({"name"}), frozenset()),
    "add-menu": (frozenset({"menu"}), frozenset({"organizationId", "parentId"})),
    "duplicate-menu": (
        frozenset({"menuId", "newId", "name"}),
        frozenset({"organizationId", "parentId"}),
    ),
    "rename-menu": (frozenset({"menuId", "name"}), frozenset()),
    "remove-menu": (frozenset({"menuId"}), frozenset({"replacementMenuId"})),
    "reorder-menus": (frozenset({"menuIds"}), frozenset()),
    "set-entry-menu": (frozenset({"menuId"}), frozenset()),
    "set-source": (frozenset({"menuId", "readModelId"}), frozenset()),
    "add-connection": (frozenset({"connection"}), frozenset()),
    "remove-connection": (frozenset({"connectionId"}), frozenset()),
    "set-filters": (frozenset({"menuId", "values"}), frozenset()),
    "set-sort": (frozenset({"menuId", "values"}), frozenset()),
    "set-group-by": (frozenset({"menuId", "values"}), frozenset()),
    "set-menu-appearance": (frozenset({"menuId", "appearance"}), frozenset()),
    "set-stage-appearance": (frozenset({"stageId", "appearance"}), frozenset()),
    "set-session-menu": (frozenset({"sessionMenu"}), frozenset()),
    "set-stage-bezel-from-scene": (frozenset({"enabled"}), frozenset()),
    "set-stage-bezel": (frozenset({"stageId", "bezelResource"}), frozenset()),
    "delete-instance": (frozenset({"menuId"}), frozenset({"entryMenuId"})),
    "set-nature": (frozenset({"menuId", "nature"}), frozenset()),
    "set-layout": (frozenset({"menuId", "x", "y"}), frozenset()),
    "set-launch-request": (frozenset({"menuId", "launchRequest"}), frozenset()),
    "update-connection": (
        frozenset({"connectionId"}),
        frozenset({"event", "when", "action", "to", "label", "bindings"}),
    ),
}


def _effective_theme_coverage_manifest(loaded: Mapping[str, Any]) -> dict[str, Any]:
    """Combine manifest metadata with scene declarations resolved through ``extends``."""
    manifest = loaded.get("manifest")
    if not isinstance(manifest, Mapping):
        return {}
    effective = dict(manifest)
    declared = loaded.get("declared")
    if isinstance(declared, Mapping):
        for field in ("sceneMotion", "sceneLayouts", "sceneSurfaces"):
            value = declared.get(field)
            if isinstance(value, Mapping):
                effective[field] = dict(value)
    return effective


def _game_record_public_field_types() -> dict[str, str]:
    """Use the same schema-derived field allowlist as the Launcher consumer."""
    return game_record_public_field_types()


def _journey_field_descriptors(field_types: Mapping[str, str]) -> list[dict[str, str]]:
    combined = {
        "id": "string",
        "gameId": "string",
        "title": "string",
        "name": "string",
        "source": "string",
        "platformId": "string",
        "platformName": "string",
        "shortName": "string",
        "gameCount": "integer",
        "year": "integer",
        "genre": "string",
        **field_types,
    }
    descriptors = []
    for field_id, field_type in combined.items():
        label = _JOURNEY_FIELD_LABELS.get(
            field_id, field_id.replace("Id", " ID").replace("Date", " data").capitalize()
        )
        descriptors.append({"id": field_id, "name": label, "label": label, "type": field_type})
    return descriptors


def _safe_public_value(value: object, field_type: str) -> object:
    if field_type == "string" and isinstance(value, str):
        return value[:4096]
    if field_type == "integer" and isinstance(value, int) and not isinstance(value, bool):
        return value
    if field_type == "number" and isinstance(value, int | float) and not isinstance(value, bool):
        return value if not isinstance(value, float) or math.isfinite(value) else None
    if field_type == "boolean" and isinstance(value, bool):
        return value
    if field_type == "string[]" and isinstance(value, list):
        return [item[:512] for item in value[:64] if isinstance(item, str)]
    return None


def _project_journey_game(
    record: Mapping[str, Any],
    *,
    source: str,
    platform_name_by_id: Mapping[str, str],
    field_types: Mapping[str, str],
    default_platform_id: str | None = None,
) -> dict[str, Any] | None:
    record_id = record.get("id")
    title = record.get("title", record.get("name"))
    if not isinstance(record_id, str) or not record_id or not isinstance(title, str) or not title:
        return None
    row: dict[str, Any] = {
        "id": f"{source}:{record_id}"[:256],
        "gameId": record_id[:128],
        "source": source,
        "title": title[:512],
        "name": title[:512],
    }
    for field_id, field_type in field_types.items():
        value = record.get(field_id)
        if field_id == "platformId" and value is None:
            value = record.get("platform", default_platform_id)
        public_value = _safe_public_value(value, field_type)
        if public_value is not None:
            row[field_id] = public_value
    platform_id = row.get("platformId")
    if isinstance(platform_id, str) and platform_id in platform_name_by_id:
        row["platformName"] = platform_name_by_id[platform_id]
    release_date = row.get("releaseDate")
    if isinstance(release_date, str) and len(release_date) >= 4:
        year = release_date[:4]
        if year.isdecimal() and len(year) == 4:
            row["year"] = int(year)
    genres = row.get("genres")
    if isinstance(genres, list) and genres and isinstance(genres[0], str):
        row["genre"] = genres[0]
    elif isinstance(record.get("genre"), str):
        row["genre"] = str(record["genre"])[:256]
    return row


def _journey_game_field_types(field_types: Mapping[str, str]) -> dict[str, str]:
    return {
        **field_types,
        **journey_public_field_types(),
    }


def _public_launcher_record(
    game: Any,
    source: Mapping[str, Any] | None,
    *,
    kind: str,
) -> dict[str, Any]:
    """Keep the public fields of one Launcher catalog row.

    The library cache also carries paths and fingerprints. Those stay out of
    the journey read model. platformId is the catalog id the Launcher uses.
    """
    allowed = set(game_record_public_field_types())
    allowed.update({"year", "genre"})
    record: dict[str, Any] = {}
    if source is not None:
        for key, value in source.items():
            if key in allowed:
                record[key] = value
    record["id"] = game.id
    record["name"] = game.title
    record["title"] = game.title
    record["platform"] = game.platform
    record["platformId"] = game.platform
    if game.platform_label:
        record["platformLabel"] = game.platform_label
    record["source"] = kind
    return record


def _emulation_catalog_records() -> list[dict[str, Any]]:
    global _launcher_catalog_memo
    from steamzero.adapters.launcher_catalog import catalog_games
    from steamzero.launcher.app import _read_library_payload, canonical_library_path

    path = canonical_library_path()
    try:
        stamp = path.stat()
        key = (str(path), stamp.st_mtime_ns, stamp.st_size)
    except OSError:
        key = None
    with _launcher_catalog_lock:
        memo = _launcher_catalog_memo
        if key is not None and memo is not None and memo[0] == key:
            return [dict(row) for row in memo[1]]
    library, _envelope = _read_library_payload(None)
    by_id = {str(record.get("id")): record for record in library if record.get("id")}
    rows = [
        _public_launcher_record(game, by_id.get(game.id), kind="emulation")
        for game in catalog_games(library)
    ]
    if key is not None:
        with _launcher_catalog_lock:
            _launcher_catalog_memo = (key, [dict(row) for row in rows])
    return rows


def _launcher_journey_catalog() -> list[dict[str, Any]] | None:
    """Return the catalog the Launcher executes, or None when it is empty.

    The editorial slice drops games the library loader rejects. An empty read
    keeps the injected dashboard rows so an isolated test does not replace
    them with a missing cache.
    """
    try:
        emulation = _emulation_catalog_records()
    except Exception:
        emulation = []
    return [*emulation, *_steam_catalog_records()] or None


def _steam_catalog_records() -> list[dict[str, Any]]:
    try:
        from steamzero.adapters.launcher_steam import steam_catalog_games

        return [
            {**_public_launcher_record(game, None, kind="steam"), "coverUrl": game.cover_url}
            for game in steam_catalog_games()
        ]
    except Exception:
        return []


def _media_assignment_catalog() -> dict[str, dict[str, Any]]:
    catalog = _launcher_journey_catalog() or []
    if len(catalog) > MAX_PUBLIC_RECORDS:
        raise SteamZeroError("E-CONTENT-LIMIT", detail="biblioteca acima do limite de associação")
    games: dict[str, dict[str, Any]] = {}
    ambiguous: set[str] = set()
    for row in catalog:
        game_id = row["id"]
        if game_id in games:
            ambiguous.add(game_id)
        games[game_id] = row
    return {game_id: row for game_id, row in games.items() if game_id not in ambiguous}


def _media_assignment_stamp() -> tuple[str, int, int, int] | None:
    from steamzero.domain.media_registry import ASSIGNMENTS_RELATIVE_PATH

    target = paths.media_dir() / ASSIGNMENTS_RELATIVE_PATH
    try:
        info = target.stat()
    except OSError:
        return None
    return str(target), info.st_ino, info.st_ctime_ns, info.st_size


def _snapshot_with_launcher_catalog(dashboard_snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """Copy the dashboard and attach the Launcher catalog when it has games.

    The copy keeps the status payload and the editorial home free of this list.
    """
    snapshot = dict(dashboard_snapshot)
    if not isinstance(snapshot.get("journeyCatalog"), list):
        catalog = _launcher_journey_catalog()
        if catalog:
            snapshot["journeyCatalog"] = catalog
    return snapshot


def _project_journey_catalog(
    catalog: list[Any],
    field_types: Mapping[str, str],
    platform_fields: Mapping[str, str],
) -> dict[str, dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    platform_rows: dict[str, dict[str, Any]] = {}
    raw_count = 0
    for record in catalog:
        if not isinstance(record, Mapping):
            continue
        raw_count += 1
        source_name = "steam" if record.get("source") == "steam" else "emulation"
        projected = project_game_row(dict(record), source=source_name)
        if projected is None:
            continue
        if source_name == "steam":
            projected.update(project_public_media(record))
        rows.append(projected)
        platform_id = projected.get("platformId")
        if not isinstance(platform_id, str) or not platform_id:
            platform_id = "outros"
        label = projected.get("platformName") or platform_id
        bucket = platform_rows.get(platform_id)
        if bucket is None:
            bucket = {
                "id": platform_id[:128],
                "name": str(label)[:256],
                "shortName": str(label)[:128],
                "state": "available",
                "gameCount": 0,
            }
            platform_rows[platform_id] = bucket
        bucket["gameCount"] += 1
    over_budget = raw_count > MAX_PUBLIC_RECORDS
    if not over_budget:
        registry_media = launcher_media_metadata(
            media_root=paths.media_dir(),
            platform_by_game={
                row["gameId"]: row["platformId"]
                for row in rows
                if isinstance(row.get("platformId"), str) and row["platformId"]
            },
        )
        for row in rows:
            row.update(project_public_media(registry_media.get(row["gameId"], {})))
    return {
        "library.games": {
            "rows": None if over_budget else rows,
            "fields": _journey_game_field_types(field_types),
            "state": ("budget-exceeded" if over_budget else "ready" if rows else "empty"),
            "totalRecordCount": raw_count,
        },
        "library.platforms": {
            "rows": None if over_budget else list(platform_rows.values()),
            "fields": dict(platform_fields),
            "state": ("budget-exceeded" if over_budget else "ready" if platform_rows else "empty"),
        },
    }


def _project_journey_read_models(
    dashboard: Mapping[str, Any] | None,
) -> dict[str, dict[str, Any]]:
    field_types = _game_record_public_field_types()
    platform_fields = {
        "id": "string",
        "name": "string",
        "shortName": "string",
        "state": "string",
        "gameCount": "integer",
    }
    if not isinstance(dashboard, Mapping):
        return {
            "library.games": {
                "rows": None,
                "fields": {
                    **field_types,
                    "id": "string",
                    "gameId": "string",
                    "title": "string",
                    "name": "string",
                    "source": "string",
                    "platformId": "string",
                    "platformName": "string",
                    "year": "integer",
                    "genre": "string",
                },
                "state": "unavailable",
            },
            "library.platforms": {"rows": None, "fields": platform_fields, "state": "unavailable"},
        }

    # An explicit launcher catalog is authoritative. The editorial slice stays
    # on the dashboard for the home and is not the journey source.
    catalog = dashboard.get("journeyCatalog")
    if isinstance(catalog, list):
        return _project_journey_catalog(catalog, field_types, platform_fields)

    emulation = dashboard.get("emulation")
    editorial_platforms = (
        emulation.get("editorialPlatforms") if isinstance(emulation, Mapping) else None
    )
    emulation_available = isinstance(editorial_platforms, list)
    platforms = editorial_platforms if isinstance(editorial_platforms, list) else []
    platform_name_by_id: dict[str, str] = {}
    platform_rows: list[dict[str, Any]] = []
    raw_games: list[tuple[Mapping[str, Any], str | None]] = []
    raw_game_count = 0
    for platform in platforms:
        if not isinstance(platform, Mapping):
            continue
        platform_id, platform_name = platform.get("id"), platform.get("name")
        if not isinstance(platform_id, str) or not isinstance(platform_name, str):
            continue
        platform_name_by_id[platform_id] = platform_name[:256]
        games = platform.get("games")
        platform_games = (
            [game for game in games if isinstance(game, Mapping)] if isinstance(games, list) else []
        )
        platform_rows.append(
            {
                "id": platform_id[:128],
                "name": platform_name[:256],
                "shortName": str(platform.get("shortName") or platform_name)[:128],
                "state": str(platform.get("state") or "unknown")[:64],
                "gameCount": len(platform_games),
            }
        )
        raw_game_count += len(platform_games)
        remaining = MAX_PUBLIC_RECORDS - len(raw_games)
        raw_games.extend((game, platform_id) for game in platform_games[:remaining])

    rows: list[dict[str, Any]] = []
    for game, platform_id in raw_games:
        projected = _project_journey_game(
            game,
            source="emulation",
            platform_name_by_id=platform_name_by_id,
            field_types=field_types,
            default_platform_id=platform_id,
        )
        if projected is not None:
            rows.append(projected)

    steam_gameplay = dashboard.get("steamGameplay")
    steam_games_value = steam_gameplay.get("games") if isinstance(steam_gameplay, Mapping) else None
    steam_available = isinstance(steam_games_value, list)
    steam_games = steam_games_value if isinstance(steam_games_value, list) else []
    if steam_available:
        raw_game_count += len(steam_games)
        remaining = max(0, MAX_PUBLIC_RECORDS - len(raw_games))
        for game in steam_games[:remaining]:
            if not isinstance(game, Mapping):
                continue
            projected = _project_journey_game(
                game,
                source="steam",
                platform_name_by_id=platform_name_by_id,
                field_types=field_types,
            )
            if projected is not None:
                rows.append(projected)

    game_fields = {
        **field_types,
        "id": "string",
        "gameId": "string",
        "title": "string",
        "name": "string",
        "source": "string",
        "platformId": "string",
        "platformName": "string",
        "year": "integer",
        "genre": "string",
    }
    return {
        "library.games": {
            "rows": (
                None
                if raw_game_count > MAX_PUBLIC_RECORDS
                else rows
                if emulation_available or steam_available
                else None
            ),
            "fields": game_fields,
            "state": (
                "budget-exceeded"
                if raw_game_count > MAX_PUBLIC_RECORDS
                else "ready"
                if rows
                else "empty"
                if emulation_available or steam_available
                else "unavailable"
            ),
            "totalRecordCount": raw_game_count,
        },
        "library.platforms": {
            "rows": platform_rows if emulation_available else None,
            "fields": platform_fields,
            "state": "ready"
            if platform_rows
            else "empty"
            if emulation_available
            else "unavailable",
        },
    }


def _qml_supports_quick_effects(executable: str) -> bool:
    """Detecta a capacidade opcional sem tornar a UI dependente da sonda."""

    try:
        completed = subprocess.run(  # noqa: S603
            [executable, "--version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    output = f"{completed.stdout}\n{completed.stderr}"
    match = _QML_VERSION_PATTERN.search(output)
    if match is None:
        return False
    return (int(match.group(1)), int(match.group(2))) >= _QT_QUICK_EFFECTS_MINIMUM


class DesktopControlServer(ThreadingHTTPServer):
    # Long-running mutations must not block status polling or cancellation.
    daemon_threads = True
    token: str
    dashboard: DesktopDashboard | None
    session_plans: dict[str, tuple[str, str]]
    bios_source_handles: dict[str, str]
    bios_source_lock: threading.Lock
    journey_studio: JourneyStudioService
    scene_studio: SceneStudioService

    def __init__(
        self,
        coordinator: ExperienceCoordinator,
        token: str,
        dashboard: DesktopDashboard | None = None,
        journey_studio: JourneyStudioService | None = None,
    ) -> None:
        self._coordinator_template = coordinator
        self._request_context = threading.local()
        self.token = token
        self.dashboard = dashboard
        self.journey_studio = journey_studio or JourneyStudioService(paths.data_home() / "journeys")
        self.scene_studio = self.journey_studio.scene_studio
        self._journey_read_models: dict[str, dict[str, Any]] | None = None
        self._journey_media_stamp: tuple[str, int, int, int] | None = None
        self._journey_collection_stamp: tuple[int, int, int] | None = None
        self._journey_read_models_lock = threading.RLock()
        self._journey_theme_lock = threading.RLock()
        self.session_plans = {}
        # Handles de origem pertencem a esta instância efêmera da bridge. Eles
        # não são paths, não sobrevivem a uma nova lista e não são reutilizáveis
        # por outra sessão Desktop.
        self.bios_source_handles = {}
        self.bios_source_lock = threading.Lock()
        self._launcher_lock = threading.Lock()
        self._launcher_process: subprocess.Popen[bytes] | None = None
        super().__init__(("127.0.0.1", 0), DesktopControlHandler)

    def open_launcher(self) -> dict[str, Any]:
        with self._launcher_lock:
            if self._launcher_process is not None and self._launcher_process.poll() is None:
                return {"status": "already-open"}
            self._launcher_process = subprocess.Popen(
                [sys.executable, "-m", "steamzero.launcher.app", "--desktop-return", "close"],
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
        return {"status": "opened"}

    def publish_journey_read_models(self, dashboard_snapshot: Mapping[str, Any]) -> None:
        media_stamp = _media_assignment_stamp()
        collection_stamp = journey_collection_stamp()
        snapshot = _snapshot_with_launcher_catalog(dashboard_snapshot)
        projected = _project_journey_read_models(snapshot)
        games = projected["library.games"]
        games["fields"] = {**games["fields"], **JOURNEY_MEMBERSHIP_FIELDS}
        projected.update(journey_library_sources(games["rows"]))
        projected[JOURNEY_ROUTE_MODEL] = {"fields": JOURNEY_ROUTE_FIELDS, "state": "ready"}
        with self._journey_read_models_lock:
            self._journey_read_models = projected
            self._journey_media_stamp = media_stamp
            self._journey_collection_stamp = collection_stamp

    def journey_read_models(self) -> dict[str, dict[str, Any]] | None:
        with self._journey_read_models_lock:
            if (
                self._journey_media_stamp != _media_assignment_stamp()
                or self._journey_collection_stamp != journey_collection_stamp()
            ):
                return None
            return self._journey_read_models

    @property
    def coordinator(self) -> ExperienceCoordinator:
        coordinator = getattr(self._request_context, "coordinator", None)
        if coordinator is None:
            store = StateStore(self._coordinator_template.store_path)
            store.migrate()
            coordinator = self._coordinator_template.for_store(store)
            self._request_context.coordinator = coordinator
        return cast(ExperienceCoordinator, coordinator)

    def close_request_context(self) -> None:
        coordinator = getattr(self._request_context, "coordinator", None)
        if coordinator is not None:
            coordinator.close()
            del self._request_context.coordinator
        if self.dashboard is not None:
            close = getattr(self.dashboard, "close_request_context", None)
            if callable(close):
                close()


class DesktopControlHandler(BaseHTTPRequestHandler):
    server_version = "SteamZeroDesktop/1"

    def do_GET(self) -> None:
        if not self._authorized():
            self._send(HTTPStatus.FORBIDDEN, {"error": "forbidden"})
            return
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/contracts":
            self._send(HTTPStatus.OK, handheld_ui_contracts())
        elif path == "/status":
            try:
                status = self._control_server.coordinator.status()
                dashboard = self._control_server.dashboard
                if dashboard is not None:
                    dashboard_snapshot = dashboard.snapshot(status)
                    status["dashboard"] = dashboard_snapshot
                    self._control_server.publish_journey_read_models(dashboard_snapshot)
            except SteamZeroError as exc:
                self._send(HTTPStatus.CONFLICT, {"error": exc.to_error_object()})
                return
            except Exception as exc:
                self._send(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": build_error("E-INTERNAL-UNEXPECTED", detail=str(exc))},
                )
                return
            self._send(HTTPStatus.OK, status)
        elif path == "/emulation/jobs":
            self._send(HTTPStatus.OK, {"jobs": self._dashboard().list_emulation_jobs()})
        elif path == "/component/list":
            self._send(HTTPStatus.OK, {"components": self._dashboard().list_components()})
        elif path == "/component/matrix":
            self._send(HTTPStatus.OK, self._dashboard().component_capability_matrix())
        elif path == "/component/open-config/matrix":
            self._send(HTTPStatus.OK, self._dashboard().component_open_config_matrix())
        elif path == "/component/recovery/inspect":
            self._send(HTTPStatus.OK, self._dashboard().component_recovery_inspect())
        elif path == "/minecraft/match/diagnostics":
            self._send(HTTPStatus.OK, self._dashboard().minecraft_match_diagnostics())
        elif path == "/roblox/favorites":
            self._send(HTTPStatus.OK, self._dashboard().roblox_favorites())
        elif path == "/bios/status":
            self._send(HTTPStatus.OK, self._dashboard().bios_status())
        elif path == "/bios/audit":
            self._send(HTTPStatus.OK, self._dashboard().bios_audit())
        elif path == "/bios/sources":
            self._send(HTTPStatus.OK, self._issue_bios_source_handles())
        elif path.startswith("/emulation/job/status/"):
            job_id = path.removeprefix("/emulation/job/status/")
            if not job_id:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "jobId ausente"})
                return
            result = self._dashboard().get_emulation_job_status(job_id)
            if result is None:
                self._send(HTTPStatus.NOT_FOUND, {"error": "job não encontrado"})
                return
            self._send(HTTPStatus.OK, result)
        elif path == "/system/operations":
            query = parse_qs(parsed.query)
            try:
                page = int(query.get("page", ["1"])[0])
                page_size = int(query.get("pageSize", ["20"])[0])
            except ValueError as exc:
                self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            self._send(
                HTTPStatus.OK,
                self._dashboard().operations_history(page, page_size),
            )
        elif path == "/collections":
            self._send(HTTPStatus.OK, self._dashboard().collection_state())
        elif path == "/library/health":
            self._send(HTTPStatus.OK, self._dashboard().library_health())
        elif path == "/hud/presets":
            self._send(HTTPStatus.OK, self._dashboard().hud_presets())
        elif path == "/system/admin/health":
            self._send(HTTPStatus.OK, self._dashboard().admin_health())
        elif path == "/cast/discover":
            timeout_ms = int(parse_qs(parsed.query).get("timeout", ["5000"])[0])
            self._send(HTTPStatus.OK, {"receivers": self._dashboard().cast_discover(timeout_ms)})
        elif path == "/cast/status":
            self._send(HTTPStatus.OK, self._dashboard().cast_status())
        elif path == "/cast/sessions":
            self._send(HTTPStatus.OK, {"sessions": self._dashboard().cast_sessions()})
        elif path == "/theme/list":
            self._send(HTTPStatus.OK, {"themes": self._dashboard().theme_list()})
        elif path == "/theme/editor/load":
            query = parse_qs(parsed.query)
            vals: list[str] | list[None] = query.get("themeId") or []
            theme_id = vals[0] if vals else None
            if not theme_id:
                self._send(HTTPStatus.BAD_REQUEST, {"error": "themeId ausente"})
                return
            try:
                with self._control_server._journey_theme_lock:
                    result = self._dashboard().editor_load(theme_id)
            except SteamZeroError as exc:
                self._send(HTTPStatus.NOT_FOUND, {"error": exc.to_error_object()})
                return
            self._send(HTTPStatus.OK, result)
        elif path == "/journey/studio/list":
            try:
                active_id, launch_on_start = self._control_server.journey_studio.active_selection()
                self._send(
                    HTTPStatus.OK,
                    {
                        "journeys": self._control_server.journey_studio.list(),
                        "activeJourneyId": active_id,
                        "launchOnStart": launch_on_start,
                    },
                )
            except ValueError as exc:
                self._send(HTTPStatus.CONFLICT, {"error": str(exc)})
        elif path == "/journey/studio/catalog":
            try:
                models = self._refresh_journey_read_models()
                self._send(HTTPStatus.OK, self._journey_catalog(models))
            except SteamZeroError as exc:
                self._send(HTTPStatus.CONFLICT, {"error": exc.to_error_object()})
            except Exception as exc:
                self._send(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": build_error("E-INTERNAL-UNEXPECTED", detail=str(exc))},
                )
        else:
            self._send(HTTPStatus.NOT_FOUND, {"error": "not-found"})

    def do_POST(self) -> None:
        if not self._authorized():
            self._send(HTTPStatus.FORBIDDEN, {"error": "forbidden"})
            return
        try:
            payload = self._read_payload()
            path = urlparse(self.path).path
            if path.startswith(("/theme/", "/journey/studio/")):
                # Consumers and removal share the existing theme lock. Status,
                # launch and unrelated actions remain independently responsive.
                with self._control_server._journey_theme_lock:
                    result = self._dispatch(path, payload)
            else:
                result = self._dispatch(path, payload)
        except SteamZeroError as exc:
            status = _STATUS_BY_CODE.get(exc.code, HTTPStatus.CONFLICT)
            self._send(status, {"error": exc.to_error_object()})
            return
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            self._send(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        except Exception as exc:
            self._send(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": build_error("E-INTERNAL-UNEXPECTED", detail=str(exc))},
            )
            return
        self._send(HTTPStatus.OK, result)

    @property
    def _control_server(self) -> DesktopControlServer:
        return cast(DesktopControlServer, self.server)

    def _authorized(self) -> bool:
        supplied = self.headers.get("X-SteamZero-Token", "")
        return secrets.compare_digest(supplied, self._control_server.token)

    def _read_payload(self) -> dict[str, Any]:
        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except ValueError:
            raise SteamZeroError("E-API-SCHEMA", detail="Content-Length não numérico") from None
        if length < 0 or length > _MAX_BODY:
            raise SteamZeroError("E-API-SCHEMA", detail="corpo fora do limite")
        if length == 0:
            return {}
        loaded = json.loads(self.rfile.read(length))
        if not isinstance(loaded, dict):
            raise SteamZeroError("E-API-SCHEMA", detail="corpo precisa ser objeto JSON")
        return loaded

    def _dispatch(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        if path == "/launcher/open":
            self._require_exact_keys(payload, set())
            return self._control_server.open_launcher()
        coordinator = self._control_server.coordinator
        if path == "/plan":
            requested = payload.get("profile", "auto")
            if not isinstance(requested, str):
                raise SteamZeroError("E-API-SCHEMA", detail="profile precisa ser string")
            return {"plan": coordinator.plan(requested).to_dict()}
        if path == "/component/status":
            (component_id,) = self._required_exact_strings(payload, "componentId")
            return self._dashboard().component_status(component_id)
        if path == "/component/verify":
            (component_id,) = self._required_exact_strings(payload, "componentId")
            return self._dashboard().verify_component(component_id)
        if path == "/conflict/plan":
            return {
                "plan": coordinator.plan_conflict_release(
                    self._required_string(payload, "actionId")
                ).to_dict()
            }
        if path == "/conflict/apply":
            return coordinator.apply_conflict_release(
                self._required_string(payload, "planId"),
                self._required_string(payload, "confirmToken"),
            )
        if path == "/component/plan":
            component_id, component_action = self._required_exact_strings(
                payload, "componentId", "action"
            )
            return {
                "plan": self._dashboard().plan_component(
                    component_id,
                    component_action,
                )
            }
        if path == "/component/apply":
            self._require_desktop_without_conflicts()
            plan_id, confirm_token = self._required_exact_strings(payload, "planId", "confirmToken")
            return self._dashboard().apply_component(
                plan_id,
                confirm_token,
            )
        if path == "/component/launch":
            (component_id,) = self._required_exact_strings(payload, "componentId")
            return self._dashboard().launch_component(component_id)
        if path == "/minecraft/profile/create":
            (component_id,) = self._required_exact_strings(payload, "componentId")
            self._require_desktop_without_conflicts()
            return self._dashboard().open_minecraft_profile(component_id)
        if path == "/minecraft/profile/open":
            component_id, profile_id = self._required_exact_strings(
                payload, "componentId", "profileId"
            )
            self._require_desktop_without_conflicts()
            return self._dashboard().open_minecraft_profile(component_id, profile_id)
        if path == "/minecraft/profile/controls":
            component_id, profile_id = self._required_exact_strings(
                payload, "componentId", "profileId"
            )
            return self._dashboard().minecraft_control_preferences(component_id, profile_id)
        if path == "/minecraft/profile/prepare":
            self._require_exact_keys(payload, {"componentId", "jobId"}, optional={"retryOpening"})
            retry = payload.get("retryOpening", False)
            if not isinstance(retry, bool):
                raise SteamZeroError("E-API-SCHEMA", detail="Pedido de reabertura inválido.")
            if retry:
                self._require_desktop_without_conflicts()
            return self._dashboard().poll_minecraft_profile_preparation(
                self._required_string(payload, "componentId"),
                self._required_string(payload, "jobId"),
                retry_opening=retry,
            )
        if path == "/minecraft/profile/controls/save":
            self._require_exact_keys(payload, {"componentId", "profileId", "controls"})
            return self._dashboard().save_minecraft_control_preferences(
                self._required_string(payload, "componentId"),
                self._required_string(payload, "profileId"),
                payload["controls"],
            )
        if path == "/roblox/favorite/save":
            (url,) = self._required_exact_strings(payload, "url")
            return self._dashboard().save_roblox_favorite(url)
        if path == "/roblox/favorite/remove":
            (favorite_id,) = self._required_exact_strings(payload, "id")
            return self._dashboard().remove_roblox_favorite(favorite_id)
        if path == "/roblox/favorite/page":
            (favorite_id,) = self._required_exact_strings(payload, "id")
            return self._dashboard().open_roblox_page(favorite_id)
        if path == "/roblox/favorite/client":
            (favorite_id,) = self._required_exact_strings(payload, "id")
            return self._dashboard().open_roblox_client(favorite_id)
        if path == "/roblox/favorite/record-opening":
            if set(payload) != {"id", "attemptId", "opened"} or not isinstance(
                payload.get("opened"), bool
            ):
                raise SteamZeroError("E-API-SCHEMA", detail="Resultado de abertura inválido.")
            return self._dashboard().record_roblox_opening(
                self._required_string(payload, "id"),
                self._required_string(payload, "attemptId"),
                payload["opened"],
            )
        if path == "/component/history":
            (component_id,) = self._required_exact_strings(payload, "componentId")
            return self._dashboard().component_operation_history(component_id)
        if path == "/component/rollback/plan":
            component_id, operation_id = self._required_exact_strings(
                payload, "componentId", "operationId"
            )
            return {
                "plan": self._dashboard().plan_component_rollback(
                    component_id,
                    operation_id,
                )
            }
        if path == "/component/rollback/apply":
            self._require_desktop_without_conflicts()
            plan_id, confirm_token = self._required_exact_strings(payload, "planId", "confirmToken")
            return self._dashboard().apply_component_rollback(
                plan_id,
                confirm_token,
            )
        if path == "/component/recovery/plan":
            return {"plan": self._dashboard().plan_component_recovery()}
        if path == "/component/recovery/apply":
            self._require_desktop_without_conflicts()
            plan_id, confirm_token = self._required_exact_strings(payload, "planId", "confirmToken")
            return self._dashboard().apply_component_recovery(
                plan_id,
                confirm_token,
            )
        if path == "/bios/scan":
            (source_id,) = self._required_exact_strings(payload, "sourceId")
            return self._dashboard().bios_scan_selected(self._bios_source_handle(source_id))
        if path == "/bios/scan/status":
            (scan_id,) = self._required_exact_strings(payload, "scanId")
            return self._dashboard().bios_scan_status(scan_id)
        if path == "/bios/import/plan":
            scan_id, selection = self._bios_import_payload(payload)
            return {"plan": self._dashboard().bios_import_plan(scan_id, selection)}
        if path == "/bios/import/apply":
            self._require_desktop_without_conflicts()
            plan_id, confirm_token = self._required_exact_strings(payload, "planId", "confirmToken")
            return self._dashboard().bios_import_apply(plan_id, confirm_token)
        if path == "/bios/rollback/plan":
            (operation_id,) = self._required_exact_strings(payload, "operationId")
            return {"plan": self._dashboard().plan_bios_import_rollback(operation_id)}
        if path == "/bios/rollback/apply":
            self._require_desktop_without_conflicts()
            plan_id, confirm_token = self._required_exact_strings(payload, "planId", "confirmToken")
            return self._dashboard().apply_bios_import_rollback(plan_id, confirm_token)
        if path == "/emulation/emulator/plan":
            return {
                "plan": self._dashboard().plan_emulation_emulator(
                    self._required_string(payload, "emulatorId"),
                    self._required_string(payload, "action"),
                )
            }
        if path == "/emulation/emulator/apply":
            self._require_desktop_without_conflicts()
            return self._dashboard().apply_emulation_emulator(
                self._required_string(payload, "planId"),
                self._required_string(payload, "confirmToken"),
            )
        if path == "/emulation/emulator/launch":
            return self._dashboard().launch_emulation_emulator(
                self._required_string(payload, "emulatorId")
            )
        if path == "/emulation/emulator/stop":
            return self._dashboard().stop_emulation_emulator(
                self._required_string(payload, "emulatorId")
            )
        if path == "/emulation/game/launch":
            return self._dashboard().launch_emulation_game(self._required_string(payload, "gameId"))
        if path == "/cloud/launch":
            return self._dashboard().launch_cloud_platform(
                self._required_string(payload, "platformId")
            )
        if path == "/emulation/action/plan":
            return {"plan": self._dashboard().plan_emulation_action(payload)}
        if path == "/emulation/action/apply":
            return self._dashboard().apply_emulation_action(
                self._required_string(payload, "planId"),
                self._required_string(payload, "confirmToken"),
            )
        if path == "/emulation/action/rollback":
            return self._dashboard().rollback_emulation_action(
                self._required_string(payload, "operationId")
            )
        if path == "/emulation/requirements/verify":
            return self._dashboard().verify_emulation_requirements()
        if path == "/emulation/library/scan":
            return self._dashboard().scan_emulation_library()
        if path == "/emulation/job/status":
            job_id = self._required_string(payload, "jobId")
            result = self._dashboard().get_emulation_job_status(job_id)
            if result is None:
                raise SteamZeroError("E-API-SCHEMA", detail="job não encontrado")
            return result
        if path == "/emulation/job/cancel":
            return self._dashboard().cancel_emulation_job(self._required_string(payload, "jobId"))
        if path == "/emulation/job/retry":
            return self._dashboard().retry_emulation_job(self._required_string(payload, "jobId"))
        if path == "/steam/open":
            return self._dashboard().open_steam(self._required_string(payload, "target"))
        if path == "/steam/game/launch":
            return self._dashboard().launch_steam_game(self._required_string(payload, "gameId"))
        if path == "/steam/input/open":
            return self._dashboard().open_steam_input(self._required_string(payload, "gameId"))
        if path == "/steam/gameplay/plan":
            return {"plan": self._dashboard().plan_steam_gameplay(payload, coordinator.status())}
        if path == "/steam/gameplay/apply":
            self._require_desktop_without_conflicts()
            return self._dashboard().apply_steam_gameplay(
                self._required_string(payload, "planId"),
                self._required_string(payload, "confirmToken"),
                coordinator.status(),
            )
        if path == "/steam/gameplay/rollback":
            return self._dashboard().rollback_steam_gameplay(
                self._required_string(payload, "operationId")
            )
        if path == "/steam/gameplay/recover":
            return self._dashboard().recover_steam_gameplay(
                self._required_string(payload, "gameId")
            )
        if path == "/steam/gameplay/launch-options/plan":
            return {
                "plan": self._dashboard().plan_steam_launch_options(
                    self._required_string(payload, "gameId")
                )
            }
        if path == "/steam/gameplay/launch-options/apply":
            self._require_desktop_without_conflicts()
            return self._dashboard().apply_steam_launch_options(
                self._required_string(payload, "planId"),
                self._required_string(payload, "confirmToken"),
                self._required_string(payload, "gameId"),
            )
        if path == "/steam/gameplay/launch-options/rollback":
            return self._dashboard().rollback_steam_launch_options(
                self._required_string(payload, "operationId")
            )
        if path == "/steam/maintenance/plan":
            raw_categories = payload.get("categories")
            if not isinstance(raw_categories, list) or not all(
                isinstance(value, str) for value in raw_categories
            ):
                raise SteamZeroError("E-API-SCHEMA", detail="campo obrigatório: categories")
            return self._dashboard().plan_steam_maintenance(
                self._required_string(payload, "gameId"), raw_categories
            )
        if path == "/steam/maintenance/apply":
            return self._dashboard().apply_steam_maintenance(
                self._required_string(payload, "planId"),
                self._required_string(payload, "confirmToken"),
                self._required_string(payload, "confirmPhrase"),
            )
        if path == "/steam/maintenance/recover":
            return self._dashboard().recover_steam_maintenance()
        if path == "/steam/media/plan":
            return self._dashboard().plan_steam_media(
                self._required_string(payload, "gameId"),
                self._required_string(payload, "accountId"),
                Path(self._required_string(payload, "packagePath")),
            )
        if path == "/steam/media/apply":
            return self._dashboard().apply_steam_media(
                self._required_string(payload, "planId"),
                self._required_string(payload, "confirmToken"),
            )
        if path == "/steam/media/rollback":
            return self._dashboard().rollback_steam_media(
                self._required_string(payload, "operationId")
            )
        if path == "/system/lsfg/plan":
            return {"plan": self._dashboard().plan_lsfg_install()}
        if path == "/system/lsfg/apply":
            return self._dashboard().apply_lsfg_install(
                self._required_string(payload, "planId"),
                self._required_string(payload, "confirmToken"),
            )
        if path == "/system/lsfg/rollback":
            return self._dashboard().rollback_lsfg_install(
                self._required_string(payload, "operationId")
            )
        if path == "/system/diagnostics/export/plan":
            return self._dashboard().plan_diagnostics_export(
                Path(self._required_string(payload, "destination")),
                self._required_string(payload, "kind"),
                coordinator.status(),
            )
        if path == "/system/diagnostics/export/apply":
            return self._dashboard().apply_diagnostics_export(
                self._required_string(payload, "planId"),
                self._required_string(payload, "confirmToken"),
            )
        if path == "/system/operations/show":
            return self._dashboard().operation_detail(self._required_string(payload, "operationId"))
        if path == "/system/operations/rollback/plan":
            return self._dashboard().plan_operation_rollback(
                self._required_string(payload, "operationId")
            )
        if path == "/system/operations/rollback/apply":
            return self._dashboard().apply_operation_rollback(
                self._required_string(payload, "planId"),
                self._required_string(payload, "confirmToken"),
            )
        if path == "/collections/plan":
            action = payload.get("action")
            if not isinstance(action, dict):
                raise SteamZeroError("E-API-SCHEMA", detail="campo obrigatório: action")
            return self._dashboard().plan_collection_action(action)
        if path == "/collections/apply":
            return self._dashboard().apply_collection_action(
                self._required_string(payload, "planId"),
                self._required_string(payload, "confirmToken"),
            )
        if path == "/library/health/plan":
            return {"plan": self._dashboard().plan_library_health()}
        if path == "/library/health/apply":
            return self._dashboard().apply_library_health(
                self._required_string(payload, "planId"),
                self._required_string(payload, "confirmToken"),
            )
        if path == "/apply":
            return coordinator.apply(
                self._required_string(payload, "planId"),
                self._required_string(payload, "confirmToken"),
            ).to_dict()
        if path == "/reset":
            return coordinator.reset(
                self._required_string(payload, "planId"),
                self._required_string(payload, "confirmToken"),
            ).to_dict()
        if path == "/recover":
            return coordinator.recover()
        if path == "/keyboard":
            action = payload.get("action", "activate")
            language = payload.get("language")
            if action == "toggle":
                return toggle_virtual_keyboard(language=language)
            return {"provider": activate_virtual_keyboard(language=language)}
        if path == "/keyboard/settings":
            settings = {
                name: value
                for name, value in payload.items()
                if name in {"sound", "haptic", "theme"} and isinstance(value, bool | str)
            }
            if not settings:
                raise SteamZeroError(
                    "E-API-SCHEMA", detail="nenhuma configuração de teclado informada"
                )
            return apply_maliit_comfort(settings)
        if path == "/session/select":
            return self._session_select(payload)
        if path == "/ashyterm":
            return launch_ashyterm()
        if path == "/panel/autohide":
            enable = bool(payload.get("enable", True))
            effect = KDEPanelEffect()
            status = self._control_server.coordinator.status()
            context = status.get("context")
            if not isinstance(context, dict):
                raise SteamZeroError("E-DESKTOP-VERIFY", detail="contexto Desktop indisponível")
            ctx = self._context_from_dict(context)
            if not effect.available(ctx):
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED",
                    detail="controle de painel indisponível nesta sessão",
                )
            prof = profile_for(automatic_profile(ctx), ctx)
            effect.apply(replace(prof, panel_auto_hide=enable), ctx)
            return {"status": "ok", "autoHide": enable}
        if path == "/scraping/credential/status":
            return self._dashboard().credential_status()
        if path == "/scraping/credential/save":
            provider = self._required_string(payload, "provider")
            credentials = payload.get("credentials")
            if not isinstance(credentials, dict) or not credentials:
                raise SteamZeroError("E-API-SCHEMA", detail="credentials são obrigatórias")
            values = {
                key: value
                for key, value in credentials.items()
                if isinstance(key, str) and isinstance(value, str)
            }
            if len(values) != len(credentials):
                raise SteamZeroError("E-API-SCHEMA", detail="credentials inválidas")
            return self._dashboard().save_credential(provider, values)
        if path == "/scraping/credential/test":
            provider = self._required_string(payload, "provider")
            return self._dashboard().test_credential(provider)
        if path == "/scraping/credential/delete":
            provider = self._required_string(payload, "provider")
            return self._dashboard().delete_credential(provider)
        if path == "/scraping/provider-link":
            provider = self._required_string(payload, "provider")
            link = self._required_string(payload, "link")
            return self._dashboard().scraping_provider_link(provider, link)
        if path == "/cast/pair":
            receiver_id = self._required_string(payload, "receiverId")
            pin = payload.get("pin")
            if pin is not None and not isinstance(pin, str):
                raise SteamZeroError("E-API-SCHEMA", detail="pin precisa ser string")
            return self._dashboard().cast_pair(receiver_id, pin)
        if path == "/cast/start":
            receiver_id = self._required_string(payload, "receiverId")
            profile = payload.get("profile")
            mode = payload.get("mode")
            if profile is not None and not isinstance(profile, str):
                raise SteamZeroError("E-API-SCHEMA", detail="profile precisa ser string")
            if mode is not None and not isinstance(mode, str):
                raise SteamZeroError("E-API-SCHEMA", detail="mode precisa ser string")
            raw_consent = payload.get("consent")
            if not isinstance(raw_consent, dict):
                raise SteamZeroError(
                    "E-API-SCHEMA",
                    detail="consentimento explícito de captura é obrigatório",
                )
            granted = raw_consent.get("granted")
            scope = raw_consent.get("scope")
            audio = raw_consent.get("audio", False)
            if granted is not True:
                raise SteamZeroError(
                    "E-API-SCHEMA",
                    detail="consent.granted precisa ser true após ação explícita",
                )
            if scope not in {"monitor", "window", "virtual"}:
                raise SteamZeroError(
                    "E-API-SCHEMA",
                    detail="consent.scope precisa ser monitor, window ou virtual",
                )
            if not isinstance(audio, bool):
                raise SteamZeroError("E-API-SCHEMA", detail="consent.audio precisa ser booleano")
            return self._dashboard().cast_start(
                receiver_id,
                profile_id=profile or "balanced",
                mode=mode or "game",
                consent=CaptureConsent(granted=True, scope=scope, audio=audio),
            )
        if path == "/cast/stop":
            return self._dashboard().cast_stop()
        # Importação de tema de terceiros. `inspect` é leitura e vem antes de
        # `apply` de propósito: a conversão não é fiel por construção, e o
        # usuário precisa ver `isMonochrome` e `unsupportedSlots` ANTES de
        # importar, não depois de olhar um tema cinza e não entender por quê.
        if path == "/theme/import/package/inspect":
            return self._dashboard().theme_import_zip_inspect(
                self._required_string(payload, "source"),
            )
        if path == "/theme/import/package/apply":
            # `overwrite` é explícito e falso por omissão: importar um tema cujo
            # id já existe SOBRESCREVE o instalado, e isso não pode acontecer
            # por omissão de campo.
            return self._dashboard().theme_import_zip_apply(
                self._required_string(payload, "source"),
                overwrite=payload.get("overwrite") is True,
                as_copy=payload.get("asCopy") is True,
            )
        if path == "/theme/catalog/list":
            return self._dashboard().theme_catalog_list()
        if path == "/theme/catalog/install":
            # `overwrite` explícito e falso por omissão: reinstalar por cima de
            # um tema já presente não pode acontecer por campo ausente.
            return self._dashboard().theme_catalog_install(
                self._required_string(payload, "themeId"),
                overwrite=payload.get("overwrite") is True,
            )
        if path == "/theme/catalog/rollback":
            return self._dashboard().theme_catalog_rollback(
                self._required_string(payload, "themeId"),
                self._required_string(payload, "operationId"),
                additional_consumers=self._control_server.journey_studio.theme_consumers,
            )
        if path == "/theme/catalog/uninstall":
            return self._dashboard().theme_catalog_uninstall(
                self._required_string(payload, "themeId"),
                additional_consumers=self._control_server.journey_studio.theme_consumers,
            )
        if path == "/theme/store/gc":
            # `apply` explícito: a prévia é o padrão, e apagar blob do usuário
            # exige pedido, não omissão.
            return self._dashboard().theme_store_gc(apply=payload.get("apply") is True)
        if path == "/theme/scene/render":
            # Seleção por campo nomeado, nunca posicional: trocar variante por
            # esquema de cor compilaria um tema diferente sem erro nenhum.
            return self._dashboard().theme_scene_render(
                self._required_string(payload, "themeId"),
                system_id=payload.get("systemId") or None,
                variant=str(payload.get("variant") or ""),
                color_scheme=str(payload.get("colorScheme") or ""),
                font_size=str(payload.get("fontSize") or ""),
                aspect_ratio=str(payload.get("aspectRatio") or ""),
                synthetic=payload.get("synthetic") is True,
            )
        if path == "/theme/scene/render-imported":
            return self._dashboard().theme_imported_scene_render(
                self._required_string(payload, "sceneId"),
                synthetic=payload.get("synthetic") is not False,
            )
        if path == "/theme/import/esde/inspect":
            return self._dashboard().theme_import_esde_inspect(
                self._required_string(payload, "source"),
            )
        if path == "/theme/import/esde/apply":
            return self._dashboard().theme_import_esde_apply(
                self._required_string(payload, "source"),
                self._required_string(payload, "scheme"),
                self._required_string(payload, "name"),
            )
        if path == "/theme/import/retrofe/inspect":
            return self._dashboard().theme_import_retrofe_inspect(
                self._required_string(payload, "source"),
            )
        if path == "/theme/import/retrofe/apply":
            return self._dashboard().theme_import_retrofe_apply(
                self._required_string(payload, "source"),
                self._required_string(payload, "layout"),
                self._required_string(payload, "sceneId"),
                self._required_string(payload, "name"),
                self._required_string(payload, "author"),
                self._required_string(payload, "license"),
                overwrite=payload.get("overwrite") is True,
            )
        if path == "/theme/editor/create":
            return self._dashboard().editor_create(
                self._required_string(payload, "name"),
                str(payload.get("extends", "org.steamzero.default")),
            )
        if path == "/theme/editor/set-tokens":
            return self._dashboard().editor_set_tokens(
                self._required_string(payload, "sessionId"),
                self._required_string(payload, "category"),
                self._required_dict(payload, "values"),
            )
        if path == "/theme/editor/set-metadata":
            return self._dashboard().editor_set_metadata(
                self._required_string(payload, "sessionId"),
                self._required_string(payload, "field"),
                payload.get("value"),
            )
        if path == "/theme/editor/create-layout":
            return self._dashboard().editor_create_layout(
                self._required_string(payload, "sessionId"),
                self._required_string(payload, "layoutId"),
                self._required_string(payload, "kind"),
                self._required_string(payload, "templateKind"),
            )
        if path == "/theme/editor/sources":
            return self._dashboard().editor_sources(self._required_string(payload, "sessionId"))
        if path == "/theme/editor/source-assignment/targets":
            return self._editor_source_assignment("targets", payload)
        if path == "/theme/editor/source-assignment/plan":
            return self._editor_source_assignment("plan", payload)
        if path == "/theme/editor/source-assignment/apply":
            return self._editor_source_assignment("apply", payload)
        if path == "/theme/editor/set-source":
            return self._dashboard().editor_set_source(
                self._required_string(payload, "sessionId"),
                self._required_string(payload, "slot"),
                self._required_string(payload, "digest"),
            )
        if path == "/theme/editor/preserve-source":
            return self._dashboard().editor_preserve_source(
                self._required_string(payload, "sessionId"),
                self._required_string(payload, "slot"),
                self._required_string(payload, "source"),
                self._required_string(payload, "license"),
                str(payload.get("origin", "")),
                str(payload.get("attribution", "")),
            )
        if path == "/theme/editor/set-layout":
            return self._dashboard().editor_set_layout(
                self._required_string(payload, "sessionId"),
                self._required_string(payload, "layoutId"),
                self._required_string(payload, "field"),
                payload.get("value"),
            )
        if path == "/theme/editor/set-media-recipe":
            return self._dashboard().editor_set_media_recipe(
                self._required_string(payload, "sessionId"),
                self._required_string(payload, "role"),
                self._required_string(payload, "field"),
                payload.get("value"),
            )
        if path == "/theme/editor/set-bezel":
            return self._dashboard().editor_set_bezel(
                self._required_string(payload, "sessionId"),
                self._required_string(payload, "source"),
            )
        if path == "/theme/editor/edit-asset-recipe":
            raw_index = payload.get("index")
            raw_to_index = payload.get("toIndex")
            return self._dashboard().editor_edit_asset_recipe(
                self._required_string(payload, "sessionId"),
                self._required_string(payload, "op"),
                recipe=self._optional_string(payload, "recipe"),
                source_slot=self._optional_string(payload, "sourceSlot"),
                name=self._optional_string(payload, "name"),
                node_type=self._optional_string(payload, "nodeType"),
                index=(
                    raw_index
                    if isinstance(raw_index, int) and not isinstance(raw_index, bool)
                    else None
                ),
                to_index=(
                    raw_to_index
                    if isinstance(raw_to_index, int) and not isinstance(raw_to_index, bool)
                    else None
                ),
                field_name=self._optional_string(payload, "field"),
                value=payload.get("value"),
                profile_type=self._optional_string(payload, "profileType"),
                tier=self._optional_string(payload, "tier"),
                breakpoint_id=self._optional_string(payload, "breakpointId"),
                priority=self._optional_integer(payload, "priority"),
                min_width=self._optional_integer(payload, "minWidth"),
                max_width=self._optional_integer(payload, "maxWidth"),
                min_height=self._optional_integer(payload, "minHeight"),
                max_height=self._optional_integer(payload, "maxHeight"),
            )
        if path == "/theme/editor/edit-effect":
            raw_index = payload.get("index")
            return self._dashboard().editor_edit_effect(
                self._required_string(payload, "sessionId"),
                self._required_string(payload, "stack"),
                self._required_string(payload, "op"),
                index=raw_index if isinstance(raw_index, int) else None,
                effect_type=payload.get("effectType")
                if isinstance(payload.get("effectType"), str)
                else None,
                param=payload.get("param") if isinstance(payload.get("param"), str) else None,
                value=payload.get("value"),
            )
        if path == "/theme/editor/edit-motion":
            raw_index = payload.get("index")
            raw_field = payload.get("field")
            return self._dashboard().editor_edit_motion(
                self._required_string(payload, "sessionId"),
                self._required_string(payload, "op"),
                timeline=self._required_string(payload, "timeline"),
                index=raw_index if isinstance(raw_index, int) else None,
                field=raw_field if isinstance(raw_field, str) else None,
                value=payload.get("value"),
            )
        if path == "/theme/editor/edit-binding":
            raw_binding = payload.get("binding")
            return self._dashboard().editor_edit_binding(
                self._required_string(payload, "sessionId"),
                self._required_string(payload, "layoutId"),
                self._required_string(payload, "prop"),
                binding=raw_binding if isinstance(raw_binding, str) else None,
                fallback=payload.get("fallback"),
            )
        if path == "/theme/editor/undo":
            return self._dashboard().editor_undo(self._required_string(payload, "sessionId"))
        if path == "/theme/editor/redo":
            return self._dashboard().editor_redo(self._required_string(payload, "sessionId"))
        if path == "/theme/editor/preview":
            sid = self._required_string(payload, "sessionId")
            hc = bool(payload.get("highContrast", False))
            rm = bool(payload.get("reducedMotion", False))
            raw_tier = payload.get("performanceTier")
            if raw_tier is not None and not isinstance(raw_tier, str):
                raise SteamZeroError("E-API-SCHEMA", detail="performanceTier precisa ser texto")
            return self._dashboard().editor_preview(
                sid,
                high_contrast=hc,
                reduced_motion=rm,
                performance_tier=raw_tier or None,
                viewport_width=self._optional_integer(payload, "viewportWidth"),
                viewport_height=self._optional_integer(payload, "viewportHeight"),
            )
        if path == "/theme/editor/save":
            return self._dashboard().editor_save(
                self._required_string(payload, "sessionId"),
                overwrite=bool(payload.get("overwrite", False)),
            )
        if path == "/theme/editor/export":
            return self._dashboard().plan_theme_export(
                self._required_string(payload, "sessionId"),
                Path(self._required_string(payload, "destination")),
            )
        if path == "/theme/editor/export/apply":
            return self._dashboard().apply_theme_export(
                self._required_string(payload, "planId"),
                self._required_string(payload, "confirmToken"),
            )
        if path == "/theme/editor/cancel":
            return self._dashboard().editor_cancel(
                self._required_string(payload, "sessionId"),
            )
        if path == "/journey/studio/create":
            self._require_exact_keys(payload, {"name"}, optional={"template"})
            name = self._required_string(payload, "name")
            if len(name) > 128:
                raise SteamZeroError("E-API-SCHEMA", detail="nome da jornada excede 128 caracteres")
            template = payload.get("template", "blank")
            if template not in JOURNEY_TEMPLATES:
                raise SteamZeroError("E-API-SCHEMA", detail="modelo de jornada desconhecido")
            return self._control_server.journey_studio.create(name=name, template=template)
        if path == "/journey/studio/load":
            self._require_exact_keys(payload, {"journeyId"})
            return self._control_server.journey_studio.load(
                self._required_string(payload, "journeyId")
            )
        if path == "/journey/studio/transact":
            self._require_exact_keys(payload, {"operation", "payload"})
            operation = self._required_string(payload, "operation")
            edit_payload = self._required_dict(payload, "payload")
            self._require_exact_keys(
                edit_payload,
                {"sessionId", "expectedGeneration"},
                optional=_JOURNEY_OPERATION_FIELDS.get(operation, (frozenset(), frozenset()))[0]
                | _JOURNEY_OPERATION_FIELDS.get(operation, (frozenset(), frozenset()))[1],
            )
            generation = edit_payload.get("expectedGeneration")
            if not isinstance(generation, int) or isinstance(generation, bool) or generation < 0:
                raise SteamZeroError("E-API-SCHEMA", detail="expectedGeneration inválida")
            session_id = self._required_string(edit_payload, "sessionId")
            operation_fields = _JOURNEY_OPERATION_FIELDS.get(operation)
            if operation_fields is None:
                raise SteamZeroError("E-API-SCHEMA", detail="operação de Jornada não allowlisted")
            operation_payload = {
                key: value
                for key, value in edit_payload.items()
                if key not in {"sessionId", "expectedGeneration"}
            }
            self._validate_journey_operation(operation, operation_payload)
            try:
                return self._control_server.journey_studio.transact(
                    session_id,
                    operation,
                    operation_payload,
                    expected_generation=generation,
                )
            except ValidationError as exc:
                raise SteamZeroError(
                    "E-API-SCHEMA", detail="documento da Jornada viola o schema público"
                ) from exc
            except ValueError as exc:
                # D-25 (Tarefa 11): toda recusa do editor de aparência é um
                # refusal estruturado que declara "nenhuma mudança foi feita".
                # transact só muta depois do parse bem-sucedido do candidato,
                # então a garantia é real: documento, dirty flag e histórico
                # permanecem intactos.
                raise SteamZeroError(
                    "E-API-SCHEMA", detail=f"{exc}; nenhuma mudança foi feita"
                ) from exc
        if path == "/studio/scene/create":
            return self._scene_studio_route("create", payload)
        if path == "/studio/scene/load":
            return self._scene_studio_route("load", payload)
        if path == "/studio/scene/list":
            return self._scene_studio_route("list", payload)
        if path == "/studio/scene/import-media":
            return self._scene_studio_route("import-media", payload)
        if path == "/studio/scene/restore-media":
            return self._scene_studio_route("restore-media", payload)
        if path == "/studio/scene/transact":
            return self._scene_studio_route("transact", payload)
        if path == "/studio/scene/save":
            return self._scene_studio_route("save", payload)
        if path == "/journey/studio/removal-impact":
            self._require_exact_keys(payload, {"sessionId", "menuId"})
            try:
                return self._control_server.journey_studio.removal_impact(
                    self._required_string(payload, "sessionId"),
                    self._required_string(payload, "menuId"),
                )
            except ValueError as exc:
                raise SteamZeroError("E-API-SCHEMA", detail=str(exc)) from exc
        if path == "/journey/studio/natures":
            self._require_exact_keys(payload, set())
            return {"natures": self._control_server.journey_studio.natures()}
        if path == "/journey/studio/save":
            self._require_exact_keys(payload, {"sessionId", "overwrite"})
            overwrite = payload.get("overwrite")
            if not isinstance(overwrite, bool):
                raise SteamZeroError("E-API-SCHEMA", detail="overwrite precisa ser booleano")
            return self._control_server.journey_studio.save(
                self._required_string(payload, "sessionId"), overwrite=overwrite
            )
        if path == "/journey/studio/activate":
            self._require_exact_keys(
                payload, {"sessionId", "expectedGeneration"}, optional={"launchOnStart"}
            )
            launch_on_start = payload.get("launchOnStart")
            if "launchOnStart" in payload and not isinstance(launch_on_start, bool):
                raise SteamZeroError("E-API-SCHEMA", detail="launchOnStart precisa ser booleano")
            expected_generation = payload.get("expectedGeneration")
            if (
                not isinstance(expected_generation, int)
                or isinstance(expected_generation, bool)
                or expected_generation < 0
            ):
                raise SteamZeroError("E-API-SCHEMA", detail="expectedGeneration inválida")
            models = self._refresh_journey_read_models()
            published = {
                model_id: model["fields"]
                for model_id, model in models.items()
                if isinstance(model.get("fields"), Mapping)
            }
            return self._control_server.journey_studio.activate(
                self._required_string(payload, "sessionId"),
                expected_generation=expected_generation,
                published_read_models=published,
                launch_on_start=launch_on_start,
            )
        if path == "/journey/studio/preview":
            self._require_exact_keys(
                payload,
                {"sessionId", "menuId"},
                optional={"contextFilters"},
            )
            session_id = self._required_string(payload, "sessionId")
            menu_id = self._required_string(payload, "menuId")
            context_filters = payload.get("contextFilters", {})
            if not isinstance(context_filters, dict) or any(
                not isinstance(key, str)
                or not key
                or not (
                    value is None
                    or isinstance(value, str | int | bool)
                    or (isinstance(value, float) and math.isfinite(value))
                )
                for key, value in context_filters.items()
            ):
                raise SteamZeroError(
                    "E-API-SCHEMA", detail="contextFilters deve conter campos e valores escalares"
                )
            result, _session, _menu, _model = self._journey_preview_query(
                session_id, menu_id, context_filters=context_filters
            )
            return result
        if path == "/journey/studio/stage-preview":
            from steamzero.adapters.journey_stage_preview import preview_session_stage

            self._require_exact_keys(payload, {"sessionId", "stageId", "expectedGeneration"})
            session_id = self._required_string(payload, "sessionId")
            stage_id = self._required_string(payload, "stageId")
            generation = payload["expectedGeneration"]
            studio = self._control_server.journey_studio
            snapshot = studio.snapshot(session_id)
            if type(generation) is not int or snapshot["generation"] != generation:
                raise SteamZeroError("E-API-SCHEMA", detail="A Jornada mudou. Atualize a prévia.")
            result = preview_session_stage(
                snapshot["document"], stage_id, self._control_server.scene_studio.root
            )
            if studio.snapshot(session_id)["generation"] != generation:
                raise SteamZeroError("E-API-SCHEMA", detail="A Jornada mudou. Atualize a prévia.")
            return result
        if path == "/journey/studio/engine-preview":
            self._require_exact_keys(payload, {"sessionId", "menuId", "expectedGeneration"})
            session_id = self._required_string(payload, "sessionId")
            menu_id = self._required_string(payload, "menuId")
            expected_generation = payload.get("expectedGeneration")
            if (
                not isinstance(expected_generation, int)
                or isinstance(expected_generation, bool)
                or expected_generation < 0
            ):
                raise SteamZeroError("E-API-SCHEMA", detail="expectedGeneration inválida")
            journey = self._control_server.journey_studio.snapshot(session_id)
            if journey["generation"] != expected_generation:
                raise SteamZeroError(
                    "E-API-SCHEMA", detail="a jornada mudou; atualize antes de pré-visualizar"
                )
            query, _session, menu, model = self._journey_preview_query(session_id, menu_id)
            if self._control_server.journey_studio.snapshot(session_id)["generation"] != (
                expected_generation
            ):
                raise SteamZeroError(
                    "E-API-SCHEMA", detail="a jornada mudou durante a pré-visualização"
                )
            public_fields = model.get("fields")
            rows = query.get("rows")
            if not isinstance(public_fields, Mapping) or not isinstance(rows, list):
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail="a projeção pública da Jornada está inválida"
                )
            engine_rows = [
                {key: value for key, value in row.items() if key in public_fields}
                for row in rows
                if isinstance(row, Mapping)
            ]
            theme_read_model = {
                "context": {"items": engine_rows},
                "preview": {"items": engine_rows},
            }
            appearance = menu.get("appearance")
            imported_preview = None
            imported_states: dict[str, str] = {}
            if isinstance(appearance, Mapping) and appearance.get("mode") == "imported-scene":
                from steamzero.domain.theme_scene import resolve_journey_imported_scene

                scene_id = str(appearance["sceneId"])
                imported_preview = resolve_journey_imported_scene(scene_id)
                imported_states[scene_id] = imported_preview["state"]
            elif isinstance(appearance, Mapping) and appearance.get("mode") == "authored-scene":
                # Same key and same preview contract as imported scenes: the
                # panel draws it with the shared scene renderer, from the
                # saved revision the Launcher also reads.
                from steamzero.adapters.scene_studio import resolve_journey_authored_scene
                from steamzero.domain.experience_journey import scene_reference_key

                imported_preview = resolve_journey_authored_scene(
                    str(appearance["projectId"]),
                    str(appearance["sceneId"]),
                    root=self._control_server.scene_studio.root,
                )
                imported_states[str(scene_reference_key(appearance))] = imported_preview["state"]
            declared_theme_id = (
                str(appearance.get("themeId"))
                if isinstance(appearance, Mapping)
                and appearance.get("mode") == "custom"
                and isinstance(appearance.get("themeId"), str)
                else ""
            )
            xml_preview = (
                resolve_journey_esde_scene(declared_theme_id) if declared_theme_id else None
            )
            has_xml_scene = xml_preview is not None and xml_preview["scene"] is not None
            if has_xml_scene:
                imported_preview = xml_preview
            # O resolver só produz sourceThemeId "org.steamzero.aura" quando a
            # etapa usada declara o modo "inherit-aura"; é exatamente essa a
            # condição para abrir o AURA empacotado abaixo.
            inherits_aura = (
                isinstance(appearance, Mapping) and appearance.get("mode") == "inherit-aura"
            )
            dashboard = self._dashboard()
            theme_session_ids: list[str] = []
            try:
                with self._control_server._journey_theme_lock:
                    loaded_by_theme: dict[str, Mapping[str, Any]] = {}
                    manifests: dict[str, dict[str, Any]] = {}
                    aura_id = "org.steamzero.default"
                    loaded_aura = dashboard.editor_load(aura_id)
                    if not isinstance(loaded_aura, Mapping):
                        raise SteamZeroError(
                            "E-COMPONENT-DEGRADED", detail="Theme Engine não abriu o tema AURA"
                        )
                    aura_session_id = str(loaded_aura.get("sessionId") or "")
                    if aura_session_id:
                        theme_session_ids.append(aura_session_id)
                    aura_manifest = loaded_aura.get("manifest")
                    if not isinstance(aura_manifest, Mapping):
                        raise SteamZeroError(
                            "E-COMPONENT-DEGRADED",
                            detail="Theme Engine devolveu o manifesto AURA inválido",
                        )
                    loaded_by_theme[aura_id] = loaded_aura
                    manifests[aura_id] = _effective_theme_coverage_manifest(loaded_aura)

                    # D-06 (Tarefa 11, limpeza 11d): a prévia só abre o AURA
                    # empacotado org.steamzero.aura quando a cobertura resolve
                    # para herança explícita (modo "inherit-aura"), para que
                    # loaded_by_theme contenha o id que o resolver produz. Menus
                    # puramente custom ou de herança implícita ficam na base
                    # org.steamzero.default e não abrem sessão extra no Theme
                    # Engine. Se o pacote estiver ausente do catálogo o load
                    # resultante falha adiante em E-COMPONENT-DEGRADED; o default
                    # não cobre essa etapa.
                    inherited_aura_id = "org.steamzero.aura"
                    if inherits_aura:
                        try:
                            loaded_inherited = dashboard.editor_load(inherited_aura_id)
                        except SteamZeroError as exc:
                            if exc.code != "E-THEME-NOT-FOUND":
                                raise
                        else:
                            if not isinstance(loaded_inherited, Mapping):
                                raise SteamZeroError(
                                    "E-COMPONENT-DEGRADED",
                                    detail="Theme Engine não abriu o tema AURA empacotado",
                                )
                            inherited_session_id = str(loaded_inherited.get("sessionId") or "")
                            if inherited_session_id:
                                theme_session_ids.append(inherited_session_id)
                            inherited_manifest = loaded_inherited.get("manifest")
                            if not isinstance(inherited_manifest, Mapping):
                                raise SteamZeroError(
                                    "E-COMPONENT-DEGRADED",
                                    detail="Theme Engine devolveu o manifesto do AURA "
                                    "empacotado inválido",
                                )
                            loaded_by_theme[inherited_aura_id] = loaded_inherited
                            manifests[inherited_aura_id] = _effective_theme_coverage_manifest(
                                loaded_inherited
                            )

                    if (
                        declared_theme_id
                        and declared_theme_id != aura_id
                        and declared_theme_id not in loaded_by_theme
                    ):
                        loaded_custom = None
                        if has_xml_scene and xml_preview is not None:
                            # XML assets are digest records. The fallback native
                            # canvas uses AURA while the XML scene uses the renderer.
                            loaded_by_theme[declared_theme_id] = loaded_aura
                            manifests[declared_theme_id] = {"version": xml_preview["version"]}
                        else:
                            try:
                                loaded_custom = dashboard.editor_load(declared_theme_id)
                            except SteamZeroError as exc:
                                if exc.code != "E-THEME-NOT-FOUND":
                                    raise
                        if loaded_custom is not None:
                            if not isinstance(loaded_custom, Mapping):
                                raise SteamZeroError(
                                    "E-COMPONENT-DEGRADED",
                                    detail="Theme Engine não abriu o tema selecionado",
                                )
                            custom_session_id = str(loaded_custom.get("sessionId") or "")
                            if custom_session_id:
                                theme_session_ids.append(custom_session_id)
                            custom_manifest = loaded_custom.get("manifest")
                            if isinstance(custom_manifest, Mapping):
                                loaded_by_theme[declared_theme_id] = loaded_custom
                                manifests[declared_theme_id] = _effective_theme_coverage_manifest(
                                    loaded_custom
                                )

                    coverage = self._control_server.journey_studio.coverage(
                        session_id,
                        used_stages=[f"menu:{menu_id}"],
                        themes=manifests,
                        aura_version=str(aura_manifest.get("version") or "unknown"),
                        imported_scenes=imported_states,
                    )
                    coverage_stage = coverage["stages"][0]
                    theme_id = str(coverage_stage.get("sourceThemeId") or aura_id)
                    resolution_state = str(coverage_stage.get("appearance") or "unknown")
                    resolution_diagnostic = ""
                    if imported_preview is not None:
                        resolution_diagnostic = imported_preview["diagnostic"]
                    elif resolution_state == "missing-reference":
                        resolution_diagnostic = (
                            f"O tema {declared_theme_id} não está disponível; "
                            "a prévia usa AURA para esta etapa."
                        )
                    elif resolution_state == "incompatible":
                        missing = coverage_stage.get("missingSceneElements", [])
                        detail = ", ".join(str(value) for value in missing)
                        resolution_diagnostic = (
                            f"O tema {declared_theme_id} não cobre esta etapa; "
                            f"a prévia usa AURA{(': ' + detail) if detail else ''}."
                        )
                    loaded_theme = loaded_by_theme.get(theme_id)
                    if loaded_theme is None:
                        raise SteamZeroError(
                            "E-COMPONENT-DEGRADED",
                            detail=f"Theme Engine não abriu o tema resolvido: {theme_id}",
                        )
                    theme_session_id = str(loaded_theme.get("sessionId") or "")
                    if not theme_session_id:
                        raise SteamZeroError(
                            "E-COMPONENT-DEGRADED",
                            detail="Theme Engine não abriu uma sessão de leitura",
                        )
                    theme_preview = dashboard.editor_preview(
                        theme_session_id,
                        scene_layout_read_model=theme_read_model,
                    )
                    manifest = loaded_theme.get("manifest")
                    declared = loaded_theme.get("declared")
                    preview = theme_preview.get("preview")
                    if not isinstance(manifest, Mapping) or not isinstance(declared, Mapping):
                        raise SteamZeroError(
                            "E-COMPONENT-DEGRADED",
                            detail="Theme Engine devolveu uma declaração inválida",
                        )
                    if not isinstance(preview, Mapping):
                        raise SteamZeroError(
                            "E-COMPONENT-DEGRADED",
                            detail="Theme Engine não materializou a pré-visualização",
                        )
                    return {
                        "journeyGeneration": expected_generation,
                        "query": query,
                        "themeId": theme_id,
                        "declaredThemeId": declared_theme_id or None,
                        "themeResolutionState": resolution_state,
                        "themeResolutionDiagnostic": resolution_diagnostic,
                        "coverage": coverage,
                        "manifest": dict(manifest),
                        "declared": dict(declared),
                        "preview": dict(preview),
                        **(
                            {"importedScenePreview": imported_preview}
                            if imported_preview is not None
                            else {}
                        ),
                    }
            finally:
                for theme_session_id in theme_session_ids:
                    with contextlib.suppress(SteamZeroError, OSError, ValueError):
                        dashboard.editor_cancel(theme_session_id)
        if path == "/journey/studio/coverage":
            self._require_exact_keys(payload, {"sessionId", "usedStages"})
            session_id = self._required_string(payload, "sessionId")
            used_stages = payload.get("usedStages")
            if not isinstance(used_stages, list) or not all(
                isinstance(value, str) and value for value in used_stages
            ):
                raise SteamZeroError("E-API-SCHEMA", detail="usedStages deve ser lista de IDs")
            session = self._control_server.journey_studio.snapshot(session_id)
            document = session["document"]
            # D-06 (Tarefa 11): o AURA empacotado também é lido para que a
            # cobertura reporte versão/cor/procedência iguais ao manifesto
            # carregado nas etapas com herança explícita.
            theme_ids = {"org.steamzero.default", "org.steamzero.aura"}
            scene_ids: set[str] = set()
            requested_stages = set(used_stages)
            for menu in document.get("menus", []):
                appearance = menu.get("appearance", {})
                if appearance.get("mode") == "custom" and isinstance(
                    appearance.get("themeId"), str
                ):
                    theme_ids.add(appearance["themeId"])
                elif appearance.get("mode") in ("imported-scene", "authored-scene") and (
                    f"menu:{menu['id']}" in requested_stages
                ):
                    from steamzero.domain.experience_journey import scene_reference_key

                    scene_ids.add(str(scene_reference_key(appearance)))
            for stage in document.get("sessionStages", []):
                appearance = stage.get("appearance", {})
                if appearance.get("mode") == "custom" and isinstance(
                    appearance.get("themeId"), str
                ):
                    theme_ids.add(appearance["themeId"])
            themes: dict[str, dict[str, Any]] = {}
            versions: dict[str, str] = {}
            dashboard = self._dashboard()
            with self._control_server._journey_theme_lock:
                for entry in dashboard.theme_list():
                    if isinstance(entry, Mapping) and isinstance(entry.get("id"), str):
                        versions[str(entry["id"])] = str(entry.get("version") or "unknown")
                for theme_id in sorted(theme_ids):
                    session_id_for_theme = ""
                    try:
                        loaded = dashboard.editor_load(theme_id)
                        session_id_for_theme = str(loaded.get("sessionId") or "")
                        candidate = loaded.get("manifest")
                        if isinstance(candidate, Mapping):
                            themes[theme_id] = _effective_theme_coverage_manifest(loaded)
                    except (SteamZeroError, OSError, ValueError):
                        pass
                    finally:
                        if session_id_for_theme:
                            with contextlib.suppress(SteamZeroError, OSError, ValueError):
                                dashboard.editor_cancel(session_id_for_theme)
            aura_version = str(
                themes.get("org.steamzero.default", {}).get(
                    "version", versions.get("org.steamzero.default", "unknown")
                )
            )
            result = self._control_server.journey_studio.coverage(
                session_id,
                used_stages=used_stages,
                themes=themes,
                aura_version=aura_version,
                imported_scenes=self._journey_imported_scene_states(scene_ids),
                operation_requirements={
                    "gameplay": ["launch"],
                    "entryFade": ["launch"],
                    "pause": ["pause", "resume"],
                    "saves": ["saveState", "loadState"],
                    "bezel": ["bezel"],
                    "exitFade": ["exit"],
                },
            )
            result["operationalSource"] = {
                "state": "unknown",
                "detail": (
                    "A bridge desta sessão ainda não recebe as capabilities do adapter de jogo; "
                    "a aparência resolvida não habilita launch, pausa, saves, bezel ou saída."
                ),
            }
            return result
        if path == "/journey/studio/import":
            self._require_exact_keys(payload, {"source", "copyName"})
            source = Path(self._required_string(payload, "source"))
            if not source.is_absolute():
                raise SteamZeroError(
                    "E-CONTENT-UNSAFE-PATH", detail="origem do pacote precisa ser absoluta"
                )
            copy_name = self._required_string(payload, "copyName")
            if len(copy_name) > 128:
                raise SteamZeroError("E-API-SCHEMA", detail="nome da cópia excede 128 caracteres")
            imported = self._control_server.journey_studio.import_file(source, copy_name=copy_name)
            themes = {
                str(theme.get("id")): theme
                for theme in self._dashboard().theme_list()
                if isinstance(theme, Mapping) and isinstance(theme.get("id"), str)
            }
            dependencies = imported.get("dependencies", [])
            for dependency in dependencies:
                if not isinstance(dependency, dict):
                    continue
                theme = themes.get(str(dependency.get("themeId", "")))
                if theme is None:
                    dependency.update({"state": "missing", "installedVersion": None})
                else:
                    dependency.update(
                        {
                            "state": "available-unpinned",
                            "installedVersion": theme.get("version"),
                        }
                    )
            return imported
        if path == "/journey/studio/export/prepare":
            self._require_exact_keys(payload, {"sessionId", "destination"})
            destination = Path(self._required_string(payload, "destination"))
            if not destination.is_absolute():
                raise SteamZeroError("E-CONTENT-UNSAFE-PATH", detail="destino precisa ser absoluto")
            if destination.suffix.casefold() != ".zip":
                raise SteamZeroError("E-API-SCHEMA", detail="destino precisa terminar em .zip")
            if not destination.parent.is_dir() or destination.is_symlink():
                raise SteamZeroError(
                    "E-CONTENT-UNSAFE-PATH", detail="destino de exportação inválido"
                )
            if destination.exists() and not destination.is_file():
                raise SteamZeroError(
                    "E-CONTENT-UNSAFE-PATH", detail="destino não é arquivo regular"
                )
            try:
                bundle, contents, dependencies = self._control_server.journey_studio.export_package(
                    self._required_string(payload, "sessionId")
                )
            except FileNotFoundError as exc:
                raise SteamZeroError(
                    "E-API-SCHEMA",
                    detail="salve os projetos e reconecte os originais antes de exportar",
                ) from exc
            plan = transaction.plan_write_files(
                {destination: bundle}, root=destination.parent, kind="journey.studio.export"
            )
            return {
                **plan.to_dict(),
                "filename": destination.name,
                "size": len(bundle),
                "packageContents": contents,
                "packageDependencies": dependencies,
                "dependenciesIncluded": any(item["state"] == "included" for item in dependencies),
            }
        if path == "/journey/studio/export/apply":
            self._require_exact_keys(payload, {"planId", "confirmToken"})
            plan_id = self._required_string(payload, "planId")
            plan = transaction.load_plan(plan_id)
            if plan.kind != "journey.studio.export":
                raise SteamZeroError("E-TX-STALE-PLAN", detail="plano não exporta uma jornada")
            apply_result = transaction.apply(
                plan_id, self._required_string(payload, "confirmToken")
            )
            return {"status": apply_result.status, "operationId": apply_result.operation_id}
        if path == "/journey/studio/undo":
            self._require_exact_keys(payload, {"sessionId"})
            return self._control_server.journey_studio.undo(
                self._required_string(payload, "sessionId")
            )
        if path == "/journey/studio/redo":
            self._require_exact_keys(payload, {"sessionId"})
            return self._control_server.journey_studio.redo(
                self._required_string(payload, "sessionId")
            )
        if path == "/theme/apply":
            return self._dashboard().plan_theme_apply(self._required_string(payload, "themeId"))
        if path == "/theme/apply/confirm":
            return self._dashboard().apply_theme_preference(
                self._required_string(payload, "planId"),
                self._required_string(payload, "confirmToken"),
            )
        if path == "/theme/apply/rollback":
            return self._dashboard().rollback_theme(self._required_string(payload, "operationId"))
        raise SteamZeroError("E-API-UNKNOWN-ACTION", detail=f"ação não permitida: {path}")

    def _editor_source_assignment(self, step: str, payload: dict[str, Any]) -> dict[str, Any]:
        from steamzero.adapters.launcher_catalog import catalog_games
        from steamzero.domain.media_registry import (
            IMAGE_ASSIGNMENT_KINDS,
            MediaMasterEntry,
            MediaRegistry,
        )
        from steamzero.launcher.app import _read_library_payload

        keys = {"sessionId"}
        if step != "targets":
            keys.update({"gameId", "platformId"})
            keys.update({"role", "digest"} if step == "plan" else {"planId", "confirmToken"})
        self._require_exact_keys(payload, keys)
        session_id = self._required_string(payload, "sessionId")
        self._dashboard().editor_preview(session_id, high_contrast=False, reduced_motion=False)
        catalog = _media_assignment_catalog()
        if step == "targets":
            return {
                "games": [
                    {
                        "gameId": row["id"],
                        "platformId": row["platformId"],
                        "title": row["title"],
                        "platformName": row.get("platformLabel", row["platformId"]),
                    }
                    for row in catalog.values()
                ],
                "roles": list(IMAGE_ASSIGNMENT_KINDS),
            }
        game_id = self._required_string(payload, "gameId")
        platform = self._required_string(payload, "platformId")
        row = catalog.get(game_id)
        if row is None or row["platformId"] != platform:
            raise SteamZeroError("E-TX-STALE-PLAN", detail="jogo ou plataforma fora da biblioteca")
        identity: Mapping[str, Any] = {}
        if row["source"] == "emulation":
            records, _ = _read_library_payload(None)
            matching = [record for record in records if record.get("id") == game_id]
            current = catalog_games(matching)
            if len(matching) != 1 or len(current) != 1 or current[0].platform != platform:
                raise SteamZeroError("E-TX-STALE-PLAN", detail="identidade do jogo mudou")
            identity = matching[0]
        title_id = identity.get("titleId")
        fingerprint = identity.get("fingerprint")
        game = MediaMasterEntry(
            game_id,
            title_id if isinstance(title_id, str) else "",
            fingerprint if isinstance(fingerprint, str) else "",
            row["title"],
            platform,
            steam_appid=int(game_id)
            if row["source"] == "steam"
            and game_id.isascii()
            and game_id.isdecimal()
            and len(game_id) <= 10
            else None,
        )
        root = paths.media_dir()
        if step == "plan":
            plan, replacing = MediaRegistry.plan_source_assignment(
                root,
                game,
                self._required_string(payload, "role"),
                self._required_string(payload, "digest"),
                session_id=session_id,
            )
            if plan is None:
                return {"status": "unchanged"}
            return {
                "status": "ready",
                "planId": plan.plan_id,
                "confirmToken": plan.confirm_token,
                "replacing": replacing,
                "title": game.canonical_name,
            }
        plan = transaction.load_plan(self._required_string(payload, "planId"))
        result = MediaRegistry.apply_source_assignment(
            root,
            plan,
            self._required_string(payload, "confirmToken"),
            game,
            session_id=session_id,
        )
        return {"status": result.status, "operationId": result.operation_id}

    _SESSION_TARGETS = frozenset({"steam", "gamepadui"})

    def _session_select(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Retorno confirmado ao Game Mode: plano + token antes de encerrar a sessão."""
        target = str(payload.get("target", "steam"))
        if target not in self._SESSION_TARGETS:
            raise SteamZeroError(
                "E-API-SCHEMA", detail=f"destino de sessão não permitido: {target}"
            )
        plan_id = payload.get("planId")
        confirm = payload.get("confirmToken")
        plans = self._control_server.session_plans
        if not plan_id or not confirm:
            status = session_readiness()
            if status.get("state") != "ready":
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED",
                    detail=str(status.get("statusLabel", "Game Mode indisponível")),
                )
            new_plan_id = secrets.token_urlsafe(8)
            token = secrets.token_urlsafe(16)
            plans.clear()
            plans[new_plan_id] = (token, target)
            return {
                "planId": new_plan_id,
                "confirmToken": token,
                "target": target,
                "readiness": status,
            }
        stored = plans.pop(str(plan_id), None)
        if stored is None or not secrets.compare_digest(stored[0], str(confirm)):
            raise SteamZeroError(
                "E-TX-CONFIRM-REQUIRED",
                detail="confirmação de troca de sessão inválida ou expirada",
            )
        if stored[1] != target:
            raise SteamZeroError(
                "E-TX-CONFIRM-REQUIRED", detail="alvo divergente do plano confirmado"
            )
        result = request_target(target)
        logged_out = logout_desktop_session()
        return {**result, "logout": logged_out}

    def _context_from_dict(self, context: dict[str, Any]) -> DesktopContext:
        displays = [
            DisplayState(
                name=str(d.get("name", "")),
                connected=bool(d.get("connected")),
                internal=bool(d.get("internal")),
                width=int(d["width"]) if d.get("width") is not None else None,
                height=int(d["height"]) if d.get("height") is not None else None,
                refresh_hz=float(d["refreshHz"]) if d.get("refreshHz") is not None else None,
                scale=float(d["scale"]) if d.get("scale") is not None else None,
            )
            for d in context.get("displays", [])
            if isinstance(d, dict)
        ]
        return DesktopContext(
            device_kind=str(context.get("deviceKind", "unknown")),
            session_type=str(context.get("sessionType", "unknown")),
            displays=tuple(displays),
            physical_dock=bool(context.get("physicalDock")),
            external_keyboard=bool(context.get("externalKeyboard")),
            external_mouse=bool(context.get("externalMouse")),
            capabilities=frozenset(context.get("capabilities", [])),
            conflicts=tuple(context.get("conflicts", [])),
        )

    def _dashboard(self) -> DesktopDashboard:
        dashboard = self._control_server.dashboard
        if dashboard is None:
            raise SteamZeroError("E-COMPONENT-DEGRADED", detail="dashboard Desktop indisponível")
        return dashboard

    def _refresh_journey_read_models(self) -> dict[str, dict[str, Any]]:
        dashboard_snapshot = self._dashboard().snapshot(self._control_server.coordinator.status())
        if not isinstance(dashboard_snapshot, Mapping):
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="read model público da central indisponível"
            )
        self._control_server.publish_journey_read_models(dashboard_snapshot)
        models = self._control_server.journey_read_models()
        if models is None:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="read model público da Jornada indisponível"
            )
        return models

    def _journey_sources(self) -> dict[str, dict[str, Any]]:
        models = self._control_server.journey_read_models()
        return models if models is not None else self._refresh_journey_read_models()

    def _journey_preview_query(
        self,
        session_id: str,
        menu_id: str,
        *,
        context_filters: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
        models = self._journey_sources()
        session = self._control_server.journey_studio.snapshot(session_id)
        menu = next(
            (item for item in session["document"].get("menus", []) if item.get("id") == menu_id),
            None,
        )
        if menu is None:
            raise SteamZeroError("E-API-SCHEMA", detail=f"menu não existe: {menu_id}")
        source = menu.get("source")
        read_model_id = str(source.get("readModelId", "")) if isinstance(source, Mapping) else ""
        model = models.get(read_model_id)
        if model is None:
            raise SteamZeroError(
                "E-API-SCHEMA", detail=f"read model não publicado: {read_model_id}"
            )
        if model.get("state") == "budget-exceeded":
            total = int(model.get("totalRecordCount", 0))
            result = {
                "menuId": menu_id,
                "readModelId": read_model_id,
                "sourceState": "budget-exceeded",
                "resultState": "budget-exceeded",
                "rows": [],
                "totalCount": total,
                "resultCount": 0,
                "returnedCount": 0,
                "previewLimit": MAX_PREVIEW_ROWS,
                "truncated": False,
                "groups": [],
                "groupsTruncated": False,
                "unknownValueCounts": {},
                "recoveryAction": "choose-smaller-source",
                "diagnosticCode": "JOURNEY-BUDGET-RECORDS",
                "diagnosticMessage": (
                    f"A fonte publicou {total} registros; o limite atual é "
                    f"{MAX_PUBLIC_RECORDS}. Escolha uma fonte menor."
                ),
            }
            return result, session, menu, model
        fields = model.get("fields")
        if not isinstance(fields, Mapping):
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="campos da fonte pública estão indisponíveis"
            )
        result = self._control_server.journey_studio.preview_menu(
            session_id,
            menu_id,
            rows=cast(list[dict[str, Any]] | None, model.get("rows")),
            published_fields=cast(dict[str, str], fields),
            published_read_models={
                key: value["fields"]
                for key, value in models.items()
                if isinstance(value.get("fields"), Mapping)
            },
            context_filters=context_filters,
        )
        if read_model_id != JOURNEY_ROUTE_MODEL:
            result["sourceState"] = str(model.get("state") or "unavailable")
        return result, session, menu, model

    def _journey_imported_scene_states(self, scene_ids: set[str]) -> dict[str, str]:
        from steamzero.adapters.scene_studio import resolve_journey_authored_scene
        from steamzero.domain.theme_scene import resolve_journey_imported_scene

        if len(scene_ids) > 32:
            raise SteamZeroError("E-THEME-LIMIT", detail="consulte até 32 cenas por vez")
        states: dict[str, str] = {}
        for key in sorted(scene_ids):
            if key.startswith("authored:"):
                project_id, _, scene_id = key.removeprefix("authored:").partition("/")
                states[key] = str(
                    resolve_journey_authored_scene(
                        project_id, scene_id, root=self._control_server.scene_studio.root
                    )["state"]
                )
            else:
                states[key] = str(resolve_journey_imported_scene(key)["state"])
        return states

    def _journey_catalog(self, models: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
        from steamzero.domain.theme_scene import list_imported_scene_ids

        read_models: list[dict[str, Any]] = []
        labels = {
            "library.games": "Jogos publicados",
            "library.platforms": "Plataformas publicadas",
            **JOURNEY_LIBRARY_SOURCES,
            JOURNEY_ROUTE_MODEL: "Conexões deste menu",
        }
        for model_id, label in labels.items():
            model = models.get(model_id, {})
            rows = model.get("rows")
            fields = model.get("fields", {})
            if not isinstance(fields, Mapping):
                fields = {}
            read_models.append(
                {
                    "id": model_id,
                    "name": label,
                    "state": str(model.get("state") or "unavailable"),
                    "recordCount": (
                        len(rows)
                        if isinstance(rows, list)
                        else int(model.get("totalRecordCount", 0))
                    ),
                    "fields": _journey_field_descriptors(fields),
                }
            )
        themes: list[dict[str, Any]] = []
        for theme in self._dashboard().theme_list():
            theme_id = theme.get("id")
            if not isinstance(theme_id, str) or not theme_id:
                continue
            themes.append(
                {
                    "id": theme_id,
                    "name": str(theme.get("name") or theme_id),
                    "version": str(theme.get("version") or "unknown"),
                    "state": str(theme.get("state") or "unknown"),
                    "compatible": theme.get("compatible") is True,
                    "origin": str(theme.get("origin") or "unknown"),
                }
            )
        return {
            "schemaVersion": 1,
            "readModels": read_models,
            "themes": themes,
            "importedScenes": [{"id": scene_id} for scene_id in list_imported_scene_ids()],
            "authoredScenes": self._control_server.scene_studio.catalog(),
            "bezels": list_bezel_resources(),
            "limits": {
                "maxRecords": MAX_PUBLIC_RECORDS,
                "previewRows": MAX_PREVIEW_ROWS,
                "maxStringCharacters": 4096,
                "maxArrayValues": 64,
            },
        }

    @staticmethod
    def _require_exact_keys(
        payload: Mapping[str, Any],
        required: set[str],
        *,
        optional: set[str] | frozenset[str] = frozenset(),
    ) -> None:
        keys = set(payload)
        allowed = required | set(optional)
        if not required <= keys or not keys <= allowed:
            missing = sorted(required - keys)
            extra = sorted(keys - allowed)
            detail = []
            if missing:
                detail.append("ausentes: " + ", ".join(missing))
            if extra:
                detail.append("não allowlisted: " + ", ".join(extra))
            raise SteamZeroError(
                "E-API-SCHEMA", detail="propriedades inválidas (" + "; ".join(detail) + ")"
            )

    def _validate_journey_operation(self, operation: str, payload: dict[str, Any]) -> None:
        fields = _JOURNEY_OPERATION_FIELDS.get(operation)
        if fields is None:
            raise SteamZeroError("E-API-SCHEMA", detail="operação de Jornada não allowlisted")
        required, optional = fields
        self._require_exact_keys(payload, set(required), optional=optional)
        string_fields = {
            "name",
            "menuId",
            "newId",
            "organizationId",
            "parentId",
            "replacementMenuId",
            "readModelId",
            "connectionId",
            "stageId",
            "nature",
            "entryMenuId",
        }
        if operation == "set-layout" and not all(
            isinstance(payload.get(axis), (int, float)) and not isinstance(payload.get(axis), bool)
            for axis in ("x", "y")
        ):
            raise SteamZeroError("E-API-SCHEMA", detail="posição do cartão precisa ser numérica")
        for field_id in string_fields.intersection(payload):
            value = payload[field_id]
            if value is None and field_id in {"parentId", "replacementMenuId"}:
                continue
            if not isinstance(value, str) or not value:
                raise SteamZeroError("E-API-SCHEMA", detail=f"{field_id} precisa ser texto")
        if operation == "reorder-menus":
            values = payload.get("menuIds")
            if not isinstance(values, list) or not all(
                isinstance(value, str) and value for value in values
            ):
                raise SteamZeroError("E-API-SCHEMA", detail="menuIds deve ser lista de IDs")
        if operation in {"set-filters", "set-sort", "set-group-by"} and not isinstance(
            payload.get("values"), list
        ):
            raise SteamZeroError("E-API-SCHEMA", detail="values precisa ser uma lista")
        if operation in {"add-menu", "add-connection"} and not isinstance(
            payload.get("menu" if operation == "add-menu" else "connection"), Mapping
        ):
            raise SteamZeroError("E-API-SCHEMA", detail="objeto de edição inválido")
        if operation in {"set-menu-appearance", "set-stage-appearance"}:
            appearance = payload.get("appearance")
            if appearance is not None and not isinstance(appearance, Mapping):
                raise SteamZeroError("E-API-SCHEMA", detail="appearance precisa ser objeto ou null")
        if operation == "set-stage-bezel":
            resource = payload.get("bezelResource")
            if resource is not None and (
                not isinstance(resource, str) or not resource or len(resource) > 256
            ):
                raise SteamZeroError(
                    "E-API-SCHEMA", detail="bezelResource precisa ser URI lógico ou null"
                )

    def _issue_bios_source_handles(self) -> dict[str, list[dict[str, str]]]:
        """Publica capabilities efêmeras sem expor a identidade interna da origem."""
        payload = self._dashboard().bios_source_selector()
        raw_sources = payload.get("sources")
        if not isinstance(raw_sources, list):
            raise SteamZeroError("E-API-SCHEMA", detail="seletor de BIOS inválido")
        sources: list[dict[str, str]] = []
        handles: dict[str, str] = {}
        for item in raw_sources:
            if not isinstance(item, dict):
                raise SteamZeroError("E-API-SCHEMA", detail="origem de BIOS inválida")
            internal_id = item.get("sourceId")
            label = item.get("label")
            if not isinstance(internal_id, str) or not internal_id:
                raise SteamZeroError("E-API-SCHEMA", detail="identidade de origem inválida")
            if not isinstance(label, str) or not label:
                raise SteamZeroError("E-API-SCHEMA", detail="rótulo de origem inválido")
            handle = secrets.token_urlsafe(24)
            while handle in handles:
                handle = secrets.token_urlsafe(24)
            handles[handle] = internal_id
            sources.append({"sourceId": handle, "label": label})
        with self._control_server.bios_source_lock:
            self._control_server.bios_source_handles = handles
        return {"sources": sources}

    def _bios_source_handle(self, source_id: str) -> str:
        """Resolve um handle somente na sessão que o emitiu."""
        with self._control_server.bios_source_lock:
            internal_id = self._control_server.bios_source_handles.get(source_id)
        if internal_id is None:
            raise SteamZeroError("E-CONTENT-UNSAFE-PATH", detail="origem de BIOS não aprovada")
        return internal_id

    def _require_desktop_without_conflicts(self) -> None:
        status = self._control_server.coordinator.status()
        context = status.get("context")
        conflicts = context.get("conflicts", []) if isinstance(context, dict) else []
        if conflicts:
            raise SteamZeroError(
                "E-DESKTOP-OWNER-CONFLICT",
                detail="resolva o owner concorrente antes de aplicar alterações",
            )

    def _required_string(self, payload: dict[str, Any], key: str) -> str:
        value = payload.get(key)
        if not isinstance(value, str) or not value:
            raise SteamZeroError("E-API-SCHEMA", detail=f"campo obrigatório: {key}")
        return value

    def _optional_string(self, payload: dict[str, Any], key: str) -> str:
        value = payload.get(key)
        return value if isinstance(value, str) else ""

    def _optional_integer(self, payload: dict[str, Any], key: str) -> int | None:
        value = payload.get(key)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise SteamZeroError("E-API-SCHEMA", detail=f"campo {key} precisa ser inteiro")
        return value

    def _required_exact_strings(self, payload: dict[str, Any], *keys: str) -> tuple[str, ...]:
        """Valida o schema fechado das rotas do lifecycle de componentes."""
        if set(payload) != set(keys):
            raise SteamZeroError("E-API-SCHEMA", detail="propriedades do componente inválidas")
        return tuple(self._required_string(payload, key) for key in keys)

    def _bios_import_payload(self, payload: dict[str, Any]) -> tuple[str, list[str] | None]:
        if set(payload) - {"scanId", "selection"} or "scanId" not in payload:
            raise SteamZeroError(
                "E-API-SCHEMA", detail="propriedades de importação de BIOS inválidas"
            )
        scan_id = self._required_string(payload, "scanId")
        selection = payload.get("selection")
        if selection is None:
            return scan_id, None
        if not isinstance(selection, list) or not all(
            isinstance(item, str) and item for item in selection
        ):
            raise SteamZeroError(
                "E-API-SCHEMA", detail="selection de BIOS precisa ser lista de strings"
            )
        if len(selection) != len(set(selection)):
            raise SteamZeroError("E-API-SCHEMA", detail="selection de BIOS contém duplicatas")
        return scan_id, selection

    def _scene_studio_route(self, route: str, payload: dict[str, Any]) -> dict[str, Any]:
        service = self._control_server.scene_studio
        try:
            if route == "create":
                self._require_exact_keys(payload, {"projectId", "name"})
                return service.create(
                    self._required_string(payload, "projectId"),
                    self._required_string(payload, "name")[:80],
                )
            if route == "load":
                self._require_exact_keys(payload, {"projectId"})
                return service.load(self._required_string(payload, "projectId"))
            if route == "list":
                self._require_exact_keys(payload, set())
                return {"projects": service.list()}
            if route in {"import-media", "restore-media"}:
                field = "mediaId" if route == "restore-media" else "origin"
                self._require_exact_keys(payload, {"sessionId", "path", field})
                source = Path(self._required_string(payload, "path")).expanduser()
                if not source.is_absolute():
                    raise SteamZeroError(
                        "E-API-SCHEMA", detail="caminho da mídia precisa ser absoluto"
                    )
                token = self._required_string(payload, "sessionId")
                value = self._required_string(payload, field)
                if route == "restore-media":
                    return service.restore_media(token, value, source)
                return service.import_media(token, source, origin=value)
            if route == "transact":
                self._require_exact_keys(payload, {"sessionId", "operation", "payload"})
                session = self._required_string(payload, "sessionId")
                operation = self._required_string(payload, "operation")
                changes = self._required_dict(payload, "payload")
                if operation == "preview-library":
                    if local_root := os.environ.get("STEAMZERO_STUDIO_PREVIEW_LIBRARY"):
                        from steamzero.adapters.studio_preview_library import (
                            preview_retrofe_library,
                        )

                        platform = changes.get("platformId", "")
                        page = changes.get("page", 0)
                        reference = changes.get("reference")
                        if (
                            set(changes) - {"platformId", "page", "reference"}
                            or not isinstance(platform, str)
                            or len(platform) > 96
                            or type(page) is not int
                            or not 0 <= page <= MAX_PUBLIC_RECORDS
                            or (
                                "reference" in changes
                                and (
                                    not isinstance(reference, dict)
                                    or set(reference) != {"projectId", "sceneId"}
                                    or not all(
                                        isinstance(field, str) and len(field) <= 160
                                        for field in reference.values()
                                    )
                                )
                            )
                        ):
                            raise SceneAuthoringError("seleção inválida na prévia da coleção")
                        preview = service.transact(session, "preview-motion", {})
                        if reference is not None:
                            saved = service.compiled(reference["projectId"], reference["sceneId"])
                            scene = saved["scene"]
                            preview = {
                                "view": scene["views"][0],
                                "collection": scene.get("collection", ""),
                                "projectId": reference["projectId"],
                                "sceneId": reference["sceneId"],
                                "revision": saved["revision"],
                                "draft": False,
                            }
                        preview["library"] = preview_retrofe_library(
                            Path(local_root),
                            platform=platform,
                            preferred_platform=os.environ.get(
                                "STEAMZERO_STUDIO_PREVIEW_PLATFORM", ""
                            ),
                            page=page,
                            collection=preview.get("collection", ""),
                        )
                        if reference is None and preview["library"].get("menu") and not page:
                            preview["library"]["links"] = (
                                self._control_server.journey_studio.scene_preview_links(
                                    preview["projectId"], preview["sceneId"]
                                )
                            )
                        return self._scene_controller_preview(preview)
                    preview = service.transact(session, "preview-motion", changes)
                    if collection := preview.get("collection"):
                        preview["library"] = {
                            "items": [],
                            "total": 0,
                            "state": "unavailable",
                            "collection": collection,
                        }
                        return self._scene_controller_preview(preview)
                    library = self._refresh_journey_read_models().get("library.games", {})
                    rows = library.get("rows")
                    preview["library"] = {
                        "items": rows[:MAX_PREVIEW_ROWS] if isinstance(rows, list) else [],
                        "total": (
                            len(rows)
                            if isinstance(rows, list)
                            else library.get("totalRecordCount", 0)
                        ),
                        "state": library.get("state", "unavailable"),
                    }
                    return self._scene_controller_preview(preview)
                result = service.transact(session, operation, changes)
                return (
                    self._scene_controller_preview(result)
                    if operation == "preview-motion"
                    else result
                )
            if route == "save":
                self._require_exact_keys(payload, {"sessionId"})
                return service.save(self._required_string(payload, "sessionId"))
        except (SceneAuthoringError, KeyError, TypeError, ValueError) as exc:
            raise SteamZeroError(
                "E-API-SCHEMA", detail=f"{exc}; nenhuma mudança foi feita"
            ) from exc
        except OSError as exc:
            raise SteamZeroError(
                "E-API-SCHEMA", detail="gravação da cena falhou; o arquivo anterior foi preservado"
            ) from exc
        raise SteamZeroError("E-API-SCHEMA", detail="rota de cena não allowlisted")

    @staticmethod
    def _scene_controller_preview(preview: dict[str, Any]) -> dict[str, Any]:
        if any(
            element.get("binding", {}).get("source") == "controllers"
            or element.get("contextualImage", {}).get("source") == "controllers"
            for element in preview.get("view", {}).get("elements", [])
        ):
            preview["controllers"] = ControllerBoard.host().view()["devices"]
        return preview

    def _required_dict(self, payload: dict[str, Any], key: str) -> dict[str, Any]:
        value = payload.get(key)
        if not isinstance(value, dict):
            raise SteamZeroError("E-API-SCHEMA", detail=f"campo obrigatório: {key}")
        return value

    def _send(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        try:
            self.send_response(status.value)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(encoded)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
            _LOG.warning(
                "DESKTOP-CLIENT-DISCONNECTED-001: cliente encerrou a conexão antes da resposta"
            )

    def log_message(self, format: str, *args: object) -> None:
        # A bridge local não grava URLs/tokens no log HTTP padrão.
        return

    def finish(self) -> None:
        try:
            super().finish()
        finally:
            self._control_server.close_request_context()


def launch_desktop_ui(coordinator: ExperienceCoordinator, *, section: str = "") -> int:
    executable = shutil.which("qml6") or shutil.which("qml")
    if executable is None:
        raise SteamZeroError(
            "E-DESKTOP-VERIFY", detail="runtime Qt/QML ausente; backend e CLI continuam disponíveis"
        )
    token = secrets.token_urlsafe(32)
    dashboard = DesktopDashboard()
    server = DesktopControlServer(coordinator, token, dashboard)
    server.timeout = 0.2
    resource = importlib.resources.files("steamzero.ui").joinpath("qml/Main.qml")
    requested_backend = os.environ.get("STEAMZERO_DESKTOP_QT_QUICK_BACKEND")
    backend = requested_backend if requested_backend == "opengl" else _QT_QUICK_BACKEND
    try:
        with importlib.resources.as_file(resource) as qml_path:
            capability_arguments = (
                ["--steamzero-qtquick-effects"] if _qml_supports_quick_effects(executable) else []
            )
            if section:
                capability_arguments += ["--steamzero-section", section]
            process = subprocess.Popen(  # noqa: S603
                [
                    executable,
                    str(qml_path),
                    "--",
                    "--steamzero-api",
                    f"http://127.0.0.1:{server.server_port}",
                    "--steamzero-token",
                    token,
                    *capability_arguments,
                ],
                stdin=subprocess.DEVNULL,
                env={
                    **os.environ,
                    "QT_QUICK_BACKEND": backend,
                    "STEAMZERO_CLASS": "ui",
                },
            )
            while process.poll() is None:
                server.handle_request()
            return int(process.returncode or 0)
    finally:
        server.server_close()
