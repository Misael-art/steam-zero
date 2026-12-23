# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Private per-player directories and provider-owned Minecraft account state."""

from __future__ import annotations

import base64
import binascii
import configparser
import hashlib
import io
import ipaddress
import json
import os
import re
import stat
import tempfile
import tomllib
from contextlib import suppress
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import Any, Self
from urllib.parse import urlencode, urlsplit
from zipfile import BadZipFile, ZipFile

from PIL import Image

from steamzero.adapters.minecraft_input import PreparedInput
from steamzero.adapters.minecraft_input_mods import INPUT_MOD_IDS, managed_input_supported
from steamzero.adapters.minecraft_managed_java import (
    managed_java_pins,
    published_managed_java_paths,
)
from steamzero.adapters.minecraft_runtime import NATIVE_LAUNCHERS
from steamzero.core import fs, ids, paths
from steamzero.core.errors import SteamZeroError

_JAVA = "minecraft-java"
_BEDROCK = "minecraft-bedrock"
_PRISM_APP = "org.prismlauncher.PrismLauncher"
_BEDROCK_APP = "io.mrarm.mcpelauncher"
_BEDROCK_DATA = (".var", "app", _BEDROCK_APP, "data", "mcpelauncher")
_BEDROCK_LEVEL_ID = re.compile(r"[A-Za-z0-9_+=-]{1,128}")
_XUID = re.compile(r"[1-9][0-9]{0,19}")
_DEFAULT_JAVA_INSTANCE = "Minecraft Java"
_DEFAULT_JAVA_RELEASE = "26.3"
_DEFAULT_FABRIC_LOADER = "0.19.5"
_PLAYER_NAME = re.compile(r"[A-Za-z0-9_]{1,16}\Z")
_ACCOUNT_ID = re.compile(r"[a-f0-9]{32}\Z")
_MAX_PROVIDER_STATE = 512 * 1024
_MAX_SKIN_DATA = 65_536

# The pinned Qt launcher first probes IPC with a positional URI. Its cold
# fallback wrongly forwards that URI as an import file. Keep the provider
# launch and all of its arguments, translating only that one URI. Apply the
# SteamZero input mode after the Qt provider has merged its advanced settings.
_BEDROCK_URI_SHIM = """#!/bin/sh
case "${STEAMZERO_BEDROCK_INPUT_MODE-}" in
    0|1|2)
        unset MCPELAUNCHER_CLIENT_RAW_INPUT
        export MCPELAUNCHER_CLIENT_FORCED_INPUT_MODE="$STEAMZERO_BEDROCK_INPUT_MODE"
        ;;
    auto)
        unset MCPELAUNCHER_CLIENT_FORCED_INPUT_MODE MCPELAUNCHER_CLIENT_RAW_INPUT
        ;;
esac
if [ "${STEAMZERO_BEDROCK_BACKGROUND-}" = 1 ]; then
    export SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS=1
fi
unset STEAMZERO_BEDROCK_INPUT_MODE STEAMZERO_BEDROCK_BACKGROUND
uri=${STEAMZERO_BEDROCK_URI-}
case "$uri" in
    minecraft://*) ;;
    *) exec /app/bin/mcpelauncher-client "$@" ;;
esac
unset STEAMZERO_BEDROCK_URI
if [ "$#" -eq 1 ] && [ "$1" = "$uri" ]; then
    exit 1
fi
remaining=$#
while [ "$remaining" -gt 0 ]; do
    argument=$1
    shift
    remaining=$((remaining - 1))
    if [ "$argument" = --import-file-path ] && [ "$remaining" -gt 0 ] && [ "$1" = "$uri" ]; then
        shift
        remaining=$((remaining - 1))
        set -- "$@" --uri "$uri"
    else
        set -- "$@" "$argument"
    fi
done
exec /app/bin/mcpelauncher-client "$@"
"""


def _safe_segment(value: object) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value.encode("utf-8", errors="surrogatepass")) <= 255
        and value not in {".", ".."}
        and not any(char in "/\\" or not char.isprintable() for char in value)
    )


def _server_address(value: str) -> bool:
    if not value or len(value) > 260 or not re.fullmatch(r"[A-Za-z0-9.:[\]-]+", value):
        return False
    try:
        authority = urlsplit(f"//{value}")
        host, port = authority.hostname, authority.port
    except ValueError:
        return False
    if not host or (port is not None and not 1 <= port <= 65535):
        return False
    if value.startswith("["):
        try:
            ipaddress.IPv6Address(host)
        except ValueError:
            return False
        closing = value.index("]")
        return closing == len(value) - 1 or (port is not None and value[closing + 1] == ":")
    return (
        len(host) <= 253
        and all(
            re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
            for label in host.removesuffix(".").split(".")
        )
        and (":" not in value or port is not None)
    )


@dataclass(frozen=True)
class JavaDestination:
    instance: str
    kind: str = "instance"
    value: str = ""

    @classmethod
    def from_payload(cls, payload: object) -> Self:
        if isinstance(payload, dict) and set(payload) == {"instance", "kind", "value"}:
            instance, kind, value = payload["instance"], payload["kind"], payload["value"]
            if isinstance(instance, str) and _safe_segment(instance) and isinstance(value, str):
                if (kind == "instance" and value == "") or (
                    kind == "world" and _safe_segment(value)
                ):
                    return cls(instance, kind, value)
                if kind == "server" and _server_address(value):
                    return cls(instance, kind, value)
        raise SteamZeroError("E-API-SCHEMA", detail="Destino Minecraft Java inválido.")

    def public_view(self) -> dict[str, str]:
        return {"instance": self.instance, "kind": self.kind, "value": self.value}

    def flags(self, profile: MinecraftProfile) -> tuple[str, ...]:
        if profile.component_id != _JAVA or not profile.has_java_destination(self):
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="Destino indisponível neste perfil."
            )
        account, _ = profile.java_identity(require_playable=True)
        base = (f"--launch={self.instance}", f"--profile={account}")
        return (*base, f"--{self.kind}={self.value}") if self.value else base


@dataclass(frozen=True)
class BedrockServer:
    address: str

    @classmethod
    def parse(cls, value: object) -> Self:
        if not isinstance(value, str) or not _server_address(value):
            raise SteamZeroError(
                "E-API-SCHEMA", detail="Informe o endereço de um servidor Bedrock."
            )
        parts = urlsplit(f"//{value}")
        host = parts.hostname or ""
        address = f"[{host}]" if ":" in host else host
        return cls(f"{address}:{parts.port or 19132}")

    @property
    def uri(self) -> str:
        parts = urlsplit(f"//{self.address}")
        return "minecraft://connect?" + urlencode(
            {"serverUrl": parts.hostname or "", "serverPort": parts.port or 19132}
        )


@dataclass(frozen=True)
class BedrockWorld:
    level_id: str
    name: str
    saved_at: int

    @staticmethod
    def valid_id(value: object) -> bool:
        return isinstance(value, str) and _BEDROCK_LEVEL_ID.fullmatch(value) is not None

    def public_view(self) -> dict[str, str]:
        return {"id": self.level_id, "name": self.name}

    @property
    def uri(self) -> str:
        return "minecraft://?" + urlencode({"load": self.level_id})


@dataclass(frozen=True)
class BedrockIdentity:
    gamertag: str
    xuid: str | None = None

    @property
    def avatar_account_id(self) -> str | None:
        if self.xuid is None:
            return None
        return hashlib.sha256(f"steamzero:xbox-avatar:{self.xuid}".encode("ascii")).hexdigest()[:32]


@dataclass(frozen=True)
class BedrockInstallation:
    version: str
    code: int
    directory: Path


def valid_gamertag(value: object) -> bool:
    return (
        isinstance(value, str)
        and 1 <= len(value) <= 32
        and value == value.strip()
        and value.isprintable()
    )


def valid_xuid(value: str) -> bool:
    return _XUID.fullmatch(value) is not None and int(value) < 1 << 64


@dataclass(frozen=True)
class MinecraftProfile:
    id: str
    component_id: str
    directory: Path

    def public_view(self) -> dict[str, Any]:
        view, _ = self.public_view_with_java_account()
        return view

    def public_view_with_java_account(self) -> tuple[dict[str, Any], str | None]:
        """Read the display name and playable account from the same provider snapshot."""
        account, multiple = (
            _prism_account(self.directory) if self.component_id == _JAVA else ({}, False)
        )
        account_name, account_id = _prism_identity(_account_profile(account))
        state = (
            _prism_account_state(account, multiple, account_name)
            if self.component_id == _JAVA
            else "provider"
        )
        return {
            "id": self.id,
            "componentId": self.component_id,
            "playerName": account_name,
            "accountState": state,
        }, account_id if state == "remembered" else None

    def java_identity(self, *, require_playable: bool = False) -> tuple[str | None, str | None]:
        account, multiple = (
            _prism_account(self.directory) if self.component_id == _JAVA else ({}, False)
        )
        name, account_id = _prism_identity(_account_profile(account))
        state = _prism_account_state(account, multiple, name)
        if state == "remembered":
            return name, account_id
        if require_playable:
            detail = {
                "multiple-accounts": "Mantenha uma conta no Prism deste perfil.",
                "license-required": "Confira no Prism o acesso ao Minecraft Java deste perfil.",
            }.get(state, "Entre na conta deste perfil no Prism.")
            raise SteamZeroError("E-COMPONENT-DEGRADED", detail=detail)
        return None, None

    def bedrock_downloaded(self) -> bool:
        return self.bedrock_version() is not None

    def bedrock_version(self) -> str | None:
        installation = self.bedrock_installation()
        return installation.version if installation else None

    def bedrock_installation(self) -> BedrockInstallation | None:
        """Resolve the version launched by the provider's active profile."""
        if self.component_id != _BEDROCK:
            return None
        try:
            profile = self._bedrock_selected_profile()
            selection = profile.get("version", "googleplay")
            version_type, _, selected = selection.partition(" ")
            abi = profile.get("arch", "") if version_type in {"dir", "lock"} else ""
            versions = _owned_subdirectory(self.directory, (*_BEDROCK_DATA, "versions"))
            index = _provider_ini(versions / "versions.ini")
            candidates: list[tuple[int, str, str, str]] = []
            for group in index.sections():
                name = _qt_ini_group(group)
                if not _safe_segment(name) or (version_type == "dir" and name != selected):
                    continue
                release = index[group]
                for code, registered_abi in _bedrock_version_codes(release):
                    if version_type == "lock" and selected != code:
                        continue
                    if not abi or not registered_abi or abi == registered_abi:
                        candidates.append(
                            (
                                int(code),
                                name,
                                _qt_ini_scalar(release.get("versionName", name)),
                                abi or registered_abi,
                            )
                        )
            if candidates:
                preferred = self._bedrock_play_code() if version_type == "googleplay" else None
                chosen_code, directory, version, _ = max(
                    candidates, key=lambda candidate: (candidate[0] == preferred, candidate[:2])
                )
                if any(
                    entry[:2] == (chosen_code, directory)
                    and _bedrock_has_game_library(versions / directory, entry[3])
                    for entry in candidates
                ):
                    return BedrockInstallation(version, chosen_code, versions / directory)
        except (OSError, ValueError, configparser.Error):
            pass
        return None

    def _bedrock_play_code(self) -> int | None:
        try:
            settings = _owned_subdirectory(
                self.directory, (*_BEDROCK_DATA[:3], "config", "Minecraft Linux Launcher")
            )
            source = _provider_ini(settings / "Minecraft Linux Launcher UI.conf")
            code = source.get("googleversionchannel", "latest_version_code", fallback="")
            if re.fullmatch(r"[1-9][0-9]{0,9}", code):
                return int(code)
        except (OSError, ValueError, configparser.Error):
            pass
        return None

    def _bedrock_selected_profile(self) -> dict[str, str]:
        try:
            profiles = _owned_subdirectory(self.directory, (*_BEDROCK_DATA, "profiles"))
            settings = _provider_ini(profiles / "profiles.ini")
        except FileNotFoundError:
            return {}
        selected = _qt_ini_scalar(settings.get("General", "selected", fallback="")) or "Default"
        matches = [
            group
            for group in settings.sections()
            if group.casefold() != "general"
            and (name := _qt_ini_group(group)) != "Metadata"
            and name == selected
        ]
        if len(matches) > 1:
            raise ValueError("O perfil Bedrock selecionado é ambíguo.")
        section = matches[0] if matches else "Default"
        if not settings.has_section(section):
            return {}
        profile = settings[section]
        return {
            key: _qt_ini_scalar(profile[key])
            for key in ("version", "arch", "datadircustom", "datadir")
            if key in profile
        }

    def bedrock_worlds(self) -> list[BedrockWorld]:
        """List local worlds by most recent save without opening the world database."""
        worlds = self._bedrock_storage("minecraftWorlds")
        if worlds is None:
            return []
        try:
            candidates = [
                world
                for path in islice(worlds.iterdir(), 512)
                if (world := _bedrock_world(path)) is not None
            ]
        except OSError:
            return []
        return sorted(candidates, key=lambda world: (-world.saved_at, world.level_id))

    def bedrock_world(self, level_id: object) -> BedrockWorld | None:
        directory = self.bedrock_world_directory(level_id)
        return _bedrock_world(directory) if directory else None

    def bedrock_world_directory(self, level_id: object) -> Path | None:
        if not isinstance(level_id, str) or not _BEDROCK_LEVEL_ID.fullmatch(level_id):
            return None
        worlds = self._bedrock_storage("minecraftWorlds")
        if worlds is not None:
            directory = worlds / level_id
            try:
                _require_owned_directory(directory, private=False)
                return directory
            except OSError:
                pass
        return None

    def bedrock_identity(self) -> BedrockIdentity | None:
        """Read only public identity hints from the selected game's options."""
        storage = self._bedrock_storage("minecraftpe")
        if storage is None:
            return None
        raw = _read_provider_bytes(storage / "options.txt", private=False)
        if raw is None:
            return None
        fields = {}
        try:
            for line in raw.decode("utf-8-sig").splitlines():
                key, _, value = line.partition(":")
                if key in {"mp_username", "last_xuid"}:
                    if key in fields:
                        return None
                    fields[key] = value
        except UnicodeError:
            return None
        gamertag = fields.get("mp_username", "")
        xuid = fields.get("last_xuid", "")
        if valid_gamertag(gamertag) and valid_xuid(xuid):
            return BedrockIdentity(gamertag, xuid)
        return None

    def _bedrock_storage(self, folder: str) -> Path | None:
        if self.component_id != _BEDROCK:
            return None
        try:
            data = self._bedrock_data_parts()
            return _owned_subdirectory(self.directory, (*data, "games", "com.mojang", folder))
        except (OSError, ValueError, configparser.Error):
            return None

    def _bedrock_data_parts(self) -> tuple[str, ...]:
        profile = self._bedrock_selected_profile()
        if profile.get("datadircustom", "").casefold() not in {"true", "1"}:
            return _BEDROCK_DATA
        data = Path(profile.get("datadir", "")).relative_to(self.directory).parts
        if not all(_safe_segment(part) for part in data):
            raise ValueError("Diretório de dados Bedrock inválido.")
        return data

    def require_bedrock_data_directory(self) -> Path:
        try:
            data = self._bedrock_data_parts()
            with suppress(FileNotFoundError):
                _owned_subdirectory(self.directory, data)
        except (OSError, ValueError, configparser.Error) as exc:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail="Abra o perfil Bedrock e escolha uma pasta de dados dentro deste perfil.",
            ) from exc
        return self.directory.joinpath(*data)

    def java_avatar(self, account_id: str, player_name: str) -> str | None:
        """Re-encode only the face of the local PNG cached by Prism."""
        if self.component_id != _JAVA:
            return None
        account = _prism_profile(self.directory)
        if _prism_identity(account) != (player_name, account_id):
            return None
        skin = account.get("skin")
        encoded = skin.get("data") if isinstance(skin, dict) else None
        if not isinstance(encoded, str) or not 0 < len(encoded) <= _MAX_SKIN_DATA:
            return None
        try:
            raw = base64.b64decode(encoded, validate=True)
            with Image.open(io.BytesIO(raw), formats=("PNG",)) as source:
                if source.size not in {(64, 64), (64, 32)} or getattr(source, "is_animated", False):
                    return None
                texture = source.convert("RGBA")
            face = Image.alpha_composite(
                texture.crop((8, 8, 16, 16)), texture.crop((40, 8, 48, 16))
            )
            return _avatar_png(face)
        except (OSError, ValueError, binascii.Error, Image.DecompressionBombError):
            return None

    def bedrock_emblem(self) -> str:
        """Render a stable icon for this local profile without reading provider images."""
        pattern = hashlib.sha256(self.id.encode("ascii")).digest()
        ink = tuple(144 + value % 112 for value in pattern[:3])
        icon = Image.new("RGB", (8, 8), (29, 35, 46))
        for y in range(6):
            for x in range(3):
                if pattern[3 + y * 3 + x] & 1:
                    icon.putpixel((1 + x, 1 + y), ink)
                    icon.putpixel((6 - x, 1 + y), ink)
        return _avatar_png(icon)

    def has_java_destination(self, target: JavaDestination) -> bool:
        if not _safe_segment(target.instance):
            return False
        instances = self.directory / "launcher" / "instances"
        try:
            _require_owned_directory(instances.parent)
            _require_owned_directory(instances, private=False)
            instance = instances / target.instance
            _require_owned_directory(instance, private=False)
            if not stat.S_ISREG((instance / "instance.cfg").lstat().st_mode):
                return False
            if target.kind != "world":
                return True
            if not _safe_segment(target.value):
                return False
            saves = _prism_saves(instance)
            return saves is not None and _is_world(saves / target.value)
        except OSError:
            return False

    def java_world_directory(self, target: JavaDestination) -> Path | None:
        if self.component_id != _JAVA or target.kind != "world":
            return None
        if not self.has_java_destination(target):
            return None
        saves = _prism_saves(self.directory / "launcher" / "instances" / target.instance)
        return saves / target.value if saves is not None else None

    def java_world_saved_at(self, target: JavaDestination) -> int:
        world = self.java_world_directory(target)
        return _java_level_saved_at(world) if world is not None else 0

    def java_world_saved_since(self, instance: str, requested_at: int) -> JavaDestination | None:
        if self.component_id != _JAVA or not self.has_java_destination(JavaDestination(instance)):
            return None
        newest = None
        latest_save = requested_at
        directory = self.directory / "launcher" / "instances" / instance
        for world in _prism_worlds(directory):
            saved_at = _java_level_saved_at(world)
            if saved_at > latest_save:
                newest = JavaDestination(instance, "world", world.name)
                latest_save = saved_at
        return newest

    def java_destinations(self) -> list[JavaDestination]:
        if self.component_id != _JAVA:
            return []
        instances = self.directory / "launcher" / "instances"
        try:
            _require_owned_directory(instances.parent)
            _require_owned_directory(instances, private=False)
            directories = sorted(islice(instances.iterdir(), 256))
        except OSError:
            return []
        targets = []
        for instance in directories:
            base = JavaDestination(instance.name)
            if not self.has_java_destination(base):
                continue
            targets.append(base)
            targets.extend(
                JavaDestination(instance.name, "world", world.name)
                for world in _prism_worlds(instance)
            )
        return targets

    def java_input_mods(self, target: JavaDestination) -> frozenset[str]:
        if self.component_id != _JAVA or not self.has_java_destination(target):
            return frozenset()
        instance = self.directory / "launcher" / "instances" / target.instance
        try:
            mods = _prism_game_root(instance) / "mods"
            _require_owned_directory(mods, private=False)
            return frozenset(filter(None, map(_input_mod, islice(mods.glob("*.jar"), 256))))
        except OSError:
            return frozenset()

    def java_release(self, instance: str) -> str | None:
        if self.component_id != _JAVA or not self.has_java_destination(JavaDestination(instance)):
            return None
        return _prism_release(self.directory / "launcher" / "instances" / instance)

    def java_managed_input_release(self, target: JavaDestination) -> str | None:
        if not self.has_java_destination(target):
            return None
        instance = self.directory / "launcher" / "instances" / target.instance
        rows = _prism_components(instance)
        loader = next(
            (
                item.get("version")
                for item in rows
                if item.get("uid") == "net.fabricmc.fabric-loader"
            ),
            None,
        )
        release = _prism_release(instance)
        return release if managed_input_supported(release, loader) else None


def _input_mod(path: Path) -> str:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > 128 * 1024 * 1024:
                return ""
            with ZipFile(source) as jar:
                if "fabric.mod.json" in jar.namelist():
                    with jar.open("fabric.mod.json") as manifest:
                        identifier = json.loads(manifest.read(64 * 1024)).get("id")
                        return (
                            identifier
                            if isinstance(identifier, str) and identifier in INPUT_MOD_IDS
                            else ""
                        )
                for name in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml"):
                    if name in jar.namelist():
                        with jar.open(name) as manifest:
                            mods = tomllib.loads(manifest.read(64 * 1024).decode()).get("mods", [])
                        return next(
                            (
                                identifier
                                for mod in mods
                                if isinstance(mod, dict)
                                and isinstance(identifier := mod.get("modId"), str)
                                and identifier in INPUT_MOD_IDS
                            ),
                            "",
                        )
    except (
        OSError,
        BadZipFile,
        ValueError,
        TypeError,
        AttributeError,
        RecursionError,
        RuntimeError,
    ):
        return ""
    return ""


def _is_world(world: Path) -> bool:
    try:
        _require_owned_directory(world, private=False)
        return stat.S_ISREG((world / "level.dat").lstat().st_mode)
    except OSError:
        return False


def _java_level_saved_at(world: Path) -> int:
    try:
        level = (world / "level.dat").lstat()
        if (
            stat.S_ISREG(level.st_mode)
            and level.st_uid == os.getuid()
            and level.st_nlink == 1
            and level.st_size
        ):
            return level.st_mtime_ns
    except OSError:
        pass
    return 0


def _prism_components(instance: Path) -> list[dict[str, Any]]:
    pack = _read_provider_json(instance / "mmc-pack.json", private=False)
    components = pack.get("components") if isinstance(pack, dict) else None
    return (
        [item for item in components if isinstance(item, dict)]
        if isinstance(components, list)
        else []
    )


def _prism_release(instance: Path) -> str | None:
    version = next(
        (
            item.get("version")
            for item in _prism_components(instance)
            if item.get("uid") == "net.minecraft"
        ),
        None,
    )
    release = (
        re.fullmatch(r"([0-9]{1,2})\.([0-9]{1,3})(?:\.[0-9]{1,3})?", version)
        if isinstance(version, str)
        else None
    )
    if release and (int(release[1]) >= 26 or (release[1] == "1" and int(release[2]) >= 20)):
        return release[0]
    return None


def _prism_saves(instance: Path) -> Path | None:
    if not _prism_release(instance):
        return None
    try:
        saves = _prism_game_root(instance) / "saves"
        _require_owned_directory(saves, private=False)
        return saves
    except OSError:
        return None


def _prism_worlds(instance: Path) -> list[Path]:
    saves = _prism_saves(instance)
    if saves is None:
        return []
    try:
        worlds = sorted(islice(saves.iterdir(), 256))
    except OSError:
        return []
    return [world for world in worlds if _safe_segment(world.name) and _is_world(world)]


def _prism_game_root(instance: Path) -> Path:
    game = instance / "minecraft"
    try:
        game.lstat()
    except FileNotFoundError:
        game = instance / ".minecraft"
    _require_owned_directory(game, private=False)
    return game


def _avatar_png(image: Image.Image) -> str:
    result = io.BytesIO()
    image.save(result, format="PNG")
    return "data:image/png;base64," + base64.b64encode(result.getvalue()).decode("ascii")


def _prism_account_state(account: dict[str, Any], multiple: bool, name: str | None) -> str:
    if multiple:
        return "multiple-accounts"
    if _prism_needs_sign_in(account):
        return "sign-in"
    entitlement = account.get("entitlement")
    if (
        isinstance(entitlement, dict)
        and isinstance(entitlement.get("ownsMinecraft"), bool)
        and entitlement.get("canPlayMinecraft") is False
    ):
        return "license-required"
    return "remembered" if name else "sign-in"


def _prism_identity(profile: dict[str, Any]) -> tuple[str | None, str | None]:
    name, account_id = profile.get("name"), profile.get("id")
    if not isinstance(name, str) or not _PLAYER_NAME.fullmatch(name):
        return None, None
    return name, account_id if isinstance(account_id, str) and _ACCOUNT_ID.fullmatch(
        account_id
    ) else None


def _prism_account(directory: Path) -> tuple[dict[str, Any], bool]:
    prism = directory / "launcher"
    try:
        _require_owned_directory(prism)
    except OSError:
        return {}, False
    document = _read_provider_json(prism / "accounts.json", private=True)
    if not isinstance(document, dict) or document.get("formatVersion") != 3:
        return {}, False
    accounts = document.get("accounts")
    if not isinstance(accounts, list) or len(accounts) != 1:
        return {}, isinstance(accounts, list) and len(accounts) > 1
    account = accounts[0]
    if not isinstance(account, dict) or account.get("type") != "MSA":
        return {}, False
    return account, False


def _prism_profile(directory: Path) -> dict[str, Any]:
    account, _ = _prism_account(directory)
    return _account_profile(account)


def _account_profile(account: dict[str, Any]) -> dict[str, Any]:
    profile = account.get("profile")
    return profile if isinstance(profile, dict) else {}


def _prism_needs_sign_in(account: dict[str, Any]) -> bool:
    # The access token can expire while Prism still has a refresh credential.
    if "msa-client-id" not in account and "msa" not in account:
        return False
    metadata = account.get("msa")
    refresh = metadata.get("refresh_token") if isinstance(metadata, dict) else None
    return not isinstance(refresh, str) or not refresh.strip()


def _read_provider_json(path: Path, *, private: bool) -> object:
    contents = _read_provider_bytes(path, private=private)
    try:
        return json.loads(contents) if contents is not None else None
    except (ValueError, RecursionError):
        return None


def _read_provider_bytes(path: Path, *, private: bool) -> bytes | None:
    try:
        flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(path, flags)
        with os.fdopen(fd, "rb") as source:
            metadata = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_uid != os.getuid()
                or metadata.st_mode & (0o077 if private else 0o022)
                or metadata.st_nlink != 1
                or metadata.st_size > _MAX_PROVIDER_STATE
            ):
                return None
            contents = source.read(_MAX_PROVIDER_STATE + 1)
        if len(contents) > _MAX_PROVIDER_STATE:
            return None
        return contents
    except OSError:
        return None


def _bedrock_world(path: Path) -> BedrockWorld | None:
    if not _BEDROCK_LEVEL_ID.fullmatch(path.name):
        return None
    try:
        _require_owned_directory(path, private=False)
        level = (path / "level.dat").lstat()
        if (
            not stat.S_ISREG(level.st_mode)
            or level.st_uid != os.getuid()
            or level.st_nlink != 1
            or not level.st_size
        ):
            return None
    except OSError:
        return None
    return BedrockWorld(path.name, bedrock_world_name(path, path.name), level.st_mtime_ns)


def bedrock_world_name(path: Path, fallback: str) -> str:
    data = _read_provider_bytes(path / "levelname.txt", private=False)
    name = (data or b"").decode("utf-8-sig", errors="replace").strip()[:120]
    name = "".join(char for char in name if char.isprintable())
    return name or fallback


def _owned_subdirectory(root: Path, segments: tuple[str, ...]) -> Path:
    for segment in segments:
        root /= segment
        _require_owned_directory(root, private=False)
    return root


def _provider_ini(path: Path) -> configparser.ConfigParser:
    data = _read_provider_bytes(path, private=False)
    if data is None:
        path.lstat()
        raise ValueError("Arquivo de configuração Bedrock indisponível.")
    settings = configparser.ConfigParser(interpolation=None, strict=False)
    settings.read_string(data.decode("utf-8-sig"))
    return settings


def _qt_ini_group(group: str) -> str:
    if group.casefold() == "%general":
        return "General"
    # QSettings section escapes are UTF-16 code units, not URL-encoded UTF-8.
    units = re.sub(
        r"%U([0-9A-Fa-f]{4})|%([0-9A-Fa-f]{2})",
        lambda match: chr(int(match[1] or match[2], 16)),
        group.replace("\\", "/"),
    )
    return units.encode("utf-16-le", errors="surrogatepass").decode("utf-16-le")


def _qt_ini_scalar(value: str) -> str:
    quoted = value.startswith('"') and value.endswith('"') and len(value) >= 2
    body = value[1:-1] if quoted else value
    # The paths and names we consume are printable QStrings, not Qt variants or lists.
    pattern = r'(?:[^"\\]|\\["\\])*' if quoted else r'(?:[^"\\,;]|\\["\\])*'
    if not re.fullmatch(pattern, body) or (body and not body.isprintable()):
        raise ValueError("Valor de configuração Bedrock inválido.")
    if body.startswith("@"):
        if not body.startswith("@@"):
            raise ValueError("O valor de configuração Bedrock não é texto simples.")
        body = body[1:]
    return re.sub(r'\\(["\\])', r"\1", body)


def _bedrock_version_codes(release: configparser.SectionProxy) -> list[tuple[str, str]]:
    count = release.get(r"codes\size", "0")
    size = int(count) if re.fullmatch(r"[0-9]{1,3}", count) else 0
    if not size:
        code = release.get("versionCode", "")
        return [(code, "")] if re.fullmatch(r"[1-9][0-9]{0,9}", code) else []
    return [
        (code, abi)
        for index in range(1, min(size, 16) + 1)
        if (abi := release.get(rf"codes\{index}\arch", ""))
        and re.fullmatch(r"[1-9][0-9]{0,9}", code := release.get(rf"codes\{index}\code", ""))
    ]


def _bedrock_has_game_library(version: Path, selected_abi: str) -> bool:
    libraries = version / "lib"
    try:
        _require_owned_directory(version, private=False)
        _require_owned_directory(libraries, private=False)
    except OSError:
        return False
    for abi in ("x86", "x86_64", "arm64-v8a", "armeabi-v7a"):
        if selected_abi and abi != selected_abi:
            continue
        try:
            abi_dir = libraries / abi
            _require_owned_directory(abi_dir, private=False)
            library = (abi_dir / "libminecraftpe.so").lstat()
        except OSError:
            continue
        if stat.S_ISREG(library.st_mode) and library.st_uid == os.getuid() and library.st_size > 0:
            return True
    return False


def _require_owned_directory(directory: Path, *, private: bool = True) -> None:
    metadata = directory.lstat()
    mode = stat.S_IMODE(metadata.st_mode)
    if (
        not stat.S_ISDIR(metadata.st_mode)
        or metadata.st_uid != os.getuid()
        or (mode != 0o700 if private else bool(mode & 0o022))
    ):
        raise PermissionError("Diretório de perfil Minecraft indisponível ou inseguro.")


class MinecraftProfiles:
    def __init__(self, data_home: Path | None = None) -> None:
        self._data_home = data_home if data_home is not None else paths.data_home()

    def _edition_dir(self, component_id: str, *, create: bool = False) -> Path:
        if component_id not in NATIVE_LAUNCHERS:
            raise SteamZeroError("E-API-SCHEMA", detail="Edição de Minecraft desconhecida.")
        location = self._data_home
        try:
            _require_owned_directory(location, private=False)
        except FileNotFoundError:
            if not create:
                raise
            if not location.parent.exists():
                fs.ensure_dir(location.parent)
            location = fs.ensure_private_child(location.parent, location.name)
        for segment in ("minecraft", "profiles", component_id):
            if create:
                location = fs.ensure_private_child(location, segment)
            else:
                location /= segment
                _require_owned_directory(location)
        return location

    def list(self, component_id: str) -> list[MinecraftProfile]:
        try:
            directory = self._edition_dir(component_id)
        except FileNotFoundError:
            return []
        profiles = []
        for entry in sorted(directory.iterdir()):
            if not ids.ULID_RE.fullmatch(entry.name):
                continue
            try:
                _require_owned_directory(entry)
            except (FileNotFoundError, PermissionError):
                continue
            profiles.append(MinecraftProfile(entry.name, component_id, entry))
        return profiles

    def create(self, component_id: str, *, reserved_id: str | None = None) -> MinecraftProfile:
        if reserved_id is not None and not ids.is_ulid(reserved_id):
            raise SteamZeroError("E-API-SCHEMA", detail="Perfil de Minecraft inválido.")
        directory = self._edition_dir(component_id, create=True)
        profile_id = reserved_id or ids.new_ulid()
        home = directory / profile_id
        if reserved_id is not None and os.path.lexists(home):
            return self.get(component_id, profile_id)
        if component_id == _JAVA:
            with tempfile.TemporaryDirectory(prefix=".perfil-", dir=directory) as scratch:
                staged = Path(scratch)
                launcher = fs.ensure_private_child(staged, "launcher")
                fs.write_atomic_text(
                    launcher / "prismlauncher.cfg",
                    _initial_prism_settings(),
                )
                instances = fs.ensure_private_child(launcher, "instances")
                instance = fs.ensure_private_child(instances, _DEFAULT_JAVA_INSTANCE)
                fs.write_atomic_text(
                    instance / "instance.cfg",
                    f"InstanceType=OneSix\nname={_DEFAULT_JAVA_INSTANCE}\niconKey=default\n",
                )
                pack = {
                    "formatVersion": 1,
                    "components": [
                        {
                            "uid": "net.minecraft",
                            "version": _DEFAULT_JAVA_RELEASE,
                            "important": True,
                        },
                        {"uid": "net.fabricmc.fabric-loader", "version": _DEFAULT_FABRIC_LOADER},
                    ],
                }
                fs.write_atomic_text(instance / "mmc-pack.json", json.dumps(pack, indent=2) + "\n")
                fs.publish_tree(staged, home)
        else:
            home = fs.ensure_private_child(directory, profile_id)
        return MinecraftProfile(profile_id, component_id, home)

    def get(self, component_id: str, profile_id: str) -> MinecraftProfile:
        if not ids.ULID_RE.fullmatch(profile_id):
            raise SteamZeroError("E-API-SCHEMA", detail="Perfil de Minecraft inválido.")
        try:
            home = self._edition_dir(component_id) / profile_id
            _require_owned_directory(home)
        except OSError as exc:
            raise SteamZeroError(
                "E-STATE-INTEGRITY", detail="Perfil de Minecraft indisponível."
            ) from exc
        return MinecraftProfile(profile_id, component_id, home)


def _prism_mount_path_safe(value: str) -> bool:
    return ":" not in value and not any(ord(char) < 32 for char in value)


def _initial_prism_settings() -> str:
    settings = "[General]\nApplicationTheme=system\nIconTheme=pe_colored\n"
    pins = {
        major: str(java)
        for major, java in managed_java_pins().items()
        if java.is_absolute() and _prism_mount_path_safe(str(java))
    }
    if pins:
        # QSettings stores this JSON mapping as one quoted INI scalar.
        encoded = json.dumps(json.dumps(pins, ensure_ascii=False), ensure_ascii=False)
        settings += f"ConfigVersion=1.3\nPinnedJavaPaths={encoded}\n"
    return settings


def _prism_java_flags() -> tuple[str, ...]:
    flags = []
    java_paths = []
    for directory, java in published_managed_java_paths():
        mount_path = str(directory)
        if not directory.is_absolute() or not _prism_mount_path_safe(mount_path + java):
            continue
        flags.append(f"--filesystem={mount_path}:ro")
        java_paths.append(java)
    if java_paths:
        existing = os.environ.get("PRISMLAUNCHER_JAVA_PATHS")
        if existing:
            java_paths.insert(0, existing)
        flags.append(f"--env=PRISMLAUNCHER_JAVA_PATHS={':'.join(java_paths)}")
    options = os.environ.get("JAVA_TOOL_OPTIONS", "")
    if not any(
        "-Djava.io.tmpdir=" in os.environ.get(name, "")
        for name in ("JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS", "_JAVA_OPTIONS")
    ):
        options = f"-Djava.io.tmpdir=/var/tmp {options}".rstrip()
        flags.append(f"--env=JAVA_TOOL_OPTIONS={options}")
    return tuple(flags)


def profile_command(
    flatpak_argv: tuple[str, ...],
    profile: MinecraftProfile,
    *,
    destination: JavaDestination | None = None,
    controls: PreparedInput | None = None,
    bedrock_play: bool = False,
    bedrock_target: BedrockServer | BedrockWorld | None = None,
) -> tuple[str, ...]:
    """Give Flatpak a new home while keeping the already-installed app and runtime."""
    executable, *args = flatpak_argv
    if len(args) != 3 or args[0] != "run" or args[1] not in {"--user", "--system"}:
        raise SteamZeroError("E-COMPONENT-DEGRADED", detail="Launcher sem perfil Flatpak isolado.")
    _, scope, ref = args
    if (profile.component_id, ref) not in {(_JAVA, _PRISM_APP), (_BEDROCK, _BEDROCK_APP)}:
        raise SteamZeroError("E-COMPONENT-DEGRADED", detail="Aplicativo Flatpak incompatível.")
    home = str(profile.directory)
    if not profile.directory.is_absolute() or ":" in home or any(ord(char) < 32 for char in home):
        raise SteamZeroError("E-STATE-INTEGRITY", detail="Caminho de perfil Minecraft inválido.")
    user_installation = os.environ.get("FLATPAK_USER_DIR") or str(
        Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "flatpak"
    )
    _check_flatpak_data_directories(profile.directory, ref)
    provider_args: tuple[str, ...] = ()
    provider_flags: tuple[str, ...] = ()
    if profile.component_id == _JAVA:
        try:
            launcher_home = fs.ensure_private_child(profile.directory, "launcher")
        except OSError as exc:
            raise SteamZeroError(
                "E-STATE-INTEGRITY", detail="Diretório Prism indisponível."
            ) from exc
        with suppress(FileNotFoundError):
            account_file = (launcher_home / "accounts.json").lstat()
            if (
                not stat.S_ISREG(account_file.st_mode)
                or account_file.st_uid != os.getuid()
                or account_file.st_nlink != 1
            ):
                raise SteamZeroError(
                    "E-STATE-INTEGRITY", detail="Arquivo de contas do perfil Prism inseguro."
                )
        provider_args = ("--dir", str(launcher_home))
        provider_flags = _prism_java_flags()
    if destination is not None:
        provider_args += destination.flags(profile)
    if bedrock_play or bedrock_target is not None:
        profile.require_bedrock_data_directory()
        if not profile.bedrock_downloaded():
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail="Abra o perfil Bedrock para baixar o jogo pelo provedor.",
            )
        provider_args += ("--profile=",)
        if (
            isinstance(bedrock_target, BedrockWorld)
            and profile.bedrock_world(bedrock_target.level_id) is None
        ):
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="Mundo indisponível neste perfil Bedrock."
            )
        try:
            directory = fs.ensure_private_child(profile.directory, ".steamzero-bedrock-uri")
            fs.write_atomic_text(directory / "mcpelauncher-client", _BEDROCK_URI_SHIM, mode=0o700)
        except OSError as exc:
            raise SteamZeroError(
                "E-STATE-INTEGRITY", detail="Não foi possível preparar a abertura do Bedrock."
            ) from exc
        provider_flags = (f"--env=PATH={directory}:/app/bin:/usr/bin",)
        if bedrock_target is not None:
            uri = bedrock_target.uri
            provider_args += (uri,)
            provider_flags += (f"--env=STEAMZERO_BEDROCK_URI={uri}",)
    profile_input = controls or PreparedInput("keyboard-mouse", ())
    return (
        *profile_input.profile_wrapper(profile.id, app_runtime=_flatpak_app_runtime(ref)),
        "/usr/bin/env",
        f"HOME={home}",
        f"XDG_DATA_HOME={home}/data",
        f"XDG_CONFIG_HOME={home}/config",
        f"XDG_CACHE_HOME={home}/cache",
        f"XDG_STATE_HOME={home}/state",
        f"FLATPAK_USER_DIR={user_installation}",
        executable,
        "run",
        scope,
        "--nofilesystem=host:reset",
        f"--filesystem={home}",
        # Flatpak mounts /var/tmp from this profile's .var/app cache.
        "--env=TMPDIR=/var/tmp",
        "--unset-env=FLATPAK_USER_DIR",
        *(controls.flatpak_flags if controls else ()),
        *provider_flags,
        ref,
        *provider_args,
    )


def _flatpak_app_runtime(ref: str) -> Path | None:
    # Without a session runtime, GLib uses the profile's XDG_CACHE_HOME.
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not runtime:
        return None
    try:
        root = Path(runtime)
        if not root.is_absolute():
            raise ValueError("XDG_RUNTIME_DIR deve ser absoluto.")
        root = root.resolve(strict=True)
        _require_owned_directory(root, private=False)
        mode = 0o755
        with suppress(FileNotFoundError):
            mode = stat.S_IMODE((root / ".flatpak").lstat().st_mode)
        if mode & 0o022:
            raise PermissionError("Diretório Flatpak permite escrita por terceiros.")
        instances = fs.ensure_private_child(root, ".flatpak", mode=mode)
        app_runtime = fs.ensure_private_child(instances, ref)
    except (OSError, RuntimeError, ValueError) as exc:
        raise SteamZeroError(
            "E-STATE-INTEGRITY", detail="Diretório temporário Flatpak indisponível."
        ) from exc
    # Leave sockets and numbered instance records visible. Only the per-app
    # directory used for Flatpak's shared /tmp and runtime is shadowed.
    return app_runtime


def _check_flatpak_data_directories(home: Path, ref: str) -> None:
    """Reject redirections of Flatpak's host-side mounts into another profile."""
    app = Path(".var/app") / ref
    for relative in (
        Path(".var"),
        Path(".var/app"),
        app,
        app / "config",
        app / "data",
        app / "cache",
        app / "cache/tmp",
        app / ".local",
        app / ".local/state",
    ):
        try:
            info = (home / relative).lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise SteamZeroError(
                "E-STATE-INTEGRITY", detail="Diretório privado do aplicativo Flatpak inseguro."
            )
