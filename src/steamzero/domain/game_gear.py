# SPDX-License-Identifier: GPL-3.0-or-later
"""Game Gear display profiles for Genesis Plus GX."""

from collections.abc import Mapping
from enum import StrEnum


class GameGearScreen(StrEnum):
    INHERIT = "inherit"
    CLEAN = "clean"
    LCD = "lcd"
    EXTENDED = "extended"

    def core_options(self) -> tuple[str, ...]:
        if self is self.INHERIT:
            return ()
        lcd = "enabled" if self is self.LCD else "disabled"
        extended = "enabled" if self is self.EXTENDED else "disabled"
        return (
            f'genesis_plus_gx_lcd_filter = "{lcd}"',
            f'genesis_plus_gx_gg_extra = "{extended}"',
        )


def is_game_gear(game: Mapping[str, object]) -> bool:
    return (game.get("platformId") or game.get("platform")) == "game-gear"


def game_gear_screen_choices() -> list[dict[str, str]]:
    return [
        {"id": screen.value, "label": label}
        for screen, label in (
            (GameGearScreen.INHERIT, "Usar configuração do RetroArch"),
            (GameGearScreen.CLEAN, "Tela portátil · imagem limpa"),
            (GameGearScreen.LCD, "Tela portátil · persistência LCD"),
            (GameGearScreen.EXTENDED, "Área expandida · experimental"),
        )
    ]
