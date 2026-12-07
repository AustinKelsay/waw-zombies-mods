#!/usr/bin/env python3
"""THROWAWAY local test-profile experiment; never used by the Player Bot.

Frames are output evidence only. The only control observations are the mod's
read-only engine probes. No arrangement commands, movement or score changes.
"""
import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import random
import statistics
import time

import build_mod
from record_playerbot import clean_playtest_profile
from waw_harness import bridge, capture, scenarios, session
from waw_harness.evidence import EvidenceBundle
from waw_harness.playerbot_calibration import effective_settings, load_latest

ROOT = Path.home() / "Games/waw-zombies-dev/playerbot-recordings"
MAP = "nazi_zombie_prototype"
DVARS = tuple((key, "1") for key in (
    "bz_enabled", "bz_perks_enabled", "bz_classes_enabled", "bz_pap_enabled",
    "bz_elements_enabled", "bz_companions_enabled")) + (("gauntlet_enabled", "0"),)


def vec(value):
    return tuple(map(float, value.split(",")))


def wrap(angle):
    return (angle + 180) % 360 - 180


def angles(eye, target):
    x, y, z = (b - a for a, b in zip(eye, target))
    return math.degrees(math.atan2(y, x)), -math.degrees(math.atan2(z, math.hypot(x, y)))


def error(eye, target, yaw, pitch):
    desired_yaw, desired_pitch = angles(eye, target)
    return wrap(desired_yaw - yaw), desired_pitch - pitch


def aim_error(eye, target, yaw, pitch):
    a, b = map(math.radians, angles(eye, target))
    c, d = map(math.radians, (yaw, pitch))
    return math.degrees(math.acos(max(-1, min(1, math.cos(b)*math.cos(d)*math.cos(a-c)+math.sin(b)*math.sin(d)))))


def snapshot(ctx):
    reply = ctx.bridge.send("probe proto_aim", timeout_s=.55, max_presses=2,
                            press_key=lambda key: ctx.input.press(key, .04))
    records = reply.probe_records()
    state = next(r for r in records if r["kind"] == "proto_aim")
    targets = [r for r in records if r["kind"] == "proto_target" and r["visible"] == "1"]
    return state, targets


def frame(ctx, directory, name):
    # Never read or classify the resulting PNG; this is evidence only.
    capture.capture_frame(ctx.display, directory / "frames" / (name + ".png"),
                          region=ctx.client_region(), fast_png=True)


def median(items):
    return statistics.median(items) if items else None


def run(ctx, directory, args, calibration_path, calibration):
    metrics = {"outcome": "blocked", "points_over_time": [], "shots": [], "hits": [],
               "kills": [], "reloads": [], "round_reached": None, "survival_time_s": None,
               "points_gained": None, "calibration": str(calibration_path),
               "reaction_delay_ms": args.reaction_ms, "aim_error_sd_deg": args.aim_error,
               "max_fire_range_units": args.max_fire_range,
               "errors": [], "metric_notes": [
                   "Hits are stock player scoring events for bullet damage/death; a piercing shot may cause multiple hits.",
                   "Aim error uses shot-time engine eye/view angles and the selected target's last engine probe position.",
                   "Reaction time is first sampled engine-visible to first observed shot while targeting that ID; visibility is sampled, not continuous.",
                   "Reloads count observed post-R clip increases. Kills use scoring-event current weapon and MOD_MELEE."
               ]}
    rng = random.Random(args.seed)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "frames").mkdir(exist_ok=True)
    visible_since, reacted = {}, set()
    saved = set()
    pending_reload = None
    start = time.monotonic()
    initial_engine = last_engine = initial_score = None
    selected = None
    cursor = ctx.tail.cursor()
    axes = calibration["measurements"]["axes"]
    def collect():
        nonlocal cursor
        ctx.tail.poll()
        for event in ctx.tail.events_since(cursor, family="BZT"):
            f = dict(event.fields)
            if event.event_type == "PROTO_SCORE":
                f["t"] = int(f["t"])
                f["score"] = int(float(f["score"]))
                f["knife"] = f["mod"] == "MOD_MELEE"
                if f["event"] == "death":
                    metrics["kills"].append(f)
                if "BULLET" in f["mod"]:
                    metrics["hits"].append(f)
            if event.event_type == "PROTO_SHOT":
                f["t"] = int(f["t"])
                f["target_id"] = selected["id"] if selected else None
                f["aim_error_deg"] = None
                f["reaction_ms"] = None
                if selected:
                    f["aim_error_deg"] = aim_error(vec(f["eye"]), vec(selected["target"]),
                                                   int(f["yaw_cdeg"])/100, int(f["pitch_cdeg"])/100)
                    ident = selected["id"]
                    if ident in visible_since and ident not in reacted:
                        f["reaction_ms"] = f["t"] - visible_since[ident]
                        reacted.add(ident)
                metrics["shots"].append(f)
        cursor = ctx.tail.cursor()

    def save(name):
        if name not in saved:
            frame(ctx, directory, name)
            saved.add(name)

    try:
        ctx.input.focus(ctx.window)
        scenarios.wait_rendered(ctx.display, ctx.window, directory / ".render.png", 60, 20)
        # Enhanced reapplies its 90-degree FOV after the native spawn.
        deadline = time.monotonic() + 8
        settings = effective_settings(ctx)
        while settings["dvars"].get("cg_fov") != calibration["settings"]["dvars"]["cg_fov"] and time.monotonic() < deadline:
            time.sleep(.2)
            settings = effective_settings(ctx)
        metrics["effective_settings"] = settings
        # The prototype necessarily adds test-only telemetry, changing build ID.
        # Require every actual camera/backend setting to match the measured record.
        if {k:v for k,v in settings.items() if k != "build_id"} != {
            k:v for k,v in calibration["settings"].items() if k != "build_id"}:
            raise RuntimeError("Measured calibration settings differ: " + repr(settings))
        save("01_spawn")
        start = time.monotonic()
        while time.monotonic() - start < args.max_seconds:
            try:
                state, targets = snapshot(ctx)
            except bridge.BridgeError:
                collect()
                if ctx.tail.events_since(0, family="BZ_EVENT", event_type="END_GAME"):
                    metrics["outcome"] = "death"
                    break
                raise
            collect()
            last_engine = t = int(state["pose_t_ms"])
            score, round_no, clip = int(state["score"]), int(state["round"]), int(state["clip"])
            if initial_score is None:
                initial_score, initial_engine = score, t
                if score != 500:
                    raise RuntimeError(f"Expected fresh 500-point spawn, got {score}")
            metrics["points_over_time"].append({"engine_ms": t, "score": score, "round": round_no})
            metrics["round_reached"] = max(metrics["round_reached"] or 0, round_no)
            metrics["points_gained"] = score - initial_score
            print(f"t={(t-initial_engine)/1000:.1f}s round={round_no} score={score} clip={clip} visible={len(targets)} shots={len(metrics['shots'])} hits={len(metrics['hits'])} kills={len(metrics['kills'])}", flush=True)
            if metrics["hits"] or metrics["kills"]:
                save("03_first_hit_or_kill")
            if pending_reload and clip > pending_reload["clip"]:
                metrics["reloads"].append({**pending_reload, "completed_engine_ms": t, "new_clip": clip})
                pending_reload = None
                save("03b_first_reload_complete")
            if state["alive"] != "1" or state["downed"] == "1":
                metrics["outcome"] = "death"
                break
            if score >= initial_score + 1000:
                metrics["outcome"] = "goal"
                break
            if not ctx.input.is_focused(ctx.window):
                raise RuntimeError("Leased game window lost focus")
            eye = vec(state["eye"])
            ids = {z["id"] for z in targets}
            for ident in set(visible_since) - ids:
                del visible_since[ident]
                reacted.discard(ident)
            for ident in ids:
                visible_since.setdefault(ident, t)
            selected = min(targets, key=lambda z: math.dist(eye, vec(z["target"])), default=None)
            if clip == 0 and pending_reload is None:
                pending_reload = {"engine_ms": t, "clip": clip}
                ctx.input.press("r", .10)
            if pending_reload and t-pending_reload["engine_ms"] > 3500:
                pending_reload = None
            if not selected:
                time.sleep(.08)
                continue
            target = vec(selected["target"])
            if t - visible_since[selected["id"]] < args.reaction_ms:
                time.sleep(.04)
                continue
            yaw, pitch = int(state["view_yaw_cdeg"])/100, int(state["view_pitch_cdeg"])/100
            dyaw, dpitch = error(eye, target, yaw, pitch)
            distance = math.dist(eye, target)
            tolerance = max(1.2, args.aim_error * 2)
            if math.hypot(dyaw, dpitch) > tolerance:
                counts = []
                for name, delta in zip(("yaw", "pitch"), (dyaw, dpitch)):
                    axis = axes[name]
                    limit = min(256, axis["max_count_supported"])
                    count = round((delta + rng.gauss(0, args.aim_error))/axis["small_step_median"])
                    counts.append(max(-limit, min(limit, count)))
                ctx.input.move_relative(*counts)
                time.sleep(.07)
                save("02_turning_toward_target")
                continue
            if distance < 75:
                ctx.input.press("v", .08)
                time.sleep(.45)
            elif clip > 0 and pending_reload is None and distance <= args.max_fire_range:
                # One short semiautomatic trigger tap per observation.
                with ctx.input.hold_button(1):
                    time.sleep(.085)
                time.sleep(.07)
            else:
                time.sleep(.08)
            collect()
        else:
            metrics["outcome"] = "time_limit"
        save("04_final_score")
        if metrics["outcome"] == "death":
            time.sleep(6)
            save("05_game_over")
    except Exception as exc:
        metrics["errors"].append(f"{type(exc).__name__}: {exc}")
        metrics["outcome"] = "blocked"
        print(metrics["errors"][-1], flush=True)
        try:
            save("99_error")
        except Exception:
            pass
    finally:
        ctx.input.release_all()
        collect()
        if initial_engine is not None and last_engine is not None:
            metrics["survival_time_s"] = (last_engine-initial_engine)/1000
        metrics["wall_time_s"] = time.monotonic()-start
        metrics["shots_fired"] = len(metrics["shots"])
        metrics["hit_count"] = len(metrics["hits"])
        metrics["kill_count"] = len(metrics["kills"])
        metrics["median_reaction_ms"] = median([s["reaction_ms"] for s in metrics["shots"] if s["reaction_ms"] is not None])
        metrics["median_aim_error_deg"] = median([s["aim_error_deg"] for s in metrics["shots"] if s["aim_error_deg"] is not None])
        (directory / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
        (directory / "console.log").write_text(ctx.tail.text)
    return metrics


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--calibration", type=Path, required=True, help="Passed measured calibration.json")
    p.add_argument("--runs", type=int, default=3, choices=(1, 2, 3))
    p.add_argument("--max-seconds", type=int, default=360, choices=range(1,361))
    p.add_argument("--reaction-ms", type=int, default=200)
    p.add_argument("--aim-error", type=float, default=.65)
    p.add_argument("--seed", type=int, default=225)
    p.add_argument("--max-fire-range", type=float, default=450,
                   help="Conserve the finite spawn clip/reserve by delaying long-distance shots.")
    p.add_argument("--out", type=Path, default=ROOT / ("proto-engine-aim-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")))
    args = p.parse_args()
    path, cal = load_latest(args.calibration.parent.parent, json.loads(args.calibration.read_text())["settings"])
    dist = build_mod.DIST_DIR.parent / build_mod.PROFILE_TEST
    config = scenarios.RunnerConfig(session.DEFAULT_PLAYTEST_PREFIX, session.DEFAULT_PROTON,
                                    build_mod.DEFAULT_STEAM_ROOT, build_mod.DEFAULT_STEAM_GAME, dist)
    spec = scenarios.Scenario("proto_engine_aim", "Disposable engine-guided aim", MAP,
                              dvars=DVARS, launch_cmd="+map", fresh_boot=True, explicit_only=True)
    args.out.mkdir(parents=True, exist_ok=False)
    print(f"Artifacts: {args.out}", flush=True)
    for i in range(1, args.runs+1):
        directory = args.out / f"run-{i}"
        directory.mkdir()
        try:
            with session.EngineSession(role="proto-engine-aim", prefix=config.prefix) as engine:
                try:
                    with clean_playtest_profile(engine, args.out / f"run-{i}.recovery"):
                        scenarios._boot(engine, spec, config)
                        xin, window, game_bridge = scenarios._attach(engine, config)
                        with xin:
                            ctx = scenarios.ScenarioContext(spec, engine, game_bridge, xin, window,
                                        EvidenceBundle(spec.id, args.out), dist / "menu_rects.json")
                            metrics = run(ctx, directory, args, path, cal)
                finally:
                    if engine.owns_prefix:
                        bridge.remove_bridge_files(engine.appdata)
        except Exception as exc:
            metrics = {"outcome": "blocked", "errors": [f"{type(exc).__name__}: {exc}"]}
            (directory / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
            print(metrics, flush=True)
        print(f"Run {i}: {metrics['outcome']}", flush=True)
        if metrics["outcome"] == "blocked":
            break


if __name__ == "__main__":
    main()
