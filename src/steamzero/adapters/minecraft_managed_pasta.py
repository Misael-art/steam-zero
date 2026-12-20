# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Resolve Pasta for the Bedrock loopback transport without a system installation."""

from __future__ import annotations

import fcntl
import os
import platform
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

from steamzero.core import crypto, fs, net, paths
from steamzero.core.errors import SteamZeroError

_ARCHIVE = "passt-2026_10_02.cba3570-1-x86_64.pkg.tar.zst"
_SIZE = 303_591
_ARCHIVE_DIGEST = "66cb32c7bceeb4f24fa46444ef61f61183ffef9d08a27b0ade572bb645b7dc31"
_BINARY_DIGEST = "aac54ecebbbed65794bba45b94363117e578986641353800360ec8f0c076b301"
_MIRROR = "https://geo.mirror.pkgbuild.com/extra/os/x86_64"
_ARCHIVE_MIRROR = "https://archive.archlinux.org/packages/p/passt"
_HOSTS = frozenset({"geo.mirror.pkgbuild.com", "archive.archlinux.org"})
_REQUIRED = (
    b"--config-net",
    b"--no-map-gw",
    b"--dns-forward",
    b"--tcp-ports",
    b"--tcp-ns",
    b"--udp-ports",
    b"--udp-ns",
)


def resolve_pasta(cancel: net.CancellationToken) -> str:
    """Prefer a compatible system binary, then use the verified private cache."""
    cancel.raise_if_cancelled()
    installed = shutil.which("pasta")
    if installed and _supports_bedrock(Path(installed)):
        return installed
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        raise SteamZeroError(
            "E-COMPONENT-DEGRADED", detail="Pasta compatível indisponível neste sistema."
        )
    data = paths.data_home()
    if not data.exists():
        fs.ensure_dir(data)
    cache = fs.ensure_private_child(data, "minecraft-pasta")
    release = fs.ensure_private_child(cache, _ARCHIVE_DIGEST)
    fd = os.open(release, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SteamZeroError("E-TX-LOCKED", detail="Pasta já está em preparação.") from exc
        executable = release / "pasta"
        if not _verified_binary(executable):
            _install(release, executable, cancel)
        return str(executable)
    finally:
        os.close(fd)


def _supports_bedrock(command: Path) -> bool:
    try:
        result = subprocess.run(  # noqa: S603 - discovered system tool or verified cache
            (str(command), "--help"),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return all(flag in result.stdout for flag in _REQUIRED)


def _verified_binary(path: Path) -> bool:
    try:
        info = path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o500
        ):
            return False
        crypto.verify_file(path, f"sha256:{_BINARY_DIGEST}")
    except (OSError, SteamZeroError):
        return False
    return _supports_bedrock(path)


def _install(release: Path, executable: Path, cancel: net.CancellationToken) -> None:
    tar = shutil.which("bsdtar") or shutil.which("tar")
    if tar is None:
        raise SteamZeroError(
            "E-COMPONENT-DEGRADED", detail="O pacote Pasta requer um extrator tar com Zstandard."
        )
    partial = release / "package.partial"
    policy = net.NetworkPolicy(_HOSTS, timeout_seconds=12, max_bytes=_SIZE)
    client = net.HttpClient()
    try:
        try:
            client.download_resumable(
                f"{_MIRROR}/{_ARCHIVE}", partial, size=_SIZE, policy=policy, cancel=cancel
            )
        except net.NetworkFailure as exc:
            if exc.status not in {404, 410}:
                raise
            client.download_resumable(
                f"{_ARCHIVE_MIRROR}/{_ARCHIVE}", partial, size=_SIZE, policy=policy, cancel=cancel
            )
    except net.NetworkFailure as exc:
        raise SteamZeroError(exc.code, detail="Não foi possível baixar Pasta.") from exc
    try:
        crypto.verify_file(partial, f"sha256:{_ARCHIVE_DIGEST}")
    except SteamZeroError as exc:
        if exc.code == "E-SUPPLY-CHECKSUM":
            fs.remove_file(partial)
        raise
    cancel.raise_if_cancelled()
    try:
        result = subprocess.run(  # noqa: S603 - fixed member of the verified archive
            (tar, "-xOf", str(partial), "usr/bin/passt"),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SteamZeroError("E-TX-VERIFY-FAILED", detail="Falha ao extrair Pasta.") from exc
    if result.returncode != 0:
        raise SteamZeroError("E-TX-VERIFY-FAILED", detail="Falha ao extrair Pasta.")
    crypto.verify_bytes(result.stdout, f"sha256:{_BINARY_DIGEST}")
    with tempfile.TemporaryDirectory(prefix=".preparando-", dir=release) as directory:
        staged = Path(directory) / "pasta"
        fs.write_atomic(staged, result.stdout, mode=0o500)
        if not _supports_bedrock(staged):
            raise SteamZeroError(
                "E-TX-VERIFY-FAILED", detail="Pasta não é compatível com este host."
            )
        cancel.raise_if_cancelled()
        fs.move_file(staged, executable)
    fs.remove_file(partial)
