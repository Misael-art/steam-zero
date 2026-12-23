# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Stop a supervised Flatpak client so it can save and quit.

A Flatpak sandbox runs in a session of its own: a signal to the supervised
wrapper's group does not reach the emulator inside it, and the emulator may
keep running, or write its saves after the caller moved on. The emulator's own
processes, found among the wrapper's descendants, are asked to quit first; the
wrapper is ended once they are gone or the grace period ran out.
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path

from steamzero.adapters.launcher_process import terminate_child
from steamzero.adapters.minecraft_tiling import _child_tree


def _command(pid: int) -> str:
    try:
        return (Path("/proc") / str(pid) / "comm").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _running(pid: int) -> bool:
    """A process that already exited but was not reaped yet counts as gone."""
    try:
        stat = (Path("/proc") / str(pid) / "stat").read_text(encoding="utf-8")
    except OSError:
        return False
    return stat.rpartition(")")[2].split()[:1] not in (["Z"], ["X"], [])


def stop_sandboxed(
    process: subprocess.Popen[bytes], names: Sequence[str], *, grace: float = 8.0
) -> bool:
    """Return True when every emulator process exited within ``grace``."""
    tree = _child_tree(process.pid) if process.poll() is None else ()
    clients = [pid for pid in tree if _command(pid).lower().startswith(tuple(names))]
    for pid in clients:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            continue
    deadline = time.monotonic() + grace
    while clients and time.monotonic() < deadline:
        clients = [pid for pid in clients if _running(pid)]
        time.sleep(0.1)
    terminate_child(process, grace_seconds=1.0)
    return not clients
