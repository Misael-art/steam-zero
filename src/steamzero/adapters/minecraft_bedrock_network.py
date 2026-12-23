# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Forward Bedrock NetherNet signaling and gameplay to the host loopback."""

from __future__ import annotations

import json
import socket
import time
from contextlib import ExitStack
from dataclasses import dataclass

from steamzero.adapters.minecraft_managed_pasta import resolve_pasta
from steamzero.core import net
from steamzero.core.errors import SteamZeroError

LOOPBACK = "127.0.0.1"
SERVER_PORT = 19132
_SERVER_UDP_PORT = 19140
_UDP_PORTS = 8
_MAX_STATUS = 16_384
DNS = "169.254.1.1"


@dataclass(frozen=True)
class BedrockLocalNetwork:
    pasta: str
    port: int
    udp_start: int

    @classmethod
    def create(
        cls, cancel: net.CancellationToken, *, preferred_port: int = 0
    ) -> BedrockLocalNetwork:
        pasta = resolve_pasta(cancel)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((LOOPBACK, preferred_port))
            except OSError:
                if not preferred_port:
                    raise
                probe.bind((LOOPBACK, 0))
            return cls(pasta, probe.getsockname()[1], _available_udp_range())

    def transport_properties(self) -> str:
        return (
            f"transport=nethernet\nserver-ip=0.0.0.0\nserver-port={SERVER_PORT}\n"
            f"server-udp-ports={LOOPBACK}:{self._udp_mapping()}\n"
        )

    def _udp_mapping(self) -> str:
        end = self.udp_start + _UDP_PORTS - 1
        inside_end = _SERVER_UDP_PORT + _UDP_PORTS - 1
        return f"{self.udp_start}-{end}:{_SERVER_UDP_PORT}-{inside_end}"

    def wrap(self, command: tuple[str, ...]) -> tuple[str, ...]:
        return (
            self.pasta,
            "--config-net",
            "--ipv4-only",
            "--no-map-gw",
            "--dns-forward",
            DNS,
            "--tcp-ports",
            f"{LOOPBACK}/{self.port}:{SERVER_PORT}",
            "--tcp-ns",
            "none",
            "--udp-ns",
            "none",
            "--udp-ports",
            f"{LOOPBACK}/{self._udp_mapping()}",
            "--",
            *command,
        )

    def wait_for_bedrock(
        self, deadline: float, cancel: net.CancellationToken, *, protocol: int
    ) -> None:
        """Confirm the standard, read-only NetherNet capability endpoint."""
        while (remaining := deadline - time.monotonic()) > 0:
            cancel.raise_if_cancelled()
            raw = net.get_loopback_json(
                self.port, "/v1/join", max_bytes=_MAX_STATUS, timeout_seconds=min(remaining, 0.25)
            )
            if raw:
                try:
                    status = json.loads(raw)
                    if isinstance(status, dict) and status.get("protocol") == protocol:
                        return
                except (ValueError, RecursionError):
                    pass
            time.sleep(min(remaining, 0.10))
        raise SteamZeroError(
            "E-TX-VERIFY-FAILED", detail="O NetherNet não confirmou o protocolo na porta local."
        )


def _available_udp_range() -> int:
    for _ in range(24):
        with ExitStack() as stack:
            first = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            first.bind((LOOPBACK, 0))
            base = int(first.getsockname()[1])
            if base + _UDP_PORTS - 1 > 65535:
                continue
            try:
                for port in range(base + 1, base + _UDP_PORTS):
                    probe = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                    probe.bind((LOOPBACK, port))
            except OSError:
                continue
            return base
    raise SteamZeroError("E-TX-LOCKED", detail="Faixa UDP local indisponível para Bedrock.")
