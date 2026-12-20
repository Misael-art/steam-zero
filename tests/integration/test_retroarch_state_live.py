# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in round trip with a real RetroArch Flatpak in a private network namespace."""

import os
import re
import socket
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from steamzero.adapters.session_peripherals import RetroArchSessionPeripheral


@pytest.mark.skipif(os.getenv("SZ_RA_PROBE") != "1", reason="Requires isolated RetroArch runtime")
def test_retroarch_restores_frames_from_the_requested_slot(tmp_path: Path) -> None:
    assert socket.if_nameindex() == [(1, "lo")]
    source = Path(__file__).parents[1] / "fixtures/retroarch_probe.c"
    subprocess.run(["cc", "-shared", "-fPIC", source, "-o", tmp_path / "probe.so"], check=True)
    content = tmp_path / "counter.bin"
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
        sort_savestates_enable="false",
        savestate_thumbnail_enable="false",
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
            subprocess.Popen(command, stdout=stream, stderr=stream) as proc,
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
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=5)

    with frontend() as (adapter, wait_for):
        with pytest.raises(RuntimeError, match="ainda não existe"):
            adapter.load_state(1)
        adapter.save_state(0)
        saved = wait_for(r"probe save (\d+)")
        state = adapter.state_path(0).read_bytes()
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

    # A new process starts at frame one and has no in-memory slot cursor from the first.
    with frontend() as (reopened, wait_for):
        assert wait_for(r"probe run (1)\n") == 1
        gallery = reopened.list_save_states()
        assert [entry["slot"] for entry in gallery["entries"]] == [0, 1]
        reopened.load_state(1)
        restored = wait_for(r"probe load (\d+)\s+probe run")
        next_frame = wait_for(r"probe load \d+\s+probe run (\d+)")
        print(f"{second=} {restored=} {next_frame=}")
        assert restored == second and next_frame == second + 1
        assert reopened.state_path(0).read_bytes() == state
        assert reopened.state_path(1).read_bytes() == second_state
