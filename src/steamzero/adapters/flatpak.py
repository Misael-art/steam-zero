# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Executor Flatpak user-scoped, pinado e recuperável para o M10.

Nenhum comando usa shell. O plano congela o deployment anterior e o commit
alvo; apply revalida o contexto, registra intent durável antes do primeiro
efeito, verifica o commit e executa smoke. Falha antes do commit lógico restaura
o deployment anterior. Dados da aplicação nunca são apagados no rollback.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from jsonschema import ValidationError

from steamzero.adapters.registry import AdapterManifest, AdapterRegistry, AdapterSource
from steamzero.api import contracts
from steamzero.core import crypto, fs, ids, paths
from steamzero.core.errors import SteamZeroError
from steamzero.core.lock import ResourceLock
from steamzero.core.state import StateStore
from steamzero.jobs.manager import JobCancelled

_COMMIT_RE = re.compile(r"^[a-f0-9]{64}$")
_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,254}$")
# O primeiro `flatpak run --user` de um app-runtime cria a árvore .var/app
# (config, dbus-proxy) e pode levar ~23 s em VM recém-provisionada (medido
# 2026-08-10; o segundo run cai para ~10 s, o terceiro ~0,4 s). 90 s dá
# margem de ~3x sobre o pior caso frio sem deixar de detectar app que abre
# UI e pendura esperando entrada.
_SMOKE_TIMEOUT = 90.0
# `flatpak list`/`info` são locais, mas rodam logo após install/deploy
# (I/O pesado no guest; um list estourou 10 s no rollback do r38 em
# 2026-08-11). 60 s dá margem sem mascarar repo quebrado (erro real vira
# rc != 0, não timeout).
_STATUS_TIMEOUT = 60.0
_RESOLVE_TIMEOUT = 30.0
_TRANSFER_TIMEOUT = 1800.0
_TRANSFER_RETRY_DELAYS = (2.0, 8.0)
_TRANSIENT_FETCH_ERROR = re.compile(
    r"(?:While fetching https?://[^\s]+:\s+"
    r"(?:\[(?:5|6|7|18|28|52|55|56)\]|Server returned HTTP (?:502|503|504)\b)"
    r"|Unable to load summary from remote [\w.-]+:\s+"
    r"(?:Server returned status (?:502|503|504)\b|Could not resolve host\b|"
    r"Couldn't connect to server\b|Timeout was reached\b))"
)
_REMOTE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_PLAN_SCHEMA = "component-plan-v1.schema.json"
_DEFAULT_TTL_S = 3600
_UNSETTLED_OPERATIONS = frozenset({"applying", "rolling-back", "recovery-required"})
_MINECRAFT_OSTREE_ROLLBACK = {
    "minecraft-java": "org.prismlauncher.PrismLauncher",
    "minecraft-bedrock": "io.mrarm.mcpelauncher",
}


class _FlatpakDeploymentConflict(SteamZeroError):
    """A transfer must leave a newly observed deployment untouched."""


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str = ""


Runner = Callable[[Sequence[str], float], CommandResult]
StageProgress = Callable[[str, int, int], None]
CancelCheck = Callable[[], None]


@dataclass(frozen=True)
class _FlatpakOperationObserver:
    progress: StageProgress
    cancel_check: CancelCheck
    retry_downloads: bool = False


_FLATPAK_OPERATION_OBSERVER: ContextVar[_FlatpakOperationObserver | None] = ContextVar(
    "steamzero_flatpak_operation_observer", default=None
)


@contextmanager
def flatpak_operation_observer(
    *, progress: StageProgress, cancel_check: CancelCheck, retry_downloads: bool = False
) -> Iterator[None]:
    """Liga etapas e cancelamento do job à operação Flatpak desta thread."""
    token = _FLATPAK_OPERATION_OBSERVER.set(
        _FlatpakOperationObserver(progress, cancel_check, retry_downloads)
    )
    try:
        yield
    finally:
        _FLATPAK_OPERATION_OBSERVER.reset(token)


def report_flatpak_stage(stage: str, *, current: int, total: int) -> None:
    observer = _FLATPAK_OPERATION_OBSERVER.get()
    if observer is None:
        return
    observer.cancel_check()
    observer.progress(stage, current, total)


def _transfer_interrupted(result: CommandResult) -> bool:
    final_error = result.stderr[-8192:].strip().rsplit("\n", 1)[-1]
    return result.returncode == 1 and _TRANSIENT_FETCH_ERROR.search(final_error) is not None


def _stop_flatpak_process(process: subprocess.Popen[str]) -> tuple[str, str]:
    process.terminate()
    try:
        return process.communicate(timeout=2.0)
    except subprocess.TimeoutExpired:
        process.kill()
        return process.communicate()


def run_flatpak_command(argv: Sequence[str], timeout: float) -> CommandResult:
    """Executa Flatpak pinado, fora do mount namespace endurecido do daemon.

    Flatpak cria um sandbox Bubblewrap que monta uma ``procfs`` própria. A unit
    do core deliberadamente protege subárvores de ``/proc``; o kernel então
    recusa a procfs aninhada. Quando chamado pelo daemon, ``systemd-run`` pede
    ao user manager um serviço transitório limpo, mantendo o daemon endurecido
    e sem aceitar comando ou propriedade arbitrários.
    """
    if not argv or argv[0] != "flatpak":
        return CommandResult(127, "", "comando Flatpak inválido")
    return _run_flatpak_tool(argv, timeout)


def _run_flatpak_tool(argv: Sequence[str], timeout: float) -> CommandResult:
    executable = shutil.which(argv[0])
    if executable is None:
        return CommandResult(127, "", f"{argv[0]} não encontrado")
    observer = _FLATPAK_OPERATION_OBSERVER.get()
    if observer is not None:
        observer.cancel_check()
    command: list[str] = [executable, *argv[1:]]
    if argv[0] == "flatpak" and os.environ.get("STEAMZERO_CLASS") == "daemon":
        # Fora do mount namespace endurecido do daemon: o sandbox Bubblewrap do
        # Flatpak monta uma procfs própria que o kernel recusa sob a unit
        # protegida. O serviço transitório do user manager executa limpo.
        systemd_run = shutil.which("systemd-run")
        if systemd_run is None:
            return CommandResult(127, "", "systemd-run não encontrado para Flatpak do daemon")
        command = [
            systemd_run,
            "--user",
            "--wait",
            "--pipe",
            "--collect",
            "--quiet",
            "--service-type=exec",
            "--",
            *command,
        ]
    try:
        process = subprocess.Popen(  # noqa: S603
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except OSError as exc:
        return CommandResult(127, "", str(exc))
    deadline = time.monotonic() + timeout
    while True:
        if observer is not None:
            try:
                observer.cancel_check()
            except Exception:
                _stop_flatpak_process(process)
                raise
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            stdout, stderr = _stop_flatpak_process(process)
            return CommandResult(124, stdout or "", stderr or "timeout")
        try:
            stdout, stderr = process.communicate(timeout=min(0.25, remaining))
        except subprocess.TimeoutExpired:
            continue
        return CommandResult(process.returncode, stdout, stderr)


@dataclass(frozen=True)
class FlatpakState:
    installed: bool
    ref: str
    origin: str | None = None
    commit: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "installed": self.installed,
            "ref": self.ref,
            "origin": self.origin,
            "commit": self.commit,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FlatpakState:
        installed = data.get("installed")
        ref = data.get("ref")
        origin = data.get("origin")
        commit = data.get("commit")
        if type(installed) is not bool:
            raise ValueError("installed deve ser booleano")
        if not isinstance(ref, str) or not _REF_RE.fullmatch(ref):
            raise ValueError("ref Flatpak inválido")
        if installed:
            if not isinstance(origin, str) or not _REMOTE_RE.fullmatch(origin):
                raise ValueError("origin Flatpak inválido")
            if not isinstance(commit, str) or not _COMMIT_RE.fullmatch(commit):
                raise ValueError("commit Flatpak inválido")
        elif origin is not None or commit is not None:
            raise ValueError("deployment ausente não pode declarar origin/commit")
        return cls(installed=installed, ref=ref, origin=origin, commit=commit)


class FlatpakPort(Protocol):
    def status(self, ref: str) -> FlatpakState: ...

    def resolve(self, remote: str, ref: str, commit: str) -> str: ...

    def install(self, remote: str, ref: str) -> None: ...

    def deploy(self, ref: str, commit: str) -> None: ...

    def uninstall(self, ref: str) -> None: ...

    def smoke(
        self,
        ref: str,
        arguments: Sequence[str],
        environment: Sequence[tuple[str, str]] = (),
        exit_codes: Sequence[int] = (0,),
        match: str | None = None,
        mode: str = "application",
    ) -> None: ...


class FlatpakCLI:
    """Porta real para a instalação Flatpak do usuário atual."""

    def __init__(
        self,
        *,
        runner: Runner = run_flatpak_command,
        snapshot: bool = False,
        rollback_runner: Runner | None = None,
    ) -> None:
        self._runner = runner
        self._list_snapshot: dict[str, str] | None = {} if snapshot else None
        self._rollback_runner = (
            _run_flatpak_tool
            if rollback_runner is None and runner is run_flatpak_command
            else rollback_runner
        )

    def status(self, ref: str) -> FlatpakState:
        return self._status_at(ref, "--user")

    def system_status(self, ref: str) -> FlatpakState:
        return self._status_at(ref, "--system")

    def _status_at(self, ref: str, installation: str) -> FlatpakState:
        _require_ref(ref)
        snapshot = self._list_snapshot
        stdout = snapshot.get(installation) if snapshot is not None else None
        if stdout is None:
            result = self._runner(
                ("flatpak", "list", installation, "--app", "--columns=application,origin"),
                _STATUS_TIMEOUT,
            )
            _require_command(result, "listar instalações Flatpak")
            stdout = result.stdout
            if snapshot is not None:
                snapshot[installation] = stdout
        for line in stdout.splitlines():
            columns = line.split("\t")
            if len(columns) >= 2 and columns[0].strip() == ref:
                origin = columns[1].strip()
                info = self._runner(
                    ("flatpak", "info", installation, "--show-commit", ref),
                    _STATUS_TIMEOUT,
                )
                _require_command(info, f"ler commit Flatpak de {ref}")
                commit = info.stdout.strip()
                if not _COMMIT_RE.fullmatch(commit) or not _REMOTE_RE.fullmatch(origin):
                    raise SteamZeroError(
                        "E-COMPONENT-DEGRADED",
                        detail=f"estado Flatpak inválido para {ref}",
                    )
                return FlatpakState(True, ref, origin, commit)
        return FlatpakState(False, ref)

    def resolve(self, remote: str, ref: str, commit: str) -> str:
        _require_remote(remote)
        _require_ref(ref)
        _require_commit(commit)
        report_flatpak_stage("resolving-source", current=0, total=1)
        result = self._run_network_command(
            (
                "flatpak",
                "remote-info",
                "--user",
                "--app",
                "--show-commit",
                f"--commit={commit}",
                remote,
                ref,
            ),
            timeout=_RESOLVE_TIMEOUT,
            retry_stage="resolving-source",
        )
        if _transfer_interrupted(result) or result.returncode == 124:
            raise SteamZeroError(
                "E-NET-TIMEOUT" if result.returncode == 124 else "E-NET-OFFLINE",
                detail=f"o repositório não respondeu ao confirmar o commit de {ref}",
            )
        if result.returncode != 0:
            current = self._runner(
                (
                    "flatpak",
                    "remote-info",
                    "--user",
                    "--app",
                    "--show-commit",
                    remote,
                    ref,
                ),
                _RESOLVE_TIMEOUT,
            )
            current_commit = current.stdout.strip()
            current_detail = (
                f"; commit atual do remoto: {current_commit}"
                if current.returncode == 0 and _COMMIT_RE.fullmatch(current_commit)
                else ""
            )
            raise SteamZeroError(
                "E-SUPPLY-REMOTE-FAILED",
                detail=(
                    f"commit pinado indisponível para {ref}: {_detail(result)}{current_detail}"
                ),
            )
        resolved = result.stdout.strip()
        if resolved != commit:
            raise SteamZeroError(
                "E-SUPPLY-UPSTREAM-GONE",
                detail=f"remote não confirmou o commit pinado de {ref}",
            )
        return resolved

    def install(self, remote: str, ref: str) -> None:
        _require_remote(remote)
        _require_ref(ref)
        self._require_missing_deployment(ref)
        result = self._run_network_command(
            (
                "flatpak",
                "install",
                "--user",
                "--app",
                "--noninteractive",
                "--assumeyes",
                "--no-related",
                remote,
                ref,
            ),
            recheck=lambda: self._require_missing_deployment(ref),
        )
        _require_command(result, f"instalar {ref}", transfer=True)

    def _require_missing_deployment(self, ref: str) -> None:
        # Inspect all installations before creating a user deployment. Update
        # and removal still operate only on the managed user deployment.
        installed = self._runner(
            ("flatpak", "list", "--app", "--columns=application"),
            _STATUS_TIMEOUT,
        )
        _require_command(installed, "conferir instalações Flatpak existentes")
        if ref in {line.strip() for line in installed.stdout.splitlines()}:
            raise _FlatpakDeploymentConflict(
                "E-COMPONENT-DEGRADED",
                detail=f"{ref} já está instalado. Nenhum segundo deployment foi criado.",
            )

    def deploy(self, ref: str, commit: str) -> None:
        _require_ref(ref)
        _require_commit(commit)
        observer = _FLATPAK_OPERATION_OBSERVER.get()
        before = self.status(ref) if observer is not None and observer.retry_downloads else None

        def recheck() -> None:
            if self.status(ref) != before:
                raise _FlatpakDeploymentConflict(
                    "E-TX-STALE-PLAN", detail=f"deployment mudou durante a transferência de {ref}"
                )

        result = self._run_network_command(
            (
                "flatpak",
                "update",
                "--user",
                "--app",
                "--noninteractive",
                "--assumeyes",
                "--no-related",
                f"--commit={commit}",
                ref,
            ),
            recheck=recheck,
        )
        _require_command(result, f"implantar commit de {ref}", transfer=True)

    def _run_network_command(
        self,
        argv: tuple[str, ...],
        *,
        timeout: float = _TRANSFER_TIMEOUT,
        recheck: Callable[[], None] | None = None,
        retry_stage: str = "retrying-download",
    ) -> CommandResult:
        observer = _FLATPAK_OPERATION_OBSERVER.get()
        deadline = time.monotonic() + timeout
        result = self._runner(argv, timeout)
        if observer is None or not observer.retry_downloads:
            return result
        for attempt, delay in enumerate(_TRANSFER_RETRY_DELAYS, 1):
            if not _transfer_interrupted(result) or time.monotonic() + delay >= deadline:
                break
            report_flatpak_stage(
                "waiting-network", current=attempt, total=len(_TRANSFER_RETRY_DELAYS)
            )
            retry_at = time.monotonic() + delay
            while (remaining := retry_at - time.monotonic()) > 0:
                observer.cancel_check()
                time.sleep(min(0.25, remaining))
            observer.cancel_check()
            if recheck is not None:
                recheck()
            if (remaining := deadline - time.monotonic()) <= 0:
                break
            report_flatpak_stage(retry_stage, current=attempt, total=len(_TRANSFER_RETRY_DELAYS))
            result = self._runner(argv, remaining)
        return result

    def uninstall(self, ref: str) -> None:
        _require_ref(ref)
        result = self._runner(
            (
                "flatpak",
                "uninstall",
                "--user",
                "--app",
                "--noninteractive",
                "--assumeyes",
                "--no-related",
                ref,
            ),
            1800.0,
        )
        _require_command(result, f"remover deployment de {ref}")

    def capture_rollback_bundle(self, operation: FlatpakOperation) -> None:
        runner = self._rollback_runner
        before = operation.before
        if runner is None or before.origin is None or before.commit is None:
            return
        full_ref = self._rollback_info("--show-ref", operation.ref)
        parts = full_ref.split("/")
        location = Path(self._rollback_info("--show-location", operation.ref))
        if (
            len(parts) != 4
            or parts[:2] != ["app", operation.ref]
            or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in parts[2:])
            or not location.is_absolute()
            or tuple(location.parts[-5:-1]) != tuple(parts)
            or not location.name.startswith(before.commit)
        ):
            raise SteamZeroError("E-STATE-INTEGRITY", detail="deployment anterior Flatpak inválido")
        repo = location.parents[4] / "repo"
        remote_url = self._rollback_origin_url(before.origin)
        destination = _rollback_bundle_path(operation)
        fs.ensure_private_child(destination.parent.parent, destination.parent.name)
        with tempfile.TemporaryDirectory(
            prefix=f".{operation.operation_id}-", dir=destination.parent
        ) as work:
            scratch = Path(work)
            staged = fs.ensure_private_child(scratch, "package")
            local_snapshot = (
                _MINECRAFT_OSTREE_ROLLBACK.get(operation.adapter_id) == operation.ref
                and before.origin == "flathub"
                and repo == self._user_repo()
            )
            if local_snapshot:
                self._capture_ostree_rollback(staged, repo, full_ref, operation, remote_url)
                fs.publish_tree(staged, destination)
                return
            staging_repo = f"--repo={scratch / 'repo'}"
            bundle = staged / "previous.flatpak"
            for command in (
                ("ostree", staging_repo, "init", "--mode=bare-user-only"),
                ("ostree", staging_repo, "pull-local", str(repo), before.commit),
                ("ostree", staging_repo, "refs", f"--create={full_ref}", before.commit),
                (
                    "flatpak",
                    "build-bundle",
                    f"--arch={parts[2]}",
                    f"--repo-url={remote_url}",
                    "--",
                    str(scratch / "repo"),
                    str(bundle),
                    operation.ref,
                    parts[3],
                ),
            ):
                _require_command(runner(command, _TRANSFER_TIMEOUT), "preservar o commit anterior")
            fs.set_mode(bundle, 0o600)
            with bundle.open("rb") as stream:
                os.fsync(stream.fileno())
            fs.write_atomic_text(
                staged / "manifest.json",
                json.dumps(
                    {
                        "before": before.to_dict(),
                        "url": remote_url,
                        "sha256": crypto.digest_file(bundle).hexdigest,
                    }
                ),
            )
            fs.publish_tree(staged, destination)

    @staticmethod
    def _user_repo() -> Path:
        installation = os.environ.get("FLATPAK_USER_DIR")
        if not installation:
            data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
            installation = str(data / "flatpak")
        return Path(installation) / "repo"

    def _capture_ostree_rollback(
        self, staged: Path, repo: Path, full_ref: str, operation: FlatpakOperation, url: str
    ) -> None:
        runner = self._rollback_runner
        commit = operation.before.commit
        if runner is None or commit is None:
            raise SteamZeroError("E-STATE-INTEGRITY", detail="snapshot Flatpak incompleto")
        backup = f"--repo={fs.ensure_private_child(staged, 'ostree')}"
        for command in (
            ("ostree", f"--repo={repo}", "show", "--gpg-verify-remote=flathub", commit),
            ("ostree", backup, "init", "--mode=bare-user-only"),
            ("ostree", backup, "pull-local", "--untrusted", str(repo), commit),
            ("ostree", backup, "refs", f"--create={full_ref}", commit),
            ("ostree", backup, "fsck"),
        ):
            _require_command(runner(command, _TRANSFER_TIMEOUT), "preservar o commit anterior")
        fs.write_atomic_text(
            staged / "manifest.json",
            json.dumps(
                {
                    "before": operation.before.to_dict(),
                    "url": url,
                    "format": "ostree",
                    "ref": full_ref,
                }
            ),
        )

    def restore_rollback_bundle(self, operation: FlatpakOperation) -> bool:
        directory = _rollback_bundle_path(operation)
        if not directory.exists():
            return False
        fs.ensure_private_child(directory.parent.parent, directory.parent.name)
        fs.ensure_private_child(directory.parent, directory.name)
        bundle, manifest = directory / "previous.flatpak", directory / "manifest.json"
        try:
            manifest_info = self._private_rollback_file(manifest)
            if manifest_info.st_size > 4096:
                raise ValueError("metadados de rollback excedem o limite")
            fields = json.loads(manifest.read_text(encoding="utf-8"))
            before = operation.before
            if (
                not isinstance(fields, dict)
                or fields.get("before") != before.to_dict()
                or before.origin is None
                or fields.get("url") != self._rollback_origin_url(before.origin)
            ):
                raise ValueError("origem do snapshot divergente")
            if fields.get("format") == "ostree":
                return self._restore_ostree_rollback(operation, directory, fields.get("ref"))
            self._private_rollback_file(bundle)
            if fields.get("sha256") != crypto.digest_file(bundle).hexdigest:
                raise ValueError("conteúdo do pacote divergente")
        except (OSError, ValueError) as exc:
            raise SteamZeroError(
                "E-STATE-INTEGRITY", detail="cópia de rollback Flatpak inválida"
            ) from exc
        self._runner(
            (
                "flatpak",
                "install",
                "--user",
                "--noninteractive",
                "--assumeyes",
                "--bundle",
                "--or-update",
                "--no-related",
                "--no-pull",
                str(bundle),
            ),
            _TRANSFER_TIMEOUT,
        )
        # Flatpak can report a no-op with exit status zero.
        return self.status(operation.ref) == operation.before

    @staticmethod
    def _private_rollback_file(path: Path) -> os.stat_result:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("arquivo de rollback inseguro")
        return info

    def _restore_ostree_rollback(
        self, operation: FlatpakOperation, directory: Path, full_ref: object
    ) -> bool:
        runner = self._rollback_runner
        before = operation.before
        if (
            runner is None
            or before.origin != "flathub"
            or before.commit is None
            or _MINECRAFT_OSTREE_ROLLBACK.get(operation.adapter_id) != operation.ref
            or not isinstance(full_ref, str)
            or not re.fullmatch(
                rf"app/{re.escape(operation.ref)}/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", full_ref
            )
        ):
            raise ValueError("referência OSTree de rollback inválida")
        current = self.status(operation.ref)
        expected = FlatpakState(True, operation.ref, operation.remote, operation.target_commit)
        if current.installed and current not in (before, expected):
            raise _FlatpakDeploymentConflict(
                "E-TX-STALE-PLAN", detail="deployment mudou fora da operação de rollback"
            )
        if current == before:
            return True
        if not stat.S_ISDIR((directory / "ostree").lstat().st_mode):
            raise ValueError("repositório OSTree de rollback inválido")
        backup = fs.ensure_private_child(directory, "ostree")
        repo = f"--repo={self._user_repo()}"
        snapshot = runner(("ostree", f"--repo={backup}", "rev-parse", full_ref), _STATUS_TIMEOUT)
        if snapshot.returncode or snapshot.stdout.strip() != before.commit:
            raise ValueError("commit divergente na cópia OSTree")
        _require_command(
            runner(
                (
                    "ostree",
                    repo,
                    "pull-local",
                    "--untrusted",
                    "--remote=flathub",
                    "--gpg-verify",
                    str(backup),
                    full_ref,
                ),
                _TRANSFER_TIMEOUT,
            ),
            "reimportar a cópia OSTree assinada",
        )
        local_ref = runner(("ostree", repo, "rev-parse", f"flathub:{full_ref}"), _STATUS_TIMEOUT)
        if local_ref.returncode or local_ref.stdout.strip() != before.commit:
            raise ValueError("referência local divergiu do commit de rollback")
        if self.status(operation.ref) != current:
            raise _FlatpakDeploymentConflict(
                "E-TX-STALE-PLAN", detail="deployment mudou enquanto a cópia era reimportada"
            )
        options = (
            "--user",
            "--app",
            "--noninteractive",
            "--assumeyes",
            "--no-related",
            "--no-pull",
        )
        argv = (
            ("flatpak", "update", *options, f"--commit={before.commit}", full_ref)
            if current.installed
            else ("flatpak", "install", *options, before.origin, full_ref)
        )
        _require_command(self._runner(argv, _TRANSFER_TIMEOUT), "ativar a versão anterior sem rede")
        if self.status(operation.ref) != before:
            raise SteamZeroError(
                "E-TX-ROLLBACK-FAILED",
                operation_id=operation.operation_id,
                detail="deployment anterior não foi restaurado da cópia OSTree",
            )
        return True

    def _rollback_info(self, option: str, ref: str) -> str:
        result = self._runner(("flatpak", "info", "--user", option, ref), _STATUS_TIMEOUT)
        _require_command(result, "ler o deployment anterior")
        return result.stdout.strip()

    def _rollback_origin_url(self, origin: str) -> str:
        remotes = self._runner(
            ("flatpak", "remotes", "--user", "--columns=name,url"), _STATUS_TIMEOUT
        )
        _require_command(remotes, "conferir a origem do rollback")
        entries = [line.partition("\t") for line in remotes.stdout.splitlines()]
        urls = [url.strip() for name, _, url in entries if name == origin]
        if (
            len(urls) != 1
            or not urls[0]
            or sum(url.strip() == urls[0] for _, _, url in entries) != 1
        ):
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED", detail="origem ambígua para rollback Flatpak"
            )
        return urls[0]

    def smoke(
        self,
        ref: str,
        arguments: Sequence[str],
        environment: Sequence[tuple[str, str]] = (),
        exit_codes: Sequence[int] = (0,),
        match: str | None = None,
        mode: str = "application",
    ) -> None:
        _require_ref(ref)
        if not arguments or any("\x00" in item or len(item) > 256 for item in arguments):
            raise SteamZeroError("E-API-SCHEMA", detail="smoke test Flatpak inválido")
        if any("\x00" in key or "\x00" in value for key, value in environment):
            raise SteamZeroError("E-API-SCHEMA", detail="ambiente de smoke Flatpak inválido")
        if not exit_codes:
            raise SteamZeroError("E-API-SCHEMA", detail="smoke Flatpak sem códigos de saída")
        argv: tuple[str, ...]
        if mode == "flatpak-info":
            if tuple(arguments) != ("--show-commit",) or environment:
                raise SteamZeroError(
                    "E-API-SCHEMA",
                    detail="smoke flatpak-info exige somente --show-commit e sem ambiente",
                )
            argv = ("flatpak", "info", "--user", "--show-commit", ref)
        elif mode == "application":
            argv = (
                "flatpak",
                "run",
                "--user",
                "--die-with-parent",
                *(f"--env={key}={value}" for key, value in environment),
                ref,
                *arguments,
            )
        else:
            raise SteamZeroError("E-API-SCHEMA", detail=f"modo de smoke Flatpak inválido: {mode}")
        result = self._runner(argv, _SMOKE_TIMEOUT)
        codes_ok = result.returncode in exit_codes
        match_ok = match is None or re.search(match, f"{result.stdout}\n{result.stderr}", re.M)
        if not codes_ok or not match_ok:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail=_smoke_failure_detail(
                    ref, argv, result, pattern=None if not codes_ok else match
                ),
            )


@dataclass(frozen=True)
class FlatpakPlan:
    plan_id: str
    confirm_token: str
    adapter_id: str
    ref: str
    remote: str
    target_commit: str
    before: FlatpakState
    action: str
    status: str
    created_at: str
    expires_at: str
    preview: str
    schema_version: int = 1
    rollback_guarantee: str = "G-DEPLOYMENT"

    def to_dict(self) -> dict[str, object]:
        return {
            "schemaVersion": self.schema_version,
            "planId": self.plan_id,
            "confirmToken": self.confirm_token,
            "adapterId": self.adapter_id,
            "ref": self.ref,
            "remote": self.remote,
            "targetCommit": self.target_commit,
            "before": self.before.to_dict(),
            "action": self.action,
            "status": self.status,
            "createdAt": self.created_at,
            "expiresAt": self.expires_at,
            "rollbackGuarantee": self.rollback_guarantee,
            "preview": self.preview,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FlatpakPlan:
        return cls(
            plan_id=str(data["planId"]),
            confirm_token=str(data["confirmToken"]),
            adapter_id=str(data["adapterId"]),
            ref=str(data["ref"]),
            remote=str(data["remote"]),
            target_commit=str(data["targetCommit"]),
            before=FlatpakState.from_dict(data["before"]),
            action=str(data["action"]),
            status=str(data["status"]),
            created_at=str(data["createdAt"]),
            expires_at=str(data["expiresAt"]),
            rollback_guarantee=str(data["rollbackGuarantee"]),
            preview=str(data["preview"]),
            schema_version=int(data["schemaVersion"]),
        )


@dataclass(frozen=True)
class FlatpakApplyResult:
    operation_id: str
    status: str
    adapter_id: str
    commit: str | None

    def to_dict(self) -> dict[str, object | None]:
        return {
            "operationId": self.operation_id,
            "status": self.status,
            "adapterId": self.adapter_id,
            "commit": self.commit,
        }


@dataclass(frozen=True)
class FlatpakOperation:
    operation_id: str
    plan_id: str
    adapter_id: str
    ref: str
    remote: str
    target_commit: str
    before: FlatpakState
    status: str
    started_at: str
    error: str | None = None
    schema_version: int = 1

    def to_dict(self) -> dict[str, object | None]:
        return {
            "schemaVersion": self.schema_version,
            "operationId": self.operation_id,
            "planId": self.plan_id,
            "adapterId": self.adapter_id,
            "ref": self.ref,
            "remote": self.remote,
            "targetCommit": self.target_commit,
            "before": self.before.to_dict(),
            "status": self.status,
            "startedAt": self.started_at,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FlatpakOperation:
        return cls(
            operation_id=str(data["operationId"]),
            plan_id=str(data["planId"]),
            adapter_id=str(data["adapterId"]),
            ref=str(data["ref"]),
            remote=str(data["remote"]),
            target_commit=str(data["targetCommit"]),
            before=FlatpakState.from_dict(data["before"]),
            status=str(data["status"]),
            started_at=str(data["startedAt"]),
            error=str(data["error"]) if data.get("error") is not None else None,
            schema_version=int(data["schemaVersion"]),
        )


def _rollback_bundle_path(operation: FlatpakOperation) -> Path:
    return paths.component_operations_dir() / "flatpak-rollback" / operation.operation_id


def _discard_rollback_bundle(operation: FlatpakOperation) -> None:
    directory = _rollback_bundle_path(operation)
    root = directory.parent
    if not root.is_dir():
        return
    with suppress(OSError):
        fs.ensure_private_child(root.parent, root.name)
        for owned in (directory, *root.glob(f".{operation.operation_id}-*")):
            if owned.exists():
                fs.remove_tree(fs.ensure_private_child(root, owned.name))


class FlatpakExecutor:
    """Orquestra lifecycle Flatpak com rollback do deployment e recovery."""

    def __init__(
        self,
        store: StateStore,
        registry: AdapterRegistry,
        flatpak: FlatpakPort,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._registry = registry
        self._flatpak = flatpak
        self._now = now or (lambda: datetime.now(UTC))

    def status(self, adapter_id: str) -> dict[str, object | None]:
        manifest, source = self._flatpak_source(adapter_id, allow_eol=True)
        state = self._flatpak.status(_source_ref(source))
        data: dict[str, object | None] = {
            "id": adapter_id,
            "kind": manifest.kind,
            "state": _deployment_state(
                installed=state.installed, commit=state.commit, target=source.version
            ),
            "origin": "flatpak" if state.installed else None,
            "remote": state.origin,
            "commit": state.commit,
            "targetCommit": source.version,
            "pinned": state.commit == source.version,
            "endOfLife": source.end_of_life,
        }
        if state.installed and state.commit != source.version:
            # Incidente 2026-08-27: um `flatpak update` no host levou retroarch
            # e dolphin a commits mais novos que os fixados. Ambos funcionavam
            # (RetroArch 1.22.2 abria pela linha de comando), mas a central os
            # marcava "reparar" e o launch morria com E-COMPONENT-DEGRADED,
            # porque o drift era publicado como `degraded` e o gate só aceita
            # {installed, outdated}. Uma divergência de contabilidade tornava
            # inutilizável um emulador são, e o único caminho oferecido era o
            # downgrade para o commit fixado. O estado agora vem de
            # `_deployment_state`; `outdated` segue em _REPAIRABLE_STATES, então
            # reparar continua disponível para quem quiser convergir ao pin.
            #
            # Divergência sem causa registrada obriga o usuário a adivinhar. O
            # detalhe nomeia a divergência exata e os dois commits, que é o que
            # permite decidir entre atualizar para a fonte fixada ou investigar
            # de onde veio o commit instalado.
            data["detail"] = (
                f"commit instalado {(state.commit or '?')[:12]} difere da fonte fixada "
                f"{(source.version or '?')[:12]}"
            )
        return data

    def deployment_pending(self, adapter_id: str) -> bool:
        """Whether the adapter has a deployment that still needs verification or recovery."""
        return any(
            operation.status in _UNSETTLED_OPERATIONS
            for operation in self._operations_matching(adapterId=adapter_id)
        )

    def plan_install(self, adapter_id: str, *, ttl_s: int = _DEFAULT_TTL_S) -> FlatpakPlan:
        manifest, source = self._flatpak_source(adapter_id)
        ref = _source_ref(source)
        remote = _source_remote(source)
        before = self._flatpak.status(ref)
        if before.installed and before.origin != remote:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail=f"{ref} pertence ao remote {before.origin}, não a {remote}",
            )
        action = (
            "noop"
            if before.installed and before.commit == source.version
            else "update"
            if before.installed
            else "install"
        )
        if action != "noop" and action not in manifest.capabilities:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail=f"adapter {adapter_id} não declara capability {action}",
            )
        self._require_resolvable(remote, ref, source.version)
        if before.installed and before.commit is not None and before.commit != source.version:
            self._require_resolvable(remote, ref, before.commit)
        now = self._utc_now()
        plan = FlatpakPlan(
            plan_id=ids.new_ulid(),
            confirm_token=secrets.token_urlsafe(24),
            adapter_id=manifest.id,
            ref=ref,
            remote=remote,
            target_commit=source.version,
            before=before,
            action=action,
            status="pending",
            created_at=now.isoformat(),
            expires_at=(now + timedelta(seconds=ttl_s)).isoformat(),
            preview=(
                f"{action} {manifest.id} como Flatpak user-scoped\n"
                f"ref: {ref}\ncommit alvo: {source.version}\n"
                "rollback: restaura somente o deployment; dados da aplicação são preservados"
            ),
        )
        self._save_plan(plan)
        return plan

    def plan_uninstall(self, adapter_id: str, *, ttl_s: int = _DEFAULT_TTL_S) -> FlatpakPlan:
        """Planeja remover o deployment, preservando os dados da aplicação.

        ``flatpak uninstall`` sem ``--delete-data`` mantém ``~/.var/app/<ref>``:
        saves, configuração e estado do emulador sobrevivem. Isso é contrato, e
        não detalhe de implementação — desinstalar não pode virar um caminho
        para perder save.
        """
        manifest, source = self._flatpak_source(adapter_id)
        ref = _source_ref(source)
        remote = _source_remote(source)
        if "uninstall" not in manifest.capabilities:
            raise SteamZeroError(
                "E-COMPONENT-DEGRADED",
                detail=f"adapter {adapter_id} não declara capability uninstall",
            )
        before = self._flatpak.status(ref)
        if not before.installed:
            raise SteamZeroError("E-COMPONENT-DEGRADED", detail=f"{adapter_id} não está instalado")
        now = self._utc_now()
        plan = FlatpakPlan(
            plan_id=ids.new_ulid(),
            confirm_token=secrets.token_urlsafe(24),
            adapter_id=manifest.id,
            ref=ref,
            remote=remote,
            target_commit=source.version,
            before=before,
            action="uninstall",
            status="pending",
            created_at=now.isoformat(),
            expires_at=(now + timedelta(seconds=ttl_s)).isoformat(),
            preview=(
                f"remover {manifest.id} (Flatpak user-scoped)\n"
                f"ref: {ref}\ncommit implantado: {before.commit}\n"
                "dados da aplicação são PRESERVADOS; rollback reinstala o mesmo commit"
            ),
        )
        self._save_plan(plan)
        return plan

    def apply(
        self, plan_id: str, confirm_token: str, *, operation_id: str | None = None
    ) -> FlatpakApplyResult:
        """Aplica uma confirmação e fecha o plano em toda saída não-crash."""
        plan = self._load_plan(plan_id)
        self._validate_pending(plan, confirm_token)
        try:
            return self._apply_unterminalized(plan_id, confirm_token, operation_id=operation_id)
        except Exception:
            self._abort_plan(plan_id)
            raise

    def _apply_unterminalized(
        self, plan_id: str, confirm_token: str, *, operation_id: str | None = None
    ) -> FlatpakApplyResult:
        # A leitura externa ao lock serve apenas para resolver o recurso. Toda
        # precondição que autoriza efeito é recarregada e revalidada sob o lock.
        plan = self._load_plan(plan_id)
        self._validate_pending(plan, confirm_token)
        manifest, source = self._flatpak_source(plan.adapter_id)
        if self._source_fingerprint(source) != (plan.ref, plan.remote, plan.target_commit):
            raise SteamZeroError("E-TX-STALE-PLAN", detail="manifesto mudou após o plano")
        # O lifecycle pode reservar um operationId conhecido pelo cliente antes
        # de iniciar o trabalho. O plano Flatpak segue em seu namespace próprio,
        # portanto não há colisão entre os dois arquivos de plano.
        lock_owner = operation_id or ids.new_ulid()
        if not ids.is_ulid(lock_owner):
            raise SteamZeroError("E-TX-STALE-PLAN", detail="operationId inválido")
        with ResourceLock(f"flatpak:user:{plan.ref}", job_id=lock_owner, lease_seconds=3600):
            plan = self._load_plan(plan_id)
            self._validate_pending(plan, confirm_token)
            manifest, source = self._flatpak_source(plan.adapter_id)
            if self._source_fingerprint(source) != (plan.ref, plan.remote, plan.target_commit):
                raise SteamZeroError("E-TX-STALE-PLAN", detail="manifesto mudou após o plano")
            current = self._flatpak.status(plan.ref)
            if current != plan.before:
                raise SteamZeroError("E-TX-STALE-PLAN", detail="deployment mudou após o plano")
            if plan.action == "noop":
                report_flatpak_stage("verifying", current=1, total=2)
                report_flatpak_stage("persisting", current=2, total=2)
                self._save_plan(replace(plan, status="applied"))
                self._persist(manifest, current)
                return FlatpakApplyResult("", "noop", plan.adapter_id, current.commit)

            operation = FlatpakOperation(
                operation_id=lock_owner,
                plan_id=plan.plan_id,
                adapter_id=plan.adapter_id,
                ref=plan.ref,
                remote=plan.remote,
                target_commit=plan.target_commit,
                before=plan.before,
                status="applying",
                started_at=self._utc_now().isoformat(),
            )
            self._save_operation(operation)
            if (
                plan.action == "update"
                and plan.adapter_id in {"minecraft-java", "minecraft-bedrock"}
                and isinstance(self._flatpak, FlatpakCLI)
            ):
                try:
                    report_flatpak_stage("protecting-rollback", current=0, total=1)
                    self._flatpak.capture_rollback_bundle(operation)
                    if self._flatpak.status(plan.ref) != plan.before:
                        raise SteamZeroError(
                            "E-TX-STALE-PLAN", detail="deployment mudou durante a cópia de rollback"
                        )
                except Exception as exc:
                    self._save_operation(replace(operation, status="rolled-back", error=str(exc)))
                    _discard_rollback_bundle(operation)
                    raise
            try:
                if plan.action == "uninstall":
                    report_flatpak_stage("uninstalling", current=1, total=3)
                    self._flatpak.uninstall(plan.ref)
                    report_flatpak_stage("verifying", current=2, total=3)
                    final = self._flatpak.status(plan.ref)
                    if final.installed:
                        raise SteamZeroError(
                            "E-TX-VERIFY-FAILED",
                            detail=f"{plan.ref} continua implantado após a remoção",
                        )
                    report_flatpak_stage("persisting", current=3, total=3)
                    self._persist(manifest, final)
                    self._save_operation(replace(operation, status="committed"))
                    self._save_plan(replace(plan, status="applied"))
                    return FlatpakApplyResult(operation.operation_id, "ok", plan.adapter_id, None)
                total = 5 if not plan.before.installed else 4
                current_stage = 0
                if not plan.before.installed:
                    current_stage += 1
                    report_flatpak_stage("installing", current=current_stage, total=total)
                    self._flatpak.install(plan.remote, plan.ref)
                current_stage += 1
                report_flatpak_stage("deploying", current=current_stage, total=total)
                self._flatpak.deploy(plan.ref, plan.target_commit)
                current_stage += 1
                report_flatpak_stage("verifying", current=current_stage, total=total)
                self._verify_target(plan.ref, plan.remote, plan.target_commit)
                current_stage += 1
                report_flatpak_stage("smoke", current=current_stage, total=total)
                smoke_failure: Exception | None = None
                try:
                    self._flatpak.smoke(
                        plan.ref,
                        manifest.verify_smoke_test,
                        manifest.verify_environment,
                        manifest.verify_smoke_exit_codes,
                        manifest.verify_smoke_match,
                        manifest.verify_smoke_mode,
                    )
                except Exception as exc:
                    smoke_failure = exc
                # A smoke failure can itself be caused by a concurrent
                # deployment change. Verify ownership before attempting rollback.
                final = self._flatpak.status(plan.ref)
                if final != FlatpakState(True, plan.ref, plan.remote, plan.target_commit):
                    raise _FlatpakDeploymentConflict(
                        "E-TX-STALE-PLAN",
                        operation_id=operation.operation_id,
                        detail=f"deployment de {plan.ref} mudou durante a verificação de abertura",
                    ) from smoke_failure
                if smoke_failure is not None:
                    raise smoke_failure
                current_stage += 1
                report_flatpak_stage("persisting", current=current_stage, total=total)
                self._persist(manifest, final)
                self._save_operation(replace(operation, status="committed"))
                self._save_plan(replace(plan, status="applied"))
            except _FlatpakDeploymentConflict as exc:
                self._save_operation(replace(operation, status="rolled-back", error=str(exc)))
                _discard_rollback_bundle(operation)
                self._abort_plan(plan.plan_id)
                raise
            except Exception as exc:
                self._rollback_failed_apply(operation, manifest, exc)
            _discard_rollback_bundle(operation)
        return FlatpakApplyResult(operation.operation_id, "ok", plan.adapter_id, plan.target_commit)

    def rollback(self, operation_id: str) -> FlatpakApplyResult:
        # O primeiro load resolve o recurso; status e deployment são recarregados
        # após adquirir o lock para impedir rollback sobre mudança concorrente.
        operation = self._load_operation(operation_id)
        with ResourceLock(
            f"flatpak:user:{operation.ref}", job_id=operation.operation_id, lease_seconds=3600
        ):
            operation = self._load_operation(operation_id)
            manifest = self._registry.get(operation.adapter_id)
            if operation.status == "rolled-back":
                state = self._flatpak.status(operation.ref)
                return FlatpakApplyResult(
                    operation_id, "rolled-back", operation.adapter_id, state.commit
                )
            if operation.status != "committed":
                raise SteamZeroError(
                    "E-TX-STALE-PLAN",
                    detail=f"operação não pode sofrer rollback (status={operation.status})",
                )
            current = self._flatpak.status(operation.ref)
            expected = FlatpakState(True, operation.ref, operation.remote, operation.target_commit)
            if current != expected:
                raise SteamZeroError(
                    "E-TX-STALE-PLAN", detail="deployment mudou depois da operação"
                )
            rolling_back = replace(operation, status="rolling-back")
            self._save_operation(rolling_back)
            try:
                self._restore(rolling_back)
                final = self._flatpak.status(operation.ref)
                self._persist(manifest, final)
                self._save_operation(replace(operation, status="rolled-back"))
            except Exception as exc:
                self._save_operation(replace(operation, status="recovery-required", error=str(exc)))
                raise SteamZeroError(
                    "E-TX-ROLLBACK-FAILED",
                    operation_id=operation.operation_id,
                    detail=f"rollback Flatpak falhou: {exc}",
                ) from exc
        return FlatpakApplyResult(operation_id, "rolled-back", operation.adapter_id, final.commit)

    def recover(self, *, plan_id: str | None = None) -> list[FlatpakApplyResult]:
        recovered: list[FlatpakApplyResult] = []
        fs.ensure_dir(paths.component_operations_dir())
        for entry in sorted(paths.component_operations_dir().glob("*.json")):
            if entry.is_symlink() or not entry.is_file():
                continue
            # Operações de reparo (schemaVersion 2) vivem no MESMO diretório,
            # mas são reconciliadas pelo lifecycle, não por este executor.
            try:
                raw = json.loads(entry.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(raw, dict) or raw.get("schemaVersion") != 1:
                continue
            if plan_id is not None and raw.get("planId") != plan_id:
                continue
            operation = self._load_operation_file(entry)
            if operation.status not in _UNSETTLED_OPERATIONS:
                _discard_rollback_bundle(operation)
                continue
            lock = ResourceLock(
                f"flatpak:user:{operation.ref}", job_id=operation.operation_id, lease_seconds=3600
            )
            try:
                lock.acquire()
            except SteamZeroError as exc:
                if exc.code == "E-TX-LOCKED":
                    continue
                raise
            try:
                operation = self._load_operation(operation.operation_id)
                if operation.status not in _UNSETTLED_OPERATIONS:
                    continue
                manifest = self._registry.get(operation.adapter_id)
                self._restore(operation)
                final = self._flatpak.status(operation.ref)
                self._save_operation(replace(operation, status="rolled-back", error=None))
                self._persist(manifest, final)
                self._abort_plan(operation.plan_id)
                _discard_rollback_bundle(operation)
            except Exception as exc:
                self._save_operation(replace(operation, status="recovery-required", error=str(exc)))
                raise SteamZeroError(
                    "E-TX-ROLLBACK-FAILED",
                    operation_id=operation.operation_id,
                    detail=f"recovery Flatpak falhou: {exc}",
                ) from exc
            finally:
                lock.release()
            recovered.append(
                FlatpakApplyResult(
                    operation.operation_id,
                    "rolled-back",
                    operation.adapter_id,
                    final.commit,
                )
            )
        return recovered

    def recover_plan(self, plan_id: str) -> str:
        """Terminaliza um plano pela operação Flatpak durável que o referencia."""
        plan = self._load_plan(plan_id)
        if plan.status != "pending":
            return plan.status
        operations = self._operations_for_plan(plan_id)
        if any(operation.status in _UNSETTLED_OPERATIONS for operation in operations):
            self.recover(plan_id=plan_id)
        lock = ResourceLock(f"flatpak:user:{plan.ref}", job_id=plan_id, lease_seconds=3600)
        try:
            lock.acquire()
        except SteamZeroError as exc:
            if exc.code == "E-TX-LOCKED":
                return "pending"
            raise
        try:
            plan = self._load_plan(plan_id)
            if plan.status != "pending":
                return plan.status
            operations = self._operations_for_plan(plan_id)
            if any(operation.status in _UNSETTLED_OPERATIONS for operation in operations):
                return "pending"
            terminal = (
                "applied"
                if any(operation.status == "committed" for operation in operations)
                else "aborted"
            )
            self._save_plan(replace(plan, status=terminal))
            return terminal
        finally:
            lock.release()

    def recover_plans(self) -> list[dict[str, str]]:
        """Migra planos v1 órfãos somente quando já expirados ou executados.

        Uma autorização ainda válida e nunca iniciada permanece pendente. Já um
        plano com operação durável, ou cujo TTL acabou, não pode continuar
        reutilizável depois do recovery de uma release nova.
        """
        recovered: list[dict[str, str]] = []
        fs.ensure_dir(paths.plans_dir())
        for entry in sorted(paths.plans_dir().glob("*.json")):
            if entry.is_symlink() or not entry.is_file():
                continue
            try:
                raw = json.loads(entry.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            flatpak_fields = {"adapterId", "ref", "remote", "targetCommit", "before", "expiresAt"}
            if (
                raw.get("schemaVersion") != 1
                or raw.get("status") != "pending"
                or not flatpak_fields <= set(raw)
            ):
                continue
            plan_id = raw.get("planId")
            if not isinstance(plan_id, str):
                continue
            plan = self._load_plan(plan_id)
            expires_at = datetime.fromisoformat(plan.expires_at)
            if expires_at.tzinfo is None:
                raise SteamZeroError(
                    "E-STATE-INTEGRITY", detail="expiração do plano Flatpak sem timezone"
                )
            operations = self._operations_for_plan(plan_id)
            expired = self._utc_now() > expires_at
            if not operations and not expired:
                continue
            terminal = self.recover_plan(plan_id)
            if terminal == "pending":
                continue
            recovered.append(
                {
                    "status": "reconciled",
                    "planId": plan_id,
                    "adapterId": plan.adapter_id,
                    "executor": "flatpak-plan",
                    "state": terminal,
                    "reason": "operation-terminal" if operations else "expired",
                }
            )
        return recovered

    def _operations_for_plan(self, plan_id: str) -> list[FlatpakOperation]:
        return list(self._operations_matching(planId=plan_id))

    def _operations_matching(self, **fields: str) -> Iterator[FlatpakOperation]:
        for entry in sorted(paths.component_operations_dir().glob("*.json")):
            if entry.is_symlink() or not entry.is_file():
                continue
            try:
                raw = json.loads(entry.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if (
                isinstance(raw, dict)
                and raw.get("schemaVersion") == 1
                and all(raw.get(key) == value for key, value in fields.items())
            ):
                yield self._load_operation_file(entry)

    def _rollback_failed_apply(
        self, operation: FlatpakOperation, manifest: AdapterManifest, cause: Exception
    ) -> None:
        observer_token = _FLATPAK_OPERATION_OBSERVER.set(None)
        try:
            self._restore(operation)
            final = self._flatpak.status(operation.ref)
            self._save_operation(replace(operation, status="rolled-back", error=str(cause)))
            self._persist(manifest, final)
            _discard_rollback_bundle(operation)
        except Exception as rollback_exc:
            self._save_operation(
                replace(operation, status="recovery-required", error=str(rollback_exc))
            )
            raise SteamZeroError(
                "E-TX-ROLLBACK-FAILED",
                operation_id=operation.operation_id,
                detail=f"apply falhou ({cause}); rollback falhou ({rollback_exc})",
            ) from rollback_exc
        finally:
            _FLATPAK_OPERATION_OBSERVER.reset(observer_token)
        if isinstance(cause, JobCancelled):
            raise cause
        code = (
            cause.code
            if isinstance(cause, SteamZeroError)
            and cause.code in {"E-NET-OFFLINE", "E-NET-TIMEOUT"}
            else "E-COMPONENT-UPDATE-ROLLEDBACK"
        )
        raise SteamZeroError(
            code,
            operation_id=operation.operation_id,
            auto_action="deployment anterior restaurado",
            detail=str(cause),
        ) from cause

    def _restore(self, operation: FlatpakOperation) -> None:
        current = self._flatpak.status(operation.ref)
        before = operation.before
        if current == before:
            return
        if current.installed and (
            current.origin != operation.remote
            or (before.installed and current.commit != operation.target_commit)
        ):
            raise SteamZeroError(
                "E-TX-STALE-PLAN", detail="deployment mudou fora da operação de rollback"
            )
        if not before.installed:
            if current.installed:
                self._flatpak.uninstall(operation.ref)
        else:
            if before.origin is None or before.commit is None:
                raise SteamZeroError("E-STATE-INTEGRITY", detail="snapshot Flatpak incompleto")
            restored_locally = isinstance(
                self._flatpak, FlatpakCLI
            ) and self._flatpak.restore_rollback_bundle(operation)
            if not restored_locally:
                if not current.installed:
                    self._flatpak.install(before.origin, operation.ref)
                self._flatpak.deploy(operation.ref, before.commit)
        restored = self._flatpak.status(operation.ref)
        if restored != before:
            raise SteamZeroError(
                "E-TX-ROLLBACK-FAILED",
                operation_id=operation.operation_id,
                detail="deployment anterior não foi restaurado",
            )

    def _verify_target(self, ref: str, remote: str, commit: str) -> None:
        state = self._flatpak.status(ref)
        if state != FlatpakState(True, ref, remote, commit):
            raise SteamZeroError(
                "E-TX-VERIFY-FAILED",
                detail=f"deployment Flatpak de {ref} diverge do commit pinado",
            )

    def _validate_pending(self, plan: FlatpakPlan, confirm_token: str) -> None:
        if plan.status != "pending":
            raise SteamZeroError(
                "E-TX-STALE-PLAN", detail=f"plano não está pendente ({plan.status})"
            )
        if not secrets.compare_digest(confirm_token, plan.confirm_token):
            raise SteamZeroError("E-TX-CONFIRM-REQUIRED", detail="confirmToken incorreto")
        try:
            expires_at = datetime.fromisoformat(plan.expires_at)
        except ValueError as exc:
            raise SteamZeroError("E-STATE-INTEGRITY", detail="expiração do plano inválida") from exc
        if self._utc_now() > expires_at:
            self._save_plan(replace(plan, status="aborted"))
            raise SteamZeroError("E-TX-CONFIRM-REQUIRED", detail="confirmToken expirado")

    def _abort_plan(self, plan_id: str) -> None:
        plan = self._load_plan(plan_id)
        if plan.status == "pending":
            self._save_plan(replace(plan, status="aborted"))

    def _flatpak_source(
        self, adapter_id: str, *, allow_eol: bool = False
    ) -> tuple[AdapterManifest, AdapterSource]:
        manifest = self._registry.get(adapter_id)
        source = manifest.preferred_source("flatpak", allow_eol=allow_eol)
        _source_ref(source)
        _source_remote(source)
        _require_commit(source.version)
        return manifest, source

    def _require_resolvable(self, remote: str, ref: str, commit: str) -> None:
        if self._flatpak.resolve(remote, ref, commit) != commit:
            raise SteamZeroError("E-SUPPLY-UPSTREAM-GONE", detail=f"commit {commit} não confirmado")

    def _persist(self, manifest: AdapterManifest, state: FlatpakState) -> None:
        source = manifest.preferred_source("flatpak", allow_eol=True)
        lifecycle_state = _deployment_state(
            installed=state.installed, commit=state.commit, target=source.version
        )
        self._store.save_component(
            {
                "id": manifest.id,
                "adapter_id": manifest.id,
                "kind": manifest.kind,
                "version": state.commit,
                "origin": "flatpak" if state.installed else None,
                "state": lifecycle_state,
                "manifest_hash": manifest.manifest_hash,
            }
        )

    def _save_plan(self, plan: FlatpakPlan) -> None:
        data = plan.to_dict()
        try:
            contracts.validate(data, _PLAN_SCHEMA)
        except ValidationError as exc:
            raise SteamZeroError(
                "E-STATE-INTEGRITY", detail=f"plano Flatpak inválido: {exc}"
            ) from exc
        fs.ensure_dir(paths.plans_dir())
        fs.write_atomic_text(
            paths.plan_path(plan.plan_id),
            json.dumps(data, ensure_ascii=False, sort_keys=True),
        )

    def _load_plan(self, plan_id: str) -> FlatpakPlan:
        if not ids.is_ulid(plan_id):
            raise SteamZeroError("E-TX-STALE-PLAN", detail="planId inválido")
        path = paths.plan_path(plan_id)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            contracts.validate(data, _PLAN_SCHEMA)
            return FlatpakPlan.from_dict(data)
        except FileNotFoundError as exc:
            raise SteamZeroError("E-TX-STALE-PLAN", detail="plano não encontrado") from exc
        except (
            OSError,
            KeyError,
            TypeError,
            ValueError,
            ValidationError,
            json.JSONDecodeError,
        ) as exc:
            raise SteamZeroError(
                "E-STATE-INTEGRITY", detail=f"plano Flatpak corrompido: {exc}"
            ) from exc

    def _save_operation(self, operation: FlatpakOperation) -> None:
        fs.ensure_dir(paths.component_operations_dir())
        fs.write_atomic_text(
            paths.component_operation_path(operation.operation_id),
            json.dumps(operation.to_dict(), ensure_ascii=False, sort_keys=True),
        )
        self._store.save_operation(
            operation.operation_id,
            journal_path=str(paths.component_operation_path(operation.operation_id)),
            state=operation.status,
        )

    def _load_operation(self, operation_id: str) -> FlatpakOperation:
        if not ids.is_ulid(operation_id):
            raise SteamZeroError("E-TX-STALE-PLAN", detail="operationId inválido")
        path = paths.component_operation_path(operation_id)
        try:
            return self._load_operation_file(path)
        except FileNotFoundError as exc:
            raise SteamZeroError("E-TX-STALE-PLAN", detail="operação não encontrada") from exc

    @staticmethod
    def _load_operation_file(path: Path) -> FlatpakOperation:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            operation = FlatpakOperation.from_dict(data)
        except FileNotFoundError:
            raise
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise SteamZeroError(
                "E-STATE-INTEGRITY", detail=f"operação Flatpak corrompida: {exc}"
            ) from exc
        if (
            operation.schema_version != 1
            or not ids.is_ulid(operation.operation_id)
            or not ids.is_ulid(operation.plan_id)
            or operation.before.ref != operation.ref
            or operation.status
            not in {
                "applying",
                "rolling-back",
                "committed",
                "rolled-back",
                "recovery-required",
            }
        ):
            raise SteamZeroError("E-STATE-INTEGRITY", detail="operação Flatpak inválida")
        try:
            ids.require_slug(operation.adapter_id)
            _require_ref(operation.ref)
            _require_remote(operation.remote)
            _require_commit(operation.target_commit)
            started_at = datetime.fromisoformat(operation.started_at)
            if started_at.tzinfo is None:
                raise ValueError("startedAt sem timezone")
        except (SteamZeroError, ValueError) as exc:
            raise SteamZeroError(
                "E-STATE-INTEGRITY", detail=f"operação Flatpak inválida: {exc}"
            ) from exc
        return operation

    def _utc_now(self) -> datetime:
        value = self._now()
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    @staticmethod
    def _source_fingerprint(source: AdapterSource) -> tuple[str, str, str]:
        return (_source_ref(source), _source_remote(source), source.version)


def _source_ref(source: AdapterSource) -> str:
    if source.ref is None:
        raise SteamZeroError("E-API-SCHEMA", detail="fonte Flatpak sem ref")
    _require_ref(source.ref)
    return source.ref


def _source_remote(source: AdapterSource) -> str:
    if source.remote is None:
        raise SteamZeroError("E-API-SCHEMA", detail="fonte Flatpak sem remote")
    _require_remote(source.remote)
    return source.remote


def _require_ref(ref: str) -> None:
    if not _REF_RE.fullmatch(ref):
        raise SteamZeroError("E-API-SCHEMA", detail="ref Flatpak inválido")


def _require_remote(remote: str) -> None:
    if not _REMOTE_RE.fullmatch(remote):
        raise SteamZeroError("E-API-SCHEMA", detail="remote Flatpak inválido")


def _require_commit(commit: str) -> None:
    if not _COMMIT_RE.fullmatch(commit):
        raise SteamZeroError("E-SUPPLY-NO-CHECKSUM", detail="commit Flatpak não pinado")


def _deployment_state(*, installed: bool, commit: str | None, target: str | None) -> str:
    """Estado de lifecycle do deployment Flatpak observado.

    Fonte única: `status()` publica o read model e `_persist()` grava a linha da
    store. Enquanto os dois derivavam o estado por conta própria, uma correção
    em um lado deixava o outro para trás — foi assim que a store passou a
    guardar `degraded` para um deployment que a observação já chamava de
    `outdated`.

    Drift de commit é `outdated`, não `degraded`: o deployment está íntegro e
    executável, só não está no commit fixado.
    """
    if not installed:
        return "missing"
    return "installed" if commit == target else "outdated"


def _detail(result: CommandResult) -> str:
    return (result.stderr or result.stdout or f"exit {result.returncode}").strip()[:500]


_SMOKE_PAYLOAD_LIMIT = 12_000


def _smoke_failure_detail(
    ref: str, argv: Sequence[str], result: CommandResult, pattern: str | None = None
) -> str:
    """Preserva o payload integral do smoke para a evidência da VM M10.

    ``_detail`` truncava o envelope a 500 caracteres e a causa real do smoke
    (retorno, stdout e stderr completos) nunca chegava à evidência — a falha do
    PCSX2 ficou indiagnosticável por esse motivo. Aqui o comando exato e o
    retorno ficam no início e a saída é preservada na cauda, onde aparecem o
    crash e o encerramento do processo. ``pattern`` registra a exigência de
    ``smokeMatch`` quando o retorno passou mas a saída não correspondeu.
    """
    head = (
        f"falha ao smoke test de {ref}\ncomando: {' '.join(argv)}\nretorno: {result.returncode}\n"
    )
    if pattern is not None:
        head += f"saída não corresponde ao padrão {pattern!r}\n"
    output = f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    if len(head) + len(output) > _SMOKE_PAYLOAD_LIMIT:
        marker = f"... saída truncada (limite {_SMOKE_PAYLOAD_LIMIT} caracteres):\n"
        budget = max(1, _SMOKE_PAYLOAD_LIMIT - len(head) - len(marker))
        output = marker + output[-budget:]
    return head + output


def _require_command(result: CommandResult, action: str, *, transfer: bool = False) -> None:
    if result.returncode == 0:
        return
    observer = _FLATPAK_OPERATION_OBSERVER.get() if transfer else None
    code = "E-COMPONENT-DEGRADED"
    if observer is not None and observer.retry_downloads:
        if result.returncode == 124:
            code = "E-NET-TIMEOUT"
        elif _transfer_interrupted(result):
            code = "E-NET-OFFLINE"
    raise SteamZeroError(code, detail=f"falha ao {action}: {_detail(result)}")
