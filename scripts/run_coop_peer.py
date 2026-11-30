#!/usr/bin/env python3
"""Run the SSH peer endpoint on a licensed Linux LAN machine with its own profile.

Install the intended test build in the peer playtest prefix before connecting.
The native Windows adapter (run_coop_peer_win.py) serves the same JSON-line protocol
(waw_harness/peer_protocol.py) on an interactive desktop. Standard output is exclusively protocol replies.
"""

from __future__ import annotations

import argparse
import signal
from pathlib import Path

import build_mod
from waw_harness import coop, scenarios, session
from waw_harness.peer_protocol import serve


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, required=True)
    parser.add_argument("--steam-game", type=Path, default=build_mod.DEFAULT_STEAM_GAME)
    parser.add_argument("--steam-root", type=Path, default=build_mod.DEFAULT_STEAM_ROOT)
    parser.add_argument("--proton", type=Path, default=session.DEFAULT_PROTON)
    args = parser.parse_args()
    config = scenarios.RunnerConfig(args.prefix, args.proton, args.steam_root, args.steam_game,
                                    build_mod.DIST_DIR.parent / build_mod.PROFILE_TEST)
    endpoint = coop.LocalEndpoint(session.EngineSession(
        role="guest", prefix=args.prefix, proton=args.proton, steam_root=args.steam_root,
        steam_game=args.steam_game,
    ), config)

    def _handle_stop(_signum: int, _frame: object) -> None:
        raise SystemExit(0)

    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, _handle_stop)
    try:
        serve(endpoint)
    finally:
        endpoint.close()


if __name__ == "__main__":
    main()
