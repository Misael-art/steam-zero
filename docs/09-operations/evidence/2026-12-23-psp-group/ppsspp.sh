#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# From the repository root on a KDE Wayland session with the PPSSPP Flatpak.
# Opens two PPSSPP menu windows for a few seconds and closes them.
set -euo pipefail
umask 077
test -x .venv/bin/python
SZ_HOST_DISPLAY=$(.venv/bin/python -I -c 'import json, os; print(json.dumps({k: os.environ.get(k, "") for k in ("HOME", "XDG_DATA_HOME", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE")} | {"XDG_DATA_HOME": os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")}))')
export SZ_HOST_DISPLAY SZ_PPSSPP_PROBE=1 PYTHONDONTWRITEBYTECODE=1
exec .venv/bin/python -m pytest tests/integration/test_psp_group_live.py -p no:cacheprovider -qs --tb=short
