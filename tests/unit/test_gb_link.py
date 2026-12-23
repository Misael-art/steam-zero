# SPDX-License-Identifier: GPL-3.0-or-later
"""Two linked Game Boys: player 1 brings the solo save back and forth, player 2 keeps theirs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from steamzero.adapters import gb_link
from steamzero.adapters.gb_link import GbLinkSession, solo_save_folder
from steamzero.adapters.native_saves import NativeSaveVault
from steamzero.core.errors import SteamZeroError


class _Process:
    def __init__(self) -> None:
        self.returncode: int | None = None

    def poll(self) -> int | None:
        return self.returncode


class _Spawn:
    def __init__(self) -> None:
        self.argv: tuple[str, ...] = ()
        self.process = _Process()

    def __call__(self, argv: tuple[str, ...], **_options: Any) -> _Process:
        self.argv = argv
        return self.process


def _session(tmp_path: Path, **options: Any) -> tuple[GbLinkSession, _Spawn, Path]:
    rom = tmp_path / "games" / "Pocket Quest.gbc"
    rom.parent.mkdir()
    rom.write_bytes(b"rom" * 100)
    core = tmp_path / "tgbdual_libretro.so"
    core.write_bytes(b"core")
    spawn = _Spawn()
    session = GbLinkSession(
        rom,
        core,
        save_root=tmp_path / "saves",
        root=tmp_path / "pairs",
        vault=NativeSaveVault(tmp_path / "vault"),
        game_id="pocket",
        spawn=spawn,
        which=lambda _name: "/usr/bin/flatpak",
        **options,
    )
    return session, spawn, rom


def _closed(session: GbLinkSession, spawn: _Spawn, monkeypatch: pytest.MonkeyPatch) -> None:
    def stopped(process: _Process, _names: Any, *, grace: float) -> bool:
        process.returncode = 0
        return True

    monkeypatch.setattr(gb_link, "stop_sandboxed", stopped)
    session.close()


def test_the_pair_opens_both_copies_with_the_link_subsystem_and_isolated_folders(
    tmp_path: Path,
) -> None:
    session, spawn, rom = _session(tmp_path)
    session.start(["pad-1", "pad-2"])

    second = session.saves.parent / "Pocket Quest (Jogador 2).gbc"
    assert second.read_bytes() == rom.read_bytes()
    argv = spawn.argv
    assert argv[:4] == ("/usr/bin/flatpak", "run", "--user", "org.libretro.RetroArch")
    assert argv[-4:] == ("--subsystem", "gb_link_2p", str(rom), str(second))
    config = Path(argv[argv.index("--appendconfig") + 1]).read_text()
    assert f'savefile_directory = "{session.saves}"' in config
    assert 'savestate_auto_load = "false"' in config
    assert 'config_save_on_exit = "false"' in config
    assert 'history_list_enable = "false"' in config
    options = (session.saves.parent / "tgbdual.opt").read_text()
    assert 'tgbdual_gblink_enable = "enabled"' in options
    assert 'tgbdual_screen_placement = "left-right"' in options
    assert session.alive and session.players() == ["pad-1", "pad-2"]
    with pytest.raises(SteamZeroError, match="dois jogadores"):
        session.join("pad-3")


def test_player_one_brings_the_solo_save_and_takes_the_new_one_back_with_a_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, spawn, _rom = _session(tmp_path)
    solo = tmp_path / "saves" / "mGBA" / "Pocket Quest.srm"
    solo.parent.mkdir(parents=True)
    solo.write_bytes(b"solo-progress")

    session.start(["pad-1", "pad-2"])
    assert (session.saves / "Pocket Quest.srm").read_bytes() == b"solo-progress"
    (session.saves / "Pocket Quest.srm").write_bytes(b"linked-progress")
    (session.saves / "Pocket Quest (Jogador 2).srm").write_bytes(b"player-two")
    _closed(session, spawn, monkeypatch)

    assert solo.read_bytes() == b"linked-progress"
    assert (session.saves / "Pocket Quest (Jogador 2).srm").read_bytes() == b"player-two"
    vault = NativeSaveVault(tmp_path / "vault")
    [location] = vault.recorded_locations("pocket", tmp_path / "saves")
    rows = vault.backups("pocket", location.key)
    # The solo progress the pair replaced stays recoverable (stored once per content).
    assert [row["sizeBytes"] for row in rows] == [len(b"solo-progress")]
    assert rows[0]["reason"] in {"before-link", "before-link-return"}
    assert not session.alive


def test_a_first_save_goes_where_solo_play_looks_and_never_over_a_newer_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, spawn, _rom = _session(tmp_path)
    session.start(["pad-1", "pad-2"])
    (session.saves / "Pocket Quest.srm").write_bytes(b"first-save")
    _closed(session, spawn, monkeypatch)
    assert (tmp_path / "saves" / "mGBA" / "Pocket Quest.srm").read_bytes() == b"first-save"

    # An older pair save never replaces solo play: it is dropped before the next pair.
    stale = session.saves / "Pocket Quest.rtc"
    stale.write_bytes(b"old-pair-clock")
    other, spawn2, _ = _session_again(tmp_path)
    other.start(["pad-1", "pad-2"])
    assert not stale.exists()
    _closed(other, spawn2, monkeypatch)


def _session_again(tmp_path: Path) -> tuple[GbLinkSession, _Spawn, Path]:
    rom = tmp_path / "games" / "Pocket Quest.gbc"
    spawn = _Spawn()
    session = GbLinkSession(
        rom,
        tmp_path / "tgbdual_libretro.so",
        save_root=tmp_path / "saves",
        root=tmp_path / "pairs",
        vault=NativeSaveVault(tmp_path / "vault"),
        game_id="pocket",
        spawn=spawn,
        which=lambda _name: "/usr/bin/flatpak",
    )
    return session, spawn, rom


def test_a_retroarch_that_does_not_quit_keeps_the_pair_saves_where_they_are(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, _spawn, _rom = _session(tmp_path)
    solo = tmp_path / "saves" / "mGBA" / "Pocket Quest.srm"
    solo.parent.mkdir(parents=True)
    solo.write_bytes(b"solo")
    session.start(["pad-1", "pad-2"])
    (session.saves / "Pocket Quest.srm").write_bytes(b"half-written")
    monkeypatch.setattr(gb_link, "stop_sandboxed", lambda *_a, **_k: False)
    with pytest.raises(SteamZeroError, match="não fechou a tempo"):
        session.close()
    assert solo.read_bytes() == b"solo"


def test_the_pair_needs_the_core_and_flatpak(tmp_path: Path) -> None:
    session, _spawn, _rom = _session(tmp_path)
    (tmp_path / "tgbdual_libretro.so").unlink()
    with pytest.raises(SteamZeroError, match="TGB Dual"):
        session.start(["pad-1", "pad-2"])


def test_solo_saves_follow_retroarchs_sorting_setting(tmp_path: Path) -> None:
    config = tmp_path / ".var/app/org.libretro.RetroArch/config/retroarch/retroarch.cfg"
    assert solo_save_folder(tmp_path) == "mGBA"
    config.parent.mkdir(parents=True)
    config.write_text('sort_savefiles_enable = "false"\n')
    assert solo_save_folder(tmp_path) == ""
    config.write_text('sort_savefiles_enable = "true"\n')
    assert solo_save_folder(tmp_path) == "mGBA"


def test_game_boy_and_color_games_in_the_retroarch_flatpak_pair_in_tgb_dual(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from steamzero.adapters.emulation import EmulationController

    controller = EmulationController.__new__(EmulationController)
    preflight: dict[str, Any] = {
        "platform_id": "nintendo-handheld",
        "emulator_id": "retroarch",
        "source_type": "flatpak-system",
        "flatpak_ref": "org.libretro.RetroArch",
        "rom": Path("/games/Pocket.GBC"),
    }
    monkeypatch.setattr(controller, "_launch_preflight", lambda _game: preflight)
    core = tmp_path / "tgbdual_libretro.so"
    monkeypatch.setattr(gb_link, "tgbdual_core", lambda: core)
    with pytest.raises(SteamZeroError, match="Instale o núcleo TGB Dual"):
        controller.link_play_target("g")
    core.write_bytes(b"core")
    assert controller.link_play_target("g") == {
        "gameId": "g",
        "rom": "/games/Pocket.GBC",
        "scope": "--system",
        "mechanism": "tgbdual",
        "maxPlayers": 2,
    }
    preflight["rom"] = Path("/games/Other.nes")
    with pytest.raises(SteamZeroError, match="Game Boy, Color e Advance"):
        controller.link_play_target("g")
    preflight["rom"] = Path("/games/Pocket.gb")
    preflight["flatpak_ref"] = "org.example.Other"
    with pytest.raises(SteamZeroError, match="Game Boy, Color e Advance"):
        controller.link_play_target("g")
