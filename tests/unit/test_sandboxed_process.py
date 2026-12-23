# SPDX-License-Identifier: GPL-3.0-or-later
"""Stopping an emulator does not wait on processes that already exited."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from steamzero.adapters.sandboxed_process import _running, stop_sandboxed


def test_an_exited_but_unreaped_process_counts_as_gone() -> None:
    alive = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    exited = subprocess.Popen([sys.executable, "-c", "pass"])
    try:
        deadline = time.monotonic() + 10
        while Path(f"/proc/{exited.pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z":
            assert time.monotonic() < deadline
            time.sleep(0.05)
        assert _running(alive.pid)
        assert not _running(exited.pid)  # a zombie until its parent reaps it
        assert not _running(2**22 + 7)
    finally:
        alive.kill()
        alive.wait()
        exited.wait()


def test_a_wrapper_whose_emulator_quits_is_stopped_at_once() -> None:
    # The wrapper keeps its exited child unreaped: the old check waited the whole grace.
    wrapper = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import subprocess, sys, time\nsubprocess.Popen(['sleep', '30'])\ntime.sleep(30)",
        ],
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 10
        while not any(
            Path(f"/proc/{pid}/comm").read_text().strip() == "sleep"
            for pid in _children(wrapper.pid)
        ):
            assert time.monotonic() < deadline
            time.sleep(0.05)
        started = time.monotonic()
        assert stop_sandboxed(wrapper, ("sleep",), grace=8.0)
        assert time.monotonic() - started < 4.0
    finally:
        if wrapper.poll() is None:
            wrapper.kill()
            wrapper.wait()


def _children(pid: int) -> list[int]:
    try:
        text = Path(f"/proc/{pid}/task/{pid}/children").read_text()
    except OSError:
        return []
    return [int(value) for value in text.split()]
