from __future__ import annotations

import io
import json
import socket
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlunsplit

import pytest

from steamzero.core import net
from steamzero.core.net import (
    CancellationToken,
    FakeResponse,
    FakeTransport,
    HttpClient,
    NetworkFailure,
    NetworkPolicy,
    RetryPolicy,
    TokenBucket,
)


def policy(**changes: object) -> NetworkPolicy:
    values: dict[str, object] = {
        "allowed_hosts": frozenset({"downloads.example"}),
        "timeout_seconds": 7.0,
        "max_bytes": 8,
        "retry": RetryPolicy(attempts=1, jitter_ratio=0),
    }
    values.update(changes)
    return NetworkPolicy(**values)  # type: ignore[arg-type]


def test_http_client_validates_policy_and_returns_bounded_body() -> None:
    transport = FakeTransport(
        [FakeResponse(b"payload", "https://downloads.example/file", headers={"X-Test": "1"})]
    )
    result = HttpClient(transport=transport).get(
        "https://downloads.example/file", policy=policy(), headers={"Accept": "x/test"}
    )

    assert result.body == b"payload"
    assert result.status == 200
    assert transport.requests[0][1] == 7.0
    assert transport.requests[0][2]["Accept"] == "x/test"


def test_transfer_observer_reports_declared_bytes_for_each_chunk() -> None:
    progress: list[tuple[int, int | None]] = []
    cancel_checks = 0

    def check_cancelled() -> None:
        nonlocal cancel_checks
        cancel_checks += 1

    response = FakeResponse(
        b"payload",
        "https://downloads.example/file",
        headers={"Content-Length": "7"},
        chunk_size=2,
    )
    with net.transfer_observer(
        progress=lambda current, total: progress.append((current, total)),
        cancel_check=check_cancelled,
    ):
        result = HttpClient(transport=FakeTransport([response])).get(
            "https://downloads.example/file", policy=policy()
        )

    assert result.body == b"payload"
    assert progress == [(0, 7), (2, 7), (4, 7), (6, 7), (7, 7)]
    assert cancel_checks >= len(progress)


def test_transfer_observer_reports_sanitized_network_diagnostics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    diagnostics: list[dict[str, object]] = []
    proxy_secret = "proxy-user:proxy-password"
    environment_secret = "environment-password"
    query_secret = "download-token"
    for name in (
        "ALL_PROXY",
        "FLATPAK_ID",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "NO_PROXY",
        "SSL_CERT_DIR",
        "SSL_CERT_FILE",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(
        net.urllib.request,
        "getproxies",
        lambda: {
            "http": f"http://{proxy_secret}@proxy.example:8080",
            "https": f"https://{proxy_secret}@proxy.example:8443",
        },
    )
    monkeypatch.setenv("HTTPS_PROXY", f"https://{environment_secret}@proxy.example")
    monkeypatch.setenv("SSL_CERT_FILE", f"/certificate/{environment_secret}.pem")

    with net.transfer_observer(
        progress=lambda _current, _total: None,
        cancel_check=lambda: None,
        diagnostic=diagnostics.append,
    ):
        body = net.fetch_bytes(
            f"https://downloads.example/artifact?token={query_secret}",
            max_bytes=8,
            client=HttpClient(
                transport=FakeTransport([FakeResponse(b"ok", "https://downloads.example/artifact")])
            ),
        )

    assert body == b"ok"
    assert [item["phase"] for item in diagnostics] == ["starting", "completed"]
    assert diagnostics[-1]["host"] == "downloads.example"
    assert diagnostics[-1]["dns"] == "resolved"
    assert diagnostics[-1]["proxy"] == {
        "configured": True,
        "schemes": ["http", "https"],
    }
    assert diagnostics[-1]["environment"] == {
        "sandboxed": False,
        "variables": ["HTTPS_PROXY", "SSL_CERT_FILE"],
    }
    serialized = json.dumps(diagnostics, sort_keys=True)
    assert proxy_secret not in serialized
    assert environment_secret not in serialized
    assert query_secret not in serialized
    assert "/artifact" not in serialized


def test_transfer_observer_distinguishes_dns_failure_from_generic_offline() -> None:
    diagnostics: list[dict[str, object]] = []
    failure = urllib.error.URLError(socket.gaierror(-2, "name lookup failed"))

    with (
        net.transfer_observer(
            progress=lambda _current, _total: None,
            cancel_check=lambda: None,
            diagnostic=diagnostics.append,
        ),
        pytest.raises(NetworkFailure, match="E-NET-OFFLINE"),
    ):
        net.fetch_bytes(
            "https://downloads.example/artifact",
            max_bytes=8,
            client=HttpClient(transport=FakeTransport([failure])),
        )

    assert diagnostics[-1] == {
        "phase": "failed",
        "host": "downloads.example",
        "dns": "failed",
        "proxy": diagnostics[0]["proxy"],
        "environment": diagnostics[0]["environment"],
        "errorCode": "E-NET-OFFLINE",
    }


@pytest.mark.parametrize(
    ("url", "code"),
    [
        ("http://downloads.example/file", "E-NET-INSECURE-URL"),
        ("https://denied.example/file", "E-NET-HOST-DENIED"),
        pytest.param(
            urlunsplit(("https", "user:secret@downloads.example", "/file", "", "")),
            "E-NET-INSECURE-URL",
            id="embedded-credentials",
        ),
    ],
)
def test_http_client_rejects_unsafe_initial_urls(url: str, code: str) -> None:
    with pytest.raises(NetworkFailure, match=code):
        HttpClient(transport=FakeTransport([])).get(url, policy=policy())


def test_http_client_rejects_unsafe_redirect_and_declared_size() -> None:
    redirected = FakeResponse(b"x", "https://other.example/file")
    with pytest.raises(NetworkFailure, match="E-NET-REDIRECT-DENIED"):
        HttpClient(transport=FakeTransport([redirected])).get(
            "https://downloads.example/file", policy=policy()
        )

    oversized = FakeResponse(
        b"x", "https://downloads.example/file", headers={"Content-Length": "9"}
    )
    with pytest.raises(NetworkFailure, match="E-NET-CONTENT-LIMIT"):
        HttpClient(transport=FakeTransport([oversized])).get(
            "https://downloads.example/file", policy=policy()
        )


def test_http_client_enforces_streamed_size_without_content_length() -> None:
    response = FakeResponse(b"123456789", "https://downloads.example/file", chunk_size=3)
    with pytest.raises(NetworkFailure, match="E-NET-CONTENT-LIMIT"):
        HttpClient(transport=FakeTransport([response])).get(
            "https://downloads.example/file", policy=policy()
        )


def test_retry_uses_backoff_only_for_retryable_failures() -> None:
    transport = FakeTransport(
        [
            urllib.error.URLError("offline"),
            FakeResponse(b"ok", "https://downloads.example/file"),
        ]
    )
    sleeps: list[float] = []
    client = HttpClient(transport=transport, sleep=sleeps.append, random_fn=lambda: 0.5)
    result = client.get(
        "https://downloads.example/file",
        policy=policy(retry=RetryPolicy(attempts=2, base_delay_seconds=0.5, jitter_ratio=0)),
    )

    assert result.body == b"ok"
    assert sleeps == [0.5]
    assert len(transport.requests) == 2


def test_get_retries_a_real_connection_that_closes_mid_body() -> None:
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            received.append(self.path)
            self.send_response(200)
            self.send_header("content-length", "7")
            self.end_headers()
            self.wfile.write(b"pay" if len(received) == 1 else b"payload")

        def log_message(self, _format: str, *_args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        try:
            result = HttpClient().get(
                f"http://127.0.0.1:{server.server_port}/manifest",
                policy=policy(
                    allowed_hosts=frozenset({"127.0.0.1"}),
                    allow_http_loopback=True,
                    retry=RetryPolicy(attempts=2, base_delay_seconds=0),
                ),
            )
        finally:
            server.shutdown()
            worker.join(timeout=1)
    assert result.body == b"payload"
    assert received == ["/manifest", "/manifest"]


def test_open_does_not_retry_a_consumer_that_already_has_the_stream() -> None:
    url = "https://downloads.example/file"
    transport = FakeTransport([FakeResponse(b"payload", url)])
    with (
        pytest.raises(NetworkFailure, match="E-NET-TIMEOUT"),
        HttpClient(transport=transport).open(url, policy=policy(retry=RetryPolicy(attempts=2))),
    ):
        raise TimeoutError
    assert len(transport.requests) == 1


def test_http_status_is_normalized_and_not_retried_when_terminal() -> None:
    error = urllib.error.HTTPError("https://downloads.example/file", 404, "not found", {}, None)
    with pytest.raises(NetworkFailure) as raised:
        HttpClient(transport=FakeTransport([error])).get(
            "https://downloads.example/file",
            policy=policy(retry=RetryPolicy(attempts=3)),
        )
    assert raised.value.status == 404
    assert raised.value.retryable is False


def test_http_error_exposes_only_sanitized_classification() -> None:
    error = urllib.error.HTTPError(
        "https://downloads.example/file?secret=value",
        403,
        "forbidden",
        {},
        io.BytesIO(b"Erreur de login: private-account"),
    )
    with pytest.raises(NetworkFailure) as raised:
        HttpClient(transport=FakeTransport([error])).get(
            "https://downloads.example/file",
            policy=policy(max_bytes=128),
            http_error_classifier=lambda _status, body: (
                "credential-rejected" if b"login" in body else None
            ),
        )

    assert raised.value.classification == "credential-rejected"
    assert "private-account" not in str(raised.value)
    assert "secret=value" not in str(raised.value)


def test_cancellation_stops_before_transport() -> None:
    cancel = CancellationToken()
    cancel.cancel()
    transport = FakeTransport([])
    with pytest.raises(NetworkFailure, match="E-NET-CANCELLED"):
        HttpClient(transport=transport).get(
            "https://downloads.example/file", policy=policy(), cancel=cancel
        )
    assert transport.requests == []


def test_download_publishes_atomically_and_cancellation_leaves_no_file(tmp_path: Path) -> None:
    destination = tmp_path / "artifact.bin"
    client = HttpClient(
        transport=FakeTransport(
            [FakeResponse(b"content", "https://downloads.example/file", chunk_size=2)]
        )
    )
    assert client.download("https://downloads.example/file", destination, policy=policy()) == 7
    assert destination.read_bytes() == b"content"

    cancel = CancellationToken()

    class CancellingResponse(FakeResponse):
        def read(self, size: int = -1) -> bytes:
            data = super().read(size)
            cancel.cancel()
            return data

    cancelled_destination = tmp_path / "cancelled.bin"
    cancelling = HttpClient(
        transport=FakeTransport(
            [CancellingResponse(b"content", "https://downloads.example/file", chunk_size=2)]
        )
    )
    with pytest.raises(NetworkFailure, match="E-NET-CANCELLED"):
        cancelling.download(
            "https://downloads.example/file",
            cancelled_destination,
            policy=policy(),
            cancel=cancel,
        )
    assert not cancelled_destination.exists()


def test_resumable_download_reopens_at_the_last_persisted_byte(tmp_path: Path) -> None:
    target = tmp_path / "download.partial"
    url = "https://downloads.example/file"
    first = FakeTransport([FakeResponse(b"abc", url, headers={"Content-Length": "8"})])
    with pytest.raises(NetworkFailure, match="download interrompido"):
        HttpClient(transport=first).download_resumable(url, target, size=8, policy=policy())
    assert target.read_bytes() == b"abc"

    second = FakeTransport(
        [
            FakeResponse(
                b"defgh",
                url,
                status=206,
                headers={"Content-Range": "bytes 3-7/8", "Content-Length": "5"},
            )
        ]
    )
    progress = []
    with net.transfer_observer(
        progress=lambda current, total: progress.append((current, total)),
        cancel_check=lambda: None,
    ):
        HttpClient(transport=second).download_resumable(url, target, size=8, policy=policy())
    assert progress == [(3, 8), (8, 8)]
    assert second.requests[0][2]["Range"] == "bytes=3-"
    assert target.read_bytes() == b"abcdefgh"


def test_resumable_download_rejects_bad_range_and_can_restart_safely(tmp_path: Path) -> None:
    target = tmp_path / "download.partial"
    target.write_bytes(b"old")
    target.chmod(0o600)
    url = "https://downloads.example/file"
    cancelled = net.CancellationToken()
    cancelled.cancel()
    unused = FakeTransport([])
    with (
        net.transfer_observer(progress=lambda *_: None, cancel_check=cancelled.raise_if_cancelled),
        pytest.raises(NetworkFailure, match="operação cancelada"),
    ):
        HttpClient(transport=unused).download_resumable(url, target, size=8, policy=policy())
    assert not unused.requests and target.read_bytes() == b"old"

    broken = FakeTransport(
        [FakeResponse(b"abcdefgh", url, status=206, headers={"Content-Range": "bytes 0-7/8"})]
    )
    with pytest.raises(NetworkFailure, match="faixa inesperada"):
        HttpClient(transport=broken).download_resumable(url, target, size=8, policy=policy())
    assert target.read_bytes() == b"old"
    full = FakeTransport([FakeResponse(b"really!!", url, headers={"Content-Length": "8"})])
    progress = []
    with net.transfer_observer(
        progress=lambda current, total: progress.append((current, total)),
        cancel_check=lambda: None,
    ):
        HttpClient(transport=full).download_resumable(url, target, size=8, policy=policy())
    assert progress == [(0, 8), (8, 8)]
    assert full.requests[0][2]["Range"] == "bytes=3-"
    assert target.read_bytes() == b"really!!"


def test_token_bucket_waits_for_capacity_and_honors_cancellation() -> None:
    now = [0.0]
    sleeps: list[float] = []

    def advance(delay: float) -> None:
        sleeps.append(delay)
        now[0] += delay

    bucket = TokenBucket(rate_per_second=2.0, burst=1, clock=lambda: now[0], sleep=advance)
    bucket.acquire()
    bucket.acquire()
    assert sleeps == [0.5]

    cancel = CancellationToken()
    cancel.cancel()
    with pytest.raises(NetworkFailure, match="E-NET-CANCELLED"):
        bucket.acquire(cancel)


def test_loopback_http_is_explicitly_opt_in() -> None:
    response = FakeResponse(b"ok", "http://127.0.0.1:8080/health")
    result = HttpClient(transport=FakeTransport([response])).get(
        "http://127.0.0.1:8080/health",
        policy=NetworkPolicy(
            allowed_hosts=frozenset({"127.0.0.1"}),
            allow_http_loopback=True,
            retry=RetryPolicy(attempts=1),
        ),
    )
    assert result.body == b"ok"
