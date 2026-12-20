# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only discovery of known emulators in the user's emulation library."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

# AppImage entry points with a currently supported external launch contract.
_APPIMAGES = {"duckstation": "DuckStation-x64.AppImage"}

_NATIVE_NAMES = {
    "dolphin": "dolphin-emu",
    "duckstation": "duckstation-qt",
    "ppsspp": "PPSSPPSDL",
    "retroarch": "retroarch",
    "pcsx2": "pcsx2-qt",
    "rpcs3": "rpcs3",
}


@dataclass(frozen=True)
class ExternalEmulator:
    state: str
    origin: str
    detail: str
    payload: Path | None = None


def portable_emulator(adapter_id: str, *, home: Path | None = None) -> ExternalEmulator | None:
    if not adapter_id or any(
        not (char.isascii() and (char.isalnum() or char == "-")) for char in adapter_id
    ):
        return None
    home = home or Path.home()
    library = home / "emulation/emulator/linux"
    directory = library / adapter_id
    if adapter_id == "eden" and (library / "eden-nx2").is_dir():
        if directory.is_dir():
            return ExternalEmulator(
                "external-ambiguous", "library", "Duas pastas do Eden foram encontradas."
            )
        directory = library / "eden-nx2"
    try:
        if not directory.is_dir():
            return _native_emulator(adapter_id, home)
        if directory.resolve(strict=True) != directory.absolute():
            return ExternalEmulator(
                "external-unverified", "library", "Pasta externa aponta para outro local."
            )
        # Look only at direct entries. Extracted AppImages, caches, and
        # binaries buried inside the vendor's tree are never executable guesses.
        with os.scandir(directory) as entries:
            candidates: list[Path] = []
            for count, entry in enumerate(entries, start=1):
                if count > 256:
                    return ExternalEmulator(
                        "external-ambiguous",
                        "library",
                        "Pasta externa tem entradas demais para seleção automática.",
                    )
                if entry.name.lower().endswith(".appimage"):
                    candidates.append(Path(entry.path))
    except OSError:
        return ExternalEmulator(
            "external-unverified", "library", "Pasta do emulador externo indisponível."
        )
    if not candidates:
        return _native_emulator(adapter_id, home)
    if len(candidates) > 1:
        return ExternalEmulator(
            "external-ambiguous", "library", "Mais de um AppImage encontrado na pasta do emulador."
        )
    candidate = candidates[0]
    if candidate.name != _APPIMAGES.get(adapter_id):
        return ExternalEmulator(
            "external-found",
            "library",
            "AppImage identificado. O lançamento e o perfil precisam de integração.",
        )
    try:
        if candidate.resolve(strict=True) != candidate.absolute():
            raise ValueError("referência simbólica")
        fd = os.open(candidate, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            mode = info.st_mode
            if not stat.S_ISREG(mode) or not os.access(candidate, os.X_OK):
                raise ValueError("sem permissão de execução")
            if info.st_uid not in {os.getuid(), 0} or mode & 0o022:
                raise ValueError("propriedade ou permissões incompatíveis")
            header = stream.read(12)
        if not header.startswith(b"\x7fELF") or header[8:11] not in (b"AI\x01", b"AI\x02"):
            raise ValueError("assinatura AppImage inválida")
    except (OSError, ValueError) as exc:
        return ExternalEmulator(
            "external-unverified", "library", f"AppImage externo indisponível: {exc}"
        )
    return ExternalEmulator(
        "external-ready", "library", "AppImage encontrado na biblioteca de emulação.", candidate
    )


def _native_emulator(adapter_id: str, home: Path) -> ExternalEmulator | None:
    executable = _NATIVE_NAMES.get(adapter_id)
    if executable and any(
        (root / executable).is_file() and os.access(root / executable, os.X_OK)
        for root in (Path("/usr/bin"), Path("/usr/local/bin"), home / ".local/bin")
    ):
        return ExternalEmulator(
            "external-found",
            "native",
            "Executável nativo encontrado. O perfil precisa de integração.",
        )
    return None
