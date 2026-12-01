# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import json
from http.client import HTTPConnection
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from steamzero.adapters.controller_board import ControllerBoard, detect_controllers
from steamzero.adapters.input_devices import (
    RETROARCH_REF,
    ManagedRetroArchConfig,
    retroarch_launch_arguments,
)
from steamzero.adapters.launcher_ui import LauncherBridge
from steamzero.domain import scene_authoring as sa


def _pad(root: Path, node: str, name: str, phys: str) -> None:
    device = root / node / "device"
    (device / "id").mkdir(parents=True)
    (device / "name").write_text(name)
    (device / "phys").write_text(phys)
    (device / "id" / "vendor").write_text("28de")
    (device / "id" / "product").write_text("1205")


def test_hotplug_lists_identical_devices_and_removes_motion_only_interface(tmp_path: Path) -> None:
    _pad(tmp_path, "js0", "Steam Deck", "usb-a/input2")
    _pad(tmp_path, "js1", "Steam Deck Motion Sensors", "usb-a/input2")
    _pad(tmp_path, "js8", "Steam Deck", "usb-b/input2")
    devices = detect_controllers(tmp_path)
    assert len(devices) == 2
    assert devices[0]["id"] != devices[1]["id"]
    assert all("usb-" not in str(row) for row in devices)


def test_stale_order_refused_and_assignment_swaps_and_survives_restart(tmp_path: Path) -> None:
    connected: list[dict[str, Any]] = [
        {"id": "a" * 24, "name": "Interno", "vendor": 1, "product": 2},
        {"id": "b" * 24, "name": "Externo", "vendor": 1, "product": 3},
    ]
    state = tmp_path / "controllers" / "players.json"
    board = ControllerBoard(state, devices=lambda: connected)
    before = board.view()
    assert board.retroarch_reservations() == {}
    request = {"revision": before["revision"], "id": "b" * 24, "player": 1}
    status, after = board.assign(request)
    assert status == 200
    assert [row["player"] for row in after["devices"]] == [2, 1]
    assert board.assign(request)[0] == 409
    reopened = ControllerBoard(state, devices=lambda: connected)
    assert reopened.view() == after
    assert reopened.retroarch_reservations() == {1: "0001:0003", 2: "0001:0002"}
    connected.append({"id": "c" * 24, "name": "Outro", "vendor": 1, "product": 3})
    assert reopened.retroarch_reservations() == {2: "0001:0002"}
    internal = connected.pop(0)
    assert reopened.retroarch_reservations() == {}
    revision = reopened.view()["revision"]
    assert reopened.assign({"revision": revision, "id": "b" * 24, "player": 4})[0] == 200
    connected.append(internal)
    assert {row["id"]: row["player"] for row in reopened.view()["devices"]} == {
        "a" * 24: 2,
        "b" * 24: 4,
        "c" * 24: 1,
    }


def test_named_artwork_uses_exact_asset_and_atlas_region(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    config = tmp_path / "Config/controller-artwork.json"
    config.parent.mkdir()
    relative = "Assets/shared/images/controllers/artwork/pads.png"
    image = tmp_path / relative
    image.parent.mkdir(parents=True)
    image.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(8) + b"\0\0\0\x40" * 2)
    config.write_text(
        json.dumps(
            {
                "models": {
                    "default": {
                        "label": "Genérico",
                        "image": {
                            "path": relative,
                            "grid": [2, 2],
                            "cell": [1, 0],
                            "region": [0, 4, 30, 20],
                        },
                    }
                }
            }
        )
    )
    board = ControllerBoard(
        state,
        artwork_root=tmp_path,
        devices=lambda: [{"id": "a" * 24, "name": "Pad", "vendor": 0, "product": 0}],
    )
    row = board.view()["devices"][0]
    assert row["iconUrl"] == image.as_uri()
    assert row["clip"] == [0, 36, 30, 16]


def test_retroarch_append_config_is_scoped_and_preserves_foreign_files(
    tmp_path: Path, monkeypatch: Any
) -> None:
    board = ControllerBoard(
        tmp_path / "ports",
        devices=lambda: [{"id": "a" * 24, "name": "Pad", "vendor": 3, "product": 4}],
    )
    board.assign({"id": "a" * 24, "player": 1, "revision": board.view()["revision"]})
    monkeypatch.setattr(ControllerBoard, "host", lambda: board)
    managed = ManagedRetroArchConfig(tmp_path / "retroarch")
    monkeypatch.setattr("steamzero.adapters.input_devices.managed_config", lambda: managed)
    assert retroarch_launch_arguments("org.example.other") == ()
    target = managed.root / "controller-order.cfg"
    assert retroarch_launch_arguments(RETROARCH_REF, managed) == ("--appendconfig", str(target))
    assert 'input_player1_reserved_device = "0003:0004"' in target.read_text()
    assert 'config_save_on_exit = "false"' in target.read_text()
    target.write_text("de terceiro")
    assert retroarch_launch_arguments(RETROARCH_REF) == ()
    assert target.read_text() == "de terceiro"


def test_studio_compiles_controller_binding_to_scene_context() -> None:
    session = sa.SceneAuthoringSession()
    layer = session.add_text("Aguardando", 0.15, 0.2)
    session.set_content(layer, {"field": "controllerP1Name"})
    compiled = sa.compile_scene(session.document, "scene-1", str)
    element = compiled["scene"]["views"][0]["elements"][0]
    assert element["binding"]["source"] == "controllers"
    assert element["fallbackText"] == "Aguardando"


def test_launcher_controller_route_requires_token_and_saves_slots(tmp_path: Path) -> None:
    state = tmp_path / "portas.json"
    board = ControllerBoard(
        state,
        devices=lambda: [{"id": "a" * 24, "name": "Controle", "vendor": 3, "product": 4}],
    )
    bridge = LauncherBridge(
        sections=[],
        context_path=tmp_path / "context.json",
        on_launch=lambda *_: None,
        controllers=board,
    )
    with bridge.serving() as url:
        client = HTTPConnection("127.0.0.1", urlsplit(url).port, timeout=2)
        client.request("GET", "/controllers")
        denied = client.getresponse()
        assert denied.status == 403
        denied.read()
        headers = {"X-SteamZero-Token": bridge.token, "Content-Type": "application/json"}
        client.request("GET", "/controllers", headers=headers)
        current = json.load(client.getresponse())
        body = {"revision": current["revision"], "id": "a" * 24, "player": 2}
        client.request("POST", "/controllers", body=json.dumps(body), headers=headers)
        assert json.load(client.getresponse())["devices"][0]["player"] == 2
        client.close()
        assert json.loads(state.read_text())[1] == "a" * 24
