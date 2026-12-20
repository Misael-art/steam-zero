# SPDX-License-Identifier: GPL-3.0-or-later
"""O catálogo de planejamento cobre os manifestos sem publicar capacidades."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "docs/recovery/2026-10-16/catalogo-experiencias.json"


def test_planning_catalog_matches_platforms_and_tracks_evidence() -> None:
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    platforms = catalog["platforms"]
    manifests = {
        str(path.relative_to(ROOT)): json.loads(path.read_text(encoding="utf-8"))["id"]
        for path in (ROOT / "src/steamzero/platform_manifests").glob("*.platform.json")
    }
    assert len(platforms) == len(manifests) == len(set(manifests.values()))
    assert {row["manifest"]: row["platformId"] for row in platforms} == manifests
    assert set(catalog["variantRules"]) <= set(manifests.values())
    for row in platforms:
        assert row["publishAsAvailable"] is False, row["platformId"]
        assert row["validationNext"].strip()
        assert set(row["sourceRefs"]) <= catalog["sources"].keys()
        expected = "upstream-reference-plus-design" if row["sourceRefs"] else "design-hypothesis"
        assert row["evidenceClass"] == expected, row["platformId"]


def test_planning_proposals_resolve_to_status_items_without_runtime_grants() -> None:
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    ids = {
        json.loads(path.read_text(encoding="utf-8"))["id"]
        for path in (ROOT / "docs/status/items").glob("*.json")
    }
    for feature in catalog["features"].values():
        assert feature["status"] == "proposal"
        assert feature["deliveryItem"] in ids
    for row in catalog["platforms"] + catalog["additionalTargets"]:
        assert row["deliveryState"] == "not-validated"
        assert row.get("publishAsAvailable", False) is False
        assert set(row["featureRefs"]) <= catalog["features"].keys()
