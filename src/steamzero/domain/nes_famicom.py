# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only catalogue of per-game Mesen video choices."""

import re
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from typing import Any

from steamzero.domain.media_registry import public_media_uri

MESEN_CARTRIDGE_EXTENSIONS = frozenset({".nes", ".unf", ".unif"})
MESEN_ARCHIVE_EXTENSIONS = frozenset({".zip", ".7z"})
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_MAX_FRAME_EDGE = 8192


class MesenPresentation(StrEnum):
    INHERIT = "inherit"
    COMPOSITE = "composite"
    RGB = "rgb"
    PAL = "pal"

    def core_options(self) -> tuple[str, ...]:
        if self is self.INHERIT:
            return ()
        region = "PAL" if self is self.PAL else "Auto"
        signal = {
            self.COMPOSITE: "Composite (Blargg)",
            self.RGB: "RGB (Blargg)",
            self.PAL: "Disabled",
        }[self]
        return (f'mesen_region = "{region}"', f'mesen_ntsc_filter = "{signal}"')


class MesenHdPack(StrEnum):
    INHERIT = "inherit"
    ORIGINAL = "original"
    ENHANCED = "enhanced"

    def core_options(self) -> tuple[str, ...]:
        if self is self.INHERIT:
            return ()
        mode = "enabled" if self is self.ENHANCED else "disabled"
        return (f'mesen_hdpacks = "{mode}"',)


_HD_PACK_FRAME_MODES = (MesenHdPack.ORIGINAL, MesenHdPack.ENHANCED)
_HD_PACK_FRAME_LABELS = {
    MesenHdPack.ORIGINAL: "Original",
    MesenHdPack.ENHANCED: "HD Pack",
}


def supports_mesen_presentation(game: Mapping[str, object]) -> bool:
    return (game.get("platformId") or game.get("platform")) == "nes-famicom" and (
        str(game.get("format") or "").casefold() != "fds"
        and not str(game.get("path") or "").casefold().endswith(".fds")
    )


def supports_mesen_hd_pack(game: Mapping[str, object]) -> bool:
    if not supports_mesen_presentation(game) or game.get("systemId") not in ("nes", "famicom"):
        return False
    extension = Path(str(game.get("path") or "")).suffix.casefold()
    return extension in MESEN_CARTRIDGE_EXTENSIONS or (
        extension in MESEN_ARCHIVE_EXTENSIONS and game.get("evidence") == "archive-native"
    )


def mesen_presentation_choices() -> list[dict[str, str]]:
    return [
        {"id": preset.value, "label": label}
        for preset, label in (
            (MesenPresentation.INHERIT, "Usar configuração do RetroArch"),
            (MesenPresentation.COMPOSITE, "Vídeo composto · região automática"),
            (MesenPresentation.RGB, "Sinal RGB · região automática"),
            (MesenPresentation.PAL, "PAL · sem filtro de sinal"),
        )
    ]


def _observed_hd_pack_frame(mode: MesenHdPack, record: object) -> dict[str, Any] | None:
    """Aceita um quadro já publicado. Não abre o arquivo nem prova a captura."""

    if not isinstance(record, Mapping) or record.get("source") != "observed-launch":
        return None
    width = record.get("width")
    height = record.get("height")
    digest = str(record.get("sha256") or "").casefold()
    image_url = public_media_uri(record.get("image"))
    if (
        type(width) is not int
        or type(height) is not int
        or not 1 <= width <= _MAX_FRAME_EDGE
        or not 1 <= height <= _MAX_FRAME_EDGE
        or _SHA256.fullmatch(digest) is None
        or image_url is None
    ):
        return None
    return {
        "id": mode.value,
        "label": _HD_PACK_FRAME_LABELS[mode],
        "width": width,
        "height": height,
        "sha256": digest,
        "imageUrl": image_url,
        "source": "observed-launch",
    }


def _compose_observed_frames(frames: object) -> list[dict[str, Any]] | None:
    if not isinstance(frames, Mapping):
        return None
    composed = [
        _observed_hd_pack_frame(mode, frames.get(mode.value)) for mode in _HD_PACK_FRAME_MODES
    ]
    if any(frame is None for frame in composed):
        return None
    ready = [frame for frame in composed if frame is not None]
    if ready[0]["sha256"] == ready[1]["sha256"] or ready[0]["imageUrl"] == ready[1]["imageUrl"]:
        return None
    return ready


def mesen_hd_pack_comparison(
    selected: MesenHdPack,
    frames: Mapping[str, Mapping[str, object]] | None = None,
) -> dict[str, Any]:
    """Descreve as opções da sessão sem recarregar o core em execução.

    Quadros só entram quando os dois modos já foram publicados por um
    lançamento observado. A função não lê pixels nem altera o jogo atual.
    """

    composed = _compose_observed_frames(frames)
    observed = composed is not None
    return {
        "applyMode": "next-launch",
        "liveReload": False,
        "frames": composed if observed else "unavailable",
        "selected": selected.value,
        "modes": [
            {"id": mode.value, "options": list(mode.core_options())}
            for mode in _HD_PACK_FRAME_MODES
        ],
        "reason": (
            "Quadros observados em lançamentos anteriores. O jogo em execução não é recarregado."
            if observed
            else (
                "O jogo em execução não é recarregado. Original e HD Pack mudam "
                "no próximo lançamento; a comparação de quadros reais ainda não "
                "foi capturada."
            )
        ),
    }


def mesen_hd_pack_model(
    mode: MesenHdPack,
    *,
    state: str,
    reason: str,
    frames: Mapping[str, Mapping[str, object]] | None = None,
) -> dict[str, Any]:
    choices = [
        {"id": MesenHdPack.INHERIT.value, "label": "Usar configuração do RetroArch"},
        {"id": MesenHdPack.ORIGINAL.value, "label": "Original"},
    ]
    if state == "ready" or mode is MesenHdPack.ENHANCED:
        choices.append({"id": MesenHdPack.ENHANCED.value, "label": "HD Pack"})
    return {
        "choices": choices,
        "selected": mode.value,
        "state": state,
        "reason": reason,
        "applyMode": "next-launch",
        "options": list(mode.core_options()),
        "comparison": mesen_hd_pack_comparison(mode, frames),
    }


def famicom_disk_control_model() -> dict[str, Any]:
    """Name the Mesen buttons that insert a disk and switch its side.

    Port 1 uses joypad L for the next disk and joypad R for the other side.
    Those inputs stay on the controller. This model does not emit a disc swap.
    """

    return {
        "discSwap": False,
        "controls": [
            {"id": "insert-next", "button": "L", "label": "Inserir o próximo disco"},
            {"id": "switch-side", "button": "R", "label": "Trocar o lado do disco"},
        ],
        "reason": (
            "O Mesen lê o botão L e o botão R do controle 1. "
            "O SteamZero não envia a troca de CD do RetroArch."
        ),
    }
