#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# From the repository root on a KDE Wayland session with RetroArch and TGB Dual.
# Usage: gb-link.sh /path/to/legitimate-battery-game.gbc
set -euo pipefail
umask 077
test -x .venv/bin/python
SZ_GB_LINK_ROM=$(realpath "$1")
SZ_HOST_DISPLAY=$(.venv/bin/python -I -c 'import json, os; print(json.dumps({k: os.environ.get(k, "") for k in ("HOME", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE")} | {"XDG_DATA_HOME": os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")}))')
mkdir -p build/agent-runs
# The RetroArch Flatpak cannot see the host /tmp; keep the probe files in HOME.
TMPDIR=$(mktemp -d "$PWD/build/agent-runs/gb-link.XXXXXXXX")
export SZ_GB_LINK_ROM SZ_HOST_DISPLAY TMPDIR PYTHONDONTWRITEBYTECODE=1
exec .venv/bin/python -m pytest tests/integration/test_gb_link_live.py -p no:cacheprovider -qs --tb=short
