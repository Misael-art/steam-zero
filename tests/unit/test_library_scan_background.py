# SPDX-License-Identifier: GPL-3.0-or-later
"""Background library scans retain their previous cache on cancellation or stale roots."""

import json
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from steamzero.adapters import emulation
from steamzero.adapters.emulation import EmulationController
from steamzero.core.errors import SteamZeroError
from steamzero.core.state import StateStore
from steamzero.jobs.manager import JobCancelled


def test_scan_returns_before_completion_deduplicates_and_cancels(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    monkeypatch.setattr(controller, "library_roots", lambda: ["root"])
    entered, release = threading.Event(), threading.Event()

    def scan(ctx):
        entered.set()
        assert release.wait(5)
        ctx.safepoint()
        return {"games": 1}

    monkeypatch.setattr(controller, "_scan_library_now", scan)
    try:
        first = controller.queue_library_scan()
        assert entered.wait(5)
        second = controller.queue_library_scan()
        assert second["jobId"] == first["jobId"]
        with controller._background_lock:
            worker = controller._background_threads[first["jobId"]]
        controller.cancel_job(first["jobId"])
        release.set()
        worker.join(5)
        assert not worker.is_alive()
        assert controller.get_job_status(first["jobId"])["rawState"] == "cancelled"
    finally:
        release.set()
        controller.close()


def test_scan_rejects_changed_roots_before_reading(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    monkeypatch.setattr(controller, "library_roots", lambda: ["new-root"])
    scan = Mock()
    monkeypatch.setattr(controller, "_scan_library_now", scan)
    with pytest.raises(SteamZeroError, match="raízes"):
        controller._library_scan_job_handler(
            SimpleNamespace(params={"roots": ["old-root"]}), Mock()
        )
    scan.assert_not_called()
    controller.close()


def test_scan_does_not_publish_after_roots_change(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    roots = iter([[], ["new-root"]])
    monkeypatch.setattr(controller, "library_roots", lambda: next(roots))
    cache = controller._library_cache_path
    with pytest.raises(SteamZeroError, match="raízes mudaram"):
        controller._scan_library_now()
    assert not cache.exists()
    controller.close()


def test_cancel_before_publish_preserves_previous_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    monkeypatch.setattr(controller, "library_roots", lambda: [])
    cache = controller._library_cache_path
    cache.parent.mkdir(parents=True)
    cache.write_text("previous")
    ctx = Mock()
    ctx.safepoint.side_effect = JobCancelled
    with pytest.raises(JobCancelled):
        controller._scan_library_now(ctx)
    assert cache.read_text() == "previous"
    controller.close()


def test_post_commit_refresh_reports_busy_without_failing_the_change(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    monkeypatch.setattr(
        controller, "queue_library_scan", Mock(side_effect=SteamZeroError("E-CONTENT-BUSY"))
    )
    result = controller._refresh_library_after_change(True)
    assert result["status"] == "not-started"
    assert result["reason"]
    controller.close()


def test_disconnected_registered_root_keeps_games_until_rescan(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    root = tmp_path / "external"
    root.mkdir()
    (root / "Example [0100ABCDEF123000].nsp").write_bytes(b"owned fixture")
    config = controller._roots_path
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"schemaVersion": 1, "roots": [str(root)]}))
    try:
        assert controller.scan_library()["games"] == 1
        original = controller._load_library_cache()[0][0]
        inventory = emulation.SwitchLibraryScanner.inventory

        def unreadable(scanner, selected):
            if selected == root:
                raise PermissionError("unreadable")
            return inventory(scanner, selected)

        with monkeypatch.context() as patch:
            patch.setattr(emulation.SwitchLibraryScanner, "inventory", unreadable)
            assert controller.scan_library()["unavailableGames"] == 1
            assert controller._load_library_cache()[0][0]["sourceUnavailable"] is True
        assert controller.scan_library()["unavailableGames"] == 0
        unplugged = tmp_path / "disconnected"
        root.rename(unplugged)
        result = controller.scan_library()
        assert result["unavailableGames"] == 1
        offline = controller._load_library_cache()[0][0]
        assert offline["id"] == original["id"]
        assert offline["state"] == "unavailable"
        plan, removed, total = controller._projection_repair_plan()
        assert (removed, total) == (0, 1)
        controller.apply_action(plan.plan_id, plan.confirm_token)
        assert controller._load_library_cache()[0][0]["id"] == original["id"]
        with pytest.raises(SteamZeroError, match="reconecte"):
            controller._current_game(str(original["id"]))
        unplugged.rename(root)
        with pytest.raises(SteamZeroError, match="reconecte"):
            controller._current_game(str(original["id"]))
        assert controller.scan_library()["unavailableGames"] == 0
        restored = controller._load_library_cache()[0][0]
        assert restored["id"] == original["id"]
        assert not restored.get("sourceUnavailable")
        root.rename(unplugged)
        config.write_text(json.dumps({"schemaVersion": 1, "roots": []}))
        assert controller.scan_library()["games"] == 0
        assert controller._load_library_cache()[0] == []
    finally:
        controller.close()
