# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-client frame cadence, including Mesa's Bedrock frame intervals."""

from __future__ import annotations

import os
import re
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

_GRAPH = "steamzero_frame_ms"
_INTERVAL = re.compile(rb"([0-9]{1,4})(?:[.,]([0-9]{1,3}))?")
_READ_BYTES = 32 * 1024
_MAX_FILE_BYTES = 256 * 1024
_MAX_AGE = 6.0
_MAX_WINDOW_NS = 8_000_000_000


@dataclass(frozen=True)
class FrameTiming:
    samples: int
    duration_ns: int
    p95_ns: int

    @classmethod
    def parse(cls, data: object) -> FrameTiming | None:
        if not isinstance(data, dict):
            return None
        samples, duration, p95 = (data.get(key) for key in ("samples", "durationNs", "p95Ns"))
        if type(samples) is not int or type(duration) is not int or type(p95) is not int:
            return None
        if (
            2 <= samples <= 4096
            and samples <= duration <= _MAX_WINDOW_NS
            and 0 < p95 <= min(duration, 5_000_000_000)
        ):
            return cls(samples, duration, p95)
        return None

    def public_view(self) -> dict[str, int]:
        return {"samples": self.samples, "durationNs": self.duration_ns, "p95Ns": self.p95_ns}


class FrameTimingReader(Protocol):
    def frame_timing(self) -> FrameTiming | None: ...

    def discard_frame_timing(self) -> None: ...


@dataclass
class MesaFrameTiming:
    directory: Path
    descriptor: int
    offset: int = 0
    _discard_row: bool = field(default=False, init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def flags(self) -> tuple[str, ...]:
        return (
            f"--env=GALLIUM_HUD=frametime={_GRAPH}",
            "--env=GALLIUM_HUD_VISIBLE=false",
            f"--env=GALLIUM_HUD_DUMP_DIR={self.directory}",
        )

    def frame_timing(self) -> FrameTiming | None:
        with self._lock:
            rows = self._read_rows()
        intervals = []
        duration = 0
        for row in reversed(rows.rsplit(b"\n", 4095)):
            match = _INTERVAL.fullmatch(row)
            if match is None:
                continue
            whole, fraction = match.groups(default=b"")
            ns = int(whole) * 1_000_000 + int(fraction.ljust(3, b"0")) * 1_000
            if 0 < ns <= 5_000_000_000:
                if duration + ns > _MAX_WINDOW_NS:
                    break
                intervals.append(ns)
                duration += ns
        count = len(intervals)
        if count < 2:
            return None
        intervals.sort()
        return FrameTiming.parse(
            {
                "samples": count,
                "durationNs": duration,
                "p95Ns": intervals[(count * 95 + 99) // 100 - 1],
            }
        )

    def close(self) -> None:
        with self._lock:
            if self.descriptor >= 0:
                os.close(self.descriptor)
                self.descriptor = -1

    def discard_frame_timing(self) -> None:
        with self._lock:
            try:
                size = os.fstat(self.descriptor).st_size
                self._discard_row = self._ends_inside_row(size)
                self.offset = size
            except OSError:
                pass

    def _ends_inside_row(self, size: int) -> bool:
        return size > 0 and os.pread(self.descriptor, 1, size - 1) != b"\n"

    def _read_rows(self) -> bytes:
        try:
            info = os.fstat(self.descriptor)
            if info.st_nlink != 1 or info.st_mode & 0o077:
                return b""
            if not 0 <= time.time() - info.st_mtime <= _MAX_AGE:
                self._discard_row = self._ends_inside_row(info.st_size)
                self.offset = info.st_size
                return b""
            if info.st_size < self.offset:
                self.offset = 0
                self._discard_row = False
            previous = self.offset
            start = max(previous, info.st_size - _READ_BYTES)
            data = os.pread(self.descriptor, info.st_size - start, start)
            rows, newline, _ = data.rpartition(b"\n")
            if newline:
                self.offset = start + len(rows) + 1
            if newline and (start > previous or self._discard_row):
                rows = rows.partition(b"\n")[2]
                self._discard_row = False
            if info.st_size >= _MAX_FILE_BYTES:
                # Gallium appends to this inode. Retain only the live sample on rollover.
                if data:
                    self._discard_row = not data.endswith(b"\n")
                os.ftruncate(self.descriptor, 0)
                self.offset = 0
        except OSError:
            return b""
        return rows if newline else b""


@contextmanager
def mesa_frame_timing(profile: Path) -> Iterator[MesaFrameTiming]:
    with tempfile.TemporaryDirectory(prefix=".frames-", dir=profile) as scratch:
        directory = Path(scratch)
        fd = os.open(directory / _GRAPH, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
        timing = MesaFrameTiming(directory, fd)
        try:
            yield timing
        finally:
            timing.close()
