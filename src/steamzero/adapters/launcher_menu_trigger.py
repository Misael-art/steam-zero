# SPDX-License-Identifier: GPL-3.0-or-later
"""Private rendezvous for a compositor or controller binding to the running Launcher."""

from __future__ import annotations

import json
import os
import re
import stat
from collections.abc import Iterator
from contextlib import contextmanager, suppress

from steamzero.core import fs, net, paths

_ADDRESS = re.compile(r"http://127\.0\.0\.1:[0-9]{1,5}")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{32,64}")


def _endpoint() -> tuple[str, str] | None:
    path = paths.state_home() / "launcher" / "menu-endpoint.json"
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            return None
        record = json.loads(stream.read(257))
    if not isinstance(record, dict):
        return None
    base, token = record.get("address"), record.get("token")
    if (
        isinstance(base, str)
        and isinstance(token, str)
        and _ADDRESS.fullmatch(base)
        and _TOKEN.fullmatch(token)
    ):
        return base, token
    return None


@contextmanager
def publish_menu_endpoint(address: str, token: str) -> Iterator[None]:
    path = paths.state_home() / "launcher" / "menu-endpoint.json"
    try:
        fs.write_atomic(path, json.dumps({"address": address, "token": token}).encode())
    except OSError:
        yield
        return
    try:
        yield
    finally:
        with suppress(OSError, ValueError):
            if _endpoint() == (address, token):
                fs.remove_file(path)


def request_session_menu(
    minecraft_session_id: str | None = None, minecraft_profile_id: str | None = None
) -> bool:
    try:
        destination = _endpoint()
        if destination is None:
            return False
        base, token = destination
        port = int(base.rsplit(":", 1)[1])
        intent = {}
        if minecraft_session_id is not None:
            intent["minecraftSessionId"] = minecraft_session_id
            if minecraft_profile_id is not None:
                intent["profileId"] = minecraft_profile_id
        body = json.dumps(intent).encode()
        return (
            net.post_loopback_json(port, "/session/menu", body, {"X-SteamZero-Token": token}) == 200
        )
    except (OSError, ValueError):
        return False
