# SPDX-License-Identifier: GPL-3.0-or-later
"""Public Roblox lists are paged, filtered, cached and served offline."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from steamzero.adapters import roblox_discovery
from steamzero.adapters.roblox_discovery import RobloxDiscovery, collect_shelves
from steamzero.adapters.roblox_favorites import RobloxFavorites
from steamzero.domain.collections import CollectionManager


def _game(place: int, name: str, **extra: object) -> dict[str, object]:
    return {
        "universeId": place + 1000,
        "rootPlaceId": place,
        "name": name,
        "playerCount": 12_345,
        "totalUpVotes": 90,
        "totalDownVotes": 10,
        "isSponsored": False,
        "ageRecommendationDisplayName": "Maturity: Minimal",
        **extra,
    }


PAGES = [
    {
        "sorts": [
            {"sortId": "filters_v5", "games": []},
            {
                "sortId": "top-playing-now",
                "games": [
                    _game(1, "Obby"),
                    _game(2, "Ad", isSponsored=True),
                    _game(1, "Obby again"),
                    {"rootPlaceId": "x", "name": "broken"},
                ],
            },
            {"sortId": "fun-with-friends", "games": [_game(3, "Party")]},
        ],
        "nextSortsPageToken": "page-2",
    },
    {
        "sorts": [
            {"sortId": "top-rated", "games": [_game(4, "Best", totalUpVotes=0, totalDownVotes=0)]},
            {"sortId": "most-popular", "games": [_game(5, "Hit")]},
        ],
        "nextSortsPageToken": "page-3",
    },
]


def _fetcher(calls: list[str], *, icon_host: str = "tr.rbxcdn.com"):
    def fetch(url: str) -> object:
        calls.append(url)
        parts = urlsplit(url)
        query = parse_qs(parts.query)
        if parts.hostname == "thumbnails.roblox.com":
            return {
                "data": [
                    {
                        "targetId": int(universe),
                        "state": "Completed",
                        "imageUrl": f"https://{icon_host}/{universe}.png",
                    }
                    for universe in query["universeIds"][0].split(",")
                ]
            }
        return PAGES[1] if query.get("sortsPageToken") == ["page-2"] else PAGES[0]

    return fetch


def test_lists_are_collected_across_pages_without_sponsored_or_invalid_entries() -> None:
    calls: list[str] = []
    shelves = collect_shelves(_fetcher(calls))
    # Paging stops as soon as every wanted list was seen.
    assert len(calls) == 2
    assert [shelf["id"] for shelf in shelves] == [
        "top-playing-now",
        "top-rated",
        "most-popular",
        "fun-with-friends",
    ]
    played = shelves[0]["items"]
    assert [item["label"] for item in played] == ["Obby"]
    assert played[0]["id"] == "port:roblox-place-1"
    assert played[0]["rating"] == 90
    assert shelves[1]["items"][0]["rating"] is None
    assert shelves[0]["title"] == "Mais jogados agora"


def test_cache_is_served_offline_and_refreshed_when_old(tmp_path: Path) -> None:
    clock = [1_000_000.0]
    calls: list[str] = []
    online = [True]

    def fetch(url: str) -> object:
        if not online[0]:
            raise OSError("sem rede")
        return _fetcher(calls)(url)

    discovery = RobloxDiscovery(
        tmp_path / "discovery.json", fetch=fetch, clock=lambda: clock[0], background=False
    )
    first = discovery.view()
    assert first["state"] == "ready"
    assert first["shelves"][0]["items"][0]["iconUrl"] == "https://tr.rbxcdn.com/1001.png"
    fetched = len(calls)
    assert discovery.view()["state"] == "ready" and len(calls) == fetched
    online[0] = False
    clock[0] += roblox_discovery.FRESH_SECONDS + 1
    stale = discovery.view()
    assert stale["state"] == "stale"
    assert stale["shelves"] == first["shelves"]
    assert "falhou" in stale["reason"]
    # The next attempt waits for the retry interval instead of hammering the service.
    assert discovery.view()["state"] == "stale" and len(calls) == fetched
    online[0] = True
    clock[0] += roblox_discovery.RETRY_SECONDS + 1
    assert discovery.view()["state"] == "ready"
    assert discovery.entry("port:roblox-place-5")["label"] == "Hit"
    assert discovery.entry("port:roblox-place-999") is None


def test_no_cache_and_no_network_reports_offline(tmp_path: Path) -> None:
    def fail(_url: str) -> object:
        raise OSError("sem rede")

    view = RobloxDiscovery(tmp_path / "d.json", fetch=fail, background=False).view()
    assert view["state"] == "offline" and view["shelves"] == []


def test_icons_from_other_hosts_are_dropped(tmp_path: Path) -> None:
    calls: list[str] = []
    discovery = RobloxDiscovery(
        tmp_path / "d.json", fetch=_fetcher(calls, icon_host="evil.example"), background=False
    )
    assert discovery.view()["shelves"][0]["items"][0]["iconUrl"] == ""


def test_fetch_refuses_hosts_outside_the_public_roblox_services() -> None:
    with pytest.raises(ValueError):
        roblox_discovery.fetch_json("https://example.com/x")
    with pytest.raises(ValueError):
        roblox_discovery.fetch_json("http://apis.roblox.com/explore-api/v1/get-sorts")


def test_listed_experiences_open_and_become_favorites_without_a_link(tmp_path: Path) -> None:
    calls: list[str] = []
    discovery = RobloxDiscovery(tmp_path / "d.json", fetch=_fetcher(calls), background=False)
    manager = CollectionManager(tmp_path / "collections.json")
    spawned: list[tuple[str, ...]] = []
    favorites = RobloxFavorites(
        collections=manager,
        which=lambda _: "/usr/bin/xdg-open",
        spawn=lambda argv: spawned.append(argv) or 0,
        client_command=lambda: None,
        discovery=discovery,
    )
    view = favorites.view()
    shelves = view["discovery"]["shelves"]
    assert shelves[0]["items"][0]["favorite"] is False
    assert favorites.request({"action": "page", "id": "port:roblox-place-3"})["route"] == "page"
    assert spawned[-1] == ("/usr/bin/xdg-open", "https://www.roblox.com/games/3")
    saved = favorites.request({"action": "favorite", "id": "port:roblox-place-3"})
    assert manager.state()["favorites"] == ["port:roblox-place-3"]
    # The saved favorite shows the public name instead of the place number.
    assert saved["favorites"][0]["label"] == "Party"
    assert saved["discovery"]["shelves"][3]["items"][0]["favorite"] is True
    with pytest.raises(Exception, match="indisponível"):
        favorites.request({"action": "page", "id": "port:roblox-place-777"})
    assert json.dumps(saved).count("collections.json") == 0
