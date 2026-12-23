# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import hashlib
import io
import stat
from pathlib import Path
from urllib.request import Request
from zipfile import ZipFile, ZipInfo

import pytest

from steamzero.adapters import minecraft_bedrock_server_runtime as runtime
from steamzero.core import fs, net, safezip
from steamzero.core.errors import SteamZeroError

_ELF = b"\x7fELF\x02\x01\x01" + b"\x00" * 11 + b"\x3e\x00"


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(runtime.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(runtime.platform, "system", lambda: "Linux")
    monkeypatch.setattr(
        runtime, "_LIMITS", safezip.SafeZipLimits(max_total_bytes=4096, max_entry_bytes=2048)
    )


def _archive(tmp_path: Path, *, unsafe: str = "") -> Path:
    archive = tmp_path / "bedrock.zip"
    with ZipFile(archive, "w") as package:
        package.writestr("bedrock_server", _ELF)
        package.writestr("server.properties", "server-name=Minecraft\n")
        package.writestr("behavior_packs/vanilla/manifest.json", "{}")
        if unsafe == "escape":
            package.writestr("../outside", "escape")
        if unsafe == "link":
            link = ZipInfo("resource_packs")
            link.create_system = 3
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            package.writestr(link, "outside")
    return archive


def _pin(archive: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    monkeypatch.setattr(runtime, "PACKAGE", runtime.BedrockPackage("1.26.66.1", digest))


def test_prepares_verified_files_and_keeps_cached_package_after_failed_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = _archive(tmp_path)
    _pin(archive, monkeypatch)
    cancel = net.CancellationToken()
    with pytest.raises(SteamZeroError, match="licença"):
        runtime.prepare_package(cancel, accept_license=False, archive=archive)
    target = runtime.prepare_package(cancel, accept_license=True, archive=archive)
    assert (target / "bedrock_server").read_bytes() == _ELF
    assert (target / "bedrock_server").stat().st_mode & 0o777 == 0o500
    assert (target / "server.properties").stat().st_mode & 0o777 == 0o400
    assert (target / "behavior_packs/vanilla/manifest.json").read_text() == "{}"
    assert runtime.prepare_package(cancel, accept_license=True) == target
    with pytest.raises(SteamZeroError, match="ZIP do servidor Bedrock não pôde ser aberto"):
        runtime.prepare_package(cancel, accept_license=True, archive=tmp_path / "missing.zip")
    archive.write_bytes(b"invalid")
    with pytest.raises(SteamZeroError, match="SHA-256"):
        runtime.prepare_package(cancel, accept_license=True, archive=archive)
    assert runtime.prepare_package(cancel, accept_license=True) == target
    source_receipt = target.parent / f".{runtime.PACKAGE.sha256}.source"
    assert set(target.parent.iterdir()) == {target, source_receipt}
    assert stat.S_IMODE(source_receipt.stat().st_mode) == 0o400
    assert source_receipt.read_text() == str(archive)


def test_reselecting_verified_zip_rechecks_its_digest_without_extracting_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = _archive(tmp_path)
    original = archive.read_bytes()
    _pin(archive, monkeypatch)
    cancel = net.CancellationToken()
    target = runtime.prepare_package(cancel, accept_license=True, archive=archive)
    original_tree = target.stat().st_ino
    monkeypatch.setattr(fs, "free_space", lambda _: 0)
    monkeypatch.setattr(
        safezip, "extract_runtime_tree", lambda *_args, **_kwargs: pytest.fail("extração repetida")
    )
    monkeypatch.setattr(runtime, "_download", lambda *_: pytest.fail("download repetido"))

    assert runtime.prepare_package(cancel, accept_license=True, archive=archive) == target
    assert target.stat().st_ino == original_tree
    assert archive.read_bytes() == original

    archive.write_bytes(b"ZIP incorreto")
    with pytest.raises(SteamZeroError, match="SHA-256"):
        runtime.prepare_package(cancel, accept_license=True, archive=archive)
    assert runtime.prepare_package(cancel, accept_license=True) == target
    assert target.stat().st_ino == original_tree


@pytest.mark.parametrize("damage", ["removed", "modified", "symlink"])
def test_rebuilds_cached_bedrock_when_a_pack_file_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    archive = _archive(tmp_path)
    _pin(archive, monkeypatch)
    target = runtime.prepare_package(net.CancellationToken(), accept_license=True, archive=archive)
    pack = target / "behavior_packs/vanilla/manifest.json"
    if damage == "modified":
        pack.chmod(0o600)
        pack.write_bytes(b"[]")
        pack.chmod(0o400)
    else:
        pack.unlink()
        if damage == "symlink":
            pack.symlink_to(target / "server.properties")

    monkeypatch.setattr(runtime, "_download", lambda *_: pytest.fail("o ZIP local ainda existe"))
    original = archive.read_bytes()
    assert runtime.prepare_package(net.CancellationToken(), accept_license=True) == target
    assert not pack.is_symlink() and pack.read_bytes() == b"{}"
    assert runtime.prepare_package(net.CancellationToken(), accept_license=True) == target
    assert archive.read_bytes() == original


@pytest.mark.parametrize("source_state", ["removed", "changed", "empty"])
def test_bedrock_falls_back_when_a_remembered_zip_is_unusable(
    source_state: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = _archive(tmp_path)
    original = archive.read_bytes()
    _pin(archive, monkeypatch)
    cancel = net.CancellationToken()
    target = runtime.prepare_package(cancel, accept_license=True, archive=archive)
    pack = target / "behavior_packs/vanilla/manifest.json"
    pack.unlink()
    if source_state == "removed":
        archive.unlink()
    else:
        archive.write_bytes(b"arquivo diferente" if source_state == "changed" else b"")
    seen = []

    def downloaded(cache: Path, _cancel) -> tuple[Path, bool]:
        seen.append(cache)
        path = cache / f"{runtime.PACKAGE.sha256}.partial"
        fs.write_atomic(path, original)
        return path, False

    monkeypatch.setattr(runtime, "_download", downloaded)
    assert runtime.prepare_package(cancel, accept_license=True) == target
    assert seen == [target.parent]
    assert pack.read_bytes() == b"{}"
    if source_state == "changed":
        assert archive.read_bytes() == b"arquivo diferente"
    elif source_state == "empty":
        assert archive.read_bytes() == b""


def test_cached_bedrock_accepts_receipt_from_earlier_versions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = _archive(tmp_path)
    _pin(archive, monkeypatch)
    target = runtime.prepare_package(net.CancellationToken(), accept_license=True, archive=archive)
    receipt = target / ".binary.sha256"
    binary_digest = hashlib.sha256(_ELF).hexdigest()
    fs.write_atomic_text(receipt, binary_digest + "\n", mode=0o400)
    monkeypatch.setattr(runtime, "_download", lambda *_: pytest.fail("download inesperado"))
    assert runtime.prepare_package(net.CancellationToken(), accept_license=True) == target
    assert receipt.read_text() == binary_digest + "\n"
    assert (
        runtime.prepare_package(net.CancellationToken(), accept_license=True, archive=archive)
        == target
    )
    assert len(receipt.read_text().splitlines()) == 2


def test_local_zip_replaces_an_interrupted_download_and_cleanup_can_be_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = _archive(tmp_path)
    body = archive.read_bytes()
    _pin(archive, monkeypatch)
    cache = tmp_path / "data/steamzero/minecraft-bedrock-server"
    cache.mkdir(parents=True, mode=0o700)
    partial = cache / f"{runtime.PACKAGE.sha256}.partial"
    prefix = body[: len(body) // 2]
    fs.write_atomic(partial, prefix)
    monkeypatch.setattr(net, "HttpClient", lambda: pytest.fail("não deve acessar a rede"))
    invalid = tmp_path / "invalid.zip"
    invalid.write_bytes(b"invalid")
    with pytest.raises(SteamZeroError, match="SHA-256"):
        runtime.prepare_package(net.CancellationToken(), accept_license=True, archive=invalid)
    assert partial.read_bytes() == prefix

    def fail_cleanup(path: Path) -> None:
        assert path == partial
        raise PermissionError("limpeza temporariamente indisponível")

    with monkeypatch.context() as failed_cleanup:
        failed_cleanup.setattr(fs, "remove_file", fail_cleanup)
        prepared = runtime.prepare_package(
            net.CancellationToken(), accept_license=True, archive=archive
        )
    assert (prepared / "bedrock_server").read_bytes() == _ELF
    assert partial.read_bytes() == prefix and archive.read_bytes() == body
    assert runtime.prepare_package(net.CancellationToken(), accept_license=True) == prepared
    assert not partial.exists() and archive.read_bytes() == body


@pytest.mark.parametrize("unsafe", ["escape", "link"])
def test_rejects_unsafe_archive_even_if_the_digest_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unsafe: str
) -> None:
    archive = _archive(tmp_path, unsafe=unsafe)
    _pin(archive, monkeypatch)
    with pytest.raises(SteamZeroError) as error:
        runtime.prepare_package(net.CancellationToken(), accept_license=True, archive=archive)
    assert error.value.code == "E-CONTENT-UNSAFE-PATH"
    cache = tmp_path / "data/steamzero/minecraft-bedrock-server"
    assert list(cache.iterdir()) == []


@pytest.mark.parametrize("staged_state", ["valid-prefix", "corrupt-prefix", "corrupt-complete"])
def test_automatic_preparation_recovers_the_pinned_release(
    staged_state: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = _archive(tmp_path)
    _pin(archive, monkeypatch)
    body = archive.read_bytes()
    mid = len(body) // 2
    cache = tmp_path / "data/steamzero/minecraft-bedrock-server"
    cache.mkdir(parents=True, mode=0o700)
    partial = cache / f"{runtime.PACKAGE.sha256}.partial"
    partial.touch(mode=0o600)
    staged = (
        body[:mid]
        if staged_state == "valid-prefix"
        else b"x" * (mid if staged_state == "corrupt-prefix" else len(body))
    )
    partial.write_bytes(staged)
    ranges = []

    class Response(io.BytesIO):
        status = 206

        def __init__(self, start: int, end: int) -> None:
            chunk = body[start : end + 1]
            super().__init__(chunk)
            self.headers = {
                "Content-Length": str(len(chunk)),
                "Content-Range": f"bytes {start}-{end}/{len(body)}",
            }

        def geturl(self) -> str:
            return runtime.PACKAGE.url

    def transport(request: Request, timeout: float) -> Response | net.FakeResponse:
        requested = request.get_header("Range")
        ranges.append(requested)
        if requested == "bytes=0-0":
            return Response(0, 0)
        if requested == f"bytes={mid}-":
            return Response(mid, len(body) - 1)
        if requested is None:
            return net.FakeResponse(
                body, runtime.PACKAGE.url, headers={"Content-Length": str(len(body))}
            )
        pytest.fail(f"Range inesperado: {requested}")

    client = net.HttpClient(transport=transport)
    monkeypatch.setattr(net, "HttpClient", lambda: client)
    if staged_state == "valid-prefix":
        monkeypatch.setattr(
            fs, "free_space", lambda _: runtime._LIMITS.max_total_bytes + len(body) - mid
        )
    prepared = runtime.prepare_package(net.CancellationToken(), accept_license=True)
    expected = {
        "valid-prefix": ["bytes=0-0", f"bytes={mid}-"],
        "corrupt-prefix": ["bytes=0-0", f"bytes={mid}-", "bytes=0-0", None],
        "corrupt-complete": ["bytes=0-0", None],
    }
    assert ranges == expected[staged_state]
    assert not partial.exists()
    assert (prepared / "bedrock_server").read_bytes() == _ELF


@pytest.mark.parametrize("above_download_limit", [False, True])
def test_completed_bedrock_zip_can_be_prepared_without_a_network_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, above_download_limit: bool
) -> None:
    archive = _archive(tmp_path)
    _pin(archive, monkeypatch)
    cache = tmp_path / "data/steamzero/minecraft-bedrock-server"
    cache.mkdir(parents=True, mode=0o700)
    staged = cache / f"{runtime.PACKAGE.sha256}.partial"
    staged.touch(mode=0o600)
    staged.write_bytes(archive.read_bytes())
    if above_download_limit:
        monkeypatch.setattr(runtime, "_DOWNLOAD_LIMIT", staged.stat().st_size - 1)

    def unexpected_network(*_args, **_kwargs):
        pytest.fail("o ZIP completo deve ser reaproveitado sem consultar a rede")

    monkeypatch.setattr(net, "HttpClient", unexpected_network)
    cancel = net.CancellationToken()
    with pytest.raises(SteamZeroError, match="licença"):
        runtime.prepare_package(cancel, accept_license=False)
    assert staged.exists()
    prepared = runtime.prepare_package(cancel, accept_license=True)
    assert (prepared / "bedrock_server").read_bytes() == _ELF
    assert not staged.exists()
    assert runtime.prepare_package(cancel, accept_license=True) == prepared


def test_oversized_official_package_requests_a_local_zip_after_header_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    probe = net.FakeResponse(
        b"P",
        runtime.PACKAGE.url,
        status=206,
        headers={"Content-Length": "1", "Content-Range": "bytes 0-0/98095547"},
    )
    transport = net.FakeTransport([probe])
    client = net.HttpClient(transport=transport)
    monkeypatch.setattr(net, "HttpClient", lambda: client)
    cache = tmp_path / "data/steamzero/minecraft-bedrock-server"
    cache.mkdir(parents=True, mode=0o700)
    partial = cache / f"{runtime.PACKAGE.sha256}.partial"
    fs.write_atomic(partial, b"unfinished")
    with pytest.raises(SteamZeroError, match="Use o ZIP oficial") as error:
        runtime.prepare_package(net.CancellationToken(), accept_license=True)
    assert error.value.code == "E-NET-CONTENT-LIMIT"
    assert len(transport.requests) == 1
    assert transport.requests[0][2]["Range"] == "bytes=0-0"
    assert partial.read_bytes() == b"unfinished"
