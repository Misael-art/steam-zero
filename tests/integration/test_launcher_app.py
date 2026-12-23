# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Contrato do processo do AURA Launcher: o que serve à UI e o que aceita dela."""

from __future__ import annotations

import http.client
import json
import os
import socket
import stat
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import pytest

from steamzero.adapters.launcher_catalog import catalog_games, catalog_summary
from steamzero.adapters.launcher_receipt import spawn_receipt
from steamzero.adapters.launcher_ui import LauncherBridge
from steamzero.adapters.session_overlay import SessionOverlayAdapter
from steamzero.core import paths
from steamzero.launcher.app import build_sections, build_titles, main
from steamzero.launcher.launch import CONTEXT_OWNER
from steamzero.launcher.navigation import HomeSection


def _wayland_listener(path: Path) -> socket.socket:
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(path))
    listener.listen(2)
    return listener


def _get(url: str, token: str) -> dict:
    # URL vem do endereço que a própria ponte devolveu, em loopback.
    request = urllib.request.Request(url, headers={"X-SteamZero-Token": token})  # noqa: S310
    with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
        return json.loads(response.read())


def test_model_keeps_cinema_metadata_for_details_and_search(tmp_path: Path) -> None:
    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: None,
        titles={"game": "Game"},
        metadata={
            "game": {
                "fanartUrl": "file:///managed/fanart.png",
                "screenshotUrls": ["file:///managed/shot.png"],
                "genres": ["Action"],
            }
        },
    )
    model = bridge.model()
    item = model["sections"][0]["items"][0]
    assert item["fanartUrl"] == "file:///managed/fanart.png"
    assert item["screenshotUrls"] == ["file:///managed/shot.png"]
    assert bridge.search("game")["games"][0]["fanartUrl"] == "file:///managed/fanart.png"


def test_keep_alive_model_connection_does_not_block_cinema_or_session(tmp_path: Path) -> None:
    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: None,
    )
    with bridge.serving() as base:
        address = urllib.parse.urlsplit(base)
        first = http.client.HTTPConnection(address.hostname, address.port, timeout=2)
        second = http.client.HTTPConnection(address.hostname, address.port, timeout=2)
        headers = {"X-SteamZero-Token": bridge.token}
        try:
            first.request("GET", "/model", headers=headers)
            model = first.getresponse()
            assert model.status == 200
            assert json.loads(model.read())["sections"]
            # Keep the model connection open, as a QML HTTP connection pool does.
            second.request(
                "GET", "/cinema?focus=library:game&width=1280&height=800", headers=headers
            )
            scene = second.getresponse()
            assert scene.status == 200
            assert json.loads(scene.read())["focusId"] == "library:game"
            second.request("GET", "/session?gameId=game", headers=headers)
            session = second.getresponse()
            assert session.status == 200
            assert json.loads(session.read())["gameId"] == "game"
        finally:
            second.close()
            first.close()


def test_parallel_launches_remain_single_while_catalog_requests_continue(tmp_path: Path) -> None:
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def launch(game: str, focus: str) -> None:
        calls.append(game)
        entered.set()
        assert release.wait(5), "test did not release launch callback"

    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=launch,
        session_observer=lambda game: {"gameId": game, "state": "unknown", "sessionId": None},
    )
    with bridge.serving() as base, ThreadPoolExecutor(max_workers=2) as pool:
        payload = {"gameId": "game", "focusId": "library:game"}
        first = pool.submit(_post, f"{base}/launch", bridge.token, payload)
        try:
            assert entered.wait(3)
            second = pool.submit(_post, f"{base}/launch", bridge.token, payload)
            # The potentially slow launch callback must not block the catalog.
            assert _get(f"{base}/model", bridge.token)["sections"]
        finally:
            release.set()
        assert first.result(timeout=3) == 200
        with pytest.raises(urllib.error.HTTPError) as rejected:
            second.result(timeout=3)
        assert rejected.value.code == 409
        rejected.value.close()
    assert calls == ["game"]


def test_session_route_does_not_reuse_previous_game_session(tmp_path: Path) -> None:
    observed = {"gameId": "game", "sessionId": "old", "state": "closed"}
    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: None,
        session_observer=lambda game: dict(observed),
    )
    with bridge.serving() as base:
        bridge.launch("game", "library:game")
        assert _get(f"{base}/session?gameId=game", bridge.token)["state"] == "awaiting"
        observed.update(sessionId="new", state="running")
        assert _get(f"{base}/session?gameId=game", bridge.token)["state"] == "running"
        observed["state"] = "closed"
        assert _get(f"{base}/session?gameId=game", bridge.token)["state"] == "closed"
        assert _get(f"{base}/session?gameId=outside", bridge.token)["state"] == "unknown"


def test_pending_launch_stays_locked_until_new_canonical_terminal_state(tmp_path: Path) -> None:
    observed = {"gameId": "game", "sessionId": "old", "state": "closed"}
    launched = []
    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: launched.append(game),
        session_observer=lambda game: dict(observed),
    )
    bridge.launch("game", "library:game")
    for state, identifier in [("closed", "old"), ("unknown", None), ("running", "new")]:
        observed.update(state=state, sessionId=identifier)
        with pytest.raises(ValueError):
            bridge.launch("game", "library:game")
    assert launched == ["game"]
    observed.update(state="closed", sessionId="new")
    bridge.launch("game", "library:game")
    assert launched == ["game", "game"]


def _post(url: str, token: str, payload: dict) -> int:
    request = urllib.request.Request(  # noqa: S310
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"X-SteamZero-Token": token, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
        return int(response.status)


def test_launch_failure_is_reported_without_secrets_and_bridge_recovers(tmp_path: Path) -> None:
    attempts = []

    def launch(game: str, focus: str) -> None:
        attempts.append(game)
        if len(attempts) == 1:
            raise OSError("private-path-and-secret")

    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=launch,
    )
    with bridge.serving() as base:
        payload = {"gameId": "game", "focusId": "library:game"}
        with pytest.raises(urllib.error.HTTPError) as failure:
            _post(f"{base}/launch", bridge.token, payload)
        assert failure.value.code == 409
        body = json.loads(failure.value.read())
        assert body["error"]["code"] == "LAUNCHER-LAUNCH-FAILED-001"
        assert body["error"]["cause"] and body["error"]["impact"] and body["error"]["nextAction"]
        assert "private-path-and-secret" not in json.dumps(body)
        assert _post(f"{base}/launch", bridge.token, payload) == 200
    assert attempts == ["game", "game"]


def test_launch_failure_publishes_resolvable_diagnostic_id(
    tmp_path: Path, isolated_xdg_root: Path
) -> None:
    """D-17: um code genérico não pode ser beco sem saída: tem de apontar para o journal."""

    def launch(game: str, focus: str) -> None:
        raise OSError("private-path-and-secret")

    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=launch,
    )
    with bridge.serving() as base:
        with pytest.raises(urllib.error.HTTPError) as failure:
            _post(f"{base}/launch", bridge.token, {"gameId": "game", "focusId": "library:game"})
        body = json.loads(failure.value.read())

    assert body["error"]["code"] == "LAUNCHER-LAUNCH-FAILED-001"
    diagnostic_id = body["error"]["diagnosticId"]
    assert diagnostic_id
    assert "private-path-and-secret" not in json.dumps(body)
    journal = paths.core_log()
    assert journal.is_relative_to(isolated_xdg_root.resolve(strict=True))
    journal_text = journal.read_text(encoding="utf-8")
    assert diagnostic_id in journal_text
    assert "OSError" in journal_text
    # O id tem de resolver exatamente a uma linha, e aquela linha carrega a
    # causa truncada — é isso que faz do diagnóstico um rastro, não um número.
    lines = [json.loads(line) for line in journal_text.splitlines() if diagnostic_id in line]
    assert len(lines) == 1, "diagnosticId deve resolver a uma única linha do journal"
    record = lines[0]
    assert record["event"] == "launcher.launch.failed"
    assert record["errorType"] == "OSError"
    assert record["gameId"] == "game"
    assert "private-path-and-secret" in record["errorDetail"]


@pytest.mark.parametrize(
    "game,focus",
    [
        ("outside", "library:game"),
        ("game", "search:game"),
        ("game", "header:home"),
        ("game", ""),
    ],
)
def test_launch_rejects_foreign_game_or_stale_return_context(
    tmp_path: Path,
    game: str,
    focus: str,
) -> None:
    launched = []
    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: launched.append(game),
    )
    with bridge.serving() as base:
        with pytest.raises(urllib.error.HTTPError) as denied:
            _post(f"{base}/launch", bridge.token, {"gameId": game, "focusId": focus})
        assert denied.value.code == 409
    assert launched == []


def test_cinema_route_resolves_focus_and_rejects_untrusted_requests(tmp_path: Path) -> None:
    games = [{"id": f"game{i}", "title": f"Game {i}", "section": "library"} for i in range(30)]
    bridge = LauncherBridge(
        sections=build_sections(games),
        titles=build_titles(games),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: None,
        metadata={
            "game29": {
                "description": "Descrição canônica",
                "players": 2,
                "fanartUrl": "file:///art/fanart.png",
                "screenshotUrls": ["file:///art/shot-01.png"],
                "requirements": ["Controle compatível"],
                "controls": ["A · confirmar"],
            }
        },
    )
    with bridge.serving() as base:
        route = f"{base}/cinema?focus=library:game29&width=1280&height=800"
        result = _get(route, bridge.token)
        assert result["focusId"] == "library:game29"
        assert result["performanceTier"] == "balanced"
        assert result["connectionState"] == "connected"
        assert len(result["items"]) == 7
        assert result["items"][result["selected"]]["id"] == "game29"
        assert result["items"][result["selected"]]["players"] == 2
        assert result["items"][result["selected"]]["fanartUrl"] == "file:///art/fanart.png"
        model = _get(f"{base}/model", bridge.token)
        item = next(item for item in model["sections"][0]["items"] if item["id"] == "game29")
        assert item["description"] == "Descrição canônica"
        assert item["screenshotUrls"] == ["file:///art/shot-01.png"]
        assert item["requirements"] == ["Controle compatível"]
        assert item["controls"] == ["A · confirmar"]
        assert len(result["layouts"]["covers"]["entries"]) == 7
        with pytest.raises(urllib.error.HTTPError) as denied:
            _get(route, "wrong-token")
        assert denied.value.code == 403
        for query in (
            "focus=missing&width=1280&height=800",
            "focus=library:game29&width=nan&height=800",
            "focus=library:game29&width=20000&height=800",
        ):
            with pytest.raises(urllib.error.HTTPError) as invalid:
                _get(f"{base}/cinema?{query}", bridge.token)
            assert invalid.value.code == 400
        assert _get(route, bridge.token)["focusId"] == "library:game29"


def test_the_bridge_serves_the_resolved_model_and_accepts_a_launch(tmp_path: Path) -> None:
    launched: list[tuple[str, str]] = []
    bridge = LauncherBridge(
        sections=build_sections([{"id": "celeste", "title": "Celeste", "section": "library"}]),
        titles=build_titles([{"id": "celeste", "title": "Celeste", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: launched.append((game, focus)),
    )
    with bridge.serving() as base:
        model = _get(f"{base}/model", bridge.token)
        assert model["focusMap"]["initial"] == "library:celeste"
        assert model["sections"][0]["items"][0]["title"] == "Celeste"
        assert (
            _post(
                f"{base}/launch", bridge.token, {"gameId": "celeste", "focusId": "library:celeste"}
            )
            == 200
        )
    assert launched == [("celeste", "library:celeste")]


def test_the_bridge_publishes_context_consumed_by_the_real_entry_point(tmp_path: Path) -> None:
    """A restauração precisa atravessar bridge e QML, não só um harness do shell."""
    bridge = LauncherBridge(
        sections=build_sections([{"id": "celeste", "title": "Celeste", "section": "library"}]),
        titles={"celeste": "Celeste"},
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: None,
        return_context={"gameId": "celeste", "focusId": "library:celeste"},
    )
    with bridge.serving() as base:
        model = _get(f"{base}/model", bridge.token)
    assert model["returnContext"] == {"gameId": "celeste", "focusId": "library:celeste"}


@pytest.mark.parametrize("schema", [1, 2])
@pytest.mark.parametrize("catalog", ["neighbour", "section-removed", "empty"])
def test_model_resolves_missing_return_card_without_rewriting_identity(tmp_path, schema, catalog):
    payload = {"gameId": "gone", "focusId": "library:gone"}
    if schema == 2:
        payload.update(
            schemaVersion=2,
            owner=CONTEXT_OWNER,
            launchRequestId="01ARZ3NDEKTSV4RRFFQ69G5FAV",
        )
    context = tmp_path / "context.json"
    context.write_text(json.dumps(payload))
    before = context.read_bytes()
    sections = () if catalog == "empty" else (HomeSection("top", "Top", ("first",)),)
    if catalog == "neighbour":
        sections += (HomeSection("library", "Library", ("survivor",)),)
    bridge = LauncherBridge(
        sections=sections,
        context_path=context,
        return_context=payload,
        on_launch=lambda *_: pytest.fail("model must not launch"),
        session_by_id=lambda *_: pytest.fail("model must not reconcile lifecycle"),
    )
    expected = {
        "neighbour": "library:survivor",
        "section-removed": "top:first",
        "empty": "empty:action",
    }[catalog]
    with bridge.serving() as base:
        for _ in range(2):
            model = _get(f"{base}/model", bridge.token)
            assert model["returnContext"] == payload
            assert model["returnFocus"] == expected
            assert expected in model["focusMap"]["nodes"]
            assert model["returnDiagnostics"][0]["code"] == "LAUNCHER-RETURN-MISSING-001"
            assert model["returnDiagnostics"][0]["fallback"] == expected
            if schema == 2:
                assert model["launchRecovery"] == {
                    "requestId": payload["launchRequestId"],
                    "sessionId": payload["launchRequestId"],
                    "gameId": "gone",
                    "focusId": "library:gone",
                }
            else:
                assert model["launchRecovery"] is None
            assert context.read_bytes() == before


@pytest.mark.parametrize(
    "payload,expected,code",
    [
        (None, "top:first", None),
        ({"gameId": "survivor", "focusId": "library:survivor"}, "library:survivor", None),
        ({"gameId": "gone", "focusId": "../invalid"}, "top:first", "LAUNCHER-RETURN-INVALID-002"),
    ],
)
def test_model_return_projection_handles_absent_present_and_invalid_focus(
    tmp_path, payload, expected, code
):
    bridge = LauncherBridge(
        sections=(
            HomeSection("top", "Top", ("first",)),
            HomeSection("library", "Library", ("survivor",)),
        ),
        context_path=tmp_path / "absent-context.json",
        return_context=payload,
        on_launch=lambda *_: pytest.fail("projection must not launch"),
    )
    model = bridge.model()
    assert model["returnFocus"] == expected
    assert model["returnContext"] == payload
    assert model["launchRecovery"] is None
    assert [entry["code"] for entry in model["returnDiagnostics"]] == ([code] if code else [])
    assert not (tmp_path / "absent-context.json").exists()


def test_the_launcher_model_publishes_scan_reconciliation(tmp_path: Path) -> None:
    records = [
        {"id": "a1", "name": "Chrono Trigger", "platform": "snes"},
        {"id": "u1", "name": "Update", "platform": "snes", "contentKind": "update"},
    ]
    catalog = catalog_games(records)
    summary = catalog_summary(
        {
            "scanSummary": {
                "filesFound": 7,
                "updates": 1,
                "dlcs": 0,
                "incompatible": 2,
                "ignored": 1,
                "incompatibleReasons": {"archive-needs-extraction": 2},
            }
        },
        catalog,
        records,
    )
    bridge = LauncherBridge(
        sections=build_sections(records),
        titles=build_titles(records),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: None,
        catalog_summary=summary,
    )
    with bridge.serving() as base:
        model = _get(f"{base}/model", bridge.token)
    assert model["catalogSummary"]["filesFound"] == 7
    assert model["catalogSummary"]["games"] == 1
    assert model["catalogSummary"]["incompatibleReasons"] == {"archive-needs-extraction": 2}


def test_the_bridge_refuses_a_request_without_the_token(tmp_path: Path) -> None:
    """Sem token, qualquer processo local dispararia jogos na máquina do usuário."""
    bridge = LauncherBridge(
        sections=build_sections([]),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: None,
    )
    with bridge.serving() as base:
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            _get(f"{base}/model", "token-errado")
        assert excinfo.value.code == 403


def test_an_empty_library_still_opens_with_an_actionable_home(tmp_path: Path) -> None:
    """Abrir vazio é o caso comum na primeira execução, não uma falha."""
    bridge = LauncherBridge(
        sections=build_sections([]),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: None,
    )
    with bridge.serving() as base:
        model = _get(f"{base}/model", bridge.token)
    assert model["focusMap"]["nodes"][model["focusMap"]["initial"]]["action"] == "library.add"
    assert model["focusMap"]["diagnostics"]


def test_the_model_exposes_accessibility_from_the_host(tmp_path: Path) -> None:
    """A acessibilidade herdada chega ao QML via o modelo da ponte.

    O Launcher não lê `kreadconfig6` direto: quem lê é o processo
    (`_host_accessibility` no `app.py`) e entrega aqui, no modelo que o QML
    consome. Sem isso, o alto contraste configurado no Plasma não chegava à
    home fullscreen, que ficava com as cores fixas do tema escuro.
    """
    bridge = LauncherBridge(
        sections=build_sections([]),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: None,
        accessibility={"highContrast": True, "visualScale": 1.0, "reducedMotion": False},
    )
    with bridge.serving() as base:
        model = _get(f"{base}/model", bridge.token)
    assert model["accessibility"]["highContrast"] is True
    assert model["accessibility"]["visualScale"] == 1.0
    assert model["accessibility"]["reducedMotion"] is False


def test_search_filters_by_title_case_insensitive(tmp_path: Path) -> None:
    """A busca filtra a biblioteca por título (case-insensitive) via /search.

    A ponte é quem tem o mapa id->título; a busca vive nela, não no QML. Sem
    isso o Launcher duplicaria o acervo. Devolve o resultado na mesma forma de
    um item de seção (id, title, coverUrl) para a home renderizar.
    """
    tracks = [
        {"id": "celeste", "title": "Celeste", "coverUrl": ""},
        {"id": "tunic", "title": "Tunic", "coverUrl": ""},
    ]
    bridge = LauncherBridge(
        sections=build_sections(tracks),
        titles={t["id"]: t["title"] for t in tracks},
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: None,
    )
    # case-insensitive e substring
    with bridge.serving() as base:
        hit = _get(f"{base}/search?q=CELe", bridge.token)
        miss = _get(f"{base}/search?q=zzz", bridge.token)
    assert [g["id"] for g in hit["games"]] == ["celeste"]
    assert hit["games"][0]["title"] == "Celeste"
    assert hit["games"][0]["coverUrl"] == ""
    assert miss["games"] == []


def test_the_bridge_exposes_title_variants_and_selected_display_mode(tmp_path: Path) -> None:
    filename = "Batman - The Video Game (USA) (Translated PtBr).7z"
    bridge = LauncherBridge(
        sections=build_sections([{"id": "batman", "title": filename, "section": "nes"}]),
        titles={"batman": filename},
        title_mode="clean",
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: None,
    )
    with bridge.serving() as base:
        model = _get(f"{base}/model", bridge.token)
        hit = _get(f"{base}/search?q=Translated", bridge.token)
    item = model["sections"][0]["items"][0]
    assert model["titleMode"] == "clean"
    assert item["title"] == "Batman - The Video Game"
    assert item["titleVariants"][-1] == "Batman - The Video Game"
    assert hit["games"][0]["title"] == "Batman - The Video Game"


def test_main_reports_the_missing_runtime_instead_of_crashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sem Qt no host, o launcher precisa dizer isso — não terminar em traceback."""
    monkeypatch.setattr("steamzero.adapters.launcher_ui.shutil.which", lambda _name: None)
    code = main(["--library", str(tmp_path / "ausente.json")])
    assert code != 0


def test_isolated_launcher_uses_synthetic_xdg_and_never_reads_host_catalog_or_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from steamzero.core.errors import SteamZeroError
    from steamzero.launcher import app

    synthetic_home = tmp_path / "synthetic-home"
    host_context = synthetic_home / ".local" / "state" / "steamzero" / "launcher" / "return.json"
    host_context.parent.mkdir(parents=True)
    host_context.write_text('{"focusId":"must-not-be-consumed"}', encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: synthetic_home)

    fixture = tmp_path / "licensed-fixture.json"
    fixture.write_text(
        json.dumps({"games": [{"id": "safe-game", "name": "Synthetic Game", "platform": "nes"}]}),
        encoding="utf-8",
    )
    isolated_root = tmp_path / "isolated-session"
    original_runtime = tmp_path.parent.parent / f"wl-{uuid.uuid4().hex[:8]}"
    original_runtime.mkdir(mode=0o700)
    original_runtime.chmod(0o700)
    original_socket = original_runtime / "wayland-0"
    listener = _wayland_listener(original_socket)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(original_runtime))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    captured: dict[str, object] = {}

    def forbidden(*_args, **_kwargs):
        raise AssertionError("isolated launcher attempted to consult host state")

    def capture(bridge):
        captured["bridge"] = bridge
        captured["waylandDisplay"] = os.environ.get("WAYLAND_DISPLAY")
        captured["runtimeDir"] = os.environ.get("XDG_RUNTIME_DIR")
        return 0

    monkeypatch.setattr(app, "_steam_catalog", forbidden)
    monkeypatch.setattr(app, "_host_accessibility", forbidden)
    monkeypatch.setattr("steamzero.adapters.launcher_ui.launch_launcher_ui", capture)

    try:
        result = main(
            [
                "--library",
                str(fixture),
                "--isolated-library",
                "--isolated-root",
                str(isolated_root),
            ]
        )
    finally:
        listener.close()
    assert result == 0

    bridge = captured["bridge"]
    assert captured["waylandDisplay"] == str(original_socket)
    assert captured["runtimeDir"] == str(isolated_root / "runtime")
    assert bridge.model()["sections"][0]["items"][0]["id"] == "safe-game"
    assert bridge._session_observer is None
    assert bridge._session_overlay is None
    assert host_context.read_text(encoding="utf-8") == '{"focusId":"must-not-be-consumed"}'
    assert (
        bridge._context_path == isolated_root / "state" / "steamzero" / "launcher" / "return.json"
    )
    with pytest.raises(SteamZeroError, match="lançamento não publicado"):
        bridge.launch("safe-game", "nes:safe-game")


@pytest.mark.parametrize("display_form", ["relative", "absolute"])
def test_isolated_xdg_keeps_a_valid_wayland_endpoint_outside_private_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, display_form: str
) -> None:
    from steamzero.launcher.app import _configure_isolated_xdg

    fake_home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: fake_home)
    original_runtime = tmp_path.parent.parent / f"wl-{uuid.uuid4().hex[:8]}"
    original_runtime.mkdir(mode=0o700)
    original_runtime.chmod(0o700)
    endpoint = original_runtime / "wayland-0"
    listener = _wayland_listener(endpoint)
    isolated_root = tmp_path / "isolated"
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(original_runtime))
    monkeypatch.setenv(
        "WAYLAND_DISPLAY", "wayland-0" if display_form == "relative" else str(endpoint)
    )
    try:
        assert _configure_isolated_xdg(isolated_root) == isolated_root
        assert os.environ["WAYLAND_DISPLAY"] == str(endpoint)
        assert os.environ["XDG_RUNTIME_DIR"] == str(isolated_root / "runtime")
        for variable in (
            "XDG_CONFIG_HOME",
            "XDG_DATA_HOME",
            "XDG_STATE_HOME",
            "XDG_CACHE_HOME",
            "XDG_RUNTIME_DIR",
        ):
            isolated_directory = Path(os.environ[variable])
            assert isolated_directory.parent == isolated_root
            assert stat.S_IMODE(isolated_directory.stat().st_mode) == 0o700
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.connect(os.environ["WAYLAND_DISPLAY"])
        accepted, _address = listener.accept()
        accepted.close()
    finally:
        listener.close()


def test_isolated_xdg_rejects_missing_or_invalid_wayland_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from steamzero.launcher.app import _configure_isolated_xdg

    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    original_runtime = tmp_path / "runtime"
    original_runtime.mkdir(mode=0o700)
    original_runtime.chmod(0o700)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(original_runtime))
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    with pytest.raises(ValueError, match="sessão gráfica não está disponível"):
        _configure_isolated_xdg(tmp_path / "headless")

    invalid_endpoint = original_runtime / "wayland-0"
    invalid_endpoint.write_text("not a socket", encoding="utf-8")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    with pytest.raises(ValueError, match="socket do usuário atual"):
        _configure_isolated_xdg(tmp_path / "invalid")


def test_isolated_xdg_preserves_x11_when_wayland_is_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from steamzero.launcher.app import _configure_isolated_xdg

    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("DISPLAY", ":77")
    assert _configure_isolated_xdg(tmp_path / "isolated") == tmp_path / "isolated"
    assert "WAYLAND_DISPLAY" not in os.environ
    assert os.environ["DISPLAY"] == ":77"
    assert os.environ["XDG_RUNTIME_DIR"] == str(tmp_path / "isolated" / "runtime")


def test_headless_isolated_launcher_reports_missing_session_before_catalog_or_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from steamzero.launcher import app

    fixture = tmp_path / "library.json"
    fixture.write_text("[]", encoding="utf-8")
    observed: list[str] = []

    def forbidden(*_args, **_kwargs):
        observed.append("host-capability")
        raise AssertionError("headless isolated launcher consulted host state")

    monkeypatch.setattr(app, "_steam_catalog", forbidden)
    monkeypatch.setattr(app, "_host_accessibility", forbidden)
    monkeypatch.setattr("steamzero.adapters.launcher_ui.launch_launcher_ui", forbidden)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("DISPLAY", raising=False)
    with pytest.raises(SystemExit) as rejected:
        main(
            [
                "--library",
                str(fixture),
                "--isolated-library",
                "--isolated-root",
                str(tmp_path / "isolated"),
            ]
        )
    assert rejected.value.code == 2
    assert observed == []
    assert "WAYLAND_DISPLAY ausente" in capsys.readouterr().err


def test_isolated_launcher_refuses_a_root_inside_home_before_creating_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    fake_home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: fake_home)
    fixture = tmp_path / "library.json"
    fixture.write_text("[]", encoding="utf-8")
    unsafe_root = fake_home / "isolated"

    with pytest.raises(SystemExit):
        main(
            [
                "--library",
                str(fixture),
                "--isolated-library",
                "--isolated-root",
                str(unsafe_root),
            ]
        )
    assert not unsafe_root.exists()


def test_library_reader_rejects_symlinks_and_keeps_a_valid_empty_list_available(
    tmp_path: Path,
) -> None:
    from steamzero.launcher.app import _read_library_payload

    empty = tmp_path / "empty.json"
    empty.write_text("[]", encoding="utf-8")
    assert _read_library_payload(empty) == ([], {})

    target = tmp_path / "private.json"
    target.write_text('[{"id":"private","name":"Private"}]', encoding="utf-8")
    link = tmp_path / "library-link.json"
    link.symlink_to(target)
    assert _read_library_payload(link) == ([], None)


def test_launcher_reads_the_canonical_library_without_being_told_where(
    monkeypatch, tmp_path
) -> None:
    """O Launcher precisa achar o acervo sozinho.

    Ele lia só o arquivo passado por ``--library``. Sem o argumento, a home
    abria vazia mesmo com a biblioteca canônica cheia — e quem abre o Launcher
    pelo entry point não passa argumento nenhum.

    Havia um segundo defeito escondido atrás do primeiro: a biblioteca canônica
    é ``{"games": [...]}``, e ``_read_library`` só aceitava lista crua. Apontar
    ``--library`` para ela devolveria vazio do mesmo jeito.
    """
    from steamzero.core import paths
    from steamzero.launcher import app

    data_home = tmp_path / "data"
    data_home.mkdir(parents=True)
    monkeypatch.setattr(paths, "data_home", lambda: data_home)
    (data_home / "emulation-library-cache-v1.json").write_text(
        json.dumps(
            {
                "games": [
                    {"id": "a1", "name": "Chrono Trigger", "platform": "snes"},
                    {"id": "b2", "name": "Ridge Racer", "platform": "playstation"},
                ]
            }
        ),
        encoding="utf-8",
    )

    library = app._read_library(None)

    names = sorted(str(item.get("name")) for item in library)
    assert names == ["Chrono Trigger", "Ridge Racer"], (
        f"o Launcher não achou a biblioteca canônica sozinho: {library}"
    )


@pytest.mark.parametrize("indexed", [False, True])
def test_launcher_distinguishes_missing_index_from_an_empty_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, indexed: bool
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    index = paths.data_home() / "emulation-library-cache-v1.json"
    if indexed:
        index.parent.mkdir(parents=True)
        index.write_text('{"games": []}', encoding="utf-8")
    monkeypatch.setattr("steamzero.launcher.app._steam_catalog", lambda: ())

    def check(bridge: LauncherBridge) -> int:
        assert bridge.model()["catalogSummary"]["emulationIndexAvailable"] is indexed
        return 0

    monkeypatch.setattr("steamzero.adapters.launcher_ui.launch_launcher_ui", check)
    assert main([]) == 0


def test_launch_route_is_emulation_launch_not_steam_wrapper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """O Launcher lança jogo canônico pela rota de produto, não pelo wrapper Steam.

    Regressão 2026-08-30: `on_launch` montava `steamzero-launch <game_id>`.
    Esse binário não é publicado pelo instalador e, mesmo que fosse, o contrato
    do `steamzero-launch` é o wrapper de jogo Steam (`--appid APPID -- %command%`).
    O id canônico de emulação passava por um comando cujo contrato é outro, e o
    spawn falho deixava o contexto de retorno pendurado.
    """
    from types import SimpleNamespace

    from steamzero.launcher import app as app_module

    fake_bin = tmp_path / "steamzero"
    fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_bin.chmod(0o755)

    captured: list[tuple[str, ...]] = []

    def fake_spawn(argv: tuple[str, ...]) -> int:
        return 12345

    def fake_receipt(argv, *, request_id: str, game_id: str):
        captured.append(tuple(argv))
        return SimpleNamespace(pid=12345, request_id=request_id, game_id=game_id)

    router = app_module.LaunchRouter(
        on_spawn=fake_spawn,
        context_path=tmp_path / "return.json",
        executable=lambda: str(fake_bin),
        receipt_spawner=fake_receipt,
    )
    attempt = router.launch("celeste")

    assert attempt is not None and attempt.request_id
    assert captured, "o lançamento não acionou nenhum spawn"
    assert captured[0][0] == str(fake_bin), (
        f"o launcher deve usar o binário `steamzero`, não o wrapper Steam: {captured[0]}"
    )
    assert captured[0][0].endswith("steamzero")
    assert captured[0][1:5] == ("emulation", "launch", "--game-id", "celeste"), (
        f"a rota de jogo canônico deve ser `emulation launch --game-id`: {captured[0]}"
    )
    assert captured[0][5] == "--json", "o recibo exige a resposta JSON do CLI"
    assert "steamzero-launch" not in captured[0][0], (
        "regressão: o wrapper Steam não pode lançar jogo de emulação"
    )


# --- Contrato de confirmação de lançamento (recibo notStarted/unconfirmed) ---

_NOT_STARTED_ENVELOPE = (
    json.dumps(
        {
            "ok": False,
            "status": "failed",
            "error": {
                "code": "E-COMPONENT-DEGRADED",
                "what": "emulador ausente",
                "impact": "nada foi criado",
                "manualAction": "defina o emulador",
                "launchAcknowledgment": "notStarted",
            },
        }
    )
    + "\n"
)


def _wait_state(attempt, state: str, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if attempt.state == state:
            return True
        time.sleep(0.01)
    return attempt.state == state


def test_not_started_receipt_releases_the_attempt_for_a_new_launch(tmp_path: Path) -> None:
    attempts = []

    def on_launch(game: str, focus: str):
        attempt = spawn_receipt(
            (
                sys.executable,
                "-c",
                f"import sys; sys.stdout.write({_NOT_STARTED_ENVELOPE!r})",
            ),
            request_id=f"req-{len(attempts)}",
            game_id=game,
        )
        attempts.append(attempt)
        return attempt

    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=on_launch,
        session_observer=lambda game: {"gameId": game, "state": "closed", "sessionId": "old"},
    )
    bridge.launch("game", "library:game")
    assert _wait_state(attempts[0], "notStarted")
    session = bridge.session("game")
    assert session["state"] == "failed"
    assert session["attempt"]["state"] == "notStarted"
    assert session["attempt"]["error"]["code"] == "E-COMPONENT-DEGRADED"
    # Falha confirmada pelo requestId atual: Jogar volta a ser elegível.
    bridge.launch("game", "library:game")
    assert len(attempts) == 2


def test_unconfirmed_receipt_keeps_the_launch_locked(tmp_path: Path) -> None:
    attempts = []

    def on_launch(game: str, focus: str):
        attempt = spawn_receipt(
            (sys.executable, "-c", "import sys; sys.stdout.write('not-json\\n')"),
            request_id=f"req-{len(attempts)}",
            game_id=game,
        )
        attempts.append(attempt)
        return attempt

    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=on_launch,
        session_observer=lambda game: {"gameId": game, "state": "unknown", "sessionId": None},
    )
    bridge.launch("game", "library:game")
    assert _wait_state(attempts[0], "unconfirmed")
    session = bridge.session("game")
    assert session["state"] == "awaiting"
    assert session["attempt"]["state"] == "unconfirmed"
    # Sem confirmação do que aconteceu, não liberar duplicação.
    with pytest.raises(ValueError):
        bridge.launch("game", "library:game")


def test_confirmed_receipt_observations_follow_the_new_session(tmp_path: Path) -> None:
    gate = tmp_path / "release"
    script = (
        "import json, os, sys, time;"
        "sys.stdout.write(json.dumps({'ok': True, 'data': {"
        "'gameId': 'game', 'sessionId': 'sess-new'}}) + '\\n');"
        "sys.stdout.flush();"
        f"gate, deadline = {gate.as_posix()!r}, time.time() + 10\n"
        "while not os.path.exists(gate) and time.time() < deadline: time.sleep(0.02)"
    )
    observed = {"gameId": "game", "sessionId": "old", "state": "closed"}
    attempts = []

    def on_launch(game: str, focus: str):
        attempt = spawn_receipt((sys.executable, "-c", script), request_id="req-1", game_id=game)
        attempts.append(attempt)
        return attempt

    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=on_launch,
        session_observer=lambda game: dict(observed),
    )
    bridge.launch("game", "library:game")
    assert _wait_state(attempts[0], "confirmed")
    # A sessão antiga ainda é a última observação: aguardando, com o recibo já
    # confirmado anexado à projeção.
    awaiting = bridge.session("game")
    assert awaiting["state"] == "awaiting"
    assert awaiting["attempt"]["state"] == "confirmed"
    # Uma sessão nova do mesmo jogo, mas diferente daquela confirmada pelo
    # recibo, pode ter sido iniciada externamente e não pertence ao pedido.
    observed.update(sessionId="sess-unrelated", state="running")
    mismatched = bridge.session("game")
    assert mismatched["state"] == "awaiting"
    assert mismatched["sessionId"] is None
    assert mismatched["attempt"]["sessionId"] == "sess-new"
    observed.update(sessionId="sess-new", state="running")
    running = bridge.session("game")
    assert running["state"] == "running"
    assert running["sessionId"] == "sess-new"
    observed.update(state="closed")
    assert bridge.session("game")["state"] == "closed"
    gate.touch()
    bridge.launch("game", "library:game")
    assert len(attempts) == 2


def test_launch_route_publishes_the_request_id(tmp_path: Path) -> None:
    attempts = []

    def on_launch(game: str, focus: str):
        attempt = spawn_receipt(
            (
                sys.executable,
                "-c",
                f"import sys; sys.stdout.write({_NOT_STARTED_ENVELOPE!r})",
            ),
            request_id=f"req-{len(attempts)}",
            game_id=game,
        )
        attempts.append(attempt)
        return attempt

    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=on_launch,
    )
    with bridge.serving() as base:
        request = urllib.request.Request(  # noqa: S310
            f"{base}/launch",
            data=json.dumps({"gameId": "game", "focusId": "library:game"}).encode("utf-8"),
            headers={"X-SteamZero-Token": bridge.token, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
            assert response.status == 200
            body = json.loads(response.read())
    assert body["requestId"] == attempts[0].request_id


@dataclass
class _OverlaySession:
    id: str = "session-1"
    game_id: str = "game"
    state: str = "running"


class _OverlayControl:
    def __init__(self) -> None:
        self.current = _OverlaySession()

    def suspend(self) -> _OverlaySession:
        self.current.state = "suspended"
        return self.current

    def resume(self) -> _OverlaySession:
        self.current.state = "running"
        return self.current


class _SaveOverlayControl(_OverlayControl):
    def list_save_states(self) -> list[dict[str, object]]:
        return [
            {
                "slot": 4,
                "timestamp": "2026-09-13T20:00:00Z",
                "playtimeSeconds": 120,
                "thumbnailUrl": "asset://save-states/slot-4.png",
                "compatibility": "native",
                "backupAvailable": True,
            }
        ]

    def save_state(self, slot: int) -> _OverlaySession:
        return self.current

    def load_state(self, slot: int) -> _OverlaySession:
        return self.current


def test_save_and_exit_requires_confirmation_and_a_verified_checkpoint(tmp_path: Path) -> None:
    events: list[str] = []
    rows: list[dict[str, object]] = []

    class Control(_OverlayControl):
        fail = False

        def list_save_states(self) -> dict[str, object]:
            return {"entries": rows, "nextSlot": 0 if not rows else 1}

        def save_state(self, slot: int) -> _OverlaySession:
            events.append("save")
            if self.fail:
                raise RuntimeError("Falha na gravação")
            rows.append({"slot": slot, "timestamp": "2026-12-20T10:00:00Z"})
            return self.current

        def request_exit(self, *, confirmed: bool) -> _OverlaySession:
            assert confirmed
            events.append("exit")
            self.current.state = "closing"
            return self.current

    control = Control()
    overlay = SessionOverlayAdapter(
        lambda game: {
            "gameId": game,
            "sessionId": control.current.id,
            "state": control.current.state,
        },
        lambda session, game: control if (session, game) == ("session-1", "game") else None,
    )
    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda *_: None,
        session_overlay=overlay,
    )

    def request(identity: str, confirmed: bool) -> dict[str, object]:
        return bridge.session_action(
            "game", "session-1", "saveAndExit", request_id=identity, confirmed=confirmed
        )

    assert request("unconfirmed", False)["accepted"] is False
    assert events == []
    control.fail = True
    assert request("failed-save", True)["accepted"] is False
    assert events == ["save"]
    control.fail = False
    result = request("save-exit", True)
    assert result["accepted"] is True and result["operation"] == "exit"
    assert result["recoverySlot"] == 0
    assert events == ["save", "save", "exit"]
    assert request("save-exit", True) == result
    assert events == ["save", "save", "exit"]


def test_session_route_exposes_overlay_and_allowlisted_action(tmp_path: Path) -> None:
    control = _OverlayControl()
    overlay = SessionOverlayAdapter(
        lambda game_id: {
            "gameId": game_id,
            "sessionId": control.current.id,
            "state": control.current.state,
        },
        lambda session_id, game_id: (
            control
            if (session_id, game_id) == (control.current.id, control.current.game_id)
            else None
        ),
    )
    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: None,
        session_observer=lambda game: {
            "gameId": game,
            "sessionId": control.current.id,
            "state": control.current.state,
        },
        session_overlay=overlay,
    )
    with bridge.serving() as base:
        model = _get(f"{base}/session?gameId=game&overlay=1", bridge.token)
        assert model["overlay"]["visible"] is True
        assert next(item for item in model["overlay"]["actions"] if item["id"] == "pause")[
            "enabled"
        ]
        with pytest.raises(urllib.error.HTTPError) as missing_request_id:
            _post(
                f"{base}/session/action",
                bridge.token,
                {"gameId": "game", "sessionId": "session-1", "actionId": "pause"},
            )
        assert missing_request_id.value.code == 400
        missing_request_id.value.close()
        assert control.current.state == "running"
        assert (
            _post(
                f"{base}/session/action",
                bridge.token,
                {
                    "gameId": "game",
                    "sessionId": "session-1",
                    "actionId": "pause",
                    "requestId": "session-pause-1",
                },
            )
            == 200
        )
        assert control.current.state == "suspended"
        with pytest.raises(urllib.error.HTTPError) as reused_request_id:
            _post(
                f"{base}/session/action",
                bridge.token,
                {
                    "gameId": "game",
                    "sessionId": "session-1",
                    "actionId": "resume",
                    "requestId": "session-pause-1",
                },
            )
        assert reused_request_id.value.code == 409
        reused_request_id.value.close()
        assert control.current.state == "suspended"
        with pytest.raises(urllib.error.HTTPError) as rejected:
            _post(
                f"{base}/session/action",
                bridge.token,
                {
                    "gameId": "game",
                    "sessionId": "stale",
                    "actionId": "pause",
                    "requestId": "session-pause-stale",
                },
            )
        assert rejected.value.code == 409
        rejected.value.close()


def test_external_menu_command_and_transmission_require_a_live_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from steamzero.adapters.launcher_menu_trigger import (
        publish_menu_endpoint,
        request_session_menu,
    )
    from steamzero.launcher.launch import CONTEXT_OWNER

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    session_id = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
    observed_state = "running"
    opened = []
    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "nes"}]),
        titles={"game": "Game"},
        on_launch=lambda *_: None,
        context_path=tmp_path / "return.json",
        return_context={
            "schemaVersion": 2,
            "owner": CONTEXT_OWNER,
            "gameId": "game",
            "focusId": "nes:game",
            "launchRequestId": session_id,
        },
        session_by_id=lambda game_id, identity: {
            "gameId": game_id,
            "sessionId": identity,
            "state": observed_state,
        },
        open_transmission=lambda: opened.append(True),
    )
    with bridge.serving() as base, publish_menu_endpoint(base, bridge.token):
        assert request_session_menu()
        assert bridge.session("game")["sessionMenuRequest"] == 1
        status, _ = bridge.open_session_transmission({"gameId": "game", "sessionId": session_id})
        assert status == 200 and opened == [True]
        observed_state = "closed"
        assert not request_session_menu()
        status, _ = bridge.open_session_transmission({"gameId": "game", "sessionId": session_id})
        assert status == 409 and opened == [True]
    assert not request_session_menu()


def test_session_route_accepts_a_bounded_save_state_slot(tmp_path: Path) -> None:
    control = _SaveOverlayControl()
    overlay = SessionOverlayAdapter(
        lambda game_id: {
            "gameId": game_id,
            "sessionId": control.current.id,
            "state": control.current.state,
        },
        lambda session_id, game_id: (
            control
            if (session_id, game_id) == (control.current.id, control.current.game_id)
            else None
        ),
    )
    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: None,
        session_observer=lambda game: {
            "gameId": game,
            "sessionId": control.current.id,
            "state": control.current.state,
        },
        session_overlay=overlay,
    )
    with bridge.serving() as base:
        model = _get(f"{base}/session?gameId=game&overlay=1", bridge.token)
        assert model["overlay"]["saveStates"]["entries"][0]["slot"] == 4
        # D-28: a fileira publicada encolheu para os ids com porta no backend;
        # `saveState` passou à posição 2 (mute, screenshot, saveState).
        assert model["overlay"]["actions"][2]["id"] == "saveState"
        with urllib.request.urlopen(  # noqa: S310
            urllib.request.Request(  # noqa: S310
                f"{base}/session/action",
                data=json.dumps(
                    {
                        "gameId": "game",
                        "sessionId": "session-1",
                        "actionId": "loadState",
                        "requestId": "session-load-4",
                        "slot": 4,
                    }
                ).encode(),
                headers={
                    "X-SteamZero-Token": bridge.token,
                    "Content-Type": "application/json",
                },
                method="POST",
            ),
            timeout=5,
        ) as response:
            assert response.status == 200
            result = json.loads(response.read())
        assert result["accepted"] is True
        assert result["slot"] == 4
        assert result["confirmed"] is False


def _post_launch(base: str, token: str, game: str) -> tuple[int, dict]:
    request = urllib.request.Request(  # noqa: S310
        f"{base}/launch",
        data=json.dumps({"gameId": game, "focusId": f"library:{game}"}).encode(),
        headers={"X-SteamZero-Token": token, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_launch_blocked_by_readiness_explains_reason_and_never_spawns(tmp_path: Path) -> None:
    spawned: list[str] = []
    home = str(Path.home())
    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: spawned.append(game),
        readiness=lambda _game: {
            "playable": False,
            "code": "E-CONTENT-BIOS-MISSING",
            "reason": f"importe a BIOS panafz10.bin em {home}/bios",
        },
    )
    with bridge.serving() as base:
        status, body = _post_launch(base, bridge.token, "game")

    assert status == 409
    assert body["error"]["code"] == "E-CONTENT-BIOS-MISSING"
    assert "importe a BIOS panafz10.bin" in body["error"]["detail"]
    assert home not in body["error"]["detail"]
    assert spawned == []


def test_launch_proceeds_when_readiness_says_playable(tmp_path: Path) -> None:
    spawned: list[str] = []
    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: spawned.append(game),
        readiness=lambda _game: {"playable": True, "code": "", "reason": ""},
    )
    with bridge.serving() as base:
        status, _ = _post_launch(base, bridge.token, "game")

    assert status == 200
    assert spawned == ["game"]


def test_router_readiness_never_blocks_on_a_failed_query(tmp_path: Path) -> None:
    from steamzero.launcher.app import LaunchRouter

    router = LaunchRouter(
        on_spawn=lambda argv: 1,
        context_path=tmp_path / "return.json",
        executable=lambda: str(tmp_path / "inexistente"),
        kinds={"steam1": "steam"},
    )

    assert router.readiness("g") == {"playable": True}
    assert router.readiness("steam1") == {"playable": True}


def test_blocked_archive_is_prepared_in_background_then_launches(tmp_path: Path) -> None:
    spawned: list[str] = []
    prepared = threading.Event()
    release = threading.Event()
    state = {"ready": False}

    def readiness(_game: str) -> dict:
        if state["ready"]:
            return {"playable": True}
        return {
            "playable": False,
            "code": "E-CONTENT-INCOMPLETE",
            "reason": "x",
            "canPrepare": True,
        }

    def prepare(_game: str) -> dict:
        assert release.wait(5)
        state["ready"] = True
        prepared.set()
        return {"prepared": True}

    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: spawned.append(game),
        readiness=readiness,
        prepare=prepare,
    )
    with bridge.serving() as base:
        first, body = _post_launch(base, bridge.token, "game")
        second, body2 = _post_launch(base, bridge.token, "game")
        release.set()
        assert prepared.wait(5)
        bridge._preparing["game"].join(5)
        third, _ = _post_launch(base, bridge.token, "game")

    assert (first, second) == (409, 409)
    assert body["error"]["code"] == body2["error"]["code"] == "LAUNCHER-PREPARING-001"
    assert third == 200
    assert spawned == ["game"]


def test_failed_preparation_is_reported_once(tmp_path: Path) -> None:
    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda game, focus: None,
        readiness=lambda _g: {
            "playable": False,
            "code": "E-CONTENT-INCOMPLETE",
            "canPrepare": True,
        },
        prepare=lambda _g: {"prepared": False, "reason": "archive corrompido"},
    )
    with bridge.serving() as base:
        _post_launch(base, bridge.token, "game")
        bridge._preparing["game"].join(5)
        _, body = _post_launch(base, bridge.token, "game")

    assert body["error"]["code"] == "LAUNCHER-PREPARE-FAILED-001"
    assert "archive corrompido" in body["error"]["detail"]


def test_checkpoint_route_preserves_current_game_before_loading_and_keeps_notes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    commands: list[tuple[str, int]] = []
    rows: list[dict[str, object]] = [
        {"slot": 4, "timestamp": "2026-09-13T20:00:00Z", "compatibility": "native"}
    ]

    class Checkpoints(_OverlayControl):
        replace_on_save = False
        publish_save = True
        full = False
        refuse_save = False

        def list_save_states(self) -> dict[str, object]:
            next_slot = None if self.full else max(int(str(row["slot"])) for row in rows) + 1
            return {"entries": rows, "nextSlot": next_slot}

        def save_state(self, slot: int) -> _OverlaySession:
            commands.append(("save", slot))
            if self.refuse_save:
                raise RuntimeError("Escrita não confirmada")
            if self.replace_on_save:
                rows[0]["timestamp"] = "2026-09-13T21:00:00Z"
            if self.publish_save:
                rows.append({"slot": slot, "timestamp": "2026-09-13T20:10:00Z"})
            return self.current

        def load_state(self, slot: int) -> _OverlaySession:
            commands.append(("load", slot))
            return self.current

    control = Checkpoints()

    def observe(game: str) -> dict[str, str]:
        return {"gameId": game, "sessionId": control.current.id, "state": control.current.state}

    overlay = SessionOverlayAdapter(
        observe, lambda session, game: control if (session, game) == ("session-1", "game") else None
    )
    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda *_: None,
        session_observer=observe,
        session_overlay=overlay,
    )
    context = {"gameId": "game", "sessionId": "session-1"}
    with bridge.serving() as url:
        read_url = f"{url}/session?gameId=game&overlay=1&stage=saves"
        original = _get(read_url, bridge.token)["overlay"]["saveStates"]
        identity = original["entries"][0]["checkpointId"]
        assert original["nextSlot"] == 5
        annotations = {
            **context,
            "checkpointId": identity,
            "changes": {"favorite": True, "marker": "boss", "note": "Antes do chefe"},
        }
        assert _post(f"{url}/session/checkpoint", bridge.token, annotations) == 200
        decorated = _get(read_url, bridge.token)["overlay"]["saveStates"]["entries"][0]
        assert decorated["favorite"] and decorated["marker"] == "boss"
        assert decorated["note"] == "Antes do chefe"

        request = {**context, "actionId": "resumeCheckpoint", "slot": 4, "checkpointId": identity}
        with pytest.raises(urllib.error.HTTPError) as stale:
            _post(
                f"{url}/session/action",
                bridge.token,
                {
                    **request,
                    "requestId": "stale",
                    "checkpointId": "0" * 64,
                },
            )
        assert stale.value.code == 409
        stale.value.close()
        assert not commands

        control.refuse_save = True
        with pytest.raises(urllib.error.HTTPError) as write_failure:
            _post(f"{url}/session/action", bridge.token, {**request, "requestId": "write-failure"})
        assert write_failure.value.code == 409
        write_failure.value.close()
        assert commands == [("save", 5)]

        control.refuse_save = False
        assert (
            _post(f"{url}/session/action", bridge.token, {**request, "requestId": "resume"}) == 200
        )
        assert commands == [("save", 5), ("save", 5), ("load", 4)]
        assert (
            _post(f"{url}/session/action", bridge.token, {**request, "requestId": "resume"}) == 200
        )
        assert commands == [("save", 5), ("save", 5), ("load", 4)]
        created = {**context, "actionId": "newCheckpoint", "requestId": "create"}
        assert _post(f"{url}/session/action", bridge.token, created) == 200
        assert commands[-1] == ("save", 6)

        control.replace_on_save = True
        for _ in range(2):
            with pytest.raises(urllib.error.HTTPError) as changed:
                _post(f"{url}/session/action", bridge.token, {**request, "requestId": "changed"})
            with changed.value as response:
                assert response.code == 409
                refused = json.load(response)
            assert refused["recoverySlot"] == 7
            assert not refused["accepted"]
        assert commands == [("save", 5), ("save", 5), ("load", 4), ("save", 6), ("save", 7)]
        replacement = _get(read_url, bridge.token)["overlay"]["saveStates"]["entries"][0]
        assert replacement["checkpointId"] != identity
        assert not replacement["favorite"] and replacement["note"] == ""

        control.replace_on_save = False
        control.full = True
        assert not bridge.session_action(
            "game", "session-1", "loadState", slot=4, request_id="full"
        )["accepted"]
        assert commands[-1] == ("save", 7)
        control.full = False
        control.publish_save = False
        missing = bridge.session_action(
            "game", "session-1", "loadState", slot=4, request_id="missing"
        )
        assert not missing["accepted"]
        assert "recoverySlot" not in missing
        assert commands[-1] == ("save", 8)
        control.publish_save = True
        direct = bridge.session_action(
            "game", "session-1", "loadState", slot=4, request_id="direct"
        )
        assert direct["accepted"] and not direct["confirmed"]
        assert direct["recoverySlot"] == 8
        assert commands[-2:] == [("save", 8), ("load", 4)]


def test_library_open_refresh_and_catalog_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    opened: list[bool] = []
    refreshed: list[bool] = []
    bridge = LauncherBridge(
        sections=(),
        context_path=tmp_path / "return.json",
        on_launch=lambda *_: None,
        open_library=lambda: opened.append(True),
        refresh_library=lambda: refreshed.append(True),
        library_window_open=lambda: True,
    )

    def post(base: str, token: str, route: str, payload: dict) -> tuple[int, dict]:
        request = urllib.request.Request(  # noqa: S310
            base + route,
            data=json.dumps(payload).encode(),
            headers={"X-SteamZero-Token": token, "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    with bridge.serving() as base:
        assert post(base, "wrong", "/library/open", {})[0] == 403
        assert post(base, bridge.token, "/library/open", {"path": "/unexpected"})[0] == 400
        assert post(base, bridge.token, "/library/open", {}) == (200, {"settingsOpened": True})
        assert opened == [True]
        assert post(base, bridge.token, "/library/refresh", {"unexpected": True})[0] == 400
        assert post(base, bridge.token, "/library/refresh", {}) == (
            200,
            {"refreshed": True, "windowOpen": True},
        )
        assert refreshed == [True]

    sections = build_sections([{"id": "new-game", "title": "New Game", "section": "library"}])
    bridge.replace_catalog(
        sections=sections,
        titles={"new-game": "New Game"},
        covers={},
        metadata={},
        records=[{"id": "new-game", "title": "New Game"}],
        variants={},
        summary={"count": 1},
    )
    model = bridge.model()
    assert model["sections"][0]["items"][0]["id"] == "new-game"
    assert model["catalogSummary"] == {"count": 1}
    assert bridge.search("New Game")["games"][0]["id"] == "new-game"


def test_library_open_and_refresh_report_unavailable(tmp_path: Path) -> None:
    bridge = LauncherBridge(
        sections=(), context_path=tmp_path / "return.json", on_launch=lambda *_: None
    )
    assert bridge.open_library({})[0] == 409
    assert bridge.refresh_library({})[0] == 409

    def fail() -> None:
        raise OSError("unavailable")

    bridge = LauncherBridge(
        sections=(),
        context_path=tmp_path / "return.json",
        on_launch=lambda *_: None,
        open_library=fail,
        refresh_library=fail,
    )
    assert bridge.open_library({})[0] == 503
    assert bridge.refresh_library({})[0] == 503


def test_running_launcher_reloads_canonical_catalog_after_import(
    tmp_path: Path, monkeypatch
) -> None:
    from steamzero.adapters import launcher_ui
    from steamzero.launcher import app

    for name in ("STATE", "DATA", "CONFIG", "CACHE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    monkeypatch.setattr(app, "_host_accessibility", lambda: {})
    monkeypatch.setattr(app, "_steam_catalog", lambda: ())
    from steamzero.adapters.controller_board import ControllerBoard

    monkeypatch.setattr(ControllerBoard, "host", lambda: None)
    library = tmp_path / "library.json"
    library.write_text("[]")

    def show(bridge, **_kwargs):
        assert bridge.model()["sections"] == []
        library.write_text(json.dumps([{"id": "new-game", "name": "New Game", "system": "nes"}]))
        assert bridge.refresh_library({})[0] == 200
        assert bridge.search("New Game")["games"][0]["id"] == "new-game"
        assert any(
            item["id"] == "new-game"
            for section in bridge.model()["sections"]
            for item in section["items"]
        )
        library.write_text("{")
        assert bridge.refresh_library({})[0] == 503
        assert bridge.search("New Game")["games"][0]["id"] == "new-game"
        library.write_text("[]")
        assert bridge.refresh_library({})[0] == 200
        assert bridge.search("New Game")["games"] == []
        return 0

    monkeypatch.setattr(launcher_ui, "launch_launcher_ui", show)
    assert app.main(["--library", str(library), "--context", str(tmp_path / "return.json")]) == 0


def test_checkpoint_browser_and_launch_are_scoped_and_correlated(tmp_path: Path) -> None:
    calls: list[tuple[str, str, str]] = []
    identity = "a" * 64
    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda _game, _focus: None,
        on_launch_checkpoint=lambda game, focus, checkpoint: calls.append(
            (game, focus, checkpoint)
        ),
        checkpoints=lambda game: {"gameId": game, "saveStates": {"entries": []}},
        checkpoint_game_ids=("game",),
    )
    assert bridge.model()["sections"][0]["items"][0]["checkpointBrowser"] is True
    assert bridge.checkpoints("game")["gameId"] == "game"
    with pytest.raises(KeyError):
        bridge.checkpoints("other")
    bridge.launch("game", "library:game", client_request_id="request-1", checkpoint_id=identity)
    bridge.launch("game", "library:game", client_request_id="request-1", checkpoint_id=identity)
    assert calls == [("game", "library:game", identity)]
    with pytest.raises(ValueError):
        bridge.launch("game", "library:game", client_request_id="request-1", checkpoint_id="b" * 64)
    with pytest.raises(ValueError):
        bridge.launch("game", "library:game", checkpoint_id="../bad")

    with bridge.serving() as base:
        request = urllib.request.Request(  # noqa: S310
            f"{base}/checkpoints?gameId=game", headers={"X-SteamZero-Token": bridge.token}
        )
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
            assert json.loads(response.read())["gameId"] == "game"


def test_checkpoint_backup_requires_confirmation_and_deduplicates(tmp_path: Path) -> None:
    calls = []

    def recover(game: str, checkpoint: str, revision: str):
        calls.append((game, checkpoint, revision))
        return {"gameId": game, "slot": 2}

    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda _game, _focus: None,
        recover_checkpoint=recover,
        checkpoint_game_ids=("game",),
    )
    payload = {
        "gameId": "game",
        "checkpointId": "a" * 64,
        "backupRevision": "b" * 64,
        "requestId": "recovery-1",
        "confirmed": True,
    }
    assert bridge.recover_checkpoint({**payload, "confirmed": False})[0] == 400
    assert bridge.recover_checkpoint({**payload, "gameId": "other"})[0] == 400
    assert bridge.recover_checkpoint(payload) == (200, {"gameId": "game", "slot": 2})
    assert bridge.recover_checkpoint(payload)[0] == 200
    assert bridge.recover_checkpoint({**payload, "backupRevision": "c" * 64})[0] == 409
    assert calls == [("game", "a" * 64, "b" * 64)]


def test_native_save_restore_requires_confirmation_and_deduplicates(tmp_path: Path) -> None:
    calls = []

    def restore(game: str, key: str, backup: str):
        calls.append((game, key, backup))
        return {"gameId": game, "saveKey": key, "backupId": backup}

    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda _game, _focus: None,
        restore_native_save=restore,
        checkpoint_game_ids=("game",),
    )
    payload = {
        "gameId": "game",
        "saveKey": "a" * 64,
        "backupId": "b" * 64,
        "requestId": "native-1",
        "confirmed": True,
    }
    assert bridge.restore_native_save({**payload, "confirmed": False})[0] == 400
    assert bridge.restore_native_save({**payload, "saveKey": "../x"})[0] == 400
    assert bridge.restore_native_save({**payload, "extra": 1})[0] == 400
    status, result = bridge.restore_native_save(payload)
    assert (status, result["backupId"]) == (200, "b" * 64)
    # A lost reply can be retried without restoring twice.
    assert bridge.restore_native_save(payload)[0] == 200
    assert bridge.restore_native_save({**payload, "backupId": "c" * 64})[0] == 409
    assert calls == [("game", "a" * 64, "b" * 64)]
    with bridge.serving() as base:
        request = urllib.request.Request(  # noqa: S310
            f"{base}/checkpoints/native/restore",
            data=json.dumps({**payload, "requestId": "native-2"}).encode(),
            headers={"X-SteamZero-Token": bridge.token, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
            assert json.loads(response.read())["saveKey"] == "a" * 64


def test_readiness_publishes_bounded_steps_and_opens_the_central(tmp_path: Path) -> None:
    home = str(Path.home())
    verdict = {
        "playable": False,
        "code": "E-CONTENT-UNSUPPORTED",
        "reason": "o core x não está instalado",
        "steps": [
            {"id": "emulator", "label": "Emulador", "state": "ok", "detail": "RetroArch"},
            {
                "id": "core",
                "label": "Núcleo",
                "state": "blocked",
                "detail": f"faltando em {home}/cores",
                "resolution": "Instale o núcleo.",
            },
            {"id": "../bad", "label": "x", "state": "ok"},
            {"id": "media", "state": "unknown"},
            "not-a-step",
        ],
    }
    opened = []
    bridge = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "return.json",
        on_launch=lambda _game, _focus: None,
        readiness_observer=lambda _game: verdict,
        open_central=lambda: opened.append(True),
    )
    result = bridge.readiness("game")
    assert result["resolveInCentral"] is True
    assert [step["id"] for step in result["steps"]] == ["emulator", "core"]
    assert result["steps"][1]["detail"] == "faltando em ~/cores"
    assert result["steps"][1]["resolution"] == "Instale o núcleo."
    assert bridge.open_central({"x": 1})[0] == 400
    assert bridge.open_central({}) == (200, {"opened": True})
    assert opened == [True]
    verdict.update(playable=True, steps=[])
    assert bridge.readiness("game")["resolveInCentral"] is False
    without = LauncherBridge(
        sections=build_sections([{"id": "game", "title": "Game", "section": "library"}]),
        context_path=tmp_path / "other.json",
        on_launch=lambda _game, _focus: None,
    )
    assert without.open_central({})[0] == 409
