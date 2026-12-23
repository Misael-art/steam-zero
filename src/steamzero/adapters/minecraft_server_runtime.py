# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Acquire and verify the official Minecraft Java server for a Prism release."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import time
from collections.abc import Iterable
from contextlib import nullcontext, suppress
from dataclasses import dataclass
from functools import partial
from itertools import islice
from pathlib import Path
from typing import Self

from steamzero.adapters.launcher_process import spawn_supervised, terminate_child
from steamzero.adapters.minecraft_managed_java import cached_managed_java, prepare_managed_java
from steamzero.core import fs, net, paths
from steamzero.core.errors import SteamZeroError

_INDEX = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
_META = "https://piston-meta.mojang.com/v1/packages"
_OBJECTS = "https://piston-data.mojang.com/v1/objects"
_DOWNLOAD_LIMIT = 70_000_000
_VERSION = re.compile(r"[0-9]{1,2}\.[0-9]{1,3}(?:\.[0-9]{1,3})?\Z")
_SHA1 = re.compile(r"[0-9a-f]{40}\Z")


@dataclass(frozen=True)
class ServerRelease:
    version: str
    sha1: str
    size: int
    java_major: int

    @classmethod
    def parse(cls, payload: object, version: str) -> Self:
        if isinstance(payload, dict):
            sha1, size, java = payload.get("sha1"), payload.get("size"), payload.get("javaMajor")
            if (
                payload.get("version") == version
                and isinstance(sha1, str)
                and _SHA1.fullmatch(sha1)
                and type(size) is int
                and size > 0
                and type(java) is int
                and 8 <= java <= 99
            ):
                return cls(version, sha1, size, java)
        raise SteamZeroError("E-SUPPLY-CHECKSUM", detail="Metadados do servidor Java inválidos.")

    @property
    def url(self) -> str:
        return f"{_OBJECTS}/{self.sha1}/server.jar"

    def receipt(self) -> str:
        return json.dumps(
            {
                "version": self.version,
                "sha1": self.sha1,
                "size": self.size,
                "javaMajor": self.java_major,
            }
        )


def _fetch_json(url: str, limit: int, cancel: net.CancellationToken) -> bytes:
    return net.fetch_bytes(
        url, max_bytes=limit, timeout_seconds=12, retry=net.RetryPolicy(), cancel=cancel
    )


def _official_release(version: str, cancel: net.CancellationToken) -> ServerRelease:
    try:
        index = json.loads(_fetch_json(_INDEX, 2_000_000, cancel))
        row = next(
            entry
            for entry in index["versions"]
            if entry["id"] == version and entry["type"] == "release"
        )
        digest = row["sha1"]
        descriptor = f"{_META}/{digest}/{version}.json"
        if not isinstance(digest, str) or not _SHA1.fullmatch(digest) or row["url"] != descriptor:
            raise ValueError("URL inválida")
        content = _fetch_json(descriptor, 262_144, cancel)
        if hashlib.sha1(content, usedforsecurity=False).hexdigest() != digest:
            raise ValueError("SHA-1 do descritor diverge")
        document = json.loads(content)
        server = document["downloads"]["server"]
        release = ServerRelease.parse(
            {
                "version": document["id"],
                "sha1": server["sha1"],
                "size": server["size"],
                "javaMajor": document["javaVersion"]["majorVersion"],
            },
            version,
        )
        if server["url"] != release.url:
            raise ValueError("Origem do servidor inválida")
        return release
    except (KeyError, TypeError, ValueError, StopIteration, RecursionError) as exc:
        raise SteamZeroError(
            "E-COMPONENT-DEGRADED", detail="Servidor oficial indisponível para esta versão Java."
        ) from exc


def _jar_matches(path: Path, release: ServerRelease, cancel: net.CancellationToken) -> bool:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return False
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) not in {0o400, 0o600}
            or info.st_size != release.size
        ):
            return False
        sha1 = hashlib.sha1(usedforsecurity=False)
        while chunk := source.read(1 << 20):
            cancel.raise_if_cancelled()
            sha1.update(chunk)
        return sha1.hexdigest() == release.sha1


def _cached_release(path: Path, version: str) -> ServerRelease | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if (
                stat.S_ISREG(info.st_mode)
                and info.st_uid == os.getuid()
                and info.st_mode & 0o077 == 0
                and info.st_size <= 1_024
            ):
                return ServerRelease.parse(json.loads(source.read(1_025)), version)
    except (OSError, ValueError, SteamZeroError, RecursionError):
        pass
    return None


def prepare_server(
    version: str, cancel: net.CancellationToken, *, progress: net.TransferProgress | None = None
) -> tuple[ServerRelease, Path]:
    if not _VERSION.fullmatch(version):
        raise SteamZeroError("E-API-SCHEMA", detail="Selecione uma versão estável do Minecraft.")
    root = paths.data_home()
    if not root.exists():
        fs.ensure_dir(root)
    cache = fs.ensure_private_child(root, "minecraft-servers")
    folder = fs.ensure_private_child(cache, version)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SteamZeroError(
                "E-TX-LOCKED", detail="A versão do servidor já está sendo preparada."
            ) from exc
        jar, receipt = folder / "server.jar", folder / "release.json"
        cached = _cached_release(receipt, version)
        release = cached or _official_release(version, cancel)
        if release.size > _DOWNLOAD_LIMIT:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="O arquivo do servidor exige download manual."
            )
        if cached is None:
            fs.write_atomic_text(receipt, release.receipt())
        policy = net.NetworkPolicy(
            frozenset({"piston-data.mojang.com"}), timeout_seconds=15, max_bytes=release.size
        )
        usable_jar = False
        with suppress(OSError):
            usable_jar = _jar_matches(jar, release, cancel)
        if not usable_jar:
            stage = folder / f"{release.sha1}.partial"
            observer = (
                net.transfer_observer(progress=progress, cancel_check=cancel.raise_if_cancelled)
                if progress is not None
                else nullcontext()
            )
            with observer:
                client = net.HttpClient()
                for _ in range(2 if stage.exists() else 1):
                    client.download_resumable(
                        release.url, stage, size=release.size, policy=policy, cancel=cancel
                    )
                    if _jar_matches(stage, release, cancel):
                        break
                    fs.remove_file(stage)
                else:
                    raise SteamZeroError("E-SUPPLY-CHECKSUM", detail="JAR oficial divergente.")
            cancel.raise_if_cancelled()
            fs.move_file(stage, jar)
        fs.set_mode(jar, 0o400)
        return release, jar
    except net.NetworkFailure as exc:
        raise SteamZeroError(exc.code, detail="Não foi possível baixar o servidor Java.") from exc
    finally:
        os.close(fd)


def server_java(
    major: int,
    prism: tuple[str, ...],
    launcher: Path,
    world: Path,
    jar: Path,
    cancel: net.CancellationToken,
    *,
    progress: net.TransferProgress | None = None,
) -> tuple[str, ...]:
    cancel.raise_if_cancelled()
    probe = partial(_java_matches, cancel=cancel)
    java = (
        system_java(major, cancel)
        or cached_managed_java(major, probe=probe)
        or prism_java(major, prism, launcher, world, jar, cancel)
    )
    cancel.raise_if_cancelled()
    return java or prepare_managed_java(major, cancel, probe=probe, progress=progress)


def java_environment() -> dict[str, str]:
    return {
        key: value
        for key, value in os.environ.items()
        if key not in {"JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS", "_JAVA_OPTIONS", "CLASSPATH"}
    }


def system_java(major: int, cancel: net.CancellationToken) -> tuple[str, ...] | None:
    executable = shutil.which("java")
    candidates = ([Path(executable)] if executable else []) + list(
        islice(Path("/usr/lib/jvm").glob("*/bin/java"), 32)
    )
    return next(
        (
            argv
            for java in dict.fromkeys(candidates)
            if java.is_absolute()
            and java.is_file()
            and _java_matches(argv := (str(java),), major, cancel)
        ),
        None,
    )


def prism_java(
    major: int,
    prism: tuple[str, ...],
    launcher: Path,
    world: Path,
    jar: Path,
    cancel: net.CancellationToken,
) -> tuple[str, ...] | None:
    root = launcher / "java"
    if root.is_symlink():
        return None
    try:
        folders = tuple(islice(root.iterdir(), 24))
    except OSError:
        return None
    executable, run, scope, ref = prism
    install = os.environ.get("FLATPAK_USER_DIR") or str(
        Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "flatpak"
    )
    base = (
        "/usr/bin/env",
        f"HOME={world}",
        f"XDG_DATA_HOME={world}/data",
        f"XDG_CONFIG_HOME={world}/config",
        f"XDG_CACHE_HOME={world}/cache",
        f"XDG_STATE_HOME={world}/state",
        f"FLATPAK_USER_DIR={install}",
        executable,
        run,
        scope,
        "--nofilesystem=host:reset",
        f"--filesystem={world}",
        f"--filesystem={jar.parent}:ro",
        "--unset-env=FLATPAK_USER_DIR",
        "--nosocket=x11",
        "--nosocket=fallback-x11",
        "--nosocket=wayland",
        "--nosocket=pulseaudio",
        "--nodevice=all",
        "--nodevice=input",
        "--nodevice=usb",
        f"--cwd={world}",
    )
    for folder in folders:
        for candidate in _prism_candidates(folder):
            command = (*base, f"--filesystem={folder}:ro", f"--command={candidate}", ref)
            if _java_matches(command, major, cancel):
                return command
    return None


def _prism_candidates(folder: Path) -> Iterable[Path]:
    if not folder.is_dir() or folder.is_symlink():
        return
    for suffix in ("bin/java", "jre/bin/java", "java"):
        try:
            candidate = fs.resolve_within(folder, folder / suffix)
        except (OSError, SteamZeroError):
            continue
        if candidate.is_file():
            yield candidate


def _java_matches(
    argv: tuple[str, ...], major: int, cancel: net.CancellationToken | None = None
) -> bool:
    cancel = cancel if cancel is not None else net.CancellationToken()
    cancel.raise_if_cancelled()
    try:
        process = spawn_supervised(
            (*argv, "-version"), env=java_environment(), stdout=subprocess.PIPE
        )
    except OSError:
        return False
    deadline = time.monotonic() + 5
    with process:
        try:
            while (remaining := deadline - time.monotonic()) > 0:
                cancel.raise_if_cancelled()
                try:
                    output, _ = process.communicate(timeout=min(0.2, remaining))
                except subprocess.TimeoutExpired:
                    continue
                except OSError:
                    return False
                cancel.raise_if_cancelled()
                version = re.search(rb'version "(?:1\.)?([0-9]+)(?:[."+-])', output)
                return process.returncode == 0 and version is not None and int(version[1]) == major
            return False
        finally:
            terminate_child(process, grace_seconds=0.25)
