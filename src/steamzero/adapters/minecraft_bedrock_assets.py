# SPDX-License-Identifier: GPL-3.0-or-later
"""Share identical, already installed Bedrock files without replacing profile data."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import stat
import threading
from collections.abc import Iterator, Sequence
from contextlib import ExitStack, contextmanager, suppress
from itertools import islice
from pathlib import Path

from steamzero.adapters.minecraft_profiles import BedrockInstallation, MinecraftProfile
from steamzero.core import fs, paths
from steamzero.core.errors import SteamZeroError

_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FILE = os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_CHUNK = 1 << 20
_BUDGET = 16 * _CHUNK
_CANDIDATE_LIMIT = 256
_PENDING_LIMIT = 4


class BedrockAssetReuse:
    """Process recent profiles serially without blocking the game launch."""

    def __init__(self) -> None:
        self._worker: threading.Thread | None = None
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[MinecraftProfile, tuple[MinecraftProfile, ...]]] = {}

    def schedule(self, profile: MinecraftProfile, others: Sequence[MinecraftProfile]) -> None:
        candidates = tuple(other for other in others if other.id != profile.id)
        if not candidates:
            return
        with self._lock:
            if profile.id not in self._pending and len(self._pending) >= _PENDING_LIMIT:
                del self._pending[next(iter(self._pending))]
            self._pending[profile.id] = (profile, candidates)
            if self._worker is not None and self._worker.is_alive():
                return
            self._worker = threading.Thread(
                target=self._drain,
                name="steamzero-bedrock-assets",
                daemon=True,
            )
            self._worker.start()

    def _drain(self) -> None:
        while True:
            with self._lock:
                if not self._pending:
                    self._worker = None
                    return
                profile, candidates = self._pending.pop(next(iter(self._pending)))
            with suppress(OSError, SteamZeroError):
                _reuse(profile, candidates)


def _reuse(profile: MinecraftProfile, others: tuple[MinecraftProfile, ...]) -> None:
    active = profile.bedrock_installation()
    if active is None:
        return
    remaining = {subtree: _BUDGET // 2 for subtree in ("lib", "assets")}
    for peer in others:
        if not any(remaining.values()):
            break
        installation = peer.bedrock_installation()
        if installation and (installation.version, installation.code) == (
            active.version,
            active.code,
        ):
            with suppress(OSError, SteamZeroError):
                _reuse_pair(profile, active, peer, installation, remaining)


@contextmanager
def _installed_tree(profile: MinecraftProfile, installation: BedrockInstallation) -> Iterator[int]:
    with ExitStack() as stack:
        folder = os.open(profile.directory, _DIR)
        stack.callback(os.close, folder)
        for segment in installation.directory.relative_to(profile.directory).parts:
            folder = stack.enter_context(fs.owned_directory_child(folder, segment))
        yield folder


def _candidate_paths(
    folder: int, prefix: tuple[str, ...], slots: Iterator[int]
) -> Iterator[tuple[str, ...]]:
    if len(prefix) >= 8:
        return
    with os.scandir(folder) as entries:
        children = sorted(islice(entries, _CANDIDATE_LIMIT), key=lambda entry: entry.name)
    for entry in children:
        if next(slots, None) is None:
            return
        relative = (*prefix, entry.name)
        if entry.is_dir(follow_symlinks=False):
            with suppress(OSError), fs.owned_directory_child(folder, entry.name) as child:
                yield from _candidate_paths(child, relative, slots)
        elif entry.is_file(follow_symlinks=False):
            yield relative


@contextmanager
def _existing_file(root: int, parts: tuple[str, ...], *, write: bool) -> Iterator[int]:
    with ExitStack() as stack:
        folder = root
        for part in parts[:-1]:
            folder = stack.enter_context(fs.owned_directory_child(folder, part))
        fd = os.open(parts[-1], _FILE | (os.O_RDWR if write else os.O_RDONLY), dir_fd=folder)
        stack.callback(os.close, fd)
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o022
            or info.st_nlink != 1
        ):
            raise PermissionError("Arquivo de distribuição Bedrock indisponível.")
        yield fd


def _progress(path: Path) -> dict[str, list[int]]:
    try:
        fd = os.open(path, os.O_RDONLY | _FILE)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                return {}
            document = json.loads(source.read(600_000))
        if isinstance(document, dict):
            return document
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def _reuse_pair(
    profile: MinecraftProfile,
    active: BedrockInstallation,
    peer: MinecraftProfile,
    installation: BedrockInstallation,
    remaining: dict[str, int],
) -> None:
    base = paths.state_home()
    if not base.exists():
        fs.ensure_dir(base)
    cache = fs.ensure_private_child(base, "minecraft-bedrock-assets")
    lock = os.open(cache, _DIR)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        identity = hashlib.sha256(f"{peer.id}/{profile.id}/{active.code}".encode()).hexdigest()
        receipt = cache / f"{identity}.json"
        offsets = _progress(receipt)
        previous = offsets.copy()
        with (
            _installed_tree(peer, installation) as source,
            _installed_tree(profile, active) as target,
        ):
            for subtree, budget in remaining.items():
                if budget <= 0:
                    continue
                with (
                    suppress(OSError),
                    fs.owned_directory_child(source, subtree) as folder,
                ):
                    remaining[subtree] = _deduplicate_candidates(
                        source, target, folder, subtree, offsets, budget
                    )
        if offsets != previous:
            fs.write_atomic_text(receipt, json.dumps(offsets))
    finally:
        os.close(lock)


def _deduplicate_candidates(
    source: int,
    target: int,
    folder: int,
    subtree: str,
    offsets: dict[str, list[int]],
    remaining: int,
) -> int:
    candidates = _candidate_paths(folder, (subtree,), iter(range(4 * _CANDIDATE_LIMIT)))
    for parts in islice(candidates, _CANDIDATE_LIMIT):
        if remaining <= 0:
            break
        try:
            with (
                _existing_file(source, parts, write=False) as original,
                _existing_file(target, parts, write=True) as destination,
            ):
                remaining -= _share_file(original, destination, "/".join(parts), offsets, remaining)
        except OSError:
            continue
    return remaining


def _share_file(
    source: int, target: int, name: str, offsets: dict[str, list[int]], budget: int
) -> int:
    first, second = os.fstat(source), os.fstat(target)
    if first.st_dev != second.st_dev or first.st_size != second.st_size or first.st_size < 4096:
        return 0
    key = [
        first.st_dev,
        first.st_ino,
        first.st_size,
        first.st_mtime_ns,
        second.st_ino,
        second.st_mtime_ns,
    ]
    previous = offsets.get(name)
    offset = 0
    if (
        isinstance(previous, list)
        and len(previous) == len(key) + 1
        and previous[:-1] == key
        and type(previous[-1]) is int
        and 0 <= previous[-1] <= first.st_size
    ):
        offset = previous[-1]
    compared = 0
    while offset < first.st_size and compared < budget:
        length = min(_CHUNK, first.st_size - offset)
        if length > budget - compared:
            break
        compared += length
        try:
            fs.deduplicate_equal_range(source, target, offset, length)
        except OSError:
            break
        offset += length
    offsets[name] = [*key, offset]
    return compared
