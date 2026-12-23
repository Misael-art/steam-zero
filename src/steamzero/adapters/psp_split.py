# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""PSP group play: one PPSSPP window per player, linked by local ad hoc.

PPSSPP links instances on the same machine through its built-in ad hoc server:
instance N takes the loopback address 127.0.0.N, counted in ``/dev/shm``. Each
player gets a memory stick of their own (``XDG_CONFIG_HOME``), so the user's
``ppsspp.ini`` is never rewritten. Player 1's saves stay in the normal
SteamZero PSP memory stick through links; the other players keep their saves
in their own seat. Each window sees only its player's controller.

The counter is written before each window opens, because PPSSPP removes it
when any instance closes and the next one would take address 1 again. The
built-in server listens while the group is open.
"""

from __future__ import annotations

import configparser
import io
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from steamzero.adapters.launcher_process import spawn_supervised, terminate_child
from steamzero.adapters.minecraft_tiling import _child_tree
from steamzero.core import fs, paths
from steamzero.core.errors import SteamZeroError
from steamzero.domain.split_play import MAX_PLAYERS

PPSSPP_REF = "org.ppsspp.PPSSPP"
WINDOW_PATTERN = r"ppsspp"
COUNTER = Path("/dev/shm/PPSSPP_ID")  # noqa: S108 - PPSSPP's fixed shm_open name
COUNTER_SIZE = 4096
_SEAT = re.compile(r"seat[1-4]\Z")
# Keys SteamZero sets in each seat; everything else follows the user's settings.
_OVERRIDES: dict[str, dict[str, str]] = {
    "General": {
        "FirstRun": "False",
        "CheckForNewVersion": "False",
        "PauseOnLostFocus": "False",
        "DiscordRichPresence": "False",
    },
    "Graphics": {"FullScreen": "False"},
    "Network": {
        "EnableWlan": "True",
        "proAdhocServer": "127.0.0.1",
        "EnableNetworkChat": "False",
    },
}


def user_memstick(home: Path | None = None) -> Path:
    """The memory stick used by SteamZero's normal PPSSPP launches."""
    return (home or Path.home()) / ".var/app" / PPSSPP_REF / "config/ppsspp"


def write_counter(next_id: int, total: int, counter: Path = COUNTER) -> None:
    """Make the next PPSSPP instance take ``next_id + 1``."""
    if not (0 <= next_id < MAX_PLAYERS and 0 <= total <= MAX_PLAYERS):
        raise ValueError("contador fora do limite")
    data = bytes((0, 0, next_id, total)).ljust(COUNTER_SIZE, b"\0")
    if counter.is_symlink():
        raise SteamZeroError("E-CONTENT-UNSAFE-PATH", detail="O contador do PPSSPP é um link.")
    fd = os.open(counter, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        os.ftruncate(fd, COUNTER_SIZE)
        os.pwrite(fd, data, 0)
    finally:
        os.close(fd)


def read_counter(counter: Path = COUNTER) -> tuple[int, int] | None:
    try:
        with counter.open("rb") as handle:
            data = handle.read(4)
    except OSError:
        return None
    return (data[2], data[3]) if len(data) == 4 else None


def seat_ini(seat: int, user_ini: str | None) -> str:
    """The seat's ppsspp.ini: the user's settings with the group overrides."""
    parser = configparser.RawConfigParser(strict=False, interpolation=None)
    parser.optionxform = str  # type: ignore[assignment,method-assign]
    if user_ini:
        try:
            parser.read_string(user_ini)
        except configparser.Error:
            parser = configparser.RawConfigParser(strict=False, interpolation=None)
            parser.optionxform = str  # type: ignore[assignment,method-assign]
    sections = {
        **_OVERRIDES,
        "Network": {**_OVERRIDES["Network"], "EnableAdhocServer": str(seat == 1)},
        "SystemParam": {"NickName": f"Jogador{seat}"},
    }
    for section, values in sections.items():
        if not parser.has_section(section):
            parser.add_section(section)
        for key, value in values.items():
            parser.set(section, key, value)
    if seat > 1 and parser.has_section("Sound"):
        # PPSSPP silences secondary instances; keep that explicit in the file too.
        parser.set("Sound", "GameVolume", "0")
    output = io.StringIO()
    parser.write(output, space_around_delimiters=True)
    return output.getvalue()


@dataclass
class _Seat:
    number: int
    device: str
    process: subprocess.Popen[bytes]


class PspGroupSession:
    """Open, link and tile one PPSSPP window per player for one game."""

    def __init__(
        self,
        rom: Path | None,
        *,
        root: Path | None = None,
        memstick: Path | None = None,
        isolate: Callable[[str], Any] | None = None,
        spawn: Callable[..., subprocess.Popen[bytes]] = spawn_supervised,
        tiling: Any | None = None,
        which: Callable[[str], str | None] = shutil.which,
        counter: Path = COUNTER,
        running_ppsspp: Callable[[], bool] | None = None,
        flatpak_scope: str = "--user",
    ) -> None:
        self._rom = rom
        self._root = root or paths.state_home() / "split" / "psp"
        self._memstick = memstick or user_memstick()
        self._isolate = isolate or _default_isolation
        self._spawn = spawn
        self._tiling = tiling
        self._which = which
        self._counter = counter
        self._running_ppsspp = running_ppsspp or _ppsspp_running
        self._scope = flatpak_scope
        self._lock = threading.Lock()
        self._seats: list[_Seat] = []

    def limit(self) -> int:
        return MAX_PLAYERS

    def players(self) -> list[str | None]:
        with self._lock:
            self._reap()
            return [seat.device for seat in self._seats] or [None]

    @property
    def alive(self) -> bool:
        with self._lock:
            self._reap()
            return bool(self._seats)

    def start(self, host_device: str) -> None:
        with self._lock:
            if self._seats:
                raise SteamZeroError("E-TX-LOCKED", detail="O grupo já está aberto.")
            if self._running_ppsspp():
                raise SteamZeroError(
                    "E-CONTENT-BUSY", detail="Feche o PPSSPP aberto antes de jogar em grupo."
                )
            self._open(1, host_device)

    def join(self, device: str) -> None:
        with self._lock:
            self._reap()
            if not self._seats:
                raise SteamZeroError("E-TX-STALE-PLAN", detail="O jogo do Jogador 1 foi fechado.")
            if any(seat.device == device for seat in self._seats):
                raise SteamZeroError("E-TX-LOCKED", detail="Este controle já está jogando.")
            used = {seat.number for seat in self._seats}
            free = next((n for n in range(2, MAX_PLAYERS + 1) if n not in used), None)
            if free is None:
                raise SteamZeroError("E-TX-LOCKED", detail="O grupo já tem quatro jogadores.")
            self._open(free, device)

    def leave(self, device: str) -> None:
        with self._lock:
            for seat in [item for item in self._seats if item.device == device]:
                if seat.number == 1:
                    continue  # player 1 leaves by closing the game
                _stop_seat(seat)
                self._seats.remove(seat)
            self._tile()

    def close(self) -> None:
        with self._lock:
            for seat in reversed(self._seats):
                _stop_seat(seat)
            self._seats.clear()

    def sync(self) -> None:
        """Retile after a window opened, closed or moved; call periodically."""
        with self._lock:
            self._reap()
            self._tile()

    def _reap(self) -> None:
        self._seats = [seat for seat in self._seats if seat.process.poll() is None]
        if self._seats and not any(seat.number == 1 for seat in self._seats):
            # Player 1 hosts the ad hoc server; the group ends with that window.
            for seat in self._seats:
                _stop_seat(seat)
            self._seats = []

    def _tile(self) -> None:
        if self._tiling is not None:
            self._tiling.sync(
                [seat.process for seat in sorted(self._seats, key=lambda s: s.number)]
            )

    def _seat_dir(self, number: int) -> Path:
        fs.ensure_dir(self._root, mode=0o700)
        return fs.ensure_private_child(self._root, f"seat{number}")

    def _prepare_memstick(self, number: int) -> Path:
        seat = self._seat_dir(number)
        stick = seat / "ppsspp"
        system = stick / "PSP" / "SYSTEM"
        fs.ensure_dir(system, mode=0o700)
        user_system = self._memstick / "PSP" / "SYSTEM"
        user_ini = None
        if (user_system / "ppsspp.ini").is_file() and not (user_system / "ppsspp.ini").is_symlink():
            user_ini = (user_system / "ppsspp.ini").read_text(encoding="utf-8", errors="replace")
        fs.write_atomic_text(system / "ppsspp.ini", seat_ini(number, user_ini))
        controls = user_system / "controls.ini"
        if controls.is_file() and not controls.is_symlink():
            fs.copy_file_atomic(controls, system / "controls.ini")
        if number == 1:
            # Player 1 keeps saving where normal launches save.
            for name in ("SAVEDATA", "PPSSPP_STATE"):
                target = self._memstick / "PSP" / name
                fs.ensure_dir(target, mode=0o700)
                link = stick / "PSP" / name
                if link.is_symlink() and Path(os.readlink(link)) == Path(os.path.realpath(target)):
                    continue
                if link.exists() or link.is_symlink():
                    raise SteamZeroError(
                        "E-CONTENT-UNSAFE-PATH",
                        detail="A pasta de saves do Jogador 1 no grupo foi alterada.",
                    )
                fs.symlink_atomic(target, link)
        return seat

    def _open(self, number: int, device: str) -> None:
        flatpak = self._which("flatpak")
        if flatpak is None:
            raise SteamZeroError("E-COMPONENT-DEGRADED", detail="Flatpak indisponível.")
        prepared = self._isolate(device)
        seat = self._prepare_memstick(number)
        if number == 1 and self._counter.exists() and not self._running_ppsspp():
            # A crash leaves the counter behind; no PPSSPP uses it now.
            fs.remove_file(self._counter)
        write_counter(number - 1, len(self._seats), self._counter)
        argv = (
            *prepared.wrapper,
            flatpak,
            "run",
            self._scope,
            *prepared.flatpak_flags,
            "--device=shm",
            f"--filesystem={seat}:create",
            f"--env=XDG_CONFIG_HOME={seat}",
            PPSSPP_REF,
            "--windowed",
            "--escape-exit",
            f"--log={seat / 'ppsspp.log'}",
            # Without a game, PPSSPP opens its menu; used by the host probe.
            *((str(self._rom),) if self._rom is not None else ()),
        )
        process = self._spawn(argv, stdout=subprocess.DEVNULL)
        self._seats.append(_Seat(number, device, process))
        self._tile()


def _default_isolation(device: str) -> Any:
    from steamzero.adapters.minecraft_input import MinecraftInputs

    return MinecraftInputs().isolated_gamepad(device)


def _ppsspp_running(proc: Path = Path("/proc")) -> bool:
    for entry in proc.iterdir() if proc.is_dir() else ():
        if not entry.name.isdigit():
            continue
        try:
            name = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        if name.startswith("PPSSPP"):
            return True
    return False


def seat_directories(root: Path) -> Sequence[Path]:
    return (
        sorted(path for path in root.iterdir() if _SEAT.fullmatch(path.name))
        if root.is_dir()
        else []
    )


def _stop_seat(seat: _Seat, *, grace: float = 4.0) -> None:
    """Ask the seat's PPSSPP to quit, then end the supervised wrapper.

    The Flatpak sandbox runs in a session of its own, so signalling the
    wrapper's group would leave PPSSPP behind. Only descendants of the seat's
    own process are signalled.
    """
    tree = _child_tree(seat.process.pid) if seat.process.poll() is None else ()
    games = []
    for pid in tree:
        try:
            name = (Path("/proc") / str(pid) / "comm").read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if name.startswith("PPSSPP"):
            games.append(pid)
    for pid in games:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            continue
    deadline = time.monotonic() + grace
    while games and time.monotonic() < deadline:
        games = [pid for pid in games if Path(f"/proc/{pid}").exists()]
        time.sleep(0.1)
    terminate_child(seat.process, grace_seconds=1.0)
