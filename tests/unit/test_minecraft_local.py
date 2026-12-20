# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import hashlib
import io
import json
import os
import socket
import stat
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from pathlib import Path
from queue import SimpleQueue
from threading import Event
from types import SimpleNamespace
from typing import Any
from zipfile import ZipFile

import pytest

from steamzero.adapters import (
    minecraft_bedrock_server_runtime,
    minecraft_bedrock_world,
    minecraft_local,
)
from steamzero.adapters import minecraft_server_runtime as runtime
from steamzero.adapters.minecraft_controller_relay import ControllerRelay
from steamzero.adapters.minecraft_input import InputChoice
from steamzero.adapters.minecraft_journey import MinecraftJourney
from steamzero.adapters.minecraft_local import (
    BedrockLocalPlayer,
    ClientLaunch,
    LocalPlayer,
    MinecraftLocal,
)
from steamzero.adapters.minecraft_profiles import JavaDestination, MinecraftProfiles
from steamzero.adapters.minecraft_tiling import KWinTiling
from steamzero.adapters.minecraft_touch_channel import TouchChannel
from steamzero.core import fs, ids, net, paths, safezip
from steamzero.core.errors import SteamZeroError

_SERVER = r"""
import json, os, pathlib, socket, sys, threading, time
root = pathlib.Path.cwd()
lines = (root / 'server.properties').read_text().splitlines()
settings = dict(line.split('=', 1) for line in lines)
assert settings['online-mode'] == 'true'
assert settings['white-list'] == settings['enforce-whitelist'] == 'true'
assert settings['max-players'] == '4'
assert settings['server-ip'] == '127.0.0.1'
assert 'eula=true' in (root / 'eula.txt').read_text()
stamp = root / 'world'
stamp.mkdir(exist_ok=True)

def authorized_players():
    return {player['name'] for player in json.loads((root / 'whitelist.json').read_text())}

allowed = authorized_players()

def play(connection, remote):
    with connection:
        name = connection.recv(64).decode().strip()
        if name not in allowed:
            connection.sendall(b'not allowlisted')
            return
        print(f'[12:00:00] [Server thread/INFO]: {name} [/{remote[0]}:{remote[1]}]: '
              'logged in with entity id 42 at ([minecraft:overworld]0.5, 64.0, 0.5)', flush=True)
        connection.recv(64)
        print(f'[12:00:00] [Server thread/INFO]: {name} lost connection: Disconnected', flush=True)
        print(f'[12:00:00] [Server thread/INFO]: System chat: {name} left the game', flush=True)

def listen(server):
    while True:
        try:
            connection, remote = server.accept()
        except OSError:
            return
        threading.Thread(target=play, args=(connection, remote), daemon=True).start()

with socket.socket() as server:
    server.bind((settings['server-ip'], int(settings['server-port'])))
    server.listen()
    threading.Thread(target=listen, args=(server,), daemon=True).start()
    print('[Server thread/INFO]: Done (0.003s)! For help, type "help"', flush=True)
    for command in sys.stdin:
        if command == 'whitelist reload\n':
            allowed = authorized_players()
            print('[Server thread/INFO]: Reloaded the whitelist', flush=True)
        if command == 'stop\n':
            hold = root / 'hold-save'
            if hold.exists():
                (root / 'saving').touch()
                until = time.monotonic() + 4
                while hold.exists() and time.monotonic() < until:
                    time.sleep(0.025)
            if (root / 'reject-save').exists():
                sys.exit(7)
            saves = stamp / 'level.dat'
            old_stamp = saves.stat().st_mtime_ns if saves.exists() else None
            count = int(saves.read_text()) if saves.exists() else 0
            saves.write_text(str(count + 1))
            if (root / 'keep-save-timestamp').exists() and old_stamp is not None:
                os.utime(saves, ns=(old_stamp, old_stamp))
            break
"""
_CLIENT = "import time; time.sleep(120)"
_CONNECTING_CLIENT = r"""
import pathlib, socket, sys, time
host, port = sys.argv[1].rsplit(':', 1)
signal = pathlib.Path(sys.argv[3])
while True:
    with socket.create_connection((host, int(port)), timeout=3) as server:
        server.sendall(sys.argv[2].encode() + b'\n')
        while not signal.exists():
            time.sleep(0.05)
    while signal.exists():
        time.sleep(0.05)
"""


def _phase(service: MinecraftLocal, target: str) -> dict[str, Any]:
    deadline = time.monotonic() + 7
    while time.monotonic() < deadline:
        view = service.view()
        if view["state"] == target or view["state"] == "failed":
            assert view["state"] == target, view
            return view
        time.sleep(0.025)
    pytest.fail(f"mundo local não chegou a {target}: {service.view()}")


def _connections(service: MinecraftLocal, states: dict[str, str]) -> dict[str, Any]:
    deadline = time.monotonic() + 7
    while time.monotonic() < deadline:
        view = service.view()
        if {player["name"]: player["connection"] for player in view["players"]} == states:
            return view
        time.sleep(0.025)
    pytest.fail(f"conexões esperadas {states}: {service.view()}")


@pytest.mark.parametrize("source_world", [None, "GameWorld1"])
def test_bedrock_supervisor_rejects_a_stale_resume_without_starting(
    source_world: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = MinecraftProfiles().create("minecraft-bedrock")
    owner = fs.ensure_private_child(
        fs.ensure_private_child(paths.data_home(), "minecraft-bedrock-worlds"), profile.id
    )
    default_world = fs.ensure_private_child(fs.ensure_private_child(owner, "worlds"), "world")
    saved = default_world / "level.dat"
    saved.write_text("private world")

    @contextmanager
    def unexpected_launch(*_args: object) -> Iterator[ClientLaunch]:
        raise AssertionError("a stale resume cannot launch a client")
        yield

    local = MinecraftLocal()
    host = BedrockLocalPlayer(profile, "1.26.66.1", "Anfitrião", unexpected_launch)
    with pytest.raises(SteamZeroError, match="Mundo compartilhado Bedrock salvo indisponível"):
        local.start(host, (), accept_license=True, source_world=source_world, resume_saved=True)
    assert local.view()["state"] == "idle"
    assert not local.view()["eulaAccepted"]
    assert not (owner / "imports").exists()
    assert saved.read_text() == "private world"


@pytest.mark.parametrize("source_world", [None, "Original"])
def test_java_preserves_world_data_when_both_level_metadata_files_are_missing(
    source_world: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = MinecraftProfiles().create("minecraft-java")

    @contextmanager
    def unexpected_launch(*_args: object) -> Iterator[ClientLaunch]:
        raise AssertionError("an unverified world cannot launch a client")
        yield

    host = LocalPlayer(profile, "Minecraft Java", "26.3", "Host", unexpected_launch)
    with minecraft_local._locked_world(host, source_world) as (_, root, _):
        world = root / "world"
        world.mkdir(mode=0o700)
        region = world / "r.0.0.mca"
        region.write_bytes(b"fixture region")

    preparations = []

    def stop_before_server(version, *_args, **_kwargs):
        preparations.append(version)
        raise SteamZeroError("E-COMPONENT-DEGRADED", detail="Preparação simulada do servidor.")

    monkeypatch.setattr(minecraft_local.runtime, "prepare_server", stop_before_server)
    local = MinecraftLocal()
    try:
        local.start(host, (), accept_license=True, source_world=source_world)
        assert "mundo Java está incompleto" in _phase(local, "failed")["message"]
        assert not preparations and region.read_bytes() == b"fixture region"

        backup = world / "level.dat_old"
        backup.write_bytes(b"fixture backup")
        assert minecraft_local.saved_world_time(
            profile, host.instance, host.version, source_world
        ) == (backup.stat().st_mtime_ns)
        local.start(host, (), accept_license=True, source_world=source_world, resume_saved=True)
        assert "Preparação simulada" in _phase(local, "failed")["message"]
        assert preparations == [host.version] and backup.read_bytes() == b"fixture backup"
    finally:
        local.close()


def test_failed_first_java_start_keeps_the_import_available_without_changing_recent_world(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = MinecraftProfiles().create("minecraft-java")

    @contextmanager
    def unexpected_launch(*_args: object) -> Iterator[ClientLaunch]:
        raise AssertionError("server preparation failure cannot launch the client")
        yield

    host = LocalPlayer(profile, "Vanilla", "26.3", "Host", unexpected_launch)
    with minecraft_local._locked_world(host) as (_, directory, _):
        previous = directory / "world/level.dat"
        previous.parent.mkdir(mode=0o700)
        previous.write_text("previous shared save")
        os.utime(previous, ns=(10, 10))
    instance = profile.directory / "launcher/instances/Vanilla"
    source = instance / ".minecraft/saves/RetryWorld/level.dat"
    source.parent.mkdir(parents=True)
    source.write_text("original progress")
    (instance / "instance.cfg").touch()
    (instance / "mmc-pack.json").write_text(
        json.dumps({"components": [{"uid": "net.minecraft", "version": host.version}]})
    )

    def unavailable(*_args, **_kwargs):
        raise SteamZeroError("E-NET-OFFLINE", detail="Servidor Java indisponível.")

    monkeypatch.setattr(minecraft_local.runtime, "prepare_server", unavailable)
    local = MinecraftLocal()
    try:
        local.start(host, (), accept_license=True, source_world="RetryWorld")
        assert _phase(local, "failed")["message"] == "Servidor Java indisponível."
        copied = directory / "imports/RetryWorld/world/level.dat"
        assert copied.read_text() == "original progress"
        assert minecraft_local.saved_world_time(profile, host.instance, host.version) == 10
        assert (
            minecraft_local.saved_world_time(profile, host.instance, host.version, "RetryWorld")
            is None
        )
        local.close()

        source.write_text("later solo progress")
        local.start(host, (), accept_license=False, source_world="RetryWorld", resume_saved=True)
        assert _phase(local, "failed")["message"] == "Servidor Java indisponível."
        assert copied.read_text() == "original progress"
        assert source.read_text() == "later solo progress"
    finally:
        local.close()


def test_bedrock_reports_local_archive_required_when_download_is_too_large(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = MinecraftProfiles().create("minecraft-bedrock")

    def unexpected_client(*_args):
        pytest.fail("a falha de transferência não deve abrir o cliente")

    def prepare(*_args):
        raise SteamZeroError("E-NET-CONTENT-LIMIT", detail="Use o ZIP oficial existente.")

    local = MinecraftLocal()
    monkeypatch.setattr(local, "_run_bedrock", prepare)
    host = BedrockLocalPlayer(profile, "1.26.66.1", "Host", unexpected_client)
    try:
        local.start(host, (), accept_license=True)
        failed = _phase(local, "failed")
        assert failed["bedrockArchiveRequired"] is True
        assert failed["message"] == "Use o ZIP oficial existente."
    finally:
        local.close()


@pytest.mark.parametrize("interruption", ["checksum", "network", "cancel"])
def test_bedrock_reports_a_consumed_zip_even_without_a_running_world(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, interruption: str
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = MinecraftProfiles().create("minecraft-bedrock")
    archive = tmp_path / "Servidor Bedrock.zip"
    archive.write_bytes(b"fixture")
    prepared = tmp_path / "verified-package"
    prepared.mkdir()
    reached_network = []

    def unexpected_client(*_args):
        pytest.fail("a preparação interrompida não deve abrir o cliente")

    def prepare(cancel, *, accept_license, archive: Path | None):
        assert accept_license and archive == tmp_path / "Servidor Bedrock.zip"
        if interruption == "checksum":
            raise SteamZeroError("E-SUPPLY-CHECKSUM", detail="SHA-256 divergente.")
        if interruption == "cancel":
            local.stop()
            assert cancel.cancelled
        return prepared

    def start_network(*_args, **_kwargs):
        reached_network.append(True)
        raise SteamZeroError("E-NET-OFFLINE", detail="Rede local indisponível.")

    monkeypatch.setattr(minecraft_bedrock_world, "prepare_package", prepare)
    monkeypatch.setattr(minecraft_bedrock_world.shutil, "which", lambda _: "/usr/bin/bwrap")
    monkeypatch.setattr(minecraft_bedrock_world.BedrockLocalNetwork, "create", start_network)
    local = MinecraftLocal()
    host = BedrockLocalPlayer(profile, "1.26.66.1", "Host", unexpected_client)
    try:
        started = local.start(host, (), accept_license=True, bedrock_archive=archive)
        terminal = _phase(local, "stopped" if interruption == "cancel" else "failed")
        assert terminal["sessionId"] == started["sessionId"]
        assert terminal["bedrockArchivePrepared"] is (interruption != "checksum")
        assert terminal["players"] == []
        assert bool(reached_network) is (interruption == "network")
        assert archive.read_bytes() == b"fixture"
    finally:
        local.close()


def test_bedrock_network_retry_keeps_the_prepared_server_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = MinecraftProfiles().create("minecraft-bedrock")
    archive = tmp_path / "servidor.zip"
    with ZipFile(archive, "w") as package:
        package.writestr("bedrock_server", b"\x7fELF\x02\x01\x01" + b"\0" * 11 + b"\x3e\x00")
        package.writestr("server.properties", "server-name=Fixture\n")
    original = archive.read_bytes()
    pinned = replace(
        minecraft_bedrock_server_runtime.PACKAGE, sha256=hashlib.sha256(original).hexdigest()
    )
    monkeypatch.setattr(minecraft_bedrock_server_runtime, "PACKAGE", pinned)
    monkeypatch.setattr(minecraft_bedrock_world.shutil, "which", lambda _: "/usr/bin/bwrap")
    reached_network = []

    def unavailable_network(*_args, **_kwargs):
        reached_network.append(True)
        raise SteamZeroError("E-NET-OFFLINE", detail="Rede local indisponível.")

    def unexpected_client(*_args):
        pytest.fail("rede indisponível não deve abrir o cliente")

    monkeypatch.setattr(minecraft_bedrock_world.BedrockLocalNetwork, "create", unavailable_network)
    host = BedrockLocalPlayer(profile, pinned.version, "Host", unexpected_client)
    local = MinecraftLocal()
    try:
        started = local.start(host, (), accept_license=True, bedrock_archive=archive)
        failed = _phase(local, "failed")
        assert failed["sessionId"] == started["sessionId"]
        assert failed["message"] == "Rede local indisponível."
        assert failed["bedrockArchivePrepared"] is True
        cache = paths.data_home() / "minecraft-bedrock-server" / pinned.sha256
        receipt = cache / ".binary.sha256"
        assert receipt.is_file()
        original_tree = cache.stat().st_ino
        local.close()

        monkeypatch.setattr(
            safezip, "extract_runtime_tree", lambda *_args, **_kwargs: pytest.fail("nova extração")
        )
        monkeypatch.setattr(
            minecraft_bedrock_server_runtime, "_download", lambda *_: pytest.fail("novo download")
        )
        retried = local.start(host, (), accept_license=False)
        assert retried["sessionId"] != started["sessionId"]
        failed = _phase(local, "failed")
        assert failed["message"] == "Rede local indisponível."
        assert failed["bedrockArchiveRequired"] is False
        assert reached_network == [True, True]
        assert cache.stat().st_ino == original_tree
        assert archive.read_bytes() == original
    finally:
        local.close()


def test_resize_refuses_to_relaunch_a_guest_whose_panel_is_being_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profiles = MinecraftProfiles(tmp_path / "profiles")

    def open_client(*_args: object) -> Any:
        pytest.fail("o ajuste não deve relançar um cliente")

    host, guest = (
        LocalPlayer(profiles.create("minecraft-java"), "Fabric", "26.3", name, open_client)
        for name in ("Host", "Guest")
    )
    match = minecraft_local._Match(host, KWinTiling(enabled=False), phase="running")
    for player in (host, guest):
        match.clients[player.profile.id] = minecraft_local._Client(
            player,
            SimpleNamespace(poll=lambda: None),
            ClientLaunch(("fixture",), can_attach_gamepad=lambda: True),
            ExitStack(),
            "keyboard-mouse",
            0,
            0,
            None,
            connection="connected",
        )
    local = MinecraftLocal()
    local._match = match
    original = match.clients[host.profile.id]
    departing = match.clients[guest.profile.id]
    monkeypatch.setattr(local, "_switch_client_controls", open_client)

    local.resize_players(host.profile.id, session_id=match.id, player_count=1)
    with pytest.raises(SteamZeroError, match="painel deste jogador"):
        local.set_controls(match.id, guest.profile.id, "gamepad")
    departing.connection, departing.reconnect_id = "reconnecting", ids.new_ulid()
    with pytest.raises(SteamZeroError, match="painel deste jogador"):
        local.reconnect(guest.profile.id, session_id=match.id, reconnect_id=departing.reconnect_id)
    departing.connection = "connected"
    pending = minecraft_local._PendingControlSwitch(InputChoice("gamepad"))
    departing.pending_control_switch = pending
    local._prepare_client_controls(match, departing, pending, lambda _choice: None)
    assert departing.pending_control_switch is None and departing.control_mode == "keyboard-mouse"
    departing.mode_fallback = InputChoice("keyboard-mouse")
    departing.join_until = time.monotonic() - 1
    monkeypatch.setattr(minecraft_local, "terminate_child", open_client)
    local._expire_join(match)
    assert match.clients[guest.profile.id] is departing
    departing.process = SimpleNamespace(poll=lambda: 1, returncode=1)
    local._remove_exited(match)
    assert guest.profile.id not in match.clients and not match.recovery_players
    local._apply_player_count(match)
    assert match.target_player_count is None
    assert match.clients[host.profile.id] is original and original.process.poll() is None


@pytest.mark.parametrize("failure", ["clean-exit", "timeout", "restore-failed"])
def test_reconnecting_client_keeps_its_panel_and_controller_after_failed_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    profiles = MinecraftProfiles(tmp_path / "profiles")
    choice = InputChoice("gamepad", "a" * 24)

    @contextmanager
    def launch(_destination, _session, controls):
        yield ClientLaunch(("fixture",), controls.mode, device_id=controls.device_id)

    def spawn(*_args, **_kwargs):
        process = SimpleNamespace(returncode=None)
        process.poll = lambda: process.returncode
        return process

    def terminate(process, **_kwargs):
        process.returncode = 0

    monkeypatch.setattr(minecraft_local, "spawn_supervised", spawn)
    monkeypatch.setattr(minecraft_local, "terminate_child", terminate)
    host, guest = (
        LocalPlayer(
            profiles.create("minecraft-java"),
            "Fabric",
            "26.3",
            name,
            lambda destination, session: launch(destination, session, InputChoice("touch")),
            command_for_mode=launch,
        )
        for name in ("Host", "Guest")
    )
    local = MinecraftLocal()
    match = minecraft_local._Match(host, KWinTiling(enabled=False), phase="running", port=19198)
    local._match = match
    local._spawn_client(match, host)
    local._spawn_client(match, guest, choice=choice)
    original_host = match.clients[host.profile.id]
    original_host.connection, original_host.join_ms = "connected", 100
    client = match.clients[guest.profile.id]
    client.connection, client.join_ms, client.reconnect_id = "reconnecting", 200, ids.new_ulid()

    local.reconnect(guest.profile.id, session_id=match.id, reconnect_id=client.reconnect_id)
    relaunched = match.clients[guest.profile.id]
    assert relaunched.connection == "connecting" and relaunched.hold_pane
    expected = choice
    if failure == "clean-exit":
        relaunched.process.returncode = 0
        local._remove_exited(match)
    elif failure == "timeout":
        relaunched.join_until = time.monotonic() - 1
        local._expire_join(match)
    else:
        expected = InputChoice("touch")
        relaunched.process.returncode = 0
        relaunched.mode_fallback = expected

        def fail_to_restore(*_args, **_kwargs):
            raise OSError("cliente indisponível")

        with monkeypatch.context() as patch:
            patch.setattr(MinecraftLocal, "_spawn_client", staticmethod(fail_to_restore))
            local._remove_exited(match)

    assert local.view()["failedProfileId"] == guest.profile.id
    assert match.clients == {host.profile.id: original_host}
    assert original_host.process.poll() is None
    recovery = match.recovery_players[guest.profile.id]
    assert recovery.controls == expected and recovery.pane_order == client.pane_order
    local.join(guest, session_id=match.id)
    retried = match.clients[guest.profile.id]
    assert retried.pane_order == client.pane_order
    assert retried.control_mode == expected.mode and retried.launch.device_id == expected.device_id


@pytest.mark.parametrize("edition", ["minecraft-java", "minecraft-bedrock"])
def test_automatic_guest_uses_touch_when_another_panel_keeps_the_keyboard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edition: str
) -> None:
    profiles = MinecraftProfiles(tmp_path / "profiles")
    guest_modes = []
    cleaned = []

    @contextmanager
    def host_command(*_args):
        yield ClientLaunch(("host",))

    @contextmanager
    def guest_command(_target, _session, choice=None):
        choice = choice or InputChoice()
        guest_modes.append(choice.mode)
        try:
            yield ClientLaunch(
                ("guest",),
                mode=choice.mode,
                auto_keyboard=choice.mode == "auto",
                native_touch=edition == "minecraft-bedrock",
                touch=TouchChannel(tmp_path) if edition == "minecraft-java" else None,
            )
        finally:
            cleaned.append(choice.mode)

    monkeypatch.setattr(
        minecraft_local,
        "spawn_supervised",
        lambda *_args, **_kwargs: SimpleNamespace(poll=lambda: None),
    )
    first, second = (profiles.create(edition) for _ in range(2))
    if edition == "minecraft-java":
        host = LocalPlayer(first, "Fabric", "26.3", "Host", host_command)
        guest = LocalPlayer(
            second,
            "Fabric",
            "26.3",
            "Guest",
            guest_command,
            command_for_mode=guest_command,
            input_choice=InputChoice(),
        )
    else:
        host = BedrockLocalPlayer(first, "1.26.66.1", "Host", host_command)
        guest = BedrockLocalPlayer(
            second,
            "1.26.66.1",
            "Guest",
            guest_command,
            command_for_mode=guest_command,
            input_choice=InputChoice(),
        )
    match = minecraft_local._Match(
        host, KWinTiling(enabled=False), phase="running", port=19198, split_screen=True
    )
    MinecraftLocal._spawn_client(match, host)
    original_host = match.clients[first.id]
    MinecraftLocal._spawn_client(match, guest)
    assert guest_modes == ["auto", "touch"] and cleaned == ["auto"]
    assert match.clients[first.id] is original_host and original_host.process.poll() is None
    assert match.clients[second.id].control_mode == "touch"
    assert guest.input_choice == InputChoice("auto")
    match.clients[second.id].resources.close()

    with pytest.raises(SteamZeroError, match="teclado e mouse já estão reservados"):
        MinecraftLocal._spawn_client(match, guest, choice=InputChoice("keyboard-mouse"))
    assert guest_modes[-1] == "keyboard-mouse"


@pytest.mark.parametrize("edition", ["minecraft-java", "minecraft-bedrock"])
def test_an_unresponsive_client_does_not_block_another_guest_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edition: str
) -> None:
    profiles = MinecraftProfiles(tmp_path / "profiles")
    released: list[str] = []
    requests: list[object] = []
    children = []

    @contextmanager
    def open_client(*_args: object) -> Iterator[ClientLaunch]:
        label = f"client-{len(children)}"
        try:
            yield ClientLaunch(("fixture",), mode="gamepad")
        finally:
            released.append(label)

    def spawn(*_args: object, **_kwargs: object) -> SimpleNamespace:
        child = SimpleNamespace(returncode=None)
        child.poll = lambda: child.returncode
        children.append(child)
        return child

    def terminate(child: SimpleNamespace, **_kwargs: object) -> None:
        requests.append(child)
        if child is not children[1] or requests.count(child) > 1:
            child.returncode = 0

    monkeypatch.setattr(minecraft_local, "spawn_supervised", spawn)
    monkeypatch.setattr(minecraft_local, "terminate_child", terminate)
    players = []
    for name in ("Host", "First", "Second"):
        profile = profiles.create(edition)
        if edition == "minecraft-java":
            players.append(LocalPlayer(profile, "Fabric", "26.3", name, open_client))
        else:
            players.append(BedrockLocalPlayer(profile, "1.26.66.1", name, open_client))
    host, first, second = players
    match = minecraft_local._Match(host, KWinTiling(enabled=False), phase="running", port=19198)
    for player in players:
        MinecraftLocal._spawn_client(match, player)
    host_client, stuck, other = match.clients.values()
    host_client.connection, host_client.join_ms, host_client.join_until = "connected", 100, None
    stuck.join_ms, stuck.join_until = 200, 98.0
    other.join_ms, other.join_until = 300, 99.0
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(minecraft_local.time, "monotonic", lambda: clock.now)

    MinecraftLocal._expire_join(match)
    assert requests == [stuck.process]
    assert not released and children[1].poll() is None

    clock.now += 10.0
    MinecraftLocal._expire_join(match)
    assert requests == [stuck.process, other.process]
    assert released == ["client-2"]
    assert match.clients == {host.profile.id: host_client, first.profile.id: stuck}
    assert match.recovery_players[second.profile.id].pane_order == other.pane_order
    assert not match.stopping.is_set() and host_client.process.poll() is None

    MinecraftLocal._expire_join(match)
    assert requests == [stuck.process, other.process, stuck.process]
    assert released == ["client-2", "client-1"]
    assert match.clients == {host.profile.id: host_client}


@pytest.mark.parametrize("edition", ["minecraft-java", "minecraft-bedrock"])
def test_recovery_restores_panel_order_when_guests_return_in_reverse_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edition: str
) -> None:
    profiles = MinecraftProfiles(tmp_path / "profiles")
    pids = iter(range(100, 110))

    class Process:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            self.pid = next(pids)
            self.returncode: int | None = None

        def poll(self) -> int | None:
            return self.returncode

    @contextmanager
    def open_client(*_args: object) -> Iterator[ClientLaunch]:
        yield ClientLaunch(("fixture",), mode="gamepad")

    players = []
    for index, name in enumerate(("Host", "First", "Second", "Third"), 1):
        profile = profiles.create(edition)
        if edition == "minecraft-java":
            players.append(LocalPlayer(profile, "Fabric", "26.3", name, open_client))
        else:
            players.append(
                BedrockLocalPlayer(profile, "1.26.66.1", name, open_client, xuid=str(index))
            )
    local = MinecraftLocal()
    match = minecraft_local._Match(players[0], KWinTiling(enabled=False), phase="running")
    match.port = 25565
    local._match = match
    monkeypatch.setattr(minecraft_local, "spawn_supervised", Process)
    monkeypatch.setattr(
        minecraft_local, "terminate_child", lambda process, **_: setattr(process, "returncode", 0)
    )
    for player in players:
        local._spawn_client(match, player)
        client = match.clients[player.profile.id]
        client.connection = "connected"
        client.join_ms = 10
    host = match.clients[players[0].profile.id].process
    third = match.clients[players[3].profile.id].process
    for player in players[1:3]:
        client = match.clients[player.profile.id]
        client.connection, client.reconnect_id = "reconnecting", ids.new_ulid()
        local.release_for_recovery(
            player.profile.id, session_id=match.id, reconnect_id=client.reconnect_id
        )
    for player in (players[2], players[1]):
        view = local.join(player, session_id=match.id)
        assert (
            next(row for row in view["players"] if row["profileId"] == player.profile.id)["pane"]
            is None
        )
        if isinstance(player, BedrockLocalPlayer):
            login = f"Player Spawned: {player.name} xuid: {player.xuid}\n"
        else:
            login = (
                f"[Server thread/INFO]: {player.name}[/127.0.0.1:25565] "
                "logged in with entity id 1 at (0, 0, 0)\n"
            )
        minecraft_local._read_player_connections(match, io.BytesIO(login.encode()), False)
    assert [(row["profileId"], row["pane"]) for row in local.view()["players"]] == [
        (player.profile.id, index) for index, player in enumerate(players, 1)
    ]
    assert match.clients[players[0].profile.id].process is host
    assert match.clients[players[3].profile.id].process is third


def test_keyboard_focus_is_reconciled_while_reconnecting_guest_holds_pane(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profiles = MinecraftProfiles(tmp_path / "profiles")
    host, guest = (
        LocalPlayer(profiles.create("minecraft-java"), "Fabric", "26.3", name, lambda *_: None)
        for name in ("Host", "Guest")
    )
    layout = KWinTiling(enabled=False)
    match = minecraft_local._Match(host, layout, split_screen=True, phase="running")
    host_process = SimpleNamespace(pid=101, poll=lambda: None)
    guest_process = SimpleNamespace(pid=102, poll=lambda: None)
    match.clients[host.profile.id] = minecraft_local._Client(
        host,
        host_process,
        ClientLaunch(("fixture",)),
        ExitStack(),
        "keyboard-mouse",
        0,
        0,
        None,
        connection="connected",
        join_ms=10,
    )
    match.clients[guest.profile.id] = minecraft_local._Client(
        guest,
        guest_process,
        ClientLaunch(("fixture",)),
        ExitStack(),
        "gamepad",
        0,
        0,
        None,
        join_ms=10,
        hold_pane=True,
    )
    requests = []
    monkeypatch.setattr(
        layout,
        "sync",
        lambda panes, *, keyboard, gamepads: requests.append((panes, keyboard, gamepads)),
    )
    monkeypatch.setattr(minecraft_local, "_process_tree_rss", lambda _: None)
    monkeypatch.setattr(minecraft_local.MinecraftAvatarOverlay, "available", False)
    local = MinecraftLocal()
    server = SimpleNamespace(poll=lambda: None)
    ticks = iter((False, True))
    monkeypatch.setattr(match.stopping, "wait", lambda _: next(ticks))

    local._observe(match, server, io.BytesIO())
    assert requests == [((), host_process, (guest_process,))]

    ticks = iter((False, True))
    login = (
        b"[Server thread/INFO]: Guest[/127.0.0.1:25565] logged in with entity id 3 at (0, 0, 0)\n"
    )
    local._observe(match, server, io.BytesIO(login))
    assert requests[-1] == ((host_process, guest_process), host_process, (guest_process,))


@pytest.mark.parametrize("edition", ["minecraft-java", "minecraft-bedrock"])
def test_guest_account_is_rechecked_after_the_client_command_is_prepared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edition: str
) -> None:
    profiles = MinecraftProfiles(tmp_path / "profiles")
    original = profiles.create(edition)
    guest_profile = profiles.create(edition)
    account_unchanged = True
    released = Event()

    def verify_guest() -> None:
        if not account_unchanged:
            raise SteamZeroError("E-TX-STALE-PLAN", detail="A conta do convidado mudou.")

    @contextmanager
    def guest_command(*_args: object) -> Iterator[ClientLaunch]:
        nonlocal account_unchanged
        verify_guest()
        account_unchanged = False
        try:
            yield ClientLaunch(("fixture",))
        finally:
            released.set()

    if edition == "minecraft-java":
        host = LocalPlayer(original, "Fabric", "26.3", "Host", lambda *_: None)
        guest = LocalPlayer(
            guest_profile, "Fabric", "26.3", "Guest", guest_command, verify_profile=verify_guest
        )
    else:
        host = BedrockLocalPlayer(original, "1.26.66.1", "Host", lambda *_: None)
        guest = BedrockLocalPlayer(
            guest_profile, "1.26.66.1", "Guest", guest_command, verify_profile=verify_guest
        )
    match = minecraft_local._Match(host, KWinTiling(enabled=False), phase="running", port=25565)
    local = MinecraftLocal()
    local._match = match
    host_client = minecraft_local._Client(
        host,
        SimpleNamespace(poll=lambda: None),
        ClientLaunch(("fixture-host",)),
        ExitStack(),
        "keyboard-mouse",
        0,
        0,
        None,
        connection="connected",
    )
    match.clients[host.profile.id] = host_client
    allowlists = []
    monkeypatch.setattr(
        MinecraftLocal,
        "_sync_allowlist",
        staticmethod(lambda _match, pending=None: allowlists.append(pending)),
    )
    monkeypatch.setattr(
        minecraft_local, "spawn_supervised", lambda *_a, **_kw: pytest.fail("conta mudou")
    )
    with pytest.raises(SteamZeroError, match="A conta do convidado mudou"):
        local.join(guest, session_id=match.id)
    assert released.is_set() and list(match.clients.values()) == [host_client]
    assert local.view()["state"] == "running" and allowlists == [guest, None]


def test_menu_ignores_commands_from_a_client_that_exited_before_the_next_poll(
    tmp_path: Path,
) -> None:
    profiles = MinecraftProfiles(tmp_path / "profiles")
    host, guest = (
        LocalPlayer(profiles.create("minecraft-java"), "Fabric", "26.3", name, lambda *_: None)
        for name in ("Host", "Guest")
    )
    match = minecraft_local._Match(host, KWinTiling(enabled=False), phase="running")
    local = MinecraftLocal()
    local._match = match
    exit_status = {host.profile.id: None, guest.profile.id: None}
    relays = {}
    for player in (host, guest):
        identifier = player.profile.id
        relay = ControllerRelay(lambda: None, lambda: False)
        relay.state = "available"
        relays[identifier] = relay
        match.clients[identifier] = minecraft_local._Client(
            player,
            SimpleNamespace(poll=lambda identifier=identifier: exit_status[identifier]),
            ClientLaunch(("fixture",), "gamepad", relay),
            ExitStack(),
            "gamepad",
            0,
            0,
            None,
        )

    local.capture_menu(match.id, "participants", profile_id=guest.profile.id)
    guest_pad, host_pad = relays[guest.profile.id], relays[host.profile.id]
    guest_pad._navigate("accept")
    exit_status[guest.profile.id] = 1
    assert local.read_menu(match.id, "participants")["commands"] == []
    assert match.menu_profile_id == host.profile.id
    assert guest_pad._menu_token is None and host_pad._menu_token == "participants"
    host_pad._navigate("right")
    assert local.read_menu(match.id, "participants")["commands"] == ["right"]


def test_renderer_cleanup_failure_does_not_leave_match_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = MinecraftProfiles(tmp_path / "profiles").create("minecraft-java")
    player = LocalPlayer(profile, "Fabric", "26.3", "Host", lambda *_: None)
    match = minecraft_local._Match(player, KWinTiling(enabled=False), phase="running")
    local = MinecraftLocal()
    local._match = match
    process = SimpleNamespace(pid=101)
    resources = ExitStack()
    released = Event()
    resources.callback(released.set)
    match.clients[profile.id] = minecraft_local._Client(
        player, process, ClientLaunch(("fixture",)), resources, "keyboard-mouse", 0, 0, None
    )
    stopped = []

    def close_overlay() -> None:
        raise OSError("canal do compositor indisponível")

    monkeypatch.setattr(match.avatars, "close", close_overlay)
    monkeypatch.setattr(local, "_run_java", lambda *_: None)
    monkeypatch.setattr(
        minecraft_local, "terminate_child", lambda child, **_: stopped.append(child)
    )
    local._run(match, (), False, False)
    assert local.view()["state"] == "stopped"
    assert not match.clients and stopped == [process] and released.is_set()


def test_terminal_gamepad_failure_leaves_supported_desktop_controls_available(
    tmp_path: Path,
) -> None:
    relay = ControllerRelay(lambda: None, lambda: False)
    desktop = TouchChannel(tmp_path)
    java = ClientLaunch(("java-fixture",), "gamepad", relay, desktop_input=desktop)
    bedrock = ClientLaunch(
        ("bedrock-fixture",),
        "gamepad",
        relay,
        native_mode_restart=True,
        device_id="a" * 24,
    )
    assert java.control_modes() == ()
    assert "gamepad" not in bedrock.control_modes()
    fs.write_atomic_text(tmp_path / "desktop-ready", "ready\n")
    assert java.control_modes() == ("keyboard-mouse",)
    relay.state = "disconnected"
    assert "gamepad" in java.control_modes()
    assert "gamepad" not in bedrock.control_modes()
    relay.state = "available"
    assert "gamepad" in bedrock.control_modes()


def test_bedrock_switches_to_a_late_preferred_gamepad_in_the_same_world(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profiles = MinecraftProfiles()
    preferred = "a" * 24
    attached = False
    attempts = []
    gamepad = ControllerRelay(lambda: None, lambda: False)
    gamepad.state = "available"

    @contextmanager
    def launch_mode(destination, _session, choice):
        assert destination.address == "127.0.0.1:19198"
        attempts.append(choice)
        gamepad_requested = choice.mode == "gamepad"
        if gamepad_requested and not attached:
            raise SteamZeroError("E-COMPONENT-DEGRADED", detail="Gamepad desconectado.")
        yield ClientLaunch(
            ("bedrock-fixture",),
            choice.mode,
            gamepad if gamepad_requested else None,
            native_mode_restart=True,
            device_id=choice.device_id if gamepad_requested else None,
            can_attach_gamepad=lambda: attached,
        )

    def spawn(*_args, **_kwargs):
        process = SimpleNamespace(returncode=None)
        process.poll = lambda: process.returncode
        return process

    def terminate(process, **_kwargs):
        process.returncode = 0

    monkeypatch.setattr(minecraft_local, "spawn_supervised", spawn)
    monkeypatch.setattr(minecraft_local, "terminate_child", terminate)
    previous = InputChoice("keyboard-mouse")
    player = BedrockLocalPlayer(
        profiles.create("minecraft-bedrock"),
        "1.26.66.1",
        "Host",
        lambda destination, session: launch_mode(destination, session, previous),
        command_for_mode=launch_mode,
        input_choice=InputChoice("keyboard-mouse", preferred),
    )
    guest = BedrockLocalPlayer(
        profiles.create("minecraft-bedrock"),
        player.version,
        "Guest",
        lambda destination, session: launch_mode(destination, session, InputChoice("touch")),
    )
    local = MinecraftLocal()
    match = minecraft_local._Match(player, KWinTiling(enabled=False), phase="running", port=19198)
    local._match = match
    local._spawn_client(match, player)
    local._spawn_client(match, guest)
    host = match.clients[player.profile.id]
    host.connection = "connected"
    host.join_ms = 100
    peer = match.clients[guest.profile.id].process

    assert "gamepad" not in local.view()["players"][0]["controlModes"]
    with pytest.raises(SteamZeroError, match="modo de controle"):
        local.set_controls(match.id, player.profile.id, "gamepad")
    assert host.process.poll() is None

    attached = True
    assert "gamepad" in local.view()["players"][0]["controlModes"]

    def disappear_during_switch(process, **kwargs):
        nonlocal attached
        terminate(process, **kwargs)
        attached = False

    with monkeypatch.context() as unplugged:
        unplugged.setattr(minecraft_local, "terminate_child", disappear_during_switch)
        fallback = local.set_controls(match.id, player.profile.id, "gamepad")
    assert attempts[-2:] == [InputChoice("gamepad", preferred), previous]
    assert fallback["players"][0]["controlMode"] == "keyboard-mouse"
    assert fallback["sessionId"] == match.id
    assert match.clients[guest.profile.id].process is peer
    assert peer.poll() is None

    match.clients[player.profile.id].connection = "connected"
    attached = True
    switched = local.set_controls(match.id, player.profile.id, "gamepad")
    assert attempts[-1] == InputChoice("gamepad", preferred)
    assert switched["players"][0]["controlMode"] == "gamepad"
    assert switched["players"][0]["joinMs"] == 100
    assert switched["players"][0]["switchingControls"]
    assert switched["sessionId"] == match.id and peer.poll() is None
    assert match.clients[guest.profile.id].process is peer


@pytest.mark.parametrize("after_preparation", ["switch", "unplug", "leave", "cancel"])
def test_java_late_gamepad_prepares_before_replacing_only_its_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, after_preparation: str
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profiles = MinecraftProfiles()
    preferred = "a" * 24
    ready = Event()
    continue_preparation = Event()
    finished = Event()
    attached = False
    offline = True
    gamepad = ControllerRelay(lambda: None, lambda: False)
    gamepad.state = "available"

    def prepare(requested: InputChoice) -> None:
        assert requested == InputChoice("gamepad", preferred)
        ready.set()
        assert continue_preparation.wait(timeout=5)
        if offline:
            raise SteamZeroError("E-NET-OFFLINE", detail="Rede indisponível.")

    @contextmanager
    def launch_mode(destination, _session, requested):
        assert destination.value == "127.0.0.1:19198"
        yield ClientLaunch(
            ("java-fixture",),
            requested.mode,
            gamepad if requested.mode == "gamepad" else None,
            device_id=requested.device_id,
            can_attach_gamepad=lambda: attached,
        )

    def spawn(*_args, **_kwargs):
        process = SimpleNamespace(returncode=None)
        process.poll = lambda: process.returncode
        return process

    def terminate(process, **_kwargs):
        process.returncode = 0

    monkeypatch.setattr(minecraft_local, "spawn_supervised", spawn)
    monkeypatch.setattr(minecraft_local, "terminate_child", terminate)
    host = LocalPlayer(
        profiles.create("minecraft-java"),
        "Vanilla",
        "26.3",
        "Host",
        lambda destination, session: launch_mode(
            destination, session, InputChoice("keyboard-mouse")
        ),
        input_choice=InputChoice("keyboard-mouse", preferred),
        command_for_mode=launch_mode,
        prepare_gamepad=prepare,
    )
    guest = LocalPlayer(
        profiles.create("minecraft-java"),
        "Vanilla",
        "26.3",
        "Guest",
        lambda destination, session: launch_mode(destination, session, InputChoice("touch")),
    )
    local = MinecraftLocal()
    match = minecraft_local._Match(host, KWinTiling(enabled=False), phase="running", port=19198)
    local._match = match
    local._spawn_client(match, host)
    local._spawn_client(match, guest)
    original = match.clients[host.profile.id]
    original.connection = "connected"
    original.join_ms = 400
    peer = match.clients[guest.profile.id].process
    prepare_controls = local._prepare_client_controls

    def signal_worker(*args) -> None:
        try:
            prepare_controls(*args)
        finally:
            finished.set()

    monkeypatch.setattr(local, "_prepare_client_controls", signal_worker)
    assert "gamepad" not in local.view()["players"][0]["controlModes"]
    attached = True
    assert "gamepad" in local.view()["players"][0]["controlModes"]
    pending = local.set_controls(match.id, host.profile.id, "gamepad")
    try:
        assert pending["players"][0]["preparingControls"]
        assert ready.wait(timeout=5)
        assert original.process.poll() is None
        assert local.set_controls(match.id, host.profile.id, "gamepad")["players"][0][
            "preparingControls"
        ]
        with pytest.raises(SteamZeroError, match="preparação do controle"):
            local.set_controls(match.id, host.profile.id, "keyboard-mouse")
    finally:
        continue_preparation.set()
    assert finished.wait(timeout=5)
    failed = local.view()["players"][0]
    assert not failed["preparingControls"] and "Rede indisponível" in failed["controlError"]
    assert match.clients[host.profile.id] is original and original.process.poll() is None
    assert match.clients[guest.profile.id].process is peer and peer.poll() is None

    offline = False
    finished.clear()
    ready.clear()
    continue_preparation.clear()
    local.set_controls(match.id, host.profile.id, "gamepad")
    try:
        assert ready.wait(timeout=5)
        if after_preparation == "unplug":
            attached = False
        elif after_preparation == "leave":
            local.leave(host.profile.id, session_id=match.id)
        elif after_preparation == "cancel":
            owner = MinecraftJourney(local=local)
            journey = MinecraftJourney()

            def call_owner(payload, **_kwargs):
                if payload == {"action": "view"}:
                    return local.view()
                return owner.request(payload, private_session=True)

            monkeypatch.setattr(journey._remote, "_call", call_owner)
            visible = journey.local_view()["players"][0]
            assert visible["preparingControls"] is True
            request = {
                "action": "local-cancel-controls",
                "componentId": "minecraft-java",
                "sessionId": match.id,
                "profileId": host.profile.id,
                "controlPreparationId": visible["controlPreparationId"],
            }
            with pytest.raises(SteamZeroError, match="preparação do controle mudou"):
                journey.request({**request, "controlPreparationId": ids.new_ulid()})
            cancelled = journey.request(request)["players"][0]
            assert cancelled["preparingControls"] and cancelled["controlPreparationCancelling"]
            assert cancelled["controlMode"] == "keyboard-mouse"
    finally:
        continue_preparation.set()
    assert finished.wait(timeout=5)
    switched = local.view()
    assert switched["sessionId"] == match.id
    assert match.clients[guest.profile.id].process is peer and peer.poll() is None
    if after_preparation == "leave":
        assert host.profile.id not in match.clients
        return
    if after_preparation == "cancel":
        assert match.clients[host.profile.id] is original and original.process.poll() is None
        assert not switched["players"][0]["preparingControls"]
        assert not switched["players"][0]["controlError"]
        return
    if after_preparation == "unplug":
        assert match.clients[host.profile.id] is original and original.process.poll() is None
        assert "Reconecte o gamepad" in switched["players"][0]["controlError"]
        return
    assert switched["players"][0]["controlMode"] == "gamepad"
    assert switched["players"][0]["joinMs"] == 400
    assert switched["players"][0]["switchingControls"]
    assert not switched["players"][0]["controlError"]
    assert original.process.poll() is not None


def test_memory_diagnostics_keep_the_peak_when_current_samples_fall_or_disappear(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = MinecraftProfiles().create("minecraft-java")
    player = LocalPlayer(profile, "Fabric", "26.3", "Host", lambda *_: pytest.fail("no launch"))
    server, process = object(), object()
    match = minecraft_local._Match(player, KWinTiling(enabled=False), phase="running")
    client = minecraft_local._Client(
        player,
        process,
        ClientLaunch(("fixture",)),
        ExitStack(),
        "auto",
        0,
        0.0,
        None,
        connection="connected",
        join_ms=1000,
    )
    match.clients[profile.id] = client
    local = MinecraftLocal()
    local._match = match
    samples: dict[object, int | None] = {server: 300, process: 200}
    monkeypatch.setattr(minecraft_local, "_process_tree_rss", samples.get)
    peers = ((profile.id, client),)

    local._sample_client_diagnostics(match, server, peers)
    samples.update({server: 240, process: 120})
    local._sample_client_diagnostics(match, server, peers)
    view = local.view()
    assert view["serverRssBytes"] == 240 and view["serverPeakRssBytes"] == 300
    assert view["players"][0]["rssBytes"] == 120 and view["players"][0]["peakRssBytes"] == 200

    samples.update({server: None, process: 260})
    local._sample_client_diagnostics(match, server, peers)
    view = local.view()
    assert view["serverRssBytes"] is None and view["serverPeakRssBytes"] == 300
    assert view["players"][0]["pane"] == 1 and view["players"][0]["peakRssBytes"] == 260

    # The sampled process can leave while the client list is unlocked.
    replacement = replace(client, process=object(), rss_bytes=None, peak_rss_bytes=None)
    match.clients[profile.id] = replacement
    samples[process] = 500
    local._sample_client_diagnostics(match, server, peers)
    assert client.peak_rss_bytes == 260
    assert replacement.rss_bytes is None and replacement.peak_rss_bytes is None


def test_tree_rss_ignores_children_without_a_resident_sample(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    process = SimpleNamespace(pid=123, poll=lambda: None)
    monkeypatch.setattr(minecraft_local, "_child_tree", lambda pid: [pid, 456])
    monkeypatch.setattr(minecraft_local, "Path", lambda _: tmp_path)
    for pid in ("123", "456"):
        (tmp_path / pid).mkdir()
        (tmp_path / pid / "status").write_text("State: Z (zombie)\n")
    assert minecraft_local._process_tree_rss(process) is None
    (tmp_path / "123/status").write_text("VmRSS: 24 kB\n")
    assert minecraft_local._process_tree_rss(process) == 24 * 1024


def test_bedrock_supervisor_uses_spawn_events_and_updates_four_profile_roster(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    log = tmp_path / "bedrock.log"
    log.touch()
    allowlists: list[tuple[str, ...]] = []
    authorized: list[dict[str, str]] = []
    allowlist_failures: list[tuple[str, ...]] = []
    join_allowlist_failures: list[tuple[str, ...]] = []
    leave_allowlist_failures: list[tuple[str, ...]] = []
    inject_join_allowlist_failure = False
    inject_leave_allowlist_failure = False
    inject_solo_allowlist_failure = False
    profiles = MinecraftProfiles()
    processes = []
    focused: list[int] = []
    keyboard_routes: SimpleQueue[tuple[int, tuple[int, ...]]] = SimpleQueue()
    overlay_frames: SimpleQueue[tuple[tuple[int, str | None], ...]] = SimpleQueue()
    relays = [ControllerRelay(lambda: None, lambda: False) for _ in range(5)]
    for relay in relays:
        relay.state = "available"
    gamepad_changes: list[tuple[ControllerRelay, bool]] = []

    def set_gameplay(relay, enabled):
        gamepad_changes.append((relay, enabled))

    monkeypatch.setattr(ControllerRelay, "set_gameplay", set_gameplay)

    def focus(_tiling, clients):
        focused.extend(client.pid for client in clients)
        return True

    monkeypatch.setattr(KWinTiling, "focus_game", focus)

    def sync_keyboard(_tiling, _clients, *, keyboard=None, gamepads=()):
        if keyboard is not None:
            keyboard_routes.put((keyboard.pid, tuple(process.pid for process in gamepads)))

    monkeypatch.setattr(KWinTiling, "sync", sync_keyboard)
    monkeypatch.setattr(minecraft_local.MinecraftAvatarOverlay, "available", True)

    def sync_avatars(_overlay, panels):
        if len(panels) == 4:
            overlay_frames.put(tuple((process.pid, emblem) for process, emblem in panels))

    monkeypatch.setattr(minecraft_local.MinecraftAvatarOverlay, "sync", sync_avatars)

    @contextmanager
    def dedicated(
        profile_id,
        names,
        cancel,
        *,
        accept_license,
        archive,
        xuids,
        source_world,
        resume_saved,
        preparation,
    ):
        assert accept_license and profile_id == players[0].profile.id
        assert archive == tmp_path / "Servidor Bedrock.zip"
        assert source_world is None and not resume_saved
        preparation("loading-world")
        server = subprocess.Popen(
            (sys.executable, "-c", "import sys; assert sys.stdin.readline().strip() == 'stop'"),
            stdin=subprocess.PIPE,
        )
        processes.append(server)
        allowlists.append(names)
        authorized.append(xuids)
        fixture = type("Fixture", (), {})()
        fixture.port, fixture.process, fixture.log = 19198, server, log

        def update_allowlist(names, *, xuids):
            if inject_join_allowlist_failure and len(join_allowlist_failures) < 2:
                join_allowlist_failures.append(names)
                raise OSError("temporary join allowlist failure")
            if inject_leave_allowlist_failure and not leave_allowlist_failures:
                leave_allowlist_failures.append(names)
                raise OSError("temporary leave allowlist failure")
            if inject_solo_allowlist_failure and names == ("Host Test",) and not allowlist_failures:
                allowlist_failures.append(names)
                raise OSError("temporary allowlist write failure")
            allowlists.append(names)
            authorized.append(xuids)

        fixture.update_allowlist = update_allowlist
        try:
            yield fixture
        finally:
            server.communicate(input=b"stop\n", timeout=3)
            if server.returncode == 0:
                world = paths.data_home()
                for name in ("minecraft-bedrock-worlds", profile_id, "worlds", "world"):
                    world /= name
                    world.mkdir(mode=0o700, exist_ok=True)
                (world / "level.dat").write_bytes(b"saved fixture")
                database = fs.ensure_private_child(world, "db")
                (database / "CURRENT").write_text("MANIFEST-000001\n")
                (database / "MANIFEST-000001").write_text("fixture")

    mode_requests: list[InputChoice] = []
    pad_id = "ab" * 12
    host_identity_valid = True
    guest_identity_valid = True

    def verify_host() -> None:
        if not host_identity_valid:
            raise SteamZeroError("E-TX-STALE-PLAN", detail="Conta do anfitrião mudou")

    def verify_guest() -> None:
        if not guest_identity_valid:
            raise SteamZeroError("E-TX-STALE-PLAN", detail="Conta do convidado mudou")

    def launch_for(relay, *, native: bool):
        @contextmanager
        def launch_mode(destination, _session, choice):
            assert destination.address == "127.0.0.1:19198"
            if native:
                mode_requests.append(choice)
            yield ClientLaunch(
                (sys.executable, "-c", _CLIENT),
                choice.mode,
                relay,
                native_touch=True,
                native_mode_restart=native,
                device_id=choice.device_id,
            )

        def launch(destination, session):
            return launch_mode(destination, session, InputChoice("gamepad", pad_id))

        return launch, launch_mode if native else None

    players = []
    verify_identity = {1: verify_host, 2: verify_guest}
    avatar_available = Event()

    def guest_avatar() -> str:
        if not avatar_available.is_set():
            raise OSError("arquivo de avatar indisponível")
        return "data:image/png;base64,guest"

    avatars = {1: lambda: "data:image/png;base64,host", 2: guest_avatar}
    for index, name in enumerate(("Host Test", "Guest1", "Guest2", "Guest3", "Guest4"), 1):
        launch, launch_mode = launch_for(relays[index - 1], native=index == 2)
        players.append(
            BedrockLocalPlayer(
                profiles.create("minecraft-bedrock"),
                "1.26.66.1",
                name,
                launch,
                xuid=str(index),
                avatar=avatars.get(index),
                command_for_mode=launch_mode,
                verify_profile=verify_identity.get(index),
            )
        )
    monkeypatch.setattr(minecraft_local, "serve_world", dedicated)
    service = MinecraftLocal()
    try:
        started = service.start(
            players[0],
            (),
            accept_license=True,
            split_screen=True,
            bedrock_archive=tmp_path / "Servidor Bedrock.zip",
        )
        assert started["componentId"] == "minecraft-bedrock"
        session_id = started["sessionId"]
        _phase(service, "running")
        assert service._match is not None
        wrong = io.BytesIO(b"Player Spawned: Host Test xuid: 99, pfid: null\n")
        minecraft_local._read_player_connections(service._match, wrong, False)
        assert service.view()["players"][0]["connection"] == "connecting"
        observed: dict[str, str] = {}
        for number, player in enumerate(players[:4], start=1):
            if number > 1:
                service.join(player, session_id=session_id)
            with log.open("a") as stream:
                stream.write(f"[test INFO] Player connected: {player.name}, xuid: {number}\n")
            _connections(service, {**observed, player.name: "connecting"})
            reported_name = "Xbox Host" if number == 1 else player.name
            with log.open("a") as stream:
                stream.write(
                    f"[test INFO] Player Spawned: {reported_name} xuid: {number}, pfid: null\n"
                )
            observed[reported_name] = "connected"
            _connections(service, observed)
            if number == 1:
                host_process = service._match.clients[player.profile.id].process
                with service._lock:
                    inject_join_allowlist_failure = True
                    with pytest.raises(OSError, match="temporary join allowlist failure"):
                        service.join(players[1], session_id=session_id)
                    inject_join_allowlist_failure = False
                    assert service.view()["allowlistPending"]
                assert join_allowlist_failures == [("Host Test", "Guest1"), ("Host Test",)]
                deadline = time.monotonic() + 4
                while service.view()["allowlistPending"] and time.monotonic() < deadline:
                    time.sleep(0.025)
                assert not service.view()["allowlistPending"]
                assert allowlists[-1] == ("Host Test",)
                assert service._match.clients[player.profile.id].process is host_process
                assert players[1].profile.id not in service._match.clients
        with pytest.raises(SteamZeroError, match="quatro"):
            service.join(players[4], session_id=session_id)
        with pytest.raises(SteamZeroError, match="A conta deste perfil mudou"):
            service.join(replace(players[1], xuid="6"), session_id=session_id)
        host_id, guest_id = players[0].profile.id, players[1].profile.id
        client = service._match.clients[host_id]
        original_pid = client.process.pid
        assert overlay_frames.get(timeout=3) == (
            (original_pid, "data:image/png;base64,host"),
            *(
                (service._match.clients[player.profile.id].process.pid, None)
                for player in players[1:4]
            ),
        )
        avatar_available.set()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            signed = overlay_frames.get(timeout=max(0, deadline - time.monotonic()))
            if signed[1][1] is not None:
                break
        else:
            pytest.fail("o painel do convidado não recuperou o avatar")
        assert signed[:2] == (
            (original_pid, "data:image/png;base64,host"),
            (service._match.clients[guest_id].process.pid, "data:image/png;base64,guest"),
        )
        memory = service.view()
        assert memory["serverRssBytes"] > 0
        assert all(row["rssBytes"] > 0 for row in memory["players"])
        changed = service.set_controls(session_id, host_id, "touch")
        assert changed["players"][0]["controlMode"] == "touch"
        changed = service.set_controls(session_id, host_id, "keyboard-mouse")
        assert changed["players"][0]["controlMode"] == "keyboard-mouse"
        assert keyboard_routes.get(timeout=3) == (
            original_pid,
            tuple(service._match.clients[player.profile.id].process.pid for player in players[1:4]),
        )
        with pytest.raises(SteamZeroError, match="reservados a outro jogador"):
            service.set_controls(session_id, guest_id, "keyboard-mouse")
        changed = service.set_controls(session_id, host_id, "gamepad")
        assert changed["players"][0]["controlMode"] == "gamepad"
        assert gamepad_changes == [(relays[0], False), (relays[0], False), (relays[0], True)]
        assert focused == [original_pid, original_pid]
        assert service._match.clients[host_id].process.pid == original_pid
        guest_process = service._match.clients[guest_id].process
        guest_identity_valid = False
        with pytest.raises(SteamZeroError, match="Conta do convidado mudou"):
            service.set_controls(session_id, guest_id, "touch")
        assert service._match.clients[guest_id].process is guest_process
        assert all(client.process.poll() is None for client in service._match.clients.values())
        guest_identity_valid = True
        with log.open("a") as stream:
            stream.write("[test INFO] Player disconnected: Guest1, xuid: 2, pfid: null\n")
        dropped = _connections(service, {**observed, "Guest1": "reconnecting"})
        initial_join_ms = dropped["players"][1]["joinMs"]
        assert initial_join_ms >= 0 and dropped["players"][1]["reconnectMs"] is None
        resumed = service.reconnect(
            guest_id, session_id=session_id, reconnect_id=dropped["players"][1]["reconnectId"]
        )
        assert resumed["players"][1]["connection"] == "connecting"
        assert guest_process.poll() is not None
        assert service._match.clients[guest_id].process.pid != guest_process.pid
        assert service._match.clients[host_id].process.pid == original_pid
        with log.open("a") as stream:
            stream.write("[test INFO] Player Spawned: Guest1 xuid: 2, pfid: null\n")
        restored = _connections(service, observed)["players"][1]
        reconnect_ms = restored["reconnectMs"]
        assert restored["joinMs"] == initial_join_ms and reconnect_ms >= 0

        roster = tuple(service._match.clients)
        peers = {
            key: person.process for key, person in service._match.clients.items() if key != guest_id
        }
        previous = service._match.clients[guest_id].process
        changed = service.set_controls(session_id, guest_id, "keyboard-mouse")
        assert changed["sessionId"] == session_id and changed["players"][1]["switchingControls"]
        assert changed["players"][1]["connection"] == "connecting"
        assert previous.poll() is not None
        assert mode_requests[-1] == InputChoice("keyboard-mouse", pad_id)
        assert tuple(service._match.clients) == roster
        with pytest.raises(SteamZeroError, match="Aguarde o jogador"):
            service.set_controls(session_id, guest_id, "touch")
        with log.open("a") as stream:
            stream.write("[test INFO] Player disconnected: Guest1, xuid: 2, pfid: null\n")
            stream.write("[test INFO] Player Spawned: Guest1 xuid: 2, pfid: null\n")
        switched = _connections(service, observed)["players"][1]
        assert not switched["switchingControls"]
        assert switched["joinMs"] == initial_join_ms and switched["reconnectMs"] == reconnect_ms
        current = service._match.clients[guest_id].process

        service.set_controls(session_id, guest_id, "touch")
        failed = service._match.clients[guest_id].process
        failed.terminate()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            restored = service.view()
            if restored["players"][1]["controlMode"] == "keyboard-mouse":
                break
            time.sleep(0.025)
        else:
            pytest.fail("o modo anterior não foi restaurado")
        assert "Retomando o controle anterior" in restored["message"]
        assert mode_requests[-2:] == [
            InputChoice("touch", pad_id),
            InputChoice("keyboard-mouse", pad_id),
        ]
        assert service._match.clients[guest_id].process not in (current, failed)
        assert tuple(service._match.clients) == roster
        assert len(processes) == 1 and processes[0].poll() is None
        assert all(service._match.clients[key].process is process for key, process in peers.items())
        with log.open("a") as stream:
            stream.write("[test INFO] Player Spawned: Guest1 xuid: 2, pfid: null\n")
        _connections(service, observed)

        departing = players[3]
        departing_process = service._match.clients[departing.profile.id].process
        remaining = {p.profile.id: service._match.clients[p.profile.id] for p in players[:3]}
        with service._lock:
            inject_leave_allowlist_failure = True
            after_leave = service.leave(departing.profile.id, session_id=session_id)
            assert after_leave["allowlistPending"] and after_leave["sessionId"] == session_id
            assert len(after_leave["players"]) == 3 and departing_process.poll() is not None
            assert all(service._match.clients[key] is value for key, value in remaining.items())
        deadline = time.monotonic() + 4
        while service.view()["allowlistPending"] and time.monotonic() < deadline:
            time.sleep(0.025)
        assert not service.view()["allowlistPending"]
        assert leave_allowlist_failures == [("Host Test", "Guest1", "Guest2")]
        assert authorized[-1] == {"Host Test": "1", "Guest1": "2", "Guest2": "3"}
        with pytest.raises(SteamZeroError, match="Use a mesma conta"):
            service.join(replace(departing, xuid="6"), session_id=session_id)
        service.join(departing, session_id=session_id)
        with log.open("a") as stream:
            stream.write("[test INFO] Player Spawned: Guest3 xuid: 4, pfid: null\n")
        _connections(service, observed)

        with pytest.raises(SteamZeroError, match="perfil anfitrião"):
            service.return_to_solo(guest_id, session_id=session_id)
        inject_solo_allowlist_failure = True
        pending = service.return_to_solo(host_id, session_id=session_id)
        assert pending["soloPending"] and len(pending["players"]) == 4
        solo = _connections(service, {"Xbox Host": "connected"})
        assert solo["allowlistPending"] and not solo["soloPending"]
        deadline = time.monotonic() + 4
        while service.view()["allowlistPending"] and time.monotonic() < deadline:
            time.sleep(0.025)
        assert not service.view()["allowlistPending"]
        assert allowlist_failures == [("Host Test",)]
        assert allowlists == [
            ("Host Test",),
            ("Host Test",),
            ("Host Test", "Guest1"),
            ("Host Test", "Guest1", "Guest2"),
            ("Host Test", "Guest1", "Guest2", "Guest3"),
            ("Host Test", "Guest1", "Guest2"),
            ("Host Test", "Guest1", "Guest2", "Guest3"),
            ("Host Test",),
        ]
        assert {"Host Test": "1", "Guest1": "2", "Guest2": "3", "Guest3": "4"} in authorized
        assert authorized[-1] == {"Host Test": "1"}
        assert len(processes) == 1 and processes[0].poll() is None

        service.join(players[1], session_id=session_id)
        with log.open("a") as stream:
            stream.write("[test INFO] Player Spawned: Guest1 xuid: 2, pfid: null\n")
        _connections(service, {"Xbox Host": "connected", "Guest1": "connected"})
        service.leave(host_id, session_id=session_id)
        _connections(service, {"Guest1": "connected"})
        guest_process = service._match.clients[guest_id].process
        with pytest.raises(SteamZeroError, match="Use a mesma conta"):
            service.join(replace(players[0], xuid="6"), session_id=session_id)
        assert authorized[-1] == {"Guest1": "2"}
        service.join(players[0], session_id=session_id)
        with log.open("a") as stream:
            stream.write("[test INFO] Player Spawned: Xbox Host xuid: 1, pfid: null\n")
        _connections(service, {"Guest1": "connected", "Xbox Host": "connected"})
        assert service._match.clients[guest_id].process is guest_process
        assert len(processes) == 1 and processes[0].poll() is None

        monkeypatch.setattr(KWinTiling, "lost", True)
        assert _phase(service, "stopped")["displayRecovery"]
        host_identity_valid = False
        with pytest.raises(SteamZeroError, match="Conta do anfitrião mudou"):
            service.display_recovery("minecraft-bedrock", host_id, session_id)
        host_identity_valid = True
        retry = service.display_recovery("minecraft-bedrock", host_id, session_id)
        assert retry["resumeSaved"] and retry["profileId"] == host_id
        assert "sourceWorld" not in retry and "instance" not in retry
    finally:
        service.close()


def test_official_server_stage_is_verified_and_the_cached_jar_works_without_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    version = "26.3"
    package = b"official jar bytes"
    jar_hash = hashlib.sha1(package, usedforsecurity=False).hexdigest()
    jar_url = f"https://piston-data.mojang.com/v1/objects/{jar_hash}/server.jar"
    descriptor = json.dumps(
        {
            "id": version,
            "javaVersion": {"majorVersion": 25},
            "downloads": {"server": {"size": len(package), "url": jar_url, "sha1": jar_hash}},
        }
    ).encode()
    descriptor_hash = hashlib.sha1(descriptor, usedforsecurity=False).hexdigest()
    url = f"https://piston-meta.mojang.com/v1/packages/{descriptor_hash}/{version}.json"
    index = json.dumps(
        {"versions": [{"type": "release", "id": version, "url": url, "sha1": descriptor_hash}]}
    ).encode()
    downloads: list[str] = []
    requests: list[str] = []
    transferred: list[tuple[int, int | None]] = []
    metadata_offline = False
    good_payload = False
    download_offline = False

    def fetch(request, _timeout):
        assert not metadata_offline
        address = request.full_url
        requests.append(address)
        if address == url:
            return net.FakeResponse(descriptor, address)
        # An interrupted body with incomplete JSON must be fetched again before parsing.
        return net.FakeResponse(
            index[:8] if len(requests) == 1 else index,
            address,
            headers={"content-length": str(len(index))},
        )

    def download(
        _client: Any, address: str, staging: Path, *, policy: net.NetworkPolicy, **_: Any
    ) -> None:
        assert address == jar_url and policy.allowed_hosts == {"piston-data.mojang.com"}
        assert policy.max_bytes == len(package)
        if staging.is_file() and staging.stat().st_size == len(package):
            return
        downloads.append(address)
        if download_offline:
            raise net.NetworkFailure("E-NET-OFFLINE", "conexão indisponível")
        observer = net._TRANSFER_OBSERVER.get()
        if observer is not None:
            observer.progress(4, len(package))
        staging.write_bytes(package if good_payload else b"x" * len(package))
        staging.chmod(0o600)

    metadata_client = net.HttpClient(transport=fetch, sleep=lambda _: None)
    monkeypatch.setattr(net.HttpClient, "download_resumable", download)
    monkeypatch.setattr(net, "HttpClient", lambda: metadata_client)

    def progress(current: int, total: int | None) -> None:
        transferred.append((current, total))

    with pytest.raises(SteamZeroError, match="JAR oficial divergente"):
        runtime.prepare_server(version, net.CancellationToken(), progress=progress)
    assert transferred == [(4, len(package))]
    assert not list((tmp_path / "data").rglob("server.jar"))
    assert not list((tmp_path / "data").rglob("*.partial"))

    good_payload = True
    staging = paths.data_home() / "minecraft-servers" / version / f"{jar_hash}.partial"
    fs.write_atomic(staging, b"x" * len(package))
    release, jar = runtime.prepare_server(version, net.CancellationToken())
    assert release.java_major == 25 and jar.read_bytes() == package
    assert stat.S_IMODE(jar.stat().st_mode) == 0o400
    metadata_offline = True
    assert runtime.prepare_server(version, net.CancellationToken()) == (release, jar)
    assert downloads == [jar_url, jar_url]
    assert requests == [runtime._INDEX, runtime._INDEX, url]

    previous_inode = jar.stat().st_ino
    matches = runtime._jar_matches

    def fail_cached_read(path: Path, release, cancel: net.CancellationToken) -> bool:
        if path == jar and path.stat().st_ino == previous_inode:
            raise OSError("erro de leitura durante a verificação")
        return matches(path, release, cancel)

    monkeypatch.setattr(runtime, "_jar_matches", fail_cached_read)
    download_offline = True
    with pytest.raises(SteamZeroError, match="Não foi possível baixar o servidor Java"):
        runtime.prepare_server(version, net.CancellationToken())
    assert jar.stat().st_ino == previous_inode

    fs.write_atomic(staging, package)
    assert runtime.prepare_server(version, net.CancellationToken()) == (release, jar)
    assert jar.stat().st_ino != previous_inode
    assert jar.read_bytes() == package
    assert stat.S_IMODE(jar.stat().st_mode) == 0o400
    assert not staging.exists()
    assert runtime.prepare_server(version, net.CancellationToken()) == (release, jar)
    assert downloads == [jar_url, jar_url, jar_url]


def test_shared_world_starts_before_first_client_and_survives_failed_join(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profiles = MinecraftProfiles()
    destinations: list[tuple[str, JavaDestination]] = []
    opened: set[str] = set()
    fail_reconnect: set[str] = set()
    relays = {
        name: ControllerRelay(lambda: None, lambda: False) for name in ("fixture0", "fixture1")
    }
    guest_device = "b" * 24
    restored_controls: list[InputChoice] = []
    focused: list[tuple[int, ...]] = []
    reconnect_panes: SimpleQueue[tuple[int, ...]] = SimpleQueue()
    for relay in relays.values():
        relay.state = "available"
    guest_touch = TouchChannel(tmp_path / "guest-touch")
    frame_channels = {name: TouchChannel(tmp_path / name) for name in relays}
    for channel in frame_channels.values():
        channel.directory.mkdir(mode=0o700)
    touch_requests: list[bool] = []
    desktop_requests: list[bool] = []
    touch_ready = False
    touch_refused = False
    monkeypatch.setattr(
        TouchChannel, "ready", lambda channel: channel == guest_touch and touch_ready
    )

    def switch_touch(channel: TouchChannel, enabled: bool) -> None:
        assert channel == guest_touch
        if touch_refused:
            raise SteamZeroError("E-COMPONENT-DEGRADED", detail="Toque recusado")
        touch_requests.append(enabled)

    monkeypatch.setattr(TouchChannel, "switch", switch_touch)

    def switch_desktop(channel: TouchChannel, allowed: bool) -> None:
        assert channel == guest_touch
        desktop_requests.append(allowed)

    monkeypatch.setattr(TouchChannel, "switch_desktop", switch_desktop)

    def focus(_tiling, processes):
        focused.append(tuple(process.pid for process in processes))
        return True

    monkeypatch.setattr(KWinTiling, "focus_game", focus)

    def sync_layout(_tiling, processes, *, keyboard=None, gamepads=()):
        if any(row["connection"] == "reconnecting" for row in local.view()["players"]):
            reconnect_panes.put(tuple(process.pid for process in processes))

    monkeypatch.setattr(KWinTiling, "sync", sync_layout)
    jar = tmp_path / "fixture.jar"
    jar.touch()
    release = runtime.ServerRelease("26.3", "0" * 40, 1, 25)
    observed_preparations = []

    def prepare(*_args, progress):
        progress(4, 8)
        observed_preparations.append(local.view()["preparationProgress"])
        return release, jar

    def system_java(*_args):
        observed_preparations.append(local.view()["preparationProgress"])
        return sys.executable, "-u", "-c", _SERVER

    monkeypatch.setattr(runtime, "prepare_server", prepare)
    monkeypatch.setattr(runtime, "system_java", system_java)

    def build(
        name: str,
        *,
        fail: bool = False,
        clean_exit: bool = False,
        connect: bool = True,
        cleanup_fails: bool = False,
        version: str = "26.3",
    ) -> LocalPlayer:
        profile = profiles.create("minecraft-java")

        @contextmanager
        def command(
            target: JavaDestination, session_id: str, requested: InputChoice | None = None
        ) -> Iterator[ClientLaunch]:
            assert target.kind == "server"
            assert target.value.startswith("127.0.0.1:")
            assert ids.is_ulid(session_id)
            destinations.append((name, target))
            opened.add(name)
            if fail or name in fail_reconnect:
                argv = (str(tmp_path / "missing-client"),)
            elif clean_exit:
                argv = (sys.executable, "-c", "pass")
            elif connect:
                argv = (
                    sys.executable,
                    "-c",
                    _CONNECTING_CLIENT,
                    target.value,
                    name,
                    str(tmp_path / f"disconnect-{name}"),
                )
            else:
                argv = (sys.executable, "-c", _CLIENT)
            try:
                relay = relays.get(name)
                mode = "gamepad" if relay is not None else "keyboard-mouse"
                if name in {"fixture2", "fixture3"}:
                    mode = "auto"
                if requested is not None:
                    restored_controls.append(requested)
                    mode = requested.mode
                yield ClientLaunch(
                    argv,
                    mode,
                    relay,
                    guest_touch if name == "fixture1" else None,
                    frame_channel=frame_channels.get(name),
                    desktop_input=guest_touch if name == "fixture1" else None,
                    device_id=guest_device if name == "fixture1" else None,
                    auto_keyboard=name == "fixture2",
                    auto_touch=name == "fixture3",
                )
            finally:
                opened.remove(name)
                if cleanup_fails:
                    raise OSError("temporary client cleanup failure")

        return LocalPlayer(
            profile,
            "Vanilla",
            version,
            name,
            command,
            account_id=hashlib.sha256(name.encode()).hexdigest()[:32],
            command_for_mode=command,
        )

    first, second, third, fourth = (build(f"fixture{number}") for number in range(4))
    first = replace(first, account_id="a821234567124ff1ad800123456789ab")
    preparing_controls = Event()
    controls_prepared = Event()

    def prepare_controls() -> None:
        observer = net._TRANSFER_OBSERVER.get()
        assert observer is not None
        observer.progress(3, 7)
        preparing_controls.set()
        assert controls_prepared.wait(timeout=8)

    renamed_host = replace(build("renamedHost"), account_id=first.account_id)
    local = MinecraftLocal()
    prism = ("/usr/bin/flatpak", "run", "--user", "org.prismlauncher.PrismLauncher")
    try:
        with pytest.raises(SteamZeroError, match="aceite"):
            local.start(first, prism, accept_license=False)
        assert not local.view()["eulaAccepted"]
        preparing_host = replace(first, prepare_client=prepare_controls)
        started = local.start(preparing_host, prism, accept_license=True)
        assert started["state"] == "starting" and ids.is_ulid(started["sessionId"])
        assert started["preparation"] == "client-preparation"
        assert started["serverReadyMs"] is None and started["firstPlayMs"] is None
        assert preparing_controls.wait(timeout=5)
        assert local.view()["preparation"] == "client-preparation"
        assert local.view()["preparationProgress"] == {"current": 3, "total": 7}
        assert observed_preparations == []
        local.stop(session_id=started["sessionId"])
        controls_prepared.set()
        _phase(local, "stopped")
        assert observed_preparations == []

        started = local.start(preparing_host, prism, accept_license=False)
        assert len(_phase(local, "running")["players"]) == 1
        assert observed_preparations[:2] == [{"current": 4, "total": 8}, None]
        ready_host = _connections(local, {"fixture0": "connected"})
        assert 0 <= ready_host["serverReadyMs"] <= ready_host["firstPlayMs"]
        assert 0 <= ready_host["players"][0]["joinMs"] <= ready_host["firstPlayMs"]
        assert local._match is not None
        host_pid = local._match.clients[first.profile.id].process.pid
        with socket.create_connection(("127.0.0.1", local._match.port), timeout=2) as outsider:
            outsider.sendall(b"fixture1\n")
            assert outsider.recv(64) == b"not allowlisted"
        with pytest.raises(SteamZeroError, match="partida Minecraft mudou"):
            local.join(second, session_id=ids.new_ulid())
        with pytest.raises(SteamZeroError, match="partida Minecraft mudou"):
            local.stop(session_id=ids.new_ulid())
        with pytest.raises(SteamZeroError, match="Use uma instância da versão"):
            local.join(build("wrongVersion", version="26.2"))
        with pytest.raises(SteamZeroError, match="Esta conta Microsoft já está no mundo local"):
            local.join(renamed_host)
        with pytest.raises(SteamZeroError, match="Prism não abriu"):
            local.join(build("failed", fail=True))
        assert opened == {"fixture0"}
        assert len(local.view()["players"]) == 1
        closed_before_join = build("closedBeforeJoin", clean_exit=True, cleanup_fails=True)
        roster = local.join(closed_before_join)["players"]
        assert roster[-1]["connection"] == "connecting"
        assert [row["pane"] for row in roster] == [1, None]
        rejected = _connections(local, {"fixture0": "connected"})
        assert rejected["failedProfileId"] == closed_before_join.profile.id
        assert "closedBeforeJoin" in rejected["message"]
        assert local._match.clients[first.profile.id].process.pid == host_pid
        with monkeypatch.context() as patch:
            patch.setattr(minecraft_local, "_CLIENT_JOIN_TIMEOUT", 0.2)
            unconfirmed = build("unconfirmed", connect=False, cleanup_fails=True)
            pending = local.join(unconfirmed)
            assert pending["players"][-1]["connection"] == "connecting"
            expired = _connections(local, {"fixture0": "connected"})
            assert "unconfirmed não entrou no mundo a tempo" in expired["message"]
            assert expired["failedProfileId"] == unconfirmed.profile.id
            assert local._match.clients[first.profile.id].process.pid == host_pid
            assert opened == {"fixture0"}
        warnings = [record for record in caplog.records if record.name == minecraft_local.__name__]
        assert len(warnings) == 2
        assert all(
            "Falha ao liberar recursos do cliente Minecraft" in row.message for row in warnings
        )
        session_id = started["sessionId"]
        assert local.capture_menu(session_id, "primary-menu")["accepted"]
        with pytest.raises(SteamZeroError, match="menu já está aberto"):
            local.capture_menu(session_id, "another-menu")
        for count, player in enumerate((second, third, fourth), start=2):
            admitted = local.join(player)
            assert len(admitted["players"]) == count
            assert admitted["failedProfileId"] == unconfirmed.profile.id
            observed = _connections(
                local, {f"fixture{number}": "connected" for number in range(count)}
            )
            assert [row["pane"] for row in observed["players"]] == list(range(1, count + 1))
        assert [
            (row["controlMode"], row["keyboardReserved"]) for row in local.view()["players"][2:]
        ] == [("auto", True), ("auto", False)]
        assert relays["fixture0"]._menu_until == relays["fixture1"]._menu_until
        assert relays["fixture1"]._menu_until > time.monotonic()
        assert local._match is not None
        guest_pid = local._match.clients[second.profile.id].process.pid
        for name, sample in (
            ("fixture0", "120 2000000000 20000000\n"),
            ("fixture1", "60 2000000000 45000000\n"),
        ):
            fs.write_atomic_text(frame_channels[name].directory / "frames", sample)
        deadline = time.monotonic() + 5
        samples = []
        while time.monotonic() < deadline:
            samples = [row["frameTiming"] for row in local.view()["players"]]
            if samples[0] is not None and samples[1] is not None:
                break
            time.sleep(0.04)
        assert samples == [
            {"samples": 120, "durationNs": 2_000_000_000, "p95Ns": 20_000_000},
            {"samples": 60, "durationNs": 2_000_000_000, "p95Ns": 45_000_000},
            None,
            None,
        ]
        disconnect = tmp_path / "disconnect-fixture1"
        disconnect.touch()
        ready = {f"fixture{number}": "connected" for number in range(4)}
        reconnecting = _connections(local, {**ready, "fixture1": "reconnecting"})
        assert reconnecting["players"][1]["pane"] == 2
        assert reconnecting["players"][1]["frameTiming"] is None
        join_ms = reconnecting["players"][1]["joinMs"]
        assert join_ms >= 0
        assert reconnect_panes.get(timeout=3) == tuple(
            local._match.clients[player.profile.id].process.pid
            for player in (first, second, third, fourth)
        )
        relays["fixture1"].state = "disconnected"
        with pytest.raises(SteamZeroError, match="Reconecte o gamepad"):
            local.reconnect(
                second.profile.id,
                session_id=session_id,
                reconnect_id=reconnecting["players"][1]["reconnectId"],
            )
        assert local._match.clients[second.profile.id].process.pid == guest_pid
        relays["fixture1"].state = "available"
        stale_frames = frame_channels["fixture1"].directory / "frames"
        fs.write_atomic_text(stale_frames, "30 2000000000 90000000\n")
        disconnect.unlink()
        rejoined = _connections(local, ready)["players"][1]
        assert rejoined["joinMs"] == join_ms
        assert rejoined["reconnectMs"] >= 0
        assert rejoined["frameTiming"] is None and not stale_frames.exists()
        assert local._match.clients[second.profile.id].process.pid == guest_pid
        stale_retry = reconnecting["players"][1]["reconnectId"]
        duplicate = local.reconnect(
            second.profile.id, session_id=session_id, reconnect_id=stale_retry
        )
        assert duplicate["players"][1]["connection"] == "connected"
        assert local._match.clients[second.profile.id].process.pid == guest_pid
        peers = {
            p.profile.id: local._match.clients[p.profile.id].process for p in (first, third, fourth)
        }
        local.set_controls(session_id, second.profile.id, "keyboard-mouse")
        disconnect.touch()
        dropped = _connections(local, {**ready, "fixture1": "reconnecting"})
        reconnect_id = dropped["players"][1]["reconnectId"]
        assert reconnect_id != stale_retry
        with pytest.raises(SteamZeroError, match="conexão deste jogador mudou"):
            local.reconnect(second.profile.id, session_id=session_id, reconnect_id=stale_retry)
        with pytest.raises(SteamZeroError, match="partida Minecraft mudou"):
            local.reconnect(second.profile.id, session_id=ids.new_ulid(), reconnect_id=reconnect_id)
        with local._lock:
            peak_before = local.view()["players"][1]["peakRssBytes"]
            assert peak_before > 0
            restarted_client = local.reconnect(
                second.profile.id, session_id=session_id, reconnect_id=reconnect_id
            )
            assert local._match.clients[second.profile.id].hold_pane
        assert restarted_client["players"][1]["controlMode"] == "keyboard-mouse"
        assert restarted_client["players"][1]["joinMs"] == join_ms
        assert restarted_client["players"][1]["peakRssBytes"] == peak_before
        assert restarted_client["players"][1]["reconnectMs"] is None
        assert restored_controls == [InputChoice("keyboard-mouse", guest_device)]
        assert [row["profileId"] for row in restarted_client["players"]] == [
            player.profile.id for player in (first, second, third, fourth)
        ]
        replacement = local._match.clients[second.profile.id].process
        assert replacement.pid != guest_pid
        disconnect.unlink()
        duplicate = local.reconnect(
            second.profile.id, session_id=session_id, reconnect_id=reconnect_id
        )
        assert duplicate["sessionId"] == session_id
        restored = _connections(local, ready)
        assert restored["players"][1]["joinMs"] == join_ms
        assert restored["players"][1]["reconnectMs"] >= 0
        assert restored["firstPlayMs"] == ready_host["firstPlayMs"]
        assert local._match.clients[second.profile.id].process is replacement
        assert all(
            local._match.clients[identifier].process is process
            for identifier, process in peers.items()
        )
        guest_pid = replacement.pid
        changed = local.set_controls(session_id, second.profile.id, "keyboard-mouse")
        assert [entry["controlMode"] for entry in changed["players"]][:2] == [
            "gamepad",
            "keyboard-mouse",
        ]
        assert not relays["fixture1"]._gameplay and relays["fixture0"]._gameplay
        with pytest.raises(SteamZeroError, match="menu da partida mudou"):
            local.focus_game(session_id, menu_token="another-menu")
        assert local.focus_game(
            session_id, menu_token="primary-menu", profile_id=second.profile.id
        )["accepted"]
        assert focused == [(guest_pid,)]
        assert local.focus_game(session_id, profile_id=second.profile.id)["accepted"]
        assert focused == [(guest_pid,), (guest_pid,)]
        assert not local.focus_game(session_id, profile_id=ids.new_ulid())["accepted"]
        assert focused[-1] == (guest_pid,) and len(focused) == 2
        assert relays["fixture1"]._menu_until == 0
        local.set_controls(session_id, second.profile.id, "gamepad")
        assert relays["fixture1"]._gameplay
        with pytest.raises(SteamZeroError, match="modo de controle"):
            local.set_controls(session_id, second.profile.id, "touch")
        touch_ready = True
        assert "touch" in local.view()["players"][1]["controlModes"]
        touch_refused = True
        with pytest.raises(SteamZeroError, match="Toque recusado"):
            local.set_controls(session_id, second.profile.id, "touch")
        assert local.view()["players"][1]["controlMode"] == "gamepad"
        assert relays["fixture1"]._gameplay
        touch_refused = False
        local.set_controls(session_id, second.profile.id, "touch")
        assert local.view()["players"][1]["controlMode"] == "touch"
        assert not relays["fixture1"]._gameplay and relays["fixture0"]._gameplay
        local.set_controls(session_id, second.profile.id, "gamepad")
        assert touch_requests == [True, False]
        assert desktop_requests == [True, False, True, False, True, False]
        local.set_controls(session_id, second.profile.id, "auto")
        assert len(desktop_requests) == 6
        local.set_controls(session_id, second.profile.id, "keyboard-mouse")
        local.set_controls(session_id, second.profile.id, "auto")
        assert desktop_requests[6:] == [True, False]
        assert relays["fixture1"]._gameplay
        assert local._match.clients[second.profile.id].process.pid == guest_pid
        local.capture_menu(session_id, "guest-menu", profile_id=second.profile.id)
        assert relays["fixture0"]._menu_token is None
        assert relays["fixture1"]._menu_token == "guest-menu"
        relays["fixture0"]._navigate("left")
        relays["fixture1"]._menu_events.append((time.monotonic() - 1, "accept"))
        relays["fixture1"]._navigate("down")
        with pytest.raises(SteamZeroError, match="menu da partida mudou"):
            local.read_menu(session_id, "primary-menu")
        assert local.read_menu(session_id, "guest-menu")["commands"] == ["down"]
        assert local.read_menu(session_id, "guest-menu")["commands"] == []
        menu_deadline = relays["fixture1"]._menu_until
        relays["fixture0"].state = "disconnected"
        relays["fixture1"].state = "disconnected"
        assert local.read_menu(session_id, "guest-menu")["commands"] == []
        assert relays["fixture1"]._menu_token == "guest-menu"
        relays["fixture0"].state = "available"
        relays["fixture0"]._navigate("left")
        relays["fixture1"]._navigate("accept")
        assert local.read_menu(session_id, "guest-menu")["commands"] == []
        assert relays["fixture0"]._menu_token == "guest-menu"
        assert relays["fixture1"]._menu_token is None
        assert relays["fixture0"]._menu_until == relays["fixture1"]._menu_until == menu_deadline
        relays["fixture1"].state = "available"
        relays["fixture0"]._navigate("right")
        assert local.read_menu(session_id, "guest-menu")["commands"] == ["right"]
        assert not relays["fixture1"].read_menu("guest-menu")
        assert local._match.clients[first.profile.id].process.pid == host_pid
        assert local._match.clients[second.profile.id].process.pid == replacement.pid
        local.focus_game(session_id, menu_token="guest-menu")
        fourth_drop = tmp_path / "disconnect-fixture3"
        fourth_drop.touch()
        dropped = _connections(local, {**ready, "fixture3": "reconnecting"})
        fail_reconnect.add("fixture3")
        with pytest.raises(SteamZeroError, match="Prism não abriu"):
            local.reconnect(
                fourth.profile.id,
                session_id=session_id,
                reconnect_id=dropped["players"][3]["reconnectId"],
            )
        assert local.view()["failedProfileId"] == fourth.profile.id
        _connections(local, {name: state for name, state in ready.items() if name != "fixture3"})
        assert local._match.clients[first.profile.id].process.pid == host_pid
        assert local._match.clients[second.profile.id].process is replacement
        fail_reconnect.clear()
        fourth_drop.unlink()
        with pytest.raises(SteamZeroError, match="Use a mesma conta"):
            local.join(replace(fourth, account_id="1" * 32), session_id=session_id)
        local.join(fourth, session_id=session_id)
        _connections(local, ready)
        with pytest.raises(SteamZeroError, match="quatro clientes"):
            local.join(build("fixtureExtra"))
        endpoint = destinations[0][1].value
        assert {destination.value for _, destination in destinations} == {endpoint}
        with pytest.raises(SteamZeroError, match="partida Minecraft mudou"):
            local.return_to_solo(first.profile.id, session_id=ids.new_ulid())

        for target in (3, 2):
            roster = (first, second, third, fourth)
            retained = {
                player.profile.id: local._match.clients[player.profile.id].process
                for player in roster[:target]
            }
            with local._lock:
                pending = local.resize_players(
                    first.profile.id, session_id=session_id, player_count=target
                )
                assert pending["targetPlayerCount"] == target and not pending["soloPending"]
                assert len(pending["players"]) == 4
                with pytest.raises(SteamZeroError, match="ajuste do número"):
                    local.return_to_solo(first.profile.id, session_id=session_id)
            reduced = _connections(
                local, {f"fixture{index}": "connected" for index in range(target)}
            )
            assert reduced["sessionId"] == session_id and reduced["targetPlayerCount"] is None
            assert tuple(local._match.clients) == tuple(retained)
            assert all(
                local._match.clients[key].process is child and child.poll() is None
                for key, child in retained.items()
            )
            for index in range(target, 4):
                local.join(roster[index], session_id=session_id)
                _connections(
                    local, {f"fixture{number}": "connected" for number in range(index + 1)}
                )

        leave_client = local._leave_client

        def cannot_close_fourth(match, identifier):
            if identifier == fourth.profile.id:
                raise SteamZeroError("E-COMPONENT-DEGRADED", detail="Encerramento pendente")
            return leave_client(match, identifier)

        with monkeypatch.context() as delayed:
            delayed.setattr(local, "_leave_client", cannot_close_fourth)
            with local._lock:
                assert local.return_to_solo(first.profile.id, session_id=session_id)["soloPending"]
                with pytest.raises(SteamZeroError, match="retorno a um jogador"):
                    local.join(fourth, session_id=session_id)
            remaining = _connections(local, {"fixture0": "connected", "fixture3": "connected"})
            assert "ainda estão encerrando" in remaining["message"]
            assert local._match.clients[first.profile.id].process.pid == host_pid
        assert local.return_to_solo(first.profile.id, session_id=session_id)["soloPending"]
        solo = _connections(local, {"fixture0": "connected"})
        assert not solo["soloPending"] and solo["sessionId"] == session_id
        assert local._match.clients[first.profile.id].process.pid == host_pid
        assert not local.return_to_solo(first.profile.id, session_id=session_id)["soloPending"]
        assert opened == {"fixture0"}
        host_drop = tmp_path / "disconnect-fixture0"
        host_drop.touch()
        last_profile = _connections(local, {"fixture0": "reconnecting"})["players"][0]
        waiting = local.release_for_recovery(
            first.profile.id, session_id=session_id, reconnect_id=last_profile["reconnectId"]
        )
        assert waiting["sessionId"] == session_id and waiting["state"] == "running"
        assert waiting["players"] == [] and waiting["recoverySecondsRemaining"] > 0
        assert not opened
        host_drop.unlink()
        local.join(first, session_id=session_id)
        returned = _connections(local, {"fixture0": "connected"})
        assert returned["sessionId"] == session_id and returned["recoverySecondsRemaining"] is None
        assert returned["players"][0]["controlMode"] == last_profile["controlMode"]
        assert destinations[-1][1].value == endpoint

        resumed_client = local._match.clients[first.profile.id]
        resumed_client.process.terminate()
        waiting = _connections(local, {})
        assert waiting["state"] == "running" and waiting["recoverySecondsRemaining"] > 0
        with local._lock:
            local._match.empty_recovery_until = time.monotonic() - 1
        saved_after_timeout = _phase(local, "stopped")
        assert "O tempo para recuperar a conta terminou" in saved_after_timeout["message"]
        _phase(local, "stopped")
        assert not opened
        (save,) = list((tmp_path / "data").rglob("level.dat"))
        assert save.read_text() == "1"

        with pytest.raises(SteamZeroError, match="Mundo compartilhado salvo indisponível"):
            local.start(second, prism, accept_license=False, resume_saved=True)
        restarted = local.start(
            first, prism, accept_license=False, resume_saved=True, split_screen=True
        )
        assert restarted["state"] == "starting" and restarted["sessionId"] != started["sessionId"]
        assert len(_phase(local, "running")["players"]) == 1
        _connections(local, {"fixture0": "connected"})
        assert len(local.join(second)["players"]) == 2
        changed = local.set_controls(restarted["sessionId"], second.profile.id, "keyboard-mouse")
        assert "keyboard-mouse" not in changed["players"][0]["controlModes"]
        _connections(local, {"fixture0": "connected", "fixture1": "connected"})
        local.capture_menu(restarted["sessionId"], "split-keyboard", profile_id=first.profile.id)
        relays["fixture0"].state = "disconnected"
        assert local.focus_game(
            restarted["sessionId"], menu_token="split-keyboard", profile_id=first.profile.id
        )["accepted"]
        assert focused[-1] == (local._match.clients[second.profile.id].process.pid,)
        relays["fixture0"].state = "available"
        with pytest.raises(SteamZeroError, match="já estão reservados"):
            local.set_controls(restarted["sessionId"], first.profile.id, "keyboard-mouse")
        with pytest.raises(SteamZeroError, match="já estão reservados"):
            local.join(third)
        assert "fixture2" not in opened
        assert local.view()["players"][0]["controlMode"] == "gamepad"
        local.leave(first.profile.id, session_id=restarted["sessionId"])
        remaining = _connections(local, {"fixture1": "connected"})
        assert remaining["hostProfileId"] == first.profile.id
        with pytest.raises(SteamZeroError, match="Esta conta Microsoft já está no mundo local"):
            local.join(renamed_host, session_id=restarted["sessionId"])
        local.join(first, session_id=restarted["sessionId"])
        _connections(local, {"fixture0": "connected", "fixture1": "connected"})
        local.leave(second.profile.id)
        assert len(local.join(third)["players"]) == 2
        local.leave(third.profile.id)
        with pytest.raises(SteamZeroError, match="partida Minecraft mudou"):
            local.leave(first.profile.id, session_id=started["sessionId"])
        assert local.leave(first.profile.id)["state"] == "stopping"
        _phase(local, "stopped")
        assert save.read_text() == "2"

        instance = first.profile.directory / "launcher" / "instances" / first.instance
        original = instance / ".minecraft" / "saves" / "Original" / "level.dat"
        original.parent.mkdir(parents=True)
        original.write_text("7")
        (instance / "instance.cfg").touch()
        (instance / "mmc-pack.json").write_text(
            json.dumps({"components": [{"uid": "net.minecraft", "version": first.version}]})
        )
        accounts: list[str | None] = []
        copy_world = minecraft_local.import_world

        def import_observed(profile, source, destination, cancel, *, java_host_account=None):
            accounts.append(java_host_account)
            copy_world(profile, source, destination, cancel, java_host_account=java_host_account)

        monkeypatch.setattr(minecraft_local, "import_world", import_observed)
        copied = local.start(
            first, prism, accept_license=False, source_world="Original", split_screen=True
        )
        _phase(local, "running")
        assert first.version == "26.3" and accounts == [first.account_id]
        _connections(local, {"fixture0": "connected"})
        local.join(second, session_id=copied["sessionId"])
        _connections(local, {"fixture0": "connected", "fixture1": "connected"})
        imported = save.parents[1] / "imports" / "Original" / "world" / "level.dat"
        directory = imported.parents[1]
        hold = directory / "hold-save"
        hold.touch()
        monkeypatch.setattr(KWinTiling, "lost", property(lambda _: True))
        _phase(local, "stopping")
        assert local.view()["displayRecovery"] is False
        assert imported.read_text() == "7"
        hold.unlink()
        saved = _phase(local, "stopped")
        assert saved["displayRecovery"] and "mundo foi salvo" in saved["message"]
        assert (
            original.read_text() == "7" and imported.read_text() == "8" and save.read_text() == "2"
        )
        with pytest.raises(SteamZeroError, match="retomada desta partida"):
            local.display_recovery("minecraft-java", second.profile.id, copied["sessionId"])
        with pytest.raises(SteamZeroError, match="partida Minecraft mudou"):
            local.display_recovery("minecraft-java", first.profile.id, started["sessionId"])
        target = local.display_recovery("minecraft-java", first.profile.id, copied["sessionId"])
        assert target["instance"] == first.instance and target["resumeVersion"] == first.version
        assert target["sourceWorld"] == "Original" and target["splitScreen"] is True

        original.unlink()
        os.utime(imported, ns=(1, 1))
        (directory / "keep-save-timestamp").touch()
        default_save_time = minecraft_local.saved_world_time(
            first.profile, first.instance, first.version
        )
        assert default_save_time is not None
        monkeypatch.setattr(KWinTiling, "lost", False)
        resumed = local.start(
            first,
            prism,
            accept_license=target["acceptLicense"],
            source_world=target["sourceWorld"],
            resume_saved=True,
            split_screen=target["splitScreen"],
            compose=False,
        )
        assert resumed["sessionId"] != copied["sessionId"]
        assert _phase(local, "running")["layout"] == "disabled"
        local.stop()
        _phase(local, "stopped")
        assert imported.read_text() == "9" and not original.exists()
        assert imported.stat().st_mtime_ns == 1
        confirmed = minecraft_local.saved_world_time(
            first.profile, first.instance, first.version, "Original"
        )
        assert confirmed is not None and confirmed > default_save_time

        (directory / "reject-save").touch()
        local.start(first, prism, accept_license=False, source_world="Original", resume_saved=True)
        _phase(local, "running")
        interrupted_stamp = time.time_ns() + 1_000_000_000
        os.utime(imported, ns=(interrupted_stamp, interrupted_stamp))
        local.stop()
        stop_failed = _phase(local, "failed")
        assert "sem confirmar a gravação do mundo" in stop_failed["message"]
        assert stop_failed["displayRecovery"] is False and imported.read_text() == "9"
        assert (
            minecraft_local.saved_world_time(
                first.profile, first.instance, first.version, "Original"
            )
            == confirmed
        )

        failed = local.start(
            first, prism, accept_license=False, source_world="Original", resume_saved=True
        )
        _phase(local, "running")
        monkeypatch.setattr(KWinTiling, "lost", True)
        assert not _phase(local, "failed")["displayRecovery"]
        assert imported.read_text() == "9"
        with pytest.raises(SteamZeroError, match="retomada desta partida"):
            local.display_recovery("minecraft-java", first.profile.id, failed["sessionId"])
    finally:
        controls_prepared.set()
        local.close()
