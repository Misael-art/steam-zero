# SPDX-License-Identifier: GPL-3.0-or-later
"""Individual game files are added in place with a platform the user chose."""

import json
from pathlib import Path

import pytest

from steamzero.adapters.emulation import EmulationController
from steamzero.core.errors import SteamZeroError
from steamzero.core.state import StateStore
from steamzero.domain.switch_roots import root_id


@pytest.fixture
def controller(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    instance = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    yield instance
    instance.close()


def _apply(controller: EmulationController, payload: dict) -> dict:
    planned = controller.plan_action(payload)
    return controller.apply_action(planned["planId"], planned["confirmToken"])


def _games(controller: EmulationController) -> list[dict]:
    return controller._load_library_cache()[0]


def test_added_file_is_published_without_touching_the_original(
    controller: EmulationController, tmp_path: Path
) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    game = downloads / "Example Quest.nes"
    game.write_bytes(b"NES\x1a owned fixture")
    sibling = downloads / "Other.nes"
    sibling.write_bytes(b"NES\x1a sibling")
    before = (game.read_bytes(), game.stat().st_mtime_ns)

    _apply(
        controller,
        {"actionId": "library.file.add", "path": str(game), "platformId": "nes-famicom"},
    )
    controller.scan_library()
    games = _games(controller)
    # Only the chosen file enters; its folder is not registered as a root.
    assert [row["name"] for row in games] == ["Example Quest"]
    assert games[0]["platform"] == "nes-famicom"
    assert games[0]["addedFile"] is True
    assert (game.read_bytes(), game.stat().st_mtime_ns) == before
    assert str(downloads) not in controller.library_roots()

    # The added file passes the same source checks the launch uses.
    assert controller._current_game(games[0]["id"])["path"] == str(game.resolve())
    with pytest.raises(SteamZeroError, match="fora das bibliotecas"):
        controller._root_for_game(sibling.resolve())
    with pytest.raises(SteamZeroError, match="só podem ser removidos da biblioteca"):
        controller.plan_action({"actionId": "game.delete", "gameId": games[0]["id"]})

    with pytest.raises(SteamZeroError, match="já foi adicionado"):
        controller.plan_action(
            {"actionId": "library.file.add", "path": str(game), "platformId": "nes-famicom"}
        )

    _apply(controller, {"actionId": f"library.file.remove:{root_id(game.resolve())}"})
    controller.scan_library()
    assert _games(controller) == []
    assert game.read_bytes() == before[0]


def test_added_file_rejects_unsupported_format_unknown_platform_and_links(
    controller: EmulationController, tmp_path: Path
) -> None:
    tmp_path.joinpath("notes.txt").write_text("not a game")
    with pytest.raises(SteamZeroError, match="formato"):
        controller.plan_action(
            {
                "actionId": "library.file.add",
                "path": str(tmp_path / "notes.txt"),
                "platformId": "nes-famicom",
            }
        )
    game = tmp_path / "Game.nes"
    game.write_bytes(b"NES\x1a")
    with pytest.raises(SteamZeroError, match="plataforma desconhecida"):
        controller.plan_action(
            {"actionId": "library.file.add", "path": str(game), "platformId": "nope"}
        )
    link = tmp_path / "Link.nes"
    link.symlink_to(game)
    with pytest.raises(SteamZeroError, match="links simbólicos"):
        controller.plan_action(
            {"actionId": "library.file.add", "path": str(link), "platformId": "nes-famicom"}
        )
    with pytest.raises(SteamZeroError, match="não foi encontrado"):
        controller.plan_action(
            {
                "actionId": "library.file.add",
                "path": str(tmp_path / "missing.nes"),
                "platformId": "nes-famicom",
            }
        )
    with pytest.raises(SteamZeroError, match="não registrado"):
        controller.plan_action({"actionId": f"library.file.remove:{'0' * 24}"})


def test_added_file_survives_root_changes_and_stays_listed_while_unavailable(
    controller: EmulationController, tmp_path: Path
) -> None:
    usb = tmp_path / "usb"
    usb.mkdir()
    game = usb / "Portable.nes"
    game.write_bytes(b"NES\x1a portable")
    _apply(
        controller,
        {"actionId": "library.file.add", "path": str(game), "platformId": "nes-famicom"},
    )
    folder = tmp_path / "roms"
    folder.mkdir()
    _apply(controller, {"actionId": "library.root.add", "path": str(folder)})
    data = json.loads(controller._roots_path.read_text())
    # Writing the folder list keeps the added files.
    assert data["files"] == [{"path": str(game.resolve()), "platformId": "nes-famicom"}]

    controller.scan_library()
    original = _games(controller)[0]
    unplugged = tmp_path / "unplugged"
    usb.rename(unplugged)
    result = controller.scan_library()
    assert (result["addedFiles"], result["unavailableFiles"], result["games"]) == (1, 1, 1)
    offline = _games(controller)[0]
    assert offline["id"] == original["id"]
    assert offline["state"] == "unavailable"
    assert offline["unavailableFile"] == str(game.resolve())
    plan, removed, total = controller._projection_repair_plan()
    assert (removed, total) == (0, 1)
    controller.apply_action(plan.plan_id, plan.confirm_token)
    assert _games(controller)[0]["id"] == original["id"]
    with pytest.raises(SteamZeroError, match="reconecte"):
        controller._current_game(str(original["id"]))
    unplugged.rename(usb)
    controller.scan_library()
    restored = _games(controller)[0]
    assert restored["id"] == original["id"]
    assert not restored.get("sourceUnavailable")


def test_file_inside_a_library_folder_is_not_added_twice(
    controller: EmulationController, tmp_path: Path
) -> None:
    folder = tmp_path / "roms" / "nes"
    folder.mkdir(parents=True)
    game = folder / "Shared.nes"
    game.write_bytes(b"NES\x1a shared")
    _apply(controller, {"actionId": "library.root.add", "path": str(folder)})
    controller.scan_library()
    assert len(_games(controller)) == 1
    with pytest.raises(SteamZeroError, match="já está na biblioteca"):
        controller.plan_action(
            {"actionId": "library.file.add", "path": str(game), "platformId": "nes-famicom"}
        )


def test_added_file_offers_library_removal_instead_of_deleting_the_original(
    controller: EmulationController, tmp_path: Path
) -> None:
    game = tmp_path / "Kept.nes"
    game.write_bytes(b"NES\x1a kept")
    rows = [
        {"id": "a" * 24, "fingerprint": "f" * 64, "platformId": "nes-famicom", "path": str(game)},
        {
            "id": "b" * 24,
            "fingerprint": "e" * 64,
            "platformId": "nes-famicom",
            "path": str(game),
            "addedFile": True,
        },
    ]
    folder_game, added_game = controller._enrich_games(rows, [], {"status": "ok"}, {"status": "ok"})
    assert folder_game["deleteAction"]["id"] == f"game.delete:{'a' * 24}"
    assert folder_game["removeFromLibraryAction"] is None
    assert added_game["deleteAction"] is None
    assert added_game["removeFromLibraryAction"]["id"] == f"library.file.remove:{root_id(game)}"
