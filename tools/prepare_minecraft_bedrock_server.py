# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare the official Bedrock server files for a later local-match probe."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from steamzero.adapters import minecraft_bedrock_server_runtime as runtime  # noqa: E402
from steamzero.adapters.minecraft_bedrock_server_probe import probe_package  # noqa: E402
from steamzero.adapters.minecraft_bedrock_world import serve_world  # noqa: E402
from steamzero.core import net  # noqa: E402
from steamzero.core.errors import SteamZeroError  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Use an existing official server ZIP.")
    parser.add_argument("--accept-license", action="store_true", help=f"Accept {runtime.EULA}")
    parser.add_argument(
        "--probe", action="store_true", help="Start and stop in a disposable sandbox."
    )
    parser.add_argument(
        "--local-network", action="store_true", help="Check local NetherNet signaling with --probe."
    )
    parser.add_argument("--world-profile", help="Serve the persistent world for this profile ID.")
    parser.add_argument("--gamertag", action="append", default=[], help="Allow an Xbox gamertag.")
    args = parser.parse_args()
    if args.local_network and not args.probe:
        parser.error("--local-network requires --probe")
    if args.world_profile and (args.probe or not args.gamertag):
        parser.error("--world-profile requires --gamertag and is independent of --probe")
    if args.gamertag and not args.world_profile:
        parser.error("--gamertag requires --world-profile")
    cancel = net.CancellationToken()
    try:
        if args.world_profile:
            with serve_world(
                args.world_profile,
                tuple(args.gamertag),
                cancel,
                accept_license=args.accept_license,
                archive=args.archive,
            ) as server:
                print(f"Mundo Bedrock em 127.0.0.1:{server.port}", flush=True)
                try:
                    return int(server.process.wait() != 0)
                except KeyboardInterrupt:
                    return 0
        staged = runtime.prepare_package(
            cancel, accept_license=args.accept_license, archive=args.archive
        )
        if args.probe:
            elapsed = probe_package(staged, cancel, local_network=args.local_network)
            print(f"Servidor pronto em {elapsed} ms e encerrado normalmente.")
    except (OSError, SteamZeroError, net.NetworkFailure) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(staged)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
