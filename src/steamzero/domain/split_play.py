# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Split-screen play for games whose multiplayer needs one device per player.

Handheld link cables, local wireless, ad hoc networking and online clients
never shared one screen. Here each player gets a window of their own, a
controller of their own and a tile of the screen. Each entry says how the
copies are joined, how many players the mechanism allows and what is still
missing; a game may allow fewer players, and the lower limit wins. Two copies
of a game side by side are not a link: a mechanism is "linked" only when the
emulator or client exchanges data between them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Mechanism = Literal["link-cable", "local-wireless", "ad-hoc", "online", "none"]
Availability = Literal["available", "needs-component", "needs-account", "unsupported"]
MAX_PLAYERS = 4
INVITE_SECONDS = 10.0


@dataclass(frozen=True)
class SplitProfile:
    """How one system plays split screen, and what it still needs."""

    system: str
    label: str
    mechanism: Mechanism
    max_players: int
    availability: Availability
    runtime: str
    requirement: str

    def public(self, game_players: int | None = None) -> dict[str, object]:
        limit = self.limit(game_players)
        return {
            "system": self.system,
            "label": self.label,
            "mechanism": self.mechanism,
            "maxPlayers": limit,
            "availability": self.availability if limit > 1 else "unsupported",
            "runtime": self.runtime,
            "requirement": self.requirement if limit > 1 else "Este jogo é de um jogador.",
        }

    def limit(self, game_players: int | None = None) -> int:
        """The mechanism's limit, lowered by the game's own player count when known."""
        if game_players is None:
            return self.max_players
        return max(1, min(self.max_players, game_players))


PROFILES: dict[str, SplitProfile] = {
    profile.system: profile
    for profile in (
        SplitProfile(
            "gb",
            "Game Boy",
            "link-cable",
            2,
            "needs-component",
            "RetroArch · TGB Dual",
            "Instale o núcleo TGB Dual: ele liga dois Game Boys numa só janela dividida.",
        ),
        SplitProfile(
            "gbc",
            "Game Boy Color",
            "link-cable",
            2,
            "needs-component",
            "RetroArch · TGB Dual",
            "Instale o núcleo TGB Dual: ele liga dois Game Boys numa só janela dividida.",
        ),
        SplitProfile(
            "gba",
            "Game Boy Advance",
            "link-cable",
            4,
            "needs-component",
            "mGBA",
            "Instale o mGBA: ele liga até quatro Game Boy Advance, cada um na sua janela.",
        ),
        SplitProfile(
            "nds",
            "Nintendo DS",
            "local-wireless",
            4,
            "needs-component",
            "melonDS",
            "O melonDS instalado liga instâncias pela rede local; a abertura automática "
            "das instâncias ainda não foi validada.",
        ),
        SplitProfile(
            "psp",
            "PlayStation Portable",
            "ad-hoc",
            4,
            "needs-component",
            "PPSSPP",
            "O PPSSPP instalado liga instâncias pelo modo ad hoc local; a abertura "
            "automática das instâncias ainda não foi validada.",
        ),
        SplitProfile(
            "ngp",
            "Neo Geo Pocket",
            "link-cable",
            2,
            "unsupported",
            "",
            "Nenhum emulador disponível liga dois Neo Geo Pocket.",
        ),
        SplitProfile(
            "ngpc",
            "Neo Geo Pocket Color",
            "link-cable",
            2,
            "unsupported",
            "",
            "Nenhum emulador disponível liga dois Neo Geo Pocket.",
        ),
        SplitProfile(
            "vita",
            "PlayStation Vita",
            "ad-hoc",
            4,
            "unsupported",
            "",
            "O Vita3K não oferece multijogador local entre instâncias.",
        ),
        SplitProfile(
            "pocketstation",
            "PocketStation",
            "link-cable",
            2,
            "unsupported",
            "",
            "Nenhum emulador disponível liga PocketStations.",
        ),
        SplitProfile(
            "minecraft",
            "Minecraft",
            "online",
            4,
            "available",
            "Minecraft Java ou Bedrock",
            "Cada jogador usa o próprio perfil de Minecraft.",
        ),
        SplitProfile(
            "roblox",
            "Roblox",
            "online",
            4,
            "needs-account",
            "Sober",
            "Cada jogador precisa entrar com a própria conta Roblox no Sober.",
        ),
    )
}


def profile_for(system: str | None) -> SplitProfile | None:
    return PROFILES.get(system or "")


def slot_bounds(count: int, slot: int, width: int, height: int) -> tuple[int, int, int, int]:
    """Tile ``slot`` of ``count`` windows, as the KWin layout script does.

    Two players split the screen in halves, three use a full-height column and
    two quarters, four use quarters. A portrait screen swaps rows and columns.
    """
    if not 1 <= count <= MAX_PLAYERS or not 0 <= slot < count or width < 2 or height < 2:
        raise ValueError("layout inválido")
    if count == 1:
        return (0, 0, width, height)
    grids = {
        2: ((0, 0, 1, 2), (1, 0, 1, 2)),
        3: ((0, 0, 1, 2), (1, 0, 1, 1), (1, 1, 1, 1)),
        4: ((0, 0, 1, 1), (1, 0, 1, 1), (0, 1, 1, 1), (1, 1, 1, 1)),
    }
    column, row, columns, rows = grids[count][slot]
    if height > width:
        column, row, columns, rows = row, column, rows, columns
    left, top = width * column // 2, height * row // 2
    return (left, top, width * (column + columns) // 2 - left, height * (row + rows) // 2 - top)


@dataclass
class _Invite:
    device: str
    deadline: float


class JoinFlow:
    """Who is playing, and the invitation shown to a controller that wants in.

    The first Start from a free controller shows the invitation; a second Start
    within ``INVITE_SECONDS`` asks to join. A controller that disconnects leaves
    its seat; the remaining players keep theirs.
    """

    def __init__(self, host_device: str | None, limit: int) -> None:
        self.limit = max(1, min(MAX_PLAYERS, limit))
        self.players: list[str | None] = [host_device]
        self._invite: _Invite | None = None
        self._joining: str | None = None

    @property
    def count(self) -> int:
        return len(self.players)

    def notice(self, now: float) -> dict[str, object] | None:
        if self._joining is not None:
            return {
                "kind": "joining",
                "player": self.count + 1,
                "text": f"Preparando a tela para o Jogador {self.count + 1}…",
            }
        if self._invite is not None and now < self._invite.deadline:
            return {
                "kind": "invite",
                "player": self.count + 1,
                "text": f"Jogador {self.count + 1} detectado. Pressione Start para entrar.",
            }
        return None

    def connected(self, device: str, now: float) -> None:
        """A controller plugged in during the game is invited right away."""
        if device not in self.players and self._joining is None and self.count < self.limit:
            self._invite = _Invite(device, now + INVITE_SECONDS)

    def start_pressed(self, device: str, now: float) -> str | None:
        """Return the device that asked to join, or None while only invited."""
        if device in self.players or self._joining is not None:
            return None
        if self.count >= self.limit:
            return None
        if (
            self._invite is not None
            and self._invite.device == device
            and now < self._invite.deadline
        ):
            self._invite = None
            self._joining = device
            return device
        self._invite = _Invite(device, now + INVITE_SECONDS)
        return None

    def full_notice(self) -> dict[str, object]:
        return {
            "kind": "full",
            "player": self.count + 1,
            "text": f"Este jogo permite até {self.limit} jogadores.",
        }

    def joined(self, device: str) -> int:
        if self._joining != device:
            raise ValueError("entrada não solicitada")
        self._joining = None
        self.players.append(device)
        return self.count

    def join_failed(self, device: str) -> None:
        if self._joining == device:
            self._joining = None

    def disconnected(self, device: str) -> int | None:
        """Free the seat of a controller that left; the host seat is kept."""
        if self._invite is not None and self._invite.device == device:
            self._invite = None
        if self._joining == device:
            self._joining = None
        if device in self.players[1:]:
            seat = self.players.index(device)
            del self.players[seat]
            return seat + 1
        return None
