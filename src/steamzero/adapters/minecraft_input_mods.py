# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare pinned client-side input mods without editing a Prism instance."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from steamzero.core import fs, net, paths
from steamzero.core.errors import SteamZeroError

_CDN = "cdn.modrinth.com"
_TOUCH_BRIDGE_SIZE = 15615
_TOUCH_BRIDGE_SHA256 = "e406288509ac0a99ea03939da9472eeaf6af5e57b14cba08182a9ccf8f31b3cd"


@dataclass(frozen=True)
class _Artifact:
    mod: str
    location: str
    size: int
    sha512: str

    @property
    def url(self) -> str:
        return f"https://{_CDN}/data/{self.location}"


_TOUCH = _Artifact(
    "touchcontroller",
    "U7KwGAnT/versions/xTHCk8Zq/TouchController-0.3.1-alpha17%2Bfabric.jar",
    13675767,
    "667b20676b7a759e430c8a0707550379632f6c8897a2c3bbe973bfd037387b4b49f"
    "563ebf0e2e6d8e9174ed31884f4152166554c74b07ccdec5904426b668ccd",
)
_KOTLIN = _Artifact(
    "fabric-language-kotlin",
    "Ha28R6CL/versions/5gm6MHc3/fabric-language-kotlin-1.14.4%2Bkotlin.2.5.0.jar",
    8344584,
    "abba59557a24f1a8d01d5d34106bea4ab3af5e20a3329ca09ec838247105eacdcad"
    "f8c6bbf8c94a7849623df6b28efab17dd6fbe3729a57c83af982db6e9aac7",
)
_FABRIC_263 = _Artifact(
    "fabric-api",
    "P7dR8mSH/versions/MkVuWdxf/fabric-api-0.168.0%2B26.3.jar",
    1875408,
    "5637dc2caeb6b1c397340f8066b4ec3db442ba1b1a4801a10a8f76e9466b2fd7ba"
    "e0da856fd7cc38d1f32d0b40d530e3e5b18395e4eb26f9f54c86089e771e21",
)
_FABRIC_262 = _Artifact(
    "fabric-api",
    "P7dR8mSH/versions/cSTVVyPF/fabric-api-0.161.1%2B26.2.jar",
    2574576,
    "621b358bee5b9ffd09d70f8a540d78a2383bd3accff0345b1adb9596ea6364fd55"
    "aa420ee7624375b2904423e0bcca71c7e5f5776c29fcc1bf8a7a0495b55444",
)
_BLAZE = _Artifact(
    "blazesdl",
    "QDgSARKw/versions/Nt6zJvUN/blazesdl-0.1.12.jar",
    10708862,
    "c8fbb60f00093bf058d933d76bbc6a8c60390bb73ef8c888c2a5e420a7812c887"
    "76afcfd4cfad3131d76529ad0deb0378ee175933eab80e22763dbbbada4016a",
)
_PACKAGES = {
    "26.3": (_TOUCH, _FABRIC_263, _KOTLIN),
    "26.2": (_TOUCH, _FABRIC_262, _KOTLIN, _BLAZE),
}
_FABRIC_API = {"26.2": (_FABRIC_262,), "26.3": (_FABRIC_263,)}
_GAMEPAD_PACKAGES = {
    "26.2": (
        _Artifact(
            "controlify",
            "DOUdJVEm/versions/VDw4mGkG/controlify-3.5.3%2Bmc26.2-universal.jar",
            6411915,
            "fa590eeebeb7ce4be828456dd796dd786919b7a8c664a4e509fc1c4a82414a349c"
            "598a5c968e4b4974abcdb3db1d32d03a7f38a532d924308a5b382bdf28437a",
        ),
        _Artifact(
            "yet_another_config_lib_v3",
            "1eAoo2KR/versions/DoR7RYgi/yet_another_config_lib_v3-3.9.7%2B26.2-fabric.jar",
            1125271,
            "f36d91a9506ad9addbaaeecaea01d2b0cb5b060f52486b17688746cb597f0f3b23a"
            "80f8441f7a73a9cb8cde85af8809fe54825984b56345325359d505a80e7f2",
        ),
        _FABRIC_262,
    ),
    "26.3": (
        _Artifact(
            "controlify",
            "DOUdJVEm/versions/fo76vL20/controlify-3.5.3%2Bmc26.3-universal.jar",
            6410187,
            "cd4e64a9621dff200329b249dc63fc4542ce554db16c75c4b04cfa7495bf84e1a"
            "4bca0f89a7a9d4d425f6b6f23c8df52ab8ce323ee18ae49c6cf24858697bbf7",
        ),
        _Artifact(
            "yet_another_config_lib_v3",
            "1eAoo2KR/versions/s9SjoFu1/yet_another_config_lib_v3-3.9.7%2B26.3-fabric.jar",
            1125377,
            "f3957028dd31cae78f08aee3e768f61bd12c4c8423257d357bc3c1a2172047c769d"
            "37901f99775c7ffff1e5ee794025dc72738b2869cab06f1c2811841d68b24",
        ),
        _FABRIC_263,
    ),
}
INPUT_MOD_IDS = frozenset(
    artifact.mod
    for releases in (_PACKAGES, _GAMEPAD_PACKAGES)
    for packages in releases.values()
    for artifact in packages
) | {"fabric-rendering-v1", "steamzero_touch_bridge"}


def managed_input_supported(release: str | None, loader: object) -> bool:
    if release not in _PACKAGES or not isinstance(loader, str):
        return False
    match = re.fullmatch(r"([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})", loader)
    # The pinned Fabric Language Kotlin build sets the highest loader floor.
    return match is not None and tuple(map(int, match.groups())) >= (0, 19, 5)


def bundled_touch_bridge() -> Path | None:
    jar = Path(__file__).with_name("minecraft_touch_bridge") / "touch-bridge.jar"
    try:
        fd = os.open(jar, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size != _TOUCH_BRIDGE_SIZE:
                return None
            contents = source.read(_TOUCH_BRIDGE_SIZE + 1)
    except OSError:
        return None
    return jar if hashlib.sha256(contents).hexdigest() == _TOUCH_BRIDGE_SHA256 else None


def bridge_supports_background_gamepad(jar: Path) -> bool:
    return _bridge_flag(jar, "steamzero:background_gamepad")


def bridge_supports_desktop_isolation(jar: Path) -> bool:
    return _bridge_flag(jar, "steamzero:desktop_input")


def _bridge_flag(jar: Path, capability: str) -> bool:
    try:
        with ZipFile(jar) as archive, archive.open("fabric.mod.json") as manifest:
            return json.loads(manifest.read(4096)).get("custom", {}).get(capability) is True
    except (OSError, BadZipFile, KeyError, ValueError, AttributeError):
        return False


def managed_input_flags(
    version: str,
    installed: frozenset[str],
    *,
    mode: str,
    download: bool = True,
    bridge: Path | None = None,
    bridge_touch: bool = True,
) -> tuple[str, ...]:
    """Return launch flags for only the artifacts missing from this Fabric instance."""
    requested: list[tuple[_Artifact, ...]] = []
    if mode == "gamepad":
        requested.append(_GAMEPAD_PACKAGES.get(version, ()))
    if mode == "touch" or (bridge is not None and bridge_touch):
        requested.append(_PACKAGES.get(version, ()))
    if bridge is not None and "fabric-rendering-v1" not in installed:
        requested.append(_FABRIC_API.get(version, ()))
    missing = {
        artifact.mod: artifact
        for packages in requested
        if packages and packages[0].mod not in installed
        for artifact in packages
        if artifact.mod not in installed
    }
    if not missing and bridge is None:
        return ()
    jvm_options = os.environ.get("JDK_JAVA_OPTIONS", "")
    if "fabric.addMods" in jvm_options:
        raise SteamZeroError("E-TX-LOCKED", detail="A JVM já define mods adicionais para o Fabric.")
    root = paths.cache_home()
    locations = (root,) if bridge is None else (root, bridge)
    if any(
        not path.is_absolute() or any(ord(char) < 32 or char in ':"\\' for char in str(path))
        for path in locations
    ):
        raise SteamZeroError("E-STATE-INTEGRITY", detail="Caminho do cache de mods inválido.")
    try:
        if not root.exists():
            fs.ensure_dir(root)
        cache = fs.ensure_private_child(root, "minecraft-touch-mods")
        files = tuple(
            _prepare_artifact(cache, artifact, download=download) for artifact in missing.values()
        )
    except net.NetworkFailure as exc:
        raise SteamZeroError(
            exc.code, detail="Não foi possível baixar os mods de controle. Tente novamente."
        ) from exc
    except OSError as exc:
        raise SteamZeroError(
            "E-STORAGE-IO", detail="Cache de mods de controle indisponível."
        ) from exc
    if bridge is not None:
        files = (*files, bridge)
    addition = '"-Dfabric.addMods=' + ":".join(map(str, files)) + '"'
    options = f"{jvm_options} {addition}" if jvm_options else addition
    return (*(f"--filesystem={path}:ro" for path in files), f"--env=JDK_JAVA_OPTIONS={options}")


def _matches(path: Path, artifact: _Artifact) -> bool:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return False
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        return (
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) in {0o400, 0o600}
            and info.st_size == artifact.size
            and hashlib.file_digest(stream, "sha512").hexdigest() == artifact.sha512
        )


def _prepare_artifact(cache: Path, artifact: _Artifact, *, download: bool) -> Path:
    folder = fs.ensure_private_child(cache, artifact.sha512)
    jar = folder / f"{artifact.mod}.jar"
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SteamZeroError(
                "E-TX-LOCKED", detail="Os mods de controle já estão sendo preparados."
            ) from exc
        if not _matches(jar, artifact):
            if not download:
                raise SteamZeroError(
                    "E-COMPONENT-DEGRADED",
                    detail="Os mods de controle precisam ser preparados. Tente abrir novamente.",
                )
            stage = folder / "download.partial"
            policy = net.NetworkPolicy(
                frozenset({_CDN}),
                timeout_seconds=8,
                max_bytes=artifact.size,
                retry=net.RetryPolicy(attempts=2),
            )
            net.HttpClient().download_resumable(
                artifact.url, stage, size=artifact.size, policy=policy
            )
            if not _matches(stage, artifact):
                fs.remove_file(stage)
                raise SteamZeroError(
                    "E-SUPPLY-CHECKSUM", detail="O hash do mod de controle divergiu."
                )
            fs.set_mode(stage, 0o400)
            fs.move_file(stage, jar)
        return jar
    finally:
        os.close(fd)
