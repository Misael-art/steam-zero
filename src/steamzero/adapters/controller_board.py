# SPDX-License-Identifier: GPL-3.0-or-later
"""Read physical controllers without opening their input streams, and keep player preferences."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import threading
from collections import Counter
from collections.abc import Callable, Iterable
from itertools import chain
from pathlib import Path
from typing import Any

from steamzero.adapters.input_devices import _read_hex, _read_small
from steamzero.adapters.scene_studio import read_portable_file
from steamzero.core import fs, paths
from steamzero.domain.scene_authoring import SceneAuthoringError

PLAYER_COUNT = 8
_ID = re.compile(r"[0-9a-f]{24}")
MAX_PATTERN_LENGTH = 200
# Face-button symbols the Launcher shows: positions are the same, labels differ.
_BUTTON_FAMILIES = {"Sony": "playstation", "Nintendo": "nintendo"}


def button_family(brand: object, vendor: object = None) -> str:
    """Name of the face-button labels for a controller: xbox, playstation or nintendo."""
    if isinstance(brand, str) and brand in _BUTTON_FAMILIES:
        return _BUTTON_FAMILIES[brand]
    if vendor == 0x054C:
        return "playstation"
    if vendor == 0x057E:
        return "nintendo"
    return "xbox"


def _matches(entry: dict[str, Any], name: str) -> bool:
    for pattern in entry.get("patterns", []):
        if not isinstance(pattern, str) or len(pattern) > MAX_PATTERN_LENGTH:
            continue
        try:
            if re.search(pattern, name):
                return True
        except re.error:
            continue
    return False


def detect_controllers(
    sys_class: Path = Path("/sys/class/input"),
    *,
    include_nodes: bool = False,
    evdev_gamepads: Iterable[Path] = (),
) -> list[dict[str, Any]]:
    """Collapse joydev and caller-classified evdev interfaces of one pad."""
    rows: dict[str, dict[str, Any]] = {}
    for node in chain(sorted(sys_class.glob("js[0-9]*"))[:64], evdev_gamepads):
        device = node / "device"
        name = _read_small(device / "name").strip()
        if not name or any(word in name.casefold() for word in ("motion sensor", "touchpad")):
            continue
        vendor = _read_hex(device / "id" / "vendor")
        product = _read_hex(device / "id" / "product")
        location = _read_small(device / "uniq") or re.sub(
            r"/input\d+$", "", _read_small(device / "phys")
        )
        if not location:
            location = str(device.resolve().parent)
        identity = hashlib.sha256(f"{vendor}:{product}:{location}".encode()).hexdigest()[:24]
        row = rows.setdefault(
            identity, {"id": identity, "name": name[:120], "vendor": vendor, "product": product}
        )
        if include_nodes:
            nodes = row.setdefault("nodes", [])
            if re.fullmatch(r"js[0-9]+", node.name):
                events = (
                    item.name
                    for item in device.glob("event*")
                    if re.fullmatch(r"event[0-9]+", item.name)
                )
                nodes.extend((node.name, *events))
            elif re.fullmatch(r"event[0-9]+", node.name) and node.name not in nodes:
                nodes.append(node.name)
    return list(rows.values())


class ControllerBoard:
    """Shared port choices. A preference is never asserted as an emulator's effective order."""

    def __init__(
        self,
        state: Path,
        *,
        devices: Callable[[], list[dict[str, Any]]] = detect_controllers,
        artwork_root: Path | None = None,
    ) -> None:
        self._state = state
        self._devices = devices
        self._artwork_root = artwork_root
        self._lock = threading.Lock()

    @classmethod
    def host(cls) -> ControllerBoard:
        return cls(
            paths.state_home() / "controllers" / "players.json",
            artwork_root=Path.home() / "emulation" / "frontend" / "RetroFE",
        )

    def _preferences(self) -> list[str | None]:
        try:
            data = json.loads(read_portable_file(self._state, 2048))
        except (OSError, ValueError, SceneAuthoringError):
            return [None] * PLAYER_COUNT
        if not isinstance(data, list) or len(data) != PLAYER_COUNT:
            return [None] * PLAYER_COUNT
        seen: set[str] = set()
        ports: list[str | None] = []
        for value in data:
            valid = isinstance(value, str) and bool(_ID.fullmatch(value)) and value not in seen
            ports.append(value if valid else None)
            if valid:
                seen.add(value)
        return ports

    def _artwork(self, row: dict[str, Any]) -> dict[str, Any]:
        root = self._artwork_root
        if root is None:
            return {}
        try:
            catalog = json.loads(read_portable_file(root / "Config/controller-artwork.json", 65536))
            models = catalog["models"]
            lowered = str(row["name"]).lower()[:120]
            name = re.sub(r"[^a-z0-9]+", "", lowered)
            candidates = [(key, entry) for key, entry in models.items() if key != "default"]
            # USB identity first, then the catalog's name patterns, then its keys.
            model = next(
                (
                    entry
                    for _key, entry in candidates
                    if [row["vendor"], row["product"]] in entry.get("usb_ids", [])
                ),
                None,
            ) or next(
                (entry for _key, entry in candidates if _matches(entry, lowered)),
                None,
            )
            if model is None:
                model = next(
                    (entry for key, entry in candidates if key.replace("-", "") in name),
                    models["default"],
                )
            image = model["image"]
            relative = Path(image["path"])
            allowed = (root / "Assets/shared/images/controllers").resolve()
            path = (root / relative).resolve(strict=True)
            if not path.is_relative_to(allowed) or path.suffix != ".png":
                return {}
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
            with os.fdopen(fd, "rb") as file:
                info = os.fstat(file.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > 16 * 1024 * 1024:
                    return {}
                header = file.read(24)
            if len(header) != 24 or not header.startswith(b"\x89PNG\r\n\x1a\n"):
                return {}
            width, height = int.from_bytes(header[16:20]), int.from_bytes(header[20:24])
            if not 0 < width * height <= 24_000_000:
                return {}
            result: dict[str, Any] = {
                "iconUrl": path.as_uri(),
                "model": str(model["label"])[:100],
                "buttons": button_family(model.get("brand"), row.get("vendor")),
            }
            if "grid" in image:
                rows, columns = map(int, image["grid"])
                row_index, column = map(int, image["cell"])
                if not (
                    1 <= rows <= 16
                    and 1 <= columns <= 16
                    and 0 <= row_index < rows
                    and 0 <= column < columns
                ):
                    return {}
                x, y = column * width // columns, row_index * height // rows
                w = (column + 1) * width // columns - x
                h = (row_index + 1) * height // rows - y
                left, top, right, bottom = map(int, image.get("region", [0, 0, w, h]))
                if not (0 <= left < right <= w and 0 <= top < bottom <= h):
                    return {}
                result["clip"] = [x + left, y + top, right - left, bottom - top]
            return result
        except (
            OSError,
            ValueError,
            TypeError,
            AttributeError,
            KeyError,
            OverflowError,
            SceneAuthoringError,
        ):
            return {}

    def _view(self) -> dict[str, Any]:
        devices = {row["id"]: row for row in self._devices() if _ID.fullmatch(row["id"])}
        saved = self._preferences()
        ports = saved.copy()
        remaining = [key for key in devices if key not in ports]
        for index, key in enumerate(ports):
            if key not in devices:
                ports[index] = remaining.pop(0) if remaining else None
        revision = hashlib.sha256(json.dumps([saved, ports, sorted(devices)]).encode()).hexdigest()[
            :24
        ]
        rows = [
            {
                "id": key,
                "name": row["name"],
                "player": ports.index(key) + 1 if key in ports else 0,
                **self._artwork(row),
            }
            for key, row in devices.items()
        ]
        return {"available": True, "revision": revision, "capacity": PLAYER_COUNT, "devices": rows}

    def view(self) -> dict[str, Any]:
        with self._lock:
            return self._view()

    def describe(self, identity: str | None) -> dict[str, Any] | None:
        """The public row of one connected controller, for prompts and artwork."""
        if not isinstance(identity, str) or not _ID.fullmatch(identity):
            return None
        with self._lock:
            for row in self._devices():
                if row.get("id") == identity:
                    described = {"id": identity, "name": row["name"], **self._artwork(row)}
                    described.setdefault("buttons", button_family(None, row.get("vendor")))
                    return described
        return None

    def retroarch_reservations(self) -> dict[int, str]:
        """Pin distinct VID/PID pairs only when the user has chosen an order."""
        with self._lock:
            devices = self._devices()
            usb = {row["id"]: (row.get("vendor"), row.get("product")) for row in devices}
            counts = Counter(usb.values())
            result: dict[int, str] = {}
            for player, identity in enumerate(self._preferences(), 1):
                pair = usb.get(identity) if identity else None
                if (
                    pair
                    and counts[pair] == 1
                    and all(type(value) is int and 0 < value <= 0xFFFF for value in pair)
                ):
                    vendor, product = pair
                    result[player] = f"{vendor:04x}:{product:04x}"
            return result

    def assign(self, request: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        with self._lock:
            current = self._view()
            player = request.get("player")
            identity = request.get("id")
            if (
                set(request) != {"revision", "id", "player"}
                or type(player) is not int
                or not 1 <= player <= PLAYER_COUNT
                or not isinstance(identity, str)
            ):
                return 400, current
            if current["revision"] != request["revision"]:
                return 409, current
            if not any(row["id"] == identity for row in current["devices"]):
                return 409, current
            active = {row["player"] - 1: row["id"] for row in current["devices"] if row["player"]}
            ports = self._preferences()
            dest = player - 1
            old = next((index for index, key in active.items() if key == identity), None)
            if old is not None and old != dest:
                if dest in active:
                    ports[old] = active[dest]
                elif ports[old] == identity:
                    ports[old] = None
            ports[dest] = identity
            try:
                if self._state.is_symlink():
                    return 503, current
                fs.write_atomic_text(self._state, json.dumps(ports) + "\n")
            except OSError:
                return 503, current
            return 200, self._view()
