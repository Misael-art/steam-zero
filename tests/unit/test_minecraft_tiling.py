# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import json
import socket
from collections.abc import Sequence
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest

from steamzero.adapters import minecraft_avatar_overlay, minecraft_tiling
from steamzero.adapters.desktop_kde import CommandResult
from steamzero.ui.minecraft_avatar_overlay import AvatarRenderer


@pytest.mark.parametrize("session", ["wayland", "x11"])
def test_kwin_layout_only_runs_after_two_clients_and_unloads_its_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, session: str
) -> None:
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setenv("XDG_SESSION_TYPE", session)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("DISPLAY", raising=False)
    display = "WAYLAND_DISPLAY" if session == "wayland" else "DISPLAY"
    monkeypatch.setenv(display, "fixture")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(minecraft_tiling.shutil, "which", lambda _: "/usr/bin/qdbus6")
    monkeypatch.setattr(minecraft_tiling, "_child_tree", lambda pid: (pid, pid + 20))
    clock = 1.0
    monkeypatch.setattr(minecraft_tiling.time, "monotonic", lambda: clock)
    calls: list[tuple[str, ...]] = []
    sources: list[str] = []
    failed = False

    def runner(argv: Sequence[str], timeout: float) -> CommandResult:
        calls.append(tuple(argv))
        assert timeout == 1.5
        if argv[3].endswith(".loadScript"):
            sources.append(Path(argv[4]).read_text())
            assert argv[5].startswith("steamzero-minecraft-")
            return CommandResult(0, "31\n")
        if argv[3].endswith(".run"):
            assert argv[2] == "/Scripting/Script31"
            return CommandResult(int(failed), "")
        assert argv[3].endswith(".unloadScript") and argv[4] == calls[-3][-1]
        return CommandResult(0, "true")

    layout = minecraft_tiling.KWinTiling(runner=runner, enabled=True)
    first = SimpleNamespace(pid=100, poll=lambda: None)
    second = SimpleNamespace(pid=200, poll=lambda: None)
    third = SimpleNamespace(pid=300, poll=lambda: None)
    fourth = SimpleNamespace(pid=400, poll=lambda: None)
    layout.sync((first,))
    assert not calls and layout.state == "waiting"

    clock = 1.1
    layout.sync((first, second))
    assert layout.state == "requested"
    assert "const panes = [[[100,120],[200,220]],false]" in sources[-1]

    clock = 1.2
    layout.sync((first, second, third))
    assert "const panes = [[[100,120],[200,220],[300,320]],false]" in sources[-1]

    clock = 1.3
    layout.sync((first, second, third, fourth))
    assert "const panes = [[[100,120],[200,220],[300,320],[400,420]],false]" in sources[-1]

    clock = 1.4
    layout.sync((first,))
    assert "const panes = [[[100,120]],true]" in sources[-1]
    assert not list((tmp_path / "steamzero").glob("steamzero-minecraft-*"))
    last_calls = len(calls)
    clock = 1.5
    layout.sync((first,))
    assert len(calls) == last_calls
    clock = 2.2
    layout.sync((first,))
    assert len(calls) == last_calls + 3

    clock = 12.0
    failed = True
    layout.sync((first, second))
    assert layout.state == "failed"
    assert calls[-1][3].endswith(".unloadScript")
    last_calls = len(calls)
    clock = 13.0
    layout.sync((first, second))
    assert len(calls) == last_calls
    failed = False
    layout.sync((first,))
    assert layout.state == "requested" and len(calls) == last_calls + 3


def test_disabled_or_unsupported_layout_uses_no_session_bus(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
    monkeypatch.setenv("WAYLAND_DISPLAY", "fixture")

    def runner(_argv: Sequence[str], _timeout: float) -> CommandResult:
        pytest.fail("uma sessão incompatível não deve executar um script")

    first = SimpleNamespace(pid=100, poll=lambda: None)
    second = SimpleNamespace(pid=200, poll=lambda: None)
    for enabled, status in ((True, "unavailable"), (False, "disabled")):
        layout = minecraft_tiling.KWinTiling(runner=runner, enabled=enabled)
        layout.sync((first, second))
        assert layout.state == status

    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.delenv("WAYLAND_DISPLAY")
    monkeypatch.setenv("DISPLAY", ":100")
    layout = minecraft_tiling.KWinTiling(runner=runner, enabled=True)
    layout.sync((first, second))
    assert layout.state == "unavailable"


def test_keyboard_focus_is_reconciled_before_the_joining_gamepad_is_tiled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setenv("WAYLAND_DISPLAY", "fixture")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(minecraft_tiling.shutil, "which", lambda _: "/usr/bin/qdbus6")
    monkeypatch.setattr(minecraft_tiling, "_child_tree", lambda pid: (pid,))
    clock = 1.0
    monkeypatch.setattr(minecraft_tiling.time, "monotonic", lambda: clock)
    sources = []

    def runner(argv: Sequence[str], _timeout: float) -> CommandResult:
        if argv[3].endswith(".loadScript"):
            sources.append(Path(argv[4]).read_text())
        return CommandResult(0, "7")

    layout = minecraft_tiling.KWinTiling(enabled=True, runner=runner)
    host = SimpleNamespace(pid=100, poll=lambda: None)
    joining = SimpleNamespace(pid=200, poll=lambda: None)
    another = SimpleNamespace(pid=300, poll=lambda: None)
    layout.sync((host,), keyboard=host, gamepads=(joining, another))
    assert "const panes = [[],true]" in sources[-1]
    assert (
        sources[-1]
        .rstrip()
        .endswith("keepMinecraftKeyboardFocus(workspace, [100], [[200], [300]]);")
    )
    assert layout.state == "waiting"

    clock = 1.1
    layout.sync((host,), keyboard=host, gamepads=(joining,))
    assert sources[-1].rstrip().endswith("keepMinecraftKeyboardFocus(workspace, [100], [[200]]);")
    last_count = len(sources)
    clock = 1.2
    layout.sync((host,), keyboard=host, gamepads=(joining,))
    assert len(sources) == last_count

    clock = 4.0
    layout.sync((host, joining))
    assert "const panes = [[[100],[200]],false]" in sources[-1]
    assert "keepMinecraftKeyboardFocus(workspace, [100]," not in sources[-1]
    assert layout.state == "requested"

    clock = 4.1
    layout.sync((host, joining), keyboard=joining, gamepads=(host,))
    assert sources[-1].rstrip().endswith("keepMinecraftKeyboardFocus(workspace, [200], [[100]]);")

    clock = 4.2
    layout.sync((host, joining), keyboard=host, gamepads=(joining,))
    assert sources[-1].rstrip().endswith("keepMinecraftKeyboardFocus(workspace, [100], [[200]]);")


@pytest.mark.parametrize("marker", ["STEAMZERO_GAMEMODE_SESSION", "GAMESCOPE_WAYLAND_DISPLAY"])
def test_gamescope_does_not_target_the_parent_plasma_session(
    monkeypatch: pytest.MonkeyPatch, marker: str
) -> None:
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setenv("WAYLAND_DISPLAY", "gamescope-fixture")
    monkeypatch.setenv(
        marker, "1" if marker == "STEAMZERO_GAMEMODE_SESSION" else "gamescope-fixture"
    )

    def runner(_argv: Sequence[str], _timeout: float) -> CommandResult:
        pytest.fail("uma sessão Gamescope não deve chamar o KWin do desktop")

    layout = minecraft_tiling.KWinTiling(runner=runner, enabled=True)
    assert layout.backend == "gamescope" and layout.state == "unavailable"
    first = SimpleNamespace(pid=100, poll=lambda: None)
    second = SimpleNamespace(pid=200, poll=lambda: None)
    layout.sync((first, second))
    assert not layout.focus_game((first,))
    assert not minecraft_avatar_overlay.MinecraftAvatarOverlay().available


@pytest.mark.parametrize(
    ("subsurface", "first"),
    [
        (CommandResult(0, ""), "--x11-display"),
        (CommandResult(0, "interface: 'wl_subcompositor'"), "--wayland-display"),
        (CommandResult(124, ""), "--wayland-display"),
        (None, "--wayland-display"),
    ],
)
def test_gamescope_prefers_xwayland_when_parent_lacks_subsurfaces(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    subsurface: CommandResult | None,
    first: str,
) -> None:
    monkeypatch.setattr(minecraft_tiling, "_X11_SOCKET_DIR", tmp_path)
    monkeypatch.setattr(
        minecraft_tiling.shutil,
        "which",
        lambda name: None if subsurface is None else f"/usr/bin/{name}",
    )
    environment = {
        "GAMESCOPE_WAYLAND_DISPLAY": "gamescope-91",
        "WAYLAND_DISPLAY": "gamescope-91",
        "STEAM_GAME_DISPLAY_0": ":91",
    }

    def runner(argv: Sequence[str], timeout: float) -> CommandResult:
        assert tuple(argv) == (
            "env",
            "-u",
            "WAYLAND_SOCKET",
            "--",
            f"XDG_RUNTIME_DIR={tmp_path}",
            "WAYLAND_DISPLAY=gamescope-91",
            "/usr/bin/wayland-info",
            "-i",
            "wl_subcompositor",
        )
        assert timeout == 1.0 and subsurface is not None
        return subsurface

    with socket.socket(socket.AF_UNIX) as wayland, socket.socket(socket.AF_UNIX) as xwayland:
        wayland.bind(str(tmp_path / "gamescope-91"))
        xwayland.bind(str(tmp_path / "X91"))
        layout = minecraft_tiling.KWinTiling(
            runner=runner, enabled=True, display_environment=environment
        )
        parents = layout._gamescope_parents(tmp_path)
        assert set(parents) == {("--wayland-display", "gamescope-91"), ("--x11-display", ":91")}
        assert parents[0][0] == first


@pytest.mark.parametrize(
    ("attempts", "compositor_ready", "reported_display", "scripting_delay"),
    [
        (("--wayland-display",), True, ":71", 0),
        (("--wayland-display",), True, ":71", 1),
        (("--wayland-display",), False, ":71", 0),
        (("--x11-display",), True, ":71", 0),
        (("--wayland-display", "--x11-display"), True, ":71", 0),
        (("--x11-display",), False, ":91", 0),
        (("--wayland-display",), False, "", 0),
    ],
)
def test_gamescope_clients_use_only_the_compositors_displays(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    attempts: tuple[str, ...],
    compositor_ready: bool,
    reported_display: str,
    scripting_delay: int,
) -> None:
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "gamescope")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("GAMESCOPE_WAYLAND_DISPLAY", "gamescope-91")
    monkeypatch.delenv("STEAM_GAME_DISPLAY_0", raising=False)
    monkeypatch.setenv("WAYLAND_DISPLAY", "kde-desktop")
    monkeypatch.setenv("WAYLAND_SOCKET", "14")
    monkeypatch.setenv("DISPLAY", ":3")
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/desktop/bus")
    monkeypatch.setenv("XAUTHORITY", "/desktop/authority")
    monkeypatch.setattr(minecraft_tiling.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(minecraft_tiling, "_child_tree", lambda pid: (pid,))
    monkeypatch.setattr(minecraft_tiling, "_X11_SOCKET_DIR", tmp_path)
    monkeypatch.setattr(minecraft_tiling, "_NESTED_START_TIMEOUT", 0.2)
    calls = []
    children = []
    stopped = []
    opened = []

    def runner(argv: Sequence[str], _timeout: float) -> CommandResult:
        if argv[0] == "env":
            return CommandResult(127, "")
        calls.append(tuple(argv))
        assert argv[1:3] == ("--bus", children[-2].address)
        if len(argv) == 5:
            scripting_ready = compositor_ready or reported_display != ":71"
            ready = tuple(opened) == attempts and scripting_ready and len(calls) > scripting_delay
            return CommandResult(int(not ready), "")
        return CommandResult(0, "7")

    def spawn(argv, *, env=None, stdout=None):
        child = SimpleNamespace(pid=100 + len(children), poll=lambda: None)
        if env is None:
            address = argv[-1].removeprefix("--address=")
            bus = Path(address.removeprefix("unix:path="))
            bus.touch()
            child.address = address
        else:
            backend = argv[1]
            opened.append(backend)
            assert env["DBUS_SESSION_BUS_ADDRESS"] == children[-1].address
            assert "WAYLAND_SOCKET" not in env
            if backend == "--wayland-display":
                assert argv[2] == env["WAYLAND_DISPLAY"] == "gamescope-91"
                assert "DISPLAY" not in env and "XAUTHORITY" not in env
            else:
                assert backend == "--x11-display"
                assert argv[2] == env["DISPLAY"] == ":91"
                assert env["XAUTHORITY"] == "/desktop/authority"
                assert "WAYLAND_DISPLAY" not in env
            report = Path(argv[-1])
            report.with_suffix(".display").write_text(f"{reported_display}\n/private/authority\n")
            child.display = argv[argv.index("--socket") + 1]
        children.append(child)
        return child

    original_is_socket = Path.is_socket
    monkeypatch.setattr(
        Path, "is_socket", lambda path: original_is_socket(path) or path.name == "bus"
    )
    monkeypatch.setattr(minecraft_tiling, "spawn_supervised", spawn)
    monkeypatch.setattr(
        minecraft_tiling, "terminate_child", lambda process, **_: stopped.append(process)
    )
    layout = minecraft_tiling.KWinTiling(runner=runner, enabled=True)
    with socket.socket(socket.AF_UNIX) as parent, socket.socket(socket.AF_UNIX) as x11:
        x11.bind(str(tmp_path / "X91"))
        monkeypatch.setenv("STEAM_GAME_DISPLAY_0", ":91")
        layout = minecraft_tiling.KWinTiling(runner=runner, enabled=True)
        layout.prepare(Event())
        assert layout.state == "unavailable" and not children
        parent.bind(str(tmp_path / "gamescope-91"))
        monkeypatch.delenv("STEAM_GAME_DISPLAY_0")
        layout = minecraft_tiling.KWinTiling(runner=runner, enabled=True)
        layout.prepare(Event())
        assert layout.state == "unavailable" and not children
        if "--wayland-display" in attempts:
            monkeypatch.setenv("WAYLAND_DISPLAY", "gamescope-91")
        if "--x11-display" in attempts:
            monkeypatch.setenv("STEAM_GAME_DISPLAY_0", ":91")
        layout = minecraft_tiling.KWinTiling(runner=runner, enabled=True)
        layout.prepare(Event())
        assert tuple(opened) == attempts and len(children) == 2 * len(attempts)
        cleanup_order = [
            child
            for index in range(0, len(children), 2)
            for child in children[index : index + 2][::-1]
        ]
        if compositor_ready:
            assert stopped == cleanup_order[:-2]
            environment = layout.client_environment
            assert environment is not None
            assert environment["DISPLAY"] == ":71"
            assert environment["WAYLAND_DISPLAY"] == children[-1].display
            assert environment["XDG_SESSION_TYPE"] == "wayland"
            assert environment["XAUTHORITY"] == "/private/authority"
            assert environment["DBUS_SESSION_BUS_ADDRESS"] == "unix:path=/desktop/bus"
            assert "WAYLAND_SOCKET" not in environment
            assert "GAMESCOPE_WAYLAND_DISPLAY" not in environment
            overlay_environment = layout.overlay_environment
            assert overlay_environment is not None
            assert overlay_environment["DBUS_SESSION_BUS_ADDRESS"] == children[-2].address
            assert overlay_environment["WAYLAND_DISPLAY"] == children[-1].display
            overlay = minecraft_avatar_overlay.MinecraftAvatarOverlay()
            overlay.use_display(overlay_environment)
            assert overlay.available
            cleanup_calls = []
            monkeypatch.setattr(
                minecraft_avatar_overlay,
                "run_command",
                lambda argv, _timeout: cleanup_calls.append(argv),
            )
            overlay._script_label = "scoped"
            overlay._forget_script()
            assert cleanup_calls[0][1:3] == ("--bus", children[-2].address)
            assert layout.state == "waiting"
            first, second = (SimpleNamespace(pid=pid, poll=lambda: None) for pid in (200, 300))
            layout.sync((first, second))
            assert layout.state == "requested"
            assert [call[5].rsplit(".", 1)[-1] for call in calls if len(call) > 5] == [
                "loadScript",
                "run",
                "unloadScript",
            ]
            children[-1].poll = lambda: 1
            assert layout.lost
        else:
            assert layout.client_environment is None
            assert layout.state == "unavailable"
            assert bool(calls) == (reported_display == ":71")
            assert stopped == cleanup_order
        layout.close()
        assert stopped == cleanup_order
        assert layout.client_environment is None
        assert not list((tmp_path / "steamzero").iterdir())


def test_explicit_display_does_not_route_layout_to_the_owner_bus(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/previous/bus")
    monkeypatch.setenv("WAYLAND_SOCKET", "12")
    monkeypatch.setenv("SDL_VIDEODRIVER", "x11")
    monkeypatch.setattr(minecraft_tiling.shutil, "which", lambda _: "/usr/bin/qdbus6")
    monkeypatch.setattr(minecraft_tiling, "_child_tree", lambda pid: (pid,))
    display = {"XDG_CURRENT_DESKTOP": "KDE", "WAYLAND_DISPLAY": "desktop-current"}
    calls = []
    focus_scripts = []

    def runner(argv: Sequence[str], _timeout: float) -> CommandResult:
        calls.append(tuple(argv))
        if argv[-3].endswith(".loadScript"):
            focus_scripts.append(Path(argv[-2]).read_text())
        return CommandResult(0, "7")

    first = SimpleNamespace(pid=100, poll=lambda: None)
    missing = minecraft_tiling.KWinTiling(enabled=True, runner=runner, display_environment=display)
    assert not missing.focus_game((first,))
    assert missing.overlay_environment is None
    assert not calls
    assert missing.client_environment is not None
    assert (
        not {
            "DBUS_SESSION_BUS_ADDRESS",
            "WAYLAND_SOCKET",
            "SDL_VIDEODRIVER",
        }
        & missing.client_environment.keys()
    )

    address = "unix:path=/current/bus"
    display["DBUS_SESSION_BUS_ADDRESS"] = address
    current = minecraft_tiling.KWinTiling(enabled=True, runner=runner, display_environment=display)
    display["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/changed/bus"
    second = SimpleNamespace(pid=101, poll=lambda: None)
    assert current.focus_game((first, second))
    assert "focusMinecraft(workspace, [[100], [101]]);" in focus_scripts[-1]
    assert current.overlay_environment is not None
    assert current.overlay_environment["DBUS_SESSION_BUS_ADDRESS"] == address
    assert all(call[1:3] == ("--bus", address) for call in calls)


def test_avatar_overlay_lifetime_follows_opt_in_without_sending_account_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setenv("WAYLAND_DISPLAY", "fixture")
    monkeypatch.setattr(minecraft_avatar_overlay, "_child_tree", lambda pid: (pid, pid + 20))
    overlay = minecraft_avatar_overlay.MinecraftAvatarOverlay()
    first, second = SimpleNamespace(pid=100), SimpleNamespace(pid=200)
    host, observer = socket.socketpair(type=socket.SOCK_SEQPACKET)
    started = []

    def attach() -> socket.socket:
        started.append(True)
        return host

    monkeypatch.setattr(overlay, "_start", attach)
    with host, observer:
        overlay.sync(((first, None), (second, None)))
        assert not started
        overlay.sync(((first, "data:image/png;base64,fixture"), (second, None)))
        assert json.loads(observer.recv(32_768)) == [
            [[100, 120], "data:image/png;base64,fixture"],
            [[200, 220], None],
        ]
        overlay.sync(((first, None), (second, None)))
        assert observer.recv(32_768) == b""
        assert started == [True]


def test_invalid_avatar_clears_only_its_own_badge(monkeypatch: pytest.MonkeyPatch) -> None:
    renderer = AvatarRenderer.__new__(AvatarRenderer)
    renderer.glib = SimpleNamespace(Error=RuntimeError)
    renderer.anchors = [[0, 8, 8, [0, 0, 800, 600]], [1, 408, 8, [0, 0, 800, 600]]]
    renderer.portraits = ["old", "guest"]
    renderer.windows = {}
    destroyed = []
    invalid = "data:image/png;base64,invalid*"

    def badge(monitor, left, top, portrait):
        if portrait == invalid:
            return AvatarRenderer._badge(renderer, monitor, left, top, portrait)
        return SimpleNamespace(destroy=lambda: destroyed.append(portrait))

    monkeypatch.setattr(renderer, "_monitor", lambda _screen: object())
    monkeypatch.setattr(renderer, "_badge", badge)
    renderer._render()
    guest = renderer.windows[1][0]

    renderer.portraits = [invalid, "guest"]
    renderer._render()
    assert destroyed == ["old"]
    assert {slot: window for slot, (window, _) in renderer.windows.items()} == {1: guest}

    renderer.portraits = ["new", "guest"]
    renderer._render()
    assert renderer.windows[0][1][-1] == "new"
    assert renderer.windows[1][0] is guest


def test_one_process_with_a_window_per_player_is_tiled_by_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    monkeypatch.setenv("WAYLAND_DISPLAY", "fixture")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(minecraft_tiling.shutil, "which", lambda _: "/usr/bin/qdbus6")
    monkeypatch.setattr(minecraft_tiling, "_child_tree", lambda pid: (pid, pid + 1))
    clock = [1.0]
    monkeypatch.setattr(minecraft_tiling.time, "monotonic", lambda: clock[0])
    sources: list[str] = []

    def runner(argv: Sequence[str], timeout: float) -> CommandResult:
        if argv[3].endswith(".loadScript"):
            sources.append(Path(argv[4]).read_text())
            return CommandResult(0, "7\n")
        return CommandResult(0, "true")

    group = SimpleNamespace(pid=500, poll=lambda: None)
    minecraft_tiling.KWinTiling(runner=runner, enabled=True).sync_players(group, 3)
    assert not sources  # only a layout scoped to an application pattern tiles by title

    layout = minecraft_tiling.KWinTiling(runner=runner, enabled=True, window_pattern="mgba")
    layout.sync_players(group, 3)
    assert (
        sources[-1]
        .rstrip()
        .endswith('tilesPlayers(workspace, KWin.MaximizeArea, [500, 501], 3, "mgba");')
    )
    assert layout.state == "requested"
    layout.sync_players(group, 3)
    assert len(sources) == 1  # unchanged and not due yet
    layout.sync_players(group, 4)
    assert len(sources) == 2  # a new player retiles at once
    layout.sync_players(SimpleNamespace(pid=600, poll=lambda: 0), 2)
    assert len(sources) == 2  # a closed group is left alone
