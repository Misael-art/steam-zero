# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Persistent, profile-owned worlds for the Bedrock Dedicated Server."""

from __future__ import annotations

import fcntl
import os
import shutil
import stat
import tempfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import ExitStack, contextmanager, suppress
from itertools import islice
from pathlib import Path

from steamzero.adapters.minecraft_bedrock_network import DNS, BedrockLocalNetwork
from steamzero.adapters.minecraft_bedrock_server_probe import (
    BedrockPortInUse,
    RunningBedrockServer,
    run_persistent_server,
    write_allowlist,
)
from steamzero.adapters.minecraft_bedrock_server_runtime import prepare_package
from steamzero.adapters.minecraft_profiles import (
    BedrockWorld,
    MinecraftProfiles,
    bedrock_world_name,
)
from steamzero.adapters.minecraft_world_snapshot import (
    confirmed_save_time,
    import_world,
    record_confirmed_save,
    record_pending_save,
    verify_bedrock_database,
    world_has_data,
)
from steamzero.core import fs, net, paths
from steamzero.core.errors import SteamZeroError

_PROPERTIES = (
    "server-name=Minecraft Bedrock\n"
    "level-name=world\n"
    "online-mode=true\n"
    "allow-list=true\n"
    "enable-lan-visibility=false\n"
    "max-players=4\n"
    "view-distance=6\n"
    "tick-distance=4\n"
)


@contextmanager
def serve_world(
    profile_id: str,
    gamertags: tuple[str, ...],
    cancel: net.CancellationToken,
    *,
    accept_license: bool,
    archive: Path | None = None,
    xuids: Mapping[str, str] | None = None,
    source_world: str | None = None,
    resume_saved: bool = False,
    preparation: Callable[[str], None] | None = None,
) -> Iterator[RunningBedrockServer]:
    """Open or resume one persistent Bedrock world for the selected host profile."""
    profile = MinecraftProfiles().get("minecraft-bedrock", profile_id)
    if source_world is not None and not BedrockWorld.valid_id(source_world):
        raise SteamZeroError("E-API-SCHEMA", detail="Mundo Bedrock original inválido.")
    if not gamertags:
        raise SteamZeroError(
            "E-API-SCHEMA", detail="Informe os gamertags dos participantes Bedrock."
        )
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        raise SteamZeroError(
            "E-COMPONENT-DEGRADED", detail="Servidor Bedrock precisa do Bubblewrap."
        )
    root = fs.ensure_private_child(paths.data_home(), "minecraft-bedrock-worlds")
    owner = fs.ensure_private_child(root, profile.id)
    with _lock_world(owner):
        directory = owner
        if source_world is not None:
            directory = fs.ensure_private_child(
                fs.ensure_private_child(owner, "imports"), source_world
            )
        saved = _saved_time(directory)
        if resume_saved and saved is None:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="Mundo compartilhado Bedrock salvo indisponível."
            )
        saves = fs.ensure_private_child(directory, "worlds")
        world = saves / "world"
        if saved is None and world_has_data(world):
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail="O mundo Bedrock está incompleto. Escolha outro mundo ou restaure o save.",
            )
        package = prepare_package(cancel, accept_license=accept_license, archive=archive)
        if preparation is not None:
            preparation("package-ready")
        cancel.raise_if_cancelled()
        if saved is None:
            record_pending_save(directory)
        if source_world is not None and saved is None:
            source = profile.bedrock_world_directory(source_world)
            if source is None:
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED", detail="Mundo Bedrock original indisponível."
                )
            if preparation is not None:
                preparation("copying-world")
            import_world(profile.directory, source, world, cancel, bedrock=True)
        if preparation is not None:
            preparation("loading-world")
        port_file = directory / "signaling-port"
        keys = fs.ensure_private_child(directory, "keys")
        with (
            tempfile.TemporaryDirectory(prefix=".partida-", dir=directory) as scratch,
            ExitStack() as session,
        ):
            work = Path(scratch)
            fs.write_atomic_text(work / "permissions.json", "[]")
            fs.write_atomic_text(work / "resolv.conf", f"nameserver {DNS}\n")
            write_allowlist(work, gamertags, xuids=xuids)
            for attempt in range(2):
                cancel.raise_if_cancelled()
                preferred_port = _remembered_port(port_file) if attempt == 0 else 0
                network = BedrockLocalNetwork.create(cancel, preferred_port=preferred_port)
                fs.write_atomic_text(
                    work / "server.properties", _PROPERTIES + network.transport_properties()
                )
                try:
                    server = session.enter_context(
                        run_persistent_server(package, network, bwrap, work, saves, keys, cancel)
                    )
                except BedrockPortInUse:
                    if attempt == 1:
                        raise
                else:
                    break
            fs.write_atomic_text(port_file, f"{server.port}\n")
            yield server
        if _saved_time(directory) is not None:
            record_confirmed_save(directory)


def recent_shared_bedrock_world(profile_id: str) -> dict[str, str] | None:
    owner = paths.data_home() / "minecraft-bedrock-worlds" / profile_id
    shared = owner.parent
    if not _private_directory(shared) or not _private_directory(owner):
        return None
    candidates = [(_recent_save_time(owner) or 0, "")]
    candidates.extend((_recent_save_time(path) or 0, path.name) for path in _imported_worlds(owner))
    saved, source = max(candidates)
    if not saved:
        return None
    return {"sourceWorld": source} if source else {}


def shared_bedrock_copies(profile_id: str) -> list[dict[str, str]]:
    owner = paths.data_home() / "minecraft-bedrock-worlds" / profile_id
    if not _private_directory(owner.parent) or not _private_directory(owner):
        return []
    return [
        {"sourceWorld": path.name, "name": bedrock_world_name(path / "worlds/world", path.name)}
        for path in _imported_worlds(owner)
        if _saved_time(path) is not None
    ]


def _imported_worlds(owner: Path) -> Iterator[Path]:
    imports = owner / "imports"
    if _private_directory(imports):
        with suppress(OSError):
            yield from (
                path
                for path in islice(imports.iterdir(), 512)
                if BedrockWorld.valid_id(path.name) and _private_directory(path)
            )


def has_shared_bedrock_world(profile_id: str, source_world: str | None) -> bool:
    owner = paths.data_home() / "minecraft-bedrock-worlds" / profile_id
    if not _private_directory(owner.parent) or not _private_directory(owner):
        return False
    if source_world is None:
        return _saved_time(owner) is not None
    imports = owner / "imports"
    directory = imports / source_world
    return (
        BedrockWorld.valid_id(source_world)
        and _private_directory(imports)
        and _private_directory(directory)
        and _saved_time(directory) is not None
    )


def _private_directory(path: Path) -> bool:
    try:
        info = path.lstat()
        return (
            stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and info.st_mode & 0o077 == 0
        )
    except OSError:
        return False


def _saved_time(directory: Path) -> int | None:
    saves = directory / "worlds"
    world = saves / "world"
    if _private_directory(saves):
        try:
            info = world.lstat()
            if (
                stat.S_ISDIR(info.st_mode)
                and info.st_uid == os.getuid()
                and info.st_mode & 0o022 == 0
            ):
                level = (world / "level.dat").lstat()
                if stat.S_ISREG(level.st_mode) and level.st_uid == os.getuid() and level.st_size:
                    verify_bedrock_database(world / "db")
                    return level.st_mtime_ns
        except (OSError, SteamZeroError):
            pass
    return None


def _recent_save_time(directory: Path) -> int | None:
    saved = _saved_time(directory)
    return confirmed_save_time(directory, saved) if saved is not None else None


def _remembered_port(path: Path) -> int:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as source:
            state = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(state.st_mode)
                or state.st_uid != os.getuid()
                or state.st_mode & 0o077
            ):
                return 0
            raw = source.read(8).strip()
        if raw.isdigit() and 1024 <= (port := int(raw)) <= 65535:
            return port
    except OSError:
        pass
    return 0


@contextmanager
def _lock_world(owner: Path) -> Iterator[None]:
    fd = os.open(owner, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SteamZeroError(
                "E-TX-LOCKED", detail="Este mundo Bedrock já está aberto."
            ) from exc
        yield
    finally:
        os.close(fd)
