# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Keep the local Minecraft session owner independent of the Launcher UI."""

from __future__ import annotations

import fcntl
import os
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any

from steamzero.adapters.launcher_process import spawn_detached
from steamzero.adapters.minecraft_local import MinecraftLocal
from steamzero.adapters.minecraft_tiling import DISPLAY_VARIABLES
from steamzero.adapters.session_control import SessionChannel, request_session_channel
from steamzero.core import fs
from steamzero.core.errors import ERROR_CATALOG, SteamZeroError
from steamzero.service.socket_path import safe_socket_path

LOCAL_ACTIONS = frozenset(
    {
        "local-start",
        "local-join",
        "local-reconnect",
        "local-leave",
        "local-cancel-join",
        "local-solo",
        "local-resize",
        "local-stop",
        "local-focus",
        "local-recover-display",
        "local-menu",
        "local-menu-input",
        "local-controls",
        "local-cancel-controls",
    }
)
_ACTIVE_STATES = frozenset({"starting", "running", "stopping"})
_PREPARATION_ACTIONS = frozenset(
    {"prepare-runtime", "runtime-preparation", "active-runtime-preparation", "retry-runtime"}
)
_IDLE_SECONDS = 60
_REQUEST_LIMIT = 8192  # Includes the local ZIP URL and display context.
_RESPONSE_LIMIT = 8192  # Four players, including live controls and frame timing.


def _endpoint() -> Path:
    return safe_socket_path("minecraft.sock")


class RemoteMinecraftSession:
    def view(self) -> dict[str, Any]:
        try:
            return self._call({"action": "view"})
        except (FileNotFoundError, ConnectionRefusedError):
            return MinecraftLocal().view()
        except (OSError, ValueError) as exc:
            raise SteamZeroError(
                "E-SESSION-RESUME-DEGRADED", detail="O processo do mundo local não respondeu."
            ) from exc

    def request(self, payload: dict[str, Any]) -> dict[str, Any]:
        action = payload.get("action")
        if not isinstance(action, str) or action not in LOCAL_ACTIONS:
            raise SteamZeroError("E-API-SCHEMA", detail="Ação de mundo local desconhecida.")
        try:
            if action in {"local-start", "local-recover-display"}:
                payload = {
                    **payload,
                    "displayEnvironment": {
                        name: os.environ[name] for name in DISPLAY_VARIABLES if name in os.environ
                    },
                }
                self._ensure_owner()
            return self._call(payload, timeout=4)
        except (OSError, ValueError) as exc:
            raise SteamZeroError(
                "E-SESSION-RESUME-DEGRADED",
                detail=(
                    "O processo do mundo local não confirmou o pedido. "
                    "Confira o estado antes de tentar novamente."
                ),
            ) from exc

    def preparation(
        self, component_id: str, *, job_id: str | None = None, retry: bool = False
    ) -> dict[str, Any]:
        action = (
            "prepare-runtime"
            if job_id is None
            else ("retry-runtime" if retry else "runtime-preparation")
        )
        payload = {"action": action, "componentId": component_id}
        if job_id is not None:
            payload["jobId"] = job_id
        try:
            self._ensure_owner()
            return self._call(payload, timeout=4)
        except (OSError, ValueError) as exc:
            raise SteamZeroError(
                "E-SESSION-RESUME-DEGRADED",
                detail="O serviço de preparação do Minecraft não confirmou o pedido.",
            ) from exc

    def active_preparation(self, component_id: str) -> dict[str, Any] | None:
        try:
            return (
                self._call(
                    {"action": "active-runtime-preparation", "componentId": component_id},
                )
                or None
            )
        except (FileNotFoundError, ConnectionRefusedError, ValueError):
            return None
        except OSError as exc:
            raise SteamZeroError(
                "E-SESSION-RESUME-DEGRADED",
                detail="O serviço de preparação do Minecraft não respondeu.",
            ) from exc

    @staticmethod
    def _call(payload: dict[str, Any], *, timeout: float = 0.75) -> dict[str, Any]:
        path = _endpoint()
        reply = request_session_channel(
            path,
            payload,
            timeout=timeout,
            request_limit=_REQUEST_LIMIT,
            response_limit=_RESPONSE_LIMIT,
        )
        data: object = reply.get("data")
        if reply.get("accepted") is True and isinstance(data, dict):
            return data
        code, detail = reply.get("code"), reply.get("detail")
        if isinstance(code, str) and code in ERROR_CATALOG and isinstance(detail, str):
            raise SteamZeroError(code, detail=detail)
        raise ValueError("resposta inválida do mundo local")

    def _ensure_owner(self) -> None:
        try:
            self._call({"action": "view"})
            return
        except (FileNotFoundError, ConnectionRefusedError):
            spawn_detached((sys.executable, "-m", "steamzero.adapters.minecraft_session"))
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            try:
                self._call({"action": "view"})
                return
            except (FileNotFoundError, ConnectionRefusedError):
                time.sleep(0.05)
        raise TimeoutError("dono do mundo local indisponível")


def _serve() -> int:
    from steamzero.adapters.minecraft_journey import MinecraftJourney

    endpoint = _endpoint()
    folder = fs.ensure_private_child(endpoint.parent, "minecraft-session")
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        local = MinecraftLocal()
        journey = MinecraftJourney(local=local)
        stop = threading.Event()
        last_request = time.monotonic()

        def dispatch(payload: Any) -> dict[str, Any]:
            nonlocal last_request
            last_request = time.monotonic()
            if payload == {"action": "view"}:
                return {"accepted": True, "data": local.view()}
            action = payload.get("action") if isinstance(payload, dict) else None
            if isinstance(action, str) and action in LOCAL_ACTIONS | _PREPARATION_ACTIONS:
                try:
                    if action in _PREPARATION_ACTIONS:
                        return {"accepted": True, "data": journey.runtime_preparation(payload)}
                    environment = None
                    if (
                        action in {"local-start", "local-recover-display"}
                        and "displayEnvironment" in payload
                    ):
                        payload = payload.copy()
                        environment = payload.pop("displayEnvironment")
                        if (
                            not isinstance(environment, dict)
                            or not environment.keys() <= DISPLAY_VARIABLES
                            or any(
                                not isinstance(value, str) or "\0" in value
                                for value in environment.values()
                            )
                        ):
                            raise SteamZeroError("E-API-SCHEMA", detail="Sessão gráfica inválida.")
                    return {
                        "accepted": True,
                        "data": journey.request(
                            payload, private_session=True, display_environment=environment
                        ),
                    }
                except SteamZeroError as exc:
                    return {"accepted": False, "code": exc.code, "detail": exc.detail or str(exc)}
                except OSError:
                    return {
                        "accepted": False,
                        "code": "E-STORAGE-IO",
                        "detail": "Não foi possível abrir o cliente ou perfil do mundo local.",
                    }
            raise ValueError("ação de sessão desconhecida")

        def stop_owner(_signum: int, _frame: object) -> None:
            stop.set()

        signal.signal(signal.SIGTERM, stop_owner)
        signal.signal(signal.SIGINT, stop_owner)
        channel = SessionChannel(
            endpoint,
            dispatch,
            label="Minecraft local",
            request_limit=_REQUEST_LIMIT,
            response_limit=_RESPONSE_LIMIT,
        )
        channel.start()
        try:
            while not stop.wait(0.5):
                if (
                    time.monotonic() - last_request > _IDLE_SECONDS
                    and local.view()["state"] not in _ACTIVE_STATES
                    and not journey.has_runtime_preparation()
                ):
                    return 0
        finally:
            channel.close()
            local.close()
        return 0
    finally:
        os.close(fd)


if __name__ == "__main__":  # pragma: no cover - detached process entry point
    raise SystemExit(_serve())
