# SPDX-License-Identifier: GPL-3.0-or-later
"""Wayland layer surfaces for the opted-in avatars in a local Minecraft match."""

from __future__ import annotations

import base64
import importlib
import json
import os
import secrets
import signal
import socket
import sys
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Any

_SERVICE = "org.kde.KWin"
_SCRIPTING = "org.kde.kwin.Scripting"
_INTERFACE = "org.steamzero.MinecraftAvatar"
_OBJECT = "/MinecraftAvatar"
_SIZE = 40
_PACKET_LIMIT = 32_768
_DATA_PREFIX = "data:image/png;base64,"
_DBUS_XML = (
    '<node><interface name="org.steamzero.MinecraftAvatar">'
    '<method name="Update"><arg type="s"/><arg type="s"/></method>'
    "</interface></node>"
)


class AvatarRenderer:
    def __init__(self, source: str, directory: Path, label: str) -> None:
        gi = importlib.import_module("gi")
        for module, version in (("Gtk", "3.0"), ("Gdk", "3.0"), ("GtkLayerShell", "0.1")):
            gi.require_version(module, version)
        self.gtk = importlib.import_module("gi.repository.Gtk")
        self.gdk = importlib.import_module("gi.repository.Gdk")
        self.pixbuf = importlib.import_module("gi.repository.GdkPixbuf")
        self.layer = importlib.import_module("gi.repository.GtkLayerShell")
        self.gio = importlib.import_module("gi.repository.Gio")
        self.glib = importlib.import_module("gi.repository.GLib")
        self.cairo = importlib.import_module("cairo")
        if not self.gtk.init_check()[0] or not self.layer.is_supported():
            raise OSError("Wayland layer shell indisponível")
        self.display = self.gdk.Display.get_default()
        self.connection = self.gio.bus_get_sync(self.gio.BusType.SESSION, None)
        (self.compositor,) = self.connection.call_sync(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "GetNameOwner",
            self.glib.Variant("(s)", (_SERVICE,)),
            None,
            self.gio.DBusCallFlags.NONE,
            700,
            None,
        ).unpack()
        introspection = self.gio.DBusNodeInfo.new_for_xml(_DBUS_XML)
        self.registration = self.connection.register_object(
            _OBJECT, introspection.interfaces[0], self._receive_anchors, None, None
        )
        self.source = source
        self.script = directory / "anchors.js"
        self.label = label
        self.cookie = ""
        self.panes: list[list[int]] = []
        self.portraits: list[str | None] = []
        self.anchors: list[Any] = []
        self.windows: dict[int, tuple[Any, tuple[int, int, tuple[int, ...], str]]] = {}

    def _kwin(self, path: str, interface: str, method: str, arguments: Any = None) -> Any:
        return self.connection.call_sync(
            self.compositor,
            path,
            interface,
            method,
            arguments,
            None,
            self.gio.DBusCallFlags.NONE,
            750,
            None,
        ).unpack()

    def _unload(self) -> None:
        if self.cookie:
            self.cookie = ""
            with suppress(self.glib.Error):
                self._kwin(
                    "/Scripting",
                    _SCRIPTING,
                    "unloadScript",
                    self.glib.Variant("(s)", (self.label,)),
                )

    def update(self, packet: bytes) -> None:
        rows = json.loads(packet)
        if not isinstance(rows, list) or len(rows) > 4:
            raise ValueError("lista de jogadores inválida")
        panes, portraits = [], []
        for pids, avatar in rows:
            if (
                not isinstance(pids, list)
                or len(pids) > 96
                or any(type(pid) is not int or not 1 < pid < 2**31 for pid in pids)
            ):
                raise ValueError("processos de jogador inválidos")
            if avatar is not None and (
                not isinstance(avatar, str)
                or not avatar.startswith(_DATA_PREFIX)
                or len(avatar) > 4096
            ):
                raise ValueError("avatar de jogador inválido")
            panes.append(pids)
            portraits.append(avatar)
        self.portraits = portraits
        if panes != self.panes:
            self.anchors = []
            self._render()
            self._unload()
            self.panes = panes
            self._load()
        else:
            self._render()

    def _load(self) -> None:
        from steamzero.core import fs

        self.cookie = secrets.token_hex(16)
        destination = self.connection.get_unique_name()
        parameters = json.dumps([self.panes, os.getpid(), _SIZE], separators=(",", ":"))
        callback = json.dumps([destination, _OBJECT, _INTERFACE, "Update", self.cookie])[1:-1]
        fs.write_atomic_text(
            self.script,
            f"{self.source}\n"
            f"const config = {parameters};\n"
            "watchMinecraftAvatars(workspace, KWin.FullScreenArea, "
            f"config[0], config[1], config[2], payload => callDBus({callback}, payload));\n",
        )
        (number,) = self._kwin(
            "/Scripting",
            _SCRIPTING,
            "loadScript",
            self.glib.Variant("(ss)", (str(self.script), self.label)),
        )
        if number < 0:
            raise OSError("KWin recusou o observador de janelas")
        self._kwin(f"/Scripting/Script{number}", "org.kde.kwin.Script", "run")

    def _receive_anchors(
        self,
        _connection: Any,
        sender: str,
        _object: str,
        _interface: str,
        _method: str,
        parameters: Any,
        reply: Any,
    ) -> None:
        cookie, payload = parameters.unpack()
        if sender == self.compositor and cookie == self.cookie and len(payload) <= 1024:
            try:
                rows = json.loads(payload)
                if isinstance(rows, list) and len(rows) <= 4:
                    self.anchors = rows
                    self._render()
            except (ValueError, TypeError, self.glib.Error):
                self.anchors = []
                self._render()
        reply.return_value(None)

    def _render(self) -> None:
        shown = set()
        for slot, left, top, screen in self.anchors:
            if not all(type(value) is int for value in (slot, left, top, *screen)):
                continue
            if not 0 <= slot < len(self.portraits) or len(screen) != 4:
                continue
            portrait = self.portraits[slot]
            if not portrait or not (
                0 <= left <= screen[2] - _SIZE and 0 <= top <= screen[3] - _SIZE
            ):
                continue
            placement = (left, top, tuple(screen), portrait)
            previous = self.windows.get(slot)
            if previous is not None and previous[1] == placement:
                shown.add(slot)
                continue
            if previous is not None:
                previous[0].destroy()
                del self.windows[slot]
            monitor = self._monitor(screen)
            if monitor is not None:
                try:
                    window = self._badge(monitor, left, top, portrait)
                except (ValueError, self.glib.Error):
                    continue  # An invalid portrait affects only its own panel.
                self.windows[slot] = (window, placement)
                shown.add(slot)
        for slot in self.windows.keys() - shown:
            self.windows.pop(slot)[0].destroy()

    def _monitor(self, screen: list[int]) -> Any:
        matching = []
        for index in range(self.display.get_n_monitors()):
            monitor = self.display.get_monitor(index)
            rect = monitor.get_geometry()
            if [rect.x, rect.y, rect.width, rect.height] == screen:
                matching.append(monitor)
        return matching[0] if len(matching) == 1 else None

    def _badge(self, monitor: Any, left: int, top: int, portrait: str) -> Any:
        raw = base64.b64decode(portrait[len(_DATA_PREFIX) :], validate=True)
        if raw[:24] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x08\x00\x00\x00\x08":
            raise ValueError("formato do avatar inválido")
        loader = self.pixbuf.PixbufLoader.new_with_type("png")
        loader.write(raw)
        loader.close()
        image = loader.get_pixbuf().scale_simple(_SIZE, _SIZE, self.pixbuf.InterpType.NEAREST)
        window = self.gtk.Window()
        window.set_accept_focus(False)
        window.set_focus_on_map(False)
        window.set_decorated(False)
        window.set_resizable(False)
        window.set_default_size(_SIZE, _SIZE)
        window.set_size_request(_SIZE, _SIZE)
        self.layer.init_for_window(window)
        self.layer.set_namespace(window, "steamzero-minecraft-avatar")
        self.layer.set_layer(window, self.layer.Layer.OVERLAY)
        self.layer.set_keyboard_mode(window, self.layer.KeyboardMode.NONE)
        self.layer.set_exclusive_zone(window, -1)
        self.layer.set_monitor(window, monitor)
        for edge, margin in ((self.layer.Edge.LEFT, left), (self.layer.Edge.TOP, top)):
            self.layer.set_anchor(window, edge, True)
            self.layer.set_margin(window, edge, margin)
        window.add(self.gtk.Image.new_from_pixbuf(image))
        window.connect_after(
            "map", lambda widget: widget.input_shape_combine_region(self.cairo.Region())
        )
        window.show_all()
        return window

    def close(self) -> None:
        self.anchors = []
        self._render()
        self._unload()
        self.connection.unregister_object(self.registration)


def main() -> int:
    fd, script, runtime, label = sys.argv[1:]
    with (
        socket.socket(fileno=int(fd)) as channel,
        tempfile.TemporaryDirectory(prefix="mc-avatar-", dir=runtime) as directory,
    ):
        try:
            renderer = AvatarRenderer(
                Path(script).read_text(encoding="utf-8"), Path(directory), label
            )
        except (ImportError, ValueError, OSError):
            return 1
        failed = False

        def stop(*_args: Any) -> bool:
            renderer.gtk.main_quit()
            return False

        def receive(_fd: Any, condition: Any) -> bool:
            nonlocal failed
            if condition & (renderer.glib.IO_HUP | renderer.glib.IO_ERR):
                return stop()
            try:
                packet = channel.recv(_PACKET_LIMIT + 1)
                if not packet or len(packet) > _PACKET_LIMIT:
                    return stop()
                renderer.update(packet)
            except (OSError, ValueError, TypeError, renderer.glib.Error):
                failed = True
                return stop()
            return True

        renderer.glib.io_add_watch(
            channel.fileno(),
            renderer.glib.PRIORITY_DEFAULT,
            renderer.glib.IO_IN | renderer.glib.IO_HUP | renderer.glib.IO_ERR,
            receive,
        )
        renderer.glib.unix_signal_add(renderer.glib.PRIORITY_DEFAULT, signal.SIGTERM, stop)
        try:
            renderer.gtk.main()
        finally:
            renderer.close()
    return int(failed)


if __name__ == "__main__":
    # The system interpreter supplies GTK. Use the same bundled SteamZero code as the owner.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    raise SystemExit(main())
