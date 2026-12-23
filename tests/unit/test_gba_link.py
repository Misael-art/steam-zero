# SPDX-License-Identifier: GPL-3.0-or-later
"""Up to four linked GBAs in mGBA: one window per player, saves kept, joining reopens."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from steamzero.adapters import gba_link
from steamzero.adapters.gba_link import GbaGroupSession
from steamzero.adapters.native_saves import NativeSaveVault
from steamzero.core.errors import SteamZeroError


class _Process:
    def __init__(self) -> None:
        self.returncode: int | None = None
        self.pid = 4242

    def poll(self) -> int | None:
        return self.returncode


class _Spawn:
    def __init__(self) -> None:
        self.calls: list[tuple[tuple[str, ...], dict[str, str]]] = []

    def __call__(self, argv: tuple[str, ...], *, env: dict[str, str], **_: Any) -> _Process:
        self.calls.append((argv, env))
        return _Process()


class _Tiling:
    def __init__(self) -> None:
        self.requests: list[int] = []

    def sync_players(self, _process: Any, count: int) -> None:
        self.requests.append(count)


def _session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[GbaGroupSession, _Spawn]:
    rom = tmp_path / "games" / "Sky Race.gba"
    rom.parent.mkdir()
    rom.write_bytes(b"gba" * 100)
    appimage = tmp_path / "mgba.AppImage"
    appimage.write_bytes(b"appimage")
    spawn = _Spawn()

    def stopped(process: _Process, names: Any, *, grace: float) -> bool:
        assert "apprun" in names
        process.returncode = 0
        return True

    monkeypatch.setattr(gba_link, "stop_sandboxed", stopped)
    session = GbaGroupSession(
        rom,
        appimage,
        save_root=tmp_path / "saves",
        root=tmp_path / "groups",
        vault=NativeSaveVault(tmp_path / "vault"),
        game_id="sky",
        tiling=_Tiling(),
        spawn=spawn,
        environment={"HOME": str(tmp_path), "LANG": "pt_BR.UTF-8"},
    )
    return session, spawn


def test_one_window_per_player_with_isolated_folders_and_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, spawn = _session(tmp_path, monkeypatch)
    session.start(["pad1", "pad2", "pad3"])

    [(argv, env)] = spawn.calls
    root = session.saves.parent
    games = argv[-3:]
    assert games == (
        str(tmp_path / "games" / "Sky Race.gba"),
        str(root / "Sky Race (Jogador 2).gba"),
        str(root / "Sky Race (Jogador 3).gba"),
    )
    assert argv[0] == str(tmp_path / "mgba.AppImage")
    assert f"savegamePath={session.saves}" in argv
    assert f"savestatePath={root / 'states'}" in argv
    assert "autoload=0" in argv
    assert f"cheatsPath={root / 'cheats'}" in argv
    assert env["APPIMAGELAUNCHER_DISABLE"] == "1"
    assert env["XDG_CONFIG_HOME"] == str(root / "config")
    assert "language=pt_BR" in (root / "config/mgba/qt.ini").read_text()
    assert session.players() == ["pad1", "pad2", "pad3"]
    session.sync()
    assert session._tiling.requests == [3]  # type: ignore[attr-defined]


def test_a_new_player_reopens_with_one_more_window_and_every_save_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, spawn = _session(tmp_path, monkeypatch)
    solo = tmp_path / "saves" / "mGBA" / "Sky Race.srm"
    solo.parent.mkdir(parents=True)
    solo.write_bytes(b"solo-save")

    session.start(["pad1", "pad2"])
    assert (session.saves / "Sky Race.sav").read_bytes() == b"solo-save"
    (session.saves / "Sky Race.sav").write_bytes(b"group-save")
    (session.saves / "Sky Race (Jogador 2).sav").write_bytes(b"player-two")

    assert "Salve no jogo" in session.join_texts()["invite_text"]
    session.join("pad3")
    assert len(spawn.calls) == 2
    assert spawn.calls[1][0][-1].endswith("Sky Race (Jogador 3).gba")
    # Player 1's progress went back to solo play and came again into the group.
    assert solo.read_bytes() == b"group-save"
    assert (session.saves / "Sky Race.sav").read_bytes() == b"group-save"
    assert (session.saves / "Sky Race (Jogador 2).sav").read_bytes() == b"player-two"
    assert session.players() == ["pad1", "pad2", "pad3"]

    session.join("pad4")
    with pytest.raises(SteamZeroError, match="até 4 jogadores"):
        session.join("pad5")
    session.close()
    assert not session.alive


def test_the_group_needs_mgba_and_keeps_saves_when_it_does_not_quit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, _spawn = _session(tmp_path, monkeypatch)
    (tmp_path / "mgba.AppImage").unlink()
    with pytest.raises(SteamZeroError, match="Instale o mGBA"):
        session.start(["pad1", "pad2"])
    (tmp_path / "mgba.AppImage").write_bytes(b"appimage")
    solo = tmp_path / "saves" / "mGBA" / "Sky Race.srm"
    solo.parent.mkdir(parents=True)
    solo.write_bytes(b"solo")
    session.start(["pad1", "pad2"])
    (session.saves / "Sky Race.sav").write_bytes(b"half")
    monkeypatch.setattr(gba_link, "stop_sandboxed", lambda *_a, **_k: False)
    with pytest.raises(SteamZeroError, match="não fechou a tempo"):
        session.close()
    assert solo.read_bytes() == b"solo"


def test_the_window_language_follows_the_system(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.delenv("LC_MESSAGES", raising=False)
    monkeypatch.setenv("LANG", "pt_BR.UTF-8")
    assert gba_link._language() == "pt_BR"
    monkeypatch.setenv("LANG", "de_DE.UTF-8")
    assert gba_link._language() == "en"
    # The session's own environment wins over the host process's.
    assert gba_link._language({"LANG": "pt_BR.UTF-8"}) == "pt_BR"
    assert gba_link._language({"LC_ALL": "C"}) == "en"


def test_advance_games_link_in_mgba_once_the_central_installed_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    from steamzero.adapters import emulation
    from steamzero.adapters.emulation import EmulationController

    controller = EmulationController.__new__(EmulationController)
    preflight: dict[str, Any] = {
        "platform_id": "nintendo-handheld",
        "emulator_id": "retroarch",
        "source_type": "flatpak",
        "flatpak_ref": "org.libretro.RetroArch",
        "rom": Path("/games/Sky Race.gba"),
    }
    monkeypatch.setattr(controller, "_launch_preflight", lambda _game: preflight)
    store = Mock()
    store.__enter__ = Mock(return_value=store)
    store.__exit__ = Mock(return_value=False)
    controller._store_factory = lambda: store
    controller._registry_factory = Mock()
    controller._artifacts = None
    engine = Mock()
    monkeypatch.setattr(emulation, "AdapterEngine", lambda *_a: engine)
    engine.payload_path.side_effect = SteamZeroError("E-COMPONENT-DEGRADED", detail="não")
    with pytest.raises(SteamZeroError, match="Instale o mGBA"):
        controller.link_play_target("sky")
    engine.payload_path.side_effect = None
    engine.payload_path.return_value = tmp_path / "payload"
    assert controller.link_play_target("sky") == {
        "gameId": "sky",
        "rom": "/games/Sky Race.gba",
        "scope": "--user",
        "mechanism": "mgba",
        "emulator": str(tmp_path / "payload"),
        "maxPlayers": 4,
    }
    engine.payload_path.assert_called_with("mgba")


def test_group_games_are_psp_and_advance_by_file_format() -> None:
    from steamzero.adapters.launcher_catalog import CatalogGame
    from steamzero.launcher.app import group_game_kinds

    catalog = [
        CatalogGame(id="psp", title="P", platform="playstation-portable"),
        CatalogGame(id="gba", title="A", platform="nintendo-handheld"),
        CatalogGame(id="gbc", title="C", platform="nintendo-handheld"),
        CatalogGame(id="steam", title="S", platform="steam", kind="steam"),
    ]
    library = [{"id": "gba", "format": "GBA"}, {"id": "gbc", "format": "gbc"}]
    assert group_game_kinds(catalog, library) == {"psp": "psp", "gba": "gba"}


def test_the_game_page_opens_each_group_in_its_own_emulator() -> None:
    from steamzero.launcher.app import start_group_game

    calls: list[tuple[str, ...]] = []
    kinds = {"psp": "psp", "sky": "gba"}

    def start(game_id: str) -> dict[str, Any]:
        calls.append(("psp", game_id))
        return {"state": "running"}

    def gba(game_id: str, devices: list[str]) -> dict[str, Any]:
        calls.append(("gba", game_id, *devices))
        return {"state": "running"}

    def devices() -> list[str]:
        return ["host", "pad2"]

    start_group_game("sky", kinds, psp=start, gba=gba, devices=devices)
    start_group_game("psp", kinds, psp=start, gba=gba, devices=devices)
    assert calls == [("gba", "sky", "host", "pad2"), ("psp", "psp")]
    with pytest.raises(SteamZeroError, match="não abre em grupo"):
        start_group_game("other", kinds, psp=start, gba=gba, devices=devices)
    with pytest.raises(SteamZeroError, match="não abre em grupo"):
        start_group_game("sky", kinds, psp=start, gba=None, devices=devices)
