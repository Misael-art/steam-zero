# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in round trip with a real RetroArch Flatpak in a private network namespace."""

import os
import re
import signal
import socket
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from steamzero.adapters.native_saves import NativeSaveVault, find_native_saves
from steamzero.adapters.session_control import SessionControlOwner
from steamzero.adapters.session_overlay import publish_written_thumbnails
from steamzero.adapters.session_peripherals import RetroArchSessionPeripheral
from steamzero.core.session_state import SESSION_OWNER
from steamzero.domain.save_states import resolve_save_state_gallery


@pytest.mark.skipif(os.getenv("SZ_RA_PROBE") != "1", reason="Requires isolated RetroArch runtime")
def test_retroarch_restores_frames_from_the_requested_slot(tmp_path: Path) -> None:
    assert socket.if_nameindex() == [(1, "lo")]
    source = Path(__file__).parents[1] / "fixtures/retroarch_probe.c"
    subprocess.run(["cc", "-shared", "-fPIC", source, "-o", tmp_path / "probe.so"], check=True)
    # RetroArch 1.22.2 reads the core info for GET_STATUS; without it the
    # frontend stops answering. Distributed cores ship this file.
    (tmp_path / "probe.info").write_text(
        'display_name = "Probe"\ncorename = "Probe"\nsupported_extensions = "bin"\n'
        'systemname = "Probe"\nsystemid = "probe"\n'
    )
    content = tmp_path / "counter.bin"
    (tmp_path / "saves").mkdir()
    content.write_bytes(b"counter")
    config = dict(
        video_driver="null",
        audio_driver="null",
        audio_enable="false",
        qt_companion_start_on_boot="false",
        desktop_menu_enable="false",
        input_driver="null",
        video_shader_enable="false",
        config_save_on_exit="false",
        savestate_directory="/probe",
        libretro_info_path="/probe",
        libretro_directory="/probe",
        savefile_directory="/probe/saves",
        savefiles_in_content_dir="false",
        sort_savefiles_enable="false",
        sort_savefiles_by_content_enable="false",
        autosave_interval="0",
        sort_savestates_enable="false",
        savestate_thumbnail_enable="true",
        network_cmd_enable="true",
        network_cmd_port="55355",
        state_slot="0",
    )
    (tmp_path / "probe.cfg").write_text("".join(f'{k} = "{v}"\n' for k, v in config.items()))
    output = tmp_path / "events"
    command = [
        "bwrap",
        "--die-with-parent",
        "--unshare-pid",
        "--ro-bind",
        "/runtime",
        "/usr",
        "--ro-bind",
        "/frontend",
        "/app",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib/x86_64-linux-gnu",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/home",
        "--dir",
        "/etc",
        "--clearenv",
        "--setenv",
        "QT_QPA_PLATFORM",
        "offscreen",
        "--setenv",
        "HOME",
        "/home",
        "--setenv",
        "LD_LIBRARY_PATH",
        "/app/lib:/usr/lib/x86_64-linux-gnu",
        "--chdir",
        "/home",
    ]
    command += [
        "--bind",
        str(tmp_path),
        "/probe",
        "/app/bin/retroarch",
        "-v",
        "-c",
        "/probe/probe.cfg",
        "-L",
        "/probe/probe.so",
        "/probe/counter.bin",
    ]

    @contextmanager
    def frontend() -> Iterator[tuple[RetroArchSessionPeripheral, Callable[[str], int]]]:
        adapter = RetroArchSessionPeripheral(
            content, tmp_path, command_port=55355, managed_slots=True
        )
        with (
            output.open("w") as stream,
            subprocess.Popen(command, stdout=stream, stderr=stream, start_new_session=True) as proc,
        ):

            def wait_for(pattern: str) -> int:
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline and proc.poll() is None:
                    matches = re.findall(pattern, output.read_text(errors="replace"))
                    if matches:
                        return int(matches[-1])
                    time.sleep(0.03)
                pytest.fail(output.read_text(errors="replace")[-2200:])

            try:
                # Let the frontend finish initialization before the first hotkey.
                wait_for(r"probe run ([1-9]\d+)")
                yield adapter, wait_for
            except RuntimeError:
                print(
                    [
                        line
                        for line in output.read_text(errors="replace").splitlines()
                        if "state" in line.lower() or "probe save" in line
                    ]
                )
                raise
            finally:
                # The session exit signals the whole owned process group, as
                # SessionControlOwner does; RetroArch then writes its save memory.
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGTERM)
                    proc.wait(timeout=5)

    with frontend() as (adapter, wait_for):
        adapter.wait_for_content()
        with pytest.raises(RuntimeError, match="ainda não existe"):
            adapter.load_state(1)
        adapter.save_state(0)
        saved = wait_for(r"probe save (\d+)")
        state = adapter.state_path(0).read_bytes()
        # RetroArch writes the checkpoint thumbnail beside the state.
        thumbnail = Path(str(adapter.state_path(0)) + ".png")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not thumbnail.is_file():
            time.sleep(0.05)
        assert thumbnail.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        print(f"thumbnail={thumbnail.stat().st_size}")
        adapter.save_state(1)
        second = wait_for(r"probe save (\d+)")
        assert second > saved
        second_state = adapter.state_path(1).read_bytes()
        adapter.load_state(0)
        loaded = wait_for(r"probe load (\d+)\s+probe run")
        before = wait_for(r"probe before (\d+)")
        resumed = wait_for(r"probe load \d+\s+probe run (\d+)")
        print(f"{saved=} {before=} {loaded=} {resumed=}")
        assert before > saved == loaded and resumed == saved + 1
        assert adapter.state_path(0).read_bytes() == state

    # RetroArch writes the game's own save memory when the frontend exits.
    native = find_native_saves(tmp_path / "saves", content)
    assert [(save.kind, save.path.name) for save in native] == [("sram", "counter.srm")]
    first_sram = int.from_bytes(native[0].path.read_bytes()[:8], "little")
    assert first_sram > 0
    vault = NativeSaveVault(tmp_path / "vault")
    first_backup = vault.snapshot("probe-game", native[0], reason="before-launch")

    # A new process starts at frame one and has no in-memory slot cursor from the first.
    with frontend() as (reopened, wait_for):
        # The emulator loaded the SRAM the previous session wrote.
        assert wait_for(r"probe sram (\d+)") == first_sram
        reopened.wait_for_content()
        assert wait_for(r"probe run (1)\n") == 1
        gallery = reopened.list_save_states()
        assert [entry["slot"] for entry in gallery["entries"]] == [0, 1]
        published = publish_written_thumbnails(
            reopened, resolve_save_state_gallery(gallery, save_available=True, load_available=True)
        ).to_dict()
        urls = [entry["thumbnailUrl"] for entry in published["entries"]]
        assert urls == [Path(str(reopened.state_path(slot)) + ".png").as_uri() for slot in (0, 1)]
        # Exercise the guarded startup path against the instrumented core.
        # Process ownership is covered separately by the session-control tests.
        store = MagicMock()
        store.__enter__.return_value = store
        store.get_game_session.return_value = {
            "id": "probe-session",
            "game_id": "probe-game",
            "owner": SESSION_OWNER,
            "state": "running",
            "pid": 123,
            "start_ticks": 42,
        }
        owner = SessionControlOwner(
            "probe-session",
            "probe-game",
            123,
            42,
            store_factory=lambda: store,
            read_start_ticks=lambda _pid: 42,
            read_process_group_identity=lambda _pid: (123, 123),
            peripheral_control=reopened,
            checkpoint_restore_pending=True,
        )
        owner.restore_checkpoint(1, lambda: True)
        restored = wait_for(r"probe load (\d+)\s+probe run")
        next_frame = wait_for(r"probe load \d+\s+probe run (\d+)")
        print(f"{second=} {restored=} {next_frame=}")
        assert restored == second and next_frame == second + 1
        assert reopened.state_path(0).read_bytes() == state
        assert reopened.state_path(1).read_bytes() == second_state

    # The second session overwrote the save; restoring brings back the first one.
    later_sram = int.from_bytes(native[0].path.read_bytes()[:8], "little")
    assert later_sram != first_sram
    vault.restore("probe-game", native[0], first_backup)
    with frontend() as (_restored, wait_for):
        loaded = wait_for(r"probe sram (\d+)")
    print(f"{first_sram=} {later_sram=} {loaded=}")
    assert loaded == first_sram
    reasons = {row["reason"] for row in vault.backups("probe-game", native[0].key)}
    assert reasons == {"before-launch", "before-restore"}
