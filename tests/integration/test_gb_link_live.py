# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in: TGB Dual links two Game Boys in the real RetroArch and keeps both saves.

Run through gb-link.sh with SZ_GB_LINK_ROM pointing to a legitimate battery
game, such as the GPL homebrew ucity.gbc. The window is not fullscreen.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from steamzero.adapters.gb_link import GbLinkSession, tgbdual_core
from steamzero.adapters.launcher_process import spawn_supervised
from steamzero.adapters.native_saves import NativeSaveVault


@pytest.mark.skipif(
    not os.getenv("SZ_GB_LINK_ROM") or not os.getenv("SZ_HOST_DISPLAY"),
    reason="Requires RetroArch, TGB Dual, a battery game and the host display",
)
def test_two_linked_game_boys_load_player_one_save_and_keep_both(tmp_path: Path) -> None:
    host = json.loads(os.environ["SZ_HOST_DISPLAY"])
    env = {
        **os.environ,
        **{
            k: host[k]
            for k in (
                "WAYLAND_DISPLAY",
                "XDG_RUNTIME_DIR",
                "DBUS_SESSION_BUS_ADDRESS",
                "XDG_CURRENT_DESKTOP",
                "XDG_SESSION_TYPE",
            )
        },
        "HOME": host["HOME"],
        "XDG_DATA_HOME": host["XDG_DATA_HOME"],
    }
    output = tmp_path / "retroarch.log"
    rom = tmp_path / "ucity.gbc"
    rom.write_bytes(Path(os.environ["SZ_GB_LINK_ROM"]).read_bytes())
    save_root = tmp_path / "saves"
    solo = save_root / "mGBA" / "ucity.srm"
    solo.parent.mkdir(parents=True)
    seeded = bytes((index * 7 + 3) % 251 for index in range(131072))
    solo.write_bytes(seeded)
    session = GbLinkSession(
        rom,
        tgbdual_core(Path(host["HOME"])),
        save_root=save_root,
        root=tmp_path / "pair",
        vault=NativeSaveVault(tmp_path / "vault"),
        spawn=lambda argv, **_options: spawn_supervised(
            (*argv[:4], "--verbose", *argv[4:]), env=env, stdout=output.open("ab")
        ),
        extra_config=('video_fullscreen = "false"', 'audio_enable = "false"'),
    )
    session.start(["pad1", "pad2"])
    try:
        time.sleep(8)
        alive = session.alive
        log = output.read_text(errors="replace")
        print(
            "\n".join(
                line
                for line in log.splitlines()
                if any(
                    word in line
                    for word in (
                        "rror",
                        "Subsystem",
                        "subsystem",
                        "SRAM",
                        "Content",
                        "Core",
                        "Fatal",
                    )
                )
            )[:4000]
        )
        assert alive, "o RetroArch fechou antes do tempo"
    finally:
        session.close()
    pair = session.saves
    first, second = pair / "ucity.srm", pair / "ucity (Jogador 2).srm"
    print("pair saves:", sorted((path.name, path.stat().st_size) for path in pair.iterdir()))
    assert first.read_bytes() == seeded, "o Game Boy 1 não carregou o save do Jogador 1"
    assert second.is_file() and second.stat().st_size == 131072
    assert second.read_bytes() != seeded
    # The solo save was unchanged, so nothing had to be written back.
    assert solo.read_bytes() == seeded
    assert [
        row["reason"]
        for row in NativeSaveVault(tmp_path / "vault").backups(
            "game", next(iter(os.listdir(tmp_path / "vault" / "game")))
        )
    ] == ["before-link"]
