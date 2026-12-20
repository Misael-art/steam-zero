# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Prepare the pinned Bedrock Dedicated Server package in a private cache."""

from __future__ import annotations

import fcntl
import hashlib
import os
import platform
import re
import stat
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from itertools import islice
from pathlib import Path
from typing import IO
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile

from steamzero.core import fs, net, paths, safezip
from steamzero.core.errors import SteamZeroError

EULA = "https://www.minecraft.net/en-us/eula"
_HOST = "www.minecraft.net"
_DOWNLOAD_LIMIT = 70_000_000
_LIMITS = safezip.SafeZipLimits(
    max_entries=30_000, max_total_bytes=1024**3, max_entry_bytes=256 * 1024**2
)
_EXECUTABLE = "bedrock_server"
_RECEIPT = ".binary.sha256"


@dataclass(frozen=True)
class BedrockPackage:
    version: str
    sha256: str
    protocol: int = 2225

    def supports_client(self, version: str | None) -> bool:
        if version is None:
            return False
        stable = re.fullmatch(r"(?:1\.)?26\.(60|61|62|65|66)(?:\.[0-9]{1,3})?", version)
        return stable is not None and self.protocol == 2225

    @property
    def url(self) -> str:
        return f"https://{_HOST}/bedrockdedicatedserver/bin-linux/bedrock-server-{self.version}.zip"


# The vendor index supplies the URL. Endstone's release metadata provides the digest.
PACKAGE = BedrockPackage(
    "1.26.66.1", "e87bcd95bec5cc34b065ca956825c6abb7a0c356ae79408302845069cecaa6bf"
)


def selected_archive(url: object) -> Path:
    if isinstance(url, str) and 0 < len(url) <= 4096:
        try:
            parts = urlsplit(url)
            path = unquote(parts.path, errors="strict")
            if (
                parts.scheme == "file"
                and not (parts.netloc or parts.query or parts.fragment)
                and path.startswith("/")
                and "\0" not in path
                and Path(path).suffix.casefold() == ".zip"
            ):
                return Path(path)
        except ValueError:
            pass
    raise SteamZeroError(
        "E-API-SCHEMA", detail="Selecione um ZIP oficial local do servidor Bedrock."
    )


def prepare_package(
    cancel: net.CancellationToken, *, accept_license: bool, archive: Path | None = None
) -> Path:
    """Prepare files only. A game-session probe is required before activation."""
    if not accept_license:
        raise SteamZeroError("E-COMPONENT-DEGRADED", detail="Aceite a licença do servidor Bedrock.")
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise SteamZeroError("E-COMPONENT-DEGRADED", detail="Servidor Bedrock requer Linux x86-64.")
    root = paths.data_home()
    if not root.exists():
        fs.ensure_dir(root)
    cache = fs.ensure_private_child(root, "minecraft-bedrock-server")
    fd = os.open(cache, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SteamZeroError(
                "E-TX-LOCKED", detail="O servidor Bedrock já está em preparação."
            ) from exc
        cancel.raise_if_cancelled()
        target = cache / PACKAGE.sha256
        partial = cache / f"{PACKAGE.sha256}.partial"
        source_receipt = cache / f".{PACKAGE.sha256}.source"
        if archive is not None:
            _stage(cache, target, archive, cancel, reuse_verified=True)
            with suppress(OSError):
                fs.write_atomic(source_receipt, os.fsencode(archive.absolute()), mode=0o400)
        elif not _verified_cached(target, cancel) and not _restore_local_source(
            source_receipt, target, cancel
        ):
            retry = True
            while True:
                source, resumed = _download(cache, cancel)
                try:
                    _stage(cache, target, source, cancel)
                except SteamZeroError as exc:
                    if exc.code != "E-SUPPLY-CHECKSUM":
                        raise
                    fs.remove_file(source)
                    if not resumed or not retry:
                        raise
                    retry = False
                else:
                    break
        if archive != partial:
            with suppress(OSError):
                fs.remove_file(partial)
        return target
    except BadZipFile as exc:
        raise SteamZeroError(
            "E-SUPPLY-CHECKSUM", detail="O pacote Bedrock não é um ZIP íntegro."
        ) from exc
    finally:
        os.close(fd)


def _download(cache: Path, cancel: net.CancellationToken) -> tuple[Path, bool]:
    partial = cache / f"{PACKAGE.sha256}.partial"
    staged_size = 0
    with suppress(FileNotFoundError), _open_regular(partial) as source:
        staged_size = os.fstat(source.fileno()).st_size
        if 0 < staged_size <= _LIMITS.max_total_bytes and _digest(source, cancel) == PACKAGE.sha256:
            return partial, False
    client = net.HttpClient()
    policy = net.NetworkPolicy(frozenset({_HOST}), timeout_seconds=12, max_bytes=_DOWNLOAD_LIMIT)
    try:
        with client.open(
            PACKAGE.url,
            policy=policy,
            headers={"Range": "bytes=0-0", "Accept-Encoding": "identity"},
            cancel=cancel,
        ) as response:
            headers = {key.lower(): value for key, value in response.headers.items()}
            content_range = re.fullmatch(
                r"bytes 0-0/([0-9]{1,12})", headers.get("content-range", "")
            )
            if getattr(response, "status", 200) == 206:
                size_text = content_range[1] if content_range else ""
            else:
                size_text = headers.get("content-length", "")
            size = int(size_text) if re.fullmatch(r"[0-9]{1,12}", size_text) else 0
        if not 0 < size <= _DOWNLOAD_LIMIT:
            raise net.NetworkFailure(
                "E-NET-CONTENT-LIMIT", "tamanho do pacote Bedrock indisponível"
            )
        resumed = 0 < staged_size < size
        remaining = size - staged_size if resumed else size
        if fs.free_space(cache) < remaining + _LIMITS.max_total_bytes:
            raise SteamZeroError(
                "E-STORAGE-SPACE", detail="Espaço insuficiente para preparar Bedrock."
            )
        cancel.raise_if_cancelled()
        if staged_size == size:
            fs.remove_file(partial)
        client.download_resumable(PACKAGE.url, partial, size=size, policy=policy, cancel=cancel)
        return partial, resumed
    except net.NetworkFailure as exc:
        if exc.code == "E-NET-CONTENT-LIMIT":
            detail = "Use o ZIP oficial existente quando o tamanho impedir o download automático."
        else:
            detail = "Não foi possível baixar o servidor Bedrock."
        raise SteamZeroError(exc.code, detail=detail) from exc


def _restore_local_source(receipt: Path, target: Path, cancel: net.CancellationToken) -> bool:
    try:
        with _open_regular(receipt) as marker:
            info = os.fstat(marker.fileno())
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o400:
                return False
            raw = marker.read(4097)
    except (OSError, SteamZeroError):
        return False
    if not 0 < len(raw) <= 4096 or b"\0" in raw:
        return False
    archive = Path(os.fsdecode(raw))
    if not archive.is_absolute() or archive.suffix.casefold() != ".zip":
        return False
    try:
        _stage(receipt.parent, target, archive, cancel)
    except SteamZeroError as exc:
        if exc.code in {
            "E-STORAGE-IO",
            "E-CONTENT-UNSAFE-PATH",
            "E-CONTENT-UNSAFE-ARCHIVE",
            "E-SUPPLY-CHECKSUM",
        }:
            return False
        raise
    return True


def _stage(
    cache: Path,
    target: Path,
    archive: Path,
    cancel: net.CancellationToken,
    *,
    reuse_verified: bool = False,
) -> None:
    try:
        archive_source = _open_regular(archive)
    except OSError as exc:
        raise SteamZeroError(
            "E-STORAGE-IO", detail="O ZIP do servidor Bedrock não pôde ser aberto."
        ) from exc
    with archive_source as source:
        initial = os.fstat(source.fileno())
        if not 0 < initial.st_size <= _LIMITS.max_total_bytes:
            raise SteamZeroError(
                "E-CONTENT-UNSAFE-ARCHIVE", detail="O tamanho do ZIP Bedrock é inválido."
            )
        digest = _digest(source, cancel)
        if digest != PACKAGE.sha256:
            raise SteamZeroError("E-SUPPLY-CHECKSUM", detail="SHA-256 do ZIP Bedrock divergente.")
        if reuse_verified and _verified_cached(target, cancel, require_tree=True):
            _check_source_unchanged(source, initial)
            cancel.raise_if_cancelled()
            return
        cancel.raise_if_cancelled()
        if fs.free_space(cache) < _LIMITS.max_total_bytes:
            raise SteamZeroError(
                "E-STORAGE-SPACE", detail="Espaço insuficiente para preparar Bedrock."
            )
        source.seek(0)
        with tempfile.TemporaryDirectory(prefix=".preparando-", dir=cache) as directory:
            stage = Path(directory)
            safezip.extract_runtime_tree(
                source,
                stage,
                limits=_LIMITS,
                check_cancel=cancel.raise_if_cancelled,
                executable=_EXECUTABLE,
            )
            _check_source_unchanged(source, initial)
            binary = _binary_digest(stage, cancel)
            with _open_regular(stage / "server.properties") as settings:
                if not settings.read(1):
                    raise SteamZeroError(
                        "E-SUPPLY-CHECKSUM", detail="Configuração Bedrock ausente."
                    )
            tree = _tree_fingerprint(stage, cancel)
            fs.write_atomic_text(stage / _RECEIPT, f"{binary}\n{tree}\n", mode=0o400)
            cancel.raise_if_cancelled()
            fs.publish_tree(stage, target, replace_existing=target.is_dir())


def _check_source_unchanged(source: IO[bytes], initial: os.stat_result) -> None:
    after = os.fstat(source.fileno())
    if (initial.st_size, initial.st_mtime_ns, initial.st_ctime_ns) != (
        after.st_size,
        after.st_mtime_ns,
        after.st_ctime_ns,
    ):
        raise SteamZeroError("E-SUPPLY-CHECKSUM", detail="O ZIP Bedrock mudou durante a leitura.")


def _open_regular(path: Path) -> IO[bytes]:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    source = os.fdopen(fd, "rb")
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        source.close()
        raise SteamZeroError("E-CONTENT-UNSAFE-PATH", detail="Arquivo Bedrock inválido.")
    return source


def _digest(source: IO[bytes], cancel: net.CancellationToken) -> str:
    digest = hashlib.sha256()
    while chunk := source.read(1 << 20):
        cancel.raise_if_cancelled()
        digest.update(chunk)
    return digest.hexdigest()


def _binary_digest(stage: Path, cancel: net.CancellationToken) -> str:
    with _open_regular(stage / _EXECUTABLE) as source:
        header = source.read(20)
        if header[:7] != b"\x7fELF\x02\x01\x01" or header[18:20] != b"\x3e\x00":
            raise SteamZeroError(
                "E-SUPPLY-CHECKSUM", detail="Binário Bedrock não é ELF Linux x86-64."
            )
        source.seek(0)
        return _digest(source, cancel)


def _verified_cached(
    target: Path, cancel: net.CancellationToken, *, require_tree: bool = False
) -> bool:
    if target.is_symlink() or not target.is_dir():
        return False
    try:
        with _open_regular(target / _RECEIPT) as receipt:
            declared = receipt.read(131)
        with _open_regular(target / "server.properties") as settings:
            if not settings.read(1):
                return False
        binary = _binary_digest(target, cancel).encode() + b"\n"
        if declared == binary:  # Older caches only recorded the executable.
            return not require_tree
        return declared.startswith(binary) and declared[65:] == (
            _tree_fingerprint(target, cancel).encode() + b"\n"
        )
    except (OSError, SteamZeroError):
        return False


def _tree_fingerprint(root: Path, cancel: net.CancellationToken) -> str:
    digest = hashlib.sha256()
    directories = [root]
    receipt = root / _RECEIPT
    visited = 0
    while directories:
        directory = directories.pop()
        contents = (entry for entry in directory.iterdir() if entry != receipt)
        entries = sorted(islice(contents, _LIMITS.max_entries + 1))
        visited += len(entries)
        if len(entries) > _LIMITS.max_entries or visited > _LIMITS.max_entries * (
            _LIMITS.max_depth + 1
        ):
            raise SteamZeroError(
                "E-CONTENT-UNSAFE-ARCHIVE", detail="Arquivos demais no cache Bedrock."
            )
        for entry in entries:
            cancel.raise_if_cancelled()
            relative = entry.relative_to(root)
            info = entry.lstat()
            digest.update(os.fsencode(relative) + b"\0")
            if stat.S_ISDIR(info.st_mode) and len(relative.parts) <= _LIMITS.max_depth:
                digest.update(f"d:{info.st_mode}\n".encode())
                directories.append(entry)
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                digest.update(
                    f"f:{info.st_mode}:{info.st_ino}:{info.st_size}:{info.st_ctime_ns}\n".encode()
                )
            else:
                raise SteamZeroError(
                    "E-CONTENT-UNSAFE-PATH", detail="Entrada inválida no cache Bedrock."
                )
    return digest.hexdigest()
