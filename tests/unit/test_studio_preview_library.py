# SPDX-License-Identifier: GPL-3.0-or-later

import json
from pathlib import Path

from steamzero.adapters.journey_studio import MAX_PREVIEW_ROWS
from steamzero.adapters.studio_preview_library import preview_retrofe_library


def _file(root: Path, relative: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"fixture")
    return path


def _catalog(root: Path) -> None:
    catalog = _file(root, "frontend/RetroFE/Config/platform-catalog.json")
    catalog.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "systems": [
                    {
                        "id": platform,
                        "rom_subdir": platform,
                        "display_name": name,
                        "extensions": ["zip"],
                    }
                    for platform, name in (("nes", "Nintendo NES"), ("snes", "Super Nintendo"))
                ],
            }
        ),
        encoding="utf-8",
    )


def test_preview_uses_only_exact_local_matches_and_keeps_missing_roles_absent(
    tmp_path: Path,
) -> None:
    root = tmp_path / "collection"
    _catalog(root)
    _file(root, "roms/nes/pt/Um Jogo.zip")
    _file(root, "roms/nes/us/Um Jogo.zip")
    _file(root, "roms/nes/Outro.zip")
    _file(root, "roms/nes/Papel.zip")
    _file(root, "roms/nes/Sem ROM.txt")
    _file(root, "roms/nes/updates/Atualização.zip")
    _file(root, "media/nes/video/Um Jogo.mp4")
    _file(root, "media/nes/video/Atualização.mp4")
    cover = _file(root, "media/nes/cover-front/pt/Um Jogo.png")
    video = _file(root, "media/nes/video/pt/Um Jogo.mp4")
    screenshot = _file(root, "media/nes/screenshot/Outro.png")
    flyer = _file(root, "media/nes/flyer/Outro.png")
    cartridge = _file(root, "media/nes/support-texture/Outro.png")
    _file(root, "media/nes/cover-front/Sem ROM.png")
    _file(root, "media/nes/cover-front/Órfão.png")
    outside = _file(tmp_path, "outside.png")
    (cover.parent.parent / "Papel.png").symlink_to(outside)
    _file(root, "roms/snes/Outro.zip")
    snes_cover = _file(root, "media/snes/cover-front/Outro.png")

    preview = preview_retrofe_library(root, preferred_platform="nes")
    assert preview["platformId"] == "nes"
    assert preview["total"] == 2
    first, second = preview["items"]
    assert first["title"] == "Um Jogo"
    assert first["coverUrl"] == cover.as_uri() and first["videoUrl"] == video.as_uri()
    assert second["title"] == "Outro"
    assert second["screenshotUrl"] == screenshot.as_uri()
    assert second["flyerUrl"] == flyer.as_uri()
    assert second["cartridgeUrl"] == cartridge.as_uri()
    assert "coverUrl" not in second and "videoUrl" not in second
    assert "path" not in first and "romPath" not in first
    assert (
        preview_retrofe_library(root, platform="snes")["items"][0]["coverUrl"]
        == snes_cover.as_uri()
    )
    assert preview_retrofe_library(root, platform="../nes")["state"] == "unavailable"
    assert preview_retrofe_library(tmp_path / "absent")["state"] == "unavailable"


def test_preview_pages_keep_unique_ids_and_clamp_after_removals(tmp_path: Path) -> None:
    _catalog(tmp_path)
    for index in range(MAX_PREVIEW_ROWS + 2):
        game = f"Jogo {index:03d}"
        _file(tmp_path, f"roms/nes/{game}.zip")
        _file(tmp_path, f"media/nes/cover-front/{game}.png")
    first = preview_retrofe_library(tmp_path)
    last = preview_retrofe_library(tmp_path, page=100)
    assert first["page"] == 0 and len(first["items"]) == MAX_PREVIEW_ROWS
    assert last["page"] == 1 and len(last["items"]) == 2
    assert {row["id"] for row in first["items"]}.isdisjoint(row["id"] for row in last["items"])
    (tmp_path / f"roms/nes/Jogo {MAX_PREVIEW_ROWS:03d}.zip").unlink()
    (tmp_path / f"roms/nes/Jogo {MAX_PREVIEW_ROWS + 1:03d}.zip").unlink()
    assert preview_retrofe_library(tmp_path, page=1)["page"] == 0


def test_collection_uses_retrofe_membership_and_order_instead_of_title_search(
    tmp_path: Path,
) -> None:
    _catalog(tmp_path)
    _file(tmp_path, "roms/nes/Primeiro.zip")
    _file(tmp_path, "roms/nes/Segundo.zip")
    _file(tmp_path, "roms/nes/Jogo da franquia.zip")
    _file(tmp_path, "media/nes/cover-front/Jogo da franquia.png")
    _file(tmp_path, "media/nes/cover-front/Primeiro.png")
    root = tmp_path / "frontend/RetroFE/collections"
    alias = _file(root, "Nome curado/settings.conf")
    alias.write_text("list.path = %BASE_ITEM_PATH%/nes\n", encoding="utf-8")
    members = _file(root, "Franquia/Nome curado.sub")
    members.write_text("Segundo\nPrimeiro\nSegundo\nInexistente\n", encoding="utf-8")
    data = preview_retrofe_library(tmp_path, collection="Franquia")
    assert data["collection"] == "Franquia"
    assert data["platformId"] == "nes"
    assert [row["title"] for row in data["items"]] == ["Segundo", "Primeiro"]
    assert "coverUrl" not in data["items"][0]
    assert preview_retrofe_library(tmp_path, collection="Outra")["state"] == "empty"


def test_retrofe_category_keeps_menu_order_and_only_exposes_typed_routes(tmp_path: Path) -> None:
    _catalog(tmp_path)
    collections = tmp_path / "frontend/RetroFE/collections"
    menu = _file(collections, "Principal/menu.txt")
    menu.write_text("Explorar\nConsole NES\nConfiguração\nAusente\n../../Fora\n", encoding="utf-8")
    _file(collections, "Explorar/menu.txt").write_text("Console NES\n", encoding="utf-8")
    _file(collections, "Console NES/Extra.sub")
    _file(collections, "Console NES/settings.conf").write_text(
        "list.path = %BASE_ITEM_PATH%/nes\n", encoding="utf-8"
    )
    _file(collections, "Configuração/include.txt").write_text("Tema A\n", encoding="utf-8")
    view = preview_retrofe_library(tmp_path, collection="Principal")
    assert view["menu"] and view["platforms"] == []
    assert [item["title"] for item in view["items"]] == [
        "Explorar",
        "Console NES",
        "Configuração",
        "Ausente",
        "../../Fora",
    ]
    assert [item.get("previewRoute") for item in view["items"]] == [
        {"kind": "collection", "name": "Explorar"},
        {"kind": "platform", "name": "nes"},
        {"kind": "collection", "name": "Configuração"},
        None,
        None,
    ]
    assert view["indexGroups"] == [
        {"index": 0, "letter": "E"},
        {"index": 1, "letter": "C"},
        {"index": 3, "letter": "A"},
        {"index": 4, "letter": "#"},
    ]
    options = preview_retrofe_library(tmp_path, collection="Configuração")
    assert "previewRoute" not in options["items"][0]
