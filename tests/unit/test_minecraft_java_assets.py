# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import errno
import hashlib
import json
import os
from pathlib import Path

import pytest

from steamzero.adapters import minecraft_java_assets
from steamzero.adapters.minecraft_profiles import MinecraftProfiles
from steamzero.core import fs

JAVA = "minecraft-java"


def _sha1(contents: bytes) -> str:
    return hashlib.sha1(contents, usedforsecurity=False).hexdigest()


def _assets(launcher: Path, objects: dict[str, bytes], monkeypatch: pytest.MonkeyPatch) -> Path:
    assets = launcher / "assets"
    index = {
        "objects": {
            f"fixture/{name}": {"hash": _sha1(value), "size": len(value)}
            for name, value in objects.items()
        }
    }
    document = json.dumps(index).encode()
    indexes = assets / "indexes"
    indexes.mkdir(parents=True)
    (indexes / "fixture.json").write_bytes(document)
    monkeypatch.setitem(
        minecraft_java_assets._INDEXES, "26.3", ("fixture.json", len(document), _sha1(document))
    )
    for contents in objects.values():
        digest = _sha1(contents)
        directory = assets / "objects" / digest[:2]
        directory.mkdir(parents=True, exist_ok=True)
        (directory / digest).write_bytes(contents)
    return assets


def test_reuses_only_verified_objects_and_preserves_private_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profiles = MinecraftProfiles(tmp_path / "profiles")
    donor, guest = profiles.create(JAVA), profiles.create(JAVA)
    sound, broken, custom = b"inside the index", b"another official asset", b"guest content"
    original = _assets(
        donor.directory / "launcher",
        {"sound": sound, "broken": broken, "custom": custom},
        monkeypatch,
    )
    shared = guest.directory / "launcher" / "assets"
    for contents, installed in ((broken, b"!" * len(broken)), (custom, b"already private")):
        digest = _sha1(contents)
        if contents == custom:
            path = shared / "objects" / digest[:2] / digest
            path.parent.mkdir(parents=True)
        else:
            path = original / "objects" / digest[:2] / digest
        path.write_bytes(installed)
    (donor.directory / "launcher" / "accounts.json").write_text("private", encoding="utf-8")

    # The isolated runner uses tmpfs, so its clone operation is replaced with a byte snapshot.
    def clone(fd: int, request: int, source: int) -> None:
        assert request == 0x40049409
        os.write(fd, os.pread(source, 4096, 0))
        os.lseek(fd, 0, os.SEEK_SET)

    monkeypatch.setattr(fs.fcntl, "ioctl", clone)
    assert minecraft_java_assets.reuse_java_assets(guest, "26.3", (donor, guest)) == 1
    digest = _sha1(sound)
    cached = shared / "objects" / digest[:2] / digest
    cached.write_bytes(b"updated only in guest")
    assert (original / "objects" / digest[:2] / digest).read_bytes() == sound
    corrupt = _sha1(broken)
    assert not (shared / "objects" / corrupt[:2] / corrupt).exists()
    private = _sha1(custom)
    assert (shared / "objects" / private[:2] / private).read_bytes() == b"already private"
    assert not (guest.directory / "launcher" / "accounts.json").exists()
    assert not list(shared.rglob(".reflink-*"))


def test_recovers_other_verified_java_assets_after_donor_and_file_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profiles = MinecraftProfiles(tmp_path / "profiles")
    other_volume, local, guest = (profiles.create(JAVA) for _ in range(3))
    damaged, same_bucket, later = b"jogo-fixture-4", b"jogo-fixture-20", b"later asset"
    objects = {"damaged": damaged, "same-bucket": same_bucket, "later": later}
    first = _assets(other_volume.directory / "launcher", objects, monkeypatch)
    second = _assets(local.directory / "launcher", objects, monkeypatch)

    def object_path(assets: Path, body: bytes) -> Path:
        digest = _sha1(body)
        return assets / "objects" / digest[:2] / digest

    assert _sha1(damaged)[:2] == _sha1(same_bucket)[:2]
    remote_inodes = {object_path(first, body).stat().st_ino for body in objects.values()}
    damaged_inode = object_path(second, damaged).stat().st_ino
    attempts = []

    def clone(fd: int, request: int, source: int) -> None:
        assert request == 0x40049409
        inode = os.fstat(source).st_ino
        attempts.append(inode)
        if inode in remote_inodes:
            raise OSError(errno.EXDEV, "outro volume")
        if inode == damaged_inode:
            raise OSError(errno.EIO, "arquivo indisponível")
        os.write(fd, os.pread(source, 4096, 0))
        os.lseek(fd, 0, os.SEEK_SET)

    monkeypatch.setattr(fs.fcntl, "ioctl", clone)
    assert minecraft_java_assets.reuse_java_assets(guest, "26.3", (other_volume, local)) == 2
    assert attempts[0] in remote_inodes and attempts.count(damaged_inode) == 1
    recipient = guest.directory / "launcher/assets"
    assert not object_path(recipient, damaged).exists()
    assert object_path(recipient, same_bucket).read_bytes() == same_bucket
    assert object_path(recipient, later).read_bytes() == later
    assert not list(recipient.rglob(".reflink-*"))


def test_shares_only_the_matching_verified_vanilla_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profiles = MinecraftProfiles(tmp_path / "profiles")
    other_volume, corrupt, valid, target = (profiles.create(JAVA) for _ in range(4))
    payload = b"verified vanilla client fixture"
    monkeypatch.setitem(minecraft_java_assets._CLIENTS, "26.3", (len(payload), _sha1(payload)))
    relative = Path("launcher/libraries/com/mojang/minecraft/26.3/minecraft-26.3-client.jar")
    for donor, contents in (
        (other_volume, payload),
        (corrupt, b"X" * len(payload)),
        (valid, payload),
    ):
        path = donor.directory / relative
        path.parent.mkdir(parents=True)
        path.write_bytes(contents)
    (valid.directory / "launcher" / "accounts.json").write_text("private", encoding="utf-8")
    remote_inode = (other_volume.directory / relative).stat().st_ino

    def clone(fd: int, request: int, source: int) -> None:
        assert request == 0x40049409
        if os.fstat(source).st_ino == remote_inode:
            raise OSError(errno.EXDEV, "outro volume")
        os.write(fd, os.pread(source, 4096, 0))
        os.lseek(fd, 0, os.SEEK_SET)

    monkeypatch.setattr(fs.fcntl, "ioctl", clone)
    cached = target.directory / relative
    assert not minecraft_java_assets.reuse_java_client(target, "26.3", (corrupt,))
    assert not cached.exists()
    assert minecraft_java_assets.reuse_java_client(target, "26.3", (other_volume, corrupt, valid))
    assert cached.read_bytes() == payload
    assert not (target.directory / "launcher" / "accounts.json").exists()
    cached.write_bytes(b"guest client cache")
    assert not minecraft_java_assets.reuse_java_client(target, "26.3", (valid,))
    assert cached.read_bytes() == b"guest client cache"
    assert (valid.directory / relative).read_bytes() == payload
    assert not list(cached.parent.glob(".reflink-*"))


def test_unsupported_clone_leaves_the_provider_free_to_fetch_the_object(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profiles = MinecraftProfiles(tmp_path / "profiles")
    donor, guest = profiles.create(JAVA), profiles.create(JAVA)
    _assets(donor.directory / "launcher", {"sound": b"valid asset"}, monkeypatch)

    def unsupported(*_args: object) -> None:
        raise OSError(errno.EOPNOTSUPP, "fixture")

    monkeypatch.setattr(fs.fcntl, "ioctl", unsupported)
    assert minecraft_java_assets.reuse_java_assets(guest, "26.3", (donor,)) == 0
    assert not [path for path in (guest.directory / "launcher/assets").rglob("*") if path.is_file()]


def test_does_not_follow_a_recipient_symlink_to_another_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profiles = MinecraftProfiles(tmp_path / "profiles")
    donor, guest, unrelated = (profiles.create(JAVA) for _ in range(3))
    _assets(donor.directory / "launcher", {"sound": b"valid asset"}, monkeypatch)
    assets = guest.directory / "launcher/assets"
    assets.mkdir()
    outside = unrelated.directory / "launcher/assets"
    outside.mkdir()
    (assets / "objects").symlink_to(outside, target_is_directory=True)
    assert minecraft_java_assets.reuse_java_assets(guest, "26.3", (donor,)) == 0
    assert not list(outside.iterdir())
