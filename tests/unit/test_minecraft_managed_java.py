# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import hashlib
import io
import json
import stat
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from typing import Any

import pytest

from steamzero.adapters import minecraft_managed_java as managed
from steamzero.adapters import minecraft_server_runtime as server
from steamzero.adapters.minecraft_profiles import MinecraftProfiles, profile_command
from steamzero.adapters.minecraft_server_runtime import _java_matches
from steamzero.core import fs, net
from steamzero.core.errors import SteamZeroError


def _archive(java_version: str, *, link: str = "../legal/NOTICE") -> bytes:
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        script = f"#!/bin/sh\nprintf 'openjdk version \"{java_version}\"\\n' >&2\n".encode()
        for name, content, mode in (
            ("runtime/bin/java", script, 0o755),
            ("runtime/legal/NOTICE", b"fixture license", 0o644),
        ):
            entry = tarfile.TarInfo(name)
            entry.size = len(content)
            entry.mode = mode
            archive.addfile(entry, io.BytesIO(content))
        alias = tarfile.TarInfo("runtime/bin/notice")
        alias.type = tarfile.SYMTYPE
        alias.linkname = link
        archive.addfile(alias)
    return output.getvalue()


def _pin(version: str, body: bytes) -> managed._Bundle:
    return managed._Bundle(version, 2, len(body), hashlib.sha256(body).hexdigest())


def _fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(managed.platform, "system", lambda: "Linux")
    monkeypatch.setattr(managed.platform, "machine", lambda: "x86_64")
    return tmp_path / "data" / "steamzero" / "minecraft-java-runtimes" / "25"


def test_profiles_offer_the_same_published_jvm_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    family = _fixture(tmp_path, monkeypatch)
    bundle = _archive("25.0.1")
    pin = _pin("25.0.1", bundle)
    monkeypatch.setitem(managed._BUNDLES, 25, pin)
    family.parent.mkdir(parents=True, mode=0o700)
    family.mkdir(mode=0o700)
    fs.write_atomic(family / f"{pin.sha256}.partial", bundle)
    profiles = MinecraftProfiles()
    first, second = (profiles.create("minecraft-java") for _ in range(2))
    bedrock = profiles.create("minecraft-bedrock")
    prism = ("flatpak", "run", "--user", "org.prismlauncher.PrismLauncher")
    android = ("flatpak", "run", "--user", "io.mrarm.mcpelauncher")
    assert not any("minecraft-java-runtimes" in arg for arg in profile_command(prism, first))
    for profile in (first, second):
        settings = (profile.directory / "launcher/prismlauncher.cfg").read_text()
        line = next(row for row in settings.splitlines() if row.startswith("PinnedJavaPaths="))
        pins = json.loads(json.loads(line.split("=", 1)[1]))
        assert pins["25"] == str(family / pin.sha256 / "bin/java")

    (java,) = managed.prepare_managed_java(25, net.CancellationToken(), probe=_java_matches)
    mount = f"--filesystem={family / pin.sha256}:ro"
    monkeypatch.setenv("PRISMLAUNCHER_JAVA_PATHS", "/opt/previous/bin/java")
    for profile in (first, second):
        command = profile_command(prism, profile)
        assert mount in command
        assert f"--env=PRISMLAUNCHER_JAVA_PATHS=/opt/previous/bin/java:{java}" in command
        assert f"--filesystem={family}:ro" not in command
    assert mount not in profile_command(android, bedrock)

    # An update must not hide the previous runtime before the new one is active.
    update = _archive("25.0.2")
    pending = _pin("25.0.2", update)
    monkeypatch.setitem(managed._BUNDLES, 25, pending)
    fs.write_atomic(family / f"{pending.sha256}.partial", update)
    assert mount in profile_command(prism, first)
    assert managed.cached_managed_java(25, probe=_java_matches) is None

    fs.write_atomic_text(family / pin.sha256 / ".archive.sha256", "0" * 64 + "\n")
    assert mount not in profile_command(prism, first)


@pytest.mark.parametrize(
    "override", [None, "JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS", "_JAVA_OPTIONS"]
)
def test_profiles_use_their_own_flatpak_temp_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, override: str | None
) -> None:
    _fixture(tmp_path, monkeypatch)
    monkeypatch.setenv("JAVA_TOOL_OPTIONS", "-Duser.language=pt")
    for name in ("JDK_JAVA_OPTIONS", "_JAVA_OPTIONS"):
        monkeypatch.delenv(name, raising=False)
    if override is not None:
        monkeypatch.setenv(override, "-Djava.io.tmpdir=/chosen")
    profiles = MinecraftProfiles()
    java = profiles.create("minecraft-java")
    bedrock = profiles.create("minecraft-bedrock")
    java_flags = profile_command(
        ("flatpak", "run", "--user", "org.prismlauncher.PrismLauncher"), java
    )
    bedrock_flags = profile_command(("flatpak", "run", "--user", "io.mrarm.mcpelauncher"), bedrock)
    assert "--env=TMPDIR=/var/tmp" in java_flags and "--env=TMPDIR=/var/tmp" in bedrock_flags
    tool_option = "--env=JAVA_TOOL_OPTIONS=-Djava.io.tmpdir=/var/tmp -Duser.language=pt"
    assert (tool_option in java_flags) == (override is None)
    assert not any(arg.startswith("--env=JAVA_TOOL_OPTIONS=") for arg in bedrock_flags)


@pytest.mark.parametrize(
    ("component", "ref"),
    [
        ("minecraft-java", "org.prismlauncher.PrismLauncher"),
        ("minecraft-bedrock", "io.mrarm.mcpelauncher"),
    ],
)
def test_flatpak_profile_isolates_the_app_runtime_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, component: str, ref: str
) -> None:
    _fixture(tmp_path, monkeypatch)
    runtime = tmp_path / "host-runtime"
    runtime.mkdir(mode=0o700)
    if component == "minecraft-bedrock":
        (runtime / ".flatpak").mkdir(mode=0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    profile = MinecraftProfiles().create(component)
    app_runtime = runtime / ".flatpak" / ref

    command = profile_command(("flatpak", "run", "--user", ref), profile)
    assert command[:10] == (
        "bwrap",
        "--bind",
        "/",
        "/",
        "--dev-bind",
        "/dev",
        "/dev",
        "--tmpfs",
        str(app_runtime),
        "--",
    )
    assert command[10] == "/usr/bin/env"
    assert app_runtime.is_dir()
    assert stat.S_IMODE(app_runtime.parent.stat().st_mode) == (
        0o700 if component == "minecraft-bedrock" else 0o755
    )
    assert stat.S_IMODE(app_runtime.stat().st_mode) == 0o700
    app_runtime.rmdir()
    app_runtime.symlink_to(profile.directory, target_is_directory=True)
    with pytest.raises(SteamZeroError, match="temporário Flatpak indisponível"):
        profile_command(("flatpak", "run", "--user", ref), profile)
    assert app_runtime.is_symlink()


def test_managed_jvm_reuses_verified_runtime_and_rolls_back_a_failed_update(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = _fixture(tmp_path, monkeypatch)
    one, two = _archive("25.0.1"), _archive("25.0.2")
    original, update = _pin("25.0.1", one), _pin("25.0.2", two)
    bodies = {original.url(25): one, update.url(25): two}
    requests: list[str] = []
    offline = False
    corrupt = False

    def download(_client: Any, url: str, stage: Path, **options: Any) -> None:
        requests.append(url)
        assert options["size"] == len(bodies[url])
        if offline:
            stage.write_bytes(bodies[url][:9])
            stage.chmod(0o600)
            raise net.NetworkFailure("E-NET-OFFLINE", "interrompido")
        stage.write_bytes(b"x" * len(bodies[url]) if corrupt else bodies[url])
        stage.chmod(0o600)

    monkeypatch.setattr(net.HttpClient, "download_resumable", download)
    monkeypatch.setattr(server, "system_java", lambda *_: None)
    monkeypatch.setattr(server, "prism_java", lambda *_: None)
    monkeypatch.setitem(managed._BUNDLES, 25, original)
    first = server.server_java(
        25,
        ("/usr/bin/flatpak", "run", "--user", "org.prismlauncher.PrismLauncher"),
        tmp_path / "profile",
        tmp_path / "world",
        tmp_path / "server.jar",
        net.CancellationToken(),
    )
    assert Path(first[0]).parent == cache / original.sha256 / "bin"
    assert stat.S_IMODE(Path(first[0]).stat().st_mode) == 0o500
    assert (Path(first[0]).parent / "notice").read_bytes() == b"fixture license"

    offline = True
    active = cache / "active.sha256"
    active_stamp = active.stat().st_mtime_ns
    with monkeypatch.context() as warmed:
        warmed.setattr(
            server, "prism_java", lambda *_: pytest.fail("deve reutilizar o Java já verificado")
        )
        assert (
            server.server_java(
                25,
                ("/usr/bin/flatpak", "run", "--user", "org.prismlauncher.PrismLauncher"),
                tmp_path / "profile",
                tmp_path / "world",
                tmp_path / "server.jar",
                net.CancellationToken(),
            )
            == first
        )
    assert active.stat().st_mtime_ns == active_stamp
    assert requests == [original.url(25)]
    monkeypatch.setitem(managed._BUNDLES, 25, update)
    assert managed.prepare_managed_java(25, net.CancellationToken(), probe=_java_matches) == first
    assert (cache / f"{update.sha256}.partial").is_file()
    assert (cache / "active.sha256").read_text().strip() == original.sha256
    assert not (cache / update.sha256).exists()

    offline = False
    corrupt = True
    assert managed.prepare_managed_java(25, net.CancellationToken(), probe=_java_matches) == first
    assert requests[-2:] == [update.url(25), update.url(25)]
    assert (cache / "active.sha256").read_text().strip() == original.sha256
    assert not (cache / update.sha256).exists()

    corrupt = False
    second = managed.prepare_managed_java(25, net.CancellationToken(), probe=_java_matches)
    assert Path(second[0]).parent == cache / update.sha256 / "bin"
    assert (cache / "active.sha256").read_text().strip() == update.sha256
    assert Path(first[0]).is_file()
    assert not (cache / f"{update.sha256}.partial").exists()


def test_completed_archive_survives_cancelled_extraction_and_activates_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = _fixture(tmp_path, monkeypatch)
    archive = _archive("25.0.2")
    pin = _pin("25.0.2", archive)
    monkeypatch.setitem(managed._BUNDLES, 25, pin)
    cache.parent.mkdir(mode=0o700, parents=True)
    cache.mkdir(mode=0o700)
    partial = cache / f"{pin.sha256}.partial"
    fs.write_atomic(partial, archive)
    monkeypatch.setattr(
        net.urllib.request, "urlopen", lambda *_args, **_kwargs: pytest.fail("download inesperado")
    )
    cancel = net.CancellationToken()
    extract = managed.safetar.extract_runtime_tree

    def interrupt(archive_path, stage, *, limits, check_cancel):
        def after_first_file():
            if (stage / "bin/java").is_file():
                cancel.cancel()
            check_cancel()

        extract(archive_path, stage, limits=limits, check_cancel=after_first_file)

    with monkeypatch.context() as interrupted:
        interrupted.setattr(managed.safetar, "extract_runtime_tree", interrupt)
        with pytest.raises(net.NetworkFailure) as error:
            managed.prepare_managed_java(25, cancel, probe=_java_matches)
        assert error.value.code == "E-NET-CANCELLED"
    assert partial.read_bytes() == archive
    assert not (cache / "active.sha256").exists() and not (cache / pin.sha256).exists()
    assert not list(cache.glob(".preparando-*"))

    monkeypatch.setattr(fs, "free_space", lambda _: managed._LIMITS.max_total_bytes)
    monkeypatch.setattr(
        net.HttpClient,
        "download_resumable",
        lambda *_args, **_kwargs: pytest.fail("o pacote completo já está no cache"),
    )
    monkeypatch.setattr(server, "system_java", lambda *_: None)
    monkeypatch.setattr(server, "prism_java", lambda *_: None)
    progress = []

    def assert_preparing(archive_path, stage, *, limits, check_cancel):
        assert progress == [(len(archive), len(archive))]
        extract(archive_path, stage, limits=limits, check_cancel=check_cancel)

    monkeypatch.setattr(managed.safetar, "extract_runtime_tree", assert_preparing)
    ready = server.server_java(
        25,
        ("/usr/bin/flatpak", "run", "--user", "org.prismlauncher.PrismLauncher"),
        tmp_path / "profile",
        tmp_path / "world",
        tmp_path / "server.jar",
        net.CancellationToken(),
        progress=lambda current, total: progress.append((current, total)),
    )
    assert Path(ready[0]) == cache / pin.sha256 / "bin/java"
    assert (cache / "active.sha256").read_text().strip() == pin.sha256
    assert not partial.exists()
    assert managed.prepare_managed_java(25, net.CancellationToken(), probe=_java_matches) == ready


def test_cancel_after_publication_keeps_active_marker_and_reuses_verified_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = _fixture(tmp_path, monkeypatch)
    cache.parent.mkdir(mode=0o700, parents=True)
    cache.mkdir(mode=0o700)
    original_body = _archive("25.0.1")
    original = _pin("25.0.1", original_body)
    fs.write_atomic(cache / f"{original.sha256}.partial", original_body)
    monkeypatch.setitem(managed._BUNDLES, 25, original)
    previous = managed.prepare_managed_java(25, net.CancellationToken(), probe=_java_matches)
    active = cache / "active.sha256"
    body = _archive("25.0.2")
    pin = _pin("25.0.2", body)
    monkeypatch.setitem(managed._BUNDLES, 25, pin)
    partial = cache / f"{pin.sha256}.partial"
    fs.write_atomic(partial, body)
    cancel = net.CancellationToken()
    publish = fs.publish_tree

    def publish_and_cancel(staged: Path, target: Path, **kwargs: Any) -> None:
        publish(staged, target, **kwargs)
        cancel.cancel()

    with monkeypatch.context() as interrupted:
        interrupted.setattr(fs, "publish_tree", publish_and_cancel)
        with pytest.raises(net.NetworkFailure, match="E-NET-CANCELLED"):
            managed.prepare_managed_java(25, cancel, probe=_java_matches)
    assert active.read_text() == original.sha256 + "\n"
    assert _java_matches(previous, 25)
    assert (cache / pin.sha256 / "bin/java").is_file()
    assert partial.read_bytes() == body

    def unexpected_install(*_args, **_kwargs):
        pytest.fail("a instalação verificada já existe")

    monkeypatch.setattr(managed, "_install", unexpected_install)
    command = managed.prepare_managed_java(25, net.CancellationToken(), probe=_java_matches)
    assert Path(command[0]) == cache / pin.sha256 / "bin/java"
    assert active.read_text() == pin.sha256 + "\n"
    assert not partial.exists()


def test_java_activation_survives_archive_cleanup_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = _fixture(tmp_path, monkeypatch)
    body = _archive("25.0.2")
    bundle = _pin("25.0.2", body)
    monkeypatch.setitem(managed._BUNDLES, 25, bundle)
    cache.parent.mkdir(mode=0o700, parents=True)
    cache.mkdir(mode=0o700)
    archive = cache / f"{bundle.sha256}.partial"
    fs.write_atomic(archive, body)
    monkeypatch.setattr(
        net.urllib.request, "urlopen", lambda *_args, **_kwargs: pytest.fail("download inesperado")
    )

    def fail_cleanup(path: Path) -> None:
        assert path == archive
        raise PermissionError("limpeza temporariamente indisponível")

    with monkeypatch.context() as failed_cleanup:
        failed_cleanup.setattr(fs, "remove_file", fail_cleanup)
        ready = managed.prepare_managed_java(25, net.CancellationToken(), probe=_java_matches)

    assert Path(ready[0]) == cache / bundle.sha256 / "bin/java"
    assert (cache / "active.sha256").read_text().strip() == bundle.sha256
    assert archive.read_bytes() == body
    assert managed.prepare_managed_java(25, net.CancellationToken(), probe=_java_matches) == ready
    assert not archive.exists()


def test_cancelling_server_preparation_terminates_an_active_java_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    command = tmp_path / "java"
    command.write_text("#!/bin/sh\nexec /usr/bin/sleep 60\n")
    command.chmod(0o700)
    cancel = net.CancellationToken()
    started = Event()
    processes = []
    spawn = server.spawn_supervised

    def observe_spawn(argv, **options):
        assert argv == (str(command), "-version")
        child = spawn(argv, **options)
        processes.append(child)
        started.set()
        return child

    monkeypatch.setattr(server.shutil, "which", lambda _: str(command))
    monkeypatch.setattr(server, "spawn_supervised", observe_spawn)
    monkeypatch.setattr(
        server, "prism_java", lambda *_: pytest.fail("não deve sondar Prism após cancelar")
    )
    monkeypatch.setattr(
        server, "prepare_managed_java", lambda *_, **__: pytest.fail("não deve baixar Java")
    )
    with ThreadPoolExecutor(max_workers=1) as executor:
        result = executor.submit(
            server.server_java,
            25,
            ("/usr/bin/flatpak", "run", "--user", "org.prismlauncher.PrismLauncher"),
            tmp_path / "profile",
            tmp_path / "world",
            tmp_path / "server.jar",
            cancel,
        )
        try:
            assert started.wait(2)
            assert processes[0].poll() is None
        finally:
            cancel.cancel()
        with pytest.raises(net.NetworkFailure) as error:
            result.result(timeout=2)
    assert error.value.code == "E-NET-CANCELLED"
    assert len(processes) == 1 and processes[0].poll() is not None


def test_partial_java_download_resumes_with_space_for_only_the_remaining_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = _fixture(tmp_path, monkeypatch)
    archive = _archive("25.0.2")
    pin = _pin("25.0.2", archive)
    monkeypatch.setitem(managed._BUNDLES, 25, pin)
    cache.parent.mkdir(mode=0o700, parents=True)
    cache.mkdir(mode=0o700)
    partial = cache / f"{pin.sha256}.partial"
    offset = len(archive) // 2
    fs.write_atomic(partial, archive[:offset])
    monkeypatch.setattr(
        fs, "free_space", lambda _: managed._LIMITS.max_total_bytes + len(archive) - offset
    )
    transfers = []

    def resume(_client, url, stage, **_kwargs):
        assert stage.read_bytes() == archive[:offset]
        transfers.append(url)
        with stage.open("ab") as output:
            output.write(archive[offset:])

    monkeypatch.setattr(net.HttpClient, "download_resumable", resume)
    command = managed.prepare_managed_java(25, net.CancellationToken(), probe=_java_matches)
    assert transfers == [pin.url(25)] and not partial.exists()
    assert Path(command[0]).parent == cache / pin.sha256 / "bin"


def test_existing_corrupt_java_download_is_replaced_in_one_preparation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = _fixture(tmp_path, monkeypatch)
    archive = _archive("25.0.2")
    pin = _pin("25.0.2", archive)
    monkeypatch.setitem(managed._BUNDLES, 25, pin)
    cache.parent.mkdir(mode=0o700, parents=True)
    cache.mkdir(mode=0o700)
    partial = cache / f"{pin.sha256}.partial"
    fs.write_atomic(partial, b"x" * len(archive))
    requested = []

    def download(request, _timeout):
        requested.append(request.get_header("Range"))
        return net.FakeResponse(archive, pin.url(25), headers={"Content-Length": str(len(archive))})

    client = net.HttpClient(transport=download)
    monkeypatch.setattr(net, "HttpClient", lambda: client)
    progress = []
    command = managed.prepare_managed_java(
        25,
        net.CancellationToken(),
        probe=_java_matches,
        progress=lambda current, total: progress.append((current, total)),
    )
    assert requested == [None]
    assert progress[0] == (len(archive), len(archive))
    assert (0, len(archive)) in progress[1:]
    assert progress[-1] == (len(archive), len(archive))
    assert Path(command[0]).parent == cache / pin.sha256 / "bin"
    assert (cache / "active.sha256").read_text().strip() == pin.sha256
    assert not partial.exists()


@pytest.mark.parametrize("failure", ["digest", "smoke", "escape"])
def test_unverified_jvm_never_activates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    cache = _fixture(tmp_path, monkeypatch)
    script_version = "21.0.2" if failure == "smoke" else "25.0.2"
    link = "../../escaped" if failure == "escape" else "../legal/NOTICE"
    archive = _archive(script_version, link=link)
    pin = _pin("25.0.2", archive)
    monkeypatch.setitem(managed._BUNDLES, 25, pin)

    def download(_client: Any, _url: str, stage: Path, **_options: Any) -> None:
        stage.write_bytes(archive if failure != "digest" else b"changed")
        stage.chmod(0o600)

    monkeypatch.setattr(net.HttpClient, "download_resumable", download)
    with pytest.raises(SteamZeroError):
        managed.prepare_managed_java(25, net.CancellationToken(), probe=_java_matches)
    assert not (cache / pin.sha256).exists()
    assert not (cache / "active.sha256").exists()
    assert not list(cache.glob(".preparando-*"))
