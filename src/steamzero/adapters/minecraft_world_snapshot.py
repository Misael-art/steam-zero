# SPDX-License-Identifier: GPL-3.0-or-later
"""Publish a private snapshot of a closed world for a dedicated server."""

from __future__ import annotations

import errno
import fcntl
import os
import re
import stat
import struct
import tempfile
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path
from typing import IO

from steamzero.adapters.minecraft_java_playerdata import seed_legacy_player
from steamzero.core import fs, net
from steamzero.core.errors import SteamZeroError

_CHUNK = 1 << 20
_LAST_SAVE = "last-confirmed-save"
_PENDING_SAVE = b"pending\n"
_READ_CHILD = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_MAX_DEPTH = 64
_NO_CLONE = {errno.EXDEV, errno.EINVAL, errno.EOPNOTSUPP, errno.ENOTTY, errno.ENOSYS}
# Linux fcntl ABI for 64-bit targets. Some Python builds omit F_OFD_SETLK.
_SET_DESCRIPTION_LOCK = getattr(fcntl, "F_OFD_SETLK", 37)
_EXCLUSIVE_WORLD_LOCK = struct.pack("@hhqqi0q", fcntl.F_WRLCK, os.SEEK_SET, 0, 0, 0)


def record_confirmed_save(directory: Path) -> None:
    with suppress(OSError):
        fs.write_atomic_text(directory / _LAST_SAVE, "saved\n")


def record_pending_save(directory: Path) -> None:
    fs.write_atomic(directory / _LAST_SAVE, _PENDING_SAVE)


def confirmed_save_time(directory: Path, fallback: int) -> int | None:
    with suppress(OSError):
        fd = os.open(directory / _LAST_SAVE, _READ_CHILD)
        with os.fdopen(fd, "rb") as source:
            marker = os.fstat(source.fileno())
            if (
                stat.S_ISREG(marker.st_mode)
                and marker.st_uid == os.getuid()
                and marker.st_nlink == 1
                and stat.S_IMODE(marker.st_mode) == 0o600
            ):
                if source.read(len(_PENDING_SAVE) + 1) == _PENDING_SAVE:
                    return None
                return marker.st_mtime_ns
    return fallback


def world_has_data(world: Path) -> bool:
    try:
        fd = os.open(world, _READ_CHILD | os.O_DIRECTORY)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            return True
        with os.scandir(fd) as entries:
            return next(entries, None) is not None
    except OSError:
        return True
    finally:
        os.close(fd)


def import_world(
    profile: Path,
    source: Path,
    destination: Path,
    cancel: net.CancellationToken,
    *,
    bedrock: bool = False,
    java_host_account: str | None = None,
) -> None:
    relative = source.relative_to(profile)
    profile_fd = os.open(profile, _READ_CHILD | os.O_DIRECTORY)
    try:
        with ExitStack() as stack:
            directory = profile_fd
            for part in relative.parts:
                directory = stack.enter_context(fs.owned_directory_child(directory, part))
            original = os.fstat(directory)
            database = (
                stack.enter_context(fs.owned_directory_child(directory, "db"))
                if bedrock
                else directory
            )
            database_identity = _identity(os.fstat(database))
            lock = ("db", "LOCK") if bedrock else ("session.lock",)
            with (
                _source_lock(database, lock[-1]),
                tempfile.TemporaryDirectory(
                    prefix=".importing-world-", dir=destination.parent
                ) as staging,
            ):
                stage = Path(staging) / "world"
                _copy_directory(directory, stage, cancel, depth=0, excluded=lock)
                if (
                    _identity(os.fstat(directory)) != _identity(original)
                    or _identity(os.fstat(database)) != database_identity
                ):
                    raise SteamZeroError(
                        "E-TX-STALE-PLAN", detail="O mundo original mudou durante a cópia."
                    )
                level = stage / "level.dat"
                if not level.is_file() or level.stat().st_size == 0:
                    raise SteamZeroError(
                        "E-COMPONENT-DEGRADED", detail="O mundo original não tem level.dat válido."
                    )
                if bedrock:
                    verify_bedrock_database(stage / "db")
                elif java_host_account is not None:
                    seed_legacy_player(stage, java_host_account)
                cancel.raise_if_cancelled()
                fs.publish_tree(stage, destination)
    finally:
        os.close(profile_fd)


@contextmanager
def _source_lock(directory: int, name: str) -> Iterator[None]:
    try:
        fd = os.open(
            name,
            os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
            dir_fd=directory,
        )
    except FileNotFoundError:
        yield  # The directory identity also detects a lock created during the copy.
        return
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise SteamZeroError(
                "E-CONTENT-UNSAFE-PATH", detail="Trava do mundo original inválida."
            )
        try:
            # Conflicts with the game's POSIX lock and survives closing another fd to this inode.
            fcntl.fcntl(fd, _SET_DESCRIPTION_LOCK, _EXCLUSIVE_WORLD_LOCK)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in {errno.EACCES, errno.EAGAIN}:
                raise SteamZeroError(
                    "E-TX-LOCKED", detail="Feche o mundo original no Minecraft antes de copiar."
                ) from exc
            if exc.errno in {errno.EINVAL, errno.EOPNOTSUPP}:
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED",
                    detail="O sistema de arquivos não oferece a trava para copiar o mundo.",
                ) from exc
            raise
        yield
    finally:
        os.close(fd)


def _identity(info: os.stat_result) -> tuple[int, ...]:
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_nlink,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _copy_directory(
    source: int,
    target: Path,
    cancel: net.CancellationToken,
    *,
    depth: int,
    excluded: tuple[str, ...],
) -> None:
    if depth >= _MAX_DEPTH:
        raise SteamZeroError("E-CONTENT-UNSAFE-PATH", detail="Estrutura do mundo muito profunda.")
    before = os.fstat(source)
    fs.ensure_dir(target, mode=0o700)
    with os.scandir(source) as entries:
        for entry in entries:
            cancel.raise_if_cancelled()
            if excluded == (entry.name,):
                continue
            info = entry.stat(follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode):
                with fs.owned_directory_child(source, entry.name) as child:
                    child_excluded = excluded[1:] if excluded and entry.name == excluded[0] else ()
                    _copy_directory(
                        child, target / entry.name, cancel, depth=depth + 1, excluded=child_excluded
                    )
            else:
                _copy_file(source, entry.name, target / entry.name, info, cancel)
    if _identity(os.fstat(source)) != _identity(before):
        raise SteamZeroError("E-TX-STALE-PLAN", detail="O mundo original mudou durante a cópia.")
    fd = os.open(target, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def verify_bedrock_database(database: Path) -> None:
    try:
        fd = os.open(database, _READ_CHILD | os.O_DIRECTORY)
        try:
            directory = os.fstat(fd)
            if directory.st_uid != os.getuid() or directory.st_mode & 0o022:
                raise PermissionError("Diretório LevelDB indisponível ou inseguro.")
            current_fd = os.open("CURRENT", _READ_CHILD, dir_fd=fd)
            with os.fdopen(current_fd, "rb") as current:
                state = os.fstat(current.fileno())
                if not (
                    stat.S_ISREG(state.st_mode)
                    and state.st_uid == os.getuid()
                    and 0 < state.st_size <= 64
                ):
                    raise OSError("Arquivo CURRENT inválido.")
                manifest = current.read(64).strip()
            if re.fullmatch(rb"MANIFEST-[0-9]{1,16}", manifest):
                state = os.stat(manifest.decode("ascii"), dir_fd=fd, follow_symlinks=False)
                if stat.S_ISREG(state.st_mode) and state.st_uid == os.getuid() and state.st_size:
                    return
        finally:
            os.close(fd)
    except OSError:
        pass
    raise SteamZeroError(
        "E-COMPONENT-DEGRADED", detail="Banco LevelDB do mundo Bedrock incompleto."
    )


def _copy_file(
    directory: int, name: str, target: Path, info: os.stat_result, cancel: net.CancellationToken
) -> None:
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
        raise SteamZeroError(
            "E-CONTENT-UNSAFE-PATH", detail="O mundo contém arquivo irregular ou link."
        )
    fd = os.open(name, _READ_CHILD, dir_fd=directory)
    with os.fdopen(fd, "rb") as original:
        if _identity(os.fstat(fd)) != _identity(info):
            raise SteamZeroError(
                "E-TX-STALE-PLAN", detail="O mundo original mudou durante a cópia."
            )

        def validate_clone(clone: IO[bytes]) -> bool:
            cancel.raise_if_cancelled()
            if os.fstat(clone.fileno()).st_size != info.st_size or _identity(
                os.fstat(fd)
            ) != _identity(info):
                raise SteamZeroError(
                    "E-TX-STALE-PLAN", detail="O mundo original mudou durante a cópia."
                )
            os.fsync(clone.fileno())
            return True

        target_fd = os.open(target.parent, _READ_CHILD | os.O_DIRECTORY)
        try:
            if fs.reflink_cache_file(original, target_fd, target.name, validate=validate_clone):
                return
        except OSError as exc:
            if exc.errno not in _NO_CLONE:
                raise
        finally:
            os.close(target_fd)
        if fs.free_space(target.parent) < info.st_size:
            raise SteamZeroError(
                "E-STORAGE-SPACE", detail="Espaço insuficiente para copiar o mundo."
            )
        output = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
        with os.fdopen(output, "wb") as copy:
            remaining = info.st_size
            while remaining:
                cancel.raise_if_cancelled()
                chunk = original.read(min(remaining, _CHUNK))
                if not chunk:
                    break
                copy.write(chunk)
                remaining -= len(chunk)
            if remaining or _identity(os.fstat(fd)) != _identity(info):
                raise SteamZeroError(
                    "E-TX-STALE-PLAN", detail="O mundo original mudou durante a cópia."
                )
            copy.flush()
            os.fsync(copy.fileno())
