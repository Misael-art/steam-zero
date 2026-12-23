# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Rede HTTP centralizada, limitada e testável.

Este módulo é a única fronteira autorizada a abrir conexões HTTP(S). Consumidores
declaram hosts permitidos e recebem falhas normalizadas; nenhum consumidor precisa
conhecer ``urllib``. Downloads são publicados pela porta ``core.fs``.
"""

from __future__ import annotations

import email.message
import os
import random
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from types import TracebackType
from typing import IO, Protocol, cast
from urllib.parse import urlsplit

from steamzero.core import fs

_CHUNK = 1 << 20
_USER_AGENT = "SteamZero/0.1"

TransferProgress = Callable[[int, int | None], None]
CancelCheck = Callable[[], None]
TransferDiagnostic = Callable[[dict[str, object]], None]
HttpErrorClassifier = Callable[[int, bytes], str | None]

_RELEVANT_ENVIRONMENT = (
    "ALL_PROXY",
    "FLATPAK_ID",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "SSL_CERT_DIR",
    "SSL_CERT_FILE",
)
_PROXY_SCHEMES = frozenset({"all", "ftp", "http", "https"})


@dataclass(frozen=True)
class _TransferObserver:
    progress: TransferProgress
    cancel_check: CancelCheck
    diagnostic: TransferDiagnostic | None = None


_TRANSFER_OBSERVER: ContextVar[_TransferObserver | None] = ContextVar(
    "steamzero_transfer_observer", default=None
)


@contextmanager
def transfer_observer(
    *,
    progress: TransferProgress,
    cancel_check: CancelCheck,
    diagnostic: TransferDiagnostic | None = None,
) -> Iterator[None]:
    """Liga progresso/cancelamento do chamador à transferência desta thread."""
    token = _TRANSFER_OBSERVER.set(_TransferObserver(progress, cancel_check, diagnostic))
    try:
        yield
    finally:
        _TRANSFER_OBSERVER.reset(token)


@dataclass
class NetworkFailure(Exception):
    """Falha de rede estável, sem incluir segredo, corpo ou URL com query."""

    code: str
    detail: str = ""
    status: int | None = None
    retryable: bool = False
    classification: str | None = None

    def __str__(self) -> str:
        return f"{self.code}: {self.detail}" if self.detail else self.code


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 3
    base_delay_seconds: float = 0.25
    max_delay_seconds: float = 2.0
    jitter_ratio: float = 0.1

    def __post_init__(self) -> None:
        if self.attempts < 1:
            raise ValueError("attempts deve ser >= 1")
        if self.base_delay_seconds < 0 or self.max_delay_seconds < 0:
            raise ValueError("delays não podem ser negativos")
        if not 0 <= self.jitter_ratio <= 1:
            raise ValueError("jitter_ratio deve estar entre 0 e 1")

    def delay_for(self, retry_index: int, *, random_value: float) -> float:
        raw = min(self.max_delay_seconds, self.base_delay_seconds * (2.0**retry_index))
        jitter = raw * self.jitter_ratio * ((random_value * 2.0) - 1.0)
        return max(0.0, raw + jitter)


@dataclass(frozen=True)
class NetworkPolicy:
    allowed_hosts: frozenset[str]
    timeout_seconds: float = 30.0
    max_bytes: int = 32 * 1024 * 1024
    retry: RetryPolicy = field(default_factory=RetryPolicy)
    allow_http_loopback: bool = False

    def __post_init__(self) -> None:
        if not self.allowed_hosts:
            raise ValueError("allowed_hosts não pode ser vazio")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout deve ser positivo")
        if self.max_bytes <= 0:
            raise ValueError("max_bytes deve ser positivo")


class CancellationToken:
    """Token thread-safe que permite cancelar espera, retry e download."""

    def __init__(self) -> None:
        self._event = threading.Event()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        self._event.set()

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise NetworkFailure("E-NET-CANCELLED", "operação cancelada")


class ResponsePort(Protocol):
    headers: Mapping[str, str] | email.message.Message

    def read(self, size: int = -1) -> bytes: ...
    def geturl(self) -> str: ...
    def __enter__(self) -> ResponsePort: ...
    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool | None: ...


class TransportPort(Protocol):
    def __call__(
        self, request: urllib.request.Request, timeout: float
    ) -> AbstractContextManager[ResponsePort]: ...


@dataclass(frozen=True)
class HttpResult:
    url: str
    status: int
    headers: Mapping[str, str]
    body: bytes


class TokenBucket:
    """Rate limit em memória limitada, com relógio e espera injetáveis."""

    def __init__(
        self,
        *,
        rate_per_second: float,
        burst: int = 1,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if rate_per_second <= 0 or burst < 1:
            raise ValueError("rate e burst devem ser positivos")
        self._rate = rate_per_second
        self._burst = float(burst)
        self._tokens = float(burst)
        self._updated = clock()
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()

    def acquire(self, cancel: CancellationToken | None = None) -> None:
        while True:
            if cancel is not None:
                cancel.raise_if_cancelled()
            with self._lock:
                now = self._clock()
                elapsed = max(0.0, now - self._updated)
                self._tokens = min(self._burst, self._tokens + elapsed * self._rate)
                self._updated = now
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return
                wait = (1.0 - self._tokens) / self._rate
            self._sleep(wait)


def _default_transport(
    request: urllib.request.Request, timeout: float
) -> AbstractContextManager[ResponsePort]:
    # ``urllib`` usa o contexto TLS verificado do sistema (hostname + CAs).
    response = urllib.request.urlopen(request, timeout=timeout)  # noqa: S310
    return cast(AbstractContextManager[ResponsePort], response)


class HttpClient:
    """Cliente síncrono seguro. Instâncias não guardam cookies nem credenciais."""

    def __init__(
        self,
        *,
        transport: TransportPort = _default_transport,
        sleep: Callable[[float], None] = time.sleep,
        random_fn: Callable[[], float] = random.random,
        limiter: TokenBucket | None = None,
    ) -> None:
        self._transport = transport
        self._sleep = sleep
        self._random = random_fn
        self._limiter = limiter

    def get(
        self,
        url: str,
        *,
        policy: NetworkPolicy,
        headers: Mapping[str, str] | None = None,
        cancel: CancellationToken | None = None,
        http_error_classifier: HttpErrorClassifier | None = None,
    ) -> HttpResult:
        once = replace(policy, retry=RetryPolicy(attempts=1))
        for attempt in range(policy.retry.attempts):
            try:
                with self.open(
                    url,
                    policy=once,
                    headers=headers,
                    cancel=cancel,
                    http_error_classifier=http_error_classifier,
                ) as response:
                    try:
                        body = _read_limited(response, policy.max_bytes, cancel)
                    except HTTPException as exc:
                        raise NetworkFailure(
                            "E-NET-OFFLINE", "resposta interrompida", retryable=True
                        ) from exc
                    return HttpResult(
                        url=_response_url(response, url),
                        status=int(getattr(response, "status", 200)),
                        headers=dict(_response_headers(response).items()),
                        body=body,
                    )
            except NetworkFailure as exc:
                if not exc.retryable or attempt + 1 == policy.retry.attempts:
                    raise
            if cancel is not None:
                cancel.raise_if_cancelled()
            self._sleep(policy.retry.delay_for(attempt, random_value=self._random()))
        raise AssertionError("retry loop sem resultado")  # pragma: no cover

    @contextmanager
    def open(
        self,
        url: str,
        *,
        policy: NetworkPolicy,
        headers: Mapping[str, str] | None = None,
        cancel: CancellationToken | None = None,
        http_error_classifier: HttpErrorClassifier | None = None,
    ) -> Iterator[ResponsePort]:
        _validate_url(url, policy)
        merged_headers = {"User-Agent": _USER_AGENT, **dict(headers or {})}
        request = urllib.request.Request(url, headers=merged_headers)  # noqa: S310
        for attempt in range(policy.retry.attempts):
            if cancel is not None:
                cancel.raise_if_cancelled()
            if self._limiter is not None:
                self._limiter.acquire(cancel)
            handed_off = False
            try:
                with self._transport(request, policy.timeout_seconds) as response:
                    _validate_url(_response_url(response, url), policy, redirect=True)
                    _validate_declared_size(response, policy.max_bytes)
                    handed_off = True
                    yield response
                    return
            except NetworkFailure:
                raise
            except urllib.error.HTTPError as exc:
                retryable = exc.code in {408, 425, 429, 500, 502, 503, 504}
                classification = None
                if http_error_classifier is not None:
                    limit = min(policy.max_bytes, 256 * 1024)
                    try:
                        body = exc.read(limit + 1)
                    except OSError:
                        body = b""
                    if len(body) <= limit:
                        candidate = http_error_classifier(int(exc.code), body)
                        if (
                            candidate
                            and len(candidate) <= 64
                            and all(
                                char.isascii() and (char.islower() or char.isdigit() or char == "-")
                                for char in candidate
                            )
                        ):
                            classification = candidate
                failure = NetworkFailure(
                    "E-NET-HTTP",
                    f"HTTP {exc.code}",
                    status=exc.code,
                    retryable=retryable,
                    classification=classification,
                )
                exc.close()
            except TimeoutError as exc:
                failure = NetworkFailure("E-NET-TIMEOUT", "tempo limite excedido", retryable=True)
                failure.__cause__ = exc
            except (OSError, urllib.error.URLError) as exc:
                failure = NetworkFailure("E-NET-OFFLINE", "conexão indisponível", retryable=True)
                failure.__cause__ = exc
            # A caller that already received the stream owns its consumption.
            # Only a complete new operation can safely retry a failed body.
            if handed_off or not failure.retryable or attempt + 1 >= policy.retry.attempts:
                raise failure
            if cancel is not None:
                cancel.raise_if_cancelled()
            delay = policy.retry.delay_for(attempt, random_value=self._random())
            self._sleep(delay)
        raise AssertionError("retry loop sem resultado")  # pragma: no cover

    def download(
        self,
        url: str,
        destination: Path,
        *,
        policy: NetworkPolicy,
        headers: Mapping[str, str] | None = None,
        cancel: CancellationToken | None = None,
    ) -> int:
        with self.open(url, policy=policy, headers=headers, cancel=cancel) as response:
            reader = _CancelableReader(response, cancel)
            try:
                return fs.write_stream_atomic(
                    destination, cast(IO[bytes], reader), max_bytes=policy.max_bytes
                )
            except NetworkFailure:
                raise
            except Exception as exc:
                if getattr(exc, "code", "") == "E-CONTENT-LIMIT":
                    raise NetworkFailure(
                        "E-NET-CONTENT-LIMIT", "download excedeu o limite"
                    ) from exc
                raise

    def download_resumable(
        self,
        url: str,
        stage: Path,
        *,
        size: int,
        policy: NetworkPolicy,
        cancel: CancellationToken | None = None,
    ) -> None:
        """Download to a locked stage keyed by content identity. The caller verifies its digest."""
        if not 0 < size <= policy.max_bytes:
            raise NetworkFailure("E-NET-CONTENT-LIMIT", "tamanho de download inválido")
        once = replace(policy, retry=RetryPolicy(attempts=1))
        observer = _TRANSFER_OBSERVER.get()
        with fs.download_stage(stage) as target:
            for attempt in range(policy.retry.attempts):
                if cancel is not None:
                    cancel.raise_if_cancelled()
                if observer is not None:
                    observer.cancel_check()
                offset = target.seek(0, os.SEEK_END)
                if offset > size:
                    target.seek(0)
                    target.truncate()
                    offset = 0
                if offset == size:
                    if observer is not None:
                        observer.progress(size, size)
                    return
                try:
                    self._download_range(url, target, offset, size, once, cancel)
                    return
                except NetworkFailure as exc:
                    if not exc.retryable or attempt + 1 == policy.retry.attempts:
                        raise
                self._sleep(policy.retry.delay_for(attempt, random_value=self._random()))

    def _download_range(
        self,
        url: str,
        target: IO[bytes],
        offset: int,
        size: int,
        policy: NetworkPolicy,
        cancel: CancellationToken | None,
    ) -> None:
        headers = {"Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        observer = _TRANSFER_OBSERVER.get()
        try:
            with self.open(url, policy=policy, headers=headers, cancel=cancel) as response:
                offset = _resume_offset(response, offset, size)
                if observer is not None:
                    observer.cancel_check()
                target.seek(offset)
                if offset == 0:
                    target.truncate()
                if observer is not None:
                    observer.progress(offset, size)
                reader = _CancelableReader(response, cancel)
                while offset < size:
                    if observer is not None:
                        observer.cancel_check()
                    chunk = reader.read(min(_CHUNK, size - offset))
                    if not chunk:
                        raise NetworkFailure(
                            "E-NET-OFFLINE", "download interrompido", retryable=True
                        )
                    length = len(chunk)
                    if length > size - offset:
                        raise NetworkFailure("E-NET-CONTENT-LIMIT", "download excedeu o tamanho")
                    if target.write(chunk) != length:
                        raise OSError("gravação incompleta do download")
                    offset += length
                    if observer is not None:
                        observer.progress(offset, size)
                if observer is not None:
                    observer.cancel_check()
                if reader.read(1):
                    raise NetworkFailure("E-NET-CONTENT-LIMIT", "download excedeu o tamanho")
        except HTTPException as exc:
            raise NetworkFailure("E-NET-OFFLINE", "download interrompido", retryable=True) from exc


def fetch_bytes(
    url: str,
    *,
    max_bytes: int,
    timeout_seconds: float = 30.0,
    headers: Mapping[str, str] | None = None,
    allowed_redirect_hosts: Collection[str] = (),
    retry: RetryPolicy | None = None,
    cancel: CancellationToken | None = None,
    client: HttpClient | None = None,
    http_error_classifier: HttpErrorClassifier | None = None,
) -> bytes:
    """Atalho seguro para adapters síncronos que precisam do corpo em memória."""
    host = (urlsplit(url).hostname or "").casefold().rstrip(".")
    allowed = frozenset({host, *allowed_redirect_hosts})
    policy = NetworkPolicy(
        allowed_hosts=allowed,
        timeout_seconds=timeout_seconds,
        max_bytes=max_bytes,
        retry=retry or RetryPolicy(attempts=1),
    )
    observer = _TRANSFER_OBSERVER.get()
    if observer is not None and observer.diagnostic is not None:
        observer.diagnostic(_network_diagnostic(host=host, phase="starting", dns="unknown"))
    try:
        body = (
            (client or HttpClient())
            .get(
                url,
                policy=policy,
                headers=headers,
                cancel=cancel,
                http_error_classifier=http_error_classifier,
            )
            .body
        )
    except NetworkFailure as exc:
        if observer is not None and observer.diagnostic is not None:
            observer.diagnostic(
                _network_diagnostic(
                    host=host,
                    phase="failed",
                    dns="failed" if _caused_by_dns_failure(exc) else "unknown",
                    error_code=exc.code,
                )
            )
        raise
    if observer is not None and observer.diagnostic is not None:
        observer.diagnostic(_network_diagnostic(host=host, phase="completed", dns="resolved"))
    return body


def post_loopback_json(port: int, path: str, body: bytes, headers: Mapping[str, str]) -> int:
    """Send a small local IPC request directly, with no proxies or redirects."""
    if not 1 <= port <= 65535 or not path.startswith("/"):
        return 0
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request(
            "POST",
            path,
            body=body,
            headers={**headers, "Content-Type": "application/json", "Connection": "close"},
        )
        response = connection.getresponse()
        response.read(512)
        return response.status
    except (OSError, ValueError, HTTPException):
        return 0
    finally:
        connection.close()


def get_loopback_json(
    port: int, path: str, *, max_bytes: int, timeout_seconds: float
) -> bytes | None:
    """Read a bounded local response directly, without proxies or redirects."""
    if not 1 <= port <= 65535 or not path.startswith("/") or path.startswith("//"):
        return None
    connection = HTTPConnection("127.0.0.1", port, timeout=timeout_seconds)
    try:
        connection.request(
            "GET", path, headers={"Accept": "application/json", "Connection": "close"}
        )
        with connection.getresponse() as response:
            if not 200 <= response.status < 300:
                return None
            body = response.read(max_bytes + 1)
            return body if len(body) <= max_bytes else None
    except (OSError, ValueError, HTTPException):
        return None
    finally:
        connection.close()


def network_environment_snapshot() -> dict[str, object]:
    """Expõe somente presença/configuração útil, nunca valores do ambiente."""
    proxies = urllib.request.getproxies()
    schemes = sorted(
        {str(name).casefold() for name in proxies if str(name).casefold() in _PROXY_SCHEMES}
    )
    return {
        "proxy": {"configured": bool(schemes), "schemes": schemes},
        "environment": {
            "sandboxed": "FLATPAK_ID" in os.environ or Path("/.flatpak-info").is_file(),
            "variables": [name for name in _RELEVANT_ENVIRONMENT if name in os.environ],
        },
    }


def _network_diagnostic(
    *,
    host: str,
    phase: str,
    dns: str,
    error_code: str | None = None,
) -> dict[str, object]:
    snapshot = network_environment_snapshot()
    diagnostic: dict[str, object] = {
        "phase": phase,
        "host": host,
        "dns": dns,
        "proxy": snapshot["proxy"],
        "environment": snapshot["environment"],
    }
    if error_code is not None:
        diagnostic["errorCode"] = error_code
    return diagnostic


def _caused_by_dns_failure(failure: NetworkFailure) -> bool:
    current: object | None = failure.__cause__
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, socket.gaierror):
            return True
        if isinstance(current, urllib.error.URLError):
            current = current.reason
        elif isinstance(current, BaseException):
            current = current.__cause__ or current.__context__
        else:
            current = None
    return False


class _CancelableReader:
    def __init__(self, source: ResponsePort, cancel: CancellationToken | None) -> None:
        self._source = source
        self._cancel = cancel

    def read(self, size: int = -1) -> bytes:
        if self._cancel is not None:
            self._cancel.raise_if_cancelled()
        return self._source.read(size)


def _validate_url(url: str, policy: NetworkPolicy, *, redirect: bool = False) -> None:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").casefold().rstrip(".")
    scheme_ok = parsed.scheme.casefold() == "https"
    loopback_http = (
        policy.allow_http_loopback
        and parsed.scheme.casefold() == "http"
        and host in {"127.0.0.1", "::1", "localhost"}
    )
    if not scheme_ok and not loopback_http:
        code = "E-NET-REDIRECT-DENIED" if redirect else "E-NET-INSECURE-URL"
        raise NetworkFailure(code, "somente HTTPS é permitido")
    if parsed.username is not None or parsed.password is not None:
        raise NetworkFailure("E-NET-INSECURE-URL", "userinfo em URL é proibido")
    if host not in {item.casefold().rstrip(".") for item in policy.allowed_hosts}:
        code = "E-NET-REDIRECT-DENIED" if redirect else "E-NET-HOST-DENIED"
        raise NetworkFailure(code, f"host não permitido: {host}")


def _response_url(response: ResponsePort, requested_url: str) -> str:
    getter = getattr(response, "geturl", None)
    if not callable(getter):
        return requested_url
    value = getter()
    return value if isinstance(value, str) and value else requested_url


def _validate_declared_size(response: ResponsePort, max_bytes: int) -> int | None:
    declared = next(
        (
            value
            for key, value in _response_headers(response).items()
            if key.casefold() == "content-length"
        ),
        None,
    )
    if declared is None:
        return None
    try:
        value = int(declared)
    except ValueError as exc:
        raise NetworkFailure("E-NET-CONTENT-LIMIT", "Content-Length inválido") from exc
    if value < 0 or value > max_bytes:
        raise NetworkFailure("E-NET-CONTENT-LIMIT", "conteúdo declarado excede o limite")
    return value


def _response_headers(response: ResponsePort) -> Mapping[str, str]:
    headers = getattr(response, "headers", None)
    if isinstance(headers, email.message.Message):
        return dict(headers.items())
    return headers if isinstance(headers, Mapping) else {}


def _resume_offset(response: ResponsePort, offset: int, size: int) -> int:
    headers = {key.casefold(): value for key, value in _response_headers(response).items()}
    status = getattr(response, "status", 200)
    if headers.get("content-encoding", "identity").casefold() != "identity":
        raise NetworkFailure("E-NET-HTTP", "codificação inesperada no download")
    if status == 200 and "content-range" not in headers:
        start = 0
    elif (
        status == 206
        and offset
        and headers.get("content-range") == (f"bytes {offset}-{size - 1}/{size}")
    ):
        start = offset
    else:
        raise NetworkFailure("E-NET-HTTP", "faixa inesperada no download", status=status)
    if "content-length" in headers and headers["content-length"].strip() != str(size - start):
        raise NetworkFailure("E-NET-HTTP", "comprimento inesperado no download", status=status)
    return start


def _read_limited(
    response: ResponsePort, max_bytes: int, cancel: CancellationToken | None
) -> bytes:
    chunks: list[bytes] = []
    received = 0
    observer = _TRANSFER_OBSERVER.get()
    total = _validate_declared_size(response, max_bytes)
    if observer is not None:
        observer.cancel_check()
        observer.progress(0, total)
    while True:
        if cancel is not None:
            cancel.raise_if_cancelled()
        if observer is not None:
            observer.cancel_check()
        chunk = response.read(min(_CHUNK, max_bytes + 1 - received))
        if not chunk:
            if total is not None and received < total:
                raise NetworkFailure("E-NET-OFFLINE", "resposta interrompida", retryable=True)
            if total is not None and received > total:
                raise NetworkFailure("E-NET-HTTP", "resposta excedeu o tamanho declarado")
            return b"".join(chunks)
        received += len(chunk)
        if received > max_bytes:
            raise NetworkFailure("E-NET-CONTENT-LIMIT", "download excedeu o limite")
        chunks.append(chunk)
        if observer is not None:
            observer.progress(received, total)


@dataclass
class FakeResponse:
    """Resposta fake determinística para testes e adapters offline."""

    body: bytes
    url: str
    status: int = 200
    headers: dict[str, str] = field(default_factory=dict)
    chunk_size: int | None = None
    _offset: int = field(default=0, init=False)

    def read(self, size: int = -1) -> bytes:
        if self._offset >= len(self.body):
            return b""
        limit = size if size >= 0 else len(self.body)
        if self.chunk_size is not None:
            limit = min(limit, self.chunk_size)
        result = self.body[self._offset : self._offset + limit]
        self._offset += len(result)
        return result

    def geturl(self) -> str:
        return self.url

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        return None


class FakeTransport:
    """Fila finita de respostas/exceções; registra requisições sem rede."""

    def __init__(self, outcomes: Collection[ResponsePort | BaseException]) -> None:
        self._outcomes = list(outcomes)
        self.requests: list[tuple[str, float, Mapping[str, str]]] = []

    def __call__(
        self, request: urllib.request.Request, timeout: float
    ) -> AbstractContextManager[ResponsePort]:
        self.requests.append((request.full_url, timeout, dict(request.header_items())))
        if not self._outcomes:
            raise AssertionError("fake transport sem resposta")
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return cast(AbstractContextManager[ResponsePort], outcome)
