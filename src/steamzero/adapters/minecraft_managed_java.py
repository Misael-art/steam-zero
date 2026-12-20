# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Shared, user-owned Temurin runtimes for the Minecraft Java server."""

from __future__ import annotations

import fcntl
import os
import platform
import re
import stat
import tempfile
from collections.abc import Callable
from contextlib import nullcontext, suppress
from dataclasses import dataclass
from pathlib import Path

from steamzero.core import crypto, fs, net, paths, safetar
from steamzero.core.errors import SteamZeroError

_RELEASES = "https://github.com/adoptium"
_HOSTS = frozenset(
    {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}
)
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_DOWNLOAD_LIMIT = 70_000_000
_LIMITS = safetar.SafeTarLimits(
    max_entries=4096, max_total_bytes=384 * 1024**2, max_entry_bytes=192 * 1024**2
)
Probe = Callable[[tuple[str, ...], int], bool]


@dataclass(frozen=True)
class _Bundle:
    version: str
    build: int
    size: int
    sha256: str

    def url(self, major: int) -> str:
        file = f"OpenJDK{major}U-jre_x64_linux_hotspot_{self.version}_{self.build}.tar.gz"
        return (
            f"{_RELEASES}/temurin{major}-binaries/releases/download/"
            f"jdk-{self.version}%2B{self.build}/{file}"
        )


_BUNDLES = {
    17: _Bundle(
        "17.0.21.1",
        2,
        46_737_725,
        "5a092a0bc21de4c3d855480edd7945be9cfe157b38cdb84dac280511893bb009",
    ),
    21: _Bundle(
        "21.0.13.1",
        2,
        52_190_567,
        "18f44fab9065217f3ba61d0eef8a7b5f3c3713aa7293001b0d4ac10ede3850f0",
    ),
    25: _Bundle(
        "25.0.5.1",
        2,
        61_751_939,
        "2edef9e4f81ec5ee426d023336d4cfbd7b4644e99884e7a73a6a867b70b17acf",
    ),
}

_CACHE_DIRECTORY = "minecraft-java-runtimes"


def _supported_bundle(major: int) -> _Bundle | None:
    if platform.system() == "Linux" and platform.machine() in {"x86_64", "amd64"}:
        return _BUNDLES.get(major)
    return None


def _private_family(root: Path, major: int) -> Path:
    cache = fs.ensure_private_child(root, _CACHE_DIRECTORY)
    return fs.ensure_private_child(cache, str(major))


def _active_runtime(major: int, *, require_current: bool) -> tuple[Path, tuple[str, ...]] | None:
    target = _supported_bundle(major)
    if target is None:
        return None
    root = paths.data_home()
    if not (root / _CACHE_DIRECTORY / str(major)).is_dir():
        return None
    try:
        family = _private_family(root, major)
    except OSError:
        return None
    active = _read_digest(family / "active.sha256")
    if active is None or (require_current and active != target.sha256):
        return None
    directory = family / active
    command = _published_command(directory, active)
    return (directory, command) if command else None


def cached_managed_java(major: int, *, probe: Probe) -> tuple[str, ...] | None:
    runtime = _active_runtime(major, require_current=True)
    if runtime is None:
        return None
    _, command = runtime
    return command if probe(command, major) else None


def published_managed_java_paths() -> tuple[tuple[Path, str], ...]:
    """Expose verified active installations without starting Java on the host."""
    published = []
    for major in _BUNDLES:
        runtime = _active_runtime(major, require_current=False)
        if runtime is not None:
            directory, (java,) = runtime
            published.append((directory, java))
    return tuple(published)


def managed_java_pins() -> dict[str, Path]:
    """Give new Prism profiles a candidate per major, even before its download."""
    cache = paths.data_home() / _CACHE_DIRECTORY
    return {
        str(major): cache / str(major) / target.sha256 / "bin" / "java"
        for major in _BUNDLES
        if (target := _supported_bundle(major)) is not None
    }


def prepare_managed_java(
    major: int,
    cancel: net.CancellationToken,
    *,
    probe: Probe,
    progress: net.TransferProgress | None = None,
) -> tuple[str, ...]:
    target = _supported_bundle(major)
    if target is None:
        raise SteamZeroError(
            "E-COMPONENT-DEGRADED", detail=f"Java {major} compatível indisponível neste sistema."
        )
    if not 0 < target.size <= _DOWNLOAD_LIMIT:
        raise SteamZeroError("E-COMPONENT-DEGRADED", detail="O pacote Java exige download manual.")
    root = paths.data_home()
    if not root.exists():
        fs.ensure_dir(root)
    family = _private_family(root, major)
    fd = os.open(family, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SteamZeroError("E-TX-LOCKED", detail="A JVM já está sendo preparada.") from exc
        return _activate(family, target, major, cancel, probe, progress)
    finally:
        os.close(fd)


def _activate(
    family: Path,
    target: _Bundle,
    major: int,
    cancel: net.CancellationToken,
    probe: Probe,
    progress: net.TransferProgress | None,
) -> tuple[str, ...]:
    cancel.raise_if_cancelled()
    active = _read_digest(family / "active.sha256")
    archive = family / f"{target.sha256}.partial"
    ready = _installed(family, target.sha256, major, probe)
    try:
        if ready is None:
            ready = _install(family, archive, target, major, cancel, probe, progress)
        cancel.raise_if_cancelled()
        if active != target.sha256:
            fs.write_atomic_text(family / "active.sha256", target.sha256 + "\n")
    except (net.NetworkFailure, SteamZeroError, OSError) as exc:
        cancel.raise_if_cancelled()
        previous = (
            _installed(family, active, major, probe) if active and active != target.sha256 else None
        )
        if previous is not None:
            return previous
        if isinstance(exc, net.NetworkFailure):
            raise SteamZeroError(
                exc.code,
                detail=f"Não foi possível baixar Java {major}. Você pode retomar o download.",
            ) from exc
        raise
    with suppress(OSError):
        fs.remove_file(archive)
    return ready


def _install(
    family: Path,
    archive: Path,
    bundle: _Bundle,
    major: int,
    cancel: net.CancellationToken,
    probe: Probe,
    progress: net.TransferProgress | None,
) -> tuple[str, ...]:
    attempts = 2 if archive.exists() else 1
    for attempt in range(attempts):
        staged_size = 0
        if archive.exists():
            with fs.download_stage(archive) as cached:
                staged_size = os.fstat(cached.fileno()).st_size
        if staged_size == bundle.size:
            if progress is not None:
                progress(bundle.size, bundle.size)
        else:
            remaining = bundle.size - staged_size if staged_size < bundle.size else bundle.size
            if fs.free_space(family) < remaining + _LIMITS.max_total_bytes:
                raise SteamZeroError(
                    "E-STORAGE-SPACE", detail="Espaço insuficiente para preparar Java."
                )
            policy = net.NetworkPolicy(_HOSTS, timeout_seconds=15, max_bytes=bundle.size)
            observer = (
                net.transfer_observer(progress=progress, cancel_check=cancel.raise_if_cancelled)
                if progress is not None
                else nullcontext()
            )
            with observer:
                net.HttpClient().download_resumable(
                    bundle.url(major), archive, policy=policy, size=bundle.size, cancel=cancel
                )
        cancel.raise_if_cancelled()
        try:
            crypto.verify_file(archive, f"sha256:{bundle.sha256}")
        except SteamZeroError as exc:
            if exc.code != "E-SUPPLY-CHECKSUM":
                raise
            fs.remove_file(archive)
            if attempt + 1 == attempts:
                raise
            if progress is not None:
                progress(0, bundle.size)
        else:
            break
    if fs.free_space(family) < _LIMITS.max_total_bytes:
        raise SteamZeroError("E-STORAGE-SPACE", detail="Espaço insuficiente para extrair o Java.")
    target = family / bundle.sha256
    with tempfile.TemporaryDirectory(prefix=".preparando-", dir=family) as directory:
        stage = Path(directory)
        safetar.extract_runtime_tree(
            archive, stage, limits=_LIMITS, check_cancel=cancel.raise_if_cancelled
        )
        java = _java_command(stage)
        if java is None or not probe(java, major):
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail=f"A distribuição Java {major} falhou na verificação."
            )
        fs.write_atomic_text(stage / ".archive.sha256", bundle.sha256 + "\n")
        cancel.raise_if_cancelled()
        fs.publish_tree(stage, target, replace_existing=target.is_dir())
    installed = _java_command(target)
    if installed is None:
        raise SteamZeroError("E-TX-VERIFY-FAILED", detail="JVM não encontrada após preparar.")
    return installed


def _java_command(directory: Path) -> tuple[str, ...] | None:
    if directory.is_symlink():
        return None
    try:
        java = fs.resolve_within(directory, directory / "bin" / "java")
        info = java.stat()
    except (OSError, SteamZeroError):
        return None
    if (
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and stat.S_IMODE(info.st_mode) == 0o500
    ):
        return (str(java),)
    return None


def _published_command(directory: Path, digest: str) -> tuple[str, ...] | None:
    command = _java_command(directory)
    return command if command and _read_digest(directory / ".archive.sha256") == digest else None


def _installed(family: Path, digest: str, major: int, probe: Probe) -> tuple[str, ...] | None:
    command = _published_command(family / digest, digest)
    return command if command and probe(command, major) else None


def _read_digest(path: Path) -> str | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as marker:
            info = os.fstat(marker.fileno())
            if not (
                stat.S_ISREG(info.st_mode)
                and info.st_uid == os.getuid()
                and stat.S_IMODE(info.st_mode) == 0o600
                and info.st_size == 65
            ):
                return None
            value = marker.read(65).decode("ascii")
    except (OSError, UnicodeDecodeError):
        return None
    return value[:64] if value.endswith("\n") and _DIGEST.fullmatch(value[:64]) else None
