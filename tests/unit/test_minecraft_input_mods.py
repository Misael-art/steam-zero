# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import hashlib
import stat
from pathlib import Path
from zipfile import ZipFile

import pytest

from steamzero.adapters import minecraft_input_mods as input_mods
from steamzero.core.errors import SteamZeroError


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[input_mods._Artifact, bytes]:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache with spaces"))
    monkeypatch.delenv("JDK_JAVA_OPTIONS", raising=False)
    data = b"test JAR contents"
    artifact = input_mods._Artifact(
        "touchcontroller", "test/input_mods.jar", len(data), hashlib.sha512(data).hexdigest()
    )
    monkeypatch.setitem(input_mods._PACKAGES, "26.3", (artifact,))
    return artifact, data


def test_only_verified_files_are_exposed_read_only_and_reused(
    monkeypatch: pytest.MonkeyPatch, package: tuple[input_mods._Artifact, bytes]
) -> None:
    artifact, data = package
    requests = []
    monkeypatch.setenv("JDK_JAVA_OPTIONS", "-Dexisting=value")

    def download(
        _client: input_mods.net.HttpClient, url: str, stage: Path, **options: object
    ) -> None:
        requests.append(url)
        assert options["size"] == len(data)
        stage.write_bytes(data)
        stage.chmod(0o600)

    monkeypatch.setattr(input_mods.net.HttpClient, "download_resumable", download)
    with pytest.raises(SteamZeroError, match="precisam ser preparados"):
        input_mods.managed_input_flags("26.3", frozenset(), mode="touch", download=False)
    assert requests == []

    mount, environment = input_mods.managed_input_flags("26.3", frozenset(), mode="touch")
    jar = Path(mount.removeprefix("--filesystem=").removesuffix(":ro"))
    assert mount == f"--filesystem={jar}:ro"
    assert jar.name == "touchcontroller.jar" and jar.read_bytes() == data
    assert stat.S_IMODE(jar.stat().st_mode) == 0o400
    assert environment == f'--env=JDK_JAVA_OPTIONS=-Dexisting=value "-Dfabric.addMods={jar}"'
    assert input_mods.managed_input_flags("26.3", frozenset(), mode="touch", download=False) == (
        mount,
        environment,
    )
    assert input_mods.managed_input_flags("26.3", frozenset(), mode="touch") == (mount, environment)
    assert (
        input_mods.managed_input_flags("26.3", frozenset({"touchcontroller"}), mode="touch") == ()
    )
    assert requests == [artifact.url]


def test_download_resumes_and_bad_hash_leaves_no_published_jar(
    monkeypatch: pytest.MonkeyPatch, package: tuple[input_mods._Artifact, bytes]
) -> None:
    artifact, data = package
    stages: list[Path] = []

    def download(
        _client: input_mods.net.HttpClient, _url: str, stage: Path, **_options: object
    ) -> None:
        stages.append(stage)
        match len(stages):
            case 1:
                stage.write_bytes(data[:3])
                stage.chmod(0o600)
                raise input_mods.net.NetworkFailure("E-NET-OFFLINE", "fixture", retryable=True)
            case 2:
                assert stage.read_bytes() == data[:3]
                stage.write_bytes(b"?" * len(data))
            case 3:
                assert not stage.exists()
                stage.write_bytes(data)
                stage.chmod(0o600)

    monkeypatch.setattr(input_mods.net.HttpClient, "download_resumable", download)
    with pytest.raises(SteamZeroError) as offline:
        input_mods.managed_input_flags("26.3", frozenset(), mode="touch")
    assert offline.value.code == "E-NET-OFFLINE" and stages[0].read_bytes() == data[:3]
    with pytest.raises(SteamZeroError) as corrupt:
        input_mods.managed_input_flags("26.3", frozenset(), mode="touch")
    assert corrupt.value.code == "E-SUPPLY-CHECKSUM"
    assert not stages[0].exists() and not (stages[0].parent / "touchcontroller.jar").exists()
    assert input_mods.managed_input_flags("26.3", frozenset(), mode="touch")
    assert stages == [stages[0]] * 3 and stages[0].parent.name == artifact.sha512


def test_interrupted_control_download_retries_with_range_in_the_same_request(
    monkeypatch: pytest.MonkeyPatch, package: tuple[input_mods._Artifact, bytes]
) -> None:
    artifact, data = package
    transport = input_mods.net.FakeTransport(
        (
            input_mods.net.FakeResponse(data[:3], artifact.url),
            input_mods.net.FakeResponse(
                data[3:],
                artifact.url,
                status=206,
                headers={"Content-Range": f"bytes 3-{len(data) - 1}/{len(data)}"},
            ),
        )
    )
    client = input_mods.net.HttpClient(transport=transport, sleep=lambda _: None)
    monkeypatch.setattr(input_mods.net, "HttpClient", lambda: client)

    mount, _ = input_mods.managed_input_flags("26.3", frozenset(), mode="touch")
    assert "Range" not in transport.requests[0][2]
    assert transport.requests[1][2]["Range"] == "bytes=3-"
    jar = Path(mount.removeprefix("--filesystem=").removesuffix(":ro"))
    assert jar.read_bytes() == data


def test_supported_loader_and_release_are_based_on_pinned_artifacts() -> None:
    assert input_mods.managed_input_supported("26.2", "0.19.5")
    assert input_mods.managed_input_supported("26.3", "0.20.0")
    assert not input_mods.managed_input_supported("26.2", "0.18.4")
    assert not input_mods.managed_input_supported("26.1", "0.20.0")
    assert not input_mods.managed_input_supported(None, "0.20.0")
    assert [item.mod for item in input_mods._PACKAGES["26.2"]] == [
        "touchcontroller",
        "fabric-api",
        "fabric-language-kotlin",
        "blazesdl",
    ]
    assert [item.mod for item in input_mods._PACKAGES["26.3"]] == [
        "touchcontroller",
        "fabric-api",
        "fabric-language-kotlin",
    ]


def test_gamepad_reuses_provider_dependencies_and_shares_the_fabric_api_pin(
    monkeypatch: pytest.MonkeyPatch, package: tuple[input_mods._Artifact, bytes]
) -> None:
    assert input_mods._GAMEPAD_PACKAGES["26.2"][-1] in input_mods._PACKAGES["26.2"]
    artifact, data = package
    controller = input_mods._Artifact(
        "controlify", artifact.location, artifact.size, artifact.sha512
    )
    packages = input_mods._GAMEPAD_PACKAGES["26.2"]
    monkeypatch.setitem(input_mods._GAMEPAD_PACKAGES, "26.2", (controller, *packages[1:]))
    requests = []

    def download(
        _client: input_mods.net.HttpClient, url: str, stage: Path, **_options: object
    ) -> None:
        requests.append(url)
        stage.write_bytes(data)
        stage.chmod(0o600)

    monkeypatch.setattr(input_mods.net.HttpClient, "download_resumable", download)
    installed = frozenset({"yet_another_config_lib_v3", "fabric-api"})
    flags = input_mods.managed_input_flags("26.2", installed, mode="gamepad")
    assert requests == [controller.url]
    assert len(flags) == 2 and flags[0].endswith("/controlify.jar:ro")
    assert input_mods.managed_input_flags("26.2", installed | {"controlify"}, mode="gamepad") == ()


def test_live_touch_and_gamepad_share_one_fabric_api_mount(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("JDK_JAVA_OPTIONS", raising=False)
    prepared: list[str] = []

    def cache(directory: Path, artifact: input_mods._Artifact, *, download: bool) -> Path:
        assert not download
        prepared.append(artifact.mod)
        return directory / f"{artifact.mod}.jar"

    monkeypatch.setattr(input_mods, "_prepare_artifact", cache)
    companion = tmp_path / "touch-bridge.jar"
    flags = input_mods.managed_input_flags(
        "26.3", frozenset(), mode="gamepad", download=False, bridge=companion
    )
    assert prepared.count("fabric-api") == 1
    assert set(prepared) == {
        "controlify",
        "touchcontroller",
        "fabric-api",
        "yet_another_config_lib_v3",
        "fabric-language-kotlin",
    }
    assert flags[-2] == f"--filesystem={companion}:ro"
    assert sum(flag.startswith("--env=JDK_JAVA_OPTIONS=") for flag in flags) == 1
    prepared.clear()
    flags = input_mods.managed_input_flags(
        "26.3", frozenset(), mode="gamepad", download=False, bridge=companion, bridge_touch=False
    )
    assert set(prepared) == {"controlify", "fabric-api", "yet_another_config_lib_v3"}
    assert flags[-2] == f"--filesystem={companion}:ro"
    prepared.clear()
    input_mods.managed_input_flags(
        "26.3",
        frozenset(),
        mode="keyboard-mouse",
        download=False,
        bridge=companion,
        bridge_touch=False,
    )
    assert prepared == ["fabric-api"]
    prepared.clear()
    input_mods.managed_input_flags(
        "26.3",
        frozenset({"fabric-rendering-v1"}),
        mode="keyboard-mouse",
        download=False,
        bridge=companion,
        bridge_touch=False,
    )
    assert not prepared


def test_packaged_touch_bridge_has_verified_bytes_and_excludes_the_test_class() -> None:
    path = input_mods.bundled_touch_bridge()
    assert path is not None
    assert input_mods.bridge_supports_desktop_isolation(path)
    with ZipFile(path) as jar:
        assert jar.testzip() is None
        assert jar.namelist() == [
            "fabric.mod.json",
            "steamzero-input.mixins.json",
            "org/steamzero/minecraft/DesktopInput$ReleaseKeys.class",
            "org/steamzero/minecraft/DesktopInput.class",
            "org/steamzero/minecraft/FrameTiming.class",
            "org/steamzero/minecraft/TouchBridge$TouchStatus.class",
            "org/steamzero/minecraft/TouchBridge.class",
            "org/steamzero/minecraft/mixins/GlfwKeyboardGate.class",
            "org/steamzero/minecraft/mixins/GlfwMouseGate.class",
            "org/steamzero/minecraft/mixins/PolledKeyGate.class",
            "org/steamzero/minecraft/mixins/SdlDesktopGate.class",
        ]


def test_background_gamepad_requires_a_companion_that_declares_support(tmp_path: Path) -> None:
    path = tmp_path / "companion.jar"
    with ZipFile(path, "w") as jar:
        jar.writestr("fabric.mod.json", '{"schemaVersion":1}')
    assert not input_mods.bridge_supports_background_gamepad(path)
    with ZipFile(path, "w") as jar:
        jar.writestr("fabric.mod.json", '{"custom":{"steamzero:background_gamepad":true}}')
    assert input_mods.bridge_supports_background_gamepad(path)
