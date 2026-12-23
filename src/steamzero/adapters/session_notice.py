# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Supervise the focus-free banner shown over a running game."""

from __future__ import annotations

import importlib.resources
import json
import os
import socket
import subprocess
from contextlib import suppress
from pathlib import Path

from steamzero.adapters.launcher_process import spawn_supervised, terminate_child
from steamzero.adapters.minecraft_tiling import display_backend

_SYSTEM_PYTHON = Path("/usr/bin/python3")
_PACKET_LIMIT = 4096


class SessionNotice:
    """Show one line over the game; an unavailable compositor degrades to nothing."""

    def __init__(self, *, environment: dict[str, str] | None = None) -> None:
        self._environment = environment
        self._process: subprocess.Popen[bytes] | None = None
        self._channel: socket.socket | None = None
        self._sent = b""
        self._unavailable = display_backend(environment) != "kwin-wayland"

    @property
    def available(self) -> bool:
        return not self._unavailable

    def show(self, notice: dict[str, object] | None) -> None:
        if self._unavailable:
            return
        packet = json.dumps(
            {"text": str(notice.get("text") or ""), "kind": str(notice.get("kind") or "")}
            if notice
            else {"text": ""},
            ensure_ascii=False,
        ).encode()
        if packet == self._sent or len(packet) > _PACKET_LIMIT:
            return
        if self._process is not None and self._process.poll() is not None:
            self.close()
            self._unavailable = True
            return
        if notice is None and self._channel is None:
            return
        try:
            if self._channel is None:
                self._channel = self._start()
            self._channel.send(packet)
            self._sent = packet
        except BlockingIOError:
            pass
        except OSError:
            self.close()
            self._unavailable = True

    def _start(self) -> socket.socket:
        peer, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
        try:
            with (
                child,
                importlib.resources.as_file(
                    importlib.resources.files("steamzero.ui").joinpath("session_notice_overlay.py")
                ) as program,
            ):
                self._process = spawn_supervised(
                    (str(_SYSTEM_PYTHON), "-I", str(program), str(child.fileno())),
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
                self._process.wait(timeout=1.0)
            terminate_child(self._process, grace_seconds=0.3)
            self._process = None
        self._sent = b""
