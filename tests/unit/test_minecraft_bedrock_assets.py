# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import errno
import os
import struct
from pathlib import Path
from threading import Event

import pytest

from steamzero.adapters import minecraft_bedrock_assets as assets
from steamzero.adapters.minecraft_profiles import MinecraftProfile, MinecraftProfiles
from steamzero.core import fs


def _installed(profile: MinecraftProfile, code: int = 1266601) -> Path:
    versions = profile.directory / ".var/app/io.mrarm.mcpelauncher/data/mcpelauncher/versions"
    active = versions / "1.26.66.1"
    library = active / "lib/x86_64/libminecraftpe.so"
    library.parent.mkdir(parents=True)
    library.write_bytes(b"L" * 8192)
    (active / "assets").mkdir()
    (active / "assets/resource.bin").write_bytes(b"R" * 8192)
    (versions / "versions.ini").write_text(
        f"[1.26.66.1]\nversionName=1.26.66.1\nversionCode={code}\n", encoding="utf-8"
    )
    return active


def test_share_resumes_ranges_of_installed_files_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    profiles = MinecraftProfiles(tmp_path / "profiles")
    source, target, different = (profiles.create("minecraft-bedrock") for _ in range(3))
    first, second = _installed(source), _installed(target)
    _installed(different, code=1266602)
    (first / "assets/only-donor.bin").write_bytes(b"A" * 8192)
    shared = second / "assets/resource.bin"
    library = second / "lib/x86_64/libminecraftpe.so"
    secret = source.directory / "private.bin"
    secret.write_bytes(b"S" * 8192)
    (first / "assets/symlink").symlink_to(secret)
    (second / "assets/symlink").symlink_to(secret)
    monkeypatch.setattr(assets, "_CHUNK", 4096)
    monkeypatch.setattr(assets, "_BUDGET", 8192)
    comparisons = []

    def dedupe(src, request, buffer, mutate):
        assert request == 0xC0189436 and mutate is True
        offset, size, count, _, _ = struct.unpack_from("=QQHHI", buffer)
        dst, dest_offset, _, _, _ = struct.unpack_from("=qQQiI", buffer, 24)
        assert count == 1 and offset == dest_offset and size == 4096
        seen = os.fstat(dst).st_ino
        comparisons.append((seen, offset))
        equal = os.pread(src, size, offset) == os.pread(dst, size, dest_offset)
        struct.pack_into(
            "=qQQiI", buffer, 24, dst, dest_offset, size if equal else 0, int(not equal), 0
        )

    monkeypatch.setattr(fs.fcntl, "ioctl", dedupe)
    assets._reuse(target, (different, source))
    assets._reuse(target, (different, source))
    assets._reuse(target, (different, source))
    assert comparisons == [
        (library.stat().st_ino, 0),
        (shared.stat().st_ino, 0),
        (library.stat().st_ino, 4096),
        (shared.stat().st_ino, 4096),
    ]
    assert not (second / "assets/only-donor.bin").exists()
    assert secret.read_bytes() == b"S" * 8192
    assert second.joinpath("assets/symlink").is_symlink()

    # A private write invalidates the old receipt but is not overwritten.
    private_partial = b"X" * 4096 + b"R" * 4096
    shared.write_bytes(private_partial)
    assets._reuse(target, (source,))
    assert comparisons[-1] == (shared.stat().st_ino, 0)
    assets._reuse(target, (source,))
    assert comparisons[-2:] == [(shared.stat().st_ino, 0), (shared.stat().st_ino, 4096)]
    assert shared.read_bytes() == private_partial
    assert (first / "assets/resource.bin").read_bytes() == b"R" * 8192


def test_unsupported_filesystem_leaves_both_installations_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    profiles = MinecraftProfiles(tmp_path / "profiles")
    source, target = (profiles.create("minecraft-bedrock") for _ in range(2))
    first, second = _installed(source), _installed(target)

    def unsupported(*_args):
        raise OSError(errno.EOPNOTSUPP, "fixture")

    monkeypatch.setattr(fs.fcntl, "ioctl", unsupported)
    assets._reuse(target, (source,))
    assert first.joinpath("assets/resource.bin").read_bytes() == b"R" * 8192
    assert second.joinpath("assets/resource.bin").read_bytes() == b"R" * 8192


def test_incomplete_installation_does_not_prevent_sharing_with_another_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(assets, "_CHUNK", 4096)
    monkeypatch.setattr(assets, "_BUDGET", 24576)
    profiles = MinecraftProfiles(tmp_path / "profiles")
    first, second, recipient = (profiles.create("minecraft-bedrock") for _ in range(3))
    first_tree, second_tree, target = (
        _installed(profile) for profile in (first, second, recipient)
    )
    shared = target / "assets/resource.bin"
    extra = target / "assets/z-extra.bin"
    extra.write_bytes(b"Z" * 8192)
    (second_tree / "assets/z-extra.bin").write_bytes(extra.read_bytes())
    (second_tree / "assets/resource.bin").unlink()
    first_resource = first_tree / "assets/resource.bin"
    second_extra = second_tree / "assets/z-extra.bin"
    comparisons: list[tuple[int, int]] = []

    def deduplicate(source: int, target: int, offset: int, length: int) -> int:
        identity = os.fstat(source).st_ino
        if identity in {first_resource.stat().st_ino, second_extra.stat().st_ino}:
            comparisons.append((identity, offset))
        assert os.pread(source, length, offset) == os.pread(target, length, offset)
        return length

    monkeypatch.setattr(fs, "deduplicate_equal_range", deduplicate)
    assets._reuse(recipient, (first, second))
    assert comparisons == [
        (first_resource.stat().st_ino, 0),
        (first_resource.stat().st_ino, 4096),
        (second_extra.stat().st_ino, 0),
    ]
    assets._reuse(recipient, (first, second))
    assert comparisons[-1] == (second_extra.stat().st_ino, 4096)
    assert len(comparisons) == 4
    assert shared.read_bytes() == first_resource.read_bytes() == b"R" * 8192
    assert extra.read_bytes() == second_extra.read_bytes() == b"Z" * 8192


def test_range_failure_keeps_progress_and_allows_the_next_asset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(assets, "_CHUNK", 4096)
    monkeypatch.setattr(assets, "_BUDGET", 32768)
    profiles = MinecraftProfiles(tmp_path / "profiles")
    source, target = (profiles.create("minecraft-bedrock") for _ in range(2))
    first, second = _installed(source), _installed(target)
    for tree in (first, second):
        tree.joinpath("assets/z-next.bin").write_bytes(b"Z" * 8192)
    resource = second.joinpath("assets/resource.bin")
    later = second.joinpath("assets/z-next.bin")
    resource_inode, later_inode = resource.stat().st_ino, later.stat().st_ino
    attempts: list[tuple[int, int]] = []
    fail = True

    def deduplicate(source: int, target: int, offset: int, length: int) -> int:
        identity = os.fstat(target).st_ino
        if identity in (resource_inode, later_inode):
            attempts.append((identity, offset))
        assert os.pread(source, length, offset) == os.pread(target, length, offset)
        if fail and identity == resource_inode and offset == 4096:
            raise OSError(errno.EIO, "falha transitória durante a comparação")
        return length

    monkeypatch.setattr(fs, "deduplicate_equal_range", deduplicate)
    assets._reuse(target, (source,))
    assert attempts == [
        (resource_inode, 0),
        (resource_inode, 4096),
        (later_inode, 0),
        (later_inode, 4096),
    ]
    fail = False
    attempts.clear()
    assets._reuse(target, (source,))
    assert attempts == [(resource_inode, 4096)]
    assert resource.read_bytes() == b"R" * 8192
    assert later.read_bytes() == b"Z" * 8192


def test_reuse_worker_processes_four_profiles_without_dropping_or_duplicating_requests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profiles = MinecraftProfiles(tmp_path / "profiles")
    first, second, third, fourth = (profiles.create("minecraft-bedrock") for _ in range(4))
    scheduler = assets.BedrockAssetReuse()
    first_started, release = Event(), Event()
    requests: list[tuple[str, tuple[str, ...]]] = []

    def reuse(profile: MinecraftProfile, others: tuple[MinecraftProfile, ...]) -> None:
        requests.append((profile.id, tuple(candidate.id for candidate in others)))
        if profile is first:
            first_started.set()
            if not release.wait(3):
                raise RuntimeError("a fixture não liberou o primeiro perfil")
            raise OSError(errno.EIO, "falha no primeiro perfil")

    monkeypatch.setattr(assets, "_reuse", reuse)
    scheduler.schedule(first, (second,))
    worker = scheduler._worker
    assert worker is not None
    try:
        assert first_started.wait(2)
        scheduler.schedule(second, (first,))
        scheduler.schedule(third, (first,))
        scheduler.schedule(second, (third,))
        scheduler.schedule(fourth, (first, fourth))
        assert scheduler._worker is worker and worker.is_alive()
        assert requests == [(first.id, (second.id,))]
    finally:
        release.set()
        worker.join(3)
    assert not worker.is_alive()
    assert requests == [
        (first.id, (second.id,)),
        (second.id, (third.id,)),
        (third.id, (first.id,)),
        (fourth.id, (first.id,)),
    ]
