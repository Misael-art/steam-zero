# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import os
import shlex
import sys
import time
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from steamzero.adapters import roblox_favorites
from steamzero.adapters.roblox_favorites import RobloxFavorites, RobloxLink
from steamzero.core import paths
from steamzero.core.errors import SteamZeroError
from steamzero.domain.collections import CollectionManager


def test_flatpak_short_running_commit_requires_the_full_instance_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = "org.vinegarhq.Sober"
    commit = "a" * 64
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))

    def run(argv: tuple[str, ...], **_kwargs: object) -> CompletedProcess[str]:
        return CompletedProcess(argv, 0, f"{app}\tx86_64\tstable\t{commit[:12]}\t123\t456\n")

    monkeypatch.setattr(roblox_favorites.subprocess, "run", run)
    info = tmp_path / ".flatpak" / "123" / "info"
    info.parent.mkdir(parents=True)

    def publish(actual: str, *, instance: str = "123") -> None:
        info.write_text(
            f"[Application]\nname={app}\n\n[Instance]\ninstance-id={instance}\n"
            f"arch=x86_64\nbranch=stable\napp-commit={actual}\n",
            encoding="utf-8",
        )

    running = roblox_favorites._sober_running_instances
    assert running("flatpak", "x86_64", "stable", commit) is None
    publish(commit)
    assert running("flatpak", "x86_64", "stable", commit) == (("123", "456"),)
    publish(commit[:12] + "b" * 52)
    assert running("flatpak", "x86_64", "stable", commit) is None
    publish(commit, instance="234")
    assert running("flatpak", "x86_64", "stable", commit) is None


def test_roblox_saves_to_canonical_favorites_and_opens_the_page_without_a_known_client(
    tmp_path: Path,
) -> None:
    manager = CollectionManager(tmp_path / "collections.json")
    existing = manager.plan({"actionId": "favorite.set", "gameRef": "steam:123", "value": True})
    manager.apply(existing["planId"], existing["confirmToken"])
    spawned: list[tuple[str, ...]] = []
    registered = False

    def launch(argv: tuple[str, ...]) -> int:
        spawned.append(argv)
        return 456

    favorites = RobloxFavorites(
        collections=manager,
        which=lambda _: "/usr/bin/xdg-open",
        spawn=launch,
        client_command=lambda: (
            ("/usr/bin/flatpak", "run", "--user", "org.vinegarhq.Sober") if registered else None
        ),
    )
    place = "port:roblox-place-920587237"
    share = "port:roblox-share-0123456789abcdef0123456789abcdef"
    favorites.request(
        {"action": "save", "url": "https://roblox.com/games/920587237/Adopt-Me?tracking=ignored"}
    )
    response = favorites.request(
        {
            "action": "save",
            "url": (
                "https://www.roblox.com/share?code=0123456789abcdef0123456789abcdef&type=ExperienceDetails"
            ),
        }
    )
    assert manager.state()["favorites"] == [place, share, "steam:123"]
    assert [entry["canOpenClient"] for entry in response["favorites"]] == [False, False]
    assert spawned == []

    assert favorites.request({"action": "client", "id": place}) == {
        "status": "requested",
        "route": "page",
        **response,
    }
    assert spawned.pop() == ("/usr/bin/xdg-open", "https://www.roblox.com/games/920587237")
    assert favorites.request({"action": "page", "id": place}) == {
        "status": "requested",
        "route": "page",
    }
    assert spawned == [("/usr/bin/xdg-open", "https://www.roblox.com/games/920587237")]

    assert favorites.request({"action": "client", "id": share})["route"] == "page"
    assert spawned[-1] == (
        "/usr/bin/xdg-open",
        "https://www.roblox.com/share?code=0123456789abcdef0123456789abcdef&type=ExperienceDetails",
    )
    registered = True
    assert [entry["canOpenClient"] for entry in favorites.view()["favorites"]] == [True, True]
    assert favorites.request({"action": "client", "id": share})["route"] == "client"
    assert spawned[-1] == (
        "/usr/bin/flatpak",
        "run",
        "--user",
        "org.vinegarhq.Sober",
        "roblox://navigation/share_links?code=0123456789abcdef0123456789abcdef&type=ExperienceDetails",
    )
    result = favorites.request({"action": "client", "id": place})
    assert result == {"status": "requested", "route": "client"}
    assert spawned[-1] == (
        "/usr/bin/flatpak",
        "run",
        "--user",
        "org.vinegarhq.Sober",
        "roblox://placeId=920587237",
    )
    favorites.request({"action": "remove", "id": place})
    assert manager.state()["favorites"] == [share, "steam:123"]


def test_roblox_launches_the_installed_sober_without_a_default_uri_handler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    queries = []
    launches = []

    def run(argv: tuple[str, ...], **_kwargs: object) -> CompletedProcess[str]:
        queries.append(argv)
        system = "--system" in argv
        return CompletedProcess(
            argv,
            0,
            "app/org.vinegarhq.Sober/x86_64/stable\n"
            if system
            else "app/org.vinegarhq.Sober/x86_64\n",
        )

    monkeypatch.setattr(roblox_favorites.subprocess, "run", run)
    favorites = RobloxFavorites(
        collections=CollectionManager(tmp_path / "collections.json"),
        which=lambda binary: "/usr/bin/flatpak" if binary == "flatpak" else None,
        spawn=lambda argv: launches.append(argv) or 345,
    )
    response = favorites.request({"action": "save", "url": "https://www.roblox.com/games/123"})
    assert not response["canOpenPage"] and response["favorites"][0]["canOpenClient"]
    favorites.request({"action": "client", "id": "port:roblox-place-123"})
    assert launches == [
        (
            "/usr/bin/flatpak",
            "run",
            "--system",
            "--arch=x86_64",
            "--branch=stable",
            "org.vinegarhq.Sober",
            "roblox://placeId=123",
        )
    ]
    assert [argv[2] for argv in queries] == ["--user", "--system", "--user", "--system"]


@pytest.mark.parametrize(
    ("url", "place"),
    [
        ("roblox://placeId=123", "port:roblox-place-123"),
        (
            "https://www.roblox.com/share?code=0123456789abcdef0123456789abcdef&type=ExperienceDetails",
            "port:roblox-share-0123456789abcdef0123456789abcdef",
        ),
    ],
)
def test_direct_opening_requires_a_user_observation_for_the_installed_sober(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, url: str, place: str
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    commit = "a" * 64
    running_commit = None
    running_instance, running_pid = "100", 456
    change_during_launch = False
    client_accepts_launch = True

    def run(argv: tuple[str, ...], **_kwargs: object) -> CompletedProcess[str]:
        if argv[1] == "ps":
            assert argv[2] == "--columns=application,arch,branch,commit:full,instance,pid"
            running = (
                f"org.vinegarhq.Sober\tx86_64\tstable\t{running_commit}"
                f"\t{running_instance}\t{running_pid}\n"
            )
            return CompletedProcess(argv, 0, running if running_commit else "")
        assert "--show-ref" in argv and "--show-commit" in argv
        return CompletedProcess(argv, 0, f"app/org.vinegarhq.Sober/x86_64/stable {commit}\n")

    def launch(argv: tuple[str, ...]) -> int:
        nonlocal running_commit
        if argv[0] == "/usr/bin/flatpak":
            assert f"--commit={commit}" in argv
            if not client_accepts_launch:
                raise ChildProcessError
            if change_during_launch:
                running_commit = "c" * 64
        return 456

    def service() -> RobloxFavorites:
        return RobloxFavorites(
            collections=CollectionManager(tmp_path / "collections.json"),
            which=lambda name: f"/usr/bin/{name}",
            spawn=launch,
        )

    monkeypatch.setattr(roblox_favorites.subprocess, "run", run)
    favorites = service()
    favorites.request({"action": "save", "url": url})
    favorites.request({"action": "save", "url": "roblox://placeId=456"})
    other = "port:roblox-place-456"
    request = {"action": "client", "id": place}
    attempt = favorites.request(request)
    assert attempt["opensDirectly"] is False
    assert attempt["openingReady"] is False
    observed = {"action": "record-opening", "id": place, "attemptId": attempt["attemptId"]}
    expected_pending = {"id": place, "attemptId": attempt["attemptId"]}
    assert favorites.view()["pendingOpening"] == expected_pending
    reopened = service()
    assert reopened.view()["pendingOpening"] == expected_pending
    assert reopened.view()["openingReady"] is False
    assert not any(row["opensDirectly"] for row in favorites.view()["favorites"])
    with roblox_favorites._opening_lock(), pytest.raises(SteamZeroError, match="em curso"):
        reopened.request({**observed, "opened": True})
    assert reopened.view()["pendingOpening"] == expected_pending
    with pytest.raises(SteamZeroError, match="A tentativa mudou"):
        favorites.request({**observed, "id": other, "opened": True})
    with pytest.raises(SteamZeroError, match="sessão do cliente"):
        favorites.request({**observed, "opened": True})
    running_commit = commit
    running_instance, running_pid = "101", 789
    assert favorites.view()["openingReady"] is False
    with pytest.raises(SteamZeroError, match="sessão do cliente"):
        favorites.request({**observed, "opened": True})
    running_instance, running_pid = "102", 456
    assert reopened.view()["openingReady"] is True
    reopened.request({**observed, "opened": True})
    assert "pendingOpening" not in favorites.view()
    assert {row["id"]: row["opensDirectly"] for row in service().view()["favorites"]} == {
        place: True,
        other: False,
    }
    with pytest.raises(SteamZeroError, match="A tentativa mudou"):
        favorites.request({**observed, "opened": True})

    running_commit = "c" * 64
    listed = next(row for row in favorites.view()["favorites"] if row["id"] == place)
    assert listed["canOpenClient"] and not listed["opensDirectly"]
    ambiguous = favorites.request(request)
    assert ambiguous["route"] == "client" and "attemptId" not in ambiguous
    running_commit = commit
    assert any(row["opensDirectly"] for row in favorites.view()["favorites"])
    change_during_launch = True
    changed = favorites.request(request)
    assert changed["route"] == "client" and changed["opensDirectly"] is False
    assert "attemptId" not in changed
    assert "pendingOpening" not in favorites.view()
    running_commit = None
    change_during_launch = False

    client_accepts_launch = False
    assert favorites.request(request)["route"] == "page"
    assert not any(row["opensDirectly"] for row in service().view()["favorites"])
    client_accepts_launch = True
    observed["attemptId"] = favorites.request(request)["attemptId"]
    favorites.request({**observed, "opened": False})
    assert not any(row["opensDirectly"] for row in favorites.view()["favorites"])

    previous = favorites.request(request)["attemptId"]
    expired = reopened.request(request)["attemptId"]
    assert expired != previous
    with pytest.raises(SteamZeroError, match="A tentativa mudou"):
        favorites.request({**observed, "attemptId": previous, "opened": True})
    pending = paths.state_home() / "roblox-direct" / "pending-opening"
    expired_stamp = time.time() - roblox_favorites._ATTEMPT_MAX_AGE - 1
    os.utime(pending, (expired_stamp, expired_stamp))
    assert "pendingOpening" not in reopened.view()
    with pytest.raises(SteamZeroError, match="A tentativa mudou"):
        reopened.request({**observed, "attemptId": expired, "opened": True})
    assert not any(row["opensDirectly"] for row in favorites.view()["favorites"])

    running_commit = commit
    running_instance, running_pid = "103", 789
    observed["attemptId"] = favorites.request(request)["attemptId"]
    running_instance = "104"
    with pytest.raises(SteamZeroError, match="sessão do cliente"):
        favorites.request({**observed, "opened": True})
    running_instance = "103"
    favorites.request({**observed, "opened": True})
    running_pid = 456
    confirmed_request = favorites.request(request)
    assert confirmed_request["opensDirectly"] is True
    assert confirmed_request["openingReady"] is True
    observed["attemptId"] = confirmed_request["attemptId"]
    running_instance = "105"
    assert favorites.view()["openingReady"] is False
    with pytest.raises(SteamZeroError, match="sessão do cliente"):
        favorites.request({**observed, "opened": True})
    running_instance = "103"
    commit = "b" * 64
    assert not any(row["opensDirectly"] for row in service().view()["favorites"])
    assert "pendingOpening" not in favorites.view()
    with pytest.raises(SteamZeroError, match="A tentativa mudou"):
        favorites.request({**observed, "opened": True})
    changed = favorites.request(request)
    assert changed["route"] == "client" and not changed.get("opensDirectly", False)
    assert "attemptId" not in changed
    favorites.request({"action": "remove", "id": place})
    commit = "a" * 64
    favorites.request({"action": "save", "url": url})
    assert not any(row["opensDirectly"] for row in service().view()["favorites"])
    favorites.request(request)
    favorites.request({"action": "page", "id": other})
    assert "pendingOpening" not in favorites.view()


@pytest.mark.parametrize(
    "value",
    [
        "https://roblox.com/games/920587237/Adopt-Me?tracking=ignored",
        "https://www.roblox.com/pt/games/920587237/Adopt-Me",
        "https://www.roblox.com/zh-tw/games/920587237/Adopt-Me",
        "https://www.roblox.com/games/start?placeId=920587237",
        "roblox://placeId=920587237",
    ],
)
def test_public_numeric_link_formats_resolve_to_one_favorite(value: str) -> None:
    link = RobloxLink.parse(value)
    assert link.ref == "port:roblox-place-920587237"
    assert link.page == "https://www.roblox.com/games/920587237"
    assert link.uri == "roblox://placeId=920587237"


def test_share_link_drops_its_tracking_timestamp() -> None:
    link = RobloxLink.parse(
        "https://www.roblox.com/share?code=ABCDEF0123456789ABCDEF0123456789"
        "&type=ExperienceDetails&stamp=1746014752709"
    )
    assert link.page == (
        "https://www.roblox.com/share?code=abcdef0123456789abcdef0123456789&type=ExperienceDetails"
    )
    assert link.uri == (
        "roblox://navigation/share_links?code=abcdef0123456789abcdef0123456789&type=ExperienceDetails"
    )


@pytest.mark.parametrize(
    ("url", "ref", "page"),
    [
        (
            "https://roblox.com/join/A1b2C/",
            "port:roblox-join-A1b2C",
            "https://www.roblox.com/join/A1b2C",
        ),
        (
            "https://www.roblox.com/share?code=0123456789abcdef0123456789abcdef&type=ExperienceAffiliate",
            "port:roblox-affiliate-0123456789abcdef0123456789abcdef",
            "https://www.roblox.com/share?code=0123456789abcdef0123456789abcdef&type=ExperienceAffiliate",
        ),
    ],
)
def test_creator_campaign_links_keep_their_public_browser_destination(
    url: str, ref: str, page: str, tmp_path: Path
) -> None:
    collection = CollectionManager(tmp_path / "collections.json")
    opened: list[tuple[str, ...]] = []
    favorites = RobloxFavorites(
        collections=collection,
        which=lambda _: "/usr/bin/xdg-open",
        spawn=lambda argv: opened.append(argv) or 789,
        client_command=lambda: ("/usr/bin/flatpak", "run", "--user", "org.vinegarhq.Sober"),
    )
    (entry,) = favorites.request({"action": "save", "url": url})["favorites"]
    assert entry["id"] == ref and not entry["canOpenClient"]
    assert collection.state()["favorites"] == [ref]
    assert opened == []
    assert favorites.request({"action": "page", "id": ref})["route"] == "page"
    assert opened == [("/usr/bin/xdg-open", page)]


def test_roblox_falls_back_to_the_public_page_when_the_client_cannot_start(
    tmp_path: Path,
) -> None:
    launches = []
    installed = True

    def launch(argv: tuple[str, ...]) -> int:
        launches.append(argv)
        if argv[0] == "/usr/bin/flatpak":
            raise FileNotFoundError
        return 456

    favorites = RobloxFavorites(
        collections=CollectionManager(tmp_path / "collections.json"),
        which=lambda _: "/usr/bin/xdg-open",
        spawn=launch,
        client_command=lambda: (
            ("/usr/bin/flatpak", "run", "--user", "org.vinegarhq.Sober") if installed else None
        ),
    )
    favorites.request({"action": "save", "url": "roblox://placeId=920587237"})
    favorites.request({"action": "save", "url": "roblox://placeId=123"})
    action = {"action": "client", "id": "port:roblox-place-920587237"}
    fallback = favorites.request(action)
    assert (fallback["status"], fallback["route"]) == ("requested", "page")
    assert all(row["canOpenClient"] for row in fallback["favorites"])
    assert launches[-1] == ("/usr/bin/xdg-open", "https://www.roblox.com/games/920587237")
    installed = False
    fallback = favorites.request(action)
    assert (fallback["status"], fallback["route"]) == ("requested", "page")
    assert len(fallback["favorites"]) == 2
    assert not any(row["canOpenClient"] or row["opensDirectly"] for row in fallback["favorites"])
    assert fallback["canOpenPage"] and "pendingOpening" not in fallback
    assert launches[-2:] == [("/usr/bin/xdg-open", "https://www.roblox.com/games/920587237")] * 2


@pytest.mark.parametrize(
    ("exit_code", "browser_code", "route"),
    [(0, 0, "client"), (1, 0, "page"), (1, 7, None)],
)
def test_roblox_checks_the_actual_startup_exit_before_reporting_delivery(
    exit_code: int, browser_code: int, route: str | None, tmp_path: Path
) -> None:
    received = tmp_path / "received.txt"
    opened_page = tmp_path / "page.txt"
    browser = tmp_path / "xdg-open"
    browser.write_text(
        f"#!/bin/sh\nprintf '%s' \"$1\" > {shlex.quote(str(opened_page))}\nexit {browser_code}\n"
    )
    browser.chmod(0o700)
    fixture = """
import sys
from pathlib import Path

Path(sys.argv[1]).write_text(sys.argv[3])
sys.exit(int(sys.argv[2]))
"""
    favorites = RobloxFavorites(
        collections=CollectionManager(tmp_path / "collections.json"),
        which=lambda name: str(browser) if name == "xdg-open" else None,
        client_command=lambda: (sys.executable, "-c", fixture, str(received), str(exit_code)),
    )
    favorites.request({"action": "save", "url": "roblox://placeId=123"})
    request = {"action": "client", "id": "port:roblox-place-123"}
    if route is None:
        with pytest.raises(SteamZeroError, match="Não foi possível abrir a página"):
            favorites.request(request)
        with pytest.raises(SteamZeroError, match="Não foi possível abrir a página"):
            favorites.request({**request, "action": "page"})
    else:
        result = favorites.request(request)
        assert result == {
            "status": "requested",
            "route": route,
            **(favorites.view() if route == "page" else {}),
        }
    assert received.read_text() == "roblox://placeId=123"
    if exit_code:
        assert opened_page.read_text() == "https://www.roblox.com/games/123"
    else:
        assert not opened_page.exists()


@pytest.mark.parametrize(
    "value",
    [
        "file:///tmp/game",
        "https://www.roblox.com@unexpected.example/games/12",
        "https://www.roblox.com.example/games/12",
        "https://www.roblox.com:444/games/12",
        "https://www.roblox.com/games/start?placeId=12&placeId=13",
        "https://www.roblox.com/games/start?placeId=12&accessCode=private",
        "https://www.roblox.com/join/A1b2C?privateServerLinkCode=private",
        "https://www.roblox.com/join/A1%2Fb2C",
        "https://www.roblox.com/share?code=0123456789abcdef0123456789abcdef&type=ExperienceInvite",
        "https://www.roblox.com/games/12?privateServerLinkCode=private",
        "https://www.roblox.com/pt/games/12?privateServerLinkCode=private",
        "roblox://placeId=12&accessCode=private",
        "https://www.roblox.com/share?code=0123456789abcdef0123456789abcdef&type=Server",
        "https://www.roblox.com/share?code=0123456789abcdef0123456789abcdef&type=ExperienceDetails&stamp=oops",
    ],
)
def test_roblox_accepts_only_public_experience_urls(value: str) -> None:
    with pytest.raises(SteamZeroError, match="link público de experiência"):
        RobloxLink.parse(value)
