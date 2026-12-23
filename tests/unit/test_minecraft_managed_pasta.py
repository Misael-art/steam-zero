# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import hashlib
import io
import shutil
import tarfile
from pathlib import Path

import pytest

from steamzero.adapters import minecraft_managed_pasta as managed
from steamzero.core import net
from steamzero.core.errors import SteamZeroError

_FIXTURE = (
    b"#!/bin/sh\necho --config-net --no-map-gw --dns-forward "
    b"--tcp-ports --tcp-ns --udp-ports --udp-ns\n"
)


def test_managed_pasta_falls_back_to_arch_archive_and_reuses_verified_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tools = shutil.which
    if tools("bsdtar") is None and tools("tar") is None:
        pytest.skip("tar indisponível")
    monkeypatch.setattr(shutil, "which", lambda name: None if name == "pasta" else tools(name))
    monkeypatch.setattr(managed.platform, "system", lambda: "Linux")
    monkeypatch.setattr(managed.platform, "machine", lambda: "x86_64")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w") as bundle:
        member = tarfile.TarInfo("usr/bin/passt")
        member.size = len(_FIXTURE)
        bundle.addfile(member, io.BytesIO(_FIXTURE))
    artifact = archive.getvalue()
    monkeypatch.setattr(managed, "_SIZE", len(artifact))
    monkeypatch.setattr(managed, "_ARCHIVE_DIGEST", hashlib.sha256(artifact).hexdigest())
    monkeypatch.setattr(managed, "_BINARY_DIGEST", hashlib.sha256(_FIXTURE).hexdigest())
    requests = []

    def download(_client, url, target, *, size, policy, cancel):
        requests.append(url)
        assert size == len(artifact) and policy.max_bytes == size
        if len(requests) == 1:
            raise net.NetworkFailure("E-NET-HTTP", "HTTP 404", status=404)
        target.write_bytes(artifact if len(requests) == 2 else b"corrupt")

    monkeypatch.setattr(net.HttpClient, "download_resumable", download)
    cancel = net.CancellationToken()
    pasta = Path(managed.resolve_pasta(cancel))
    assert pasta.read_bytes() == _FIXTURE
    assert pasta.stat().st_mode & 0o777 == 0o500
    assert managed.resolve_pasta(cancel) == str(pasta)
    assert requests == [
        f"{managed._MIRROR}/{managed._ARCHIVE}",
        f"{managed._ARCHIVE_MIRROR}/{managed._ARCHIVE}",
    ]
    pasta.chmod(0o700)
    with pytest.raises(SteamZeroError, match="checksum"):
        managed.resolve_pasta(cancel)
    assert pasta.read_bytes() == _FIXTURE
    assert not (pasta.parent / "package.partial").exists()


def test_compatible_system_pasta_precedes_the_private_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    system = tmp_path / "pasta"
    system.write_bytes(_FIXTURE)
    system.chmod(0o500)
    monkeypatch.setattr(shutil, "which", lambda _: str(system))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    assert managed.resolve_pasta(net.CancellationToken()) == str(system)
    assert not (tmp_path / "data").exists()
