#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# From the repository root, under the host's resource policy.
set -euo pipefail
umask 077
id=org.libretro.RetroArch
app=$(flatpak info --show-location "$id")/files
runtime=$(flatpak info --show-location "$(flatpak info --show-runtime "$id")")/files
test -x "$app/bin/retroarch"
test -x .venv/bin/python
mkdir -p build/agent-runs
scratch=$(mktemp -d "$PWD/build/agent-runs/retroarch.XXXXXXXX")
trap 'rmdir "$scratch" 2>/dev/null || true' EXIT
bwrap --die-with-parent --unshare-net --ro-bind /usr /usr \
    --symlink usr/lib /lib --symlink usr/lib /lib64 --symlink usr/bin /bin \
    --proc /proc --dev /dev --ro-bind "$PWD" "$PWD" \
    --ro-bind "$app" /frontend --ro-bind "$runtime" /runtime \
    --bind "$scratch" /tmp --clearenv --setenv HOME /tmp --setenv PATH /usr/bin \
    --setenv TMPDIR /tmp --setenv SZ_RA_PROBE 1 --setenv PYTHONDONTWRITEBYTECODE 1 \
    --chdir "$PWD" .venv/bin/python tools/run_tests_isolated.py \
    tests/integration/test_retroarch_state_live.py -p no:cacheprovider -qs --tb=short
