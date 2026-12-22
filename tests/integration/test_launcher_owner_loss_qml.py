# SPDX-License-Identifier: GPL-3.0-or-later
"""Qt, canonical lifecycle and terminal replay across bridge processes."""

from __future__ import annotations

import json
import os
import selectors
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from test_emulation_session_lifetime import _WORKER, _alive
from test_launcher_restart import _CREATOR

from steamzero.adapters.game_session_probe import process_identity
from steamzero.core.state import StateStore
from steamzero.launcher.launch import CONTEXT_OWNER

ROOT = Path(__file__).resolve().parents[2]

_SERVER = r"""
import json,sys,time
from pathlib import Path
from steamzero.adapters import launcher_ui
from steamzero.adapters.launcher_session import observe_game_session
from steamzero.adapters.launcher_receipt import spawn_receipt
from steamzero.launcher.app import LaunchRouter
from steamzero.launcher.launch import consume_context
from steamzero.launcher.navigation import HomeSection
from steamzero.core.state import StateStore
database,context,stop,release,counters,worker,entry=map(Path,sys.argv[1:8])
mode=sys.argv[8]
catalog=sys.argv[9] if len(sys.argv)>9 else 'unchanged'
launches=[];recoveries=[];recovery_rows=[];exact_reads=[];latest_reads=[]
dropped=[];terminal_dropped=[];models=[]
def spawn(argv,*,request_id,game_id):
    launches.append(request_id);release.unlink(missing_ok=True)
    launch_worker=worker
    if game_id!='lifetime-probe':
        launch_worker=worker.with_name('next-lifecycle.py')
        launch_worker.write_text(worker.read_text().replace("'lifetime-probe'",repr(game_id)))
    return spawn_receipt(
        (sys.executable,str(launch_worker),str(database),'0',str(release),'json',request_id,'60'),
        request_id=request_id,game_id=game_id)
router=LaunchRouter(on_spawn=lambda _:0,context_path=context,
    executable=lambda:str(entry),receipt_spawner=spawn)
def recover(game,identity):
    recoveries.append(identity)
    result=router.recover_session(game,identity)
    with StateStore(database) as store:recovery_rows.append(store.get_game_session(identity))
    return result
def observe_exact(game,identity):
    exact_reads.append((game,identity))
    return observe_game_session(database,game,session_id=identity)
def observe_latest(game):
    latest_reads.append(game)
    return observe_game_session(database,game)
sections=(HomeSection(id='library',title='Library',items=('first','lifetime-probe')),)
if catalog!='unchanged':
    items=('lifetime-probe','survivor') if mode=='closed-finish-lost' else ('survivor',)
    sections=(HomeSection(id='top',title='Top',items=('first',)),
        HomeSection(id='library',title='Library',items=items))
    if mode!='closed-finish-lost' and catalog=='section':
        sections=(HomeSection(id='top',title='Top',items=('first',)),)
    if mode!='closed-finish-lost' and catalog.startswith('empty'):
        sections=()
bridge=launcher_ui.LauncherBridge(
    sections=sections,
    titles={'first':'First','lifetime-probe':'Synthetic game','survivor':'Surviving game'},
    context_path=context,
    on_launch=router.launch,return_context=consume_context(context),recover_session=recover,
    readiness=lambda _: {'playable':True,'canPrepare':False},
    session_observer=observe_latest,session_by_id=observe_exact,
    open_library=lambda:None,library_window_open=lambda:False,refresh_library=lambda:None)
original_get=launcher_ui._Handler.do_GET
original_send=launcher_ui._Handler._send
def get(handler):
    if handler.path=='/model' and handler._authorized():
        models.append(True)
        if (catalog=='empty-offline' and mode in {'closed-reopened','recover-reopened'}
                and len(models)==2):
            original_send(handler,503,{'code':'FIXTURE-MODEL-UNAVAILABLE'});return
    if handler.path=='/owner-control/finish' and handler._authorized():
        release.touch();original_send(handler,200,{})
    elif handler.path=='/owner-control/count' and handler._authorized():
        original_send(handler,200,{'launches':len(launches),'recoveries':len(recoveries),
            'terminalDrops':len(terminal_dropped),'models':len(models)})
    else:original_get(handler)
def send(handler,status,body):
    if (mode in {'closed-finish-lost','closed-restart-lost'}
            and handler.path.startswith('/session?') and body.get('state')=='closed'):
        terminal_dropped.append(True);handler.close_connection=True;return
    if (mode in {'lost-terminal','restart-lost-terminal'}
            and handler.path.startswith('/session?')
            and body.get('state')=='failed' and body.get('failureCode')=='E-SESSION-ORPHANED'):
        terminal_dropped.append(True);handler.close_connection=True;return
    if handler.path=='/session/recover' and mode!='lost-terminal' and not dropped:
        dropped.append(True);handler.close_connection=True;return
    original_send(handler,status,body)
launcher_ui._Handler.do_GET=get
launcher_ui._Handler._send=send
with bridge.serving() as api:
    print(json.dumps({'api':api,'token':bridge.token}),flush=True)
    deadline=time.monotonic()+45
    while not stop.exists() and time.monotonic()<deadline:time.sleep(.02)
counters.write_text(json.dumps({'launches':launches,'recoveries':recoveries,
    'dropped':len(dropped),'terminalDrops':len(terminal_dropped),'models':len(models),
    'recoveryRows':recovery_rows,'exactReads':exact_reads,'latestReads':latest_reads}))
"""


@pytest.mark.visual
@pytest.mark.parametrize(
    "lose_terminal,normal_close,catalog",
    [
        (False, False, "unchanged"),
        (True, False, "unchanged"),
        (True, True, "unchanged"),
        (True, True, "removed"),
        (True, True, "section"),
        (True, True, "empty"),
        (True, True, "empty-offline"),
        (True, False, "removed"),
        (True, False, "section"),
        (True, False, "empty"),
        (True, False, "empty-offline"),
        (False, False, "removed"),
        (False, False, "empty"),
    ],
    ids=[
        "post-reply-loss",
        "terminal-get-restart",
        "closed-get-restart",
        "removed-closed-restart",
        "section-closed-restart",
        "empty-closed-restart",
        "empty-offline-closed-restart",
        "removed-orphan-restart",
        "section-orphan-restart",
        "empty-orphan-restart",
        "empty-offline-orphan-restart",
        "removed-orphan-post-reply-loss",
        "empty-orphan-post-reply-loss",
    ],
)
def test_qml_retains_terminal_context_after_reply_loss_and_restarts(
    tmp_path, lose_terminal, normal_close, catalog
):
    runner = shutil.which("qmltestrunner6") or "/usr/lib/qt6/bin/qmltestrunner"
    assert Path(runner).is_file(), "QML-VISUAL-ENVIRONMENT-001: Qt6 obrigatório"
    state_home = tmp_path / "xdg-state"
    database = state_home / "steamzero/state.db"
    context = tmp_path / "context.json"
    release = tmp_path / "release-game"
    worker = tmp_path / "lifecycle.py"
    worker.write_text(_WORKER)
    entry = tmp_path / "steamzero-cli"
    entry.write_text(
        f"#!{sys.executable}\nfrom steamzero.cli.main import main\nraise SystemExit(main())\n"
    )
    entry.chmod(0o700)
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "src"),
        "QT_QPA_PLATFORM": "offscreen",
        "QML_XHR_ALLOW_FILE_READ": "1",
        "XDG_STATE_HOME": str(state_home),
        "STEAMZERO_NO_DAEMON": "1",
    }
    source = ROOT / "tests/qml/launcher/check_launcher_owner_loss.qml"
    harness = tmp_path / source.name
    harness.write_text(
        source.read_text().replace(
            'import "../../../src/steamzero/ui/qml/launcher"',
            f'import "{(ROOT / "src/steamzero/ui/qml/launcher").as_uri()}"',
        )
    )
    owner_pid = None
    game_pid = None
    try:
        created = subprocess.run(
            [
                sys.executable,
                "-c",
                _CREATOR,
                str(worker),
                str(database),
                str(context),
                str(release),
                "confirmed",
                str(tmp_path / "unused-preflight"),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=12,
        )
        assert created.returncode == 0, created.stdout + created.stderr
        accepted = json.loads(created.stdout)
        owner_pid = accepted["observerPid"]
        identity = accepted["sessionId"]
        with StateStore(database) as store:
            before = store.get_game_session(identity)
        game_pid = before["pid"]
        owner = json.loads(before["metadata_json"])["lifecycleOwner"]
        assert (
            owner["pid"] == owner_pid
            and process_identity(owner_pid, owner["startTicks"]) == "alive"
        )
        if normal_close:
            assert _alive(owner_pid) and _alive(game_pid)
            phases = ("closed-finish-lost", "closed-restart-lost", "closed-reopened")
        else:
            os.kill(owner_pid, signal.SIGTERM)
            deadline = time.monotonic() + 5
            while _alive(owner_pid) and time.monotonic() < deadline:
                time.sleep(0.02)
            assert not _alive(owner_pid) and _alive(game_pid)
            phases = (
                ("observe", "lost-terminal", "restart-lost-terminal", "recover-reopened")
                if lose_terminal
                else ("observe", "recover")
            )
        terminal_row = None
        for mode in phases:
            context_before = context.read_bytes()
            stop, counters = (tmp_path / f"{mode}-{name}" for name in ("stop", "counts.json"))
            with subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    _SERVER,
                    str(database),
                    str(context),
                    str(stop),
                    str(release),
                    str(counters),
                    str(worker),
                    str(entry),
                    mode,
                    catalog,
                ],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            ) as server:
                try:
                    assert server.stdout is not None
                    with selectors.DefaultSelector() as ready:
                        ready.register(server.stdout, selectors.EVENT_READ)
                        assert ready.select(timeout=8)
                    config = {
                        **json.loads(server.stdout.readline()),
                        "mode": mode,
                        "identity": identity,
                        "returnFocus": (
                            {
                                "removed": "library:survivor",
                                "section": "top:first",
                                "empty": "empty:action",
                                "empty-offline": "empty:action",
                            }[catalog]
                            if catalog != "unchanged" and mode != "closed-finish-lost"
                            else "library:lifetime-probe"
                        ),
                        "nextGame": {"removed": "survivor", "section": "first"}.get(
                            catalog, "lifetime-probe"
                        ),
                        "nextFocus": {"removed": "library:survivor", "section": "top:first"}.get(
                            catalog, "library:lifetime-probe"
                        ),
                        "emptyCatalog": catalog.startswith("empty")
                        and mode != "closed-finish-lost",
                        "reloadError": catalog == "empty-offline",
                        "capture": "",
                    }
                    if os.environ.get("STEAMZERO_CAPTURE_OWNER_LOSS") == "1":
                        folder = (
                            "r3-orphan-catalog"
                            if not normal_close and catalog != "unchanged"
                            else "r3-empty-return"
                            if (catalog == "section" or catalog.startswith("empty"))
                            else "r3-removed-return"
                            if catalog == "removed"
                            else "r3-closed-restart"
                            if normal_close
                            else "r3-terminal-restart"
                            if lose_terminal
                            else "r3-owner-loss"
                        )
                        config["capture"] = str(ROOT / "build/agent-runs" / folder)
                        if (
                            catalog == "section"
                            or catalog.startswith("empty")
                            or (not normal_close and catalog == "removed")
                        ):
                            config["capture"] += f"/{catalog}"
                        if not normal_close and catalog != "unchanged":
                            config["capture"] += "/terminal-get" if lose_terminal else "/post-reply"
                        Path(config["capture"]).mkdir(parents=True, exist_ok=True)
                    (tmp_path / "owner-loss-config.json").write_text(json.dumps(config))
                    result = subprocess.run(
                        [runner, "-input", str(harness)],
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    assert result.returncode == 0, result.stdout + result.stderr
                finally:
                    stop.touch()
                    server.communicate(timeout=10)
            counts = json.loads(counters.read_text())
            reopened = mode in {"recover", "recover-reopened", "closed-reopened"}
            retried = reopened and not catalog.startswith("empty")
            assert len(counts["launches"]) == int(retried)
            assert counts["recoveries"] == (
                [identity] if mode in {"recover", "lost-terminal"} else []
            )
            assert counts["exactReads"]
            assert all(pair == ["lifetime-probe", identity] for pair in counts["exactReads"])
            if not retried:
                assert counts["latestReads"] == [], (
                    "retained identity used the latest-session route"
                )
                assert context.read_bytes() == context_before
            with StateStore(database) as store:
                row = store.get_game_session(identity)
            retained = json.loads(context.read_text())
            assert retained["owner"] == CONTEXT_OWNER and retained["schemaVersion"] == 2
            next_game = (
                {"removed": "survivor", "section": "first"}.get(catalog, "lifetime-probe")
                if retried
                else "lifetime-probe"
            )
            assert retained["gameId"] == next_game
            if retried:
                assert counts["latestReads"] and set(counts["latestReads"]) == {next_game}
            assert retained["focusId"] == (
                "top:first" if catalog == "section" and retried else f"library:{next_game}"
            )
            if normal_close:
                assert row["state"] == "closed" and row["exit_code"] == 0
                assert row["failure_code"] is None and counts["recoveries"] == []
                if terminal_row is None:
                    terminal_row = row
                    deadline = time.monotonic() + 5
                    while _alive(owner_pid) and time.monotonic() < deadline:
                        time.sleep(0.02)
                    assert not _alive(owner_pid) and not _alive(game_pid)
                else:
                    assert row == terminal_row, "terminal observation changed lifecycle/playtime"
                if retried:
                    latest_id = counts["launches"][0]
                    assert latest_id != identity
                    with StateStore(database) as store:
                        latest = store.latest_game_session(next_game)
                    assert latest["game_id"] == next_game
                    assert latest["id"] == latest_id and latest["state"] == "closed"
                    assert latest["exit_code"] == 0 and latest["failure_code"] is None
                else:
                    if mode != "closed-reopened":
                        assert counts["terminalDrops"] > 0
                    else:
                        assert catalog.startswith("empty")
                        assert counts["models"] == (3 if catalog == "empty-offline" else 2)
                    latest_id = identity
                assert json.loads(context.read_text())["launchRequestId"] == latest_id
            elif mode == "observe":
                assert row == before, "GET/owner loss must not mutate the canonical row"
                assert json.loads(context.read_text())["launchRequestId"] == identity
            else:
                assert row["state"] == "failed" and row["failure_code"] == "E-SESSION-ORPHANED"
                assert row["exit_code"] is None
                assert row["played_seconds"] == before["played_seconds"]
                assert row["duration_source"] == before["duration_source"]
                if counts["recoveries"]:
                    assert counts["recoveryRows"] == [row], "GET/retry mutated the recovered row"
                if terminal_row is None:
                    terminal_row = row
                else:
                    assert row == terminal_row, "terminal replay changed canonical failure/playtime"
                if retried:
                    assert counts["dropped"] == int(mode == "recover")
                    assert counts["launches"][0] != identity
                    assert retained["launchRequestId"] == counts["launches"][0]
                    with StateStore(database) as store:
                        latest = store.latest_game_session(next_game)
                    assert latest["game_id"] == next_game
                    assert latest["state"] == "closed" and latest["id"] == counts["launches"][0]
                else:
                    assert counts["dropped"] == int(mode == "recover")
                    assert retained["launchRequestId"] == identity
                    if reopened:
                        assert catalog.startswith("empty")
                        assert counts["models"] == (3 if catalog == "empty-offline" else 2)
                    else:
                        assert counts["terminalDrops"] > 0
                        assert context.exists(), "lost terminal GET consumed the restart context"
    finally:
        release.touch()
        for pid in (owner_pid, game_pid):
            if pid is None:
                continue
            deadline = time.monotonic() + 10
            while _alive(pid) and time.monotonic() < deadline:
                time.sleep(0.02)
            assert not _alive(pid)
