# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in: mGBA links GBA windows, KWin tiles them by player, and a join reopens with one more.

Run through gba-group.sh with SZ_GBA_ROM pointing to a legitimate game, such as
the MIT demo LinkCable_basic.gba, and SZ_MGBA_APPIMAGE to the mGBA installed by
the Central. Only mGBA windows are read from KWin.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

import pytest

from steamzero.adapters.gba_link import WINDOW_PATTERN, GbaGroupSession
from steamzero.adapters.launcher_process import spawn_supervised
from steamzero.adapters.minecraft_tiling import KWinTiling
from steamzero.adapters.native_saves import NativeSaveVault

_DISPLAY = (
    "WAYLAND_DISPLAY",
    "XDG_RUNTIME_DIR",
    "DBUS_SESSION_BUS_ADDRESS",
    "XDG_CURRENT_DESKTOP",
    "XDG_SESSION_TYPE",
)


def _mgba_windows(bus: str) -> list[dict[str, object]]:
    found = subprocess.run(
        [
            "qdbus6",
            "--bus",
            bus,
            "--literal",
            "org.kde.KWin",
            "/WindowsRunner",
            "org.kde.krunner1.Match",
            "mGBA",
        ],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    ).stdout
    rows = []
    for uuid in dict.fromkeys(re.findall(r'"0_(\{[0-9a-f-]{36}\})"', found)):
        info = subprocess.run(
            ["qdbus6", "--bus", bus, "org.kde.KWin", "/KWin", "org.kde.KWin.getWindowInfo", uuid],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        ).stdout
        fields = dict(line.split(": ", 1) for line in info.splitlines() if ": " in line)
        if "mgba" not in fields.get("resourceClass", "").lower():
            continue  # never read other applications' windows
        rows.append(
            {
                "caption": fields.get("caption", ""),
                "box": tuple(
                    round(float(fields.get(k, "0"))) for k in ("x", "y", "width", "height")
                ),
            }
        )
    return rows


def _seats(rows: list[dict[str, object]], count: int) -> dict[int, tuple[int, ...]]:
    seats = {}
    for row in rows:
        match = re.search(r"(?:Player|Jogador) (\d+) (?:of|de) (\d+)", str(row["caption"]))
        if match and int(match[2]) == count:
            seats[int(match[1])] = row["box"]  # type: ignore[assignment]
    return seats


def _overlap(a: tuple[int, ...], b: tuple[int, ...]) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def _tiled(seats: dict[int, tuple[int, ...]], count: int) -> bool:
    boxes = list(seats.values())
    return (
        len(boxes) == count
        and all(box[2] > 200 and box[3] > 100 for box in boxes)
        and not any(_overlap(a, b) for n, a in enumerate(boxes) for b in boxes[n + 1 :])
    )


def _wait_tiled(session: GbaGroupSession, bus: str, count: int) -> dict[int, tuple[int, ...]]:
    deadline = time.monotonic() + 40
    seats: dict[int, tuple[int, ...]] = {}
    while time.monotonic() < deadline:
        session.sync()
        seats = _seats(_mgba_windows(bus), count)
        if _tiled(seats, count):
            return seats
        time.sleep(0.5)
    return seats


@pytest.mark.skipif(
    not os.getenv("SZ_GBA_ROM")
    or not os.getenv("SZ_MGBA_APPIMAGE")
    or not os.getenv("SZ_HOST_DISPLAY"),
    reason="Requires mGBA from the Central, a legitimate GBA game and the host display",
)
def test_linked_gbas_are_tiled_by_player_and_each_join_reopens_with_one_more(
    tmp_path: Path,
) -> None:
    host = json.loads(os.environ["SZ_HOST_DISPLAY"])
    env = {**os.environ, **{k: host[k] for k in _DISPLAY}, "HOME": host["HOME"]}
    rom = tmp_path / "LinkCable_basic.gba"
    rom.write_bytes(Path(os.environ["SZ_GBA_ROM"]).read_bytes())
    solo = tmp_path / "saves" / "mGBA" / "LinkCable_basic.srm"
    solo.parent.mkdir(parents=True)
    solo.write_bytes(b"player-one-progress" * 100)
    tiling = KWinTiling(
        enabled=True,
        window_pattern=WINDOW_PATTERN,
        display_environment={k: host[k] for k in _DISPLAY},
    )
    session = GbaGroupSession(
        rom,
        Path(os.environ["SZ_MGBA_APPIMAGE"]),
        save_root=tmp_path / "saves",
        root=tmp_path / "groups",
        vault=NativeSaveVault(tmp_path / "vault"),
        tiling=tiling,
        spawn=spawn_supervised,
        environment=env,
    )
    bus = host["DBUS_SESSION_BUS_ADDRESS"]
    session.start(["pad1", "pad2"])
    try:
        pair = _wait_tiled(session, bus, 2)
        print("2 players:", sorted(pair.items()))
        assert sorted(pair) == [1, 2], "o mGBA não ligou duas janelas"
        assert _tiled(pair, 2), "as janelas não foram lado a lado"
        assert pair[1][0] < pair[2][0] and pair[1][2] == pair[2][2], "metades fora de ordem"
        assert (session.saves / "LinkCable_basic.sav").read_bytes() == solo.read_bytes()

        session.join("pad3")
        trio = _wait_tiled(session, bus, 3)
        print("3 players:", sorted(trio.items()))
        assert sorted(trio) == [1, 2, 3], "a entrada não reabriu com três janelas"
        assert _tiled(trio, 3), "as três janelas não foram arrumadas"

        session.join("pad4")
        quartet = _wait_tiled(session, bus, 4)
        print("4 players:", sorted(quartet.items()))
        assert sorted(quartet) == [1, 2, 3, 4] and _tiled(quartet, 4), (
            "quatro janelas fora da grade"
        )
    finally:
        session.close()
    leftover = subprocess.run(["pgrep", "-f", str(tmp_path)], capture_output=True, text=True).stdout
    assert not leftover.strip(), "processos do mGBA ficaram abertos"
    assert solo.read_bytes() == b"player-one-progress" * 100
