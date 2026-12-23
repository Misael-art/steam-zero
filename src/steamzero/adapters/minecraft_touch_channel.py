# SPDX-License-Identifier: GPL-3.0-or-later
"""Switch TouchController through a private channel inside one client sandbox."""

from __future__ import annotations

import os
import re
import secrets
import stat
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from steamzero.adapters.minecraft_frame_timing import FrameTiming
from steamzero.core import fs
from steamzero.core.errors import SteamZeroError

_APPLY_TIME = 0.45
_REPLY_GRACE = 0.10
_FRAME_SAMPLE = re.compile(rb"([1-9][0-9]{0,3}) ([1-9][0-9]{0,10}) ([1-9][0-9]{0,9})\n")


@dataclass(frozen=True)
class TouchChannel:
    directory: Path

    def flags(self, *, initially_enabled: bool) -> tuple[str, str]:
        initial = "enable" if initially_enabled else "disable"
        return (
            f"--env=STEAMZERO_TOUCH_CHANNEL={self.directory}",
            f"--env=STEAMZERO_TOUCH_INITIAL={initial}",
        )

    def ready(self) -> bool:
        return self._local_message("ready") == b"ready\n"

    def desktop_flags(self, *, initially_allowed: bool) -> tuple[str, str]:
        return (
            f"--env=STEAMZERO_DESKTOP_INPUT_CHANNEL={self.directory}",
            f"--env=STEAMZERO_DESKTOP_INPUT_INITIAL={'allow' if initially_allowed else 'block'}",
        )

    def desktop_ready(self) -> bool:
        return self._local_message("desktop-ready") == b"ready\n"

    def frame_timing(self) -> FrameTiming | None:
        match = _FRAME_SAMPLE.fullmatch(self._local_message("frames", max_age=6.0))
        if match is None:
            return None
        samples, duration, p95 = map(int, match.groups())
        return FrameTiming.parse({"samples": samples, "durationNs": duration, "p95Ns": p95})

    def discard_frame_timing(self) -> None:
        with suppress(OSError):
            fs.remove_file(self.directory / "frames")

    def switch(self, enabled: bool) -> None:
        if not self.ready():
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="O toque do jogador ainda não respondeu."
            )
        self._switch(enabled, "", "toque")

    def switch_desktop(self, allowed: bool) -> None:
        if not self.desktop_ready():
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="O teclado e mouse do jogador ainda não responderam."
            )
        self._switch(allowed, "desktop-", "teclado e mouse")

    def _switch(self, enabled: bool, prefix: str, label: str) -> None:
        identity = secrets.token_hex(16)
        expires = int((time.time() + _APPLY_TIME) * 1000)
        command = f"{identity} {'enable' if enabled else 'disable'} {expires}\n"
        request = self.directory / f"{prefix}command"
        try:
            fs.write_atomic_text(request, command)
            deadline = time.monotonic() + _APPLY_TIME + _REPLY_GRACE
            success, failure = f"{identity} ok\n".encode(), f"{identity} failed\n".encode()
            while time.monotonic() < deadline:
                reply = self._local_message(f"{prefix}reply")
                if reply == success:
                    return
                if reply == failure:
                    break
                time.sleep(0.02)
        except OSError as exc:
            raise SteamZeroError(
                "E-STORAGE-IO", detail=f"Canal de {label} do jogador indisponível."
            ) from exc
        finally:
            with suppress(OSError):
                fs.remove_file(request)
        raise SteamZeroError(
            "E-COMPONENT-DEGRADED", detail=f"O cliente não confirmou a troca de {label}."
        )

    def _local_message(self, name: str, *, max_age: float | None = None) -> bytes:
        try:
            fd = os.open(
                self.directory / name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
            )
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (
                    stat.S_ISREG(info.st_mode)
                    and info.st_uid == os.getuid()
                    and not info.st_mode & 0o077
                    and (max_age is None or 0 <= time.time() - info.st_mtime <= max_age)
                ):
                    return stream.read(65)
        except OSError:
            pass
        return b""
