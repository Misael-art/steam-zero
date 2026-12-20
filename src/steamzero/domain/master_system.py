# SPDX-License-Identifier: GPL-3.0-or-later
"""Master System input devices supported by Genesis Plus GX."""

from collections.abc import Mapping
from enum import StrEnum

MASTER_SYSTEM_PORT_KEYS = ("masterSystemPort1", "masterSystemPort2")


class MasterSystemController(StrEnum):
    INHERIT = "inherit"
    PAD = "pad-2"
    LIGHT_PHASER = "light-phaser"
    PADDLE = "paddle"
    SPORTS_PAD = "sports-pad"

    def cli_arguments(self, port: int) -> tuple[str, ...]:
        device = {
            self.PAD: 769,
            self.LIGHT_PHASER: 260,
            self.PADDLE: 261,
            self.SPORTS_PAD: 517,
        }.get(self)
        return () if device is None else (f"--device={port}:{device}",)


def is_master_system(game: Mapping[str, object]) -> bool:
    return (game.get("platformId") or game.get("platform")) == "master-system"


def master_system_controller_choices() -> list[dict[str, str]]:
    return [
        {"id": device.value, "label": label}
        for device, label in (
            (MasterSystemController.INHERIT, "Usar configuração do RetroArch"),
            (MasterSystemController.PAD, "Controle de 2 botões"),
            (MasterSystemController.LIGHT_PHASER, "Light Phaser"),
            (MasterSystemController.PADDLE, "Paddle"),
            (MasterSystemController.SPORTS_PAD, "Sports Pad"),
        )
    ]
