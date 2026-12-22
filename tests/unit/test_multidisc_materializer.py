# SPDX-License-Identifier: GPL-3.0-or-later
"""Transactional archive-to-M3U projection tests."""

from __future__ import annotations

import subprocess
import time
import zipfile
from pathlib import Path

import pytest

from steamzero.adapters.emulation import EmulationController
from steamzero.adapters.multidisc_materializer import (
    ArchiveMaterializationRequest,
    ArchiveMaterializer,
    MaterializationRequest,
    MultiDiscMaterializer,
    list_external_archive_members,
)
from steamzero.core.errors import SteamZeroError
from steamzero.core.state import StateStore
from steamzero.domain import managed_derivatives
from steamzero.domain.multidisc_artifacts import OWNERSHIP_MARKER


def _manifest(*, support: str = "unproven", container: str = "extract") -> dict[str, object]:
    return {
        "media": {
            "containerPolicy": container,
            "multiDisc": {
                "enabled": True,
                "descriptor": "m3u",
                "media": ["adf"],
                "filenamePatterns": ["disc", "disk"],
                "requiresContinuousSequence": True,
                "adapterPlaylistSupport": support,
                "archiveMemberPolicy": {"allowedFormats": ["adf"]},
            },
        }
    }


def test_7z_listing_parses_technical_fields_without_the_archive_header(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    archive = tmp_path / "Library Game.7z"
    output = (
        "Path = Folder\nSize = 0\nFolder = +\nAttributes = D drwxr-xr-x\n\n"
        "Path = Folder/Internal Name.nes\nSize = 24592\nAttributes = A -rw-r--r--\n"
        "Encrypted = -\n\n"
    )

    def run(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert argv == ["/fake/7z", "l", "-slt", "-ba", "-y", "--", str(archive)]
        assert kwargs["timeout"] == 3
        return subprocess.CompletedProcess(argv, 0, stdout=output, stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    assert list_external_archive_members(archive, executable="/fake/7z", timeout=3) == (
        ("Folder/Internal Name.nes", 24592),
    )
    output = output.replace("A -rw-r--r--", "A lrwxrwxrwx")
    with pytest.raises(SteamZeroError, match="vinculado"):
        list_external_archive_members(archive, executable="/fake/7z", timeout=3)


def _zip(path: Path, members: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)


def _request(
    root: Path, sources: list[Path], title: str = "Street Fighter"
) -> MaterializationRequest:
    return MaterializationRequest(
        platform_id="amiga",
        system_id="amiga1200",
        title=title,
        source_paths=tuple(sources),
        library_root=root,
        manifest=_manifest(),
    )


def test_zip_archive_is_extracted_and_m3u_is_published_atomically(tmp_path: Path) -> None:
    archives: list[Path] = []
    for number in range(1, 3):
        archive = tmp_path / f"Street Fighter (Disk {number} of 2).zip"
        _zip(archive, {f"Street Fighter (Disk {number} of 2).adf": bytes([number])})
        archives.append(archive)

    materializer = MultiDiscMaterializer()
    inspection = materializer.inspect(_request(tmp_path, archives))
    assert inspection.state == "needs-extraction"
    result = materializer.run(_request(tmp_path, archives))

    destination = tmp_path / ".steamzero" / "derived" / "amiga" / "street-fighter"
    descriptor = destination / "street-fighter.m3u"
    assert result["status"] == "materialized"
    descriptor_lines = descriptor.read_text(encoding="utf-8").splitlines()
    assert descriptor_lines == [
        OWNERSHIP_MARKER,
        "# SteamZero-MultiDisc-Set: amiga:amiga1200:street fighter",
        "# SteamZero-MultiDisc-Disc: amiga:amiga1200:street fighter:disc-1",
        "disk-01.adf",
        "# SteamZero-MultiDisc-Disc: amiga:amiga1200:street fighter:disc-2",
        "disk-02.adf",
    ]
    assert (destination / "disk-01.adf").read_bytes() == b"\x01"
    assert (destination / "disk-02.adf").read_bytes() == b"\x02"
    assert all(path.read_bytes() for path in archives)
    groups = managed_derivatives.discover(tmp_path)
    assert len(groups) == 1
    assert groups[0]["primary"] == descriptor
    assert set(groups[0]["owners"]) == set(archives)
    managed_derivatives.verified_files(groups[0])


def test_user_owned_playlist_is_a_conflict(tmp_path: Path) -> None:
    first = tmp_path / "Game (Disk 1 of 2).adf"
    second = tmp_path / "Game (Disk 2 of 2).adf"
    first.write_bytes(b"one")
    second.write_bytes(b"two")
    destination = tmp_path / ".steamzero" / "derived" / "amiga" / "game"
    destination.mkdir(parents=True)
    (destination / "game.m3u").write_text("Game (Disk 1 of 2).adf\n", encoding="utf-8")

    inspection = MultiDiscMaterializer().inspect(_request(tmp_path, [first, second], "Game"))
    assert inspection.state == "conflict"
    with pytest.raises(SteamZeroError, match="ownership"):
        MultiDiscMaterializer().run(_request(tmp_path, [first, second], "Game"))
    assert (destination / "game.m3u").read_text(encoding="utf-8").startswith("Game")


def test_unsafe_zip_never_creates_projection(tmp_path: Path) -> None:
    archive = tmp_path / "Game (Disk 1 of 2).zip"
    _zip(archive, {"../escape.adf": b"bad"})
    second = tmp_path / "Game (Disk 2 of 2).zip"
    _zip(second, {"Game (Disk 2 of 2).adf": b"two"})

    inspection = MultiDiscMaterializer().inspect(_request(tmp_path, [archive, second], "Game"))
    assert inspection.state == "unsafe"
    assert not (tmp_path / ".steamzero").exists()


def test_single_game_archive_is_extracted_to_owned_tree(tmp_path: Path) -> None:
    archive = tmp_path / "Dreaming Sarah.rar.zip"
    _zip(archive, {"PPSA02929-app0/eboot.bin": b"ELF", "sce_sys/param.sfo": b"SFO"})
    request = ArchiveMaterializationRequest(
        platform_id="playstation-5",
        system_id="ps5",
        title="Dreaming Sarah",
        source_path=archive,
        library_root=tmp_path,
        manifest={"media": {"containerPolicy": "extract"}},
    )

    materializer = ArchiveMaterializer()
    assert materializer.inspect(request).state == "needs-extraction"
    result = materializer.run(request)

    destination = tmp_path / ".steamzero" / "derived" / "playstation-5" / "dreaming-sarah"
    assert result["status"] == "materialized"
    assert (destination / "PPSA02929-app0" / "eboot.bin").read_bytes() == b"ELF"
    manifest = (destination / ".steamzero-archive.json").read_text(encoding="utf-8")
    assert '"ownership": "SteamZero-Archive-Managed: true"' in manifest
    assert archive.is_file()
    groups = managed_derivatives.discover(tmp_path)
    assert len(groups) == 1
    assert groups[0]["owners"] == [archive]
    managed_derivatives.verified_files(groups[0])
    (destination / ".steamzero-derived.json").unlink()
    assert materializer.run(request)["status"] == "current"
    assert len(managed_derivatives.discover(tmp_path)) == 1


def test_single_game_archive_rejects_zip_slip_before_publish(tmp_path: Path) -> None:
    archive = tmp_path / "Game.zip"
    _zip(archive, {"../escape.bin": b"bad"})
    request = ArchiveMaterializationRequest(
        platform_id="playstation-4",
        system_id="ps4",
        title="Game",
        source_path=archive,
        library_root=tmp_path,
        manifest={"media": {"containerPolicy": "extract"}},
    )

    with pytest.raises(SteamZeroError, match=r"archive|membro|traversal"):
        ArchiveMaterializer().run(request)
    assert not (tmp_path / ".steamzero").exists()


def test_cancelled_materialization_cleans_staging_and_leaves_destination(tmp_path: Path) -> None:
    archives: list[Path] = []
    for number in range(1, 3):
        archive = tmp_path / f"Game (Disk {number} of 2).zip"
        _zip(archive, {f"Game (Disk {number} of 2).adf": bytes([number])})
        archives.append(archive)
    calls = 0

    def cancel_after_first() -> None:
        nonlocal calls
        calls += 1
        if calls > 1:
            raise RuntimeError("cancelled")

    with pytest.raises(RuntimeError, match="cancelled"):
        MultiDiscMaterializer().run(
            _request(tmp_path, archives, "Game"), safepoint=cancel_after_first
        )
    assert not (tmp_path / ".steamzero").exists()


def test_unsupported_platform_contract_does_not_publish_x68000_m3u(tmp_path: Path) -> None:
    first = tmp_path / "Game (Disk 1 of 2).dim"
    second = tmp_path / "Game (Disk 2 of 2).dim"
    first.write_bytes(b"one")
    second.write_bytes(b"two")
    request = MaterializationRequest(
        platform_id="x68000",
        system_id="x68000",
        title="Game",
        source_paths=(first, second),
        library_root=tmp_path,
        manifest={
            "media": {
                "containerPolicy": "native",
                "multiDisc": {
                    "enabled": True,
                    "descriptor": "m3u",
                    "media": ["dim"],
                    "filenamePatterns": ["disc", "disk"],
                    "adapterPlaylistSupport": "unsupported",
                },
            }
        },
    )
    inspection = MultiDiscMaterializer().inspect(request)
    assert inspection.state == "needs-platform-contract"
    assert not (tmp_path / ".steamzero").exists()


def test_controller_action_starts_async_materialization_job(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root = tmp_path / "roms"
    root.mkdir()
    first = root / "Game (Disk 1 of 2).adf"
    second = root / "Game (Disk 2 of 2).adf"
    first.write_bytes(b"one")
    second.write_bytes(b"two")
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    monkeypatch.setattr(controller, "library_roots", lambda: [str(root)])

    plan = controller.plan_action(
        {
            "actionId": "multidisc.materialize",
            "platformId": "amiga",
            "systemId": "amiga1200",
            "title": "Game",
            "libraryRoot": str(root),
            "sourcePaths": [str(first), str(second)],
        }
    )
    applied = controller.apply_action(str(plan["planId"]), str(plan["confirmToken"]))
    job_id = str(applied["jobId"])
    for _ in range(100):
        status = controller.get_job_status(job_id)
        if status is not None and status["rawState"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.02)
    assert status is not None
    assert status["rawState"] == "completed"
    assert (root / ".steamzero" / "derived" / "amiga" / "game" / "game.m3u").is_file()


def test_materialization_job_refreshes_catalog_after_atomic_publish(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root = tmp_path / "roms"
    root.mkdir()
    first = root / "Game (Disk 1 of 2).adf"
    second = root / "Game (Disk 2 of 2).adf"
    first.write_bytes(b"one")
    second.write_bytes(b"two")
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    monkeypatch.setattr(controller, "library_roots", lambda: [str(root)])
    monkeypatch.setattr(
        controller,
        "_scan_library_now",
        lambda _ctx: {"status": "scanned", "games": 1, "filesFound": 3, "errors": []},
    )

    plan = controller.plan_action(
        {
            "actionId": "multidisc.materialize",
            "platformId": "amiga",
            "systemId": "amiga1200",
            "title": "Game",
            "libraryRoot": str(root),
            "sourcePaths": [str(first), str(second)],
        }
    )
    applied = controller.apply_action(str(plan["planId"]), str(plan["confirmToken"]))
    job_id = str(applied["jobId"])
    for _ in range(100):
        status = controller.get_job_status(job_id)
        if status is not None and status["rawState"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.02)

    assert status is not None
    assert status["rawState"] == "completed"
    assert status["result"]["catalogRefresh"] == {
        "status": "scanned",
        "games": 1,
        "filesFound": 3,
        "errors": [],
    }


def test_controller_exposes_single_archive_materialization_action(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root = tmp_path / "roms"
    root.mkdir()
    archive = root / "Dreaming Sarah.zip"
    _zip(archive, {"PPSA02929-app0/eboot.bin": b"ELF"})
    controller = EmulationController(store_factory=lambda: StateStore(tmp_path / "state.db"))
    monkeypatch.setattr(controller, "library_roots", lambda: [str(root)])
    monkeypatch.setattr(
        controller,
        "_scan_library_now",
        lambda _ctx: {"status": "scanned", "games": 1, "filesFound": 2, "errors": []},
    )

    plan = controller.plan_action(
        {
            "actionId": "archive.materialize",
            "platformId": "playstation-5",
            "systemId": "ps5",
            "title": "Dreaming Sarah",
            "libraryRoot": str(root),
            "sourcePath": str(archive),
        }
    )
    applied = controller.apply_action(str(plan["planId"]), str(plan["confirmToken"]))
    job_id = str(applied["jobId"])
    for _ in range(100):
        status = controller.get_job_status(job_id)
        if status is not None and status["rawState"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.02)

    assert status is not None
    assert status["rawState"] == "completed"
    assert status["result"]["catalogRefresh"]["status"] == "scanned"
    extracted = (
        root
        / ".steamzero"
        / "derived"
        / "playstation-5"
        / "dreaming-sarah"
        / "PPSA02929-app0"
        / "eboot.bin"
    )
    assert extracted.is_file()


@pytest.mark.parametrize(
    "damage",
    [
        "bytes",
        "missing",
        "source",
        "legacy",
        "link",
        "parent-link",
        "identity",
        "malformed",
        "hashes",
    ],
)
def test_archive_verification_and_recovery(tmp_path: Path, damage: str) -> None:
    import json

    source = tmp_path / "Game.zip"
    _zip(source, {"app/eboot.bin": b"game", "app/notes.txt": b"notes"})
    request = ArchiveMaterializationRequest(
        "playstation-5",
        "ps5",
        "Game",
        source,
        tmp_path,
        {
            "media": {
                "containerPolicy": "extract",
                "extensions": ["bin"],
                "formats": {"ps5dir": ["bin"]},
            }
        },
    )
    materializer = ArchiveMaterializer()
    materializer.run(request)
    assert materializer.inspect(request).state == "current"
    target = materializer.launch_target(request)
    marker_path = materializer.destination(request) / ".steamzero-archive.json"
    marker = json.loads(marker_path.read_text())
    if damage == "bytes":
        target.write_bytes(b"tampered")
    elif damage == "missing":
        target.unlink()
    elif damage == "source":
        _zip(source, {"app/eboot.bin": b"new-game"})
    elif damage == "link":
        target.unlink()
        target.symlink_to(source)
    elif damage == "parent-link":
        target.parent.rename(target.parent.with_name("original"))
        target.parent.symlink_to(target.parent.with_name("original"), target_is_directory=True)
    elif damage == "identity":
        marker["platformId"] = "other"
    elif damage == "malformed":
        marker = []
    elif damage == "hashes":
        marker["entryHashes"] = {}
    else:
        marker["schemaVersion"] = 1
        marker.pop("entryHashes")
    if damage in {"identity", "malformed", "hashes", "legacy"}:
        marker_path.write_text(json.dumps(marker))
    assert materializer.inspect(request).state != "current"
    with pytest.raises(SteamZeroError):
        materializer.launch_target(request)
    if damage in {"bytes", "missing", "source", "legacy"}:
        materializer.run(request)
        assert materializer.launch_target(request).read_bytes() == (
            b"new-game" if damage == "source" else b"game"
        )
    else:
        with pytest.raises(SteamZeroError):
            materializer.run(request)


@pytest.mark.parametrize(
    "members",
    [
        {"one/eboot.bin": b"one", "two/eboot.bin": b"two"},
        {"notes.txt": b"no game"},
    ],
)
def test_archive_launch_never_guesses_an_entry(tmp_path: Path, members: dict[str, bytes]) -> None:
    source = tmp_path / "Game.zip"
    _zip(source, members)
    request = ArchiveMaterializationRequest(
        "playstation-5",
        "ps5",
        "Game",
        source,
        tmp_path,
        {
            "media": {
                "containerPolicy": "extract",
                "extensions": ["bin"],
                "formats": {"ps5dir": ["bin"]},
            }
        },
    )
    materializer = ArchiveMaterializer()
    materializer.run(request)
    with pytest.raises(SteamZeroError, match="alvo único"):
        materializer.launch_target(request)
