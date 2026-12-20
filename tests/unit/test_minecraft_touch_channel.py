# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import os
import re
import time
from pathlib import Path

import pytest

from steamzero.adapters import minecraft_touch_channel
from steamzero.adapters.minecraft_touch_channel import TouchChannel
from steamzero.core import fs
from steamzero.core.errors import SteamZeroError


def test_frame_timing_rejects_stale_invalid_or_foreign_samples(tmp_path: Path) -> None:
    own, other = tmp_path / "own", tmp_path / "other"
    own.mkdir(mode=0o700)
    other.mkdir(mode=0o700)
    channel = TouchChannel(own)
    first, second = own / "frames", other / "frames"
    fs.write_atomic_text(second, "25 1000000000 75000000\n")
    first.symlink_to(second)
    assert channel.frame_timing() is None
    first.unlink()
    fs.write_atomic_text(first, "60 1000000000 35000000\n")
    current = channel.frame_timing()
    assert current is not None
    assert current.public_view() == {
        "samples": 60,
        "durationNs": 1_000_000_000,
        "p95Ns": 35_000_000,
    }
    stale = time.time() - 7
    os.utime(first, (stale, stale))
    assert channel.frame_timing() is None
    fs.write_atomic_text(first, "60 1000000000 2000000000\n")
    assert channel.frame_timing() is None


def test_touch_channel_accepts_only_a_reply_to_its_own_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    own = tmp_path / "one"
    other = tmp_path / "two"
    own.mkdir(mode=0o700)
    other.mkdir(mode=0o700)
    channel = TouchChannel(own)
    fs.write_atomic_text(other / "ready", "ready\n")
    (own / "ready").symlink_to(other / "ready")
    assert not channel.ready()
    (own / "ready").unlink()
    fs.write_atomic_text(own / "ready", "ready\n")
    fs.write_atomic_text(own / "reply", "0" * 32 + " ok\n")
    commands = []

    def answer(_seconds: float) -> None:
        message = (own / "command").read_text()
        commands.append(message)
        assert re.fullmatch(r"[0-9a-f]{32} enable [0-9]{13}\n", message)
        assert not (other / "command").exists()
        fs.write_atomic_text(own / "reply", message.split()[0] + " ok\n")

    monkeypatch.setattr(minecraft_touch_channel.time, "sleep", answer)
    channel.switch(True)
    assert len(commands) == 1
    assert not (own / "command").exists()
    assert channel.flags(initially_enabled=False) == (
        f"--env=STEAMZERO_TOUCH_CHANNEL={own}",
        "--env=STEAMZERO_TOUCH_INITIAL=disable",
    )


def test_failed_touch_request_is_removed_from_the_sandbox(tmp_path: Path, monkeypatch) -> None:
    channel = TouchChannel(tmp_path)
    fs.write_atomic_text(tmp_path / "ready", "ready\n")

    def reply(_seconds: float) -> None:
        identity, _, _ = (tmp_path / "command").read_text().split()
        fs.write_atomic_text(tmp_path / "reply", identity + " failed\n")

    monkeypatch.setattr(minecraft_touch_channel.time, "sleep", reply)
    with pytest.raises(SteamZeroError, match="não confirmou"):
        channel.switch(False)
    assert not (tmp_path / "command").exists()


def test_unanswered_touch_request_expires(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    channel = TouchChannel(tmp_path)
    fs.write_atomic_text(tmp_path / "ready", "ready\n")
    monkeypatch.setattr(minecraft_touch_channel, "_APPLY_TIME", 0)
    monkeypatch.setattr(minecraft_touch_channel, "_REPLY_GRACE", 0)
    with pytest.raises(SteamZeroError, match="não confirmou"):
        channel.switch(True)
    assert not (tmp_path / "command").exists()


def test_desktop_input_commands_do_not_use_the_touch_reply(tmp_path: Path, monkeypatch) -> None:
    channel = TouchChannel(tmp_path)
    fs.write_atomic_text(tmp_path / "ready", "ready\n")
    with pytest.raises(SteamZeroError, match="teclado e mouse"):
        channel.switch_desktop(False)
    fs.write_atomic_text(tmp_path / "desktop-ready", "ready\n")
    commands = []

    def reply(_seconds: float) -> None:
        request = tmp_path / "desktop-command"
        identity, action, _ = request.read_text().split()
        if not commands:
            fs.write_atomic_text(tmp_path / "reply", identity + " ok\n")
        else:
            fs.write_atomic_text(tmp_path / "desktop-reply", identity + " ok\n")
        assert not (tmp_path / "command").exists()
        commands.append(action)

    monkeypatch.setattr(minecraft_touch_channel.time, "sleep", reply)
    channel.switch_desktop(False)
    assert commands == ["disable", "disable"]
    assert not (tmp_path / "desktop-command").exists()
    assert channel.desktop_flags(initially_allowed=False)[-1].endswith("=block")
