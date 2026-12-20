# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import io
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from steamzero.adapters import minecraft_bedrock_server_probe as probe
from steamzero.adapters import minecraft_bedrock_world as worlds
from steamzero.adapters import minecraft_server_console
from steamzero.adapters.minecraft_profiles import MinecraftProfiles
from steamzero.core import net
from steamzero.core.errors import SteamZeroError

_NETHERNET_SERVER = """
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        assert self.path == "/v1/join"
        body = b'{"protocol":2225}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

def echo_udp(udp):
    body, address = udp.recvfrom(64)
    udp.sendto(body, address)

for port in range(19140, 19148):
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(("0.0.0.0", port))
    threading.Thread(target=echo_udp, args=(udp,), daemon=True).start()
http = HTTPServer(("0.0.0.0", 19132), Handler)
threading.Thread(target=http.serve_forever, daemon=True).start()
print("Server started.", flush=True)
"""


def test_rejects_exit_before_bedrock_readiness() -> None:
    with pytest.raises(SteamZeroError, match="erro controlado"):
        probe._run_probe(
            (sys.executable, "-c", "print('erro controlado'); raise SystemExit(1)"),
            net.CancellationToken(),
        )


def test_rejects_failed_bedrock_shutdown() -> None:
    with pytest.raises(SteamZeroError, match="encerrou normalmente"):
        probe._run_probe(
            (
                sys.executable,
                "-c",
                "print('Server started.', flush=True); input(); raise SystemExit(1)",
            ),
            net.CancellationToken(),
        )


def test_persistent_bedrock_rejects_an_exit_failure_already_observed() -> None:
    with subprocess.Popen((sys.executable, "-c", "raise SystemExit(7)")) as child:
        assert child.wait(timeout=2) == 7
        with pytest.raises(SteamZeroError, match="pode não ter sido gravado"):
            probe._stop_persistent_server(child)


def test_recent_bedrock_copy_tracks_a_confirmed_shutdown_without_level_dat_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = MinecraftProfiles().create("minecraft-bedrock")
    root = tmp_path / "data" / "steamzero" / "minecraft-bedrock-worlds"
    owner = root / profile.id
    copy = owner / "imports" / "Archived"
    for folder in (root, owner, copy.parent, copy):
        folder.mkdir(mode=0o700)
    for directory, stamp in ((owner, 20), (copy, 10)):
        saves = directory / "worlds"
        saves.mkdir(mode=0o700)
        world = saves / "world"
        database = world / "db"
        database.mkdir(parents=True)
        (database / "CURRENT").write_text("MANIFEST-000001\n")
        (database / "MANIFEST-000001").write_text("world")
        level = world / "level.dat"
        level.write_text("metadata")
        os.utime(level, ns=(stamp, stamp))
    monkeypatch.setattr(worlds.shutil, "which", lambda _: "/fixture/bwrap")
    monkeypatch.setattr(worlds, "prepare_package", lambda *_a, **_kw: tmp_path / "package")
    monkeypatch.setattr(
        worlds.BedrockLocalNetwork,
        "create",
        lambda *_a, **_kw: SimpleNamespace(transport_properties=lambda: ""),
    )
    shutdown_failed = False

    @contextmanager
    def run(*_args):
        yield SimpleNamespace(port=19199)
        if shutdown_failed:
            raise SteamZeroError("E-TX-VERIFY-FAILED", detail="Gravação não confirmada.")

    monkeypatch.setattr(worlds, "run_persistent_server", run)
    cancel = net.CancellationToken()
    assert worlds.recent_shared_bedrock_world(profile.id) == {}
    with worlds.serve_world(profile.id, ("Host",), cancel, accept_license=True, resume_saved=True):
        pass
    with worlds.serve_world(
        profile.id,
        ("Host",),
        cancel,
        accept_license=True,
        source_world="Archived",
        resume_saved=True,
    ):
        pass
    assert (copy / "worlds/world/level.dat").stat().st_mtime_ns == 10
    assert worlds.recent_shared_bedrock_world(profile.id) == {"sourceWorld": "Archived"}
    shutdown_failed = True
    with (
        pytest.raises(SteamZeroError, match="Gravação não confirmada"),
        worlds.serve_world(profile.id, ("Host",), cancel, accept_license=True, resume_saved=True),
    ):
        newer = time.time_ns() + 1_000_000_000
        os.utime(owner / "worlds/world/level.dat", ns=(newer, newer))
    assert worlds.recent_shared_bedrock_world(profile.id) == {"sourceWorld": "Archived"}


def test_failed_first_bedrock_start_keeps_the_import_for_retry_without_changing_recent_world(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = MinecraftProfiles().create("minecraft-bedrock")
    owner = tmp_path / "data/steamzero/minecraft-bedrock-worlds" / profile.id
    existing = owner / "worlds/world"
    source = (
        profile.directory
        / ".var/app/io.mrarm.mcpelauncher/data/mcpelauncher/games/com.mojang/minecraftWorlds"
        / "RetryWorld"
    )
    for world in (existing, source):
        database = world / "db"
        database.mkdir(parents=True, mode=0o700)
        (database / "CURRENT").write_text("MANIFEST-000001\n")
        (database / "MANIFEST-000001").write_text("fixture")
        (world / "level.dat").write_text("saved progress")
    for directory in (owner.parent, owner, existing.parent):
        directory.chmod(0o700)
    os.utime(existing / "level.dat", ns=(10, 10))
    monkeypatch.setattr(worlds.shutil, "which", lambda _: "/fixture/bwrap")
    monkeypatch.setattr(worlds, "prepare_package", lambda *_a, **_kw: tmp_path / "package")

    def unavailable(*_args, **_kwargs):
        raise SteamZeroError("E-NET-OFFLINE", detail="Rede local indisponível.")

    monkeypatch.setattr(worlds.BedrockLocalNetwork, "create", unavailable)
    options = {"accept_license": True, "source_world": source.name}
    with (
        pytest.raises(SteamZeroError, match="Rede local indisponível"),
        worlds.serve_world(profile.id, ("Host",), net.CancellationToken(), **options),
    ):
        pytest.fail("network failure must stop before launching the server")

    copied = owner / "imports" / source.name / "worlds/world/level.dat"
    assert copied.read_text() == (source / "level.dat").read_text() == "saved progress"
    assert worlds.has_shared_bedrock_world(profile.id, source.name)
    assert worlds.recent_shared_bedrock_world(profile.id) == {}

    (source / "level.dat").write_text("later solo progress")
    monkeypatch.setattr(
        worlds.BedrockLocalNetwork,
        "create",
        lambda *_a, **_kw: SimpleNamespace(transport_properties=lambda: ""),
    )

    @contextmanager
    def run(*_args):
        yield SimpleNamespace(port=19199)

    monkeypatch.setattr(worlds, "run_persistent_server", run)
    with worlds.serve_world(profile.id, ("Host",), net.CancellationToken(), **options):
        assert copied.read_text() == "saved progress"
    assert (source / "level.dat").read_text() == "later solo progress"
    assert worlds.recent_shared_bedrock_world(profile.id) == {"sourceWorld": source.name}


def test_fixture_process_uses_private_network_and_writable_world(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bwrap = shutil.which("bwrap")
    if bwrap is None or not Path("/usr/bin/bash").exists():
        pytest.skip("Bubblewrap ou Bash indisponível")
    available = subprocess.run(
        (*probe._probe_command(bwrap, tmp_path, tmp_path)[:-1], "/usr/bin/true"),
        capture_output=True,
        timeout=5,
        check=False,
    )
    if b"Operation not permitted" in available.stderr or b"No permissions" in available.stderr:
        pytest.skip(available.stderr.decode(errors="replace"))
    assert available.returncode == 0, available.stderr.decode(errors="replace")
    monkeypatch.setattr(probe, "_verified_cached", lambda *_: True)
    package = tmp_path / "package"
    package.mkdir()
    original_settings = package / "server.properties"
    original_settings.write_text("package=unchanged\n")
    fixture = package / "bedrock_server"
    net_namespace = os.readlink("/proc/self/ns/net")
    fixture.write_text(
        "#!/usr/bin/bash\n"
        "set -eu\n"
        f'[[ $(/usr/bin/readlink /proc/self/ns/net) != "{net_namespace}" ]]\n'
        '[[ "$HOME" == /world ]]\n'
        '[[ "$PWD" == /world ]]\n'
        '/usr/bin/grep -qx "online-mode=true" server.properties\n'
        '/usr/bin/grep -qx "allow-list=true" server.properties\n'
        "if (echo drift > /runtime/server.properties) 2>/dev/null; then exit 12; fi\n"
        "/usr/bin/mkdir worlds\n"
        "echo 'Server started.'\n"
        "read -r command\n"
        '[[ "$command" == stop ]]\n'
    )
    fixture.chmod(0o500)
    assert probe.probe_package(package, net.CancellationToken()) >= 0
    assert original_settings.read_text() == "package=unchanged\n"
    assert not (package / "worlds").exists()
    assert list(tmp_path.iterdir()) == [package]


def test_bedrock_network_probe_observes_a_reply_through_pasta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if shutil.which("pasta") is None or shutil.which("bwrap") is None:
        pytest.skip("Pasta ou Bubblewrap indisponível")
    monkeypatch.setattr(probe, "_verified_cached", lambda *_: True)
    package = tmp_path / "package"
    package.mkdir()
    fixture = package / "bedrock_server"
    fixture.write_text(
        "#!/usr/bin/python3\n"
        "import socket, sys\n"
        "assert open('/etc/resolv.conf').read() == 'nameserver 169.254.1.1\\n'\n"
        + _NETHERNET_SERVER
        + "assert sys.stdin.readline().strip() == 'stop'\n"
    )
    fixture.chmod(0o500)
    assert probe.probe_package(package, net.CancellationToken(), local_network=True) >= 0
    assert list(tmp_path.iterdir()) == [package]


@pytest.mark.parametrize("socket_type", [socket.SOCK_STREAM, socket.SOCK_DGRAM])
def test_world_retries_a_port_taken_after_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, socket_type: socket.SocketKind
) -> None:
    if shutil.which("pasta") is None or shutil.which("bwrap") is None:
        pytest.skip("Pasta ou Bubblewrap indisponível")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = MinecraftProfiles().create("minecraft-bedrock")
    package = tmp_path / "package"
    package.mkdir()
    fixture = package / "bedrock_server"
    fixture.write_text(
        "#!/usr/bin/python3\n"
        "import socket, sys\n"
        "from pathlib import Path\n"
        + _NETHERNET_SERVER
        + "assert sys.stdin.readline().strip() == 'serveridentity save'\n"
        "Path('keys/fixture').write_text('persist')\n"
        "assert sys.stdin.readline().strip() == 'stop'\n"
    )
    fixture.chmod(0o500)
    monkeypatch.setattr(worlds, "prepare_package", lambda *args, **kwargs: package)
    create = worlds.BedrockLocalNetwork.create
    attempts: list[worlds.BedrockLocalNetwork] = []

    def occupy_first_port(
        cancel: net.CancellationToken, *, preferred_port: int = 0
    ) -> worlds.BedrockLocalNetwork:
        network = create(cancel, preferred_port=preferred_port)
        if not attempts:
            if socket_type == socket.SOCK_STREAM:
                busy.bind(("127.0.0.1", 0))
                busy.listen()
                network = replace(network, port=busy.getsockname()[1])
            else:
                busy.bind(("127.0.0.1", network.udp_start + 3))
        attempts.append(network)
        return network

    monkeypatch.setattr(worlds.BedrockLocalNetwork, "create", occupy_first_port)
    with (
        socket.socket(socket.AF_INET, socket_type) as busy,
        worlds.serve_world(
            profile.id, ("Anfitrião",), net.CancellationToken(), accept_license=True
        ) as server,
    ):
        assert len(attempts) == 2
        assert server.port == attempts[1].port
        if socket_type == socket.SOCK_STREAM:
            assert server.port != attempts[0].port
        else:
            assert not attempts[1].udp_start <= busy.getsockname()[1] < attempts[1].udp_start + 8
        remembered = server.log.parent.parent / "signaling-port"
        assert remembered.read_text() == f"{server.port}\n"
    assert server.process.returncode == 0


def test_allowlist_waits_for_current_confirmation_and_keeps_a_late_reload_in_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    acknowledgement = b"[2026-12-08 14:12:00:042 INFO] Allowlist reloaded from file.\n"
    log = tmp_path / "server.log"
    log.write_bytes(acknowledgement)

    class Console(io.BytesIO):
        def flush(self) -> None:
            if self.getvalue().count(b"allowlist reload\n") == 2:
                with log.open("ab") as output:
                    output.write(acknowledgement)

    commands = Console()
    process = SimpleNamespace(stdin=commands, poll=lambda: None)
    server = probe.RunningBedrockServer(19132, process, log, 0)
    monkeypatch.setattr(minecraft_server_console, "_ALLOWLIST_TIMEOUT", 0.04)
    with pytest.raises(SteamZeroError, match="ainda não confirmou"):
        server.update_allowlist(("Host", "Guest"))
    with pytest.raises(SteamZeroError, match="ainda não confirmou"):
        server.update_allowlist(("Host",))
    assert commands.getvalue() == b"allowlist reload\n"
    allowlist = tmp_path / "allowlist.json"
    assert [row["name"] for row in json.loads(allowlist.read_text())] == ["Host", "Guest"]

    with log.open("ab") as output:
        output.write(acknowledgement)
    server.update_allowlist(("Host",))
    assert commands.getvalue() == b"allowlist reload\n" * 2
    assert [row["name"] for row in json.loads(allowlist.read_text())] == ["Host"]


def test_persistent_world_keeps_saves_and_updates_players_without_restarting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if shutil.which("pasta") is None or shutil.which("bwrap") is None:
        pytest.skip("Pasta ou Bubblewrap indisponível")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = MinecraftProfiles().create("minecraft-bedrock")
    package = tmp_path / "package"
    package.mkdir()
    monkeypatch.setattr(worlds, "prepare_package", lambda *args, **kwargs: package)
    fixture = package / "bedrock_server"
    fixture.write_text(
        "#!/usr/bin/python3\n"
        "import json, socket, sys, time\n"
        "from pathlib import Path\n"
        "def roster():\n"
        "    return ','.join(p['name'] for p in json.loads(Path('allowlist.json').read_text()))\n"
        "assert 'online-mode=true' in Path('server.properties').read_text()\n"
        "assert 'allow-list=true' in Path('server.properties').read_text()\n"
        "world = Path('worlds/world')\n"
        "world.mkdir(exist_ok=True)\n"
        "database = world / 'db'\n"
        "database.mkdir(exist_ok=True)\n"
        "(database / 'CURRENT').write_text('MANIFEST-000001\\n')\n"
        "(database / 'MANIFEST-000001').write_text('fixture')\n"
        "save = world / 'level.dat'\n"
        "save.write_text(str(int(save.read_text()) + 1) if save.exists() else '1')\n"
        + _NETHERNET_SERVER
        + "for command in sys.stdin:\n"
        "    if command.strip() == 'stop': break\n"
        "    if command.strip() == 'allowlist reload':\n"
        "        time.sleep(0.05)\n"
        "        print(roster())\n"
        "        print('[fixture INFO] Allowlist reloaded from file.', flush=True)\n"
        "    if command.strip() == 'serveridentity save':\n"
        "        Path('keys/fixture').write_text('persist')\n"
    )
    fixture.chmod(0o500)
    owner_data = tmp_path / "data/steamzero/minecraft-bedrock-worlds" / profile.id
    saved = owner_data / "worlds/world/level.dat"
    key = owner_data / "keys/fixture"
    cancel = net.CancellationToken()
    with worlds.serve_world(
        profile.id, ("Anfitrião",), cancel, accept_license=True, xuids={"Anfitrião": "123"}
    ) as server:
        pid = server.process.pid
        assert saved.read_text() == "1"
        port = server.port
        transport = (server.log.parent / "server.properties").read_text()
        assert "transport=nethernet" in transport
        mapping = next(
            line for line in transport.splitlines() if line.startswith("server-udp-ports")
        )
        udp_start = int(mapping.split(":")[1].split("-")[0])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
            client.settimeout(1)
            for udp_port in range(udp_start, udp_start + 8):
                client.sendto(b"probe", ("127.0.0.1", udp_port))
                assert client.recvfrom(64) == (b"probe", ("127.0.0.1", udp_port))
        assert key.read_text() == "persist"
        key_created = key.stat().st_mtime_ns
        with (
            pytest.raises(SteamZeroError, match="já está aberto"),
            worlds.serve_world(profile.id, ("Anfitrião",), cancel, accept_license=True),
        ):
            pytest.fail("segundo servidor abriu o mesmo save")
        stages = [
            ("Anfitrião", "Outro"),
            ("Anfitrião", "Outro", "Terceiro"),
            ("Anfitrião", "Outro", "Terceiro", "Quarto"),
            ("Anfitrião",),
        ]
        for players in stages:
            server.update_allowlist(players, xuids={"Anfitrião": "123"})
            assert ",".join(players) in server.log.read_text().splitlines()
            assert server.process.pid == pid and server.process.poll() is None
        with pytest.raises(SteamZeroError, match="Gamertags"):
            server.update_allowlist(("Outro", "outro"))
        allowed = json.loads((server.log.parent / "allowlist.json").read_text())
        assert [row["name"] for row in allowed] == ["Anfitrião"]
        assert allowed[0]["xuid"] == "123"
    assert server.process.returncode == 0
    assert {entry.name for entry in owner_data.iterdir()} == {
        "worlds",
        "keys",
        "signaling-port",
        "last-confirmed-save",
    }
    with worlds.serve_world(profile.id, ("Anfitrião",), cancel, accept_license=True) as restarted:
        assert restarted.port == port
        assert saved.read_text() == "2"
        assert key.stat().st_mtime_ns == key_created

    assert worlds.recent_shared_bedrock_world(profile.id) == {}
    originals = (
        profile.directory
        / ".var/app/io.mrarm.mcpelauncher/data/mcpelauncher/games/com.mojang/minecraftWorlds"
    )
    source = originals / "GameWorld1"
    database = source / "db"
    database.mkdir(parents=True)
    (source / "level.dat").write_text("7")
    (database / "CURRENT").write_text("MANIFEST-000001\n")
    (database / "MANIFEST-000001").write_text("fixture")
    (database / "LOCK").touch()
    stages = []
    options = {"accept_license": True, "source_world": source.name}
    with worlds.serve_world(
        profile.id, ("Anfitrião",), cancel, preparation=stages.append, **options
    ) as imported:
        imported.update_allowlist(("Anfitrião", "Outro"))
        assert imported.process.poll() is None
    copied = owner_data / "imports" / source.name / "worlds/world"
    assert stages == ["package-ready", "copying-world", "loading-world"]
    assert (copied / "level.dat").read_text() == "8"
    assert (source / "level.dat").read_text() == "7" and saved.read_text() == "2"
    assert worlds.recent_shared_bedrock_world(profile.id) == {"sourceWorld": source.name}

    (source / "level.dat").unlink()
    with worlds.serve_world(profile.id, ("Anfitrião",), cancel, resume_saved=True, **options):
        assert (copied / "level.dat").read_text() == "9"
    assert (source / "db" / "LOCK").exists()

    (copied / "db" / "MANIFEST-000001").unlink()
    assert (copied / "level.dat").read_text() == "9"
    assert not worlds.has_shared_bedrock_world(profile.id, source.name)
    assert worlds.recent_shared_bedrock_world(profile.id) == {}

    def unexpected_prepare(*_args: object, **_kwargs: object) -> Path:
        pytest.fail("a missing copy cannot prepare the server package")

    monkeypatch.setattr(worlds, "prepare_package", unexpected_prepare)
    with (
        pytest.raises(SteamZeroError, match="Mundo compartilhado Bedrock salvo indisponível"),
        worlds.serve_world(
            profile.id,
            ("Anfitrião",),
            cancel,
            resume_saved=True,
            accept_license=False,
            source_world=source.name,
        ),
    ):
        pytest.fail("a missing copy cannot be resumed")
    with (
        pytest.raises(SteamZeroError, match="mundo Bedrock está incompleto"),
        worlds.serve_world(profile.id, ("Anfitrião",), cancel, **options),
    ):
        pytest.fail("an incomplete copy cannot be replaced by opening it again")

    (saved.parent / "db" / "MANIFEST-000001").unlink()
    with (
        pytest.raises(SteamZeroError, match="mundo Bedrock está incompleto"),
        worlds.serve_world(profile.id, ("Anfitrião",), cancel, accept_license=True),
    ):
        pytest.fail("starting the default world cannot replace an incomplete save")
    assert (copied / "level.dat").read_text() == "9"
    assert saved.read_text() == "2"
