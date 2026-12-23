# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Let more players join a running game: notice, invitation, join and tiles.

A controller that connects, or presses Start, during a split-capable game is
invited with a banner over the game. Pressing Start again asks the game's
mechanism to add a player with that controller; the mechanism opens the new
window and the screen is tiled for two, three or four players. A controller
that disconnects frees its seat. The coordinator never closes or signals a
game window itself.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from steamzero.core.errors import SteamZeroError
from steamzero.domain.split_play import JoinFlow

NOTICE_SECONDS = 4.0
GB_INVITE_SECONDS = 45.0  # time to save in the game before pressing Start again
_log = logging.getLogger(__name__)


class SplitBackend(Protocol):
    """One running game that can add and remove players."""

    def limit(self) -> int: ...

    def players(self) -> list[str | None]: ...

    def join(self, device: str) -> None: ...

    def leave(self, device: str) -> None: ...


class SplitCoordinator:
    """Drive the join flow for the backend of the game being played."""

    def __init__(
        self,
        *,
        show: Callable[[dict[str, object] | None], None],
        clock: Callable[[], float] = time.monotonic,
        run: Callable[[Callable[[], None]], None] | None = None,
    ) -> None:
        self._show = show
        self._clock = clock
        self._run = run or (lambda task: threading.Thread(target=task, daemon=True).start())
        self._lock = threading.Lock()
        self._backend: SplitBackend | None = None
        self._flow: JoinFlow | None = None
        self._message: tuple[dict[str, object], float] | None = None

    def attach(self, backend: SplitBackend | None) -> None:
        """Follow a new game, or none; the seats are read from the backend."""
        with self._lock:
            if backend is self._backend:
                return
            self._backend = backend
            self._flow = None
            if backend is not None:
                players = backend.players()
                texts = getattr(backend, "join_texts", None)
                self._flow = JoinFlow(
                    players[0] if players else None,
                    backend.limit(),
                    **(texts() if callable(texts) else {}),
                )
                self._flow.players = list(players) or [None]
            self._message = None
        self._refresh()

    @property
    def playing(self) -> list[str]:
        with self._lock:
            return [device for device in (self._flow.players if self._flow else []) if device]

    def event(self, device: str, kind: str) -> None:
        with self._lock:
            flow, backend = self._flow, self._backend
            if flow is None or backend is None:
                return
            now = self._clock()
            requested = None
            if kind == "connected":
                flow.connected(device, now)
            elif kind == "start":
                if device not in flow.players and flow.count >= flow.limit:
                    self._message = (flow.full_notice(), now + NOTICE_SECONDS)
                requested = flow.start_pressed(device, now)
            elif kind == "disconnected":
                seat = flow.disconnected(device)
                if seat is not None:
                    self._message = (
                        {"kind": "left", "player": seat, "text": f"O Jogador {seat} saiu."},
                        now + NOTICE_SECONDS,
                    )
                    self._run(lambda: self._leave(backend, device))
        if requested is not None:
            self._run(lambda: self._join(backend, flow, requested))
        self._refresh()

    def _join(self, backend: SplitBackend, flow: JoinFlow, device: str) -> None:
        try:
            backend.join(device)
        except (SteamZeroError, OSError, ValueError) as exc:
            detail = exc.detail if isinstance(exc, SteamZeroError) else str(exc)
            with self._lock:
                flow.join_failed(device)
                self._message = (
                    {
                        "kind": "full",
                        "player": flow.count + 1,
                        "text": f"Não foi possível adicionar o Jogador {flow.count + 1}. "
                        f"{detail or ''}".strip(),
                    },
                    self._clock() + NOTICE_SECONDS * 2,
                )
        else:
            with self._lock:
                seat = flow.joined(device)
                self._message = (
                    {"kind": "joining", "player": seat, "text": f"Jogador {seat} entrou!"},
                    self._clock() + NOTICE_SECONDS,
                )
        self._refresh()

    @staticmethod
    def _leave(backend: SplitBackend, device: str) -> None:
        try:
            backend.leave(device)
        except (SteamZeroError, OSError, ValueError):
            return

    def tick(self) -> None:
        """Expire banners; call periodically from the owner loop."""
        self._refresh()

    def notice(self) -> dict[str, object] | None:
        with self._lock:
            now = self._clock()
            if self._flow is None:
                return None
            live = self._flow.notice(now)
            if live is not None and live.get("kind") == "joining":
                return live
            if self._message is not None and now < self._message[1]:
                return self._message[0]
            return live

    def _refresh(self) -> None:
        self._show(self.notice())


class MinecraftSplitBackend:
    """Add a Java player with the next profile prepared for the match version."""

    def __init__(self, journey: Any) -> None:
        self._journey = journey
        self._devices: dict[str, str] = {}

    def _world(self) -> dict[str, Any]:
        world = self._journey.local_view(include_avatars=False)
        return world if isinstance(world, dict) else {}

    def limit(self) -> int:
        world = self._world()
        value = world.get("maxPlayers")
        return value if type(value) is int and value > 0 else 1

    def players(self) -> list[str | None]:
        world = self._world()
        seats: list[str | None] = []
        for player in world.get("players") or []:
            if not isinstance(player, dict):
                continue
            device = player.get("deviceId")
            profile = player.get("profileId")
            seats.append(
                device
                if isinstance(device, str)
                else next((d for d, p in self._devices.items() if p == profile), None)
            )
        return seats or [None]

    def join(self, device: str) -> None:
        world = self._world()
        if world.get("state") != "running" or world.get("componentId") != "minecraft-java":
            raise SteamZeroError("E-TX-STALE-PLAN", detail="A partida local não está em andamento.")
        playing = {
            player.get("profileId")
            for player in world.get("players") or []
            if isinstance(player, dict)
        }
        version = world.get("version")
        edition = next(
            (row for row in self._journey.view()["editions"] if row.get("id") == "minecraft-java"),
            None,
        )
        for summary in edition.get("profiles", []) if edition else []:
            profile_id = summary.get("id")
            if not isinstance(profile_id, str) or profile_id in playing:
                continue
            view = self._journey.profile_view("minecraft-java", profile_id)
            instance = next(
                (
                    row["instance"]
                    for row in view.get("localInstances", [])
                    if row.get("version") == version
                ),
                None,
            )
            if instance is None:
                continue
            self._journey.request(
                {
                    "action": "controls",
                    "componentId": "minecraft-java",
                    "profileId": profile_id,
                    "controls": {"mode": "gamepad", "deviceId": device},
                }
            )
            self._journey.request(
                {
                    "action": "local-join",
                    "componentId": "minecraft-java",
                    "profileId": profile_id,
                    "instance": instance,
                    "sessionId": world.get("sessionId"),
                }
            )
            self._devices[device] = profile_id
            return
        raise SteamZeroError(
            "E-CONTENT-INCOMPLETE",
            detail=f"Prepare outro perfil de Minecraft com a versão {version} na Central.",
        )

    def leave(self, device: str) -> None:
        profile_id = self._devices.pop(device, None)
        world = self._world()
        if profile_id is None or not isinstance(world.get("sessionId"), str):
            return
        self._journey.request(
            {
                "action": "local-leave",
                "componentId": "minecraft-java",
                "profileId": profile_id,
                "sessionId": world["sessionId"],
            }
        )


class PspGroupPlay:
    """The Launcher's PSP group: opened from the game page, joined by Start."""

    def __init__(
        self,
        *,
        target: Callable[[str], Any],
        host_device: Callable[[], str | None],
        session_factory: Callable[[Path, str], Any] | None = None,
    ) -> None:
        self._target = target
        self._host_device = host_device
        self._session_factory = session_factory or _psp_session
        self._lock = threading.Lock()
        self.session: Any | None = None

    @property
    def active(self) -> bool:
        with self._lock:
            return self.session is not None and self.session.alive

    def start(self, game_id: str) -> dict[str, Any]:
        with self._lock:
            if self.session is not None and self.session.alive:
                raise SteamZeroError("E-TX-LOCKED", detail="Já há um jogo em grupo aberto.")
            device = self._host_device()
            if not device:
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED",
                    detail="Conecte um controle: cada jogador usa o próprio controle.",
                )
            target = self._target(game_id)
            rom = target.get("rom") if isinstance(target, dict) else None
            if not isinstance(rom, str) or not rom:
                raise SteamZeroError("E-CONTENT-UNSUPPORTED", detail="Jogo indisponível em grupo.")
            session = self._session_factory(Path(rom), str(target.get("scope") or "--user"))
            session.start(device)
            self.session = session
            return {"state": "running", "gameId": game_id, "players": 1}

    def close(self) -> None:
        with self._lock:
            if self.session is not None:
                self.session.close()
                self.session = None


class _SoloGameBoy:
    """A handheld game played alone that another controller reopens linked by cable."""

    def __init__(
        self, owner: GbLinkPlay, game_id: str, session_id: str, target: dict[str, Any]
    ) -> None:
        self._owner = owner
        self.game_id = game_id
        self.session_id = session_id
        self.target = target

    def limit(self) -> int:
        maximum = self.target.get("maxPlayers")
        return maximum if isinstance(maximum, int) and 2 <= maximum <= 4 else 2

    def players(self) -> list[str | None]:
        return [self._owner.host_device()]

    def join_texts(self) -> dict[str, Any]:
        advance = self.target.get("mechanism") == "mgba"
        return {
            "invite_text": "Jogador {player} detectado. Salve no jogo e pressione Start: "
            + (
                "o jogo reabre com dois Game Boy Advance ligados."
                if advance
                else "o jogo reabre com dois Game Boys ligados."
            ),
            "joining_text": "Fechando com o save e reabrindo em dupla…",
            "invite_seconds": GB_INVITE_SECONDS,
        }

    def join(self, device: str) -> None:
        self._owner.reopen(self, device)

    def leave(self, device: str) -> None:
        return None


class GbLinkPlay:
    """Game Boy family by cable: a solo game closes with its save and reopens linked.

    Game Boy and Color pair up in TGB Dual; Game Boy Advance opens in mGBA with
    up to four players, and each new player reopens it with one more window.
    Only the game's own save goes along; the player saves in the game before
    pressing Start again. Closing goes through the session's normal exit, which
    lets RetroArch write the save. A group can also start from the game page.
    """

    def __init__(
        self,
        *,
        running: Callable[[], tuple[str, str] | None],
        target: Callable[[str], Any],
        end_solo: Callable[[str, str], bool],
        host_device: Callable[[], str | None],
        session_factory: Callable[[dict[str, Any], str], Any] | None = None,
    ) -> None:
        self._running = running
        self._target = target
        self._end_solo = end_solo
        self.host_device = host_device
        self._session_factory = session_factory or _link_session
        self._lock = threading.Lock()
        self._solo: _SoloGameBoy | None = None
        self._refused: str | None = None
        self.session: Any | None = None

    @property
    def active(self) -> bool:
        with self._lock:
            return self.session is not None and self.session.alive

    def backend(self) -> SplitBackend | None:
        with self._lock:
            pair = self.session
        if pair is not None:
            if pair.alive:
                sync = getattr(pair, "sync", None)
                if callable(sync):
                    sync()
                backend: SplitBackend = pair
                return backend
            with self._lock:
                self.session = None
        running = self._running()
        if running is None or not self.host_device():
            # Without player 1's controller its own Start (often Pause) could reopen the game.
            self._solo = None
            return None
        game_id, session_id = running
        if self._solo is not None and self._solo.session_id == session_id:
            return self._solo
        if self._refused == session_id:
            return None
        try:
            target = self._checked_target(game_id)
        except (SteamZeroError, OSError, ValueError):
            self._refused = session_id  # not a linkable game; ask once per session
            return None
        self._solo = _SoloGameBoy(self, game_id, session_id, target)
        return self._solo

    def _checked_target(self, game_id: str) -> dict[str, Any]:
        target = self._target(game_id)
        rom = target.get("rom") if isinstance(target, dict) else None
        if not isinstance(rom, str) or not rom:
            raise SteamZeroError("E-CONTENT-UNSUPPORTED", detail="Jogo indisponível em grupo.")
        return dict(target)

    def reopen(self, solo: _SoloGameBoy, device: str) -> None:
        target = self._checked_target(solo.game_id)
        if not self._end_solo(solo.game_id, solo.session_id):
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="O jogo não fechou; ele continua com um jogador."
            )
        session = self._session_factory(target, solo.game_id)
        session.start([self.host_device() or "", device])
        with self._lock:
            self.session = session
            self._solo = None

    def start_group(self, game_id: str, devices: list[str]) -> dict[str, Any]:
        """Open a group from the game page, one player per connected controller."""
        with self._lock:
            if self.session is not None and self.session.alive:
                raise SteamZeroError("E-TX-LOCKED", detail="Já há um jogo em grupo aberto.")
        if self._running() is not None:
            raise SteamZeroError(
                "E-CONTENT-BUSY", detail="Feche o jogo em andamento antes de jogar em grupo."
            )
        target = self._checked_target(game_id)
        maximum = target.get("maxPlayers")
        limit = maximum if isinstance(maximum, int) and 2 <= maximum <= 4 else 2
        seats = list(dict.fromkeys(device for device in devices if device))[:limit]
        if len(seats) < 2:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail="Conecte outro controle: cada jogador usa o próprio controle.",
            )
        session = self._session_factory(target, game_id)
        session.start(seats)
        with self._lock:
            self.session = session
        return {"state": "running", "gameId": game_id, "players": len(seats)}

    def close(self) -> None:
        with self._lock:
            pair, self.session = self.session, None
        if pair is not None:
            pair.close()


def _link_session(target: dict[str, Any], game_id: str) -> Any:
    rom = Path(str(target["rom"]))
    if target.get("mechanism") == "mgba":
        from steamzero.adapters.gba_link import group_session

        return group_session(rom, game_id, Path(str(target["emulator"])))
    from steamzero.adapters.gb_link import link_session

    scope = str(target.get("scope"))
    return link_session(rom, game_id, scope if scope in {"--user", "--system"} else "--user")


def _psp_session(rom: Path, scope: str) -> Any:
    from steamzero.adapters.minecraft_tiling import KWinTiling
    from steamzero.adapters.psp_split import WINDOW_PATTERN, PspGroupSession

    return PspGroupSession(
        rom,
        tiling=KWinTiling(enabled=True, window_pattern=WINDOW_PATTERN),
        flatpak_scope=scope,
    )


class SplitPlayService:
    """Follow the running game and keep the watcher, banner and tiles in step."""

    def __init__(
        self,
        *,
        minecraft: Any | None,
        psp: PspGroupPlay | None = None,
        game_boy: GbLinkPlay | None = None,
        watcher_factory: Callable[[Callable[[str, str], None]], Any] | None = None,
        notice: Any | None = None,
        interval: float = 1.0,
    ) -> None:
        from steamzero.adapters.player_join import JoinWatcher
        from steamzero.adapters.session_notice import SessionNotice

        self._notice = notice if notice is not None else SessionNotice()
        self.coordinator = SplitCoordinator(show=self._notice.show)
        self._watcher = (watcher_factory or JoinWatcher)(self.coordinator.event)
        self._minecraft = MinecraftSplitBackend(minecraft) if minecraft is not None else None
        self._psp = psp
        self._game_boy = game_boy
        self._interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _backend(self) -> SplitBackend | None:
        psp = self._psp.session if self._psp is not None else None
        if psp is not None and psp.alive:
            psp.sync()
            backend: SplitBackend = psp
            return backend
        game_boy = self._game_boy.backend() if self._game_boy is not None else None
        if game_boy is not None:
            return game_boy
        if self._minecraft is None:
            return None
        try:
            world = self._minecraft._world()
        except (OSError, SteamZeroError):
            return None
        running = world.get("state") == "running" and world.get("componentId") == "minecraft-java"
        return self._minecraft if running else None

    def step(self) -> None:
        backend = self._backend()
        self.coordinator.attach(backend)
        self._watcher.set_active(backend is not None)
        self._watcher.set_playing(self.coordinator.playing)
        self.coordinator.tick()

    def start(self) -> None:
        if self._thread is None:
            self._watcher.start()
            self._thread = threading.Thread(target=self._run, name="split-play", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self.step()
            except Exception:  # the Launcher must outlive a failed observation
                _log.warning("observação da tela dividida falhou", exc_info=True)

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2)
        self._watcher.close()
        self._notice.close()
