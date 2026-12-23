# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Criação do processo de jogo para o AURA Launcher.

Vive num adapter porque é aqui que o projeto permite `subprocess`. O domínio
decide o que lançar e o que salvar; este módulo só sabe criar o processo de um
jeito que sobreviva ao launcher.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from types import FrameType
from typing import IO

#: A forma que ``signal.signal`` devolve: handler chamável ou uma das
#: constantes ``SIG_DFL``/``SIG_IGN``.
_Handler = Callable[[int, FrameType | None], object] | int | None

#: Quanto a cena tem para sair sozinha depois do SIGTERM, antes do SIGKILL.
TERMINATION_GRACE_SECONDS = 5.0


def spawn_detached(argv: tuple[str, ...]) -> int:
    """Cria o processo em sessão própria e devolve o PID.

    `start_new_session` tira o jogo do grupo de processos do launcher. Sem isso,
    um sinal dirigido ao grupo — Ctrl+C no terminal, ou o systemd encerrando o
    escopo do launcher — levaria o jogo junto, e o item 5 da Definition of Done
    exige o contrário.

    O argv chega validado por ``LaunchPlan``: sequência já separada, sem
    metacaractere de shell e sem travessia de diretório.
    """
    process = subprocess.Popen(  # noqa: S603 - argv validado em LaunchPlan
        argv,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return process.pid


def spawn_supervised(
    argv: tuple[str, ...],
    *,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    stdin: int = subprocess.DEVNULL,
    stdout: IO[bytes] | int | None = None,
    pass_fds: tuple[int, ...] = (),
) -> subprocess.Popen[bytes]:
    """Cria um processo filho que o supervisor consegue encerrar por inteiro.

    Ao contrário de :func:`spawn_detached`, aqui `start_new_session` NÃO serve
    para desacoplar: serve para dar ao filho um grupo próprio, para que o
    encerramento leve junto qualquer neto (o `qml6` costuma ser um wrapper) sem
    que o sinal volte para o launcher.
    """
    return subprocess.Popen(  # noqa: S603 - argv fixo, montado por quem chama
        list(argv),
        start_new_session=True,
        stdin=stdin,
        stdout=stdout,
        stderr=subprocess.STDOUT if stdout is not None else None,
        cwd=cwd,
        pass_fds=pass_fds,
        env=dict(env) if env is not None else None,
    )


def _desktop_section_opener(section: str) -> Callable[[], None]:
    """Mantém no máximo uma janela da seção solicitada por launcher."""
    current: subprocess.Popen[bytes] | None = None

    def open_settings() -> None:
        nonlocal current
        if current is None or current.poll() is not None:
            current = spawn_supervised(
                (sys.executable, "-m", "steamzero.cli.main", "desktop", "ui", "--section", section)
            )

    return open_settings


def transmission_settings_opener() -> Callable[[], None]:
    """Abre a Central na seção de transmissão."""
    return _desktop_section_opener("cast")


class LibraryAddOpener:
    """Acompanha as janelas da Central abertas pelo Launcher."""

    def __init__(self, section: str = "library-add") -> None:
        if section not in {"library-add", "emulators"}:
            raise ValueError("seção da Central desconhecida")
        self._section = section
        self._windows: list[subprocess.Popen[bytes]] = []
        self._lock = threading.Lock()

    def is_open(self) -> bool:
        with self._lock:
            self._windows[:] = [window for window in self._windows if window.poll() is None]
            return bool(self._windows)

    def __call__(self) -> None:
        with self._lock:
            self._windows[:] = [window for window in self._windows if window.poll() is None]
            self._windows.append(
                spawn_supervised(
                    (
                        sys.executable,
                        "-m",
                        "steamzero.cli.main",
                        "desktop",
                        "ui",
                        "--section",
                        self._section,
                    )
                )
            )


def _signal_group(process: subprocess.Popen[bytes], sig: int) -> None:
    """Sinaliza o grupo do filho, caindo para o PID quando o grupo sumiu."""
    try:
        os.killpg(os.getpgid(process.pid), sig)
    except (ProcessLookupError, PermissionError, OSError):
        with contextlib.suppress(ProcessLookupError, OSError):
            process.send_signal(sig)


def terminate_child(
    process: subprocess.Popen[bytes], *, grace_seconds: float = TERMINATION_GRACE_SECONDS
) -> None:
    """Encerra o filho e o grupo dele; SIGKILL se o prazo passar.

    Idempotente: chamar com o processo já morto não faz nada. É o que permite
    usar isto tanto no handler de sinal quanto no ``finally``.
    """
    if process.poll() is not None:
        return
    _signal_group(process, signal.SIGTERM)
    try:
        process.wait(timeout=grace_seconds)
        return
    except subprocess.TimeoutExpired:
        pass
    _signal_group(process, signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=grace_seconds)


@contextmanager
def supervised_child(
    argv: tuple[str, ...], *, env: Mapping[str, str] | None = None
) -> Iterator[subprocess.Popen[bytes]]:
    """Garante que o filho não sobreviva a este processo.

    Cobre os três jeitos de o launcher acabar: retorno normal, exceção e sinal
    (SIGTERM do systemd, SIGINT do terminal). Sem isso, matar o wrapper deixava
    o `qml6` órfão com uma janela Wayland de título e classe idênticos aos da
    sessão viva, mas já sem a ponte HTTP — uma janela que parece a UI e não é.
    Dois diagnósticos errados nasceram dessa confusão (item `aura-launcher`).

    SIGKILL no launcher continua fora de alcance: nenhum processo pode reagir a
    ele. Nesse caso o filho é adotado pelo init e some ao fechar a janela.
    """
    process = spawn_supervised(argv, env=env)

    def _handle(signum: int, _frame: object) -> None:
        terminate_child(process)

    installed: list[tuple[signal.Signals, _Handler]] = []
    for signum in (signal.SIGTERM, signal.SIGINT):
        # Só a thread principal instala handler; num worker o `finally`
        # continua sendo a rede de proteção.
        with contextlib.suppress(ValueError, OSError):
            installed.append((signum, signal.signal(signum, _handle)))
    try:
        yield process
    finally:
        terminate_child(process)
        for restored, previous in installed:
            with contextlib.suppress(ValueError, OSError, TypeError):
                signal.signal(restored, previous)


def query_product(
    executable: str,
    subcommand: str,
    game_id: str,
    *,
    timeout: float,
    session_id: str | None = None,
) -> Mapping[str, object] | None:
    """Roda ``steamzero emulation <subcommand> --game-id`` e devolve o ``data``.

    ``None`` quando a consulta em si falha (timeout, saída ilegível): quem
    chama decide, sem confundir defeito da consulta com resposta do produto.
    """
    import json

    argv = [executable, "emulation", subcommand, "--game-id", game_id, "--json"]
    if session_id is not None:
        from steamzero.core import ids

        if subcommand != "recover" or not ids.is_ulid(session_id):
            return None
        argv = [
            executable,
            "session",
            "recover",
            "--game-id",
            game_id,
            "--session-id",
            session_id,
            "--json",
        ]
    try:
        done = subprocess.run(  # noqa: S603 - argv fixo; game_id é um único argumento
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        data = json.loads(done.stdout.strip().splitlines()[-1])["data"]
    except (OSError, ValueError, IndexError, KeyError, subprocess.SubprocessError):
        return None
    return data if isinstance(data, dict) else None


def restore_native_save_backup(
    executable: str, game_id: str, save_key: str, backup_id: str
) -> Mapping[str, object]:
    """Request one confirmed native save restore and require a matching receipt."""
    argv = [
        executable,
        "emulation",
        "restore-native-save",
        "--game-id",
        game_id,
        "--save-key",
        save_key,
        "--backup-id",
        backup_id,
        "--confirm",
        "--json",
    ]
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=120, check=False)  # noqa: S603
        envelope = json.loads(result.stdout.strip().splitlines()[-1])
        data = envelope.get("data") if isinstance(envelope, dict) else None
        if (
            result.returncode != 0
            or not isinstance(data, dict)
            or (data.get("gameId"), data.get("saveKey"), data.get("backupId"))
            != (game_id, save_key, backup_id)
        ):
            raise ValueError("a restauração não foi confirmada")
        return data
    except (OSError, subprocess.SubprocessError, IndexError, ValueError) as exc:
        raise ValueError("Confira os saves do jogo antes de repetir a restauração.") from exc


def recover_checkpoint_backup(
    executable: str, game_id: str, checkpoint_id: str, revision: str
) -> Mapping[str, object]:
    """Request one confirmed backup copy and require a matching product receipt."""
    argv = [
        executable,
        "emulation",
        "recover-checkpoint",
        "--game-id",
        game_id,
        "--checkpoint-id",
        checkpoint_id,
        "--backup-revision",
        revision,
        "--confirm",
        "--json",
    ]
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=180, check=False)  # noqa: S603
        envelope = json.loads(result.stdout.strip().splitlines()[-1])
        data = envelope.get("data") if isinstance(envelope, dict) else None
        if (
            result.returncode != 0
            or not isinstance(data, dict)
            or data.get("gameId") != game_id
            or type(data.get("slot")) is not int
            or not 0 <= data["slot"] <= 31
        ):
            raise ValueError("a recuperação não foi confirmada")
        return data
    except (OSError, subprocess.SubprocessError, IndexError, ValueError) as exc:
        raise ValueError("Confira a galeria antes de repetir a recuperação.") from exc
