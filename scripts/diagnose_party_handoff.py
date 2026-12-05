#!/usr/bin/env python3
"""One-player native System Link diagnostic, not co-op acceptance.

The host creates the real LAN lobby and invokes its stock xpartygo action.
No party membership or session flags are fabricated. The optional early
Stage Clear test-profile seam runs the normal transition before round start.
Run through gameslot.sh, with private game and prefix copies.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

import build_mod
from waw_harness import coop, scenarios, session
from waw_harness.host_diagnostics import require_private, ui_actions, console, enable_private_console

ORDER = build_mod.STOCK_MAPS
MIN_ERROR = "ERROR: There are not enough players to continue the game."
MARKERS = re.compile(r"Server: |Server Initialization|\]xpartygo|SV_DirectConnect\(|Going from CS_|"
                     r"Sending \d+ bytes in gamestate|GAUNTLET_EVENT\|(?:SESSION_MODE|STAGE_INIT|POINTS_SAVED|"
                     r"POINTS_APPLIED|STAGE_CLEAR|TRANSITION_PATH|TRANSITION_POLICY|LOBBY_HANDOFF)|"
                     r"BZT\|(?:READY|PARTY_STAGE_PROBE)|dvar set (?:all_players_are_connected|cl_ingame|"
                     r"sp_minplayers|party_minplayers|party_playerCount|gauntlet_lobby_arrival|com_errorMessage) |"
                     r"There are not enough players|Couldn't find the bsp|G_WriteGame|Server Shutdown")


def marker_rows(chunk: str, elapsed: float) -> list[dict]:
    return [{"observed_s": round(elapsed, 3), "line": line.strip()}
            for line in chunk.splitlines() if MARKERS.search(line)]


def outcome(log: str, next_map: str, run_id: str) -> str | None:
    """Distinguish native abort, verified lobby, wrong map and BSP failure."""
    events = coop.parse_events(log)
    arrived = any(e.matches("GAUNTLET_EVENT", "STAGE_INIT", map=next_map, run_id=run_id) for e in events)
    if MIN_ERROR in log:
        return "next_stage_then_minimum_error" if arrived else "minimum_players_error"
    if "Couldn't find the bsp" in log:
        return "missing_bsp"
    # Require the real exit and queue call before treating any lobby as a
    # successful hand-back; a native error popup can reopen unrelated menus.
    queued = any(e.matches("GAUNTLET_EVENT", "LOBBY_HANDOFF", path="stage_clear",
                           step="next_level_queued", next_map=next_map) for e in events)
    beacons = coop.parse_menu_beacons(log)
    if beacons and beacons[-1].menu.startswith("main"):
        return "main_menu"
    if queued and beacons and beacons[-1].menu in coop.LOBBIES:
        values = beacons[-1].dvars
        if coop.HANDOFF_KEYS <= values.keys():
            return "lobby" if (values["ui_mapname"] == next_map and values["gauntlet_next_map"] == next_map
                                and values["party_playerCount"] == "1" and bool(values["gauntlet_lobby_status"])) else "wrong_lobby"
    # For ChangeLevel override, require a new actual Stage Init with the same run.
    if arrived:
        return "next_stage"
    return None


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prefix", type=Path, required=True)
    p.add_argument("--game", type=Path, required=True)
    p.add_argument("--frontend-config", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--probe", choices=("observe", "early", "immediate-exit"), default="observe")
    p.add_argument("--method", choices=("lobby", "map"), default="lobby")
    p.add_argument("--sp-minplayers", action="store_true")
    p.add_argument("--handoffs", type=int, choices=range(1, 5), default=4)
    args = p.parse_args()
    prefix, game = require_private(args.prefix, args.game)
    enable_private_console(prefix)
    config = json.loads(args.frontend_config.read_text())
    args.out.mkdir(parents=True, exist_ok=False)
    engine = session.EngineSession(prefix=prefix, steam_game=game)
    runner = scenarios.RunnerConfig(prefix, engine.proton, engine.steam_root, game,
                                    build_mod.DIST_DIR.parent / "test")
    endpoint = coop.LocalEndpoint(engine, runner)
    result = {"probe": args.probe, "method": args.method, "sp_minplayers_requested": args.sp_minplayers,
              "handoffs": [], "timeline": [], "status": "blocked",
              "build": {name: build_mod.sha256_file(runner.test_artifacts / name)
                        for name in ("mod.ff", "waw_gauntlet.iwd")}}
    try:
        dvars = [("net_port", str(config["host_port"])), ("name", config["host_name"]),
                 ("developer", "1"), ("monkeytoy", "0"), ("party_minplayers", "1"),
                 ("gauntlet_test_party_probe", {"observe": "1", "early": "2", "immediate-exit": "3"}[args.probe]),
                 ("gauntlet_test_cycle_order", ",".join(ORDER)),
                 ("gauntlet_test_next_cycle_order", ",".join(ORDER)),
                 ("gauntlet_test_banner_delay", "-1" if args.probe != "observe" else "0"), ("gauntlet_coop_transition", args.method)]
        if args.sp_minplayers:
            dvars += [("sp_minplayers", "1")]
        endpoint.open(tuple(dvars))
        ui_actions(endpoint.input, endpoint.window, config["host_create"])
        endpoint.poll()
        beacons = coop.parse_menu_beacons(endpoint.tail.text)
        if not beacons or beacons[-1].menu not in coop.LOBBIES:
            raise RuntimeError(f"Did not open native lobby: {beacons[-4:]}")
        ui_actions(endpoint.input, endpoint.window, config["setup"]["gauntlet"][ORDER[0]])
        endpoint.poll()
        values = endpoint.tail.dvar_snapshot()
        if values.get("party_playerCount") != "1" or values.get("systemlinkpartyandhost") != "1":
            raise RuntimeError("Expected real one-player System Link lobby")
        endpoint.window = endpoint.input.find_game_window() or endpoint.window
        endpoint.frame(args.out / "configured_lobby.png")
        run_id = None
        for index in range(args.handoffs + 1):
            if index and args.method == "map":
                break
            # Query the native dvars before the real party start. On the sp arm
            # repeat the requested setting just before Start, without touching
            # native player counts or the engine's minimum-player error.
            commands = ["party_minplayers", "sp_minplayers"]
            if args.sp_minplayers:
                commands += ["set sp_minplayers 1", "sp_minplayers"]
            console(endpoint.input, endpoint.window, commands)
            endpoint.poll()
            cursor = endpoint.tail.cursor()
            observed = cursor
            t0 = time.monotonic()
            console(endpoint.input, endpoint.window, ["xpartygo"])
            deadline = t0 + 110
            next_map = ORDER[(index + 1) % 4]
            first_init = None
            stage_matches = False
            reason = None
            while time.monotonic() < deadline:
                endpoint.poll()
                result["timeline"].extend({"attempt": index + 1, **row} for row in
                                          marker_rows(endpoint.tail.slice(observed), time.monotonic() - t0))
                observed = endpoint.tail.cursor()
                log = endpoint.tail.slice(cursor)
                if first_init is None:
                    first_init = endpoint.tail.first_since(cursor, "GAUNTLET_EVENT", "STAGE_INIT")
                    if first_init:
                        if run_id is None:
                            run_id = first_init.fields["run_id"]
                        expected = {"map": ORDER[index % 4], "cycle": str(index // 4 + 1),
                                    "stage": str(index % 4 + 1), "run_id": run_id}
                        stage_matches = all(first_init.fields.get(k) == v for k, v in expected.items())
                        if not stage_matches:
                            reason = "wrong_stage_or_run"
                            break
                # Ignore lobby echoes preceding game startup; the branch and
                # any fresh post-init return must belong to this exact attempt.
                if first_init:
                    reason = outcome(endpoint.tail.slice(first_init.offset), next_map, run_id)
                elif MIN_ERROR in log:
                    reason = "minimum_players_error_before_init"
                if endpoint.tail.fatal and not reason:
                    reason = "script_or_engine_fatal"
                if reason:
                    break
                time.sleep(0.025)
            # Include the real host session latch and exact persisted run readout.
            mode = endpoint.tail.first_since(cursor, "GAUNTLET_EVENT", "SESSION_MODE",
                                            coop=1, systemlink=1, onlinegame=1, players=1)
            if first_init and not mode:
                reason = "not_native_party"
            snapshot = endpoint.tail.dvar_snapshot()
            if reason == "lobby" and any(snapshot.get(k) != v for k, v in {
                "gauntlet_run_id": run_id, "gauntlet_pending_transition": "1",
                "gauntlet_enabled": "1", "gauntlet_active": "1"}.items()):
                reason = "run_state_not_preserved"
            entry = {"stage_init": first_init.raw if first_init else None,
                     "stage_matches": stage_matches,
                     "session_mode": mode.raw if mode else None,
                     "outcome": reason or "timeout_or_fatal", "dvars": snapshot}
            result["handoffs"].append(entry)
            print(json.dumps({"stage_init": entry["stage_init"], "outcome": entry["outcome"]}), flush=True)
            time.sleep(1)
            endpoint.poll()
            result["timeline"].extend({"attempt": index + 1, **row} for row in
                                      marker_rows(endpoint.tail.slice(observed), time.monotonic() - t0))
            entry["native_minimum_error"] = MIN_ERROR in endpoint.tail.slice(cursor)
            entry["post_exit_menu"] = [b.menu for b in coop.parse_menu_beacons(endpoint.tail.slice(cursor))][-4:]
            endpoint.window = endpoint.input.find_game_window() or endpoint.window
            endpoint.frame(args.out / f"handoff_{index + 1}.png")
            if reason != "lobby":
                break
            # A final Start after the requested handoffs proves the queued Stage.
            if index == args.handoffs:
                break
        # This is diagnostic coverage, not proof of a real two-player run.
        if len(result["handoffs"]) > args.handoffs and all(
            h["outcome"] == "lobby" for h in result["handoffs"][:args.handoffs]
        ) and result["handoffs"][-1]["stage_matches"] and result["handoffs"][-1]["session_mode"]:
            result["status"] = "host_round_trip"
        elif args.method == "map" and result["handoffs"] and result["handoffs"][0]["outcome"] in (
            "next_stage", "next_stage_then_minimum_error"
        ):
            result["status"] = "host_map_transition"
    except Exception as exc:
        result["status"] = "fail"
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        engine.tail.poll()
        (args.out / "console.log").write_text(engine.tail.text)
        result["fatal"] = engine.tail.fatal
        endpoint.close()
        (args.out / "report.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"{result['status']}: {args.out}", flush=True)
    return 0 if result["status"] in {"host_round_trip", "host_map_transition"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
