# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import errno
import os
import subprocess
import sys
from pathlib import Path

import pytest

from steamzero.adapters import minecraft_world_snapshot as snapshots
from steamzero.adapters.minecraft_world_snapshot import import_world
from steamzero.core import fs, net
from steamzero.core.errors import SteamZeroError


@pytest.mark.parametrize("lock_method", ["lockf", "flock"])
def test_world_snapshot_refuses_a_held_session_lock_and_copies_after_release(
    tmp_path: Path,
    lock_method: str,
) -> None:
    source = tmp_path / "profile" / "world"
    source.mkdir(parents=True)
    (source / "level.dat").write_bytes(b"world seed")
    region = source / "region"
    region.mkdir()
    (region / "r.0.0.mca").write_bytes(b"original terrain")
    lock = source / "session.lock"
    lock.write_bytes(b"locked")
    target = tmp_path / "shared"

    holder = subprocess.Popen(
        [
            sys.executable,
            "-u",
            "-c",
            "import fcntl,sys; f=open(sys.argv[1], 'r+b'); "
            "getattr(fcntl, sys.argv[2])(f, fcntl.LOCK_EX); print('ready'); sys.stdin.read()",
            str(lock),
            lock_method,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    try:
        assert holder.stdout is not None and holder.stdout.readline() == b"ready\n"
        with pytest.raises(SteamZeroError, match="Feche o mundo original"):
            import_world(source.parent, source, target, net.CancellationToken())
        assert not target.exists()
    finally:
        holder.communicate(timeout=3)

    import_world(source.parent, source, target, net.CancellationToken())
    assert not (target / "session.lock").exists()
    assert (target / "level.dat").read_bytes() == b"world seed"
    (target / "region" / "r.0.0.mca").write_bytes(b"shared terrain")
    assert (region / "r.0.0.mca").read_bytes() == b"original terrain"
    assert lock.read_bytes() == b"locked"


@pytest.mark.parametrize("bedrock", [False, True])
def test_rejected_second_import_keeps_the_world_locked_until_the_first_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bedrock: bool
) -> None:
    source = tmp_path / "profile" / "world"
    source.mkdir(parents=True)
    (source / "level.dat").write_bytes(b"world seed")
    lock = source / "session.lock"
    if bedrock:
        database = source / "db"
        database.mkdir()
        (database / "CURRENT").write_bytes(b"MANIFEST-000007\n")
        (database / "MANIFEST-000007").write_bytes(b"manifest")
        lock = database / "LOCK"
    lock.touch()
    target, rejected = tmp_path / "shared", tmp_path / "rejected"
    copy_directory = snapshots._copy_directory

    def try_provider_lock() -> int:
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import errno,fcntl,sys\n"
                "with open(sys.argv[1], 'r+b') as lock:\n"
                "    try:\n"
                "        fcntl.lockf(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
                "    except OSError as exc:\n"
                "        if exc.errno not in {errno.EACCES, errno.EAGAIN}: raise\n"
                "        sys.exit(75)\n",
                str(lock),
            ],
            check=False,
            timeout=3,
        )
        return result.returncode

    def copy_with_concurrent_request(*args, **kwargs) -> None:
        if kwargs["depth"] == 0:
            assert try_provider_lock() == 75
            with pytest.raises(SteamZeroError, match="Feche o mundo original"):
                import_world(
                    source.parent, source, rejected, net.CancellationToken(), bedrock=bedrock
                )
            assert try_provider_lock() == 75
        copy_directory(*args, **kwargs)

    monkeypatch.setattr(snapshots, "_copy_directory", copy_with_concurrent_request)
    import_world(source.parent, source, target, net.CancellationToken(), bedrock=bedrock)
    assert try_provider_lock() == 0
    assert (target / "level.dat").read_bytes() == b"world seed"
    assert not rejected.exists()


@pytest.mark.parametrize("link_kind", ["symlink", "hardlink"])
def test_world_snapshot_never_publishes_partial_or_linked_content(
    tmp_path: Path, link_kind: str
) -> None:
    source = tmp_path / "profile" / "world"
    source.mkdir(parents=True)
    (source / "level.dat").write_bytes(b"world seed")
    outside = tmp_path / "outside"
    outside.write_bytes(b"outside profile")
    alias = source / "region"
    if link_kind == "hardlink":
        os.link(outside, alias)
    else:
        alias.symlink_to(outside)
    target = tmp_path / "shared"
    with pytest.raises(SteamZeroError, match="arquivo irregular ou link"):
        import_world(source.parent, source, target, net.CancellationToken())
    assert not target.exists() and not list(tmp_path.glob(".importing-world-*"))
    assert outside.read_bytes() == b"outside profile"
    alias.unlink()
    cancel = net.CancellationToken()
    cancel.cancel()
    with pytest.raises(net.NetworkFailure, match="cancelada"):
        import_world(source.parent, source, target, cancel)
    assert not target.exists() and not list(tmp_path.glob(".importing-world-*"))


def test_bedrock_snapshot_validates_leveldb_and_leaves_the_source_openable(tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    source = profile / "source"
    database = source / "db"
    database.mkdir(parents=True)
    (source / "level.dat").write_bytes(b"saved world")
    current = database / "CURRENT"
    current.write_bytes(b"MANIFEST-000007\n")
    lock = database / "LOCK"
    lock.touch()
    shared = tmp_path / "shared"
    with pytest.raises(SteamZeroError, match=r"LevelDB.*incompleto"):
        import_world(profile, source, shared, net.CancellationToken(), bedrock=True)
    assert not shared.exists()

    (database / "MANIFEST-000007").write_bytes(b"manifest")
    import_world(profile, source, shared, net.CancellationToken(), bedrock=True)
    assert (shared / "db" / "CURRENT").read_bytes() == current.read_bytes()
    assert not (shared / "db" / "LOCK").exists()
    assert lock.exists() and (source / "level.dat").read_bytes() == b"saved world"


def test_world_snapshot_falls_back_when_copy_on_write_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = tmp_path / "profile"
    original = profile / "world"
    original.mkdir(parents=True)
    source = original / "level.dat"
    source.write_bytes(b"original")
    destination = tmp_path / "copy"
    attempted: list[str] = []

    def unsupported(_file, _directory, name, **_kwargs):
        attempted.append(name)
        raise OSError(errno.EXDEV, "different filesystems")

    monkeypatch.setattr(fs, "reflink_cache_file", unsupported)
    import_world(profile, original, destination, net.CancellationToken())
    assert attempted == ["level.dat"]
    copied = destination / "level.dat"
    assert copied.read_bytes() == b"original"
    copied.write_bytes(b"new world")
    assert source.read_bytes() == b"original"
