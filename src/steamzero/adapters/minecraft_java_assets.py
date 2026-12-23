# SPDX-License-Identifier: GPL-3.0-or-later
"""Reuse verified Mojang assets across Prism profiles with copy-on-write storage."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
from collections import defaultdict
from collections.abc import Iterable, Iterator
from contextlib import ExitStack, contextmanager
from functools import partial
from typing import BinaryIO

from steamzero.adapters.minecraft_profiles import MinecraftProfile
from steamzero.core import fs

# Mojang version descriptors and Prism's com.mojang:minecraft mainJar metadata.
_CLIENTS = {
    "26.2": (39_193_383, "2dc72797acbc1b63fc16a11c4ac393605f453754"),
    "26.3": (41_483_720, "e877b6a07acd633fb3bb475002175cec036e7b87"),
}
_INDEXES = {
    "26.2": ("32.json", 586_566, "73d7e4a548c7d98877c1ddf6ae92249029adb12d"),
    "26.3": ("34.json", 597_235, "626e1d7f3eca5db359b0b360fa68ce7190e3b136"),
}
_DIGEST = re.compile(r"[a-f0-9]{40}\Z")
_NO_CLONE = {errno.EINVAL, errno.EOPNOTSUPP, errno.ENOTTY, errno.ENOSYS}
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


@contextmanager
def _profile_cache(profile: MinecraftProfile, *parts: str, create: bool = False) -> Iterator[int]:
    with ExitStack() as opened:
        root = os.open(profile.directory, _DIR_FLAGS)
        opened.callback(os.close, root)
        folder = opened.enter_context(fs.owned_directory_child(root, "launcher"))
        for part in parts:
            folder = opened.enter_context(fs.owned_directory_child(folder, part, create=create))
        yield folder


@contextmanager
def _open_file(folder: int, name: str, size: int) -> Iterator[BinaryIO]:
    fd = os.open(name, _FILE_FLAGS, dir_fd=folder)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size != size:
            raise PermissionError("Invalid provider asset")
        yield source


def _index(assets: int, spec: tuple[str, int, str]) -> dict[str, dict[str, int]]:
    name, size, digest = spec
    with (
        fs.owned_directory_child(assets, "indexes") as indexes,
        _open_file(indexes, name, size) as stream,
    ):
        data = stream.read(size + 1)
    if hashlib.sha1(data, usedforsecurity=False).hexdigest() != digest:
        return {}
    rows = json.loads(data)["objects"]
    buckets: dict[str, dict[str, int]] = defaultdict(dict)
    for entry in rows.values():
        value, length = entry["hash"], entry["size"]
        if _DIGEST.fullmatch(value) and type(length) is int and length >= 0:
            buckets[value[:2]][value] = length
    return dict(buckets)


def _asset_digest(expected: str, size: int, stream: BinaryIO) -> bool:
    if os.fstat(stream.fileno()).st_size != size:
        return False
    digest = hashlib.sha1(usedforsecurity=False)
    for block in iter(partial(stream.read, 128 * 1024), b""):
        digest.update(block)
    return digest.hexdigest() == expected


def reuse_java_client(
    profile: MinecraftProfile, release: str, donors: Iterable[MinecraftProfile]
) -> bool:
    """Seed only the verified vanilla client JAR in Prism's private library cache."""
    if release not in _CLIENTS:
        return False
    size, digest = _CLIENTS[release]
    parts = ("libraries", "com", "mojang", "minecraft", release)
    name = f"minecraft-{release}-client.jar"
    for donor in donors:
        if donor.id == profile.id or donor.component_id != profile.component_id:
            continue
        try:
            with (
                _profile_cache(donor, *parts) as source,
                _open_file(source, name, size) as jar,
                _profile_cache(profile, *parts, create=True) as target,
            ):
                try:
                    os.stat(name, dir_fd=target, follow_symlinks=False)
                except FileNotFoundError:
                    if fs.reflink_cache_file(
                        jar, target, name, validate=partial(_asset_digest, digest, size)
                    ):
                        return True
                else:
                    return False
        except OSError as exc:
            if exc.errno in _NO_CLONE:
                return False
    return False


def _clone_bucket(source: int, target: int, objects: dict[str, int]) -> int:
    shared = 0
    for digest, size in tuple(objects.items()):
        try:
            os.stat(digest, dir_fd=target, follow_symlinks=False)
        except FileNotFoundError:
            pass
        except OSError:
            continue
        else:
            objects.pop(digest)
            continue
        try:
            with _open_file(source, digest, size) as asset:
                if fs.reflink_cache_file(
                    asset,
                    target,
                    digest,
                    validate=partial(_asset_digest, digest, size),
                ):
                    shared += 1
                    objects.pop(digest)
        except OSError as exc:
            if exc.errno == errno.EXDEV or exc.errno in _NO_CLONE:
                raise
    return shared


def reuse_java_assets(
    profile: MinecraftProfile, release: str | None, donors: Iterable[MinecraftProfile]
) -> int:
    """Copy only trusted content-addressed assets into the selected private profile."""
    spec = _INDEXES.get(release) if release is not None else None
    if spec is None:
        return 0
    shared = 0
    pending: dict[str, dict[str, int]] | None = None
    for donor in donors:
        if donor.id == profile.id or donor.component_id != profile.component_id:
            continue
        try:
            with ExitStack() as opened:
                assets = opened.enter_context(_profile_cache(donor, "assets"))
                if pending is None:
                    pending = _index(assets, spec) or None
                if pending is None:
                    continue
                source = opened.enter_context(fs.owned_directory_child(assets, "objects"))
                destination = opened.enter_context(_profile_cache(profile, "assets", create=True))
                target = opened.enter_context(
                    fs.owned_directory_child(destination, "objects", create=True)
                )
                for name, objects in pending.items():
                    if not objects:
                        continue
                    try:
                        with (
                            fs.owned_directory_child(source, name) as source_bucket,
                            fs.owned_directory_child(target, name, create=True) as target_bucket,
                        ):
                            shared += _clone_bucket(source_bucket, target_bucket, objects)
                    except OSError as exc:
                        if exc.errno == errno.EXDEV or exc.errno in _NO_CLONE:
                            raise
                if not any(pending.values()):
                    break
        except OSError as exc:
            if exc.errno in _NO_CLONE:
                break  # The provider still downloads its missing files normally.
        except (KeyError, TypeError, ValueError, RecursionError, AttributeError):
            continue
    return shared
