#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# From the repository root on a KDE Wayland session with mGBA installed by the Central.
# Usage: gba-group.sh /path/to/legitimate-game.gba /path/to/installed/mgba/payload
set -euo pipefail
umask 077
test -x .venv/bin/python
SZ_GBA_ROM=$(realpath "$1")
SZ_MGBA_APPIMAGE=$(realpath "$2")
SZ_HOST_DISPLAY=$(.venv/bin/python -I -c 'import json, os; print(json.dumps({k: os.environ.get(k, "") for k in ("HOME", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE")}))')
mkdir -p build/agent-runs
TMPDIR=$(mktemp -d "$PWD/build/agent-runs/gba-group.XXXXXXXX")
export SZ_GBA_ROM SZ_MGBA_APPIMAGE SZ_HOST_DISPLAY TMPDIR PYTHONDONTWRITEBYTECODE=1
exec .venv/bin/python -m pytest tests/integration/test_gba_group_live.py -p no:cacheprovider -qs --tb=short
