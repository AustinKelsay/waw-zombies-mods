#!/usr/bin/env python3
"""Run the SSH peer endpoint on a licensed Linux LAN machine with its own profile.

Install the intended test build in the peer playtest prefix before connecting.
The native Windows adapter can implement the same JSON-line protocol on an
interactive desktop. Standard output is exclusively protocol replies.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import json
import signal
import sys
import tempfile
from pathlib import Path

import build_mod
from waw_harness import coop, scenarios, session


def serve(endpoint: coop.LocalEndpoint) -> None:
    output = sys.stdout
    with tempfile.TemporaryDirectory(prefix="waw-coop-peer-") as temp:
        frame = Path(temp) / "frame.png"
        for line in sys.stdin:
            try:
                req = json.loads(line)
                action = req["action"]
                with contextlib.redirect_stdout(sys.stderr):
                    result = None
                    if action == "open":
                        endpoint.open(tuple(map(tuple, req["dvars"])))
                    elif action == "poll":
                        endpoint.poll()
                        tail = endpoint.tail
                        cursor = req["cursor"] if req["generation"] == tail.generation else 0
                        result = {"generation": tail.generation, "log": tail.slice(cursor)}
                    elif action == "click":
                        endpoint.click(req["x"], req["y"])
                    elif action == "press":
                        endpoint.press(req["key"], req["seconds"])
                    elif action == "frame":
                        endpoint.frame(frame)
                        result = base64.b64encode(frame.read_bytes()).decode("ascii")
                    else:
                        raise ValueError(f"Unknown action {action!r}")
                reply = {"result": result}
            except Exception as exc:
                reply = {"error": f"{type(exc).__name__}: {exc}"}
            print(json.dumps(reply), file=output, flush=True)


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
