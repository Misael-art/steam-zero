# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Contrato do pacote Vita3K derivado."""

from __future__ import annotations

import struct
import time
import zipfile
from pathlib import Path

import pytest

from steamzero.adapters.discovery import vita_packaging
from steamzero.adapters.discovery.vita_packaging import (
    canonical_vita_filename,
    package_vita_app,
    plan_from_app,
)
from steamzero.adapters.emulation import EmulationController
from steamzero.core.errors import SteamZeroError
from steamzero.core.state import StateStore
from steamzero.domain import managed_derivatives


def _sfo(*, title: str, title_id: str) -> bytes:
    keys = b"TITLE_ID\0TITLE\0"
    title_id_bytes = title_id.encode()
    title_bytes = title.encode()
    values = title_id_bytes + b"\0" + title_bytes + b"\0"
    key_offset = 20 + 16 * 2
    data_offset = key_offset + len(keys)
    entries = [
        (0, 0x0204, len(title_id_bytes) + 1, len(title_id_bytes) + 1, 0),
        (9, 0x0204, len(title_bytes) + 1, len(title_bytes) + 1, len(title_id_bytes) + 1),
    ]
    header = struct.pack("<4sIIII", b"\x00PSF", 0x101, key_offset, data_offset, 2)
    index = b"".join(struct.pack("<HHIII", *entry) for entry in entries)
    return header + index + keys + values


def _app(root: Path) -> Path:
    app = root / "PCSF00516"
    (app / "sce_sys").mkdir(parents=True)
    (app / "sce_sys" / "param.sfo").write_bytes(
        _sfo(
            title="LittleBigPlanet™ PlayStation®Vita Marvel Super Hero Edition",
            title_id="PCSF00516",
        )
    )
    (app / "eboot.bin").write_bytes(b"boot")
    (app / "data" / "game.bin").parent.mkdir()
    (app / "data" / "game.bin").write_bytes(b"data")
    return app


def test_vita_filename_keeps_title_id_and_normalizes_unsafe_chars() -> None:
    assert canonical_vita_filename("A/B: Vita", "pcsf00516") == "A-B- Vita [PCSF00516].zip"


def test_vita_app_is_packaged_at_archive_root_without_touching_source(tmp_path: Path) -> None:
    source = _app(tmp_path / "source")
    plan = plan_from_app(source, derived_root=tmp_path / "derived")

    assert plan.estimated_output_bytes >= plan.source_bytes
    assert plan.required_space_bytes > plan.estimated_output_bytes
    result = package_vita_app(plan)

    assert result["status"] == "materialized"
    assert source.is_dir()
    assert (source / "sce_sys" / "param.sfo").is_file()
    with zipfile.ZipFile(plan.destination) as archive:
        assert "sce_sys/param.sfo" in archive.namelist()
        assert "eboot.bin" in archive.namelist()
        assert "data/game.bin" in archive.namelist()
        assert not any(name.startswith("app/") for name in archive.namelist())


def test_vita_package_checks_destination_space_before_writing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = _app(tmp_path / "source")
    plan = plan_from_app(source, derived_root=tmp_path / "derived")
    monkeypatch.setattr(
        vita_packaging.fs, "free_space", lambda _path: plan.required_space_bytes - 1
    )

    with pytest.raises(SteamZeroError) as raised:
        package_vita_app(plan)

    assert raised.value.code == "E-STORAGE-SPACE"
    assert not plan.destination.parent.exists()


def test_vita_package_rejects_symlinked_content(tmp_path: Path) -> None:
    source = _app(tmp_path / "source")
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"outside")
    (source / "data" / "outside.bin").symlink_to(outside)

    try:
        plan_from_app(source, derived_root=tmp_path / "derived")
    except SteamZeroError as exc:
        assert exc.code == "E-CONTENT-UNSAFE-PATH"
    else:
        raise AssertionError("symlink Vita3K deveria ser rejeitado")


def test_existing_vita_package_is_linked_only_after_content_verification(tmp_path: Path) -> None:
    root = tmp_path / "roms"
    source = _app(root / "source")
    destination = root / ".steamzero" / "derived" / "playstation-vita"
    original = plan_from_app(source, derived_root=destination)
    package_vita_app(original)
    existing = plan_from_app(source, derived_root=destination, allow_existing=True)
    assert existing.existing
    result = package_vita_app(existing, library_root=root)
    assert result["status"] == "verified"
    group = managed_derivatives.read_manifest(
        root, managed_derivatives.manifest_path(existing.destination)
    )
    assert group is not None and group["owners"] == [source]
    managed_derivatives.verified_files(group)


def test_existing_vita_package_with_different_content_is_never_linked(tmp_path: Path) -> None:
    root = tmp_path / "roms"
    source = _app(root / "source")
    destination = root / ".steamzero" / "derived" / "playstation-vita"
    original = plan_from_app(source, derived_root=destination)
    package_vita_app(original)
    (source / "eboot.bin").write_bytes(b"evil")
    existing = plan_from_app(source, derived_root=destination, allow_existing=True)
    with pytest.raises(SteamZeroError, match="não confere"):
        package_vita_app(existing, library_root=root)
    assert not managed_derivatives.manifest_path(existing.destination).exists()
    assert existing.destination.is_file()


def test_controller_exposes_governed_vita_package_job(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root = tmp_path / "roms"
    source = _app(root / "LittleBigPlanet")
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    monkeypatch.setattr(controller, "library_roots", lambda: [str(root)])

    plan = controller.plan_action(
        {
            "actionId": "library.vita.package",
            "libraryRoot": str(root),
            "sourcePath": str(source),
        }
    )
    assert plan["kind"] == "emulation.vita.package"
    assert "sem renomear, mover ou apagar a origem" in plan["preview"]
    assert plan["requirements"]["sourceBytes"] > 0
    assert plan["requirements"]["estimatedOutputBytes"] >= plan["requirements"]["sourceBytes"]
    assert plan["requirements"]["packageSpaceBytes"] > plan["requirements"]["estimatedOutputBytes"]
    assert "bytes livres" in plan["preview"]

    applied = controller.apply_action(str(plan["planId"]), str(plan["confirmToken"]))
    job_id = str(applied["jobId"])
    status = None
    for _ in range(100):
        status = controller.get_job_status(job_id)
        if status is not None and status["rawState"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.02)

    assert status is not None
    assert status["rawState"] == "completed"
    destination = (
        root
        / ".steamzero"
        / "derived"
        / "playstation-vita"
        / "LittleBigPlanet PlayStation Vita Marvel Super Hero Edition [PCSF00516].zip"
    )
    assert destination.is_file()
    assert source.is_dir()
    group = managed_derivatives.read_manifest(root, managed_derivatives.manifest_path(destination))
    assert group is not None
    assert group["owners"] == [source]
    assert destination in managed_derivatives.verified_files(group)
    controller.close()
