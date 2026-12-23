# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Da instalação até a cena que o renderizador consegue desenhar.

Fecha o vão entre o que ``scene_esde`` compila e o que a UI mostra. Antes disto
o tema instalado existia como blob e como IR, e não como pixel.

Três coisas acontecem aqui, e nenhuma delas pertence às camadas vizinhas:

1. o grafo de XML é materializado num diretório efêmero — e SÓ o grafo de XML.
   ``resolve_includes`` valida contenção por caminho, e reproduzir essa validação
   sobre um leitor em memória duplicaria a regra que protege contra travessia.
   Os XML somam alguns MB no maior tema medido; a arte, que é o peso, continua
   no store;
2. cada asset do IR vira um caminho de blob, resolvido pelo manifesto. O IR
   carrega caminho relativo ao tema, que não existe no disco: sem esta tradução
   o renderizador pediria arquivo inexistente e desenharia vazio;
3. o que não resolve é REPORTADO, não omitido. Uma cena que esconde o asset
   faltante parece completa e mente sobre a fidelidade.
"""

from __future__ import annotations

import contextlib
import copy
import dataclasses
import fcntl
import json
import math
import os
import re
import stat
import xml.etree.ElementTree as ET
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from steamzero.core import fs, ids, paths
from steamzero.core.errors import SteamZeroError
from steamzero.domain import scene_esde, theme_assets, theme_import_esde_layout

#: Só o grafo de layout é materializado. Arte, fonte, som e vídeo continuam no
#: store e chegam ao renderizador por caminho de blob.
_LAYOUT_SUFFIX = ".xml"

#: Teto de segurança para a materialização. O maior tema medido tem 485 XML.
_MAX_LAYOUT_FILES = 2048


def _manifest_path(themes_root: Path, theme_id: str) -> Path:
    return themes_root / theme_id / "theme.json"


def load_manifest(themes_root: Path, theme_id: str) -> dict[str, Any]:
    """Lê o manifesto do tema instalado, falhando fechado."""
    path = _manifest_path(themes_root, theme_id)
    if not path.is_file():
        if path.parent.is_dir():
            # A pasta existe: é um pacote legado/incompleto, não um tema ausente.
            # A mensagem diz isso e que nada foi apagado; migrar ou remover é
            # decisão do usuário.
            raise SteamZeroError(
                "E-THEME-NOT-FOUND",
                detail=(
                    f"'{theme_id}' é uma pasta sem theme.json (formato legado); "
                    "foi preservada e não é aplicável até ser migrada"
                ),
            )
        raise SteamZeroError("E-THEME-NOT-FOUND", detail=f"tema '{theme_id}' não está instalado")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SteamZeroError(
            "E-THEME-MANIFEST", detail=f"manifesto ilegível de '{theme_id}': {exc}"
        ) from exc
    if not isinstance(manifest, dict) or not isinstance(manifest.get("assets"), dict):
        raise SteamZeroError("E-THEME-MANIFEST", detail=f"manifesto inválido de '{theme_id}'")
    return manifest


def _digest_of(manifest: dict[str, Any], relative: str) -> str | None:
    entry = manifest["assets"].get(relative)
    if isinstance(entry, dict):
        digest = entry.get("digest")
        return digest if isinstance(digest, str) else None
    return None


def materialize_layout(
    manifest: dict[str, Any],
    store: theme_assets.ThemeAssetStore,
    destination: Path,
) -> int:
    """Escreve os XML do tema em ``destination``, preservando a hierarquia.

    A hierarquia importa: ``<include>./_inc/x.xml</include>` é relativo ao
    arquivo que o declara, então achatar os nomes quebraria a resolução.
    """
    fs.ensure_dir(destination)
    written = 0
    for relative in sorted(manifest["assets"]):
        if not relative.endswith(_LAYOUT_SUFFIX):
            continue
        if written >= _MAX_LAYOUT_FILES:
            raise SteamZeroError(
                "E-THEME-UNSAFE",
                detail=f"tema declara mais de {_MAX_LAYOUT_FILES} arquivos de layout",
            )
        digest = _digest_of(manifest, relative)
        if digest is None or not store.has(digest):
            # Blob ausente para um XML é dado faltando, não motivo para abortar:
            # o include correspondente vai aparecer em `missing` com o nome.
            continue
        target = destination / relative
        fs.ensure_dir(target.parent)
        fs.write_atomic(target, store.read(digest))
        written += 1
    return written


def _resolve_assets(
    scene: dict[str, Any],
    manifest: dict[str, Any],
    store: theme_assets.ThemeAssetStore,
    *,
    system_id: str | None,
) -> dict[str, Any]:
    """Troca caminho de tema por caminho de blob, e diz o que não trocou."""
    resolved = 0
    missing: list[str] = []
    pending_template: list[str] = []

    for view in scene.get("views", []):
        for element in view.get("elements", []):
            relative = element.get("asset")
            if relative is None:
                template = element.get("assetTemplate")
                if isinstance(template, dict) and template.get("pattern"):
                    if system_id is None:
                        # Sem sistema em foco o template não tem valor: escolher
                        # um por conta própria daria ao tema a identidade de um
                        # console arbitrário.
                        pending_template.append(str(element.get("id")))
                        continue
                    relative = scene_esde.resolve_asset_template(
                        str(template["pattern"]), system_id
                    )
                else:
                    continue
            digest = _digest_of(manifest, str(relative))
            if digest is None or not store.has(digest):
                missing.append(str(relative))
                continue
            element["source"] = store.blob_path(digest).as_uri()
            resolved += 1

    return {
        "resolved": resolved,
        "missing": sorted(set(missing)),
        "awaitingSystem": sorted(set(pending_template)),
    }


def available_selections_for(
    theme_id: str,
    *,
    themes_root: Path | None = None,
    store: theme_assets.ThemeAssetStore | None = None,
    workspace: Path | None = None,
) -> dict[str, list[str]]:
    """As dimensões que o tema declara, lidas da árvore RESOLVIDA.

    Lê-las só do ``theme.xml`` devolveria uma lista curta e errada: no xmb-menu
    os ``<colorScheme>`` moram em ``colors.xml`` e as proporções em arquivos
    próprios. Oferecer ao usuário uma lista incompleta o faria escolher entre
    opções que não são as do tema — e ficar sem as que carregam a geometria.
    """
    root = themes_root if themes_root is not None else paths.themes_dir()
    assets = store if store is not None else theme_assets.ThemeAssetStore(paths.theme_assets_dir())
    manifest = load_manifest(root, theme_id)
    scratch = workspace if workspace is not None else paths.staging_dir() / f"select-{theme_id}"
    with contextlib.suppress(OSError):
        fs.remove_tree(scratch)
    try:
        materialize_layout(manifest, assets, scratch)
        entry = scratch / "theme.xml"
        if not entry.is_file():
            return {}
        # Sem seleção, todos os blocos são seguidos: é o que torna a lista
        # completa em vez de refletir uma escolha já feita.
        resolved = theme_import_esde_layout.resolve_includes(entry, theme_root=scratch)
        return scene_esde.available_selections(resolved.root)
    finally:
        fs.remove_tree(scratch)


#: Dimensões que ganham o padrão do tema quando ninguém escolheu. ``language``
#: fica de fora: não há seletor para ele e o padrão do ES-DE é o do sistema.
_DEFAULTED_DIMENSIONS = (
    ("aspectRatio", "aspect_ratio"),
    ("colorScheme", "color_scheme"),
    ("fontSize", "font_size"),
    ("variant", "variant"),
)


#: Proporção de referência quando o consumidor não informa a da tela.
_REFERENCE_ASPECT = 16 / 9


def _aspect_value(name: str) -> float | None:
    width, _, height = name.partition(":")
    try:
        ratio = float(width) / float(height)
    except (ValueError, ZeroDivisionError):
        return None
    return ratio if ratio > 0 else None


def _theme_default(dimension: str, declared: list[str]) -> str:
    """O valor que o ES-DE usa quando o usuário não escolheu a dimensão.

    É o primeiro que o tema declara, com duas exceções do próprio ES-DE: o
    corpo de fonte parte de ``medium`` e a proporção é a declarada mais próxima
    da tela. Aqui a tela é a referência 16:9; quem conhece a proporção real a
    passa explícita na seleção.
    """
    if dimension == "fontSize" and "medium" in declared:
        return "medium"
    if dimension == "aspectRatio":
        measured = [
            (abs(ratio - _REFERENCE_ASPECT), name)
            for name in declared
            if (ratio := _aspect_value(name)) is not None
        ]
        if measured:
            return min(measured, key=lambda pair: pair[0])[1]
    return declared[0]


def effective_selection(
    selection: scene_esde.Selection | None, declared: dict[str, list[str]]
) -> tuple[scene_esde.Selection, dict[str, str]]:
    """Completa a seleção com o padrão do tema e diz quais dimensões completou.

    Compilar com a dimensão vazia não é "o padrão do tema": é não seguir bloco
    nenhum, e nos temas medidos a geometria mora nesses blocos — a cena
    compilava com 1 de 16 elementos posicionados e o painel ficava em branco.
    """
    chosen = selection or scene_esde.Selection()
    defaulted: dict[str, str] = {}
    for dimension, attribute in _DEFAULTED_DIMENSIONS:
        options = declared.get(dimension) or []
        if getattr(chosen, attribute) or not options:
            continue
        defaulted[attribute] = _theme_default(dimension, options)
    if not defaulted:
        return chosen, {}
    by_dimension = {
        dimension: defaulted[attribute]
        for dimension, attribute in _DEFAULTED_DIMENSIONS
        if attribute in defaulted
    }
    return dataclasses.replace(chosen, **defaulted), by_dimension


def render_scene(
    theme_id: str,
    *,
    themes_root: Path | None = None,
    store: theme_assets.ThemeAssetStore | None = None,
    system_id: str | None = None,
    selection: scene_esde.Selection | None = None,
    workspace: Path | None = None,
) -> dict[str, Any]:
    """Compila o tema instalado e devolve a cena com os assets já resolvidos."""
    root = themes_root if themes_root is not None else paths.themes_dir()
    assets = store if store is not None else theme_assets.ThemeAssetStore(paths.theme_assets_dir())
    manifest = load_manifest(root, theme_id)

    scratch = workspace if workspace is not None else paths.staging_for(f"scene-{ids.new_ulid()}")
    if workspace is not None:
        with contextlib.suppress(OSError):
            fs.remove_tree(scratch)
    try:
        materialize_layout(manifest, assets, scratch)
        entry = scratch / "theme.xml"
        if not entry.is_file():
            raise SteamZeroError(
                "E-THEME-MANIFEST", detail=f"tema '{theme_id}' não declara theme.xml"
            )
        # Sem seleção todos os blocos são seguidos: é a lista completa do que
        # o tema declara, de onde sai o padrão de cada dimensão não escolhida.
        declared = scene_esde.available_selections(
            theme_import_esde_layout.resolve_includes(entry, theme_root=scratch).root
        )
        selection, defaulted = effective_selection(selection, declared)
        includes = theme_import_esde_layout.resolve_includes(
            entry, theme_root=scratch, system_id=system_id, selection=selection
        )
        scene = scene_esde.compile_theme(
            ET.tostring(includes.root, encoding="unicode"),
            theme_id=theme_id,
            name=manifest.get("name"),
            author=manifest.get("author"),
            license_id=manifest.get("license"),
            selection=selection,
        )
    finally:
        fs.remove_tree(scratch)

    assets_report = _resolve_assets(scene, manifest, assets, system_id=system_id)
    fidelity = scene_esde.fidelity_report(scene)
    return {
        "themeId": theme_id,
        "version": manifest.get("version"),
        "systemId": system_id,
        "selection": {"effective": selection.to_dict(), "themeDefault": defaulted},
        "scene": scene,
        "fidelity": fidelity,
        "assets": assets_report,
        "includes": {
            "included": len(includes.included),
            "missing": sorted(includes.missing),
            "unresolved": sorted(includes.unresolved),
            "refused": sorted(includes.refused),
        },
    }


#: Tela de referência quando o layout RetroFE não declara `width`/`height`.
_RETROFE_DEFAULT_CANVAS = {"width": 1920.0, "height": 1080.0}
_RETROFE_X_KEYS = ("x", "width", "maxWidth", "xOffset")
_RETROFE_Y_KEYS = ("y", "height", "maxHeight", "yOffset")


def _retrofe_fraction(value: object, extent: float) -> object:
    if isinstance(value, int | float) and not isinstance(value, bool):
        normalized = value / extent
    elif isinstance(value, str) and value.endswith("%"):
        try:
            normalized = float(value[:-1]) / 100.0
        except ValueError:
            return value
    else:
        return value
    return normalized if math.isfinite(normalized) else value


def _normalize_retrofe_scene(scene: dict[str, Any]) -> dict[str, Any]:
    """Converte pixels/percentuais do IR RetroFE nas frações que o renderizador de cena lê.

    O SceneEsdeView interpreta ``x/y/width/height`` como fração da tela; o IR do
    RetroFE guarda pixels do canvas do layout (ou ``"50%"``). Sem esta conversão o
    mesmo tema importado desenhava um logo de 200 px com 160 000 px de largura.
    A cena armazenada permanece intacta; só a saída de render é normalizada.
    """
    out = copy.deepcopy(scene)
    for view in out.get("views", []):
        canvas = view.get("canvas") or _RETROFE_DEFAULT_CANVAS
        for element in view.get("elements", []):
            layout = element.get("layout")
            if not isinstance(layout, dict):
                continue
            appearance = element.setdefault("appearance", {})
            if "alpha" in layout:
                appearance["opacity"] = layout["alpha"]
            if "layer" in layout:
                appearance["layer"] = layout["layer"]
            if "fontSize" in layout:
                layout["fontSize"] /= canvas["height"]
            for keys, extent in (
                (_RETROFE_X_KEYS, canvas["width"]),
                (_RETROFE_Y_KEYS, canvas["height"]),
            ):
                for key in keys:
                    if key in layout:
                        layout[key] = _retrofe_fraction(layout[key], extent)
            events = element.get("on")
            timelines = [events.get(name) for name in ("enter", "exit") if isinstance(events, dict)]
            blocks = [b for t in timelines if isinstance(t, list) for b in t]
            for block in blocks:
                clips = block.get("animations") if isinstance(block, dict) else None
                for clip in clips if isinstance(clips, list) else ():
                    if not isinstance(clip, dict):
                        continue
                    axis = clip.get("property")
                    if axis not in ("x", "y"):
                        continue
                    extent = canvas["width" if axis == "x" else "height"]
                    for endpoint in ("from", "to"):
                        if endpoint in clip:
                            clip[endpoint] = _retrofe_fraction(clip[endpoint], extent)
        view["coordinateSpace"] = "normalized"
    return out


_MAX_IMPORTED_SCENE_BYTES = 32 * 1024 * 1024
_MAX_SCENE_FILES = 2048


def _read_imported_json(path: Path, limit: int = _MAX_IMPORTED_SCENE_BYTES) -> Any:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with os.fdopen(os.open(path.name, flags, dir_fd=directory), "rb") as stream:
            metadata = os.fstat(stream.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > limit:
                raise ValueError("arquivo de cena fora do limite")
            raw = stream.read(limit + 1)
    finally:
        os.close(directory)
    if len(raw) > limit:
        raise ValueError("arquivo de cena fora do limite")
    return json.loads(raw)


@contextlib.contextmanager
def imported_scene_publication(
    *, create: bool, shared: bool = False, root: Path | None = None
) -> Iterator[None]:
    root = root if root is not None else paths.scenes_dir()
    if create and not root.exists():
        fs.ensure_dir(root, mode=0o700)
    try:
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        if create:
            raise
        yield
        return
    except OSError as exc:
        raise SteamZeroError("E-THEME-UNSAFE", detail="diretório RetroFE indisponível") from exc
    try:
        try:
            mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
            fcntl.flock(directory, mode | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SteamZeroError(
                "E-TX-LOCKED", detail="aguarde a gravação ou limpeza da biblioteca RetroFE"
            ) from exc
        yield
    finally:
        os.close(directory)


def validate_imported_pair(target: Path, manifest_path: Path, scene_id: str) -> None:
    try:
        scene = _read_imported_json(target)
        manifest = _read_imported_json(manifest_path)
        if (
            not isinstance(scene, dict)
            or scene.get("schemaVersion") != 1
            or scene.get("id") != scene_id
            or not isinstance(scene.get("views"), list)
            or not isinstance(manifest, dict)
            or manifest.get("schemaVersion") != 1
            or manifest.get("sceneId") != scene_id
            or not isinstance(manifest.get("assets"), dict)
        ):
            raise ValueError("par de cena inválido")
        _check_scene_revision(target, manifest)
    except (OSError, ValueError, RecursionError) as exc:
        raise SteamZeroError(
            "E-THEME-MANIFEST", detail="par RetroFE incompleto ou conflitante"
        ) from exc


def _check_scene_revision(target: Path, manifest: dict[str, Any]) -> None:
    if "sceneSha256" in manifest:
        if (
            not target.is_file()
            or target.is_symlink()
            or target.stat().st_size > _MAX_IMPORTED_SCENE_BYTES
        ):
            raise ValueError("cena ausente ou inválida")
        if fs.hash_file(target, algo="sha256") != manifest["sceneSha256"]:
            raise ValueError("revisão da cena divergente")


def imported_live_digests() -> set[str]:
    from steamzero.domain.theme_import_retrofe import SCENE_ID

    root = paths.scenes_dir()
    if root.is_symlink():
        raise SteamZeroError("E-THEME-UNSAFE", detail="diretório RetroFE é um link")
    manifests: set[str] = set()
    scenes: set[str] = set()
    live: set[str] = set()
    budget = _MAX_IMPORTED_SCENE_BYTES
    try:
        with os.scandir(root) as entries:
            for index, entry in enumerate(entries):
                if index >= _MAX_SCENE_FILES:
                    raise SteamZeroError("E-THEME-LIMIT", detail="cenas RetroFE demais para limpar")
                identity, suffix = os.path.splitext(entry.name)
                if suffix != ".json" or not SCENE_ID.fullmatch(identity):
                    continue
                if not entry.is_file(follow_symlinks=False):
                    raise ValueError("artefato RetroFE não é um arquivo regular")
                if not identity.endswith(".assets"):
                    scenes.add(identity)
                    continue
                limit = min(budget, 2 * 1024 * 1024)
                budget -= entry.stat(follow_symlinks=False).st_size
                record = _read_imported_json(Path(entry.path), limit)
                if not isinstance(record, dict):
                    raise ValueError("metadados RetroFE inválidos")
                if record.get("id") == identity and isinstance(record.get("views"), list):
                    scenes.add(identity)
                    continue
                scene_id = identity.removesuffix(".assets")
                assets = record.get("assets")
                if (
                    record.get("schemaVersion") != 1
                    or record.get("sceneId") != scene_id
                    or not isinstance(assets, dict)
                    or any(
                        not isinstance(value, dict)
                        or not isinstance(digest := value.get("digest"), str)
                        or not re.fullmatch(r"[a-f0-9]{64}", digest)
                        for value in assets.values()
                    )
                ):
                    raise ValueError("manifesto RetroFE inválido")
                _check_scene_revision(root / f"{scene_id}.json", record)
                manifests.add(scene_id)
                live.update(theme_assets.live_digests([record]))
    except FileNotFoundError:
        if root.exists():
            raise SteamZeroError(
                "E-THEME-MANIFEST", detail="a biblioteca RetroFE mudou durante a limpeza"
            ) from None
    except (OSError, ValueError, RecursionError) as exc:
        raise SteamZeroError(
            "E-THEME-MANIFEST", detail="metadados RetroFE ilegíveis impedem a limpeza"
        ) from exc
    if scenes - manifests:
        raise SteamZeroError("E-THEME-MANIFEST", detail="cena RetroFE sem manifesto de assets")
    return live


def list_imported_scene_ids() -> list[str]:
    from steamzero.domain.theme_import_retrofe import SCENE_ID

    root = paths.scenes_dir()
    if root.is_symlink():
        return []
    ids = []
    try:
        with os.scandir(root) as entries:
            for index, entry in enumerate(entries):
                if index >= _MAX_SCENE_FILES:
                    return []
                if not entry.name.endswith(".json"):
                    continue
                scene_id = entry.name.removesuffix(".json")
                if len(scene_id) <= 128 and SCENE_ID.fullmatch(scene_id):
                    manifest = root / f"{scene_id}.assets.json"
                    if (
                        entry.is_file(follow_symlinks=False)
                        and manifest.is_file()
                        and not manifest.is_symlink()
                    ):
                        ids.append(scene_id)
    except OSError:
        return []
    return sorted(ids)


def render_imported_scene(
    scene_id: str,
    *,
    scenes_root: Path | None = None,
    store: theme_assets.ThemeAssetStore | None = None,
) -> dict[str, Any]:
    """Cena importada (RetroFE) resolvida como a de um tema instalado.

    Mesmo contrato de saída de :func:`render_scene` e a mesma resolução de
    assets: importar sem poder renderizar deixava o pacote sem consumidor.
    """
    from steamzero.domain import theme_import_retrofe

    if not theme_import_retrofe.SCENE_ID.fullmatch(scene_id):
        raise SteamZeroError("E-THEME-MANIFEST", detail="identificador de cena RetroFE inválido")
    root = scenes_root if scenes_root is not None else paths.scenes_dir()
    assets = store if store is not None else theme_assets.ThemeAssetStore(paths.theme_assets_dir())
    with imported_scene_publication(create=False, shared=True, root=root):
        return _render_imported_scene(scene_id, root, assets)


def _render_imported_scene(
    scene_id: str, root: Path, assets: theme_assets.ThemeAssetStore
) -> dict[str, Any]:
    from steamzero.domain import scene_retrofe

    scene_path = root / f"{scene_id}.json"
    manifest_path = root / f"{scene_id}.assets.json"
    if root.is_symlink() or scene_path.is_symlink():
        raise SteamZeroError("E-THEME-UNSAFE", detail="cena RetroFE não pode ser um link")
    try:
        scene = _read_imported_json(scene_path)
    except FileNotFoundError:
        raise SteamZeroError(
            "E-THEME-NOT-FOUND", detail=f"cena '{scene_id}' não está importada"
        ) from None
    except (OSError, ValueError, RecursionError) as exc:
        raise SteamZeroError("E-THEME-MANIFEST", detail=f"cena '{scene_id}' ilegível") from exc
    try:
        manifest = _read_imported_json(manifest_path)
        if isinstance(manifest, dict):
            _check_scene_revision(scene_path, manifest)
    except FileNotFoundError:
        manifest = {"schemaVersion": 1, "sceneId": scene_id, "assets": {}}
    except (OSError, ValueError, RecursionError) as exc:
        raise SteamZeroError("E-THEME-MANIFEST", detail="assets RetroFE ilegíveis") from exc
    views = scene.get("views") if isinstance(scene, dict) else None
    if (
        not isinstance(scene, dict)
        or scene.get("id") != scene_id
        or scene.get("schemaVersion") != 1
        or not isinstance(views, list)
        or not 1 <= len(views) <= 16
        or not isinstance(manifest, dict)
        or manifest.get("schemaVersion") != 1
        or manifest.get("sceneId") != scene_id
        or not isinstance(manifest.get("assets"), dict)
    ):
        raise SteamZeroError("E-THEME-MANIFEST", detail=f"cena '{scene_id}' inválida")
    for view in views:
        elements = view.get("elements") if isinstance(view, dict) else None
        if not isinstance(elements, list) or len(elements) > 512:
            raise SteamZeroError("E-THEME-MANIFEST", detail="elementos RetroFE inválidos")
        for element in elements:
            if not isinstance(element, dict):
                raise SteamZeroError("E-THEME-MANIFEST", detail="elemento RetroFE inválido")
            element.pop("source", None)
    try:
        report = _resolve_assets(scene, manifest, assets, system_id=None)
        normalized = _normalize_retrofe_scene(scene)
        fidelity = scene_retrofe.fidelity_report(scene)
    except (KeyError, TypeError, ValueError, ArithmeticError, RecursionError) as exc:
        raise SteamZeroError("E-THEME-MANIFEST", detail=f"cena '{scene_id}' inválida") from exc
    return {
        "themeId": scene_id,
        "origin": "retrofe",
        "systemId": None,
        "scene": normalized,
        "fidelity": fidelity,
        "assets": report,
    }


def resolve_journey_imported_scene(scene_id: str) -> dict[str, Any]:
    """Publish the saved scene and any resolution loss to both Journey consumers."""
    try:
        rendered = render_imported_scene(scene_id)
    except SteamZeroError as exc:
        return {
            "state": {
                "E-THEME-NOT-FOUND": "missing",
                "E-TX-LOCKED": "busy",
            }.get(exc.code, "failed"),
            "scene": None,
            "diagnostic": str(exc.detail or "Cena RetroFE indisponível.")[:240],
        }
    missing_assets = bool(rendered["assets"]["missing"])
    return {
        "state": "degraded" if missing_assets else "resolved",
        "scene": rendered["scene"],
        "assets": rendered["assets"],
        "fidelity": rendered["fidelity"],
        "diagnostic": "A cena RetroFE tem imagens ou sons ausentes." if missing_assets else "",
    }


def resolve_journey_esde_scene(
    theme_id: str,
    *,
    themes_root: Path | None = None,
    asset_store: theme_assets.ThemeAssetStore | None = None,
) -> dict[str, Any]:
    """Resolve an imported portable XML scene for the Studio and Launcher.

    The XML compiler and blob store remain the authority for includes and
    assets. A missing XML entry is a normal omission; a declared but invalid
    scene returns a visible diagnostic while leaving the native Cinema path
    available as fallback.
    """
    if not re.fullmatch(r"[a-z0-9]+(?:[.-][a-z0-9]+)+", theme_id):
        return {
            "state": "failed",
            "scene": None,
            "diagnostic": "O identificador da cena XML não é válido.",
        }
    root = Path(themes_root) if themes_root is not None else paths.themes_dir()
    package = root / theme_id
    manifest_path = package / "theme.json"
    if package.is_symlink() or manifest_path.is_symlink():
        return {
            "state": "failed",
            "scene": None,
            "diagnostic": "O pacote da cena XML não pode ser um link simbólico.",
        }
    if not manifest_path.is_file():
        return {"state": "omitted", "scene": None, "diagnostic": ""}
    try:
        manifest = load_manifest(root, theme_id)
    except Exception as exc:
        return {
            "state": "failed",
            "scene": None,
            "diagnostic": str(getattr(exc, "detail", "O manifesto XML não pôde ser lido."))[:240],
        }
    declared_assets = manifest.get("assets")
    if not isinstance(declared_assets, Mapping) or "theme.xml" not in declared_assets:
        return {"state": "omitted", "scene": None, "diagnostic": ""}
    store = asset_store or theme_assets.ThemeAssetStore(paths.theme_assets_dir())
    try:
        rendered = render_scene(theme_id, themes_root=root, store=store)
    except Exception as exc:
        return {
            "state": "failed",
            "scene": None,
            "diagnostic": str(getattr(exc, "detail", "A cena XML não pôde ser compilada."))[:240],
        }
    scene = rendered.get("scene")
    if not isinstance(scene, Mapping) or not isinstance(scene.get("views"), list):
        return {
            "state": "failed",
            "scene": None,
            "diagnostic": "O compilador não publicou uma cena XML utilizável.",
        }
    assets = rendered.get("assets")
    includes = rendered.get("includes")
    unresolved = bool(
        (isinstance(assets, Mapping) and assets.get("missing"))
        or (
            isinstance(includes, Mapping)
            and (includes.get("missing") or includes.get("unresolved") or includes.get("refused"))
        )
    )
    return {
        "state": "degraded" if unresolved else "resolved",
        "scene": dict(scene),
        "version": str(rendered.get("version") or "unknown"),
        "diagnostic": (
            "A cena XML foi compilada com referências ausentes; "
            "o renderizador preservará o fallback."
            if unresolved
            else ""
        ),
    }
