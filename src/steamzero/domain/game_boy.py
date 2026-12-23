# SPDX-License-Identifier: GPL-3.0-or-later
"""Model and border choices for Game Boy cartridges running in mGBA."""

from collections.abc import Mapping
from enum import StrEnum


class GameBoyDisplay(StrEnum):
    INHERIT = "inherit"
    ORIGINAL = "original"
    COLOR = "color"
    SGB = "sgb"
    SGB_BORDER = "sgb-border"

    def core_options(self) -> tuple[str, ...]:
        if self is self.INHERIT:
            return ()
        model = {
            self.ORIGINAL: "Game Boy",
            self.COLOR: "Game Boy Color",
            self.SGB: "Super Game Boy",
            self.SGB_BORDER: "Super Game Boy",
        }[self]
        border = "ON" if self is self.SGB_BORDER else "OFF"
        return (f'mgba_gb_model = "{model}"', f'mgba_sgb_borders = "{border}"')

    def supports(self, system: object) -> bool:
        if system == "gbc":
            return self in (self.INHERIT, self.COLOR)
        return system == "gb" and self is not self.COLOR


def is_game_boy(game: Mapping[str, object]) -> bool:
    return (game.get("platformId") or game.get("platform")) == "nintendo-handheld" and (
        game.get("systemId") in ("gb", "gbc")
    )


def game_boy_display_choices(system: object) -> list[dict[str, str]]:
    return [
        {"id": choice.value, "label": label}
        for choice, label in (
            (GameBoyDisplay.INHERIT, "Usar configuração do RetroArch"),
            (GameBoyDisplay.ORIGINAL, "Game Boy original"),
            (GameBoyDisplay.COLOR, "Game Boy Color"),
            (GameBoyDisplay.SGB, "Super Game Boy · tela do jogo"),
            (GameBoyDisplay.SGB_BORDER, "Super Game Boy · com borda"),
        )
        if choice.supports(system)
    ]
