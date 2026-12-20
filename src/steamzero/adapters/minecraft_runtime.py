# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Discover Minecraft launchers that are already installed on this host."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from steamzero.adapters.flatpak import FlatpakState
from steamzero.core.errors import SteamZeroError

NATIVE_LAUNCHERS = {
    "minecraft-java": ("prismlauncher", "minecraft-launcher"),
    "minecraft-bedrock": ("mcpelauncher-ui-qt",),
}


@dataclass(frozen=True)
class ExternalMinecraftRuntime:
    origin: str
    argv: tuple[str, ...]
    version: str | None = None
    can_install_for_profiles: bool = False


def find_external_runtime(
    adapter_id: str,
    ref: str,
    *,
    user_deployment: bool,
    user_commit: str | None,
    which: Callable[[str], str | None],
    system_status: Callable[[str], FlatpakState] | None,
) -> ExternalMinecraftRuntime | None:
    """Resolve a launcher by known entry point, without running it or reading its data."""
    flatpak = which("flatpak")
    if flatpak and user_deployment:
        return ExternalMinecraftRuntime(
            "flatpak-user", (flatpak, "run", "--user", ref), user_commit
        )

    native = next(
        (path for program in NATIVE_LAUNCHERS[adapter_id] if (path := which(program))), None
    )
    system_absent = False

    if flatpak and system_status is not None:
        try:
            deployed = system_status(ref)
        except (OSError, SteamZeroError):
            if native is None:
                raise
        else:
            if deployed.installed:
                return ExternalMinecraftRuntime(
                    "flatpak-system", (flatpak, "run", "--system", ref), deployed.commit
                )
            system_absent = True
    return (
        ExternalMinecraftRuntime("native", (native,), can_install_for_profiles=system_absent)
        if native
        else None
    )
