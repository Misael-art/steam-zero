# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 SteamZero contributors
"""Notice free controllers during a game: a new connection or a Start press.

Only controllers that are not already playing are opened, read-only and never
grabbed, so the running game keeps its input. Each event names the controller
by the same identity the controller board uses.
"""

from __future__ import annotations

import errno
import os
import select
import threading
import time
from collections.abc import Callable, Collection
from pathlib import Path

from steamzero.adapters.gamepad_navigation import _EVENT, EV_KEY, Gamepad, discover_gamepads

BTN_START = 0x13B
RESCAN_SECONDS = 1.0

Event = Callable[[str, str], None]


class JoinWatcher:
    """Report ``connected``, ``start`` and ``disconnected`` for free controllers."""

    def __init__(
        self,
        on_event: Event,
        *,
        discover: Callable[[], tuple[list[Gamepad], bool]] = discover_gamepads,
        open_device: Callable[[Path], int] = lambda node: os.open(
            node, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC
        ),
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._on_event = on_event
        self._discover = discover
        self._open_device = open_device
        self._clock = clock
        self._lock = threading.Lock()
        self._busy: frozenset[str] = frozenset()
        self._active = False
        self._known: set[str] | None = None
        self._open: dict[str, int] = {}
        self._last_scan = float("-inf")
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def set_playing(self, devices: Collection[str]) -> None:
        """Controllers already in the game are never opened by the watcher."""
        with self._lock:
            self._busy = frozenset(device for device in devices if device)
            for identity in [key for key in self._open if key in self._busy]:
                os.close(self._open.pop(identity))

    def set_active(self, active: bool) -> None:
        """Read controllers only while a split-capable game is running."""
        with self._lock:
            if active == self._active:
                return
            self._active = active
            self._known = None
            self._last_scan = float("-inf")
            for fd in self._open.values():
                os.close(fd)
            self._open.clear()

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="player-join", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2)
        with self._lock:
            for fd in self._open.values():
                os.close(fd)
            self._open.clear()

    def step(self, timeout: float = 0.05) -> None:
        events: list[tuple[str, str]] = []
        now = self._clock()
        with self._lock:
            if not self._active:
                fds: dict[int, str] = {}
            elif now - self._last_scan >= RESCAN_SECONDS:
                self._last_scan = now
                pads, _steam = self._discover()
                present = {pad.identity: pad for pad in pads}
                if self._known is not None:
                    events.extend(
                        (identity, "connected")
                        for identity in present
                        if identity not in self._known and identity not in self._busy
                    )
                    events.extend(
                        (identity, "disconnected")
                        for identity in self._known
                        if identity not in present
                    )
                self._known = set(present)
                for identity in [key for key in self._open if key not in present]:
                    os.close(self._open.pop(identity))
                for identity, pad in present.items():
                    if identity in self._busy or identity in self._open:
                        continue
                    try:
                        self._open[identity] = self._open_device(pad.node)
                    except OSError:
                        continue
            if self._active:
                fds = {fd: identity for identity, fd in self._open.items()}
        readable: list[int] = []
        if fds:
            try:
                readable, _w, _x = select.select(list(fds), [], [], timeout)
            except (OSError, ValueError):
                readable = []
        elif timeout:
            self._stop.wait(min(timeout, 0.2))
        for fd in readable:
            identity = fds[fd]
            pressed = False
            while True:
                try:
                    data = os.read(fd, _EVENT.size * 64)
                except BlockingIOError:
                    break
                except OSError as exc:
                    if exc.errno in {errno.ENODEV, errno.EBADF}:
                        with self._lock:
                            if self._open.get(identity) == fd:
                                os.close(self._open.pop(identity))
                    break
                if not data:
                    break
                for offset in range(0, len(data) - _EVENT.size + 1, _EVENT.size):
                    _sec, _usec, kind, code, value = _EVENT.unpack_from(data, offset)
                    if kind == EV_KEY and code == BTN_START and value == 1:
                        pressed = True
            if pressed:
                events.append((identity, "start"))
        for identity, kind in events:
            self._on_event(identity, kind)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.step()
            except Exception:  # a bad device must not end the game's watcher
                self._stop.wait(0.5)
