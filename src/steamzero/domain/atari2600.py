# SPDX-License-Identifier: GPL-3.0-or-later
"""Atari 2600 presentation profiles for the Stella Libretro core."""

from collections.abc import Mapping
from enum import StrEnum


class StellaPresentation(StrEnum):
    INHERIT = "inherit"
    COMPOSITE = "composite"
    NTSC = "ntsc"
    PAL = "pal"
    CLEAN = "clean"

    def core_options(self) -> tuple[str, ...]:
        if self is self.INHERIT:
            return ()
        standard = self.value if self in (self.NTSC, self.PAL) else "auto"
        signal = "OFF" if self is self.CLEAN else "composite"
        return (f'stella_console = "{standard}"', f'stella_filter = "{signal}"')


class StellaController(StrEnum):
    INHERIT = "inherit"
    AUTO = "auto"
    JOYSTICK = "joystick"
    PADDLES = "paddles"
    KEYPAD = "keypad"

    def cli_arguments(self, port: int) -> tuple[str, ...]:
        # Stella publishes subclasses of RETRO_DEVICE_JOYPAD in libretro.cxx.
        device = {self.AUTO: 1, self.JOYSTICK: 257, self.PADDLES: 1281, self.KEYPAD: 1793}.get(self)
        return () if device is None else (f"--device={port}:{device}",)


STELLA_PORT_KEYS = ("stellaPort1", "stellaPort2")


def is_atari2600(game: Mapping[str, object]) -> bool:
    return (game.get("platformId") or game.get("platform")) == "atari-classics" and (
        game.get("systemId") == "atari2600"
    )


def presentation_choices() -> list[dict[str, str]]:
    return [
        {"id": preset.value, "label": label}
        for preset, label in (
            (StellaPresentation.INHERIT, "Usar configuração do RetroArch"),
            (StellaPresentation.COMPOSITE, "Vídeo composto · região automática"),
            (StellaPresentation.NTSC, "Vídeo composto · NTSC"),
            (StellaPresentation.PAL, "Vídeo composto · PAL"),
            (StellaPresentation.CLEAN, "Imagem limpa · região automática"),
        )
    ]


def controller_choices() -> list[dict[str, str]]:
    return [
        {"id": device.value, "label": label}
        for device, label in (
            (StellaController.INHERIT, "Usar configuração do RetroArch"),
            (StellaController.AUTO, "Automático pelo cartucho"),
            (StellaController.JOYSTICK, "Joystick"),
            (StellaController.PADDLES, "Paddles"),
            (StellaController.KEYPAD, "Teclado numérico"),
        )
    ]
