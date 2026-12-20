# SPDX-License-Identifier: GPL-3.0-or-later
"""Supervise the optional, input-transparent Minecraft avatar renderer."""

from __future__ import annotations

import importlib.resources
import json
import os
import secrets
import shutil
import socket
import subprocess
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path

from steamzero.adapters.desktop_kde import run_command
from steamzero.adapters.launcher_process import spawn_supervised, terminate_child
from steamzero.adapters.minecraft_tiling import _child_tree, display_backend
from steamzero.core import fs, paths

_SYSTEM_PYTHON = Path("/usr/bin/python3")
_PACKET_LIMIT = 32_768


class MinecraftAvatarOverlay:
    def __init__(self, *, inherit_display: bool = True) -> None:
        self._process: subprocess.Popen[bytes] | None = None
        self._channel: socket.socket | None = None
        self._sent = b""
        self._script_label = ""
        self._environment: dict[str, str] | None = None
        self._unavailable = not inherit_display or display_backend() != "kwin-wayland"

    def use_display(self, environment: dict[str, str]) -> None:
        self._environment = environment
        self._unavailable = False

    @property
    def available(self) -> bool:
        return not self._unavailable

    def sync(self, panels: Sequence[tuple[subprocess.Popen[bytes], str | None]]) -> None:
        if self._unavailable:
            return
        if self._process is not None and self._process.poll() is not None:
            self.close()
            self._unavailable = True
            return
        if not any(avatar for _, avatar in panels):
            self.close()
            return
        update = json.dumps(
            [[_child_tree(process.pid), avatar] for process, avatar in panels],
            separators=(",", ":"),
        ).encode()
        if update == self._sent:
            return
        if len(update) > _PACKET_LIMIT:
            self.close()
            return
        try:
            if self._channel is None:
                self._channel = self._start()
            self._channel.send(update)
            self._sent = update
        except BlockingIOError:
            pass  # Retry the latest snapshot on the next observation.
        except OSError:
            self.close()
            self._unavailable = True

    def _start(self) -> socket.socket:
        runtime = paths.runtime_dir()
        private = fs.ensure_private_child(runtime.parent, runtime.name)
        resources = importlib.resources.files("steamzero.ui")
        self._script_label = f"steamzero-minecraft-avatar-{secrets.token_hex(12)}"
        peer, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
        try:
            with (
                child,
                importlib.resources.as_file(
                    resources.joinpath("minecraft_avatar_overlay.py")
                ) as program,
                importlib.resources.as_file(
                    resources.joinpath("qml/launcher/MinecraftSplit.js")
                ) as script,
            ):
                self._process = spawn_supervised(
                    (
                        str(_SYSTEM_PYTHON),
                        "-I",
                        str(program),
                        str(child.fileno()),
                        str(script),
                        str(private),
                        self._script_label,
                    ),
                    env={**(self._environment or os.environ), "GDK_BACKEND": "wayland"},
                    stdout=subprocess.DEVNULL,
                    pass_fds=(child.fileno(),),
                )
        except OSError:
            peer.close()
            raise
        peer.setblocking(False)
        return peer

    def close(self) -> None:
        if self._channel is not None:
            self._channel.close()
            self._channel = None
        if self._process is not None:
            with suppress(subprocess.TimeoutExpired):
                self._process.wait(timeout=1.5)
            terminate_child(self._process, grace_seconds=0.3)
            if self._process.returncode != 0:
                self._forget_script()
            self._process = None
        self._sent = b""
        self._script_label = ""

    def _forget_script(self) -> None:
        dbus = shutil.which("qdbus6")
        if dbus is not None and self._script_label:
            target: tuple[str, ...] = (dbus,)
            if self._environment is not None:
                target += ("--bus", self._environment["DBUS_SESSION_BUS_ADDRESS"])
            with suppress(OSError):
                run_command(
                    (
                        *target,
                        "org.kde.KWin",
                        "/Scripting",
                        "org.kde.kwin.Scripting.unloadScript",
                        self._script_label,
                    ),
                    0.75,
                )
