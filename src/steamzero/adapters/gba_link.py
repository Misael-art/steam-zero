# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Game Boy Advance in groups: up to four GBAs joined by mGBA's link cable.

mGBA 0.11 opens one window per game given on its command line and links them
all, as "Player 1 of N" to "Player N of N". Players 2 to 4 play managed copies
named after their seat, so each keeps a save of their own. Player 1 brings the
save of solo play in RetroArch's mGBA core, which stores the same data as
``.srm``; it returns when the group closes, after a verified backup each way.

A running group cannot gain a window from outside, so a new player joins by
reopening: the group closes, keeping every save, and opens again with one more
window. The player is asked to save in the game first.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from steamzero.adapters.gb_link import SoloSaveBridge, solo_save_folder
from steamzero.adapters.launcher_process import spawn_supervised
from steamzero.adapters.native_saves import NativeSaveVault
from steamzero.adapters.sandboxed_process import stop_sandboxed
from steamzero.core import fs, paths
from steamzero.core.errors import SteamZeroError
from steamzero.domain.split_play import MAX_PLAYERS

GBA_SUFFIXES = frozenset({".gba", ".agb"})
WINDOW_PATTERN = r"mgba"
INVITE_SECONDS = 45.0


def _seat_name(rom: Path, player: int) -> str:
    return f"{rom.stem} (Jogador {player}){rom.suffix}"


def _language(environment: Mapping[str, str] | None = None) -> str:
    """mGBA's interface language; its window titles name each player in it."""
    env = os.environ if environment is None else environment
    current = env.get("LC_ALL") or env.get("LC_MESSAGES") or env.get("LANG")
    return "pt_BR" if (current or "").lower().startswith("pt") else "en"


class GbaGroupSession:
    """One mGBA linking one window per player, for one game."""

    def __init__(
        self,
        rom: Path,
        appimage: Path,
        *,
        save_root: Path,
        root: Path | None = None,
        vault: NativeSaveVault | None = None,
        game_id: str = "game",
        solo_folder: str = "mGBA",
        tiling: Any | None = None,
        spawn: Callable[..., subprocess.Popen[bytes]] = spawn_supervised,
        environment: dict[str, str] | None = None,
    ) -> None:
        self._rom = rom
        self._appimage = appimage
        key = hashlib.sha256(str(rom).encode()).hexdigest()[:16]
        self._root = (root or paths.state_home() / "split" / "gba") / key
        self._tiling = tiling
        self._spawn = spawn
        self._environment = environment
        self._bridge = SoloSaveBridge(
            rom,
            save_root=save_root,
            group_saves=self._root / "saves",
            vault=vault or NativeSaveVault(paths.state_home() / "native-saves"),
            game_id=game_id,
            solo_folder=solo_folder,
            names={".srm": ".sav"},
        )
        self._lock = threading.Lock()
        self._process: subprocess.Popen[bytes] | None = None
        self._devices: list[str] = []

    @property
    def saves(self) -> Path:
        return self._root / "saves"

    def limit(self) -> int:
        return MAX_PLAYERS

    def players(self) -> list[str | None]:
        with self._lock:
            self._finish_if_closed()
            return list(self._devices) or [None]

    @property
    def alive(self) -> bool:
        with self._lock:
            self._finish_if_closed()
            return self._process is not None

    def join_texts(self) -> dict[str, Any]:
        return {
            "invite_text": "Jogador {player} detectado. Salve no jogo e pressione Start: "
            "o jogo reabre com mais um Game Boy Advance.",
            "joining_text": "Fechando com os saves e reabrindo com o Jogador {player}…",
            "invite_seconds": INVITE_SECONDS,
        }

    def join(self, device: str) -> None:
        """Reopen with one more player, keeping every save."""
        with self._lock:
            devices = [*self._devices, device]
        if len(devices) > MAX_PLAYERS:
            raise SteamZeroError(
                "E-TX-LOCKED", detail=f"O cabo link liga até {MAX_PLAYERS} jogadores."
            )
        self.close()
        self.start(devices)

    def leave(self, device: str) -> None:
        return None  # the window stays until the group closes

    def start(self, devices: list[str]) -> None:
        with self._lock:
            if self._process is not None:
                raise SteamZeroError("E-TX-LOCKED", detail="O grupo já está aberto.")
            if not self._appimage.is_file():
                raise SteamZeroError("E-COMPONENT-DEGRADED", detail="Instale o mGBA na Central.")
            seats = [device for device in devices[:MAX_PLAYERS] if device] or [""]
            games = self._prepare(len(seats))
            states = self._root / "states"
            argv = (
                str(self._appimage),
                "-C",
                f"savegamePath={self.saves}",
                "-C",
                f"savestatePath={states}",
                "-C",
                f"screenshotPath={self._root / 'screenshots'}",
                # With every folder set, mGBA opens the seat copies without asking
                # whether they came out of an archive.
                "-C",
                f"cheatsPath={self._root / 'cheats'}",
                "-C",
                "autoload=0",
                "-C",
                "autosave=0",
                *(str(game) for game in games),
            )
            environment = dict(self._environment if self._environment is not None else os.environ)
            environment.update(
                {
                    "APPIMAGELAUNCHER_DISABLE": "1",
                    # Its own config folder: the user's mGBA settings stay untouched.
                    "XDG_CONFIG_HOME": str(self._root / "config"),
                }
            )
            self._process = self._spawn(argv, env=environment, stdout=subprocess.DEVNULL)
            self._devices = [device for device in seats if device]

    def sync(self) -> None:
        """Place each player's window in their part of the screen; call periodically."""
        with self._lock:
            self._finish_if_closed()
            process, count = self._process, max(1, len(self._devices))
        if process is not None and self._tiling is not None and count > 1:
            self._tiling.sync_players(process, count)

    def close(self) -> None:
        with self._lock:
            # mGBA writes the games' saves as they change; wait for it to quit
            # before player 1's save goes back to solo play.
            if self._process is not None and not stop_sandboxed(
                # The AppImage runs mgba-qt under the name AppRun.
                self._process,
                ("mgba", "apprun"),
                grace=10.0,
            ):
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED",
                    detail="O mGBA não fechou a tempo; os saves do grupo foram mantidos.",
                )
            self._finish_if_closed(force=True)

    def _finish_if_closed(self, *, force: bool = False) -> None:
        if self._process is None or (self._process.poll() is None and not force):
            return
        self._process = None
        self._devices = []
        self._bridge.give_back()

    def _prepare(self, count: int) -> list[Path]:
        fs.ensure_dir(self._root, mode=0o700)
        for folder in ("saves", "states", "screenshots", "cheats", "config/mgba"):
            fs.ensure_dir(self._root / folder, mode=0o700)
        fs.write_atomic_text(
            self._root / "config" / "mgba" / "qt.ini",
            f"[General]\nlanguage={_language(self._environment)}\n",
        )
        games = [self._rom]
        for player in range(2, count + 1):
            copy = self._root / _seat_name(self._rom, player)
            if not copy.is_file() or copy.stat().st_size != self._rom.stat().st_size:
                fs.copy_file_atomic(self._rom, copy)
            games.append(copy)
        self._bridge.bring()
        return games


def group_session(rom: Path, game_id: str, appimage: Path) -> GbaGroupSession:
    from steamzero.adapters.minecraft_tiling import KWinTiling
    from steamzero.adapters.preservation import retroarch_save_root

    root = retroarch_save_root()
    if root is None:
        raise SteamZeroError("E-COMPONENT-DEGRADED", detail="Pasta de saves do RetroArch ausente.")
    return GbaGroupSession(
        rom,
        appimage,
        save_root=root,
        game_id=game_id,
        solo_folder=solo_save_folder(),
        tiling=KWinTiling(enabled=True, window_pattern=WINDOW_PATTERN),
    )
