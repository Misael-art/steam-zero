# SPDX-License-Identifier: GPL-3.0-or-later
"""Relações e quarentena reversível de derivados declarados."""

import json
from pathlib import Path

import pytest

from steamzero.core import fs, transaction
from steamzero.core.errors import SteamZeroError
from steamzero.domain import managed_derivatives as derived
from steamzero.domain.library_management import LibraryRootManager


def _group(root: Path) -> tuple[Path, Path, Path]:
    owner = root / "psvita" / "source.zip"
    owner.parent.mkdir(parents=True)
    owner.write_bytes(b"original")
    primary = root / ".steamzero" / "derived" / "vita" / "copy.zip"
    primary.parent.mkdir(parents=True)
    primary.write_bytes(b"copy")
    member = primary.parent / "extra.bin"
    member.write_bytes(b"extra")
    manifest = primary.parent / ".steamzero-derived.json"
    manifest.write_bytes(
        derived.manifest_bytes(
            root, primary, [owner], {p: fs.hash_file(p, algo="sha256") for p in (primary, member)}
        )
    )
    return owner, primary, manifest


def test_group_audit_quarantine_and_rollback_preserve_original(tmp_path: Path) -> None:
    root = tmp_path / "roms"
    owner, primary, manifest = _group(root)
    manager = LibraryRootManager(root)
    audit = manager.audit()
    item = next(i for i in audit["categories"]["related"] if i.get("relation") == "managed-derived")
    assert item["ownerPath"] == owner.relative_to(root).as_posix()
    assert item["fileCount"] == 2
    plan, _ = manager.plan_quarantine(audit, [item["relativePath"]])
    operation = transaction.apply(plan.plan_id, plan.confirm_token)
    assert owner.read_bytes() == b"original"
    assert not primary.exists() and not manifest.exists()
    transaction.rollback(operation.operation_id)
    assert primary.read_bytes() == b"copy"
    assert manifest.is_file()
    assert owner.read_bytes() == b"original"


def test_tampered_output_cannot_be_quarantined(tmp_path: Path) -> None:
    root = tmp_path / "roms"
    owner, primary, _ = _group(root)
    manager = LibraryRootManager(root)
    audit = manager.audit()
    primary.write_bytes(b"changed")
    with pytest.raises(SteamZeroError, match="derivado mudou"):
        manager.plan_quarantine(audit, [primary.relative_to(root).as_posix()])
    assert owner.read_bytes() == b"original"


@pytest.mark.parametrize("attack", ["outside", "source", "symlink", "bad-hash"])
def test_manifest_cannot_claim_originals_or_escape_root(tmp_path: Path, attack: str) -> None:
    root = tmp_path / "roms"
    owner, primary, manifest = _group(root)
    body = json.loads(manifest.read_text())
    if attack == "outside":
        body["outputs"]["../outside"] = "a" * 64
    elif attack == "source":
        body["outputs"][owner.relative_to(root).as_posix()] = "a" * 64
    elif attack == "symlink":
        link = primary.parent / "link"
        link.symlink_to(owner)
        body["outputs"][link.relative_to(root).as_posix()] = "a" * 64
    else:
        body["outputs"][primary.relative_to(root).as_posix()] = "invalid"
    manifest.write_text(json.dumps(body))
    assert derived.read_manifest(root, manifest) is None
    assert derived.discover(root) == []
