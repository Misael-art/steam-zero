# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Game Boy and Color in pairs: two Game Boys joined by TGB Dual's link cable.

RetroArch loads TGB Dual's ``gb_link_2p`` subsystem with two copies of the
game. Both Game Boys run side by side in one window, each player with a
controller of their own, and both saves are written. Player 2's copy has its
own name, so it keeps its own save. Player 1's save lives where solo play
keeps it (one folder per core): it is copied into the pair's folder before
the game opens and written back when it closes, each time after a verified
backup. A save state does not move between cores; only the game's own save
does.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import threading
from collections.abc import Callable, Mapping
from pathlib import Path

from steamzero.adapters.launcher_process import spawn_supervised
from steamzero.adapters.native_saves import NativeSaveFile, NativeSaveVault, find_native_saves
from steamzero.adapters.sandboxed_process import stop_sandboxed
from steamzero.core import fs, paths
from steamzero.core.errors import SteamZeroError

RETROARCH_REF = "org.libretro.RetroArch"
SUBSYSTEM = "gb_link_2p"
PLAYER_TWO = " (Jogador 2)"
SAVE_SUFFIXES = (".srm", ".rtc")
LINK_SUFFIXES = frozenset({".gb", ".gbc", ".sgb", ".dmg", ".cgb"})
CORE_OPTIONS = {
    "tgbdual_gblink_enable": "enabled",
    "tgbdual_screen_placement": "left-right",
    "tgbdual_switch_screens": "normal",
    "tgbdual_single_screen_mp": "both players",
    "tgbdual_audio_output": "Both (mixed)",
}


def _quoted(value: str) -> str:
    if any(char in value for char in '"\n\r\0'):
        raise SteamZeroError("E-CONTENT-UNSAFE-PATH", detail="caminho inválido para o RetroArch")
    return f'"{value}"'


class SoloSaveBridge:
    """Player 1's save moves between solo play and a group, with a backup each way.

    ``names`` maps each solo save suffix to the group emulator's suffix for the
    same data. The newest solo copy goes in; on the way back, the solo file is
    replaced only after a verified backup, and a first save never covers one
    that solo play wrote meanwhile.
    """

    def __init__(
        self,
        rom: Path,
        *,
        save_root: Path,
        group_saves: Path,
        vault: NativeSaveVault,
        game_id: str,
        solo_folder: str,
        names: Mapping[str, str],
    ) -> None:
        self._rom = rom
        self._save_root = save_root
        self._group = group_saves
        self._vault = vault
        self._game_id = game_id
        self._solo_folder = solo_folder
        self._names = dict(names)
        self._origins: dict[str, NativeSaveFile] = {}

    def bring(self) -> None:
        fs.ensure_dir(self._group, mode=0o700)
        self._origins = {}
        for save in find_native_saves(self._save_root, self._rom):
            suffix = save.path.suffix
            current = self._origins.get(suffix)
            if suffix in self._names and (
                current is None or save.path.stat().st_mtime > current.path.stat().st_mtime
            ):
                self._origins[suffix] = save
        for solo_suffix, group_suffix in self._names.items():
            group_copy = self._group / f"{self._rom.stem}{group_suffix}"
            origin = self._origins.get(solo_suffix)
            if origin is None:
                fs.remove_file(group_copy)  # an older group must not win over solo play
                continue
            self._vault.snapshot(self._game_id, origin, reason="before-link")
            fs.copy_file_atomic(origin.path, group_copy)

    def give_back(self) -> None:
        for solo_suffix, group_suffix in self._names.items():
            produced = self._group / f"{self._rom.stem}{group_suffix}"
            if not produced.is_file() or produced.is_symlink():
                continue
            origin = self._origins.get(solo_suffix)
            if origin is None:
                # The first save of this game goes where solo play looks for it.
                target = self._save_root / self._solo_folder / f"{self._rom.stem}{solo_suffix}"
                fs.ensure_dir(target.parent, mode=0o700)
                if target.exists():
                    continue  # solo play saved meanwhile; never overwrite it unseen
            else:
                target = origin.path
                if not target.is_file():
                    continue
                if fs.hash_file(target, algo="sha256") == fs.hash_file(produced, algo="sha256"):
                    continue
                self._vault.snapshot(self._game_id, origin, reason="before-link-return")
            fs.copy_file_atomic(produced, target)


class GbLinkSession:
    """Open, save and close one linked pair for one game."""

    def __init__(
        self,
        rom: Path,
        core: Path,
        *,
        save_root: Path,
        root: Path | None = None,
        vault: NativeSaveVault | None = None,
        game_id: str = "game",
        spawn: Callable[..., subprocess.Popen[bytes]] = spawn_supervised,
        which: Callable[[str], str | None] = shutil.which,
        flatpak_scope: str = "--user",
        solo_folder: str = "mGBA",
        extra_config: tuple[str, ...] = (),
    ) -> None:
        self._rom = rom
        self._extra_config = extra_config
        self._core = core
        key = hashlib.sha256(str(rom).encode()).hexdigest()[:16]
        self._root = (root or paths.state_home() / "split" / "gb") / key
        self._vault = vault or NativeSaveVault(paths.state_home() / "native-saves")
        self._game_id = game_id
        self._spawn = spawn
        self._which = which
        self._scope = flatpak_scope
        self._lock = threading.Lock()
        self._process: subprocess.Popen[bytes] | None = None
        self._devices: list[str] = []
        self._bridge = SoloSaveBridge(
            rom,
            save_root=save_root,
            group_saves=self._root / "saves",
            vault=self._vault,
            game_id=game_id,
            solo_folder=solo_folder,
            names={suffix: suffix for suffix in SAVE_SUFFIXES},
        )

    @property
    def saves(self) -> Path:
        return self._root / "saves"

    def limit(self) -> int:
        return 2

    def players(self) -> list[str | None]:
        with self._lock:
            self._finish_if_closed()
            return list(self._devices) or [None]

    @property
    def alive(self) -> bool:
        with self._lock:
            self._finish_if_closed()
            return self._process is not None

    def join(self, device: str) -> None:
        raise SteamZeroError("E-TX-LOCKED", detail="O cabo link liga dois jogadores.")

    def leave(self, device: str) -> None:
        return None  # each Game Boy keeps running; the pair ends together

    def start(self, devices: list[str]) -> None:
        with self._lock:
            if self._process is not None:
                raise SteamZeroError("E-TX-LOCKED", detail="A dupla já está aberta.")
            flatpak = self._which("flatpak")
            if flatpak is None:
                raise SteamZeroError("E-COMPONENT-DEGRADED", detail="Flatpak indisponível.")
            if not self._core.is_file():
                raise SteamZeroError(
                    "E-CONTENT-UNSUPPORTED", detail="Instale o núcleo TGB Dual na Central."
                )
            second = self._prepare()
            config = self._write_config()
            argv = (
                flatpak,
                "run",
                self._scope,
                RETROARCH_REF,
                "--appendconfig",
                str(config),
                "-L",
                str(self._core),
                "--subsystem",
                SUBSYSTEM,
                str(self._rom),
                str(second),
            )
            self._process = self._spawn(argv, stdout=subprocess.DEVNULL)
            self._devices = [device for device in devices[:2] if device]

    def close(self) -> None:
        with self._lock:
            # RetroArch writes both saves when it quits; wait for that
            # before player 1's save goes back to solo play.
            if self._process is not None and not stop_sandboxed(
                self._process, ("retroarch",), grace=10.0
            ):
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED",
                    detail="O RetroArch não fechou a tempo; os saves da dupla foram mantidos.",
                )
            self._finish_if_closed(force=True)

    def _finish_if_closed(self, *, force: bool = False) -> None:
        if self._process is None or (self._process.poll() is None and not force):
            return
        self._process = None
        self._devices = []
        self._write_back()

    def _second_copy(self) -> Path:
        return self._root / f"{self._rom.stem}{PLAYER_TWO}{self._rom.suffix}"

    def _prepare(self) -> Path:
        fs.ensure_dir(self._root, mode=0o700)
        fs.ensure_dir(self.saves, mode=0o700)
        fs.ensure_dir(self._root / "states", mode=0o700)
        second = self._second_copy()
        if not second.is_file() or second.stat().st_size != self._rom.stat().st_size:
            fs.copy_file_atomic(self._rom, second)
        self._bridge.bring()
        return second

    def _write_config(self) -> Path:
        options = self._root / "tgbdual.opt"
        fs.write_atomic_text(
            options, "".join(f"{key} = {_quoted(value)}\n" for key, value in CORE_OPTIONS.items())
        )
        lines = [
            "# SteamZero-Session-Managed: true",
            f"savefile_directory = {_quoted(str(self.saves))}",
            'sort_savefiles_enable = "false"',
            'sort_savefiles_by_content_enable = "false"',
            'savefiles_in_content_dir = "false"',
            f"core_options_path = {_quoted(str(options))}",
            'global_core_options = "true"',
            'game_specific_options = "false"',
            'config_save_on_exit = "false"',
            # A state would replace the save just brought from solo play.
            f"savestate_directory = {_quoted(str(self._root / 'states'))}",
            'savestate_auto_load = "false"',
            'savestate_auto_save = "false"',
            'sort_savestates_enable = "false"',
            'sort_savestates_by_content_enable = "false"',
            'savestates_in_content_dir = "false"',
            # The pair is not another game: keep player 2's copy out of the history.
            'history_list_enable = "false"',
            *self._extra_config,
        ]
        config = self._root / "link.cfg"
        fs.write_atomic_text(config, "\n".join(lines) + "\n")
        return config

    def _write_back(self) -> None:
        """Return player 1's save to solo play, keeping a copy of what it replaces."""
        self._bridge.give_back()


def tgbdual_core(home: Path | None = None) -> Path:
    return (
        (home or Path.home())
        / ".var/app"
        / RETROARCH_REF
        / "config/retroarch/cores"
        / ("tgbdual_libretro.so")
    )


def solo_save_folder(home: Path | None = None, core_name: str = "mGBA") -> str:
    """The folder solo play saves in: the core's name when RetroArch sorts saves."""
    config = (home or Path.home()) / ".var/app" / RETROARCH_REF / "config/retroarch/retroarch.cfg"
    try:
        lines = config.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return core_name  # RetroArch's own default sorts saves by core
    for line in lines:
        key, _, value = line.partition("=")
        if key.strip() == "sort_savefiles_enable":
            return core_name if value.strip().strip('"') == "true" else ""
    return core_name


def link_session(rom: Path, game_id: str, scope: str = "--user") -> GbLinkSession:
    from steamzero.adapters.preservation import retroarch_save_root

    root = retroarch_save_root()
    if root is None:
        raise SteamZeroError("E-COMPONENT-DEGRADED", detail="Pasta de saves do RetroArch ausente.")
    return GbLinkSession(
        rom,
        tgbdual_core(),
        save_root=root,
        game_id=game_id,
        flatpak_scope=scope,
        solo_folder=solo_save_folder(),
    )
