# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Public Roblox experience lists for the Launcher, cached and usable offline.

The explore service publishes ranked lists without an account: experiences
being played now, top rated, most popular and made for friends. Icons come from
the public thumbnails service. Sponsored entries are left out. The last good
answer is kept on disk, so the Launcher shows lists at once and keeps them when
the network is down; a refresh runs in the background when the copy is old.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

from steamzero.core import fs, paths
from steamzero.core.net import NetworkFailure, fetch_bytes

SORTS_URL = "https://apis.roblox.com/explore-api/v1/get-sorts"
ICONS_URL = "https://thumbnails.roblox.com/v1/games/icons"
_ALLOWED_HOSTS = frozenset({"apis.roblox.com", "thumbnails.roblox.com"})
_ICON_HOST = "tr.rbxcdn.com"
# Order shown in the Launcher; the explore service names each list by id.
SHELVES = (
    ("top-playing-now", "Mais jogados agora"),
    ("top-rated", "Mais bem avaliados"),
    ("most-popular", "Populares"),
    ("fun-with-friends", "Para jogar com amigos"),
)
MAX_PAGES = 6
MAX_ITEMS = 24
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
FRESH_SECONDS = 30 * 60
RETRY_SECONDS = 2 * 60
TIMEOUT_SECONDS = 10.0
_MAX_ID = 10**19

Fetch = Callable[[str], Any]


def fetch_json(url: str) -> Any:
    """GET public JSON from an allowed Roblox host, bounded in time and size."""
    if urlsplit(url).scheme != "https" or urlsplit(url).hostname not in _ALLOWED_HOSTS:
        raise ValueError("host não permitido")
    try:
        data = fetch_bytes(
            url,
            max_bytes=MAX_RESPONSE_BYTES,
            timeout_seconds=TIMEOUT_SECONDS,
            headers={"User-Agent": "SteamZero", "Accept": "application/json"},
        )
    except NetworkFailure as exc:
        raise OSError(str(exc)) from exc
    return json.loads(data)


def _identifier(value: object) -> int | None:
    return value if type(value) is int and 0 < value < _MAX_ID else None


def _count(value: object) -> int:
    return value if type(value) is int and 0 <= value < 2**53 else 0


def _entry(game: Mapping[str, Any]) -> dict[str, Any] | None:
    place, universe = _identifier(game.get("rootPlaceId")), _identifier(game.get("universeId"))
    name = game.get("name")
    if place is None or universe is None or not isinstance(name, str) or not name.strip():
        return None
    if game.get("isSponsored") is True:
        return None
    up, down = _count(game.get("totalUpVotes")), _count(game.get("totalDownVotes"))
    maturity = game.get("ageRecommendationDisplayName")
    return {
        "id": f"port:roblox-place-{place}",
        "universeId": universe,
        "label": name.strip()[:120],
        "players": _count(game.get("playerCount")),
        "rating": round(up * 100 / (up + down)) if up + down else None,
        "maturity": maturity.strip()[:60] if isinstance(maturity, str) else "",
    }


def collect_shelves(fetch: Fetch) -> list[dict[str, Any]]:
    """Read the explore pages until every wanted list was seen."""
    session = str(uuid.uuid4())
    found: dict[str, list[dict[str, Any]]] = {}
    token = ""
    for _page in range(MAX_PAGES):
        query = {"sessionId": session, "device": "computer", "country": "all"}
        if token:
            query["sortsPageToken"] = token
        data = fetch(f"{SORTS_URL}?{urlencode(query)}")
        if not isinstance(data, Mapping):
            raise ValueError("resposta de listas inválida")
        for sort in data.get("sorts") or []:
            if not isinstance(sort, Mapping):
                continue
            sort_id = sort.get("sortId")
            if sort_id not in dict(SHELVES) or sort_id in found:
                continue
            items: list[dict[str, Any]] = []
            seen: set[str] = set()
            for game in sort.get("games") or []:
                entry = _entry(game) if isinstance(game, Mapping) else None
                if entry is not None and entry["id"] not in seen:
                    seen.add(entry["id"])
                    items.append(entry)
                if len(items) >= MAX_ITEMS:
                    break
            found[str(sort_id)] = items
        token = data.get("nextSortsPageToken") or ""
        if len(found) == len(SHELVES) or not isinstance(token, str) or not token:
            break
    if not found:
        raise ValueError("nenhuma lista do Roblox foi publicada")
    return [
        {"id": sort_id, "title": title, "items": found[sort_id]}
        for sort_id, title in SHELVES
        if sort_id in found
    ]


def attach_icons(shelves: list[dict[str, Any]], fetch: Fetch) -> None:
    """Add public icon URLs; a failed icon request leaves the lists usable."""
    universes = sorted({item["universeId"] for shelf in shelves for item in shelf["items"]})
    icons: dict[int, str] = {}
    for start in range(0, len(universes), 100):
        batch = universes[start : start + 100]
        query = urlencode(
            {
                "universeIds": ",".join(map(str, batch)),
                "returnPolicy": "PlaceHolder",
                "size": "256x256",
                "format": "Png",
                "isCircular": "false",
            }
        )
        try:
            data = fetch(f"{ICONS_URL}?{query}")
        except (OSError, ValueError):
            return
        for row in data.get("data") or [] if isinstance(data, Mapping) else []:
            if not isinstance(row, Mapping):
                continue
            target, url = _identifier(row.get("targetId")), row.get("imageUrl")
            if (
                target is not None
                and row.get("state") == "Completed"
                and isinstance(url, str)
                and len(url) <= 512
                and urlsplit(url).scheme == "https"
                and urlsplit(url).hostname == _ICON_HOST
            ):
                icons[target] = url
    for shelf in shelves:
        for item in shelf["items"]:
            item["iconUrl"] = icons.get(item["universeId"], "")


class RobloxDiscovery:
    """Cached public lists, refreshed in the background when they get old."""

    def __init__(
        self,
        cache: Path,
        *,
        fetch: Fetch = fetch_json,
        clock: Callable[[], float] = time.time,
        background: bool = True,
    ) -> None:
        self._cache = cache
        self._fetch = fetch
        self._clock = clock
        self._background = background
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._last_attempt = float("-inf")
        self._last_error = ""

    @classmethod
    def host(cls) -> RobloxDiscovery:
        return cls(paths.state_home() / "roblox" / "discovery.json")

    def _read(self) -> dict[str, Any] | None:
        try:
            if self._cache.is_symlink():
                return None
            data = json.loads(self._cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if (
            not isinstance(data, dict)
            or data.get("schemaVersion") != 1
            or not isinstance(data.get("shelves"), list)
            or not isinstance(data.get("fetchedAt"), (int, float))
        ):
            return None
        return data

    def refresh(self) -> dict[str, Any]:
        """Fetch now and replace the cache; the previous copy stays on failure."""
        shelves = collect_shelves(self._fetch)
        attach_icons(shelves, self._fetch)
        data = {"schemaVersion": 1, "fetchedAt": self._clock(), "shelves": shelves}
        fs.ensure_dir(self._cache.parent, mode=0o700)
        fs.write_atomic_text(self._cache, json.dumps(data, ensure_ascii=False))
        return data

    def _refresh_in_background(self) -> None:
        try:
            self.refresh()
            error = ""
        except (OSError, ValueError) as exc:
            error = str(exc)[:200] or exc.__class__.__name__
        with self._lock:
            self._last_error = error
            self._worker = None

    def view(self) -> dict[str, Any]:
        cached = self._read()
        now = self._clock()
        start = False
        with self._lock:
            old = cached is None or now - float(cached["fetchedAt"]) >= FRESH_SECONDS
            if old and self._worker is None and now - self._last_attempt >= RETRY_SECONDS:
                self._last_attempt = now
                start = True
                if self._background:
                    self._worker = threading.Thread(
                        target=self._refresh_in_background, name="roblox-discovery", daemon=True
                    )
        if start and not self._background:
            self._refresh_in_background()
            cached = self._read()
            old = cached is None or self._clock() - float(cached["fetchedAt"]) >= FRESH_SECONDS
        elif start and self._worker is not None:
            self._worker.start()
        with self._lock:
            refreshing = self._worker is not None and self._worker.is_alive()
            error = self._last_error
        if cached is None:
            return {
                "state": "loading" if refreshing else "offline",
                "reason": ""
                if refreshing
                else "Sem conexão com o Roblox. As listas aparecem quando a rede voltar.",
                "shelves": [],
            }
        return {
            "state": "stale" if old else "ready",
            "refreshing": refreshing,
            "reason": "Mostrando as listas salvas; a atualização falhou." if old and error else "",
            "fetchedAt": datetime.fromtimestamp(float(cached["fetchedAt"]), UTC).isoformat(),
            "shelves": cached["shelves"],
        }

    def entry(self, reference: str) -> dict[str, Any] | None:
        cached = self._read()
        for shelf in cached["shelves"] if cached else []:
            for item in shelf.get("items", []):
                if isinstance(item, dict) and item.get("id") == reference:
                    return item
        return None
