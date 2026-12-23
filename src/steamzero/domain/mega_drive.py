# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-port cartridges controls for the Genesis Plus GX Libretro core."""

from collections.abc import Mapping
from enum import StrEnum

MEGA_DRIVE_PORT_KEYS = ("megaDrivePort1", "megaDrivePort2")


class MegaDriveController(StrEnum):
    INHERIT = "inherit"
    AUTO = "auto"
    PAD_3 = "pad-3"
    PAD_6 = "pad-6"
    # RETRO_DEVICE_SUBCLASS(JOYPAD, 3) e subclass 4. O núcleo marca as duas
    # portas como o mesmo adaptador e os quatro jogadores com o mesmo pad.
    WAYPLAY_3 = "wayplay-3"
    WAYPLAY_6 = "wayplay-6"
    TEAMPLAYER_3 = "teamplayer-3"
    TEAMPLAYER_6 = "teamplayer-6"

    def cli_arguments(self, port: int) -> tuple[str, ...]:
        device = {
            self.AUTO: 1,
            self.PAD_3: 257,
            self.PAD_6: 513,
            self.WAYPLAY_3: 1025,
            self.WAYPLAY_6: 1281,
            self.TEAMPLAYER_3: 1537,
            self.TEAMPLAYER_6: 1793,
        }.get(self)
        return () if device is None else (f"--device={port}:{device}",)


_FOUR_WAY = frozenset({MegaDriveController.WAYPLAY_3, MegaDriveController.WAYPLAY_6})
FOUR_WAY_PORT_CONFLICT = (
    "O 4-Way Play ocupa as duas portas. A outra porta precisa herdar "
    "a configuração ou repetir o mesmo adaptador."
)


def is_mega_drive(game: Mapping[str, object]) -> bool:
    return (game.get("platformId") or game.get("platform")) == "mega-drive"


def mega_drive_controller_choices() -> list[dict[str, str]]:
    return [
        {"id": device.value, "label": label}
        for device, label in (
            (MegaDriveController.INHERIT, "Usar configuração do RetroArch"),
            (MegaDriveController.AUTO, "Automático pelo cartucho"),
            (MegaDriveController.PAD_3, "Controle de 3 botões"),
            (MegaDriveController.PAD_6, "Controle de 6 botões"),
            (MegaDriveController.WAYPLAY_3, "4-Way Play · 3 botões"),
            (MegaDriveController.WAYPLAY_6, "4-Way Play · 6 botões"),
            (MegaDriveController.TEAMPLAYER_3, "Team Player · 3 botões"),
            (MegaDriveController.TEAMPLAYER_6, "Team Player · 6 botões"),
        )
    ]


def mega_drive_device_arguments(
    port1: MegaDriveController, port2: MegaDriveController
) -> tuple[str, ...]:
    """Build RetroArch device flags for one cartridge.

    A 4-Way Play selection is one adapter. The core rewrites both console
    ports and all four players from the last matching device, so the launch
    repeats that same id and refuses a second, different device.
    """

    ports = (port1, port2)
    selected = {device for device in ports if device in _FOUR_WAY}
    if not selected:
        return tuple(
            argument
            for index, device in enumerate(ports, start=1)
            for argument in device.cli_arguments(index)
        )
    if len(selected) > 1 or any(
        device not in _FOUR_WAY and device is not MegaDriveController.INHERIT for device in ports
    ):
        raise ValueError(FOUR_WAY_PORT_CONFLICT)
    adapter = next(iter(selected))
    return adapter.cli_arguments(1) + adapter.cli_arguments(2)
