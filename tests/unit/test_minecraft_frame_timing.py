# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import os
import stat
import time
from pathlib import Path

import pytest

from steamzero.adapters import minecraft_frame_timing
from steamzero.adapters.minecraft_frame_timing import FrameTiming, mesa_frame_timing


def test_mesa_samples_are_private_incremental_and_independent(tmp_path: Path) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    with mesa_frame_timing(first) as host, mesa_frame_timing(second) as guest:
        assert host.directory.parent == first and guest.directory.parent == second
        assert stat.S_IMODE(os.fstat(host.descriptor).st_mode) == 0o600
        assert host.frame_timing() is None
        with (host.directory / "steamzero_frame_ms").open("ab") as producer:
            producer.write(b"16.50\n20\ninvalid\n5001\n16,")
            producer.flush()
            assert host.frame_timing() == FrameTiming(2, 36_500_000, 20_000_000)
            assert host.frame_timing() is None and guest.frame_timing() is None
            producer.write(b"250\n19.125\n")
            producer.flush()
            assert host.frame_timing() == FrameTiming(2, 35_375_000, 19_125_000)
        stale = time.time() - 8
        guest_file = guest.directory / "steamzero_frame_ms"
        guest_file.write_bytes(b"100\n100\n16,")
        os.utime(guest_file, (stale, stale))
        assert guest.frame_timing() is None
        with guest_file.open("ab") as producer:
            producer.write(b"667\n25\n25\n")
        assert guest.frame_timing() == FrameTiming(2, 50_000_000, 25_000_000)
    assert not host.directory.exists() and not guest.directory.exists()
    with mesa_frame_timing(second) as replacement:
        (replacement.directory / "steamzero_frame_ms").write_bytes(b"20\n30\n")
        assert host.frame_timing() is None and guest.frame_timing() is None
        assert replacement.frame_timing() == FrameTiming(2, 50_000_000, 30_000_000)


def test_mesa_retains_a_bounded_tail_and_keeps_reading_the_append_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(minecraft_frame_timing, "_READ_BYTES", 17)
    monkeypatch.setattr(minecraft_frame_timing, "_MAX_FILE_BYTES", 30)
    with (
        mesa_frame_timing(tmp_path) as reader,
        (reader.directory / "steamzero_frame_ms").open("ab") as producer,
    ):
        producer.write(b"10\n" * 20)
        producer.flush()
        assert reader.frame_timing() == FrameTiming(5, 50_000_000, 10_000_000)
        assert os.fstat(reader.descriptor).st_size == 0
        producer.write(b"30\n60\n")
        producer.flush()
        assert reader.frame_timing() == FrameTiming(2, 90_000_000, 60_000_000)


def test_mesa_ignores_a_line_suffix_after_truncating_the_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(minecraft_frame_timing, "_MAX_FILE_BYTES", 12)
    with (
        mesa_frame_timing(tmp_path) as reader,
        (reader.directory / "steamzero_frame_ms").open("ab") as producer,
    ):
        producer.write(b"10\n20\n30\n16,")
        producer.flush()
        assert reader.frame_timing() == FrameTiming(3, 60_000_000, 30_000_000)
        assert os.fstat(reader.descriptor).st_size == 0
        producer.write(b"667\n20\n25\n")
        producer.flush()
        assert reader.frame_timing() == FrameTiming(2, 45_000_000, 25_000_000)


def test_mesa_reports_a_recent_window_when_the_reader_misses_a_poll(tmp_path: Path) -> None:
    with mesa_frame_timing(tmp_path) as reader:
        (reader.directory / "steamzero_frame_ms").write_bytes(b"5000\n4000\n16\n17\n")
        assert reader.frame_timing() == FrameTiming(3, 4_033_000_000, 4_000_000_000)
        assert reader.frame_timing() is None


def test_mesa_starts_a_fresh_window_after_reconnecting(tmp_path: Path) -> None:
    with (
        mesa_frame_timing(tmp_path) as reader,
        (reader.directory / "steamzero_frame_ms").open("ab") as producer,
    ):
        producer.write(b"180\n240\n16.")
        producer.flush()
        reader.discard_frame_timing()
        assert reader.frame_timing() is None
        producer.write(b"500\n20\n25\n")
        producer.flush()
        assert reader.frame_timing() == FrameTiming(2, 45_000_000, 25_000_000)
