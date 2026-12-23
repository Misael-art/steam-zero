# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in: two real PPSSPP windows, one virtual controller each, tiled by KWin.

Run with SZ_PPSSPP_PROBE=1 on a KDE Wayland session with the PPSSPP Flatpak.
No game is opened, so PPSSPP shows its menu. The windows close at the end.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from tests.integration.test_gamepad_navigation_live import _create_probe_pad, _node_named

from steamzero.adapters import gamepad_navigation as nav
from steamzero.adapters import psp_split
from steamzero.adapters.launcher_process import spawn_supervised
from steamzero.adapters.minecraft_input import MinecraftInputs
from steamzero.adapters.minecraft_tiling import KWinTiling
from steamzero.adapters.split_play import SplitCoordinator


@pytest.mark.skipif(
    os.getenv("SZ_PPSSPP_PROBE") != "1" or not os.getenv("SZ_HOST_DISPLAY"),
    reason="Requires PPSSPP, KDE Wayland and the host display from ppsspp.sh",
)
def test_two_isolated_ppsspp_windows_take_their_own_addresses_and_tiles(tmp_path: Path) -> None:
    import fcntl

    count = int(os.getenv("SZ_PPSSPP_PLAYERS", "2"))
    pads = [_create_probe_pad(f"steamzero-probe/{n}") for n in range(1, count + 1)]
    session = None
    try:
        _node_named("Probe Navigation Gamepad")
        time.sleep(1.0)  # let udev tag both pads as joysticks
        inputs = MinecraftInputs()
        ids = [row["id"] for row in inputs.view()["gamepads"] if row["name"].startswith("Probe")]
        assert len(ids) == count, ids
        memstick = tmp_path / "user-memstick"
        output = tmp_path / "ppsspp-output.log"
        # The suite isolates HOME and XDG; the windows need the real session.
        host = json.loads(os.environ["SZ_HOST_DISPLAY"])
        display = {
            key: host[key]
            for key in (
                "WAYLAND_DISPLAY",
                "XDG_RUNTIME_DIR",
                "DBUS_SESSION_BUS_ADDRESS",
                "XDG_CURRENT_DESKTOP",
                "XDG_SESSION_TYPE",
            )
        }
        client_env = {
            **os.environ,
            **display,
            "HOME": host["HOME"],
            "XDG_DATA_HOME": host["XDG_DATA_HOME"],
        }
        tiling = KWinTiling(
            enabled=True, display_environment=display, window_pattern=psp_split.WINDOW_PATTERN
        )
        session = psp_split.PspGroupSession(
            None,
            root=tmp_path / "seats",
            memstick=memstick,
            isolate=inputs.isolated_gamepad,
            tiling=tiling,
            spawn=lambda argv, **options: spawn_supervised(
                argv,
                env={**client_env, "SDL_LOGGING": "*=info"},
                stdout=output.open("ab"),
            ),
        )
        shown: list[object] = []
        coordinator = SplitCoordinator(show=shown.append, run=lambda task: task())
        session.start(ids[0])
        coordinator.attach(session)
        time.sleep(4)
        for device in ids[1:]:
            coordinator.event(device, "connected")
            coordinator.event(device, "start")
            time.sleep(2)
        assert session.players() == ids
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            session.sync()
            logs = [tmp_path / "seats" / f"seat{n}" / "ppsspp.log" for n in range(1, count + 1)]
            if all(log.exists() for log in logs) and tiling.state == "requested":
                break
            time.sleep(1)
        time.sleep(3)
        session.sync()
        time.sleep(2)
        # Real geometry as KWin applied it.
        import subprocess as _sp

        found = _sp.run(
            ["kdotool", "search", "--class", "ppsspp"],
            capture_output=True,
            text=True,
            env=client_env,
        ).stdout.split()
        geometries = []
        for window in found:
            out = _sp.run(
                ["kdotool", "getwindowgeometry", window],
                capture_output=True,
                text=True,
                env=client_env,
            ).stdout
            geometries.append(" ".join(out.split()))
        print("geometries:", geometries)
        positions = {item.split("Position: ")[1].split(" ")[0] for item in geometries}
        assert len(geometries) == count and len(positions) == count
        log = output.read_text(errors="replace")
        print(
            "\n".join(
                line for line in log.splitlines() if "instance" in line.lower() or "rror" in line
            )[:3000]
        )
        seat2 = log
        seat1 = (tmp_path / "seats/seat1/ppsspp.log").read_text(errors="replace")
        print("tiling:", tiling.state)
        print("seat2 secondary:", "Secondary instance 2" in seat2)
        print("seat1 secondary:", "Secondary instance" in seat1)
        print("notices:", [item and item["text"] for item in shown])
        assert "Secondary instance 2" in seat2
        assert "Secondary instance" not in seat1
        assert tiling.state == "requested"
        assert (tmp_path / "seats/seat1/ppsspp/PSP/SAVEDATA").is_symlink()
        user_ini = memstick / "PSP/SYSTEM/ppsspp.ini"
        assert not user_ini.exists(), "o ini do usuário não pode ser criado nem alterado"
        session.close()
        time.sleep(1)
        leftovers = (
            [
                entry.name
                for entry in Path("/proc").iterdir()
                if entry.name.isdigit()
                and str(tmp_path).encode() in (entry / "cmdline").read_bytes()
            ]
            if True
            else []
        )
        print("leftovers:", leftovers)
        assert leftovers == [], "nenhum processo do grupo pode sobrar"
        session = None
    finally:
        if session is not None:
            session.close()
        for pad in pads:
            fcntl.ioctl(pad, nav.UI_DEV_DESTROY)
            os.close(pad)
