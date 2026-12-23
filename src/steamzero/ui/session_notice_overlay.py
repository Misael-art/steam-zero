# SPDX-License-Identifier: GPL-3.0-or-later
"""A focus-free banner over the running game, such as a player joining.

The banner is a Wayland layer surface anchored to the top of the screen. It
never takes keyboard focus and lets pointer and touch pass through, so the game
keeps all input. Each packet is a JSON object with ``text`` and ``kind``; an
empty text hides the banner.
"""

from __future__ import annotations

import importlib
import json
import signal
import socket
import sys
from pathlib import Path
from typing import Any

_PACKET_LIMIT = 4096
_KINDS = {"invite": "#173148", "joining": "#1f4a2e", "full": "#4a2a17", "left": "#3a2440"}


class NoticeRenderer:
    def __init__(self) -> None:
        gi = importlib.import_module("gi")
        for module, version in (("Gtk", "3.0"), ("Gdk", "3.0"), ("GtkLayerShell", "0.1")):
            gi.require_version(module, version)
        self.gtk = importlib.import_module("gi.repository.Gtk")
        self.gdk = importlib.import_module("gi.repository.Gdk")
        self.layer = importlib.import_module("gi.repository.GtkLayerShell")
        self.glib = importlib.import_module("gi.repository.GLib")
        self.cairo = importlib.import_module("cairo")
        if not self.gtk.init_check()[0] or not self.layer.is_supported():
            raise OSError("Wayland layer shell indisponível")
        self.window = self.gtk.Window()
        self.window.set_accept_focus(False)
        self.window.set_focus_on_map(False)
        self.window.set_decorated(False)
        self.layer.init_for_window(self.window)
        self.layer.set_namespace(self.window, "steamzero-session-notice")
        self.layer.set_layer(self.window, self.layer.Layer.OVERLAY)
        self.layer.set_keyboard_mode(self.window, self.layer.KeyboardMode.NONE)
        self.layer.set_exclusive_zone(self.window, -1)
        self.layer.set_anchor(self.window, self.layer.Edge.TOP, True)
        self.layer.set_margin(self.window, self.layer.Edge.TOP, 24)
        self.label = self.gtk.Label()
        self.label.set_line_wrap(True)
        self.label.set_max_width_chars(60)
        self.label.set_margin_start(24)
        self.label.set_margin_end(24)
        self.label.set_margin_top(14)
        self.label.set_margin_bottom(14)
        self.window.add(self.label)
        self.provider = self.gtk.CssProvider()
        self.window.get_style_context().add_provider(
            self.provider, self.gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self.label.get_style_context().add_provider(
            self.provider, self.gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self.window.connect_after(
            "map", lambda widget: widget.input_shape_combine_region(self.cairo.Region())
        )

    def update(self, packet: bytes) -> None:
        data = json.loads(packet)
        if not isinstance(data, dict):
            raise ValueError("aviso inválido")
        text = data.get("text")
        if not isinstance(text, str) or not text.strip():
            self.window.hide()
            return
        color = _KINDS.get(str(data.get("kind")), "#173148")
        self.provider.load_from_data(
            (
                f"window {{ background-color: {color}; border-radius: 14px;"
                " border: 2px solid #55d8ff; }"
                " label { color: #ffffff; font-size: 20px; font-weight: bold; }"
            ).encode()
        )
        self.label.set_text(text.strip()[:240])
        self.window.show_all()


def main() -> int:
    (fd,) = sys.argv[1:]
    with socket.socket(fileno=int(fd)) as channel:
        try:
            renderer = NoticeRenderer()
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
            except (OSError, ValueError, TypeError):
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
        renderer.gtk.main()
    return int(failed)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    raise SystemExit(main())
