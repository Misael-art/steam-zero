# SPDX-License-Identifier: GPL-3.0-or-later
"""Apply one local Minecraft player roster at a time through the server console."""

from __future__ import annotations

import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from steamzero.core.errors import SteamZeroError

_ALLOWLIST_TIMEOUT = 1.0


@dataclass
class AllowlistReload:
    process: subprocess.Popen[bytes]
    log: Path
    command: bytes
    confirmation: re.Pattern[bytes]
    _allowlist_offset: int | None = field(default=None, init=False, repr=False)

    def apply(self, publish: Callable[[], None]) -> None:
        commands = self.process.stdin
        if self.process.poll() is not None or commands is None:
            raise SteamZeroError("E-COMPONENT-DEGRADED", detail="O servidor Minecraft encerrou.")
        self._confirm_allowlist()
        publish()
        self._allowlist_offset = self.log.stat().st_size
        commands.write(self.command)
        commands.flush()
        self._confirm_allowlist()

    def _confirm_allowlist(self) -> None:
        if self._allowlist_offset is None:
            return
        deadline = time.monotonic() + _ALLOWLIST_TIMEOUT
        skipping = False
        with self.log.open("rb") as source:
            source.seek(self._allowlist_offset)
            while (remaining := deadline - time.monotonic()) > 0:
                start = source.tell()
                line = source.readline(4_096)
                if line.endswith(b"\n"):
                    if not skipping and self.confirmation.fullmatch(line):
                        self._allowlist_offset = None
                        return
                    skipping = False
                    continue
                if len(line) == 4_096:
                    skipping = True
                    continue
                source.seek(start)
                if self.process.poll() is not None:
                    raise SteamZeroError(
                        "E-COMPONENT-DEGRADED", detail="O servidor Minecraft encerrou."
                    )
                time.sleep(min(remaining, 0.025))
        raise SteamZeroError(
            "E-TX-VERIFY-FAILED",
            detail="O servidor Minecraft ainda não confirmou os jogadores autorizados.",
        )
