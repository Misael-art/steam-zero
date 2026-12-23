# SPDX-License-Identifier: GPL-3.0-or-later
"""Single-master wheel (section 22.5) through the service and the shared renderer."""

from __future__ import annotations

import colorsys
import json
import os
import struct
import subprocess
import zlib
from pathlib import Path

import pytest
from tests.integration.test_ui_shell_retrofe_import_late_response import RUNNER

from steamzero.adapters.scene_studio import SceneStudioService


def _logo(path: Path, rgb: tuple[int, int, int], size: int = 96) -> Path:
    """Coloured disc on transparent background: alpha drives the outline."""
    rows = []
    centre = (size - 1) / 2
    for y in range(size):
        row = bytearray(b"\x00")
        for x in range(size):
            inside = (x - centre) ** 2 + (y - centre) ** 2 <= (size * 0.42) ** 2
            row += bytes((*rgb, 255 if inside else 0))
        rows.append(bytes(row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"".join(rows)))
        + chunk(b"IEND", b"")
    )
    return path


def _saturation(image: object, box: tuple[int, int, int, int]) -> float:
    crop = image.crop(box).convert("RGBA")  # type: ignore[attr-defined]
    values = [
        colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)[1]
        for r, g, b, a in crop.getdata()
        if a > 200 and max(r, g, b) > 40
    ]
    return sum(values) / len(values) if values else 0.0


@pytest.mark.visual
def test_wheel_navigation_interruption_missing_art_and_focus_fallback(tmp_path: Path) -> None:
    assert RUNNER is not None, "qmltestrunner Qt 6 é obrigatório para esta prova"
    service = SceneStudioService(tmp_path / "scenes")
    sid = service.create("org.test.wheel-view", "Wheel")["sessionId"]
    colours = [(230, 60, 40), (40, 170, 90), (50, 110, 230), (240, 190, 30), (190, 60, 200)]
    media = [
        service.import_media(sid, _logo(tmp_path / f"logo-{i}.png", rgb), origin="library")[
            "mediaId"
        ]
        for i, rgb in enumerate(colours)
    ]
    snapshot = service.transact(sid, "add-wheel", {"mediaIds": media})
    wheel_id = snapshot["selection"][0]
    snapshot = service.transact(
        sid,
        "set-wheel",
        {"layerId": wheel_id, "changes": {"motion": {"durationMs": 160}, "itemWidth": 0.16}},
    )
    wheel = snapshot["compiledWheels"][wheel_id]
    project_root = Path(__file__).resolve().parents[2]
    capture_dir = project_root / "build" / "visual-evidence" / "scene-wheel"
    capture_dir.mkdir(parents=True, exist_ok=True)
    config = project_root / "build" / "scene-wheel-view.json"
    assert not config.exists(), "há um arquivo efêmero anterior que precisa ser inspecionado"
    config.write_text(
        json.dumps(
            {
                "wheel": wheel,
                "count": len(media),
                "durationMs": 160,
                "captureDir": str(capture_dir),
            }
        ),
        encoding="utf-8",
    )
    backend = os.environ.get("STEAMZERO_WHEEL_BACKEND", "software")
    env = os.environ.copy()
    env.update(
        {
            "QT_QPA_PLATFORM": "offscreen",
            "QT_QUICK_BACKEND": backend,
            "QT_FORCE_STDERR_LOGGING": "1",
            "QT_LOGGING_RULES": "",
            "QML_XHR_ALLOW_FILE_READ": "1",
        }
    )
    try:
        completed = subprocess.run(
            [str(RUNNER), "-input", str(project_root / "tests/qml/check_scene_wheel_view.qml")],
            cwd=project_root,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    finally:
        config.unlink(missing_ok=True)
    output = (completed.stdout or "") + (completed.stderr or "")
    assert completed.returncode == 0, output[-7000:]
    assert "Totals: 7 passed, 0 failed" in output, output[-7000:]
    # One file per master in the project store: variants are never persisted.
    assert sorted(p.name for p in (tmp_path / "scenes" / "masters").iterdir()) == sorted(media)
    line = next(line for line in output.splitlines() if "WHEEL backend=" in line)
    api = line.split("backend=", 1)[1].split()[0]
    effects = line.rsplit("effects=", 1)[1].strip() == "true"
    from PIL import Image

    shot = Image.open(capture_dir / f"wheel-focus-2-backend-{api}.png")
    entries = wheel["states"][2]["entries"]
    scale = min(1024 / wheel["bounds"]["width"], 384 / wheel["bounds"]["height"])

    def box(entry: dict[str, float]) -> tuple[int, int, int, int]:
        cx = (entry["x"] + entry["width"] / 2) * scale
        cy = (entry["y"] + entry["height"] / 2) * scale
        half = min(entry["width"], entry["height"]) * scale * 0.25
        return (int(cx - half), int(cy - half), int(cx + half), int(cy + half))

    centre = _saturation(shot, box(entries[2]))
    side = _saturation(shot, box(entries[1]))
    (capture_dir / f"wheel-saturation-backend-{api}.json").write_text(
        json.dumps({"backend": api, "effects": effects, "centre": centre, "side": side}),
        encoding="utf-8",
    )
    assert centre > 0.5, (centre, side)
    if effects:
        # RHI: the side recipe renders grayscale from the same coloured master. The
        # side is drawn at the authored opacity over the bluish stage background,
        # so a little of that hue remains; compare against the coloured centre.
        assert side < 0.2 * centre, (centre, side)
    else:
        # Software: recipes are not drawn; the side keeps its colour (partial),
        # and focus stays distinguishable by scale, opacity and the frame.
        assert side > 0.3, (centre, side)
