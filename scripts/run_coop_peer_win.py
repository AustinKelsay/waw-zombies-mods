#!/usr/bin/env python3
"""Native Windows client: LAN peer adapter for the co-op scenarios, or a one-command playtest bundle.

Peer (the host starts this over SSH into the *interactive* desktop session; stdout is
exclusively JSON-line replies, the same protocol as run_coop_peer.py):

    py scripts\\run_coop_peer_win.py --game-dir "C:\\...\\Call of Duty World at War"

Operator bundle (a human plays; press F6 at a running Hellhound, F7 / F8 on Acid / Cryo shots,
F9 to finish; send the resulting zip to the host):

    py scripts\\run_coop_peer_win.py --collect-bundle waw_bundle --launch

Python 3 standard library only. The mod must already be installed in
%LOCALAPPDATA%\\Activision\\CoDWaW\\mods\\waw_gauntlet.
"""

from __future__ import annotations

import argparse
import signal
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from waw_harness import win_client  # noqa: E402
from waw_harness.peer_protocol import serve  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--game-dir", type=Path, default=None, help="Folder with CoDWaW.exe (default: WAW_GAME_DIR or Steam).")
    parser.add_argument("--appdata", type=Path, default=None, help="CoDWaW AppData (default: WAW_APPDATA or %%LOCALAPPDATA%%).")
    parser.add_argument("--collect-bundle", type=Path, default=None, metavar="OUT_DIR",
                        help="Collect logs, asset errors, fingerprint, and hotkey frames into OUT_DIR and OUT_DIR.zip.")
    parser.add_argument("--launch", action="store_true",
                        help="With --collect-bundle: start the game (mod, logfile 2, developer 1) first.")
    parser.add_argument("--no-frames", action="store_true", help="With --collect-bundle: skip the hotkey capture loop.")
    parser.add_argument("--host-log", type=Path, default=None, help="With --collect-bundle: host console.log to pair asset errors with.")
    parser.add_argument("--label", default="client")
    return parser


def run_bundle(args: argparse.Namespace, game_dir: Path, appdata: Path) -> int:
    frames: list[win_client.BundleFrame] = []
    if args.launch:
        cmd = win_client.launch_command(game_dir, appdata)
        subprocess.Popen(cmd, cwd=str(game_dir), env=win_client.launch_env())
    if not args.no_frames:
        keys = ", ".join(f"{key}={label}" for key, label in win_client.BUNDLE_HOTKEYS)
        print(f"Play normally. Hold still and tap {keys}; {win_client.BUNDLE_FINISH_KEY}=finish.", flush=True)
        frames = win_client.capture_until_done(win_client.Win32(), Path(args.collect_bundle) / "frames")
    zip_path = win_client.collect_bundle(
        args.collect_bundle, game_dir=game_dir, appdata=appdata, label=args.label, frames=frames, host_log=args.host_log,
    )
    print(f"Bundle ready: {zip_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    game_dir = args.game_dir or win_client.default_game_dir()
    appdata = args.appdata or win_client.default_appdata()
    try:
        if args.collect_bundle is not None:
            return run_bundle(args, game_dir, appdata)
        endpoint = win_client.WinEndpoint(game_dir, appdata)
    except win_client.WinClientError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    def _handle_stop(_signum: int, _frame: object) -> None:
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, _handle_stop)
    try:
        serve(endpoint)
    finally:
        endpoint.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
