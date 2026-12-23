# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Execução assíncrona e persistente do lifecycle de componentes."""

from __future__ import annotations

import builtins
import fcntl
import os
import stat
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, Protocol

from steamzero.adapters.flatpak import flatpak_operation_observer
from steamzero.adapters.lifecycle import ComponentLifecycle
from steamzero.adapters.registry import AdapterRegistry
from steamzero.core.errors import SteamZeroError
from steamzero.core.net import network_environment_snapshot, transfer_observer
from steamzero.core.state import StateStore
from steamzero.jobs.manager import JobContext, JobManager
from steamzero.jobs.models import Job

_JOB_TYPE = "component.apply"


class LifecyclePort(Protocol):
    def validate_apply(self, plan_id: str, confirm_token: str) -> dict[str, str]: ...

    def apply(self, plan_id: str, confirm_token: str) -> dict[str, Any]: ...

    def _apply_validated(self, plan_id: str) -> dict[str, Any]: ...

    def _abort_apply(self, plan_id: str) -> None: ...

    def _retry_apply(self, plan_id: str) -> dict[str, str]: ...

    def _apply_status(self, plan_id: str) -> str: ...

    def recover(self) -> list[dict[str, Any]]: ...


StoreFactory = Callable[[], StateStore]
LifecycleFactory = Callable[[StateStore], LifecyclePort]
_TRACE_PARAM_KEYS = (
    "artifact",
    "artifactSource",
    "targetVersion",
    "sourceRevision",
    "artifactDigest",
)


@contextmanager
def _component_worker_slot(store: StateStore, *, wait: bool) -> Iterator[bool]:
    """Keep recovery and workers mutually exclusive across the desktop and Launcher."""
    path = store.path.parent / ".component-worker.lock"
    flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    fd = os.open(path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise SteamZeroError("E-STATE-INTEGRITY", detail="Reserva de componentes inválida.")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True
    finally:
        os.close(fd)


class ComponentJobService:
    """Cria um único job por confirmação e executa-o fora da thread HTTP."""

    def __init__(
        self,
        *,
        store_factory: StoreFactory = StateStore,
        lifecycle_factory: LifecycleFactory | None = None,
    ) -> None:
        self._store_factory = store_factory
        self._lifecycle_factory = lifecycle_factory or (
            lambda store: ComponentLifecycle(store, AdapterRegistry.bundled())
        )
        self._background_lock = threading.Lock()
        self._background_runners: dict[str, JobManager] = {}
        self._background_threads: dict[str, threading.Thread] = {}
        self._recovery_lock = threading.Lock()
        self._recovered = False

    def start(self, plan_id: str, confirm_token: str) -> dict[str, Any]:
        """Valida, deduplica e devolve antes de executar aquisição/aplicação."""
        self._ensure_recovered()
        with self._store_factory() as store:
            store.migrate()
            manager = JobManager(store)
            existing = self._job_for_plan(manager, plan_id)
            if existing is not None:
                return self._view(existing)
            metadata = self._lifecycle_factory(store).validate_apply(plan_id, confirm_token)
            job = manager.create(
                _JOB_TYPE,
                params={
                    "planId": plan_id,
                    "adapterId": metadata["adapterId"],
                    "action": metadata["action"],
                    "executor": metadata["executor"],
                    **self._trace_params(metadata),
                },
                priority="interactive",
                created_by="ui",
                constraints={"requiresNetwork": metadata["action"] not in {"uninstall", "stop"}},
            )
            view = self._view(job)
        self._start_background(job.id)
        current = self.get(job.id)
        return current or view

    def get(self, job_id: str) -> dict[str, Any] | None:
        self._ensure_recovered()
        return self._load(job_id)

    def _load(self, job_id: str) -> dict[str, Any] | None:
        with self._store_factory() as store:
            store.migrate()
            job = JobManager(store).get(job_id)
        if job is None or job.type != _JOB_TYPE:
            return None
        return self._view(job)

    def list(self, *, recover: bool = True) -> list[dict[str, Any]]:
        if recover:
            self._ensure_recovered()
        with self._store_factory() as store:
            store.migrate()
            jobs = [job for job in JobManager(store).list_jobs() if job.type == _JOB_TYPE]
        return [self._view(job) for job in reversed(jobs)]

    def cancel(self, job_id: str) -> dict[str, Any]:
        self._ensure_recovered()
        with self._background_lock:
            runner = self._background_runners.get(job_id)
        if runner is not None:
            runner.request_cancel(job_id)
            current = self.get(job_id)
            if current is None:
                raise SteamZeroError("E-API-SCHEMA", detail=f"job inexistente: {job_id}")
            return current
        with self._store_factory() as store:
            store.migrate()
            manager = JobManager(store)
            job = manager.get(job_id)
            if job is None or job.type != _JOB_TYPE:
                raise SteamZeroError("E-API-SCHEMA", detail=f"job inexistente: {job_id}")
            if job.state in {"running", "cancelling"}:
                with _component_worker_slot(store, wait=False) as available:
                    if not available:
                        raise SteamZeroError(
                            "E-TX-LOCKED", detail="Esta tarefa está ativa em outro processo."
                        )
                    cancelled = manager.cancel(job_id)
            else:
                cancelled = manager.cancel(job_id)
            if cancelled.state == "cancelled":
                self._lifecycle_factory(store)._abort_apply(str(cancelled.params["planId"]))
            return self._view(cancelled)

    def retry(self, job_id: str) -> dict[str, Any]:
        self._ensure_recovered()
        with self._store_factory() as store:
            store.migrate()
            manager = JobManager(store)
            previous = manager.get(job_id)
            if previous is None or previous.type != _JOB_TYPE:
                raise SteamZeroError("E-API-SCHEMA", detail=f"job inexistente: {job_id}")
            if previous.state not in {"cancelled", "rolled-back", "rollback-failed"}:
                raise SteamZeroError(
                    "E-API-SCHEMA", detail=f"job não repetível no estado {previous.state}"
                )
            previous_plan_id = str(previous.params["planId"])
            metadata = self._lifecycle_factory(store)._retry_apply(previous_plan_id)
            replacement = manager.create(
                _JOB_TYPE,
                params={
                    "planId": metadata["planId"],
                    "adapterId": metadata["adapterId"],
                    "action": metadata["action"],
                    "executor": metadata["executor"],
                    **self._trace_params(metadata),
                    "retryOfJobId": previous.id,
                    "retryOfPlanId": previous_plan_id,
                },
                priority=previous.priority,
                created_by="ui",
                constraints={
                    **previous.constraints,
                    "requiresNetwork": metadata["action"] not in {"uninstall", "stop"},
                },
                correlation_id=previous.correlation_id,
            )
            view = self._view(replacement)
        self._start_background(replacement.id)
        return self.get(replacement.id) or view

    def recover(self) -> builtins.list[dict[str, Any]]:
        """Reconcilia workers órfãos e retoma apenas confirmações ainda queued."""
        with self._recovery_lock:
            if self._recovered:
                return []
            with (
                self._store_factory() as store,
                _component_worker_slot(store, wait=False) as acquired,
            ):
                if not acquired:
                    return []
                store.migrate()
                manager = JobManager(store)
                lifecycle = self._lifecycle_factory(store)
                lifecycle.recover()
                active = [
                    job
                    for job in manager.list_jobs(states=["running", "cancelling", "interrupted"])
                    if job.type == _JOB_TYPE
                ]
                committed_job_ids = {
                    job.id
                    for job in active
                    if lifecycle._apply_status(str(job.params["planId"])) == "applied"
                }
                resumable_job_ids = {
                    job.id
                    for job in active
                    if job.params.get("adapterId") in {"minecraft-java", "minecraft-bedrock"}
                    and job.params.get("action") == "install"
                    and job.params.get("executor") == "flatpak"
                }
                recovered = manager.recover(
                    job_types={_JOB_TYPE},
                    completed_job_ids=committed_job_ids,
                    resumable_job_ids=resumable_job_ids,
                )
                for job in recovered:
                    if job.state in {"cancelled", "rolled-back", "rollback-failed"}:
                        lifecycle._abort_apply(str(job.params["planId"]))
                queued_ids = [
                    job.id for job in manager.list_jobs(states=["queued"]) if job.type == _JOB_TYPE
                ]
                observed_ids = [job.id for job in recovered]
            self._recovered = True
        for job_id in queued_ids:
            self._start_background(job_id)
        views: builtins.list[dict[str, Any]] = []
        for job_id in dict.fromkeys([*observed_ids, *queued_ids]):
            view = self._load(job_id)
            if view is not None:
                views.append(view)
        return views

    def _ensure_recovered(self) -> None:
        if not self._recovered:
            self.recover()

    def _start_background(self, job_id: str) -> None:
        with self._background_lock:
            existing = self._background_threads.get(job_id)
            if existing is not None and existing.is_alive():
                return
            thread = threading.Thread(
                target=self._run_background,
                args=(job_id,),
                name=f"steamzero-component-{job_id[:8]}",
                daemon=True,
            )
            self._background_threads[job_id] = thread
            thread.start()

    def _run_background(self, job_id: str) -> None:
        with self._store_factory() as store, _component_worker_slot(store, wait=True):
            store.migrate()
            manager = JobManager(store)
            manager.register(_JOB_TYPE, self._handler(self._lifecycle_factory(store)))
            with self._background_lock:
                self._background_runners[job_id] = manager
            try:
                job = manager.get(job_id)
                if job is not None and job.state in {"queued", "paused"}:
                    manager.run(job_id)
            finally:
                with self._background_lock:
                    self._background_runners.pop(job_id, None)
                    self._background_threads.pop(job_id, None)

    @staticmethod
    def _handler(lifecycle: LifecyclePort) -> Callable[[Job, JobContext], dict[str, Any]]:
        def apply_component(job: Job, context: JobContext) -> dict[str, Any]:
            plan_id = str(job.params["planId"])
            adapter_id = str(job.params["adapterId"])
            executor = str(job.params["executor"])
            try:
                context.safepoint()
                context.set_progress("preparing", current=0, total=1, unit="steps")
                snapshot = network_environment_snapshot()
                context.checkpoint(
                    {
                        "kind": "component-diagnostic",
                        "adapterId": adapter_id,
                        "executor": executor,
                        "network": {
                            "phase": "not-observed",
                            "host": None,
                            "dns": "not-observed",
                            "proxy": snapshot["proxy"],
                            "environment": snapshot["environment"],
                        },
                    }
                )

                def transfer_progress(current: int, total: int | None) -> None:
                    context.safepoint()
                    context.set_progress(
                        "downloading",
                        current=current,
                        total=total,
                        unit="bytes",
                        current_item=adapter_id,
                    )

                def flatpak_progress(stage: str, current: int, total: int) -> None:
                    context.safepoint()
                    context.set_progress(
                        stage,
                        current=current,
                        total=total,
                        unit="steps",
                        current_item=adapter_id,
                    )

                def network_diagnostic(diagnostic: dict[str, object]) -> None:
                    context.checkpoint(
                        {
                            "kind": "component-diagnostic",
                            "adapterId": adapter_id,
                            "executor": executor,
                            "network": diagnostic,
                        }
                    )

                with (
                    transfer_observer(
                        progress=transfer_progress,
                        cancel_check=context.safepoint,
                        diagnostic=network_diagnostic,
                    ),
                    flatpak_operation_observer(
                        progress=flatpak_progress,
                        cancel_check=context.safepoint,
                        retry_downloads=adapter_id in {"minecraft-java", "minecraft-bedrock"},
                    ),
                ):
                    legacy_token = job.params.get("confirmToken")
                    if isinstance(legacy_token, str) and legacy_token:
                        result = lifecycle.apply(plan_id, legacy_token)
                    else:
                        result = lifecycle._apply_validated(plan_id)
            except SteamZeroError as exc:
                # Flatpak already restored its deployment in its own journal.
                flatpak_restored = executor == "flatpak" and exc.code in {
                    "E-NET-OFFLINE",
                    "E-NET-TIMEOUT",
                }
                if exc.operation_id and not flatpak_restored:
                    # Jobs own rollback/recovery for the transaction. Preserve
                    # the id before raising so JobManager can reconcile the
                    # same journal and the public task view can link to it.
                    job.operation_id = exc.operation_id
                failure = {
                    "errorCode": exc.code,
                    "detail": str(exc.detail or str(exc))[:240],
                }
                if exc.operation_id:
                    failure["operationId"] = exc.operation_id
                context.checkpoint(
                    {
                        "kind": "component-diagnostic",
                        "adapterId": adapter_id,
                        "executor": executor,
                        "failure": failure,
                    }
                )
                lifecycle._abort_apply(plan_id)
                raise
            except Exception as exc:
                context.checkpoint(
                    {
                        "kind": "component-diagnostic",
                        "adapterId": adapter_id,
                        "executor": executor,
                        "failure": {
                            "errorCode": "E-INTERNAL-UNEXPECTED",
                            "detail": str(exc)[:240],
                        },
                    }
                )
                lifecycle._abort_apply(plan_id)
                raise
            operation_id = result.get("operationId")
            if isinstance(operation_id, str) and operation_id:
                job.operation_id = operation_id
                context.checkpoint({"stage": "applied", "operationId": operation_id})
            context.set_progress("verified", current=1, total=1, unit="steps")
            return result

        return apply_component

    @staticmethod
    def _job_for_plan(manager: JobManager, plan_id: str) -> Job | None:
        matches = [
            job
            for job in manager.list_jobs()
            if job.type == _JOB_TYPE and job.params.get("planId") == plan_id
        ]
        return matches[-1] if matches else None

    @staticmethod
    def _trace_params(metadata: dict[str, str]) -> dict[str, str]:
        """Persist only public artifact identity, version and digest metadata."""
        return {
            key: metadata[key]
            for key in _TRACE_PARAM_KEYS
            if isinstance(metadata.get(key), str) and metadata[key]
        }

    @staticmethod
    def _view(job: Job) -> dict[str, Any]:
        state = {
            "created": "queued",
            "queued": "queued",
            "blocked": "queued",
            "paused": "queued",
            "running": "running",
            "cancelling": "running",
            "failed": "running",
            "rolling-back": "running",
            "interrupted": "running",
            "completed": "succeeded",
            "cancelled": "cancelled",
            "rolled-back": "failed",
            "rollback-failed": "failed",
        }.get(job.state, "failed")
        diagnostics = [
            checkpoint
            for checkpoint in job.checkpoints
            if isinstance(checkpoint, dict) and checkpoint.get("kind") == "component-diagnostic"
        ]
        operation_id = job.operation_id
        if operation_id is None:
            for checkpoint in reversed(diagnostics):
                failure = checkpoint.get("failure")
                if isinstance(failure, dict) and isinstance(
                    identifier := failure.get("operationId"), str
                ):
                    operation_id = identifier
                    break
        return {
            "jobId": job.id,
            "correlationId": job.correlation_id,
            "type": job.type,
            "state": state,
            "rawState": job.state,
            "priority": job.priority,
            "planId": job.params.get("planId"),
            "operationId": operation_id,
            "adapterId": job.params.get("adapterId"),
            "action": job.params.get("action"),
            "executor": job.params.get("executor"),
            "artifact": job.params.get("artifact"),
            "artifactSource": job.params.get("artifactSource"),
            "targetVersion": job.params.get("targetVersion"),
            "sourceRevision": job.params.get("sourceRevision"),
            "artifactDigest": job.params.get("artifactDigest"),
            "retryOfJobId": job.params.get("retryOfJobId"),
            "retryOfPlanId": job.params.get("retryOfPlanId"),
            "progress": job.progress,
            "errorCode": job.error_code,
            "result": job.result,
            "diagnostics": diagnostics,
            "canCancel": job.state in {"queued", "blocked", "paused", "running"},
            "canRetry": job.state in {"cancelled", "rolled-back", "rollback-failed"},
            "createdAt": job.created_at,
            "updatedAt": job.updated_at,
        }
