# SPDX-License-Identifier: GPL-3.0-or-later
"""PSP group play: seats, counter, isolation and the user's settings untouched."""

from __future__ import annotations

import configparser
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from steamzero.adapters import psp_split
from steamzero.adapters.psp_split import PspGroupSession, read_counter, seat_ini, write_counter
from steamzero.adapters.split_play import PspGroupPlay
from steamzero.core.errors import SteamZeroError


def _ini(text: str) -> configparser.RawConfigParser:
    parser = configparser.RawConfigParser(strict=False)
    parser.optionxform = str  # type: ignore[assignment,method-assign]
    parser.read_string(text)
    return parser


def test_seat_ini_keeps_user_settings_and_enables_the_local_ad_hoc_link() -> None:
    user = "[Graphics]\nInternalResolution = 3\nFullScreen = True\n[Network]\nEnableWlan = False\n"
    host = _ini(seat_ini(1, user))
    assert host["Graphics"]["InternalResolution"] == "3"
    assert host["Graphics"]["FullScreen"] == "False"
    assert host["Network"]["EnableWlan"] == "True"
    assert host["Network"]["EnableAdhocServer"] == "True"
    assert host["Network"]["proAdhocServer"] == "127.0.0.1"
    guest = _ini(seat_ini(3, None))
    assert guest["Network"]["EnableAdhocServer"] == "False"
    assert guest["SystemParam"]["NickName"] == "Jogador3"
    assert _ini(seat_ini(2, "not an ini [[["))["Network"]["EnableWlan"] == "True"


def test_counter_makes_the_next_instance_take_the_seat_number(tmp_path: Path) -> None:
    counter = tmp_path / "PPSSPP_ID"
    write_counter(2, 2, counter)
    assert read_counter(counter) == (2, 2)
    assert counter.stat().st_size == psp_split.COUNTER_SIZE
    with pytest.raises(ValueError):
        write_counter(4, 1, counter)
    (tmp_path / "link").symlink_to(counter)
    with pytest.raises(SteamZeroError):
        write_counter(0, 0, tmp_path / "link")


@dataclass
class _Prepared:
    wrapper: tuple[str, ...]
    flatpak_flags: tuple[str, ...]


class _Process:
    def __init__(self, argv: tuple[str, ...]) -> None:
        self.argv = argv
        self.pid = 999999
        self.returncode: int | None = None

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        self.returncode = 0
        return 0


def _session(tmp_path: Path, **extra: Any) -> tuple[PspGroupSession, list[_Process], list[str]]:
    spawned: list[_Process] = []
    counters: list[tuple[int, int] | None] = []

    def spawn(argv: tuple[str, ...], **_options: Any) -> _Process:
        counters.append(read_counter(tmp_path / "shm"))
        process = _Process(argv)
        spawned.append(process)
        return process

    isolated: list[str] = []

    def isolate(device: str) -> _Prepared:
        isolated.append(device)
        return _Prepared(("flock", device, "bwrap", "--"), ("--nodevice=all", "--device=input"))

    session = PspGroupSession(
        Path("/games/Hunter.iso"),
        root=tmp_path / "seats",
        memstick=tmp_path / "memstick",
        isolate=isolate,
        spawn=spawn,
        which=lambda _name: "/usr/bin/flatpak",
        counter=tmp_path / "shm",
        running_ppsspp=lambda: False,
        **extra,
    )
    session._counters = counters  # type: ignore[attr-defined]
    return session, spawned, isolated


def test_each_player_gets_an_isolated_window_and_seat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        psp_split, "stop_sandboxed", lambda process, _names, **_k: process.wait() is not None
    )
    memstick = tmp_path / "memstick" / "PSP" / "SYSTEM"
    memstick.mkdir(parents=True)
    (memstick / "ppsspp.ini").write_text("[Graphics]\nInternalResolution = 2\n")
    before = (memstick / "ppsspp.ini").read_text()
    session, spawned, isolated = _session(tmp_path)
    session.start("pad1")
    session.join("pad2")
    session.join("pad3")
    assert isolated == ["pad1", "pad2", "pad3"]
    assert session.players() == ["pad1", "pad2", "pad3"]
    # The counter numbers each window by its seat.
    assert session._counters == [(0, 0), (1, 1), (2, 2)]  # type: ignore[attr-defined]
    argv = spawned[1].argv
    assert argv[:4] == ("flock", "pad2", "bwrap", "--")
    assert "--device=shm" in argv and "--nodevice=all" in argv
    seat2 = tmp_path / "seats" / "seat2"
    assert f"--env=XDG_CONFIG_HOME={seat2}" in argv
    assert f"--filesystem={seat2}:create" in argv
    assert argv[-1] == "/games/Hunter.iso"
    # Player 1 saves where normal launches save; the user's ini is not touched.
    link = tmp_path / "seats/seat1/ppsspp/PSP/SAVEDATA"
    assert link.is_symlink() and link.resolve() == (tmp_path / "memstick/PSP/SAVEDATA").resolve()
    assert not (tmp_path / "seats/seat2/ppsspp/PSP/SAVEDATA").is_symlink()
    assert (memstick / "ppsspp.ini").read_text() == before
    seat2_ini = _ini((seat2 / "ppsspp/PSP/SYSTEM/ppsspp.ini").read_text())
    assert seat2_ini["Graphics"]["InternalResolution"] == "2"
    with pytest.raises(SteamZeroError, match="já está jogando"):
        session.join("pad2")
    session.leave("pad2")
    assert session.players() == ["pad1", "pad3"]
    session.join("pad4")  # the freed seat 2 is reused
    assert session._counters[-1] == (1, 2)  # type: ignore[attr-defined]
    session.leave("pad1")  # player 1 leaves only by closing the game
    assert session.players()[0] == "pad1"
    spawned[0].returncode = 0  # player 1 closed the game: the group ends
    assert session.players() == [None] and not session.alive


def test_group_refuses_a_running_ppsspp_and_a_missing_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session, _spawned, _isolated = _session(tmp_path)
    session._running_ppsspp = lambda: True
    with pytest.raises(SteamZeroError, match="Feche o PPSSPP"):
        session.start("pad1")
    fresh, _s, _i = _session(tmp_path / "other")
    with pytest.raises(SteamZeroError, match="Jogador 1"):
        fresh.join("pad2")


def test_launcher_group_needs_a_controller_and_a_validated_game(tmp_path: Path) -> None:
    started: list[tuple[Path, str, str]] = []

    class Session:
        alive = True

        def __init__(self, rom: Path, scope: str) -> None:
            self.rom, self.scope = rom, scope

        def start(self, device: str) -> None:
            started.append((self.rom, self.scope, device))

        def close(self) -> None:
            self.alive = False

    host = [None]
    group = PspGroupPlay(
        target=lambda game: {"gameId": game, "rom": "/games/a.iso", "scope": "--user"},
        host_device=lambda: host[0],
        session_factory=Session,
    )
    with pytest.raises(SteamZeroError, match="Conecte um controle"):
        group.start("g")
    host[0] = "pad1"
    assert group.start("g")["state"] == "running"
    assert started == [(Path("/games/a.iso"), "--user", "pad1")]
    assert group.active
    with pytest.raises(SteamZeroError, match="Já há um jogo"):
        group.start("g")
    group.close()
    assert not group.active


def test_bridge_starts_group_only_for_marked_games(tmp_path: Path) -> None:
    from steamzero.adapters.launcher_ui import LauncherBridge
    from steamzero.launcher.app import build_sections

    calls: list[str] = []
    bridge = LauncherBridge(
        sections=build_sections(
            [
                {"id": "psp", "title": "PSP", "section": "library"},
                {"id": "snes", "title": "SNES", "section": "library"},
            ]
        ),
        context_path=tmp_path / "return.json",
        on_launch=lambda _g, _f: None,
        group_play=lambda game: calls.append(game) or {"state": "running"},
        group_active=lambda: bool(calls),
        group_game_ids=("psp",),
    )
    items = {item["id"]: item for item in bridge.model()["sections"][0]["items"]}
    assert items["psp"]["groupPlay"] is True and items["snes"]["groupPlay"] is False
    assert bridge.start_group({"gameId": "snes"})[0] == 409
    assert bridge.start_group({"gameId": "psp", "x": 1})[0] == 400
    assert bridge.start_group({"gameId": "psp"}) == (200, {"state": "running"})
    assert calls == ["psp"]


def test_group_target_requires_psp_on_the_ppsspp_flatpak(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import Mock

    from steamzero.adapters.emulation import EmulationController

    controller = EmulationController.__new__(EmulationController)
    preflight = {
        "platform_id": "playstation-portable",
        "emulator_id": "ppsspp",
        "source_type": "flatpak",
        "flatpak_ref": "org.ppsspp.PPSSPP",
        "rom": Path("/games/a.iso"),
    }
    monkeypatch.setattr(controller, "_launch_preflight", lambda _game: preflight)
    store = Mock()
    store.__enter__ = Mock(return_value=store)
    store.__exit__ = Mock(return_value=False)
    store.active_game_sessions.return_value = []
    controller._store_factory = lambda: store
    assert controller.group_play_target("g") == {
        "gameId": "g",
        "rom": "/games/a.iso",
        "scope": "--user",
    }
    store.active_game_sessions.return_value = [{"game_id": "other"}]
    with pytest.raises(SteamZeroError, match="Feche o jogo"):
        controller.group_play_target("g")
    preflight["platform_id"] = "snes"
    with pytest.raises(SteamZeroError, match="PSP"):
        controller.group_play_target("g")
