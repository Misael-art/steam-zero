# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Processo do AURA Launcher.

Monta as seções da home, sobe a ponte e abre a cena. A biblioteca vem da fonte
canônica do projeto (``emulation-library-cache-v1.json``), achada sozinha
quando ninguém passou ``--library``; o argumento continua valendo para apontar
outro arquivo. O lançamento de cada jogo é delegado à rota de produto
``emulation launch --game-id``, que resolve emulador, chaves e sessão.

Sem biblioteca, o Launcher **abre assim mesmo**, com a home vazia acionável que
o domínio já resolve. Primeira execução sem acervo é o caso comum, não erro.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from steamzero.adapters.journey_public import (
    journey_collection_stamp,
    journey_library_sources,
    journey_public_field_types,
    project_game_row,
    project_public_media,
)
from steamzero.adapters.launcher_catalog import (
    CatalogGame,
    _platform_label,
    catalog_games,
    catalog_summary,
)
from steamzero.adapters.launcher_media import launcher_media_metadata
from steamzero.adapters.launcher_process import (
    query_product,
    recover_checkpoint_backup,
    restore_native_save_backup,
)
from steamzero.adapters.launcher_receipt import (
    LaunchAttempt,
    ReceiptSpawner,
    spawn_receipt,
)
from steamzero.adapters.theme_catalog import resolve_bezel_resource
from steamzero.core import fs, ids, paths
from steamzero.core.errors import SteamZeroError
from steamzero.core.title_variants import TITLE_VARIANT_MODES
from steamzero.domain.nes_famicom import MesenHdPack
from steamzero.domain.theme_scene import resolve_journey_esde_scene as _render_journey_xml_scene
from steamzero.launcher.journey_runtime import JourneyRuntime
from steamzero.launcher.launch import LaunchPlan, Spawn, consume_context, launch_detached
from steamzero.launcher.navigation import HomeSection

_DEFAULT_SECTION = "library"
_SECTION_TITLES = {
    "continue": "Continuar",
    "library": "Biblioteca",
    "collections": "Coleções",
}
_MAX_LIBRARY_BYTES = 64 * 1024 * 1024


def build_titles(games: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """Mapa id -> título exibível.

    O domínio de foco trabalha só com ids; o título viaja à parte para a home
    não acabar mostrando `celeste` onde o usuário espera `Celeste`.

    A biblioteca canônica publica o rótulo em ``name``; ``title`` é aceito como
    alias porque outras fontes o usam. Ler só ``title`` fazia o fallback para o
    id disparar em TODO o acervo real, e a home do Launcher exibia
    ``ae18c7e53583298461a0edea`` no lugar de ``1969 (Homebrew) (SMS)`` —
    observado na release 2.0.0rc1-720928250e1a com os 80 jogos do host.
    """
    titles: dict[str, str] = {}
    for game in games:
        identifier = str(game.get("id", ""))
        if identifier:
            label = game.get("name") or game.get("title")
            titles[identifier] = str(label or identifier)
    return titles


def build_sections(games: Sequence[Mapping[str, Any]]) -> tuple[HomeSection, ...]:
    """Agrupa jogos em seções, preservando a ordem de chegada.

    Jogo sem id utilizável é descartado com o resto intacto: um registro
    corrompido na biblioteca não pode esvaziar a home inteira.
    """
    grouped: dict[str, list[str]] = {}
    for game in games:
        identifier = str(game.get("id", ""))
        section = str(game.get("section", _DEFAULT_SECTION)) or _DEFAULT_SECTION
        try:
            HomeSection(
                id=section,
                title=_SECTION_TITLES.get(section, section),
                items=(identifier,),
            )
        except ValueError:
            continue
        grouped.setdefault(section, []).append(identifier)
    return tuple(
        HomeSection(id=name, title=_SECTION_TITLES.get(name, name), items=tuple(items))
        for name, items in grouped.items()
    )


def canonical_library_path() -> Path:
    """Onde a varredura publica a biblioteca canônica."""
    return paths.data_home() / "emulation-library-cache-v1.json"


def group_game_kinds(
    catalog: Sequence[Any], library: Sequence[Mapping[str, Any]]
) -> dict[str, str]:
    """Games that open in a group from their page: PSP, and GBA by its file format."""
    formats = {str(row.get("id")): str(row.get("format") or "").casefold() for row in library}
    kinds: dict[str, str] = {}
    for game in catalog:
        if game.kind != "emulation":
            continue
        if game.platform == "playstation-portable":
            kinds[game.id] = "psp"
        elif game.platform == "nintendo-handheld" and formats.get(game.id) in {"gba", "agb"}:
            kinds[game.id] = "gba"
    return kinds


def start_group_game(
    game_id: str,
    kinds: Mapping[str, str],
    *,
    psp: Callable[[str], Mapping[str, Any]] | None,
    gba: Callable[[str, list[str]], Mapping[str, Any]] | None,
    devices: Callable[[], list[str]],
) -> Mapping[str, Any]:
    """Open a group game in the emulator its system links with."""
    kind = kinds.get(game_id)
    if kind == "gba" and gba is not None:
        return gba(game_id, devices())
    if kind == "psp" and psp is not None:
        return psp(game_id)
    raise SteamZeroError("E-CONTENT-UNSUPPORTED", detail="Este jogo não abre em grupo.")


def group_game_ids(catalog: Sequence[Any], library: Sequence[Mapping[str, Any]]) -> tuple[str, ...]:
    return tuple(group_game_kinds(catalog, library))


def _read_library_payload(
    path: Path | None,
) -> tuple[list[Mapping[str, Any]], Mapping[str, Any] | None]:
    """Lê o acervo, achando-o sozinho quando ninguém disse onde está.

    Quem abre o Launcher pelo entry point não passa ``--library``, e sem isso a
    home abria vazia mesmo com a biblioteca canônica cheia. O argumento continua
    valendo para apontar outro arquivo; a ausência dele deixou de significar
    "sem acervo".

    Aceita as duas formas: a lista crua que o argumento sempre aceitou, e o
    envelope ``{"games": [...]}`` que a varredura publica. Sem isso, apontar
    ``--library`` para a propria biblioteca canônica devolvia vazio.
    """
    source = path if path is not None else canonical_library_path()
    try:
        descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return [], None
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_LIBRARY_BYTES:
            return [], None
        encoded = stream.read(_MAX_LIBRARY_BYTES + 1)
    if len(encoded) > _MAX_LIBRARY_BYTES:
        return [], None
    try:
        payload = json.loads(encoded.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return [], None
    # An empty object marks a valid raw-list source for the availability read
    # model without pretending that it supplied scan counters.
    envelope = payload if isinstance(payload, Mapping) else {}
    if isinstance(payload, Mapping):
        payload = payload.get("games")
    if not isinstance(payload, list):
        return [], None
    return [item for item in payload if isinstance(item, Mapping)], envelope


def _read_library(path: Path | None) -> list[Mapping[str, Any]]:
    return _read_library_payload(path)[0]


def _context_path() -> Path:
    return paths.state_home() / "launcher" / "return.json"


def _configure_isolated_xdg(root: Path) -> Path:
    """Isolate XDG homes while retaining the caller's validated compositor socket."""
    candidate = Path(root).expanduser()
    if candidate.is_symlink():
        raise ValueError("a raiz isolada não pode ser link simbólico")
    home = Path.home().resolve()
    prospective = candidate.resolve(strict=False)
    if prospective == home or home in prospective.parents:
        raise ValueError("a raiz isolada precisa ficar fora do diretório pessoal")
    if not candidate.exists():
        fs.ensure_dir(candidate, mode=0o700)
    resolved = candidate.resolve(strict=True)
    if resolved == home or home in resolved.parents:
        raise ValueError("a raiz isolada precisa ficar fora do diretório pessoal")
    root_mode = stat.S_IMODE(resolved.stat().st_mode)
    if root_mode & 0o077:
        raise ValueError("a raiz isolada precisa ter permissões privadas (0700)")

    raw_display = os.environ.get("WAYLAND_DISPLAY", "")
    resolved_endpoint: Path | None = None
    if not raw_display or not raw_display.strip():
        if not os.environ.get("DISPLAY", "").strip():
            raise ValueError(
                "WAYLAND_DISPLAY ausente e DISPLAY ausente; a sessão gráfica não está disponível"
            )
    else:
        display_path = Path(raw_display)
        if display_path.is_absolute():
            endpoint = display_path
        else:
            runtime_value = os.environ.get("XDG_RUNTIME_DIR", "")
            if not runtime_value or not runtime_value.strip():
                raise ValueError("XDG_RUNTIME_DIR ausente para resolver o socket Wayland")
            runtime = Path(runtime_value)
            if not runtime.is_absolute() or runtime.is_symlink():
                raise ValueError("XDG_RUNTIME_DIR original é inválido para a sessão Wayland")
            try:
                runtime_info = runtime.stat()
            except OSError as exc:
                raise ValueError("XDG_RUNTIME_DIR original não está disponível") from exc
            if (
                not stat.S_ISDIR(runtime_info.st_mode)
                or runtime_info.st_uid != os.getuid()
                or stat.S_IMODE(runtime_info.st_mode) & 0o077
            ):
                raise ValueError("XDG_RUNTIME_DIR original não é privado e pertence ao usuário")
            if raw_display in {".", ".."} or "/" in raw_display:
                raise ValueError("WAYLAND_DISPLAY relativo precisa ser um nome de socket")
            endpoint = runtime / raw_display
        try:
            endpoint_info = endpoint.lstat()
        except (OSError, RuntimeError) as exc:
            raise ValueError("o socket Wayland original não está disponível") from exc
        if not stat.S_ISSOCK(endpoint_info.st_mode) or endpoint_info.st_uid != os.getuid():
            raise ValueError("WAYLAND_DISPLAY não aponta para um socket do usuário atual")
        try:
            resolved_endpoint = endpoint.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ValueError("o socket Wayland original não pôde ser resolvido") from exc

    for variable, name in (
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_DATA_HOME", "data"),
        ("XDG_STATE_HOME", "state"),
        ("XDG_CACHE_HOME", "cache"),
        ("XDG_RUNTIME_DIR", "runtime"),
    ):
        directory = resolved / name
        if directory.is_symlink():
            raise ValueError(f"{name} isolado não pode ser link simbólico")
        try:
            fs.ensure_private_child(resolved, name, mode=0o700)
        except OSError as exc:
            raise ValueError(
                f"{name} isolado precisa ser um diretório privado (0700) sem links"
            ) from exc
        os.environ[variable] = str(directory)
    # libwayland and Qt interpret an absolute WAYLAND_DISPLAY as the exact
    # socket address, independent of the private XDG_RUNTIME_DIR above.
    if resolved_endpoint is None:
        os.environ.pop("WAYLAND_DISPLAY", None)
    else:
        os.environ["WAYLAND_DISPLAY"] = str(resolved_endpoint)
    return resolved


@dataclass
class LauncherCatalogSnapshot:
    library: list[Mapping[str, Any]]
    payload: Mapping[str, Any] | None
    descriptive: Mapping[str, Any]
    emulation: tuple[CatalogGame, ...]
    steam: tuple[CatalogGame, ...]
    catalog: tuple[CatalogGame, ...]
    sections: tuple[HomeSection, ...]
    titles: dict[str, str]
    covers: dict[str, str]
    metadata: dict[str, dict[str, Any]]
    records: tuple[dict[str, Any], ...]


def _launcher_catalog_snapshot(path: Path | None, *, isolated: bool) -> LauncherCatalogSnapshot:
    from steamzero.adapters.launcher_game_metadata import launcher_game_metadata
    from steamzero.launcher.cinema import cinema_metadata

    library, payload = _read_library_payload(path)

    descriptive = launcher_game_metadata(
        paths.state_db(), [str(record["id"]) for record in library if record.get("id")]
    )
    projected_library: list[Mapping[str, Any]] = []
    for cached_record in library:
        fields = descriptive.get(str(cached_record.get("id")), {}).get("fields", {})
        metadata_record = {**cached_record, **fields}
        if "releaseDate" in fields:
            # Journey derives year from releaseDate. A stale cache alias must
            # not override the Central's canonical date; keep it as fallback
            # only when there is no persisted date.
            metadata_record.pop("year", None)
        projected_library.append(metadata_record)
    library = projected_library
    emulation = catalog_games(library)
    steam = () if isolated else _steam_catalog()
    catalog = (*emulation, *steam)
    sections = _sections_from_catalog(catalog) + _sections_from_collections(emulation)
    titles = {game.id: game.title for game in catalog}
    covers = {game.id: game.cover_url for game in catalog if game.cover_url}

    registry_media = launcher_media_metadata(
        media_root=paths.media_dir(),
        platform_by_game={game.id: game.platform for game in catalog},
    )
    metadata = {game_id: dict(fields) for game_id, fields in registry_media.items()}
    for record in library:
        game_id = record.get("id")
        if not game_id:
            continue
        projected = cinema_metadata(record)
        if str(game_id) in descriptive:
            projected["gameMetadata"] = descriptive[str(game_id)]
        projected.update(registry_media.get(str(game_id), {}))
        metadata[str(game_id)] = projected
        if not covers.get(str(game_id)):
            cover_url = projected.get("coverUrl")
            if isinstance(cover_url, str) and cover_url:
                covers[str(game_id)] = cover_url
    for game_id, fields in registry_media.items():
        cover_url = fields.get("coverUrl")
        if isinstance(cover_url, str) and cover_url:
            covers[game_id] = cover_url

    catalog_records = _search_catalog_records(catalog, library)
    return LauncherCatalogSnapshot(
        library,
        payload,
        descriptive,
        emulation,
        steam,
        catalog,
        sections,
        titles,
        covers,
        metadata,
        catalog_records,
    )


def _journey_catalog_rows(
    snapshot: LauncherCatalogSnapshot,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    catalog, catalog_records, metadata = snapshot.catalog, snapshot.records, snapshot.metadata
    kind_by_game_id = {game.id: game.kind for game in catalog}
    journey_rows = []
    for record in catalog_records:
        game_id = str(record.get("id", ""))
        row = project_game_row(
            dict(record),
            source="steam" if kind_by_game_id.get(game_id) == "steam" else "emulation",
        )
        if row is not None:
            row.update(project_public_media(metadata.get(game_id, {})))
            journey_rows.append(row)
    platform_rows_by_id: dict[str, dict[str, Any]] = {}
    for game in catalog:
        platform_id = game.platform or "outros"
        platform_row = platform_rows_by_id.setdefault(
            platform_id,
            {
                "id": platform_id,
                "name": game.platform_label or _platform_label(platform_id),
                "shortName": game.platform_label or _platform_label(platform_id),
                "state": "available",
                "gameCount": 0,
            },
        )
        platform_row["gameCount"] += 1
    available = snapshot.payload is not None or bool(snapshot.library) or bool(snapshot.steam)
    return journey_rows, list(platform_rows_by_id.values()), available


class LaunchRouter:
    """Decide a rota de lançamento de cada jogo e delega o spawn ao adapter.

    A home do Launcher é da biblioteca canônica de emulação, então cada item é
    lançado pela rota de produto ``emulation launch --game-id``. A rota por tipo
    de jogo é uma discriminação futura (Steam AppID → wrapper Steam), feita aqui
    pelo ``kind`` do registro — nunca pela mesma chamada genérica.
    """

    def __init__(
        self,
        *,
        on_spawn: Spawn,
        context_path: Path,
        executable: Callable[[], str] | None = None,
        kinds: Mapping[str, str] | None = None,
        steam_executable: Callable[[], str | None] | None = None,
        receipt_spawner: ReceiptSpawner | None = None,
    ) -> None:
        self._spawn = on_spawn
        self._context_path = Path(context_path)
        self._executable = executable or _steamzero_executable
        self._kinds = dict(kinds or {})
        self._steam_executable = steam_executable or _steam_executable
        self._receipt_spawner = receipt_spawner or spawn_receipt

    def replace_kinds(self, kinds: Mapping[str, str]) -> None:
        """Atualiza as rotas após a releitura do catálogo."""
        self._kinds = dict(kinds)

    def launch(
        self,
        game_id: str,
        focus_id: str = "",
        *,
        bezel_resource: str = "aura-default",
        checkpoint_id: str | None = None,
    ) -> LaunchAttempt | None:
        """Lança o jogo e devolve a tentativa com recibo capturável.

        Cada pedido tem um requestId próprio: correlacionar resposta a pedido é
        o que impede uma tentativa antiga de liberar ou encerrar uma nova. A
        rota Steam devolve ``None`` — ``steam://rungameid`` não produz recibo
        JSON e o encerramento do cliente Steam não é o encerramento do jogo; o
        contrato de confirmação é da rota de emulação.
        """
        request_id = ids.new_ulid()
        if self._kinds.get(game_id) == "steam":
            if bezel_resource != "aura-default" or checkpoint_id is not None:
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED",
                    detail="bezel customizado não está disponível para lançamentos Steam",
                )
            plan = LaunchPlan(
                game_id=game_id,
                argv=self._steam_argv(game_id),
                focus_id=focus_id or f"{_DEFAULT_SECTION}:{game_id}",
                context_path=self._context_path,
            )
            launch_detached(plan, spawn=self._spawn)
            return None
        executable = self._executable()
        # ``--json`` é o que o adapter de recibo consome: uma linha de
        # envelope no stdout, aceita ou notStarted, sem saída humana.
        argv: tuple[str, ...] = (executable, "emulation", "launch", "--game-id", game_id)
        if bezel_resource != "aura-default":
            argv = (*argv, "--bezel-resource", bezel_resource)
        if checkpoint_id is not None:
            argv = (*argv, "--checkpoint-id", checkpoint_id)
        argv = (*argv, "--json", "--launch-request-id", request_id)
        plan = LaunchPlan(
            game_id=game_id,
            argv=argv,
            focus_id=focus_id or f"{_DEFAULT_SECTION}:{game_id}",
            context_path=self._context_path,
            launch_request_id=request_id,
        )
        collected: list[LaunchAttempt] = []

        def _receipt_spawn(spawn_argv: tuple[str, ...]) -> int:
            attempt = self._receipt_spawner(spawn_argv, request_id=request_id, game_id=game_id)
            collected.append(attempt)
            return attempt.pid

        launch_detached(plan, spawn=_receipt_spawn)
        return collected[0] if collected else None

    def readiness(self, game_id: str) -> Mapping[str, Any]:
        """Pergunta ao produto se o jogo pode abrir, sem iniciar nada.

        Falha ao perguntar (timeout, saída ilegível) NÃO bloqueia: o preflight
        do próprio ``emulation launch`` continua sendo a autoridade e reporta
        o motivo real. Bloquear aqui por defeito da consulta seria inventar uma
        recusa.
        """
        if self._kinds.get(game_id, "emulation") != "emulation":
            return {"playable": True}
        data = query_product(self._executable(), "readiness", game_id, timeout=20)
        return data if data is not None and "playable" in data else {"playable": True}

    def readiness_observation(self, game_id: str) -> Mapping[str, Any]:
        """A bounded read for details; fail-open launch permission is not proof."""
        if self._kinds.get(game_id, "emulation") != "emulation":
            return {"playable": None}
        data = query_product(self._executable(), "readiness", game_id, timeout=2)
        return data if data is not None else {"playable": None}

    def checkpoints(self, game_id: str) -> Mapping[str, Any]:
        if self._kinds.get(game_id, "emulation") != "emulation":
            raise ValueError("checkpoints indisponíveis para este jogo")
        data = query_product(self._executable(), "checkpoints", game_id, timeout=20)
        if (
            data is None
            or data.get("gameId") != game_id
            or not isinstance(data.get("saveStates"), dict)
        ):
            raise ValueError("não foi possível consultar os checkpoints deste jogo")
        return data

    def recover_checkpoint(
        self, game_id: str, checkpoint_id: str, revision: str
    ) -> Mapping[str, Any]:
        return recover_checkpoint_backup(self._executable(), game_id, checkpoint_id, revision)

    def restore_native_save(self, game_id: str, save_key: str, backup_id: str) -> Mapping[str, Any]:
        return restore_native_save_backup(self._executable(), game_id, save_key, backup_id)

    def group_target(self, game_id: str) -> Mapping[str, Any]:
        """Validate a PSP game for group play through the product."""
        if self._kinds.get(game_id, "emulation") != "emulation":
            raise ValueError("jogo indisponível em grupo")
        data = query_product(self._executable(), "group-target", game_id, timeout=20)
        if data is None or data.get("gameId") != game_id:
            raise ValueError("Confira o jogo e o PPSSPP na Central antes de jogar em grupo.")
        return data

    def link_target(self, game_id: str) -> Mapping[str, Any]:
        """Validate a Game Boy game for the linked pair through the product."""
        if self._kinds.get(game_id, "emulation") != "emulation":
            raise ValueError("jogo indisponível em dupla")
        data = query_product(self._executable(), "link-target", game_id, timeout=20)
        if data is None or data.get("gameId") != game_id:
            raise ValueError("Confira o jogo e o núcleo TGB Dual na Central.")
        return data

    def prepare(self, game_id: str) -> Mapping[str, Any]:
        """Prepara o jogo (extrai archive) pelo produto; sem iniciar nada."""
        data = query_product(self._executable(), "prepare", game_id, timeout=3600)
        return (
            data
            if data is not None
            else {
                "prepared": False,
                "reason": "a preparação não pôde ser executada",
            }
        )

    def recover_session(self, game_id: str, session_id: str) -> Mapping[str, Any]:
        data = query_product(
            self._executable(), "recover", game_id, timeout=3, session_id=session_id
        )
        return data if data is not None else {"status": "blocked", "state": "unknown"}

    def _steam_argv(self, app_id: str) -> tuple[str, ...]:
        if not app_id.isdigit() or len(app_id) > 32:
            raise SteamZeroError("E-API-SCHEMA", detail="AppID Steam inválido")
        executable = self._steam_executable()
        if executable is None:
            raise SteamZeroError("E-COMPONENT-DEGRADED", detail="cliente Steam não encontrado")
        return (executable, f"steam://rungameid/{app_id}")


def _steam_executable() -> str | None:
    return shutil.which("steam")


def _steam_catalog() -> tuple[CatalogGame, ...]:
    """Lê o acervo Steam sem impedir a home quando a leitura degrada."""
    try:
        from steamzero.adapters.launcher_steam import steam_catalog_games

        return steam_catalog_games()
    except Exception:
        return ()


def _steamzero_executable() -> str:
    """Caminho absoluto do `steamzero` para lançar o jogo desacoplado.

    O processo nasce em sessão própria (`start_new_session`) e pode não herdar
    o PATH do launcher. ``shutil.which`` resolve o binário publicado; a falha
    em encontrá-lo é uma falha de integração (o instalador publica
    ``/usr/local/bin/steamzero``) e aparece como erro do spawn, que o
    ``launch_detached`` converte em contexto limpo + exceção — nunca sucesso
    vazio.
    """
    resolved = None
    for candidate in ("/usr/local/bin/steamzero", "/usr/bin/steamzero", "steamzero"):
        path = candidate if "/" in candidate else shutil.which(candidate)
        if not path or not Path(path).is_file():
            continue
        resolved = str(Path(path).resolve())
        break
    if resolved is None:
        raise OSError("steamzero CLI não encontrado no PATH do launcher")
    return resolved


def _sections_from_catalog(catalog: Sequence[CatalogGame]) -> tuple[HomeSection, ...]:
    """Agrupa a home por plataforma, preservando a primeira ordem de chegada.

    A home fullscreen agrupa por sistema: sem isso uma seção única com o acervo
    inteiro tornaria a navegação por controle impraticável. Um jogo cuja
    plataforma não tem seção conhecida cai em ``outros``.
    """
    grouped: dict[str, list[str]] = {}
    labels: dict[str, str] = {}
    for game in catalog:
        section = game.platform or "outros"
        section_title = game.platform_label or _platform_label(section)
        try:
            HomeSection(id=section, title=section_title, items=(game.id,))
        except ValueError:
            # A recusa pode ser da seção OU do item, e a mensagem não era
            # consultada. Reagir sempre como se fosse a seção fazia a segunda
            # tentativa levantar de novo quando o id do jogo é que estava fora
            # do contrato — e, por estar fora do try, ela derrubava a home
            # inteira por causa de um registro. Aqui a distinção é explícita:
            # seção ruim tem fallback, item ruim descarta só aquele jogo, como
            # build_sections já fazia.
            try:
                HomeSection(id="outros", title="outros", items=(game.id,))
            except ValueError:
                continue
            section = "outros"
        grouped.setdefault(section, []).append(game.id)
        # The first catalog item is authoritative for the section label. Steam
        # and imported records may not carry a manifest label, so later items
        # must not overwrite a resolved human name with a technical id.
        labels.setdefault(section, section_title)
    return tuple(
        HomeSection(
            id=name,
            title=_SECTION_TITLES.get(name, labels.get(name, name)),
            items=tuple(items),
        )
        for name, items in grouped.items()
    )


def _search_catalog_records(
    catalog: Sequence[CatalogGame], library: Sequence[Mapping[str, Any]]
) -> tuple[dict[str, Any], ...]:
    """Join canonical catalog identity with source scope for bridge search."""
    source_by_id = {str(record.get("id")): record for record in library if record.get("id")}
    records: list[dict[str, Any]] = []
    for game in catalog:
        record = dict(source_by_id.get(game.id, {}))
        record.update(
            {
                "id": game.id,
                "title": game.title,
                "platform": game.platform,
                "platformLabel": game.platform_label,
                "titleVariants": list(game.title_variants),
            }
        )
        record.setdefault("platformId", game.platform)
        record.setdefault("systemId", record.get("system") or game.platform)
        record.setdefault("system", record.get("systemId") or game.platform)
        if game.cover_url:
            record.setdefault("coverUrl", game.cover_url)
        records.append(record)
    return tuple(records)


def _sections_from_collections(catalog: Sequence[CatalogGame]) -> tuple[HomeSection, ...]:
    """Adiciona uma seção por coleção persistida, com os membros jogáveis.

    Usa o `CollectionManager` do domínio para resolver as regras (tag/favorite)
    — o Launcher não reimplementa a lógica de coleção. Só entram coleções com
    pelo menos um membro presente no acervo; uma coleção vazia não viraria
    uma seção sem jogos na home.
    """
    from steamzero.domain.collections import CollectionManager

    # O gameRef da coleção usa o prefixo `emulation:` (contrato do domínio);
    # o id do Launcher é o id canônico da biblioteca sem o prefixo.
    games = [{"gameRef": f"emulation:{game.id}"} for game in catalog]
    try:
        state = CollectionManager().state(games)
    except Exception:
        return ()
    sections: list[HomeSection] = []
    for collection in state.get("collections", []):
        title = str(collection.get("name") or "")
        members = tuple(
            str(member).removeprefix("emulation:")
            for member in collection.get("members", [])
            if str(member).startswith("emulation:")
        )
        if not title or not members:
            continue
        try:
            sections.append(
                HomeSection(
                    id=f"collection-{collection.get('id', '')}",
                    title=title,
                    items=members,
                )
            )
        except ValueError:
            continue
    return tuple(sections)


def _host_accessibility() -> dict[str, Any]:
    """Herda as preferências de acessibilidade do host (sem mutar nada).

    Usa as MESMAS probes do dashboard desktop, para que o Launcher respeite o
    alto contraste e a redução de movimento que o usuário já configurou no
    Plasma. Em ambiente sem `kreadconfig6` (ex.: sessão sem Plasma) degrada
    para os padrões — nunca quebra o lançamento.
    """
    from steamzero.adapters.desktop_kde import (
        high_contrast_enabled,
        host_text_scale,
        reduced_motion_enabled,
    )

    return {
        "highContrast": high_contrast_enabled(),
        "reducedMotion": reduced_motion_enabled(),
        "visualScale": host_text_scale(),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session-menu", action="store_true", help="alterna o menu do jogo ativo")
    parser.add_argument("--library", type=Path, default=None)
    parser.add_argument(
        "--isolated-library",
        action="store_true",
        help="usa somente --library, XDG sintético e desativa lançamentos",
    )
    parser.add_argument(
        "--isolated-root",
        type=Path,
        default=None,
        help="raiz privada fora de HOME para config/data/state/cache/runtime sintéticos",
    )
    parser.add_argument("--context", type=Path, default=None)
    parser.add_argument("--desktop-return", choices=("close", "open"), default=None)
    parser.add_argument(
        "--title-mode",
        choices=TITLE_VARIANT_MODES,
        default="full",
        help="forma do nome exibida no launcher (as variantes também são publicadas)",
    )
    args = parser.parse_args(argv)
    if args.session_menu:
        from steamzero.adapters.launcher_menu_trigger import request_session_menu

        if request_session_menu():
            return 0
        sys.stderr.write("Nenhuma sessão ativa respondeu ao atalho do menu.\n")
        return 3
    if args.isolated_library and args.library is None:
        parser.error("--isolated-library exige um arquivo --library explícito")
    if args.isolated_library and args.isolated_root is None:
        parser.error("--isolated-library exige --isolated-root fora do diretório pessoal")
    if not args.isolated_library and args.isolated_root is not None:
        parser.error("--isolated-root só pode ser usado com --isolated-library")
    if args.isolated_library:
        try:
            isolated_root = _configure_isolated_xdg(args.isolated_root)
        except (OSError, ValueError) as exc:
            parser.error(f"raiz isolada indisponível: {exc}")
        if args.context is not None:
            context_candidate = args.context.expanduser()
            if context_candidate.is_symlink():
                parser.error("--context isolado não pode ser link simbólico")
            state_root = (isolated_root / "state").resolve()
            resolved_context = context_candidate.resolve(strict=False)
            if state_root not in resolved_context.parents:
                parser.error("--context precisa ficar dentro do XDG_STATE_HOME isolado")

    from steamzero.adapters.controller_board import ControllerBoard
    from steamzero.adapters.gamepad_navigation import GamepadNavigator
    from steamzero.adapters.launcher_session import observe_game_session, running_game_session
    from steamzero.adapters.roblox_discovery import RobloxDiscovery
    from steamzero.adapters.split_play import GbLinkPlay, PspGroupPlay, SplitPlayService

    # Any gamepad navigates the Launcher; STEAMZERO_GAMEPAD_NAVIGATION=0 turns it off.
    navigator = (
        None
        if args.isolated_library or os.environ.get("STEAMZERO_GAMEPAD_NAVIGATION") == "0"
        else GamepadNavigator()
    )
    from steamzero.adapters.launcher_process import (
        LibraryAddOpener,
        spawn_detached,
        transmission_settings_opener,
    )
    from steamzero.adapters.launcher_ui import LauncherBridge, launch_launcher_ui
    from steamzero.adapters.minecraft_journey import MinecraftJourney
    from steamzero.adapters.roblox_favorites import RobloxFavorites

    context_path = args.context or _context_path()
    # V1 restaura foco uma vez. V2 mantém a referência até novo lançamento
    # explícito validado; sua presença não comprova que o jogo iniciou.
    restored_context = consume_context(context_path)
    return_context = restored_context if isinstance(restored_context, Mapping) else None

    snapshot = _launcher_catalog_snapshot(args.library, isolated=args.isolated_library)
    library, payload, catalog = snapshot.library, snapshot.payload, snapshot.catalog
    sections, titles, covers = snapshot.sections, snapshot.titles, snapshot.covers

    router = LaunchRouter(
        on_spawn=spawn_detached,
        context_path=context_path,
        kinds={game.id: game.kind for game in catalog},
    )

    def launch_game(game_id: str, focus_id: str) -> LaunchAttempt | None:
        if args.isolated_library:
            raise SteamZeroError(
                "E-API-UNKNOWN-ACTION",
                detail="lançamento não publicado no modo de catálogo isolado",
            )
        return router.launch(game_id, focus_id)

    def launch_game_with_bezel(
        game_id: str, focus_id: str, bezel_resource: str
    ) -> LaunchAttempt | None:
        if args.isolated_library:
            raise SteamZeroError(
                "E-API-UNKNOWN-ACTION",
                detail="lançamento não publicado no modo de catálogo isolado",
            )
        return router.launch(game_id, focus_id, bezel_resource=bezel_resource)

    def launch_game_with_checkpoint(
        game_id: str, focus_id: str, checkpoint_id: str
    ) -> LaunchAttempt | None:
        if args.isolated_library:
            raise SteamZeroError("E-API-UNKNOWN-ACTION", detail="catálogo isolado")
        return router.launch(game_id, focus_id, checkpoint_id=checkpoint_id)

    accessibility = (
        {"highContrast": False, "reducedMotion": False, "visualScale": 1.0}
        if args.isolated_library
        else _host_accessibility()
    )
    from steamzero.adapters.session_overlay import SessionOverlayAdapter

    if args.isolated_library:
        observe_session = None
        session_by_id = None
        session_overlay = None
        hd_pack_profile = None
    else:
        from steamzero.adapters.launcher_session import observe_game_session
        from steamzero.adapters.session_control import resolve_remote_session_control

        def observe_session(game_id: str) -> dict[str, Any]:
            return observe_game_session(paths.state_db(), game_id)

        def session_by_id(game_id: str, session_id: str) -> dict[str, Any]:
            return observe_game_session(paths.state_db(), game_id, session_id=session_id)

        def hd_pack_profile(
            game_id: str, session_id: str, mode: MesenHdPack | None
        ) -> Mapping[str, Any]:
            control = resolve_remote_session_control(session_id, game_id, observe=observe_session)
            if control is None:
                raise RuntimeError("O canal da sessão não está disponível.")
            return control.hd_pack_profile(mode)

        session_overlay = SessionOverlayAdapter(
            observe=observe_session,
            resolve_control=lambda session_id, game_id: cast(
                Any,
                resolve_remote_session_control(session_id, game_id, observe=observe_session),
            ),
        )

    metadata, catalog_records = snapshot.metadata, snapshot.records
    journey_rows, journey_platforms, source_available = _journey_catalog_rows(snapshot)
    published_journey_models = {
        "library.games": journey_public_field_types(),
        "library.platforms": {
            "id": "string",
            "name": "string",
            "shortName": "string",
            "state": "string",
            "gameCount": "integer",
        },
    }
    journey_read_models = {
        "library.games": journey_rows if source_available else None,
        "library.platforms": journey_platforms if source_available else None,
    }
    journey_states = {
        "library.games": "available" if source_available else "unavailable",
        "library.platforms": "available" if source_available else "unavailable",
    }
    collections_stamp = journey_collection_stamp()
    for source_id, model in journey_library_sources(
        journey_rows if source_available else None
    ).items():
        journey_read_models[source_id] = model["rows"]
        published_journey_models[source_id] = model["fields"]
        journey_states[source_id] = model["state"]

    def refresh_journey_collections() -> Mapping[str, Any]:
        nonlocal collections_stamp
        stamp = journey_collection_stamp()
        if stamp == collections_stamp:
            return {}
        collections_stamp = stamp
        game_rows = journey_rows if source_available else None
        return {
            **journey_library_sources(game_rows),
            "library.games": {"rows": game_rows, "state": journey_states["library.games"]},
        }

    journey_runtime = None
    journey_diagnostic: dict[str, str] = {
        "code": "JOURNEY-NOT-ACTIVE",
        "message": "Nenhuma Jornada foi ativada; a Home AURA continua disponível.",
        "recoveryAction": "activate-in-studio",
    }
    try:
        from steamzero.adapters.authored_bezel import authored_bezel_reference
        from steamzero.adapters.theme_catalog import ThemeCatalog
        from steamzero.core import paths as core_paths
        from steamzero.domain.experience_journey import JourneyStore
        from steamzero.domain.theme_effects import PerformanceTier

        journey_store = JourneyStore(core_paths.data_home() / "journeys")
        active_journey_id = journey_store.active_id()
        if active_journey_id is not None:
            document = journey_store.load(active_journey_id)
            theme_catalog = ThemeCatalog()
            theme_entries = {str(item.get("id")): item for item in theme_catalog.list_catalog()}
            resolved_themes: dict[str, dict[str, Any]] = {}

            def resolve_journey_theme(_menu_id: str, appearance: object) -> Mapping[str, Any]:
                if isinstance(appearance, Mapping) and appearance.get("mode") == "authored-scene":
                    from steamzero.adapters.scene_studio import resolve_journey_authored_scene

                    authored = resolve_journey_authored_scene(
                        str(appearance["projectId"]), str(appearance["sceneId"])
                    )
                    base = resolve_journey_theme(_menu_id, None)
                    theme = dict(base)
                    theme.pop("compiledScene", None)
                    theme["requestedSceneId"] = (
                        f"authored:{appearance['projectId']}/{appearance['sceneId']}"
                    )
                    theme["sceneResolutionState"] = (
                        authored["state"]
                        if authored["state"] in ("resolved", "degraded")
                        else "failed"
                    )
                    theme["sceneDiagnostic"] = authored["diagnostic"]
                    if authored["scene"] is not None:
                        theme["compiledScene"] = authored["scene"]
                        theme["sceneFidelity"] = authored["fidelity"]
                        theme["sceneRevision"] = authored["revision"]
                    return theme
                if isinstance(appearance, Mapping) and appearance.get("mode") == "imported-scene":
                    from steamzero.domain.theme_scene import resolve_journey_imported_scene

                    scene_id = str(appearance["sceneId"])
                    base = resolve_journey_theme(_menu_id, None)
                    imported = resolve_journey_imported_scene(scene_id)
                    theme = dict(base)
                    theme.pop("compiledScene", None)
                    theme["requestedSceneId"] = scene_id
                    theme["sceneResolutionState"] = (
                        imported["state"]
                        if imported["state"] in ("resolved", "degraded")
                        else "failed"
                    )
                    theme["sceneDiagnostic"] = imported["diagnostic"]
                    if imported["scene"] is not None:
                        theme["compiledScene"] = imported["scene"]
                        theme["sceneFidelity"] = imported["fidelity"]
                    return theme
                requested_theme_id = (
                    str(appearance.get("themeId"))
                    if isinstance(appearance, Mapping)
                    and appearance.get("mode") == "custom"
                    and isinstance(appearance.get("themeId"), str)
                    else "org.steamzero.aura"
                    if isinstance(appearance, Mapping) and appearance.get("mode") == "inherit-aura"
                    else "org.steamzero.default"
                )
                if requested_theme_id not in resolved_themes:
                    resolved = theme_catalog.resolve(
                        requested_theme_id,
                        performance_tier=PerformanceTier.BALANCED,
                        high_contrast=bool(accessibility.get("highContrast", False)),
                        reduced_motion=bool(accessibility.get("reducedMotion", False)),
                    )
                    theme = resolved.to_theme_qml_object()
                    entry = theme_entries.get(requested_theme_id, {})
                    entry_state = str(entry.get("state", ""))
                    resolution_state = (
                        "resolved"
                        if resolved.id == requested_theme_id
                        else "invalid"
                        if entry_state == "invalid"
                        else "incompatible"
                        if entry_state == "incompatible"
                        else "missing-reference"
                    )
                    theme["requestedThemeId"] = requested_theme_id
                    theme["resolutionState"] = resolution_state
                    theme["resolutionDiagnostic"] = (
                        ""
                        if resolution_state == "resolved"
                        else str(
                            entry.get("error")
                            or (
                                "Tema ausente, inválido ou incompatível; "
                                "a composição nativa usa AURA."
                            )
                        )[:240]
                    )
                    xml_scene = _render_journey_xml_scene(requested_theme_id)
                    theme["sceneResolutionState"] = xml_scene["state"]
                    theme["sceneDiagnostic"] = xml_scene["diagnostic"]
                    if xml_scene["scene"] is not None:
                        theme["compiledScene"] = xml_scene["scene"]
                    resolved_themes[requested_theme_id] = theme
                return resolved_themes[requested_theme_id]

            journey_runtime = JourneyRuntime(
                document,
                read_models=journey_read_models,
                published_read_models=published_journey_models,
                source_states=journey_states,
                launchable_game_ids=(
                    [] if args.isolated_library else [game.id for game in catalog]
                ),
                theme_resolver=resolve_journey_theme,
                bezel_resolver=(None if args.isolated_library else resolve_bezel_resource),
                authored_bezel_reference=authored_bezel_reference,
                refresh_sources=refresh_journey_collections,
            )
            journey_diagnostic = {}
    except Exception:
        # A damaged active package never blocks the user's existing Home.
        journey_runtime = None
        journey_diagnostic = {
            "code": "JOURNEY-ACTIVE-PACKAGE-UNAVAILABLE",
            "message": (
                "A Jornada ativa não pôde ser carregada. A Home AURA continua disponível; "
                "reabra o Studio para revisar o documento."
            ),
            "recoveryAction": "review-active-journey",
        }

    refresh_lock = threading.Lock()

    def refresh_catalog() -> None:
        nonlocal journey_rows, source_available, collections_stamp, snapshot
        with refresh_lock:
            updated = _launcher_catalog_snapshot(args.library, isolated=args.isolated_library)
            if updated.payload is None and snapshot.payload is not None:
                raise ValueError("O índice da biblioteca está indisponível.")
            rows, platforms, available = _journey_catalog_rows(updated)
            state = "available" if available else "unavailable"
            public_rows = rows if available else None
            sources = {
                "library.games": {"rows": public_rows, "state": state},
                "library.platforms": {"rows": platforms if available else None, "state": state},
                **journey_library_sources(public_rows),
            }
            summary = {
                **catalog_summary(updated.payload, updated.catalog, updated.library),
                "emulationIndexAvailable": updated.payload is not None,
            }
            if journey_runtime is not None:
                journey_runtime.replace_public_catalog(
                    sources, [] if args.isolated_library else [game.id for game in updated.catalog]
                )
            journey_rows, source_available = rows, available
            journey_states["library.games"] = state
            collections_stamp = journey_collection_stamp()
            router.replace_kinds({game.id: game.kind for game in updated.catalog})
            group_kinds.clear()
            group_kinds.update(group_game_kinds(updated.catalog, updated.library))
            bridge.replace_catalog(
                sections=updated.sections,
                titles=updated.titles,
                covers=updated.covers,
                metadata=updated.metadata,
                records=updated.records,
                variants={game.id: game.title_variants for game in updated.catalog},
                summary=summary,
                checkpoint_game_ids=tuple(
                    game.id for game in updated.catalog if game.kind == "emulation"
                ),
                group_game_ids=tuple(group_kinds),
            )
            snapshot = updated

    library_opener = None if args.isolated_library else LibraryAddOpener()
    minecraft_journey = (
        None if args.isolated_library else MinecraftJourney(persist_preparations=True)
    )
    # A second controller can join a running split-capable game from its Start button.
    split_enabled = not args.isolated_library and os.environ.get("STEAMZERO_SPLIT_PLAY") != "0"
    controller_board = ControllerBoard.host()

    def group_host_device() -> str | None:
        # The controller that pressed Play leads; otherwise the board's player 1.
        if navigator is not None:
            last = navigator.status().get("lastControllerId")
            if isinstance(last, str):
                return last
        seated = [row for row in controller_board.view()["devices"] if row.get("player") == 1]
        return str(seated[0]["id"]) if seated else None

    def end_solo_session(game_id: str, session_id: str) -> bool:
        # The session's own exit lets the emulator write the game's save first.
        if session_overlay is None:
            return False
        result = session_overlay.dispatch(game_id, session_id, "exit", confirmed=True).to_dict()
        if result.get("accepted") is not True:
            return False
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            observed = observe_game_session(paths.state_db(), game_id, session_id=session_id)
            if observed.get("state") in {"closed", "failed"}:
                return True
            time.sleep(0.25)
        return False

    psp_group = (
        PspGroupPlay(
            target=router.group_target,
            host_device=group_host_device,
        )
        if split_enabled
        else None
    )
    game_boy_pair = (
        GbLinkPlay(
            running=lambda: running_game_session(paths.state_db()),
            target=router.link_target,
            end_solo=end_solo_session,
            host_device=group_host_device,
        )
        if split_enabled and session_overlay is not None
        else None
    )
    group_kinds = group_game_kinds(catalog, library)

    def group_devices() -> list[str]:
        # The controller that pressed Play leads; then the board's order.
        rows = sorted(
            controller_board.view()["devices"], key=lambda row: int(row.get("player") or 9)
        )
        return [
            device
            for device in dict.fromkeys([group_host_device() or "", *(str(r["id"]) for r in rows)])
            if device
        ]

    def start_group(game_id: str) -> Mapping[str, Any]:
        return start_group_game(
            game_id,
            group_kinds,
            psp=psp_group.start if psp_group is not None else None,
            gba=game_boy_pair.start_group if game_boy_pair is not None else None,
            devices=group_devices,
        )

    def group_active() -> bool:
        return bool(
            (psp_group is not None and psp_group.active)
            or (game_boy_pair is not None and game_boy_pair.active)
        )

    split_play = (
        SplitPlayService(minecraft=minecraft_journey, psp=psp_group, game_boy=game_boy_pair)
        if split_enabled
        else None
    )
    central_opener = None if args.isolated_library else LibraryAddOpener("emulators")
    bridge = LauncherBridge(
        sections=sections,
        titles=titles,
        title_variants={game.id: game.title_variants for game in catalog},
        title_mode=args.title_mode,
        covers=covers,
        catalog_records=catalog_records,
        metadata=metadata,
        session_observer=observe_session,
        session_by_id=session_by_id,
        recover_session=None if args.isolated_library else router.recover_session,
        session_overlay=session_overlay,
        context_path=context_path,
        on_launch=launch_game,
        on_launch_bezel=launch_game_with_bezel,
        on_launch_checkpoint=None if args.isolated_library else launch_game_with_checkpoint,
        checkpoints=None if args.isolated_library else router.checkpoints,
        recover_checkpoint=None if args.isolated_library else router.recover_checkpoint,
        restore_native_save=None if args.isolated_library else router.restore_native_save,
        checkpoint_game_ids=tuple(game.id for game in catalog if game.kind == "emulation"),
        readiness=None if args.isolated_library else router.readiness,
        prepare=None if args.isolated_library else router.prepare,
        readiness_observer=None if args.isolated_library else router.readiness_observation,
        accessibility=accessibility,
        return_context=return_context,
        catalog_summary={
            **catalog_summary(payload, catalog, library),
            "emulationIndexAvailable": payload is not None,
        },
        journey_runtime=journey_runtime,
        journey_diagnostic=journey_diagnostic,
        controllers=controller_board,
        gamepad_navigator=navigator,
        group_play=start_group if split_enabled else None,
        group_active=group_active if split_enabled else None,
        group_game_ids=group_game_ids(catalog, library),
        open_transmission=None if args.isolated_library else transmission_settings_opener(),
        open_library=library_opener,
        open_central=central_opener,
        library_window_open=library_opener.is_open if library_opener is not None else None,
        refresh_library=refresh_catalog,
        hd_pack_profile=hd_pack_profile,
        minecraft=minecraft_journey,
        roblox=None if args.isolated_library else RobloxFavorites(discovery=RobloxDiscovery.host()),
    )
    if navigator is not None:
        navigator.start()
    if split_play is not None:
        split_play.start()
    try:
        if args.desktop_return is not None:
            return launch_launcher_ui(bridge, desktop_return=args.desktop_return)
        return launch_launcher_ui(bridge)
    finally:
        if navigator is not None:
            navigator.close()
        if split_play is not None:
            split_play.close()
        if psp_group is not None:
            psp_group.close()
        if game_boy_pair is not None:
            game_boy_pair.close()


if __name__ == "__main__":  # pragma: no cover - entry point
    raise SystemExit(main())
