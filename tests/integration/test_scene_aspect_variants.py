# SPDX-License-Identifier: GPL-3.0-or-later
"""The shared scene renderer draws Studio aspect variants (16:10, 16:9, 21:9)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from tests.integration.test_ui_shell_retrofe_import_late_response import RUNNER


@pytest.mark.visual
def test_scene_renderer_picks_the_variant_of_the_view_aspect() -> None:
    assert RUNNER is not None, "qmltestrunner Qt 6 é obrigatório para esta prova"
    root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env.update({"QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software"})
    completed = subprocess.run(
        [str(RUNNER), "-input", str(root / "tests/qml/check_scene_aspect_variants.qml")],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    output = (completed.stdout or "") + (completed.stderr or "")
    assert completed.returncode == 0, output[-5000:]
    assert (
        "PASS   : qmltestrunner::SceneAspectVariants::test_each_aspect_uses_its_geometry" in output
    )
