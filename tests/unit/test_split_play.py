# SPDX-License-Identifier: GPL-3.0-or-later
"""Players join split-capable games from their own controller's Start button."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from steamzero.adapters import gamepad_navigation as nav
from steamzero.adapters.player_join import BTN_START, JoinWatcher
from steamzero.adapters.split_play import MinecraftSplitBackend, SplitCoordinator
from steamzero.core.errors import SteamZeroError
from steamzero.domain import split_play
from steamzero.domain.split_play import JoinFlow, profile_for, slot_bounds


def test_layouts_tile_two_three_and_four_players_and_rotate_in_portrait() -> None:
    assert [slot_bounds(2, slot, 1280, 800) for slot in range(2)] == [
        (0, 0, 640, 800),
        (640, 0, 640, 800),
    ]
    assert [slot_bounds(3, slot, 1280, 800) for slot in range(3)] == [
        (0, 0, 640, 800),
        (640, 0, 640, 400),
        (640, 400, 640, 400),
    ]
    quarters = [slot_bounds(4, slot, 1280, 800) for slot in range(4)]
    assert quarters == [
        (0, 0, 640, 400),
        (640, 0, 640, 400),
        (0, 400, 640, 400),
        (640, 400, 640, 400),
    ]
    # Every pixel is covered exactly once, including odd sizes.
    for count in (2, 3, 4):
        area = sum(w * h for *_xy, w, h in (slot_bounds(count, s, 1281, 801) for s in range(count)))
        assert area == 1281 * 801
    assert slot_bounds(2, 1, 800, 1280) == (0, 640, 800, 640)
    with pytest.raises(ValueError):
        slot_bounds(5, 0, 1280, 800)


def test_catalog_states_each_mechanism_and_the_game_limit() -> None:
    gba = profile_for("gba")
    assert gba is not None and gba.mechanism == "link-cable" and gba.max_players == 4
    # A two-player game lowers the mechanism's limit.
    assert gba.public(game_players=2)["maxPlayers"] == 2
    assert gba.public(game_players=1)["availability"] == "unsupported"
    assert profile_for("gb").max_players == 2
    assert profile_for("vita").availability == "unsupported"
    assert profile_for("minecraft").availability == "available"
    assert profile_for("roblox").availability == "needs-account"
    assert profile_for("snes") is None
    assert {"gb", "gbc", "gba", "nds", "psp", "ngp", "vita", "pocketstation"} <= set(
        split_play.PROFILES
    )


def test_second_start_joins_and_a_disconnect_frees_the_seat() -> None:
    flow = JoinFlow("host", limit=3)
    assert flow.start_pressed("host", 0) is None  # the host never invites itself
    assert flow.start_pressed("pad2", 1) is None
    assert flow.notice(1)["text"] == "Jogador 2 detectado. Pressione Start para entrar."
    assert flow.start_pressed("pad2", 2) == "pad2"
    assert flow.notice(2)["kind"] == "joining"
    assert flow.joined("pad2") == 2
    flow.connected("pad3", 3)
    assert flow.notice(3)["player"] == 3
    # The invitation expires.
    assert flow.notice(3 + split_play.INVITE_SECONDS) is None
    assert flow.start_pressed("pad3", 20) is None
    assert flow.start_pressed("pad3", 21) == "pad3"
    flow.joined("pad3")
    assert flow.start_pressed("pad4", 22) is None and flow.count == 3  # full
    assert flow.disconnected("pad2") == 2
    assert flow.players == ["host", "pad3"]
    assert flow.disconnected("host") is None


class _Backend:
    def __init__(self, *, fail: bool = False) -> None:
        self.seats: list[str | None] = ["host"]
        self.fail = fail
        self.left: list[str] = []

    def limit(self) -> int:
        return 2

    def players(self) -> list[str | None]:
        return list(self.seats)

    def join(self, device: str) -> None:
        if self.fail:
            raise SteamZeroError("E-CONTENT-INCOMPLETE", detail="Prepare outro perfil.")
        self.seats.append(device)

    def leave(self, device: str) -> None:
        self.left.append(device)


def test_coordinator_shows_the_banner_joins_and_reports_failures() -> None:
    shown: list[dict[str, Any] | None] = []
    clock = [0.0]
    coordinator = SplitCoordinator(
        show=shown.append, clock=lambda: clock[0], run=lambda task: task()
    )
    backend = _Backend()
    coordinator.attach(backend)
    coordinator.event("pad2", "connected")
    assert shown[-1]["kind"] == "invite"
    coordinator.event("pad2", "start")
    assert backend.seats == ["host", "pad2"]
    assert shown[-1]["text"] == "Jogador 2 entrou!"
    assert coordinator.playing == ["host", "pad2"]
    coordinator.event("pad3", "start")
    assert shown[-1]["text"] == "Este jogo permite até 2 jogadores."
    clock[0] += 60
    coordinator.tick()
    assert shown[-1] is None
    coordinator.event("pad2", "disconnected")
    assert shown[-1]["text"] == "O Jogador 2 saiu." and backend.left == ["pad2"]

    failing = _Backend(fail=True)
    coordinator.attach(failing)
    coordinator.event("pad2", "start")
    coordinator.event("pad2", "start")
    assert "Prepare outro perfil." in shown[-1]["text"]
    # The seat stays free, so the player can try again.
    assert coordinator.playing == ["host"]
    coordinator.attach(None)
    coordinator.event("pad2", "start")
    assert shown[-1] is None


class _Journey:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.world: dict[str, Any] = {
            "state": "running",
            "componentId": "minecraft-java",
            "sessionId": "01ARZ3NDEKTSV4RRFFQ69G5FAV",
            "version": "1.21.4",
            "maxPlayers": 4,
            "players": [{"profileId": "host", "deviceId": "padhost"}],
        }

    def local_view(self, *, include_avatars: bool = True) -> dict[str, Any]:
        return self.world

    def view(self) -> dict[str, Any]:
        return {
            "editions": [
                {
                    "id": "minecraft-java",
                    "profiles": [{"id": "host"}, {"id": "old"}, {"id": "guest"}],
                }
            ]
        }

    def profile_view(self, _component: str, profile: str) -> dict[str, Any]:
        version = {"old": "1.20.1", "guest": "1.21.4"}.get(profile, "1.21.4")
        return {"localInstances": [{"instance": f"{profile}-inst", "version": version}]}

    def request(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.requests.append(payload)
        return {}


def test_minecraft_backend_joins_the_next_compatible_profile_with_that_controller() -> None:
    journey = _Journey()
    backend = MinecraftSplitBackend(journey)
    assert backend.limit() == 4
    assert backend.players() == ["padhost"]
    backend.join("pad2")
    controls, join = journey.requests
    assert controls == {
        "action": "controls",
        "componentId": "minecraft-java",
        "profileId": "guest",
        "controls": {"mode": "gamepad", "deviceId": "pad2"},
    }
    assert join["action"] == "local-join" and join["instance"] == "guest-inst"
    assert join["sessionId"] == journey.world["sessionId"]
    backend.leave("pad2")
    assert journey.requests[-1]["action"] == "local-leave"
    assert journey.requests[-1]["profileId"] == "guest"
    journey.world["players"].append({"profileId": "guest"})
    with pytest.raises(SteamZeroError, match=r"1\.21\.4"):
        backend.join("pad3")
    journey.world["state"] = "idle"
    with pytest.raises(SteamZeroError, match="não está em andamento"):
        backend.join("pad3")


def test_watcher_reports_new_controllers_and_start_only_for_free_ones() -> None:
    events: list[tuple[str, str]] = []
    clock = [0.0]
    pads = {
        "host": nav.Gamepad("host", "Host", Path("/dev/input/event1"), 1, 1),
        "pad2": nav.Gamepad("pad2", "Pad", Path("/dev/input/event2"), 1, 2),
    }
    present = ["host"]
    pipes: dict[str, tuple[int, int]] = {}
    opened: list[str] = []

    def open_device(node: Path) -> int:
        identity = next(key for key, pad in pads.items() if pad.node == node)
        opened.append(identity)
        read_end, write_end = os.pipe()
        os.set_blocking(read_end, False)
        pipes[identity] = (read_end, write_end)
        return read_end

    watcher = JoinWatcher(
        lambda device, kind: events.append((device, kind)),
        discover=lambda: ([pads[key] for key in present], False),
        open_device=open_device,
        clock=lambda: clock[0],
    )
    watcher.step(timeout=0)
    assert opened == []  # inactive: nothing is opened
    watcher.set_active(True)
    watcher.set_playing(["host"])
    watcher.step(timeout=0)
    assert opened == [] and events == []
    present.append("pad2")
    clock[0] += 2
    watcher.step(timeout=0)
    assert events == [("pad2", "connected")] and opened == ["pad2"]
    os.write(pipes["pad2"][1], nav._EVENT.pack(0, 0, nav.EV_KEY, BTN_START, 1))
    os.write(pipes["pad2"][1], nav._EVENT.pack(0, 0, nav.EV_KEY, BTN_START, 0))
    watcher.step(timeout=0.05)
    assert events[-1] == ("pad2", "start")
    # Once playing, the controller is closed and ignored.
    watcher.set_playing(["host", "pad2"])
    present.remove("pad2")
    clock[0] += 2
    watcher.step(timeout=0)
    assert events[-1] == ("pad2", "disconnected")
    watcher.close()
    for _read_end, write_end in pipes.values():
        os.close(write_end)


class _Pair:
    def __init__(self) -> None:
        self.devices: list[str] = []
        self.alive = False
        self.closed = False

    def start(self, devices: list[str]) -> None:
        self.devices = devices
        self.alive = True

    def limit(self) -> int:
        return 2

    def players(self) -> list[str | None]:
        return list(self.devices)

    def join(self, device: str) -> None:
        raise SteamZeroError("E-TX-LOCKED", detail="O cabo link liga dois jogadores.")

    def leave(self, device: str) -> None:
        return None

    def close(self) -> None:
        self.closed = True
        self.alive = False


def _game_boy(
    *, running: tuple[str, str] | None = ("pocket", "S1"), ends: bool = True
) -> tuple[Any, dict[str, Any]]:
    from steamzero.adapters.split_play import GbLinkPlay

    calls: dict[str, Any] = {"targets": [], "ended": [], "pairs": []}
    state = {"running": running, "host": "pad1"}

    def target(game_id: str) -> dict[str, Any]:
        calls["targets"].append(game_id)
        if game_id != "pocket":
            raise ValueError("não é Game Boy")
        return {
            "gameId": game_id,
            "rom": "/games/Pocket.gbc",
            "scope": "--user",
            "mechanism": "tgbdual",
            "maxPlayers": 2,
        }

    def end_solo(game_id: str, session_id: str) -> bool:
        calls["ended"].append((game_id, session_id))
        state["running"] = None
        return ends

    def factory(target: dict[str, Any], game_id: str) -> _Pair:
        pair = _Pair()
        calls["pairs"].append((Path(target["rom"]), game_id, target["scope"], pair))
        return pair

    play = GbLinkPlay(
        running=lambda: state["running"],
        target=target,
        end_solo=end_solo,
        host_device=lambda: state["host"],
        session_factory=factory,
    )
    calls["state"] = state
    return play, calls


def test_a_second_controller_reopens_a_solo_game_boy_as_a_linked_pair() -> None:
    play, calls = _game_boy()
    shown: list[dict[str, Any] | None] = []
    clock = [0.0]
    coordinator = SplitCoordinator(
        show=shown.append, clock=lambda: clock[0], run=lambda task: task()
    )
    solo = play.backend()
    assert solo is play.backend()  # the same session keeps the same backend
    assert calls["targets"] == ["pocket"]
    coordinator.attach(solo)
    assert coordinator.playing == ["pad1"]
    coordinator.event("pad2", "start")
    assert "Salve no jogo e pressione Start" in shown[-1]["text"]
    # Saving in the game takes a while: the invitation waits for it.
    clock[0] += 30
    coordinator.event("pad2", "start")
    assert calls["ended"] == [("pocket", "S1")]
    [(rom, game_id, scope, pair)] = calls["pairs"]
    assert (rom, game_id, scope) == (Path("/games/Pocket.gbc"), "pocket", "--user")
    assert pair.devices == ["pad1", "pad2"]
    assert shown[-1]["text"] == "Jogador 2 entrou!"
    # The running pair is now the backend; a third controller is told the limit.
    assert play.backend() is pair
    coordinator.attach(play.backend())
    coordinator.event("pad3", "start")
    assert shown[-1]["text"] == "Este jogo permite até 2 jogadores."
    play.close()
    assert pair.closed and play.backend() is None


def test_the_pair_is_not_offered_for_other_games_or_without_player_ones_controller() -> None:
    play, calls = _game_boy(running=("snes-game", "S2"))
    assert play.backend() is None
    assert play.backend() is None
    assert calls["targets"] == ["snes-game"]  # asked once per session

    play, calls = _game_boy()
    calls["state"]["host"] = None
    assert play.backend() is None
    assert calls["targets"] == []


def test_a_solo_game_that_does_not_close_keeps_playing_alone() -> None:
    play, calls = _game_boy(ends=False)
    shown: list[dict[str, Any] | None] = []
    coordinator = SplitCoordinator(show=shown.append, clock=lambda: 0.0, run=lambda task: task())
    coordinator.attach(play.backend())
    coordinator.event("pad2", "start")
    coordinator.event("pad2", "start")
    assert "continua com um jogador" in shown[-1]["text"]
    assert calls["pairs"] == []
    assert coordinator.playing == ["pad1"]


def test_a_group_opens_from_the_game_page_with_one_player_per_controller() -> None:
    play, calls = _game_boy(running=None)
    with pytest.raises(SteamZeroError, match="Conecte outro controle"):
        play.start_group("pocket", ["pad1", "pad1", ""])
    assert play.start_group("pocket", ["pad1", "pad2", "pad3"]) == {
        "state": "running",
        "gameId": "pocket",
        "players": 2,  # a Game Boy pair takes two
    }
    [(_rom, _game, _scope, pair)] = calls["pairs"]
    assert pair.devices == ["pad1", "pad2"] and play.active
    with pytest.raises(SteamZeroError, match="Já há um jogo em grupo"):
        play.start_group("pocket", ["pad1", "pad2"])
    play.close()

    play, _calls = _game_boy(running=("other", "S9"))
    with pytest.raises(SteamZeroError, match="Feche o jogo"):
        play.start_group("pocket", ["pad1", "pad2"])


def test_an_advance_game_alone_invites_a_second_gba_and_allows_four() -> None:
    from steamzero.adapters.split_play import GbLinkPlay

    play = GbLinkPlay(
        running=lambda: ("sky", "S3"),
        target=lambda game_id: {
            "gameId": game_id,
            "rom": "/games/Sky.gba",
            "mechanism": "mgba",
            "emulator": "/x/mgba",
            "maxPlayers": 4,
        },
        end_solo=lambda *_a: True,
        host_device=lambda: "pad1",
        session_factory=lambda target, game_id: _Pair(),
    )
    solo = play.backend()
    assert solo is not None and solo.limit() == 4
    assert "Game Boy Advance" in solo.join_texts()["invite_text"]  # type: ignore[attr-defined]
