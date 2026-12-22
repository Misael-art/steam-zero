# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Concrete RetroArch session peripherals behind the canonical control port."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import socket
import stat
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from steamzero.adapters.multidisc_materializer import list_external_archive_members
from steamzero.adapters.theme_catalog import list_bezel_resources, resolve_bezel_resource
from steamzero.core import fs, ids, paths
from steamzero.core.errors import SteamZeroError
from steamzero.domain.atari2600 import StellaPresentation
from steamzero.domain.game_boy import GameBoyDisplay
from steamzero.domain.game_gear import GameGearScreen
from steamzero.domain.gba_solar import GbaSolarSetting
from steamzero.domain.multidisc import inspect_archive
from steamzero.domain.nes_famicom import (
    MESEN_ARCHIVE_EXTENSIONS,
    MESEN_CARTRIDGE_EXTENSIONS,
    MesenHdPack,
    MesenPresentation,
    famicom_disk_control_model,
)

MAX_SLOT = 31
DEFAULT_COMMAND_PORT = 55355
STATE_COMMAND_SETTLE_SECONDS = 0.05
STATE_SLOT_SELECTION_SECONDS = 5.0
MAX_RUNTIME_LOG_BYTES = 64 * 1024
MAX_MESEN_HD_DEFINITION_BYTES = 16 * 1024 * 1024
SESSION_CONFIG_NAME = "session-peripherals.cfg"
UDP_COMMAND_LOG_NAME = "udp-commands.log"
STELLA_OPTIONS_NAME = "stella-session.opt"
MESEN_OPTIONS_NAME = "mesen-session.opt"
MGBA_OPTIONS_NAME = "mgba-session.opt"
GAME_GEAR_OPTIONS_NAME = "game-gear-session.opt"
BEZEL_CONFIG_NAME = "aura-bezel-overlay.cfg"
BEZEL_SOURCE_NAME = "aura-bezel.svg"
BEZEL_ASSET_NAME = "aura-bezel.png"
DISC_ID_MARKER = "# SteamZero-MultiDisc-Disc:"


@dataclass(frozen=True)
class _DiscReference:
    """Bounded M3U entry retaining the generated logical disc identity."""

    identity: str
    path: Path


class SessionPeripheralRecord(Protocol):
    state: str


class SessionPeripheralControl(Protocol):
    def list_save_states(self) -> Mapping[str, Any]: ...

    def save_state(self, slot: int) -> SessionPeripheralRecord: ...

    def load_state(self, slot: int) -> SessionPeripheralRecord: ...

    def state_path(self, slot: int) -> Path: ...

    def toggle_mute(self) -> SessionPeripheralRecord: ...

    def take_screenshot(self) -> SessionPeripheralRecord: ...

    def toggle_recording(self) -> SessionPeripheralRecord: ...

    def toggle_fast_forward(self) -> SessionPeripheralRecord: ...

    def step_rewind(self) -> SessionPeripheralRecord: ...

    def list_discs(self) -> Mapping[str, Any]: ...

    def swap_disc(self, disc_id: str) -> SessionPeripheralRecord: ...

    def list_peripherals(self) -> Mapping[str, Any]: ...


SendCommand = Callable[[str], None]


def allocate_retroarch_command_port() -> int:
    """Choose a currently available UDP port for one managed RetroArch session.

    RetroArch binds the port after launch. The reservation ends here, so a
    competing process can still claim it before the frontend starts.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as reservation:
        reservation.bind(("127.0.0.1", 0))
        return int(reservation.getsockname()[1])


def default_retroarch_runtime_log_root() -> Path:
    """Return the host-visible per-content log root used by RetroArch Flatpak."""

    return Path.home() / ".var/app/org.libretro.RetroArch/config/retroarch/playlists/logs"


_SESSION_ID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_SESSION_BEZEL_RESOURCE = re.compile(
    r"^asset://bezels/(?P<theme>[a-z0-9]+(?:[.-][a-z0-9]+)+)@"
    r"(?P<version>[0-9]+\.[0-9]+\.[0-9]+)-(?P<digest>[0-9a-f]{64})\.png$"
)
_SESSION_CONFIG_FILES = (
    SESSION_CONFIG_NAME,
    UDP_COMMAND_LOG_NAME,
    BEZEL_CONFIG_NAME,
    BEZEL_ASSET_NAME,
    STELLA_OPTIONS_NAME,
    MESEN_OPTIONS_NAME,
    MGBA_OPTIONS_NAME,
    GAME_GEAR_OPTIONS_NAME,
)


def require_famicom_disk_bios(system_directory: Path) -> None:
    """Validate the existing Mesen BIOS, bounded by the canonical FDS dump size."""
    path = system_directory / "disksys.rom"
    if not system_directory.is_absolute():
        raise SteamZeroError(
            "E-CONTENT-BIOS-MISSING",
            detail="Famicom Disk System: confirme o diretório de sistema no RetroArch.",
        )
    try:
        bios = path.resolve(strict=True)
        if not bios.is_file():
            raise OSError("BIOS não é um arquivo regular")
        data = fs.read_at(bios, 0, 8193)
    except FileNotFoundError as exc:
        raise SteamZeroError(
            "E-CONTENT-BIOS-MISSING",
            detail=(
                "Famicom Disk System: coloque o seu disksys.rom "
                "no diretório de sistema do RetroArch."
            ),
        ) from exc
    except (OSError, RuntimeError) as exc:
        raise SteamZeroError(
            "E-CONTENT-BIOS-MISSING", detail="Famicom Disk System: disksys.rom inacessível."
        ) from exc
    expected = "ca30b50f880eb660a320674ed365ef7a"
    if len(data) != 8192 or hashlib.md5(data, usedforsecurity=False).hexdigest() != expected:
        raise SteamZeroError(
            "E-CONTENT-BIOS-MISSING",
            detail="Famicom Disk System: disksys.rom não corresponde à BIOS esperada pelo Mesen.",
        )


def mesen_hd_pack_status(system_directory: Path, rom: Path) -> tuple[str, str]:
    """Inspect the local visual pack Mesen associates with the launch filename."""
    if not system_directory.is_absolute():
        return "unavailable", "Confirme o diretório de sistema do RetroArch."
    packs = system_directory / "HdPacks"
    folder = packs / rom.stem
    definition = folder / "hires.txt"
    try:
        if any(path.is_symlink() for path in (packs, folder, definition)):
            return "invalid", "O HD Pack contém um caminho vinculado."
        if not definition.is_file():
            return "missing", f"Coloque o pacote em HdPacks/{rom.stem}/ no sistema do RetroArch."
        raw = fs.read_at(definition, 0, MAX_MESEN_HD_DEFINITION_BYTES + 1)
        if not raw or len(raw) > MAX_MESEN_HD_DEFINITION_BYTES:
            return "invalid", "O arquivo hires.txt está vazio ou excede o limite de leitura."
        images: set[str] = set()
        visual_rules = False
        for line in raw.decode("utf-8").splitlines():
            rule = line.split("]", 1)[-1] if line.startswith("[") else line
            if rule.startswith(("<patch>", "<bgm>", "<sfx>")):
                return (
                    "unsupported",
                    "Este perfil aceita apenas pacotes gráficos sem patch ou áudio.",
                )
            if rule.startswith("<img>"):
                images.add(rule.removeprefix("<img>"))
            if rule.startswith("<background>"):
                images.add(rule.removeprefix("<background>").partition(",")[0])
            visual_rules |= rule.startswith(("<tile>", "<background>"))
        if not images or not visual_rules:
            return "invalid", "O hires.txt precisa declarar imagens e regras gráficas."
        for name in images:
            if Path(name).name != name or "\\" in name or Path(name).suffix.lower() != ".png":
                return "invalid", "O hires.txt deve referenciar arquivos PNG da pasta do pacote."
            image = folder / name
            if not image.is_file() or fs.read_at(image, 0, 8) != b"\x89PNG\r\n\x1a\n":
                return "invalid", "Uma imagem PNG declarada no hires.txt está ausente ou inválida."
    except (OSError, UnicodeError, ValueError):
        return "invalid", "O SteamZero não conseguiu ler os arquivos do HD Pack."
    if rom.suffix.casefold() in MESEN_ARCHIVE_EXTENSIONS:
        return _mesen_hd_archive_status(rom)
    return "ready", "Pacote gráfico localizado. Confira a revisão exigida pelo autor do pacote."


def _mesen_archive_media(rom: Path) -> tuple[str, str, list[tuple[str, int]]]:
    """List NES/FDS members without extracting the container."""

    if rom.is_symlink() or not rom.is_file():
        return "invalid", "O arquivo compactado está ausente ou aponta para um vínculo.", []
    try:
        if rom.suffix.casefold() == ".zip":
            inspection = inspect_archive(rom, allowed_formats=("nes", "unf", "unif", "fds"))
            if inspection.state != "ready":
                return "invalid", "O SteamZero não conseguiu validar o conteúdo do ZIP.", []
            members = [(member.member_path, member.size) for member in inspection.members]
        else:
            executable = shutil.which("7z") or shutil.which("7zz")
            if executable is None:
                return "unavailable", "O verificador 7z não está disponível no host.", []
            members = list(list_external_archive_members(rom, executable=executable, timeout=3))
    except (OSError, RuntimeError, SteamZeroError, ValueError, subprocess.SubprocessError):
        return (
            "invalid",
            "O SteamZero não conseguiu validar o conteúdo do arquivo compactado.",
            [],
        )
    supported_media = MESEN_CARTRIDGE_EXTENSIONS | {".fds"}
    media = [
        (Path(name).suffix.casefold(), size)
        for name, size in members
        if Path(name).suffix.casefold() in supported_media
    ]
    return "ready", "", media


def rom_is_famicom_disk(rom: Path) -> bool:
    """Tell a loose disk from a container that lists exactly one non-empty FDS."""

    if rom.suffix.casefold() == ".fds":
        return True
    if rom.suffix.casefold() not in MESEN_ARCHIVE_EXTENSIONS:
        return False
    status, _detail, media = _mesen_archive_media(rom)
    if status != "ready" or len(media) != 1:
        return False
    suffix, size = media[0]
    return suffix == ".fds" and size > 0


def famicom_disk_detail(path: Path) -> dict[str, Any] | None:
    """Publish the disk buttons for a loose FDS or a ZIP, never by scanning 7z."""

    suffix = path.suffix.casefold()
    if suffix not in {".fds", ".zip"} or not rom_is_famicom_disk(path):
        return None
    return famicom_disk_control_model()


def _mesen_hd_archive_status(rom: Path) -> tuple[str, str]:
    # RetroArch passes the container's basename to the Mesen core.
    status, detail, media = _mesen_archive_media(rom)
    if status != "ready":
        return status, detail
    if len(media) != 1 or media[0][0] not in MESEN_CARTRIDGE_EXTENSIONS:
        return "unsupported", "O HD Pack exige um único cartucho NES/Famicom dentro do arquivo."
    if media[0][1] == 0:
        return "invalid", "O cartucho dentro do arquivo compactado está vazio."
    return "ready", "Pacote localizado pelo nome do ZIP ou 7z. Confira a revisão do cartucho."


def retroarch_recording_directory(
    flatpak_ref: str, *, system: bool, session_id: str
) -> Path | None:
    """Check the selected Flatpak build and prepare a private, durable output directory."""

    flatpak = shutil.which("flatpak")
    if flatpak is None or not _SESSION_ID.fullmatch(session_id):
        return None
    try:
        features = subprocess.run(  # noqa: S603
            [flatpak, "run", "--system" if system else "--user", flatpak_ref, "--features"],
            capture_output=True,
            timeout=5,
            check=True,
        ).stdout
        if not re.search(rb"^\s*FFmpeg[^\r\n]*:\s*yes\s*$", features, re.MULTILINE):
            return None
        root = paths.data_home()
        fs.ensure_dir(root, mode=0o700)
        recordings = fs.ensure_private_child(root, "recordings")
        output = fs.ensure_private_child(recordings, session_id)
    except (OSError, subprocess.SubprocessError):
        return None
    return output if not any(character in str(output) for character in '"\r\n') else None


def prepare_retroarch_session_config(
    bezel_resource: str = "aura-default",
    *,
    session_id: str | None = None,
    resolved_bezel: Mapping[str, Any] | None = None,
    recording_directory: Path | None = None,
    command_port: int = DEFAULT_COMMAND_PORT,
    presentation: StellaPresentation
    | MesenPresentation
    | GameGearScreen
    | GameBoyDisplay
    | GbaSolarSetting = StellaPresentation.INHERIT,
    mesen_hd_pack: MesenHdPack = MesenHdPack.INHERIT,
) -> Path:
    """Create a per-session RetroArch config with the selected validated PNG."""

    if type(command_port) is not int or not 1024 <= command_port <= 65535:
        raise ValueError("porta RetroArch inválida")
    session_id = session_id or ids.new_ulid()
    if not _SESSION_ID.fullmatch(session_id):
        raise ValueError("identificador de sessão inválido para a configuração RetroArch")
    state_root = paths.saves_dir() / "states"
    # RetroArch falls back to its sandbox default when the override points to
    # a directory that does not exist. Create the managed root before spawn so
    # the session adapter and the emulator observe the same state files.
    fs.ensure_dir(state_root, mode=0o700)
    config_root = paths.config_home() / "retroarch"
    fs.ensure_dir(config_root, mode=0o700)
    sessions_root = fs.ensure_private_child(config_root, "sessions", mode=0o700)
    session_root = fs.ensure_private_child(sessions_root, session_id, mode=0o700)
    config_path = session_root / SESSION_CONFIG_NAME
    asset_root = Path(__file__).resolve().parents[1] / "ui" / "assets"
    bezel_source = asset_root / BEZEL_SOURCE_NAME
    bezel_asset_source = asset_root / BEZEL_ASSET_NAME
    if bezel_source.is_symlink() or not bezel_source.is_file():
        raise SteamZeroError(
            "E-COMPONENT-DEGRADED", detail=f"fonte de bezel AURA ausente: {BEZEL_SOURCE_NAME}"
        )
    if bezel_asset_source.is_symlink() or not bezel_asset_source.is_file():
        raise SteamZeroError(
            "E-COMPONENT-DEGRADED", detail=f"derivado de bezel AURA ausente: {BEZEL_ASSET_NAME}"
        )
    if resolved_bezel is None:
        resolved = resolve_bezel_resource(bezel_resource)
    else:
        resolved = dict(resolved_bezel)
        if resolved.get("resourceId") != bezel_resource:
            raise SteamZeroError(
                "E-THEME-UNSAFE", detail="bezel resolvido não corresponde à seleção"
            )
    image = resolved.get("_sourceBytes")
    if not isinstance(image, bytes):
        raise SteamZeroError("E-THEME-UNSAFE", detail="asset validado do bezel está ausente")
    if resolved.get("available") is not True or resolved.get("compatible") is not True:
        raise SteamZeroError(
            "E-THEME-INCOMPATIBLE", detail="bezel indisponível para RetroArch Flatpak"
        )
    try:
        from steamzero.domain.asset_recipes import validate_retroarch_bezel_source

        validate_retroarch_bezel_source(image)
    except ValueError as exc:
        raise SteamZeroError("E-THEME-UNSAFE", detail=str(exc)) from exc
    if bezel_resource == "aura-default":
        if resolved.get("origin") != "aura":
            raise SteamZeroError("E-THEME-UNSAFE", detail="identidade do bezel AURA inválida")
    elif bezel_resource.startswith("asset://bezel-scenes/"):
        from steamzero.adapters.authored_bezel import AUTHORED_BEZEL_URI

        authored = AUTHORED_BEZEL_URI.fullmatch(bezel_resource)
        if (
            authored is None
            or resolved.get("origin") != "authored-scene"
            or resolved.get("revision") != authored["revision"]
            or resolved.get("sourceDigest") != hashlib.sha256(image).hexdigest()
        ):
            raise SteamZeroError("E-THEME-UNSAFE", detail="revisão do bezel do Studio não confere")
    else:
        match = _SESSION_BEZEL_RESOURCE.fullmatch(bezel_resource)
        if match is None:
            raise SteamZeroError("E-THEME-UNSAFE", detail="URI lógico de bezel inválido")
        if hashlib.sha256(image).hexdigest() != match.group("digest"):
            raise SteamZeroError("E-THEME-UNSAFE", detail="digest do asset de bezel não confere")
        if (
            resolved.get("origin") != "custom-theme"
            or resolved.get("themeId") != match.group("theme")
            or resolved.get("version") != match.group("version")
        ):
            raise SteamZeroError("E-THEME-UNSAFE", detail="namespace/versão do bezel não conferem")
    bezel_asset = session_root / BEZEL_ASSET_NAME
    fs.write_atomic(bezel_asset, image)
    bezel_config = session_root / BEZEL_CONFIG_NAME
    core_options_path = (
        session_root
        / {
            StellaPresentation: STELLA_OPTIONS_NAME,
            MesenPresentation: MESEN_OPTIONS_NAME,
            GbaSolarSetting: MGBA_OPTIONS_NAME,
            GameGearScreen: GAME_GEAR_OPTIONS_NAME,
            GameBoyDisplay: MGBA_OPTIONS_NAME,
        }[type(presentation)]
    )
    config_values = (
        str(bezel_asset),
        str(bezel_config),
        str(state_root),
        str(recording_directory or ""),
        str(core_options_path),
    )
    if any(any(character in value for character in '"\r\n') for value in config_values):
        raise SteamZeroError(
            "E-COMPONENT-DEGRADED", detail="caminho incompatível com a configuração do RetroArch"
        )
    core_options = presentation.core_options()
    if mesen_hd_pack is not MesenHdPack.INHERIT:
        if not isinstance(presentation, MesenPresentation):
            raise ValueError("O HD Pack requer uma sessão Mesen.")
        core_options += mesen_hd_pack.core_options()
    if core_options:
        fs.write_atomic_text(
            core_options_path,
            "\n".join(("# SteamZero-Session-Managed: true", *core_options, "")),
        )
    fs.write_atomic_text(
        bezel_config,
        "\n".join(
            (
                "# SteamZero-Session-Managed: true",
                'overlays = "1"',
                f'overlay0_overlay = "{bezel_asset}"',
                'overlay0_full_screen = "true"',
                'overlay0_normalized = "true"',
                'overlay0_descs = "0"',
                'overlay0_rect = "0.0,0.0,1.0,1.0"',
                'overlay0_alpha = "1.0"',
                "",
            )
        ),
    )
    fs.write_atomic_text(
        config_path,
        "\n".join(
            (
                "# SteamZero-Session-Managed: true",
                'network_cmd_enable = "true"',
                'pause_nonactive = "false"',
                f'network_cmd_port = "{command_port}"',
                f'savestate_directory = "{state_root}"',
                'savestate_thumbnail_enable = "true"',
                'state_slot = "0"',
                'savestate_auto_index = "false"',
                f'input_overlay = "{bezel_config}"',
                'input_overlay_enable = "true"',
                *(
                    (
                        f'core_options_path = "{core_options_path}"',
                        'global_core_options = "true"',
                        'game_specific_options = "false"',
                    )
                    if core_options
                    else ()
                ),
                *(
                    (
                        'record_driver = "ffmpeg"',
                        f'recording_output_directory = "{recording_directory}"',
                    )
                    if recording_directory is not None
                    else ()
                ),
                'config_save_on_exit = "false"',
                "",
            )
        ),
    )
    return config_path


def cleanup_retroarch_session_artifacts(
    session_id: str, *, config_home: Path | None = None
) -> bool:
    """Remove only the known SteamZero files for this observed session."""
    if not _SESSION_ID.fullmatch(session_id):
        return False
    base = config_home or paths.config_home()
    retroarch_root = base / "retroarch"
    sessions_root = retroarch_root / "sessions"
    session_root = sessions_root / session_id
    if (
        session_root.is_symlink()
        or not session_root.is_dir()
        or sessions_root.is_symlink()
        or retroarch_root.is_symlink()
    ):
        return False
    try:
        session_root.resolve(strict=True).relative_to(sessions_root.resolve(strict=True))
    except (OSError, ValueError):
        return False
    for filename in _SESSION_CONFIG_FILES:
        path = session_root / filename
        if path.is_symlink():
            return False
        if path.exists():
            if not path.is_file():
                return False
            fs.remove_file(path)
    return not any(session_root.iterdir())


def retroarch_session_udp_log(session_id: str, *, config_home: Path | None = None) -> Path | None:
    """Return the managed UDP transcript for an existing session directory."""

    if not _SESSION_ID.fullmatch(session_id):
        return None
    root = (config_home or paths.config_home()) / "retroarch" / "sessions" / session_id
    if root.is_symlink() or not root.is_dir():
        return None
    return root / UDP_COMMAND_LOG_NAME


def _send_udp(command: str, *, host: str, port: int, timeout: float) -> None:
    payload = command.encode("utf-8")
    if len(payload) > 512:
        raise ValueError("comando RetroArch excede o limite")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        connection.settimeout(timeout)
        connection.sendto(payload, (host, port))


class RetroArchSessionPeripheral:
    """Use only RetroArch's documented UDP commands and its state files.

    Managed launches start at the slot configured by SteamZero. Other callers
    can recover the persisted per-content slot. The adapter moves the save
    cursor with ``STATE_SLOT_PLUS``/``STATE_SLOT_MINUS`` before saving.
    Loading targets a bounded slot with ``LOAD_STATE_SLOT``.
    """

    def __init__(
        self,
        content_path: Path,
        state_root: Path,
        *,
        command_port: int = DEFAULT_COMMAND_PORT,
        send_command: SendCommand | None = None,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        runtime_log_root: Path | None = None,
        managed_slots: bool = False,
        bezel_resource: Mapping[str, Any] | None = None,
        bezel_catalog: Sequence[Mapping[str, Any]] | None = None,
        recording_directory: Path | None = None,
        command_log: Path | None = None,
    ) -> None:
        self._content_path = Path(content_path)
        self._state_root = Path(state_root)
        if not 1 <= command_port <= 65535:
            raise ValueError("porta RetroArch inválida")
        self._command_port = command_port
        self._send = send_command or (
            lambda command: _send_udp(command, host="127.0.0.1", port=command_port, timeout=1.0)
        )
        self._sleep = sleep
        self._now = now
        self._active_disc = 0
        self._state_subdir: str | None = None
        self._slot_sync = managed_slots and send_command is None
        self._state_slot: int | None = 0
        if not managed_slots:
            self._state_slot = self._read_runtime_state_slot(
                runtime_log_root or default_retroarch_runtime_log_root()
            )
        self._discs = self._read_m3u()
        self._bezel_resource = dict(bezel_resource or {})
        self._bezel_catalog = list(bezel_catalog or ())
        self._recording_directory = recording_directory
        self._command_log = None if command_log is None else Path(command_log)

    def list_save_states(self) -> Mapping[str, Any]:
        entries: list[dict[str, Any]] = []
        free_slots = []
        directory = self._state_directory()
        for slot in range(MAX_SLOT + 1):
            path = directory / self._state_filename(slot)
            backup_revision = self._backup_revision(slot)
            try:
                info = path.lstat()
            except FileNotFoundError:
                if backup_revision is None:
                    free_slots.append(slot)
                else:
                    orphan = self._backup_only_entry(slot, backup_revision)
                    if orphan is not None:
                        entries.append(orphan)
                continue
            except OSError:
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
                if backup_revision is not None:
                    orphan = self._backup_only_entry(slot, backup_revision)
                    if orphan is not None:
                        entries.append(orphan)
                continue
            revision = hashlib.sha256(
                f"{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}".encode()
            ).hexdigest()
            entries.append(
                {
                    "slot": slot,
                    "timestamp": datetime.fromtimestamp(info.st_mtime, UTC).isoformat(),
                    "stateRevision": revision,
                    "playtimeSeconds": 0,
                    "thumbnailUrl": "",
                    # A extensão identifica o formato do arquivo. O núcleo que
                    # o criou ainda não foi registrado para esta revisão.
                    "compatibility": "unknown",
                    "available": True,
                    "backupAvailable": backup_revision is not None,
                    **({"backupRevision": backup_revision} if backup_revision else {}),
                }
            )
        return {
            "state": "ready" if entries else "empty",
            "entries": entries,
            # Deleted or externally created slots can leave holes. Only files
            # proven absent are eligible, including when the last slot exists.
            "nextSlot": next(iter(free_slots), None),
            "reason": "" if entries else "Nenhum save-state foi criado para esta sessão.",
        }

    def _backup_only_entry(self, slot: int, revision: str) -> dict[str, Any] | None:
        """Expose a preserved backup when the original slot is missing or invalid."""
        try:
            signature = self._slot_signature(self._backup_path(slot))
        except (OSError, RuntimeError):
            return None
        if (
            not signature
            or not signature[2]
            or hashlib.sha256(repr(signature).encode()).hexdigest() != revision
        ):
            return None
        return {
            "slot": slot,
            "timestamp": datetime.fromtimestamp(signature[3] / 1_000_000_000, UTC).isoformat(),
            "stateRevision": hashlib.sha256(f"backup:{revision}".encode()).hexdigest(),
            "playtimeSeconds": 0,
            "compatibility": "unknown",
            "available": False,
            "reason": "O checkpoint original está ausente ou inválido. "
            "O backup pode ser recuperado.",
            "backupAvailable": True,
            "backupRevision": revision,
        }

    def save_state(self, slot: int) -> SessionPeripheralRecord:
        self._require_slot(slot)
        current = self.state_path(slot)
        fs.ensure_dir(self._state_root, mode=0o700)
        before = self._slot_signature(current)
        backup = self._backup_path(slot)
        if before and before[2]:
            fs.ensure_private_child(self._state_root, ".backups")
            self._slot_signature(backup)
        self._select_state_slot(slot)
        try:
            if self.state_path(slot) != current or self._slot_signature(current) != before:
                raise RuntimeError("O slot mudou durante a seleção e foi preservado.")
            if before and before[2]:
                fs.ensure_private_child(self._state_root, ".backups")
                self._slot_signature(backup)
                fs.copy_file_atomic(current, backup)
                if self.state_path(slot) != current or self._slot_signature(current) != before:
                    raise RuntimeError("O slot mudou durante o backup e foi preservado.")
            self._send_command("SAVE_STATE")
            self._wait_for_state(slot, before)
        except (RuntimeError, OSError):
            if self._slot_sync:
                self._state_slot = None
            raise
        return self._record()

    def load_state(self, slot: int) -> SessionPeripheralRecord:
        self._require_slot(slot)
        path = self.state_path(slot)
        if path.is_symlink() or not path.is_file():
            raise RuntimeError("o slot de save-state ainda não existe")
        if path.stat().st_size == 0:
            raise RuntimeError("o slot de save-state está vazio")
        # This command targets a slot without changing RetroArch's save cursor.
        self._send_command(f"LOAD_STATE_SLOT {slot}")
        return self._record()

    def wait_for_content(self, timeout: float = 15.0) -> None:
        """Wait for this session's content to be initialized on its command port."""
        deadline = time.monotonic() + timeout
        expected = {self._content_path.name, self._content_path.stem}
        while time.monotonic() < deadline:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
                    connection.settimeout(min(0.4, max(0.01, deadline - time.monotonic())))
                    connection.connect(("127.0.0.1", self._command_port))
                    connection.sendall(b"GET_STATUS")
                    reply = connection.recv(4096).decode("utf-8", errors="strict").strip()
                parts = reply.rsplit(",", 2)
                if (
                    len(parts) == 3
                    and parts[0].startswith("GET_STATUS PLAYING ")
                    and parts[1] in expected
                    and parts[2].startswith("crc32=")
                ):
                    return
            except (OSError, UnicodeError):
                pass
            self._sleep(min(0.1, max(0.0, deadline - time.monotonic())))
        raise RuntimeError("O RetroArch não confirmou o conteúdo esperado para esta sessão.")

    # D-28: comandos transitórios publicados pelo OSD. Os tokens são os nomes
    # exatos da tabela de comandos UDP do RetroArch (command.h, série 1.22 —
    # a versão do Flatpak instalado), cada um com comportamento documentado e
    # alcance discreto, sem valor arbitrário inventado pelo adapter:
    #   MUTE           → "Mute or unmute audio." (alternância)
    #   SCREENSHOT     → "Take a screenshot." (efeito único)
    #   FAST_FORWARD   → "Toggle fast-forward." (alternância)
    #   REWIND         → "Rewind while held (one frame when sent as a
    #                    command)": um envio por toque, um passo de quadro.
    # Volume fica fora: `SET_VOLUME` pede grandeza e `VOLUME_UP/DOWN` exigem
    # dois botões ou estado de leitura — nenhum é o botão único que a UI tem.
    def toggle_mute(self) -> SessionPeripheralRecord:
        self._send_command("MUTE")
        return self._record()

    def take_screenshot(self) -> SessionPeripheralRecord:
        self._send_command("SCREENSHOT")
        return self._record()

    def toggle_recording(self) -> SessionPeripheralRecord:
        if self._recording_directory is None:
            raise RuntimeError("Esta sessão do RetroArch não oferece gravação de vídeo.")
        self._send_command("RECORDING_TOGGLE")
        return self._record()

    def toggle_fast_forward(self) -> SessionPeripheralRecord:
        self._send_command("FAST_FORWARD")
        return self._record()

    def step_rewind(self) -> SessionPeripheralRecord:
        self._send_command("REWIND")
        return self._record()

    def list_discs(self) -> Mapping[str, Any]:
        if len(self._discs) < 2:
            return {
                "state": "unavailable",
                "discs": [],
                "reason": "O jogo não declara um conjunto multi-disc.",
            }
        return {
            "state": "ready",
            "activeDisc": self._active_disc,
            "discs": [
                {
                    "id": disc.identity,
                    "label": disc.path.name,
                    "index": index,
                    "available": True,
                    "compatible": True,
                    "inserted": index == self._active_disc,
                }
                for index, disc in enumerate(self._discs)
            ],
        }

    def list_peripherals(self) -> Mapping[str, Any]:
        """Publish the complete, package-safe peripheral read model.

        The bezel is installed as part of the same managed RetroArch config
        that owns this adapter.  Only its logical asset URL crosses the
        session boundary; the private host path remains adapter-owned.
        """

        discs = self.list_discs()
        selected_id = str(self._bezel_resource.get("resourceId") or "aura-default")
        raw_catalog = self._bezel_catalog or list_bezel_resources()
        selected = next(
            (raw for raw in raw_catalog if (raw.get("resourceId") or raw.get("id")) == selected_id),
            None,
        )
        ordered_catalog = raw_catalog[:8]
        if selected is not None:
            others = [raw for raw in raw_catalog if raw is not selected]
            ordered_catalog = [selected, *others[:7]]
        elif self._bezel_resource and selected_id != "aura-default":
            # A valid theme can fall beyond the bounded catalog window. Keep
            # the already validated current selection visible without exposing
            # its private source bytes.
            ordered_catalog = [
                {
                    key: value
                    for key, value in self._bezel_resource.items()
                    if not str(key).startswith("_")
                },
                *ordered_catalog[:7],
            ]
        bezels: list[dict[str, Any]] = []
        for raw in ordered_catalog:
            identifier = raw.get("resourceId") or raw.get("id")
            if not isinstance(identifier, str) or not identifier:
                continue
            item = dict(raw)
            item["id"] = identifier
            item["assetUrl"] = raw.get("assetUrl", "")
            item["selected"] = identifier == selected_id
            if identifier == selected_id:
                # RetroArch's UDP GET_CONFIG_PARAM currently exposes only a
                # fixed set of values and does not return input_overlay. The
                # adapter can prove that it passed this session config at
                # launch, but not that the runtime loaded or drew the image.
                item["applied"] = False
                item["executionState"] = "launch-configured-unconfirmed"
                item["applyMode"] = "next-launch"
                item["reason"] = (
                    "Configuração da sessão enviada no launch; o runtime e os pixels "
                    "do overlay ainda não foram confirmados."
                )
            else:
                item["applied"] = False
                item["executionState"] = "available"
            bezels.append(item)
        return {
            "state": "ready",
            "activeDisc": discs.get("activeDisc"),
            "recordingAvailable": self._recording_directory is not None,
            "discs": discs.get("discs", []),
            "selectedBezel": selected_id,
            "appliedBezel": None,
            "bezelExecutionState": "launch-configured-unconfirmed",
            "bezelApplyMode": "next-launch",
            "bezels": bezels,
            "fade": {"phase": "idle", "progress": 0.0, "durationMs": 180},
        }

    def swap_disc(self, disc_id: str) -> SessionPeripheralRecord:
        if len(self._discs) < 2:
            raise RuntimeError("o jogo não oferece troca de disco")
        if not isinstance(disc_id, str) or not disc_id:
            raise ValueError("identificador de disco inválido")
        target = next(
            (index for index, disc in enumerate(self._discs) if disc.identity == disc_id),
            None,
        )
        # User-authored M3Us have no managed identity marker.  Keep their
        # legacy positional ids bounded, while generated descriptors use the
        # stable set/disc identity above.
        if target is None and disc_id.startswith("disc-"):
            try:
                target = int(disc_id[5:])
            except ValueError as exc:
                raise ValueError("identificador de disco inválido") from exc
        if target is None or not 0 <= target < len(self._discs):
            raise ValueError("disco fora do conjunto declarado")
        if target == self._active_disc:
            return self._record()
        self._send_command("DISK_EJECT_TOGGLE")
        step = "DISK_NEXT" if target > self._active_disc else "DISK_PREV"
        for _ in range(abs(target - self._active_disc)):
            self._send_command(step)
        self._send_command("DISK_EJECT_TOGGLE")
        self._active_disc = target
        return self._record()

    def state_path(self, slot: int) -> Path:
        """Destino canônico do slot: a única autoridade de nomenclatura do save-state.

        Promovido de `_state_path` para o protocolo `SessionPeripheralControl`: quem
        recusa um pedido já despachado precisa nomear o arquivo que pode ter ficado
        no disco (D-26), e um segundo construtor de nome seria um segundo dono.
        """
        return self._state_directory() / self._state_filename(slot)

    def _state_filename(self, slot: int) -> str:
        stem = self._content_path.name.rsplit(".", 1)[0]
        return f"{stem}.state" if slot == 0 else f"{stem}.state{slot}"

    def _state_directory(self) -> Path:
        if self._state_root.is_symlink():
            raise RuntimeError("O diretório de save-states aponta para um link.")
        subdir = self._state_subdir
        if subdir is None:
            subdir = self._discover_state_subdir()
        directory = self._state_root / subdir if subdir else self._state_root
        if directory.is_symlink():
            raise RuntimeError("O diretório de save-states do núcleo aponta para um link.")
        return directory

    @staticmethod
    def _slot_signature(path: Path) -> tuple[int, int, int, int, int] | None:
        try:
            info = path.lstat()
        except FileNotFoundError:
            return None
        if stat.S_ISLNK(info.st_mode):
            raise RuntimeError("o slot aponta para um link e foi preservado")
        if not stat.S_ISREG(info.st_mode):
            raise RuntimeError("O slot não é um arquivo regular.")
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    def _backup_revision(self, slot: int) -> str | None:
        path = self._backup_path(slot)
        if path.parent.is_symlink():
            return None
        try:
            signature = self._slot_signature(path)
        except (OSError, RuntimeError):
            return None
        if not signature or not signature[2]:
            return None
        return hashlib.sha256(repr(signature).encode()).hexdigest()

    def recover_backup(self, slot: int, revision: str) -> int:
        """Copy a verified backup into a free slot without replacing any save."""
        self._require_slot(slot)
        if self._backup_revision(slot) != revision:
            raise RuntimeError("O backup mudou. Atualize a galeria.")
        target_slot = self.list_save_states().get("nextSlot")
        if type(target_slot) is not int:
            raise RuntimeError("Não há slot livre para recuperar o backup.")
        source = self._backup_path(slot)
        target = self.state_path(target_slot)
        signature = self._slot_signature(source)
        if not signature or not signature[2] or source.parent.is_symlink():
            raise RuntimeError("O backup não está disponível.")
        if hashlib.sha256(repr(signature).encode()).hexdigest() != revision:
            raise RuntimeError("O backup mudou durante a recuperação.")
        fs.copy_file_new(source, target, expected=signature)
        return target_slot

    def _backup_path(self, slot: int) -> Path:
        stem = self._content_path.name.rsplit(".", 1)[0]
        return self._state_root / ".backups" / f"{stem}.slot{slot}.state"

    def _wait_for_state(self, slot: int, previous: tuple[int, int, int, int, int] | None) -> None:
        observed: tuple[int, int, int, int, int] | None = None
        for _ in range(10):
            path = self.state_path(slot)
            signature = self._slot_signature(path)
            if signature is None or not signature[2] or signature == previous:
                observed = None
            else:
                if signature == observed:
                    return
                observed = signature
            self._sleep(STATE_COMMAND_SETTLE_SECONDS if observed else 0.1)
        raise RuntimeError("RetroArch não publicou uma nova gravação no diretório gerenciado")

    def _read_m3u(self) -> tuple[_DiscReference, ...]:
        if self._content_path.suffix.casefold() != ".m3u":
            return ()
        try:
            if self._content_path.is_symlink() or not self._content_path.is_file():
                return ()
            lines = self._content_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return ()
        discs: list[_DiscReference] = []
        pending_identity: str | None = None
        for line in lines:
            value = line.strip()
            if not value:
                continue
            if value.startswith(DISC_ID_MARKER):
                identity = value[len(DISC_ID_MARKER) :].strip()
                if 1 <= len(identity) <= 256 and "\n" not in identity and "\r" not in identity:
                    pending_identity = identity
                continue
            if value.startswith("#"):
                continue
            raw_candidate = self._content_path.parent / value
            if raw_candidate.is_symlink() or not raw_candidate.is_file():
                pending_identity = None
                continue
            candidate = raw_candidate.resolve()
            if candidate.is_file():
                identity = pending_identity or f"disc-{len(discs)}"
                discs.append(_DiscReference(identity, candidate))
            pending_identity = None
        return tuple(discs[:16])

    def _read_runtime_state_slot(self, root: Path) -> int:
        """Read RetroArch's last per-content slot without modifying its state.

        RetroArch persists the current slot in a ``.lrtl`` file below the core
        name. The network interface only exposes relative slot movement, so
        starting from that persisted value is required when a prior session
        left the cursor on a non-zero slot. Missing, foreign, malformed, or
        out-of-range logs are deliberately treated as a fresh slot 0.
        """

        filename = f"{self._content_path.name.rsplit('.', 1)[0]}.lrtl"
        candidates: list[Path] = []
        try:
            direct = root / filename
            if direct.is_file() and not direct.is_symlink():
                candidates.append(direct)
            for entry in sorted(root.iterdir()):
                if entry.is_symlink() or not entry.is_dir():
                    continue
                candidate = entry / filename
                if candidate.is_file() and not candidate.is_symlink():
                    candidates.append(candidate)
        except OSError:
            return 0
        for candidate in candidates:
            try:
                if candidate.stat().st_size > MAX_RUNTIME_LOG_BYTES:
                    continue
                payload = json.loads(candidate.read_text(encoding="utf-8"))
                if not isinstance(payload, Mapping):
                    continue
                value = payload.get("state_slot")
                if isinstance(value, bool) or not isinstance(value, (str, int)):
                    continue
                slot = int(value)
            except (OSError, TypeError, ValueError, json.JSONDecodeError):
                continue
            if -1 <= slot <= 999:
                self._state_subdir = "" if candidate.parent == root else candidate.parent.name
                # RetroArch's -1 means its automatic slot. The next PLUS
                # command selects slot 0, so retain it until selection.
                return slot
        return 0

    def _discover_state_subdir(self) -> str | None:
        """Find an existing per-core directory without traversing user data."""

        if not self._state_root.exists():
            return None
        names = {self._state_filename(slot) for slot in range(MAX_SLOT + 1)}
        found: str | None = None
        directories = [self._state_root]
        directories.extend(
            entry
            for entry in self._state_root.iterdir()
            if entry.name != ".backups" and not entry.is_symlink() and entry.is_dir()
        )
        for directory in directories:
            if not any(
                path.name in names and not path.is_symlink() and path.is_file()
                for path in directory.iterdir()
            ):
                continue
            if found is not None:
                raise RuntimeError(
                    "Há mais de um diretório de saves para este jogo. Confira o núcleo da sessão."
                )
            found = "" if directory == self._state_root else directory.name
        return found

    def _wait_for_command_poll(self, deadline: float) -> None:
        response_deadline = min(deadline, time.monotonic() + 1.25)
        while (remaining := response_deadline - time.monotonic()) > 0:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
                connection.settimeout(min(0.4, remaining))
                connection.connect(("127.0.0.1", self._command_port))
                try:
                    connection.sendall(b"VERSION")
                    reply = connection.recv(128)
                except (TimeoutError, ConnectionRefusedError):
                    self._sleep(min(STATE_COMMAND_SETTLE_SECONDS, remaining))
                    continue
            if re.fullmatch(rb"[0-9][0-9A-Za-z.+_-]*\s*", reply):
                return
            raise RuntimeError("O RetroArch devolveu uma resposta inválida ao selecionar o slot.")
        raise RuntimeError("O RetroArch ainda não respondeu ao canal de comandos.")

    def _select_state_slot(self, slot: int) -> None:
        current = self._state_slot
        if current is None:
            raise RuntimeError("Slot atual incerto. Reabra o jogo antes de gravar.")
        step = "STATE_SLOT_PLUS" if slot > current else "STATE_SLOT_MINUS"
        distance = abs(slot - current)
        if self._slot_sync:
            self._wait_for_command_poll(time.monotonic() + STATE_SLOT_SELECTION_SECONDS)
        for _ in range(distance):
            # RetroArch drains queued datagrams in one input poll. Make the
            # previous hotkey fall before sending another edge of the same key.
            # Each step gets its own window: one shared budget expires before
            # slots 7 and 8 when every poll waits on the command channel.
            self._state_slot = None
            self._send_command(step)
            if self._slot_sync:
                step_deadline = time.monotonic() + STATE_SLOT_SELECTION_SECONDS
                self._wait_for_command_poll(step_deadline)
                self._sleep(STATE_COMMAND_SETTLE_SECONDS)
                self._wait_for_command_poll(step_deadline)
        self._state_slot = slot

    def _send_command(self, command: str) -> None:
        """Serialize UDP commands so RetroArch cannot drop slot transitions."""

        self._record_command(command)
        self._send(command)
        self._sleep(STATE_COMMAND_SETTLE_SECONDS)

    def _record_command(self, command: str) -> None:
        path = self._command_log
        if path is None:
            return
        parent = path.parent
        try:
            if parent.is_symlink() or path.is_symlink() or not parent.is_dir():
                return
            payload = json.dumps(
                {"command": command, "cursor": self._state_slot},
                ensure_ascii=False,
                separators=(",", ":"),
            )
            with path.open("a", encoding="utf-8") as handle:
                handle.write(payload + "\n")
        except OSError:
            return

    @staticmethod
    def _require_slot(slot: int) -> None:
        if isinstance(slot, bool) or not isinstance(slot, int) or not 0 <= slot <= MAX_SLOT:
            raise ValueError(f"slot de save-state fora do limite 0..{MAX_SLOT}")

    def _record(self) -> SessionPeripheralRecord:
        class Record:
            state = "running"

        return Record()


__all__ = [
    "BEZEL_ASSET_NAME",
    "BEZEL_CONFIG_NAME",
    "DEFAULT_COMMAND_PORT",
    "SESSION_CONFIG_NAME",
    "RetroArchSessionPeripheral",
    "SessionPeripheralControl",
    "cleanup_retroarch_session_artifacts",
    "default_retroarch_runtime_log_root",
    "prepare_retroarch_session_config",
    "retroarch_session_udp_log",
]
