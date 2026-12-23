# SPDX-License-Identifier: GPL-3.0-or-later
"""Scene authoring and Journey map through the production bridge (offscreen Qt)."""

from __future__ import annotations

import errno
import json
import shutil
import struct
import subprocess
import urllib.error
import wave
import zlib
from pathlib import Path

import pytest
from tests.integration.test_experience_journey_bridge_e2e import (  # noqa: F401
    _request,
    journey_bridge,
)
from tests.integration.test_native_wheel_audio import _fixture_clip
from tests.integration.test_ui_shell_retrofe_import_late_response import RUNNER
from tests.unit.test_studio_preview_library import _catalog, _file

from qml_capture_runner import CanonicalEnvironment
from steamzero.core import fs


def _png(path: Path, width: int, height: int, rgb: tuple[int, int, int]) -> Path:
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    return path


def _wav(path: Path) -> Path:
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        stream.writeframes(b"\0\0" * 16_000)
    return path


def test_scene_preview_reads_opted_in_collection_through_bridge(
    journey_bridge,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base, token, _ = journey_bridge
    collection = tmp_path / "collection"
    _catalog(collection)
    _file(collection, "roms/nes/Jogo.zip")
    cover = _file(collection, "media/nes/cover-front/Jogo.png")
    video = _file(collection, "media/nes/video/Jogo.mp4")
    _file(collection, "roms/snes/Jogo 2.zip")
    screenshot = _file(collection, "media/snes/screenshot/Jogo 2.png")
    monkeypatch.setenv("STEAMZERO_STUDIO_PREVIEW_LIBRARY", str(collection))
    monkeypatch.setenv("STEAMZERO_STUDIO_PREVIEW_PLATFORM", "nes")
    created = _request(
        base,
        token,
        "/studio/scene/create",
        method="POST",
        payload={"projectId": "org.test.local-collection", "name": "Coleção"},
    )

    def preview(changes: dict[str, object]) -> dict:
        return _request(
            base,
            token,
            "/studio/scene/transact",
            method="POST",
            payload={
                "sessionId": created["sessionId"],
                "operation": "preview-library",
                "payload": changes,
            },
        )

    initial = preview({})
    assert initial["library"]["source"] == "retrofe-local"
    assert initial["library"]["platformId"] == "nes"
    assert initial["library"]["items"][0]["coverUrl"] == cover.as_uri()
    assert initial["library"]["items"][0]["videoUrl"] == video.as_uri()
    switched = preview({"platformId": "snes", "page": 0})
    assert switched["library"]["items"][0]["screenshotUrl"] == screenshot.as_uri()
    assert switched["view"] == initial["view"]
    members = _file(collection, "frontend/RetroFE/collections/Franquia/Super Nintendo.sub")
    members.write_text("Jogo 2\n", encoding="utf-8")
    _request(
        base,
        token,
        "/studio/scene/transact",
        method="POST",
        payload={
            "sessionId": created["sessionId"],
            "operation": "set-collection",
            "payload": {"name": "Franquia"},
        },
    )
    scoped = preview({})["library"]
    assert scoped["collection"] == "Franquia"
    assert {option["id"] for option in scoped["platforms"]} == {"snes"}
    assert [row["title"] for row in scoped["items"]] == ["Jogo 2"]
    with pytest.raises(urllib.error.HTTPError) as invalid:
        preview({"page": True})
    assert invalid.value.code == 400


def test_scene_bridge_roundtrip_and_refusals(journey_bridge, tmp_path: Path) -> None:  # noqa: F811
    base, token, _ = journey_bridge
    photo = _png(tmp_path / "a.png", 64, 36, (200, 40, 40))
    created = _request(
        base,
        token,
        "/studio/scene/create",
        method="POST",
        payload={"projectId": "org.test.bridge-scene", "name": "Ponte"},
    )
    sid = created["sessionId"]
    imported = _request(
        base,
        token,
        "/studio/scene/import-media",
        method="POST",
        payload={"sessionId": sid, "path": str(photo), "origin": "folder"},
    )
    media_id = imported["mediaId"]
    assert imported["document"]["masters"][0]["width"] == 64
    dropped = _request(
        base,
        token,
        "/studio/scene/transact",
        method="POST",
        payload={
            "sessionId": sid,
            "operation": "drop",
            "payload": {"mediaId": media_id, "x": 0.5, "y": 0.5},
        },
    )
    assert len(dropped["document"]["scenes"][0]["layers"]) == 1
    with pytest.raises(urllib.error.HTTPError) as refused:
        _request(
            base,
            token,
            "/studio/scene/transact",
            method="POST",
            payload={"sessionId": sid, "operation": "exec", "payload": {}},
        )
    assert refused.value.code == 400
    bogus = tmp_path / "x.png"
    bogus.write_bytes(b"not an image")
    with pytest.raises(urllib.error.HTTPError):
        _request(
            base,
            token,
            "/studio/scene/import-media",
            method="POST",
            payload={"sessionId": sid, "path": str(bogus), "origin": "folder"},
        )
    saved = _request(base, token, "/studio/scene/save", method="POST", payload={"sessionId": sid})
    assert saved["status"] == "saved"
    photo.unlink()  # source moved: the project master store keeps integrity
    reopened = _request(
        base,
        token,
        "/studio/scene/load",
        method="POST",
        payload={"projectId": "org.test.bridge-scene"},
    )
    assert reopened["media"][0]["status"] == "available"
    assert reopened["document"] == saved["snapshot"]["document"]


def test_failed_write_through_bridge_preserves_saved_project_and_session(
    journey_bridge,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base, token, _ = journey_bridge
    created = _request(
        base,
        token,
        "/studio/scene/create",
        method="POST",
        payload={"projectId": "org.test.write-failure", "name": "Falha"},
    )
    sid = created["sessionId"]

    def transact(operation: str, payload: dict[str, object]) -> dict[str, object]:
        return _request(
            base,
            token,
            "/studio/scene/transact",
            method="POST",
            payload={"sessionId": sid, "operation": operation, "payload": payload},
        )

    transact("add-text", {"text": "Salvo", "x": 0.1, "y": 0.1})
    _request(base, token, "/studio/scene/save", method="POST", payload={"sessionId": sid})
    scenes = tmp_path / "xdg-data" / "steamzero" / "scenes"
    project = scenes / "org.test.write-failure.scene.json"
    saved_bytes = project.read_bytes()
    edited = transact("add-text", {"text": "Depois", "x": 0.2, "y": 0.2})
    assert edited["dirty"] is True
    real_write = fs.write_atomic

    def disk_full(path: Path, data: bytes, **kwargs: object) -> None:
        if path.name.endswith(".scene.json") and not path.name.endswith(".draft.json"):
            raise OSError(errno.ENOSPC, "No space left on device")
        real_write(path, data, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(fs, "write_atomic", disk_full)
    try:
        with pytest.raises(urllib.error.HTTPError) as refused:
            _request(base, token, "/studio/scene/save", method="POST", payload={"sessionId": sid})
        detail = json.loads(refused.value.read().decode("utf-8"))
        assert refused.value.code == 400
        assert "preservado" in json.dumps(detail, ensure_ascii=False)
        assert project.read_bytes() == saved_bytes
        # The session keeps the unsaved edit; the author can retry after fixing the folder.
        still = transact("select", {"layerId": None})
        assert still["dirty"] is True
        assert len(still["document"]["scenes"][0]["layers"]) == 2
    finally:
        monkeypatch.setattr(fs, "write_atomic", real_write)
    retried = _request(base, token, "/studio/scene/save", method="POST", payload={"sessionId": sid})
    assert retried["snapshot"]["dirty"] is False
    assert project.read_bytes() != saved_bytes


@pytest.mark.visual
def test_scene_authoring_qml_with_mouse_through_real_bridge(
    journey_bridge,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert RUNNER is not None, "qmltestrunner Qt 6 é obrigatório para esta prova"
    base, token, _ = journey_bridge
    root = Path(__file__).resolve().parents[2]
    config = root / "build" / "studio-scene-e2e.json"
    # Published by the canonical visual gate (build/visual-evidence/**) on failure.
    evidence_dir = root / "build" / "visual-evidence" / "studio-scene"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    config.parent.mkdir(exist_ok=True)
    assert not config.exists(), "há um arquivo efêmero anterior que precisa ser inspecionado"
    video = tmp_path / "recorte.mp4"
    second_video = tmp_path / "biblioteca-b.mp4"
    if shutil.which("ffmpeg"):
        _fixture_clip(video, "blue", "330")
        _fixture_clip(second_video, "red", "440")
    cover_a = _png(tmp_path / "biblioteca-a.png", 90, 140, (20, 110, 200)).as_uri()
    cover_b = _png(tmp_path / "biblioteca-b.png", 90, 140, (200, 60, 40)).as_uri()
    monkeypatch.setattr(
        "steamzero.adapters.desktop_ui._launcher_journey_catalog",
        lambda: [
            {
                "id": "rom-001",
                "title": "Synthetic Platformer",
                "platformId": "nes",
                "genres": ["Platformer", "Arcade"],
                "publisher": "Example Publisher",
                "releaseDate": "1992-06-01",
            },
            {
                "id": "rom-002",
                "title": "Synthetic Puzzle",
                "platformId": "nes",
                "genres": ["Puzzle"],
            },
            {"id": "steam-001", "title": "Synthetic Steam Game", "source": "steam"},
        ],
    )
    monkeypatch.setattr(
        "steamzero.adapters.desktop_ui.launcher_media_metadata",
        lambda **_kwargs: {
            "rom-001": {"coverUrl": cover_a, "videoUrl": video.as_uri() if video.is_file() else ""},
            "rom-002": {
                "coverUrl": cover_b,
                "videoUrl": second_video.as_uri() if second_video.is_file() else "",
            },
        },
    )
    recovery_folder = tmp_path / "recover"
    recovery_folder.mkdir()
    recovery_source = _png(recovery_folder / "original.png", 96, 54, (24, 138, 102))
    recovery_wrong = _png(recovery_folder / "outro.png", 96, 54, (102, 138, 24))
    recovery_id = "org.test.scene-media-recovery"

    def recovery_request(route: str, **payload: object) -> dict:
        return _request(base, token, f"/studio/scene/{route}", method="POST", payload=payload)

    recovery_session = recovery_request("create", projectId=recovery_id, name="Recuperação")[
        "sessionId"
    ]
    original = recovery_request(
        "import-media", sessionId=recovery_session, path=str(recovery_source), origin="library"
    )["mediaId"]
    for x in (0.25, 0.65):
        recovery_request(
            "transact",
            sessionId=recovery_session,
            operation="drop",
            payload={"mediaId": original, "x": x, "y": 0.35},
        )
    saved = recovery_request("save", sessionId=recovery_session)["snapshot"]
    master_root = Path(saved["masterRoot"])
    saved_path = master_root.parent / f"{recovery_id}.scene.json"
    saved_bytes = saved_path.read_bytes()
    (master_root / original).unlink()
    library = recovery_request(
        "transact", sessionId=recovery_session, operation="preview-library", payload={}
    )["library"]
    assert [row["gameId"] for row in library["items"]] == ["rom-001", "rom-002", "steam-001"]
    assert [row.get("coverUrl") for row in library["items"]] == [cover_a, cover_b, None]

    config.write_text(
        json.dumps(
            {
                "apiUrl": base,
                "apiToken": token,
                "photoA": str(_png(tmp_path / "capa-a.png", 160, 90, (30, 120, 200))),
                "photoB": str(_png(tmp_path / "capa-b.png", 80, 80, (220, 180, 40))),
                "audio": str(_wav(tmp_path / "trilha.wav")),
                "font": str(
                    root / "tests/fixtures/fonts/liberation-sans-2.1.5/LiberationSans-Bold.ttf"
                ),
                "video": str(video) if video.is_file() else "",
                "libraryVideoA": video.as_uri() if video.is_file() else "",
                "libraryVideoB": second_video.as_uri() if second_video.is_file() else "",
                "libraryCoverA": cover_a,
                "libraryCoverB": cover_b,
                "recoveryProject": recovery_id,
                "recoverySource": str(recovery_source),
                "recoveryWrong": str(recovery_wrong),
                "recoveryMaster": original,
                "evidenceDir": str(evidence_dir),
            }
        ),
        encoding="utf-8",
    )
    # The CI image has no system fonts. Missing glyphs change implicit widths
    # and put inspector controls beyond the clipped edge of the viewport.
    env = CanonicalEnvironment().to_env()
    env["QML_XHR_ALLOW_FILE_READ"] = "1"
    try:
        completed = subprocess.run(
            [
                str(RUNNER),
                "-input",
                str(root / "tests" / "qml" / "check_studio_scene_authoring_e2e.qml"),
            ],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    finally:
        config.unlink(missing_ok=True)
    output = (completed.stdout or "") + (completed.stderr or "")
    diagnostics = [
        line for line in output.splitlines() if "OVERFLOW" in line or line.startswith("FAIL!")
    ]
    assert completed.returncode == 0, "\n".join(diagnostics) + "\n" + output[-7000:]
    assert "FAIL!" not in output, output[-7000:]
    render_errors = [
        line
        for line in output.splitlines()
        if "SceneEsdeView.qml:" in line and "TypeError:" in line
    ]
    assert not render_errors, "\n".join(render_errors)
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_04" in output, output[-7000:]
    assert "QML SceneTrack: Binding loop" not in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_03" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_06" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_07" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_08" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_09" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_10" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_11" in output, output[-7000:]
    if video.is_file():
        assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_12" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_13" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_14" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_15" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_16" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_17" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_18" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_19" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_20" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_21" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_22" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_23" in output, output[-7000:]
    assert "PASS   : qmltestrunner::StudioSceneAuthoring::test_05" in output, output[-7000:]
    assert saved_path.read_bytes() == saved_bytes
    assert (master_root / original).read_bytes() == recovery_source.read_bytes()


def _gradient_png(path: Path, width: int, height: int) -> Path:
    rows = []
    for y in range(height):
        row = bytearray(b"\x00")
        for x in range(width):
            row += bytes((x * 255 // max(1, width - 1), 60, y * 255 // max(1, height - 1)))
        rows.append(bytes(row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"".join(rows)))
        + chunk(b"IEND", b"")
    )
    return path


@pytest.mark.visual
def test_saved_revision_renders_the_same_in_studio_and_shared_renderer(tmp_path: Path) -> None:
    from PIL import Image, ImageDraw

    from steamzero.adapters.scene_studio import SceneStudioService, resolve_journey_authored_scene

    assert RUNNER is not None, "qmltestrunner Qt 6 é obrigatório para esta prova"
    root_scenes = tmp_path / "scenes"
    service = SceneStudioService(root_scenes)
    sid = service.create("org.test.parity", "Paridade")["sessionId"]
    wide = _gradient_png(tmp_path / "wide.png", 320, 120)
    tall = _gradient_png(tmp_path / "tall.png", 90, 200)
    first = service.import_media(sid, wide, origin="folder")["mediaId"]
    second = service.import_media(sid, tall, origin="library")["mediaId"]
    a = service.transact(sid, "drop", {"mediaId": first, "x": 0.3, "y": 0.4})["selection"][0]
    service.transact(sid, "set-geometry", {"layerId": a, "x": 0.05, "y": 0.1, "w": 0.4, "h": 0.5})
    service.transact(
        sid,
        "set-recipe",
        {
            "layerId": a,
            "recipe": {
                "focalX": 0.9,
                "fit": "cover",
                "crop": {"left": 0.1, "bottom": 0.2},
                "mask": {"shape": "rounded", "radius": 0.2},
            },
        },
    )
    b = service.transact(sid, "drop", {"mediaId": second, "x": 0.7, "y": 0.5})["selection"][0]
    service.transact(sid, "set-geometry", {"layerId": b, "x": 0.55, "y": 0.1, "w": 0.4, "h": 0.4})
    service.transact(
        sid,
        "set-recipe",
        {
            "layerId": b,
            "recipe": {
                "fit": "contain",
                "preset": "mono",
                "effects": [{"type": "contrast", "amount": 0.35}],
            },
        },
    )
    t = service.transact(sid, "add-text", {"text": "Meridiano", "x": 0.05, "y": 0.7})["selection"]
    service.transact(
        sid,
        "set-text",
        {"layerId": t[0], "style": {"fontSize": 0.1, "color": "#f2b84b", "align": "center"}},
    )
    service.transact(sid, "set-geometry", {"layerId": t[0], "w": 0.6, "h": 0.2})
    # Single-master wheel (22.5) reusing the two masters: same renderer path.
    wheel = service.transact(sid, "add-wheel", {"mediaIds": [first, second]})["selection"][0]
    service.transact(
        sid, "set-geometry", {"layerId": wheel, "x": 0.3, "y": 0.52, "w": 0.4, "h": 0.16}
    )
    service.transact(sid, "select", {"layerId": None})
    saved = service.save(sid)["snapshot"]
    published = resolve_journey_authored_scene("org.test.parity", "scene-1", root=root_scenes)
    assert published["state"] == "resolved" and published["fidelity"]["losses"] == []
    motion = SceneStudioService(tmp_path / "motion")
    motion_sid = motion.create("org.test.logo", "Logo em movimento")["sessionId"]
    graphic = Image.new("RGB", (256, 128), "blue")
    ImageDraw.Draw(graphic).rectangle((0, 0, 127, 127), fill="red")
    logo = tmp_path / "logo.png"
    graphic.save(logo)
    logo_master = motion.import_media(motion_sid, logo, origin="folder")["mediaId"]
    logo_layer = motion.transact(
        motion_sid, "drop", {"mediaId": logo_master, "x": 0.5, "y": 0.5, "width": 0.8}
    )["selection"][0]
    frame = {"offsetX": 0, "offsetY": 0, "opacity": 1, "scale": 1, "easing": "linear"}
    motion.transact(
        motion_sid,
        "set-timeline",
        {
            "layerId": logo_layer,
            "event": "enter",
            "frames": [
                {**frame, "timeMs": time, "blur": blur}
                for time, blur in ((0, 64), (1000, 64), (2000, 0))
            ],
        },
    )
    motion.save(motion_sid)
    animation = resolve_journey_authored_scene("org.test.logo", "scene-1", root=tmp_path / "motion")
    assert animation["state"] == "resolved"
    project_root = Path(__file__).resolve().parents[2]
    config = project_root / "build" / "studio-scene-parity.json"
    assert not config.exists(), "há um arquivo efêmero anterior que precisa ser inspecionado"
    capture_dir = project_root / "build" / "agent-runs" / "studio-parity"
    capture_dir.mkdir(parents=True, exist_ok=True)
    config.write_text(
        json.dumps(
            {
                "snapshot": saved,
                "compiled": published["scene"],
                "motionView": animation["scene"]["views"][0],
                "captureDir": str(capture_dir),
            }
        ),
        encoding="utf-8",
    )
    env = CanonicalEnvironment().to_env()
    env["QT_QUICK_BACKEND"] = env.get("STEAMZERO_PARITY_BACKEND", "software")
    env["QML_XHR_ALLOW_FILE_READ"] = "1"
    try:
        completed = subprocess.run(
            [
                str(RUNNER),
                "-input",
                str(project_root / "tests" / "qml" / "check_studio_scene_renderer_parity.qml"),
            ],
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
    assert "PASS   : qmltestrunner::StudioRendererParity::test_same_revision_same_pixels" in output
    assert (
        "PASS   : qmltestrunner::StudioRendererParity::test_timed_blur_changes_rendered_pixels"
        in output
    )
    metric = next(
        (line.split("qml: ", 1)[-1] for line in output.splitlines() if "PARITY" in line), ""
    )
    # Parity alone passes when both consumers fail alike: pin the mask itself.
    # Layer "a" (x 0.05, y 0.1) has a rounded mask; its corner shows the stage
    # background when the mask is drawn (RHI) and the photo when it is not.
    rendered = Image.open(capture_dir / "launcher-renderer.png").convert("RGB")
    corner = rendered.getpixel((int(0.05 * rendered.size[0]) + 2, int(0.1 * rendered.size[1]) + 2))
    if "backend=3" in metric:
        assert max(corner) < 60, corner
    else:
        assert max(corner) > 100, corner
    (capture_dir / "parity.json").write_text(
        json.dumps({"metric": metric, "revision": published["revision"]}), encoding="utf-8"
    )
