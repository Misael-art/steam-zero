# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Start and stop the prepared Bedrock server inside an offline, disposable sandbox."""

from __future__ import annotations

import json
import os
import re
import selectors
import shutil
import subprocess
import tempfile
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO

from steamzero.adapters.launcher_process import spawn_supervised, terminate_child
from steamzero.adapters.minecraft_bedrock_network import DNS, SERVER_PORT, BedrockLocalNetwork
from steamzero.adapters.minecraft_bedrock_server_runtime import PACKAGE, _verified_cached
from steamzero.adapters.minecraft_profiles import valid_gamertag, valid_xuid
from steamzero.adapters.minecraft_server_console import AllowlistReload
from steamzero.core import fs, net
from steamzero.core.errors import SteamZeroError

_START_TIMEOUT = 90.0
_STOP_TIMEOUT = 25.0
_READY = re.compile(rb"(?m)^(?:\[[^\r\n]*\] )?Server started\.\r?$")
_ALLOWLIST_RELOADED = re.compile(rb"(?:\[[^\r\n]* INFO\] )?Allowlist reloaded from file\.\r?\n")
_PORT_IN_USE = re.compile(
    rb"(?m)^Listen failed for HOST (?:TCP|UDP) port 127\.0\.0\.1/[0-9]+: Address already in use$"
)
_CONFIG = (
    "server-name=SteamZero Probe\n"
    "level-name=probe\n"
    "online-mode=true\n"
    "allow-list=true\n"
    "enable-lan-visibility=false\n"
    "allow-outbound-script-debugging=false\n"
    "max-players=4\n"
    "view-distance=5\n"
    "tick-distance=4\n"
)


def probe_package(
    package: Path, cancel: net.CancellationToken, *, local_network: bool = False
) -> int:
    """Return the milliseconds until the server reported readiness and stopped cleanly."""
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        raise SteamZeroError(
            "E-COMPONENT-DEGRADED", detail="A prova Bedrock precisa do Bubblewrap."
        )
    if not _verified_cached(package, cancel):
        raise SteamZeroError("E-SUPPLY-CHECKSUM", detail="Cache Bedrock inválido para a prova.")
    network = BedrockLocalNetwork.create(cancel) if local_network else None
    with tempfile.TemporaryDirectory(prefix=".teste-", dir=package.parent) as directory:
        work = Path(directory)
        transport = (
            network.transport_properties()
            if network is not None
            else f"transport=nethernet\nserver-port={SERVER_PORT}\n"
        )
        fs.write_atomic_text(work / "server.properties", _CONFIG + transport)
        fs.write_atomic_text(work / "allowlist.json", "[]")
        fs.write_atomic_text(work / "permissions.json", "[]")
        if network is not None:
            fs.write_atomic_text(work / "resolv.conf", f"nameserver {DNS}\n")
        cancel.raise_if_cancelled()
        command = _probe_command(bwrap, package, work, local_network=local_network)
        return _run_probe(network.wrap(command) if network else command, cancel, network=network)


def _probe_command(
    bwrap: str,
    package: Path,
    work: Path,
    *,
    local_network: bool = False,
    saves: Path | None = None,
    keys: Path | None = None,
) -> tuple[str, ...]:
    namespaces = (
        ("--unshare-pid", "--unshare-ipc", "--unshare-uts", "--cap-drop", "ALL")
        if local_network
        else ("--unshare-all", "--unshare-user", "--disable-userns")
    )
    runtime_links = tuple(
        arg
        for source in package.iterdir()
        if source.name
        not in {"server.properties", "allowlist.json", "permissions.json", "worlds", "keys"}
        and not source.name.startswith(".")
        for arg in ("--symlink", f"/runtime/{source.name}", f"/world/{source.name}")
    )
    return (
        bwrap,
        *namespaces,
        "--die-with-parent",
        "--clearenv",
        "--ro-bind",
        "/usr",
        "/usr",
        "--ro-bind-try",
        "/lib",
        "/lib",
        "--ro-bind-try",
        "/lib64",
        "/lib64",
        "--ro-bind-try",
        "/etc/ld.so.cache",
        "/etc/ld.so.cache",
        *(("--ro-bind", str(work / "resolv.conf"), "/etc/resolv.conf") if local_network else ()),
        *(("--ro-bind-try", "/etc/ssl/certs", "/etc/ssl/certs") if local_network else ()),
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",  # noqa: S108 - private tmpfs inside the sandbox
        "--ro-bind",
        str(package),
        "/runtime",
        "--bind",
        str(work),
        "/world",
        *(("--bind", str(saves), "/world/worlds") if saves is not None else ()),
        *(("--bind", str(keys), "/world/keys") if keys is not None else ()),
        *runtime_links,
        "--setenv",
        "HOME",
        "/world",
        "--setenv",
        "LD_LIBRARY_PATH",
        "/runtime",
        "--chdir",
        "/world",
        "--",
        "/runtime/bedrock_server",
    )


def _run_probe(
    argv: tuple[str, ...],
    cancel: net.CancellationToken,
    *,
    network: BedrockLocalNetwork | None = None,
) -> int:
    requested = time.monotonic()
    child = spawn_supervised(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    source, commands = child.stdout, child.stdin
    try:
        if source is None or commands is None:
            raise SteamZeroError(
                "E-TX-VERIFY-FAILED", detail="Canal de prova Bedrock indisponível."
            )
        ready = _wait_for_ready(source, cancel, requested + _START_TIMEOUT)
        if network is not None:
            network.wait_for_bedrock(time.monotonic() + 5, cancel, protocol=PACKAGE.protocol)
            ready = time.monotonic()
        commands.write(b"stop\n")
        commands.flush()
        if _drain_and_wait(child, source, cancel) != 0:
            raise SteamZeroError(
                "E-TX-VERIFY-FAILED", detail="O teste Bedrock não encerrou normalmente."
            )
        return int((ready - requested) * 1000)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SteamZeroError(
            "E-TX-VERIFY-FAILED", detail="O teste Bedrock não confirmou o encerramento."
        ) from exc
    finally:
        terminate_child(child, grace_seconds=1)
        if commands is not None:
            commands.close()
        if source is not None:
            source.close()


def _drain_and_wait(
    child: subprocess.Popen[bytes], source: IO[bytes], cancel: net.CancellationToken
) -> int:
    deadline = time.monotonic() + _STOP_TIMEOUT
    with selectors.DefaultSelector() as selector:
        selector.register(source, selectors.EVENT_READ)
        while (left := deadline - time.monotonic()) > 0:
            cancel.raise_if_cancelled()
            if selector.select(min(left, 0.20)) and not os.read(source.fileno(), 8192):
                return child.wait(timeout=max(0, deadline - time.monotonic()))
    raise subprocess.TimeoutExpired(child.args, _STOP_TIMEOUT)


def _wait_for_ready(source: IO[bytes], cancel: net.CancellationToken, deadline: float) -> float:
    recent = b""
    with selectors.DefaultSelector() as selector:
        selector.register(source, selectors.EVENT_READ)
        while (left := deadline - time.monotonic()) > 0:
            cancel.raise_if_cancelled()
            if not selector.select(min(left, 0.20)):
                continue
            chunk = os.read(source.fileno(), 8192)
            if not chunk:
                break
            recent += chunk
            if _READY.search(recent):
                return time.monotonic()
            recent = recent[-2048:]
    raise _startup_failure(recent)


def _startup_failure(recent: bytes) -> SteamZeroError:
    last_line = recent.decode("utf-8", errors="replace").splitlines()[-1:]
    detail = "O servidor Bedrock não confirmou inicialização."
    if last_line:
        diagnostic = "".join(char for char in last_line[0] if char.isprintable())
        detail += f" {diagnostic[:250]}"
    return SteamZeroError("E-TX-VERIFY-FAILED", detail=detail)


@dataclass
class RunningBedrockServer:
    """The live server retained until all local players have left."""

    port: int
    process: subprocess.Popen[bytes]
    log: Path
    ready_ms: int
    _reload: AllowlistReload = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._reload = AllowlistReload(
            self.process, self.log, b"allowlist reload\n", _ALLOWLIST_RELOADED
        )

    def update_allowlist(
        self, gamertags: tuple[str, ...], *, xuids: Mapping[str, str] | None = None
    ) -> None:
        self._reload.apply(lambda: write_allowlist(self.log.parent, gamertags, xuids=xuids))


def write_allowlist(
    work: Path, gamertags: tuple[str, ...], *, xuids: Mapping[str, str] | None = None
) -> None:
    if (
        len(gamertags) > 4
        or len({tag.casefold() for tag in gamertags}) != len(gamertags)
        or not all(valid_gamertag(tag) for tag in gamertags)
    ):
        raise SteamZeroError(
            "E-API-SCHEMA", detail="Gamertags dos participantes Bedrock inválidos."
        )
    players: list[dict[str, str | bool]] = []
    for tag in gamertags:
        player: dict[str, str | bool] = {"name": tag, "ignoresPlayerLimit": False}
        xuid = xuids.get(tag) if xuids is not None else None
        if xuid is not None:
            if not valid_xuid(xuid):
                raise SteamZeroError("E-API-SCHEMA", detail="Identidade Xbox inválida.")
            player["xuid"] = xuid
        players.append(player)
    fs.write_atomic_text(work / "allowlist.json", json.dumps(players))


class BedrockPortInUse(SteamZeroError):
    def __init__(self) -> None:
        super().__init__("E-TX-LOCKED", detail="Uma porta local do Bedrock já está em uso.")


@contextmanager
def run_persistent_server(
    package: Path,
    network: BedrockLocalNetwork,
    bwrap: str,
    work: Path,
    saves: Path,
    keys: Path,
    cancel: net.CancellationToken,
) -> Iterator[RunningBedrockServer]:
    """Supervise one server with durable saves and an ephemeral process workspace."""
    argv = network.wrap(
        _probe_command(bwrap, package, work, local_network=True, saves=saves, keys=keys)
    )
    log = work / "steamzero-server.log"
    fs.write_atomic(log, b"")
    started = time.monotonic()
    cancel.raise_if_cancelled()
    with fs.AppendWriter(log) as output:
        child = spawn_supervised(
            argv, stdin=subprocess.PIPE, stdout=output.fileno(), env={**os.environ, "LC_ALL": "C"}
        )
        try:
            _wait_for_persistent_server(child, log, started + _START_TIMEOUT, cancel)
            network.wait_for_bedrock(time.monotonic() + 5, cancel, protocol=PACKAGE.protocol)
            _save_identity(child, keys, cancel)
            yield RunningBedrockServer(
                network.port, child, log, round((time.monotonic() - started) * 1000)
            )
        except BaseException:
            with suppress(SteamZeroError):
                _stop_persistent_server(child)
            raise
        else:
            _stop_persistent_server(child)


def _wait_for_persistent_server(
    child: subprocess.Popen[bytes], log: Path, deadline: float, cancel: net.CancellationToken
) -> None:
    recent = b""
    with log.open("rb") as source:
        while (remaining := deadline - time.monotonic()) > 0:
            cancel.raise_if_cancelled()
            chunk = source.read(8192)
            recent += chunk
            if _READY.search(recent) and child.poll() is None:
                return
            recent = recent[-2048:]
            if not chunk:
                if child.poll() is not None:
                    if _PORT_IN_USE.search(recent):
                        raise BedrockPortInUse()
                    break
                time.sleep(min(remaining, 0.20))
    raise _startup_failure(recent)


def _save_identity(
    child: subprocess.Popen[bytes], keys: Path, cancel: net.CancellationToken
) -> None:
    def has_key() -> bool:
        return any(
            file.is_file() and not file.is_symlink() and file.stat().st_size
            for file in keys.iterdir()
        )

    if has_key():
        return
    if child.stdin is not None:
        child.stdin.write(b"serveridentity save\n")
        child.stdin.flush()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and child.poll() is None:
            cancel.raise_if_cancelled()
            if has_key():
                return
            time.sleep(0.10)
    raise SteamZeroError(
        "E-TX-VERIFY-FAILED", detail="O servidor Bedrock não confirmou a gravação da identidade."
    )


def _stop_persistent_server(child: subprocess.Popen[bytes]) -> None:
    commands = child.stdin
    try:
        if child.poll() is None and commands is not None:
            commands.write(b"stop\n")
            commands.flush()
        if child.wait(timeout=_STOP_TIMEOUT) != 0:
            raise SteamZeroError(
                "E-TX-VERIFY-FAILED", detail="O mundo Bedrock pode não ter sido gravado."
            )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SteamZeroError(
            "E-TX-VERIFY-FAILED", detail="O mundo Bedrock pode não ter sido gravado."
        ) from exc
    finally:
        terminate_child(child, grace_seconds=1)
        if commands is not None:
            commands.close()
