# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Transactional authoring sessions for the existing Experience Journey sidecar."""

from __future__ import annotations

import builtins
import json
import re
import secrets
import threading
from collections.abc import Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from jsonschema.exceptions import ValidationError

from steamzero.adapters.scene_studio import SceneStudioService, read_portable_file
from steamzero.adapters.studio_package import MAX_STUDIO_PACKAGE_BYTES, export_bundle, import_bundle
from steamzero.domain.experience_journey import (
    JOURNEY_ROUTE_FIELDS,
    JOURNEY_ROUTE_MODEL,
    MAX_CONNECTIONS,
    MAX_DOCUMENT_BYTES,
    MAX_FILTERS_PER_MENU,
    MAX_MENUS,
    MAX_NAVIGATION_HISTORY,
    MAX_ORGANIZATION_NODES,
    NATURE_EVENTS,
    JourneyBudgetError,
    JourneyDocument,
    JourneyStore,
    journey_route_rows,
    migrate_journey_v2_to_v3,
    query_public_records,
    resolve_theme_coverage,
    summarize_theme_coverage,
    uses_v3_features,
)

_HISTORY_LIMIT = 100
MAX_PUBLIC_RECORDS = 20_000
MAX_PREVIEW_ROWS = 64
MAX_THEME_CONSUMER_FILES = 256
MAX_THEME_CONSUMER_BYTES = 16 * 1024 * 1024
MAX_THEME_CONSUMER_SNAPSHOTS = 4096
_DEFAULT_READ_MODEL = "library.games"
_BEZEL_RESOURCE_THEME = re.compile(
    r"^asset://bezels/(?P<theme>[a-z0-9]+(?:[.-][a-z0-9]+)+)@"
    r"(?P<version>[0-9]+\.[0-9]+\.[0-9]+)-[0-9a-f]{64}\.png$"
)


JOURNEY_TEMPLATES = ("blank", "complete")

# Estágios da sessão que a jornada completa já declara. Todos herdam AURA: a
# aparência é escolhida depois, por estágio, e nunca habilita a operação.
_COMPLETE_STAGES = (
    "entryFade",
    "loading",
    "gameplay",
    "bezel",
    "osd",
    "pause",
    "saves",
    "exitFade",
    "error",
)


def _complete_journey(identity: str, name: str) -> dict[str, Any]:
    """Jornada pronta para editar: três níveis de menu e a sessão de jogo inteira.

    O ponto de partida vazio obrigava a montar à mão cada menu, cada rota e
    cada estágio antes de ver qualquer fluxo funcionando. Este modelo usa o
    mesmo vocabulário do documento; tudo nele pode ser renomeado, religado ou
    removido pelas operações normais do Studio.
    """

    def menu(
        menu_id: str,
        label: str,
        read_model: str,
        sort: list[dict[str, str]],
        group_by: list[str] | None = None,
    ) -> dict[str, Any]:
        return {
            "id": menu_id,
            "name": label,
            "source": {"readModelId": read_model},
            "filters": [],
            "sort": sort,
            "groupBy": list(group_by or []),
        }

    def node(menu_id: str, label: str, parent: str | None) -> dict[str, Any]:
        return {
            "id": f"menu-{menu_id}",
            "kind": "menu",
            "label": label,
            "parentId": parent,
            "menuId": menu_id,
        }

    def navigate(
        connection_id: str, source: str, event: str, target: str, label: str, field: tuple[str, str]
    ) -> dict[str, Any]:
        return {
            "id": connection_id,
            "from": {"kind": "menu", "id": source},
            "event": event,
            "when": "user-input",
            "action": "navigate",
            "to": {"kind": "menu", "id": target},
            "label": label,
            "bindings": [{"sourceFieldId": field[0], "targetFieldId": field[1]}],
        }

    def back(source: str) -> dict[str, Any]:
        return {
            "id": f"{source}-back",
            "from": {"kind": "menu", "id": source},
            "event": "back",
            "when": "user-input",
            "action": "back",
            "to": {"kind": "history"},
            "label": "Voltar",
            "bindings": [],
        }

    def session(event: str, action: str, stage: str, label: str) -> dict[str, Any]:
        return {
            "id": f"games-{event}",
            "from": {"kind": "menu", "id": "games"},
            "event": event,
            "when": "user-input",
            "action": action,
            "to": {"kind": "stage", "id": stage},
            "label": label,
            "bindings": [],
        }

    by_title = [{"fieldId": "title", "direction": "ascending"}]
    by_genre = [{"fieldId": "genre", "direction": "ascending"}]
    by_year = [{"fieldId": "year", "direction": "descending"}]
    return {
        "schemaVersion": 2,
        "kind": "steamzero-experience-journey-v2",
        "id": identity,
        "name": name,
        "entryMenuId": "platforms",
        "organization": [
            node("platforms", "Plataformas", None),
            node("genres", "Gêneros", "menu-platforms"),
            node("years", "Anos", "menu-platforms"),
            node("games", "Jogos", "menu-genres"),
        ],
        "menus": [
            menu("platforms", "Plataformas", "library.platforms", []),
            menu("genres", "Gêneros", _DEFAULT_READ_MODEL, by_genre, ["genre"]),
            menu("years", "Anos", _DEFAULT_READ_MODEL, by_year, ["year"]),
            menu("games", "Jogos", _DEFAULT_READ_MODEL, by_title),
        ],
        "connections": [
            navigate(
                "platforms-genres",
                "platforms",
                "select",
                "genres",
                "Explorar por gênero",
                ("id", "platformId"),
            ),
            navigate(
                "platforms-years",
                "platforms",
                "route",
                "years",
                "Explorar por ano",
                ("id", "platformId"),
            ),
            navigate(
                "genres-games",
                "genres",
                "select",
                "games",
                "Abrir jogos do gênero",
                ("genre", "genre"),
            ),
            navigate(
                "years-games", "years", "select", "games", "Abrir jogos do ano", ("year", "year")
            ),
            back("genres"),
            back("years"),
            back("games"),
            session("play", "launch", "entryFade", "Jogar"),
            session("pause", "pause", "pause", "Pausar"),
            session("resume", "resume", "pause", "Retomar"),
            session("open-saves", "open-saves", "saves", "Abrir saves"),
            session("save", "save", "saves", "Salvar estado"),
            session("load", "load", "saves", "Carregar estado"),
            session("exit", "exit", "exitFade", "Sair do jogo"),
        ],
        "sessionStages": [
            {"stageId": stage, "appearance": {"mode": "inherit-aura"}} for stage in _COMPLETE_STAGES
        ],
    }


@dataclass
class _EditSession:
    session_id: str
    data: dict[str, Any]
    saved_payload: bytes | None
    undo_stack: list[dict[str, Any]] = field(default_factory=list)
    redo_stack: list[dict[str, Any]] = field(default_factory=list)
    generation: int = 0


class JourneyStudioService:
    """Create/edit/save journeys without exposing mutable validated documents.

    Mutations use an allowlisted operation vocabulary and full JSON snapshots.
    The same document schema and ``JourneyStore`` are used for local persistence,
    export/import and runtime validation.
    """

    def __init__(self, root: Path, *, scene_studio: SceneStudioService | None = None) -> None:
        self._store = JourneyStore(root)
        self._root = root
        self.scene_studio = scene_studio or SceneStudioService(root.with_name("scenes"))
        self._sessions: dict[str, _EditSession] = {}
        self._lock = threading.RLock()

    def list(self) -> list[dict[str, str]]:
        if self._root.is_symlink() or not self._root.is_dir():
            return []
        journeys: list[dict[str, str]] = []
        for path in sorted(self._root.glob("*.journey.json")):
            if path.is_symlink() or not path.is_file():
                continue
            try:
                document = JourneyDocument.parse(path.read_bytes())
            except (OSError, ValueError):
                continue
            journeys.append({"id": document.id, "name": str(document.data["name"])})
        return journeys

    def scene_preview_links(self, project_id: str, scene_id: str) -> dict[str, Any]:
        """Resolve local preview destinations from a unique saved Journey."""
        if self._root.is_symlink():
            return {}
        found: JourneyDocument | None = None
        total_bytes = 0
        for count, path in enumerate(self._root.glob("*.journey.json"), start=1):
            if count > MAX_THEME_CONSUMER_FILES:
                return {}
            if path.is_symlink() or not path.is_file():
                continue
            try:
                total_bytes += path.lstat().st_size
                if total_bytes > MAX_THEME_CONSUMER_BYTES:
                    return {}
                document = JourneyDocument.parse(read_portable_file(path, MAX_DOCUMENT_BYTES))
            except (OSError, ValueError, ValidationError):
                continue
            if any(
                menu.get("appearance")
                == {
                    "mode": "authored-scene",
                    "projectId": project_id,
                    "sceneId": scene_id,
                }
                for menu in document.menus
            ):
                if found is not None:
                    return {}
                found = document
        if found is None:
            return {}
        by_name: dict[str, dict[str, str]] = {}
        by_id: dict[str, dict[str, str]] = {}
        duplicates: set[str] = set()
        for menu in found.menus:
            appearance = menu.get("appearance") or {}
            if appearance.get("mode") != "authored-scene":
                continue
            reference = {key: appearance[key] for key in ("projectId", "sceneId")}
            by_id[menu["id"]] = reference
            name = menu["name"]
            if name in by_name:
                duplicates.add(name)
            else:
                by_name[name] = reference
        platform_targets = {
            edge["to"]["id"]
            for edge in found.data["connections"]
            if edge.get("action") == "navigate"
            and edge["to"].get("kind") == "menu"
            and any(
                binding.get("targetFieldId") == "platformId" for binding in edge.get("bindings", [])
            )
        }
        return {
            "collections": {name: ref for name, ref in by_name.items() if name not in duplicates},
            "platform": by_id.get(next(iter(platform_targets)), {})
            if len(platform_targets) == 1
            else {},
        }

    def theme_consumers(self, theme_id: str) -> builtins.list[str]:
        """Read saved and open consumers without truncating an unknown graph."""
        consumers: set[str] = set()
        with self._lock:
            if self._root.is_symlink() or (self._root.exists() and not self._root.is_dir()):
                raise ValueError("armazenamento das jornadas indisponível")
            total_bytes = 0
            for count, path in enumerate(self._root.glob("*.journey.json"), start=1):
                total_bytes += path.lstat().st_size
                if count > MAX_THEME_CONSUMER_FILES or total_bytes > MAX_THEME_CONSUMER_BYTES:
                    raise JourneyBudgetError(
                        "JOURNEY-BUDGET-THEME-CONSUMERS",
                        "jornadas excedem o orçamento de leitura; nenhuma remoção foi feita",
                    )
                document = self._store.load(path.name.removesuffix(".journey.json"))
                if theme_id in self._theme_dependency_ids(document):
                    consumers.add(f"jornada {document.id}")
            remaining = MAX_THEME_CONSUMER_SNAPSHOTS
            for session in self._sessions.values():
                remaining -= 1 + len(session.undo_stack) + len(session.redo_stack)
                if session.saved_payload is not None:
                    remaining -= 1
                if remaining < 0:
                    raise JourneyBudgetError(
                        "JOURNEY-BUDGET-THEME-CONSUMERS",
                        "histórico de jornadas excede o orçamento; nenhuma remoção foi feita",
                    )
                snapshots = [session.data, *session.undo_stack, *session.redo_stack]
                if session.saved_payload is not None:
                    snapshots.append(json.loads(session.saved_payload))
                if any(theme_id in self._theme_dependency_ids_in(data) for data in snapshots):
                    consumers.add(f"rascunho de jornada {session.data['id']}")
        return sorted(consumers)

    def create(
        self,
        *,
        name: str = "Minha jornada",
        journey_id: str | None = None,
        template: str = "blank",
    ) -> dict[str, Any]:
        identity = journey_id or f"org.steamzero.journey-{secrets.token_hex(4)}"
        if template == "complete":
            return self._open(_complete_journey(identity, name), saved_payload=None)
        if template != "blank":
            raise ValueError(f"modelo de jornada desconhecido: {template}")
        home_id = "home"
        raw = {
            "schemaVersion": 2,
            "kind": "steamzero-experience-journey-v2",
            "id": identity,
            "name": name,
            "entryMenuId": home_id,
            "organization": [
                {
                    "id": "menu-home",
                    "kind": "menu",
                    "label": "Início",
                    "parentId": None,
                    "menuId": home_id,
                }
            ],
            "menus": [
                {
                    "id": home_id,
                    "name": "Início",
                    "source": {"readModelId": _DEFAULT_READ_MODEL},
                    "filters": [],
                    "sort": [],
                    "groupBy": [],
                }
            ],
            "connections": [],
            "sessionStages": [],
        }
        return self._open(raw, saved_payload=None)

    def load(self, journey_id: str) -> dict[str, Any]:
        document = self._store.load(journey_id)
        return self._open(dict(document.data), saved_payload=document.serialize())

    def import_copy(self, bundle: bytes, *, copy_name: str) -> dict[str, Any]:
        copy_id = f"org.steamzero.copy-{secrets.token_hex(4)}"
        document, contents, external_projects, dependency_report = import_bundle(
            bundle, self.scene_studio, copy_id=copy_id, copy_name=copy_name
        )
        snapshot = self._open(dict(document.data), saved_payload=None)
        snapshot["dependencies"] = self._theme_dependencies(document)
        if dependency_report:
            snapshot["packageDependencies"] = dependency_report
        included_scenes = {
            item["id"]
            for item in dependency_report
            if item["kind"] == "retrofe" and item["state"] == "included"
        }
        scene_ids = {
            appearance["sceneId"]
            for menu in document.menus
            if (appearance := menu.get("appearance", {})).get("mode") == "imported-scene"
        }
        if external_scenes := scene_ids - included_scenes:
            snapshot["sceneDependencies"] = sorted(external_scenes)
        if external_projects:
            snapshot["authoredSceneDependencies"] = external_projects
        snapshot["packageContents"] = contents
        return snapshot

    def import_file(self, source: Path, *, copy_name: str) -> dict[str, Any]:
        try:
            bundle = read_portable_file(source, MAX_STUDIO_PACKAGE_BYTES)
        except OSError as exc:
            raise ValueError("não foi possível abrir o pacote selecionado") from exc
        return self.import_copy(bundle, copy_name=copy_name)

    def export_copy(self, session_id: str) -> bytes:
        bundle, _contents, _dependencies = self.export_package(session_id)
        return bundle

    def export_package(
        self, session_id: str
    ) -> tuple[bytes, builtins.list[str], builtins.list[dict[str, Any]]]:
        document = self._document(session_id)
        document.ensure_activatable()
        return export_bundle(document, self.scene_studio)

    def preview_menu(
        self,
        session_id: str,
        menu_id: str,
        *,
        rows: builtins.list[dict[str, Any]] | None,
        published_fields: dict[str, str],
        published_read_models: Mapping[str, Iterable[str] | Mapping[str, str]] | None = None,
        context_filters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Preview a menu using caller-supplied, already-public projected rows."""
        document = self._document(session_id)
        document.ensure_activatable(published_read_models)
        menu = self._menu(dict(document.data), menu_id)
        if menu["source"]["readModelId"] == JOURNEY_ROUTE_MODEL:
            rows = [dict(row) for row in journey_route_rows(document, menu_id)]
            published_fields = JOURNEY_ROUTE_FIELDS
        derived_filters = [
            {"fieldId": field_id, "operator": "equals", "value": value}
            for field_id, value in (context_filters or {}).items()
        ]
        result = query_public_records(
            rows,
            [*menu["filters"], *derived_filters],
            published_fields=published_fields,
            sort=menu["sort"],
            group_by=menu.get("groupBy", []),
        )
        preview_rows = [dict(row) for row in result.rows[:MAX_PREVIEW_ROWS]]
        groups = [
            {"values": dict(group["values"]), "count": int(group["count"])}
            for group in result.groups[:MAX_PREVIEW_ROWS]
        ]
        group_by = [field for field in menu.get("groupBy", []) if isinstance(field, str) and field]
        rows_truncated = result.result_count > len(preview_rows)
        groups_truncated = len(result.groups) > len(groups)
        # Grouped menus are complete when every facet is present. Slicing the
        # underlying game rows must not say the preview stopped at 64 records.
        truncated = groups_truncated if group_by else rows_truncated
        if groups_truncated:
            diagnostic_message = f"Prévia limitada a {len(groups)} de {len(result.groups)} facetas."
        elif truncated:
            diagnostic_message = (
                f"Prévia limitada a {MAX_PREVIEW_ROWS} de {result.result_count} registros."
            )
        else:
            diagnostic_message = result.diagnostic_message
        return {
            "menuId": menu_id,
            "readModelId": menu["source"]["readModelId"],
            "sourceState": result.source_state,
            "resultState": result.result_state,
            "rows": preview_rows,
            "totalCount": result.total_count,
            "resultCount": result.result_count,
            "returnedCount": len(preview_rows),
            "previewLimit": MAX_PREVIEW_ROWS,
            "truncated": truncated,
            "groups": groups,
            "groupsTruncated": groups_truncated,
            "unknownValueCounts": dict(result.unknown_value_counts),
            "recoveryAction": ("refine-filters" if truncated else result.recovery_action),
            "diagnosticCode": (
                "JOURNEY-PREVIEW-TRUNCATED" if truncated else result.diagnostic_code
            ),
            "diagnosticMessage": diagnostic_message,
        }

    def coverage(
        self,
        session_id: str,
        *,
        used_stages: builtins.list[str],
        themes: dict[str, dict[str, Any]],
        aura_version: str,
        imported_scenes: Mapping[str, str] | None = None,
        required_theme_capabilities: dict[str, builtins.list[str]] | None = None,
        adapter_capabilities: builtins.list[str] | None = None,
        operation_requirements: dict[str, builtins.list[str]] | None = None,
    ) -> dict[str, Any]:
        document = self._document(session_id)
        coverage = resolve_theme_coverage(
            document,
            used_stages=used_stages,
            themes=themes,
            aura_version=aura_version,
            imported_scenes=imported_scenes,
            required_theme_capabilities=required_theme_capabilities,
            adapter_capabilities=adapter_capabilities,
            operation_requirements=operation_requirements,
        )
        return {"stages": coverage, "summary": summarize_theme_coverage(coverage, themes=themes)}

    def snapshot(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            session = self._session(session_id)
            payload = self._serialize(session.data)
            diagnostics = [item.to_dict() for item in self._document(session_id).diagnostics()]
            return {
                "sessionId": session.session_id,
                "generation": session.generation,
                "document": deepcopy(session.data),
                "isNew": session.saved_payload is None,
                "dirty": session.saved_payload is None or payload != session.saved_payload,
                "history": {
                    "canUndo": bool(session.undo_stack),
                    "canRedo": bool(session.redo_stack),
                    "undoDepth": len(session.undo_stack),
                    "redoDepth": len(session.redo_stack),
                },
                "diagnostics": diagnostics,
                "budgets": {
                    "maxDocumentBytes": MAX_DOCUMENT_BYTES,
                    "maxMenus": MAX_MENUS,
                    "maxConnections": MAX_CONNECTIONS,
                    "maxOrganizationNodes": MAX_ORGANIZATION_NODES,
                    "maxFiltersPerMenu": MAX_FILTERS_PER_MENU,
                    "maxNavigationHistory": MAX_NAVIGATION_HISTORY,
                    "maxUndoEntries": _HISTORY_LIMIT,
                    "maxPublicRecords": MAX_PUBLIC_RECORDS,
                    "maxPreviewRows": MAX_PREVIEW_ROWS,
                },
            }

    def transact(
        self,
        session_id: str,
        operation: str,
        payload: dict[str, Any],
        *,
        expected_generation: int | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            session = self._session(session_id)
            if expected_generation is not None and expected_generation != session.generation:
                raise ValueError("rascunho mudou; recarregue antes de aplicar esta edição")
            candidate = deepcopy(session.data)
            self._apply_operation(candidate, operation, payload)
            if candidate.get("schemaVersion") == 2 and uses_v3_features(candidate):
                candidate = migrate_journey_v2_to_v3(candidate)
            document = JourneyDocument.parse(candidate)
            serialized = document.serialize()
            if serialized != self._serialize(session.data):
                session.undo_stack.append(deepcopy(session.data))
                if len(session.undo_stack) > _HISTORY_LIMIT:
                    del session.undo_stack[0]
                session.redo_stack.clear()
                session.data = dict(document.data)
                session.generation += 1
            return self.snapshot(session_id)

    def removal_impact(self, session_id: str, menu_id: str) -> dict[str, Any]:
        """Describe what deleting an instance affects before the author confirms."""
        with self._lock:
            data = self._session(session_id).data
            self._menu(data, menu_id)
            incoming = [
                str(item["id"])
                for item in data["connections"]
                if item["to"].get("kind") == "menu" and item["to"].get("id") == menu_id
            ]
            outgoing = [
                str(item["id"])
                for item in data["connections"]
                if item["from"].get("kind") == "menu" and item["from"].get("id") == menu_id
            ]
            return {
                "menuId": menu_id,
                "isEntry": data["entryMenuId"] == menu_id,
                "incomingConnectionIds": incoming,
                "outgoingConnectionIds": outgoing,
                "undoable": True,
            }

    @staticmethod
    def natures() -> dict[str, builtins.list[str]]:
        """Natures and the events each publishes, for the Studio selector."""
        return {nature: sorted(events) for nature, events in NATURE_EVENTS.items()}

    def undo(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            session = self._session(session_id)
            if session.undo_stack:
                session.redo_stack.append(deepcopy(session.data))
                session.data = session.undo_stack.pop()
                session.generation += 1
            return self.snapshot(session_id)

    def redo(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            session = self._session(session_id)
            if session.redo_stack:
                session.undo_stack.append(deepcopy(session.data))
                session.data = session.redo_stack.pop()
                session.generation += 1
            return self.snapshot(session_id)

    def save(self, session_id: str, *, overwrite: bool = False) -> dict[str, Any]:
        with self._lock:
            session = self._session(session_id)
            document = self._document(session_id)
            path = self._store.save(document, overwrite=overwrite)
            session.saved_payload = document.serialize()
            return {
                "status": "saved",
                "journeyId": document.id,
                "pathName": path.name,
                "snapshot": self.snapshot(session_id),
            }

    def activate(
        self,
        session_id: str,
        *,
        expected_generation: int,
        published_read_models: Mapping[str, Iterable[str] | Mapping[str, str]],
        launch_on_start: bool | None = None,
    ) -> dict[str, Any]:
        """Select the exact saved Studio document for the next Launcher start.

        Activation refuses dirty drafts or changed files. Studio and Launcher
        both reopen the canonical sidecar.
        """
        with self._lock:
            session = self._session(session_id)
            if session.generation != expected_generation:
                raise ValueError("a jornada mudou; atualize antes de ativar")
            payload = self._serialize(session.data)
            if session.saved_payload is None or payload != session.saved_payload:
                raise ValueError("salve a jornada antes de ativá-la no Launcher")
            document = self._document(session_id)
            document.ensure_activatable(published_read_models)
            previous = self._store.set_active(document, launch_on_start=launch_on_start)
            return {
                "status": "activated",
                "journeyId": document.id,
                "previousJourneyId": previous,
                "generation": session.generation,
                "launchOnStart": self._store.active_selection()[1],
            }

    def active_id(self) -> str | None:
        """Read the explicit active pointer without following symbolic links."""
        return self._store.active_id()

    def active_selection(self) -> tuple[str | None, bool]:
        return self._store.active_selection()

    def close(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)

    def _open(self, raw: dict[str, Any], *, saved_payload: bytes | None) -> dict[str, Any]:
        document = JourneyDocument.parse(raw)
        session_id = secrets.token_urlsafe(18)
        with self._lock:
            self._sessions[session_id] = _EditSession(
                session_id=session_id,
                data=dict(document.data),
                saved_payload=saved_payload,
            )
        return self.snapshot(session_id)

    def _session(self, session_id: str) -> _EditSession:
        session = self._sessions.get(session_id)
        if session is None:
            raise ValueError("sessão de autoria de jornada não existe ou expirou")
        return session

    def _document(self, session_id: str) -> JourneyDocument:
        return JourneyDocument.parse(self._session(session_id).data)

    @staticmethod
    def _serialize(data: dict[str, Any]) -> bytes:
        return json.dumps(
            data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False
        ).encode("utf-8")

    @staticmethod
    def _theme_dependency_ids(document: JourneyDocument) -> builtins.list[str]:
        return JourneyStudioService._theme_dependency_ids_in(document.data)

    @staticmethod
    def _theme_dependency_ids_in(data: Mapping[str, Any]) -> builtins.list[str]:
        themes: set[str] = set()
        for menu in data["menus"]:
            appearance = menu.get("appearance", {})
            if appearance.get("mode") == "custom":
                themes.add(str(appearance["themeId"]))
        for stage in data["sessionStages"]:
            appearance = stage.get("appearance", {})
            if appearance.get("mode") == "custom":
                themes.add(str(appearance["themeId"]))
            bezel = stage.get("bezelResource")
            if isinstance(bezel, str):
                match = _BEZEL_RESOURCE_THEME.fullmatch(bezel)
                if match:
                    themes.add(match.group("theme"))
        return sorted(themes)

    @staticmethod
    def _theme_dependencies(document: JourneyDocument) -> builtins.list[dict[str, Any]]:
        versions: dict[str, str] = {}
        for stage in document.data["sessionStages"]:
            bezel = stage.get("bezelResource")
            if isinstance(bezel, str):
                match = _BEZEL_RESOURCE_THEME.fullmatch(bezel)
                if match:
                    versions[match.group("theme")] = match.group("version")
        return [
            {
                "themeId": theme_id,
                "version": versions.get(theme_id),
                "state": "version-locked" if theme_id in versions else "version-not-declared",
            }
            for theme_id in JourneyStudioService._theme_dependency_ids(document)
        ]

    @staticmethod
    def _menu(data: dict[str, Any], menu_id: str) -> dict[str, Any]:
        for menu in data["menus"]:
            if menu["id"] == menu_id:
                return cast(dict[str, Any], menu)
        raise ValueError(f"menu não existe: {menu_id}")

    def _apply_operation(
        self, data: dict[str, Any], operation: str, payload: dict[str, Any]
    ) -> None:
        if operation == "rename-journey":
            data["name"] = payload["name"]
        elif operation == "add-menu":
            menu = deepcopy(payload["menu"])
            menu_id = str(menu["id"])
            if any(item["id"] == menu_id for item in data["menus"]):
                raise ValueError(f"ID de menu já existe: {menu_id}")
            data["menus"].append(menu)
            data["organization"].append(
                {
                    "id": str(payload.get("organizationId", f"menu-{menu_id}")),
                    "kind": "menu",
                    "label": str(menu["name"]),
                    "parentId": payload.get("parentId"),
                    "menuId": menu_id,
                }
            )
        elif operation == "duplicate-menu":
            source = self._menu(data, str(payload["menuId"]))
            menu = deepcopy(source)
            menu["id"] = str(payload["newId"])
            menu["name"] = str(payload["name"])
            data["menus"].append(menu)
            data["organization"].append(
                {
                    "id": str(payload.get("organizationId", f"menu-{menu['id']}")),
                    "kind": "menu",
                    "label": menu["name"],
                    "parentId": payload.get("parentId"),
                    "menuId": menu["id"],
                }
            )
        elif operation == "rename-menu":
            menu_id = str(payload["menuId"])
            name = str(payload["name"])
            self._menu(data, menu_id)["name"] = name
            for node in data["organization"]:
                if node["kind"] == "menu" and node["menuId"] == menu_id:
                    node["label"] = name
        elif operation == "remove-menu":
            menu_id = str(payload["menuId"])
            if len(data["menus"]) == 1:
                raise ValueError("a jornada precisa manter pelo menos um menu")
            self._menu(data, menu_id)
            menu_nodes = [
                node
                for node in data["organization"]
                if node["kind"] == "menu" and node["menuId"] == menu_id
            ]
            menu_node_ids = {str(node["id"]) for node in menu_nodes}
            replacement_id = payload.get("replacementMenuId")
            replacement_nodes: list[dict[str, Any]] = []
            if replacement_id is not None:
                replacement_id = str(replacement_id)
                if replacement_id == menu_id:
                    raise ValueError("o menu de substituição precisa ser diferente")
                self._menu(data, replacement_id)
                replacement_nodes = [
                    node
                    for node in data["organization"]
                    if node["kind"] == "menu" and node["menuId"] == replacement_id
                ]

            affected_connections = [
                connection
                for connection in data["connections"]
                if any(
                    endpoint.get("kind") == "menu" and endpoint.get("id") == menu_id
                    for endpoint in (connection["from"], connection["to"])
                )
            ]
            affected_children = [
                node for node in data["organization"] if node.get("parentId") in menu_node_ids
            ]
            is_entry = data["entryMenuId"] == menu_id
            if (affected_connections or affected_children or is_entry) and replacement_id is None:
                raise ValueError(
                    "menu referenciado; escolha um destino de substituição para "
                    "preservar conexões e filhos"
                )

            if replacement_id is not None:
                for connection in data["connections"]:
                    for endpoint in (connection["from"], connection["to"]):
                        if endpoint.get("kind") == "menu" and endpoint.get("id") == menu_id:
                            endpoint["id"] = replacement_id
                replacement_parent = str(replacement_nodes[0]["id"]) if replacement_nodes else None
                for child in affected_children:
                    child["parentId"] = replacement_parent
                if is_entry:
                    data["entryMenuId"] = replacement_id

            data["menus"] = [menu for menu in data["menus"] if menu["id"] != menu_id]
            data["organization"] = [
                node
                for node in data["organization"]
                if not (node["kind"] == "menu" and node["menuId"] == menu_id)
            ]
        elif operation == "delete-instance":
            # Exclusão com impacto: remove a instância e suas ligações. Desfazer
            # restaura ambos pelo histórico transacional da sessão.
            menu_id = str(payload["menuId"])
            if len(data["menus"]) == 1:
                raise ValueError("a jornada precisa manter pelo menos uma instância")
            self._menu(data, menu_id)
            if data["entryMenuId"] == menu_id:
                replacement = payload.get("entryMenuId")
                if replacement is None or str(replacement) == menu_id:
                    raise ValueError("escolha outra entrada antes de excluir a instância")
                self._menu(data, str(replacement))
                data["entryMenuId"] = str(replacement)
            data["connections"] = [
                item
                for item in data["connections"]
                if not any(
                    endpoint.get("kind") == "menu" and endpoint.get("id") == menu_id
                    for endpoint in (item["from"], item["to"])
                )
            ]
            node_ids = {
                str(node["id"])
                for node in data["organization"]
                if node["kind"] == "menu" and node["menuId"] == menu_id
            }
            data["organization"] = [
                node for node in data["organization"] if str(node["id"]) not in node_ids
            ]
            for node in data["organization"]:
                if node.get("parentId") in node_ids:
                    node["parentId"] = None
            data["menus"] = [menu for menu in data["menus"] if menu["id"] != menu_id]
        elif operation == "set-nature":
            nature = str(payload["nature"])
            if nature not in NATURE_EVENTS:
                raise ValueError(f"natureza desconhecida: {nature}")
            menu = self._menu(data, str(payload["menuId"]))
            menu["nature"] = nature
            if nature != "direct-launch":
                menu.pop("launchRequest", None)
        elif operation == "set-layout":
            menu = self._menu(data, str(payload["menuId"]))
            menu["layout"] = {"x": float(payload["x"]), "y": float(payload["y"])}
        elif operation == "set-launch-request":
            menu = self._menu(data, str(payload["menuId"]))
            request = payload.get("launchRequest")
            if request is None:
                menu.pop("launchRequest", None)
            else:
                menu["launchRequest"] = deepcopy(request)
        elif operation == "update-connection":
            connection_id = str(payload["connectionId"])
            target = next(
                (item for item in data["connections"] if item["id"] == connection_id), None
            )
            if target is None:
                raise ValueError(f"conexão não existe: {connection_id}")
            for key in ("event", "when", "action", "to", "label", "bindings"):
                if key in payload:
                    target[key] = deepcopy(payload[key])
        elif operation == "reorder-menus":
            order = [str(value) for value in payload["menuIds"]]
            current = {str(menu["id"]): menu for menu in data["menus"]}
            if len(order) != len(current) or set(order) != set(current):
                raise ValueError("a ordem precisa conter cada menu exatamente uma vez")
            data["menus"] = [current[menu_id] for menu_id in order]
            by_menu: dict[str, list[dict[str, Any]]] = {}
            for node in data["organization"]:
                if node["kind"] == "menu":
                    by_menu.setdefault(str(node["menuId"]), []).append(node)
            menu_nodes = [node for menu_id in order for node in by_menu.get(menu_id, [])]
            next_nodes: list[dict[str, Any]] = []
            menu_iter = iter(menu_nodes)
            for node in data["organization"]:
                if node["kind"] == "menu":
                    try:
                        next_nodes.append(next(menu_iter))
                    except StopIteration:
                        next_nodes.append(node)
                else:
                    next_nodes.append(node)
            data["organization"] = next_nodes
        elif operation == "set-entry-menu":
            data["entryMenuId"] = str(payload["menuId"])
        elif operation == "set-source":
            menu = self._menu(data, str(payload["menuId"]))
            menu["source"] = {"readModelId": str(payload["readModelId"])}
        elif operation == "add-connection":
            data["connections"].append(deepcopy(payload["connection"]))
        elif operation == "remove-connection":
            connection_id = str(payload["connectionId"])
            before = len(data["connections"])
            data["connections"] = [
                item for item in data["connections"] if item["id"] != connection_id
            ]
            if len(data["connections"]) == before:
                raise ValueError(f"conexão não existe: {connection_id}")
        elif operation in {"set-filters", "set-sort", "set-group-by"}:
            menu = self._menu(data, str(payload["menuId"]))
            key = {
                "set-filters": "filters",
                "set-sort": "sort",
                "set-group-by": "groupBy",
            }[operation]
            menu[key] = deepcopy(payload["values"])
        elif operation == "set-menu-appearance":
            menu = self._menu(data, str(payload["menuId"]))
            appearance = payload.get("appearance")
            if appearance is None:
                menu.pop("appearance", None)
            else:
                menu["appearance"] = deepcopy(appearance)
        elif operation == "set-stage-appearance":
            stage_id = str(payload["stageId"])
            stage = next(
                (item for item in data["sessionStages"] if item["stageId"] == stage_id),
                None,
            )
            appearance = payload.get("appearance")
            if stage is not None and (
                appearance is None or appearance.get("mode") != "authored-scene"
            ):
                stage.pop("bezelFromScene", None)
            if appearance is None:
                if stage is not None:
                    stage.pop("appearance", None)
                    if "bezelResource" not in stage and "sessionMenu" not in stage:
                        data["sessionStages"].remove(stage)
            elif stage is None:
                data["sessionStages"].append(
                    {"stageId": stage_id, "appearance": deepcopy(appearance)}
                )
            else:
                stage["appearance"] = deepcopy(appearance)
        elif operation == "set-session-menu":
            stage = next((item for item in data["sessionStages"] if item["stageId"] == "osd"), None)
            if stage is None:
                stage = {"stageId": "osd"}
                data["sessionStages"].append(stage)
            stage["sessionMenu"] = deepcopy(payload["sessionMenu"])
        elif operation == "set-stage-bezel-from-scene":
            enabled = payload.get("enabled")
            if type(enabled) is not bool:
                raise ValueError("escolha se a cena fornece a arte do bezel")
            stage = next(
                (item for item in data["sessionStages"] if item["stageId"] == "bezel"), None
            )
            if stage is None or stage.get("appearance", {}).get("mode") != "authored-scene":
                raise ValueError("atribua uma cena salva à etapa Bezel")
            if enabled:
                stage["bezelFromScene"] = True
                stage.pop("bezelResource", None)
            else:
                stage.pop("bezelFromScene", None)
        elif operation == "set-stage-bezel":
            stage_id = str(payload["stageId"])
            stage = next(
                (item for item in data["sessionStages"] if item["stageId"] == stage_id),
                None,
            )
            resource = payload.get("bezelResource")
            if stage is not None:
                stage.pop("bezelFromScene", None)
            if resource is None:
                if stage is not None:
                    stage.pop("bezelResource", None)
                    if "appearance" not in stage:
                        data["sessionStages"].remove(stage)
            elif stage is None:
                data["sessionStages"].append({"stageId": stage_id, "bezelResource": str(resource)})
            else:
                stage["bezelResource"] = str(resource)
        else:
            raise ValueError(f"operação de autoria não permitida: {operation}")
