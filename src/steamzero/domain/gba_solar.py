# SPDX-License-Identifier: GPL-3.0-or-later
"""mGBA solar sensor choices for Game Boy Advance cartridges."""

from collections.abc import Mapping
from dataclasses import dataclass

_LEVEL_IDS = tuple(str(value) for value in range(11))


@dataclass(frozen=True)
class GbaSolarSetting:
    id: str = "inherit"

    def __post_init__(self) -> None:
        if self.id != "inherit" and self.id not in _LEVEL_IDS:
            raise ValueError("nível do sensor solar fora de 0 a 10")

    def core_options(self) -> tuple[str, ...]:
        return () if self.id == "inherit" else (f'mgba_solar_sensor_level = "{self.id}"',)


def is_gba(game: Mapping[str, object]) -> bool:
    return (game.get("platformId") or game.get("platform")) == "nintendo-handheld" and (
        game.get("systemId") == "gba"
    )


def solar_choices() -> list[dict[str, str]]:
    return [
        {"id": "inherit", "label": "Usar configuração do RetroArch"},
        *({"id": level, "label": f"Nível {level} de 10"} for level in _LEVEL_IDS),
    ]
