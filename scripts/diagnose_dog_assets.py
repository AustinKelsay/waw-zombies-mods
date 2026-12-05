#!/usr/bin/env python3
"""Compare dog xanim warnings from complete host boots, stock or selected mod build.

Run one invocation per map/build through gameslot.sh. The stock control runs
without fs_game; this is not a remote-client animation test.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

import build_mod
from waw_harness import capture, session
from waw_harness.host_diagnostics import require_private, ui_actions, console, enable_private_console
from waw_harness.input import XInput

DOG_MAPS = ("nazi_zombie_sumpf", "nazi_zombie_factory")
XANIM_WARNING = re.compile(r'Could not load xanim ["\']([^"\']+)["\']', re.IGNORECASE)


def dog_xanim_warnings(log: str) -> list[str]:
    return sorted({name for name in XANIM_WARNING.findall(log)
                   if name.startswith(("zombie_dog_", "ai_zombie_dog_", "player_view_dog_"))})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, required=True)
    parser.add_argument("--game", type=Path, required=True)
    parser.add_argument("--map", choices=DOG_MAPS, required=True)
    parser.add_argument("--dist", type=Path, help="Directory containing mod.ff and waw_gauntlet.iwd; omit for stock")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--frontend-config", type=Path, required=True,
                        help="JSON with profile_dismiss actions calibrated for the private profile")
    args = parser.parse_args()
    prefix, game = require_private(args.prefix, args.game)
    enable_private_console(prefix)
    args.out.mkdir(parents=True, exist_ok=False)
    result = {"map": args.map, "stock": args.dist is None,
              "exe_sha256": build_mod.sha256_file(game / "CoDWaW.exe"),
              "build": {name: build_mod.sha256_file(args.dist / name)
                        for name in ("mod.ff", "waw_gauntlet.iwd")} if args.dist else None}
    engine = session.EngineSession(prefix=prefix, steam_game=game)
    try:
        engine.launch("", (("developer", "1"), ("gauntlet_enabled", "0"),
                           ("bz_enabled", "0"), ("net_port", "28965"), ("monkeytoy", "0")),
                      ready=lambda t: "Loading fastfile 'patch'" in t.text,
                      expected_dist=args.dist, launch_cmd="")
        config = json.loads(args.frontend_config.read_text())
        with XInput(engine.display_name) as xin:
            deadline = time.monotonic() + 40
            window = None
            while window is None and time.monotonic() < deadline:
                window = xin.find_game_window()
                if window is None:
                    time.sleep(0.2)
            if window is None:
                raise RuntimeError("Game window not found")
            ui_actions(xin, window, config["profile_dismiss"])
            capture.capture_frame(engine.display_name, args.out / "frontend.png")
            engine.tail.poll()
            cursor = engine.tail.cursor()
            console(xin, window, [f"map {args.map}"])
        until = time.monotonic() + 90
        while time.monotonic() < until:
            engine.tail.poll()
            if engine.tail.fatal or not engine.alive():
                raise RuntimeError(f"Game failed during boot: {engine.tail.fatal}")
            if (f"]map {args.map}" in engine.tail.slice(cursor)
                    and f"Server: {args.map}" in engine.tail.slice(cursor)
                    and re.search(r"dvar set cl_ingame 1\s*$", engine.tail.slice(cursor), re.MULTILINE)):
                break
            time.sleep(0.2)
        else:
            raise RuntimeError("No active client game after map command")
        # Actor animation trees are loaded during map initialization. Wait for
        # the real client game state and leave time for additional warnings.
        until = time.monotonic() + 12
        while time.monotonic() < until:
            engine.tail.poll()
            if engine.tail.fatal or not engine.alive():
                raise RuntimeError(f"Game failed after boot: {engine.tail.fatal}")
            time.sleep(0.2)
        result["cl_ingame"] = engine.tail.dvar_snapshot().get("cl_ingame")
        result["mod_fastfile_loaded"] = bool(re.search(r"Loading fastfile 'mod'", engine.tail.text))
        if result["cl_ingame"] != "1" or result["mod_fastfile_loaded"] != bool(args.dist):
            raise RuntimeError("Unexpected game state or mod load")
        capture.capture_frame(engine.display_name, args.out / "boot.png")
        result["status"] = "pass"
    except Exception as exc:
        result.update(status="fail", error=str(exc))
    finally:
        engine.tail.poll()
        (args.out / "console.log").write_text(engine.tail.text)
        map_start = engine.tail.text.rfind(f"Server: {args.map}")
        result["dog_xanim_warnings"] = dog_xanim_warnings(engine.tail.text[map_start:]) if map_start >= 0 else []
        result["fatal"] = engine.tail.fatal
        engine.close()
        (args.out / "report.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2), flush=True)
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
