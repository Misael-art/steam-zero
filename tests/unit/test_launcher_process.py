# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import sys

from steamzero.adapters import launcher_process


def test_library_opener_tracks_each_central_window(monkeypatch) -> None:
    class Window:
        closed = False

        def poll(self):
            return 0 if self.closed else None

    windows = []
    commands = []

    def spawn(argv):
        commands.append(argv)
        window = Window()
        windows.append(window)
        return window

    monkeypatch.setattr(launcher_process, "spawn_supervised", spawn)
    opener = launcher_process.LibraryAddOpener()
    assert not opener.is_open()
    opener()
    opener()
    assert (
        commands
        == [
            (
                sys.executable,
                "-m",
                "steamzero.cli.main",
                "desktop",
                "ui",
                "--section",
                "library-add",
            )
        ]
        * 2
    )
    windows[0].closed = True
    assert opener.is_open()
    windows[1].closed = True
    assert not opener.is_open()


def test_checkpoint_recovery_requires_matching_receipt(monkeypatch) -> None:
    from types import SimpleNamespace

    import pytest

    calls = []

    def run(argv, **_options):
        calls.append(argv)
        return SimpleNamespace(returncode=0, stdout='{"data":{"gameId":"game","slot":2}}')

    monkeypatch.setattr(launcher_process.subprocess, "run", run)
    result = launcher_process.recover_checkpoint_backup("steamzero", "game", "a" * 64, "b" * 64)
    assert result == {"gameId": "game", "slot": 2}
    assert calls[0][-2:] == ["--confirm", "--json"]
    with pytest.raises(ValueError, match="Confira a galeria"):
        launcher_process.recover_checkpoint_backup("steamzero", "other", "a" * 64, "b" * 64)
    assert len(calls) == 2


def test_native_save_restore_requires_matching_receipt(monkeypatch) -> None:
    from types import SimpleNamespace

    import pytest

    calls = []
    receipt = (
        '{"data":{"gameId":"game","saveKey":"' + "a" * 64 + '","backupId":"' + "b" * 64 + '"}}'
    )

    def run(argv, **_options):
        calls.append(argv)
        return SimpleNamespace(returncode=0, stdout=receipt)

    monkeypatch.setattr(launcher_process.subprocess, "run", run)
    result = launcher_process.restore_native_save_backup("steamzero", "game", "a" * 64, "b" * 64)
    assert result["backupId"] == "b" * 64
    assert calls[0][1:3] == ["emulation", "restore-native-save"]
    assert calls[0][-2:] == ["--confirm", "--json"]
    with pytest.raises(ValueError, match="Confira os saves"):
        launcher_process.restore_native_save_backup("steamzero", "game", "a" * 64, "c" * 64)
