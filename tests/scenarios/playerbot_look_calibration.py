"""Explicit local game-camera diagnostic; rendered pixels never drive look trials."""

import json
import math
import os
import re
import subprocess
import statistics
import time
from dataclasses import asdict

import _common as common
from waw_harness import capture
from waw_harness.playerbot_calibration import (MAX_CLOCK_BRACKET_S, STATION_REGION, STATION_TOLERANCE, Pose, edge_verdict, pose_delta,
                                               recognize_station_landmark, save_record, transition_bounds)
from waw_harness.playerbot_controls import Chord, Observation, PlayerController
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="playerbot_look_calibration",
    title="Player Bot: measured game camera and static scenery calibration (#222)",
    map_name="nazi_zombie_prototype",
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    explicit_only=True,
    tiers=(),
    timeout_s=240,
)

# Fixed signed relative count steps. No scene or actor coordinates enter these trials.
MAGNITUDES = (16, 64, 256, 512)
REPETITIONS = 2
RELEASE_BUDGET_MS = 100
FRAME_TIMEOUT_S = 1.5
HOLD_S = 0.60
SETTLE_S = 0.55
LANDMARK_TIMEOUT_S = 2.5



def snapshot(ctx):
    start = time.monotonic()
    reply = ctx.send("probe players")
    end = time.monotonic()
    fields = reply.probe_fields()
    if len(reply.probes) != 1 or fields.get("alive") != "1" or fields.get("downed") != "0":
        ctx.fail("Calibration requires one live standing local player")
    return Pose(reply.seq, int(fields["pose_t_ms"]),
                int(fields["view_pitch_cdeg"]) / 100, int(fields["view_yaw_cdeg"]) / 100,
                tuple(map(int, fields["origin"].split(","))), start, end)


def sampled(pose):
    return {**asdict(pose), "clock_offset_ms": pose.clock_offset_ms,
            "uncertainty_ms": (pose.reply_s - pose.request_s) * 1000}


def percentile(values, p):
    return sorted(values)[math.ceil(p * len(values)) - 1]


def distribution(values):
    if not values:
        return {"count": 0}
    return {"count": len(values), "median": statistics.median(values),
            "p95": percentile(values, .95), "max": max(values)}


def look_trial(ctx, label, counts):
    prior = snapshot(ctx)
    time.sleep(.12)
    before = snapshot(ctx)
    at_rest = pose_delta(prior, before) == (0, 0) and prior.origin == before.origin
    scratch = ctx.evidence.ensure() / ".timing.png"
    x, y, w, h = ctx.client_region()
    timing_region = (x + w // 2 - 160, y + h // 2 - 90, 320, 180)
    frame = capture.capture_frame(ctx.display, scratch, region=timing_region)
    dispatch = time.monotonic()
    if any(counts):
        ctx.input.move_relative(*counts)
    sent = time.monotonic()
    scratch.unlink(missing_ok=True)
    samples = [snapshot(ctx)]
    time.sleep(0.08)
    samples.append(snapshot(ctx))
    time.sleep(0.08)
    samples.append(snapshot(ctx))
    delta = pose_delta(before, samples[-1])
    settled = pose_delta(samples[-2], samples[-1]) == (0, 0) and samples[-2].origin == samples[-1].origin
    bounds = transition_bounds(before, samples, dispatch) if any(counts) and at_rest and settled else None
    return {"label": label, "counts": counts, "prior": sampled(prior), "at_rest": at_rest,
            "settled": settled, "before": sampled(before),
            "samples": [sampled(p) for p in samples], "delta": delta,
            "capture_region": timing_region, "capture_end_s": frame.t_mono_end, "dispatch_s": dispatch,
            "dispatch_return_s": sent, "capture_to_dispatch_ms": (dispatch - frame.t_mono_end) * 1000,
            "transition_ms": bounds, "quantization_deg": .01, "origin_quantization_u": 1,
            "sample_intervals_ms": [b.engine_ms - a.engine_ms for a, b in zip([before] + samples, samples)]}


def axes_and_latency(ctx, measurements):
    trials = measurements["pose_trials"]
    for repeat in range(REPETITIONS):
        for axis in range(2):
            trials.append(look_trial(ctx, f"zero_{repeat}_{axis}", (0, 0)))
            for magnitude in MAGNITUDES:
                for sign in (1, -1):
                    counts = [0, 0]
                    counts[axis] = sign * magnitude
                    trials.append(look_trial(ctx, f"axis_{repeat}_{axis}_{sign}_{magnitude}", tuple(counts)))
    axes = {}
    axis_ok = True
    supported = {}
    for axis, name in enumerate(("yaw", "pitch")):
        selected = [t for t in trials if t["counts"][axis]]
        rates = [t["delta"][axis] / t["counts"][axis] for t in selected]
        groups = {}
        for t, rate in zip(selected, rates):
            groups.setdefault(t["counts"][axis], []).append(rate)
        by_count = {str(key): {"values": values, "spread": max(values) - min(values)}
                    for key, values in groups.items()}
        # Stress every magnitude, but certify only a contiguous repeatable range.
        # A missed stress transition is retained as unresolved, never extrapolated.
        small = [v for key, values in groups.items() if abs(key) <= 64 for v in values]
        failures = [t["label"] for t in selected if abs(t["delta"][axis]) < .01]
        same_sign = all(v > 0 for v in small) or all(v < 0 for v in small)
        supported_max = 0
        for magnitude in MAGNITUDES:
            pair = [groups[magnitude], groups[-magnitude]]
            if not all(all(v * statistics.median(small) > 0 for v in values)
                       and max(values) - min(values) <= max(.02, abs(statistics.median(values)) * .25)
                       and all(abs(v) >= .75 * abs(statistics.median(small)) for v in values)
                       for values in pair):
                break
            supported_max = magnitude
        supported[axis] = supported_max
        repeatable = supported_max >= 64
        certified_rates = [r for t, r in zip(selected, rates)
                           if abs(t["counts"][axis]) <= supported_max]
        axes[name] = {"min_deg_per_count": min(certified_rates) if certified_rates else None,
                      "max_deg_per_count": max(certified_rates) if certified_rates else None,
                      "by_signed_count": by_count, "max_count_tested": max(MAGNITUDES), "max_count_supported": supported_max,
                      "small_step_median": statistics.median(small),
                      "failures": failures, "repeatable": repeatable,
                      "saturation_ratio": abs(statistics.median(groups[512]) / statistics.median(small))
                      if statistics.median(small) else None}
        axis_ok &= same_sign and repeatable
    zero_ok = all(t["delta"] == (0, 0) for t in trials if not any(t["counts"]))
    rest_ok = all(t["at_rest"] and t["settled"] for t in trials)
    measurements["axes"] = axes
    measurements["checks"]["axis_response"] = ctx.check("signed_axis_response", axis_ok and zero_ok and rest_ok,
                                                         json.dumps(axes))
    active = [t for t in trials if any(t["counts"])]
    resolved = [t["transition_ms"] for t in active if t["transition_ms"] is not None]
    required = [t for t in active if all(abs(count) <= supported[axis]
                                         for axis, count in enumerate(t["counts"]))]
    unresolved_required = [t["label"] for t in required if t["transition_ms"] is None]
    latency = {"max_clock_bracket_s": MAX_CLOCK_BRACKET_S, "supported_trials": len(required),
               "missed_supported_trials": unresolved_required, "capture_to_dispatch_ms": distribution([t["capture_to_dispatch_ms"] for t in active]),
               "lower_ms": distribution([b[0] for b in resolved]),
               "upper_ms": distribution([b[1] for b in resolved]),
               "count": len(active), "misses": len(active) - len(resolved),
               "missed_trials": [t["label"] for t in active if t["transition_ms"] is None]}
    measurements["latency"] = latency
    measurements["checks"]["latency"] = ctx.check("pose_latency_resolved", bool(required) and not unresolved_required,
                                                  json.dumps(latency))


def pitch_clamp(ctx, measurements):
    limits = []
    for sign in (1, -1):
        poses = []
        for _ in range(12):
            ctx.input.move_relative(0, sign * 256)
            time.sleep(0.12)
            poses.append(snapshot(ctx))
            if len(poses) >= 3 and len({p.pitch for p in poses[-3:]}) == 1:
                break
        limits.append({"direction": sign, "counts_per_step": 256, "poses": [sampled(p) for p in poses],
                       "clamped": len(poses) >= 3 and len({p.pitch for p in poses[-3:]}) == 1,
                       "limit_deg": poses[-1].pitch})
    measurements["pitch_clamp"] = limits
    valid = all(l["clamped"] for l in limits) and abs(limits[0]["limit_deg"] - limits[1]["limit_deg"]) >= 120
    measurements["checks"]["pitch_clamp"] = ctx.check("both_pitch_clamps", valid,
                                                       str([l["limit_deg"] for l in limits]))


class LoggedInput:
    """Record completion (not just issuance) of each XTest edge."""

    def __init__(self, display):
        self.display = display
        self.edges = []

    def key_down(self, key):
        self.edge("down", key, self.display.key_down)

    def key_up(self, key):
        self.edge("up", key, self.display.key_up)

    def edge(self, kind, key, operation):
        start = time.monotonic()
        operation(key)
        self.edges.append({"edge": kind, "key": key, "start_s": start,
                           "confirmed_s": time.monotonic()})

    def move_relative(self, dx, dy):
        start = time.monotonic()
        self.display.move_relative(dx, dy)
        self.edges.append({"edge": "look", "counts": [dx, dy], "start_s": start,
                           "confirmed_s": time.monotonic()})


def control_trial(ctx, kind, chord, *, interruption=None):
    before = snapshot(ctx)
    display = LoggedInput(ctx.input)
    focus_probe = (lambda: ctx.input.is_focused(ctx.window)) if interruption == "focus_loss" else None
    controller = PlayerController(display, objectives=("diagnostic",), frame_timeout_s=FRAME_TIMEOUT_S,
                                  stall_s=10, goal_timeout_s=6, reply_timeout_s=.25,
                                  focus_probe=focus_probe)
    frame = ctx.capture(kind + "_goal")
    goal = controller.observe(Observation.from_frame(frame, b"", "diagnostic"))
    if goal is None or not controller.reply(goal.token, "diagnostic"):
        controller.close()
        ctx.fail("Failed to install diagnostic goal")
    late_rejected = True
    try:
        frame = ctx.capture(kind + "_input")
        observation = Observation.from_frame(frame, b"", "diagnostic")
        dispatch = time.monotonic()
        controller.observe(observation, chord)
        deadline = min(dispatch + chord.hold_s, observation.captured_at + FRAME_TIMEOUT_S)
        if interruption == "stop":
            deadline = min(deadline, time.monotonic())
            controller.cancel()
        elif interruption == "focus_loss":
            env = dict(os.environ, DISPLAY=ctx.display)
            root_info = subprocess.check_output(["xwininfo", "-root"], env=env, text=True)
            root = re.search(r"Window id: (0x[0-9a-fA-F]+)", root_info).group(1)
            deadline = min(deadline, time.monotonic())
            subprocess.run(["xdotool", "windowfocus", root], env=env, check=True, timeout=2)
            ctx.require("actual_focus_loss", not ctx.input.is_focused(ctx.window))
            # The watchdog must observe real focus loss, not a manual release.
            until = deadline + RELEASE_BUDGET_MS / 1000
            while controller.focused and time.monotonic() < until:
                time.sleep(.005)
            ctx.require("focus_watchdog_notified", not controller.focused)
        elif interruption == "stale":
            deadline = observation.captured_at + FRAME_TIMEOUT_S
        elif interruption == "delayed_planner":
            newer = ctx.capture(kind + "_request")
            deadline = min(deadline, time.monotonic())
            request = controller.observe(Observation.from_frame(newer, b"", "next"))
            time.sleep(.30)
            late_rejected = request is not None and not controller.reply(request.token, "diagnostic")
            controller.observe(Observation.from_frame(newer, b"", "next"), chord)
        elif interruption == "delayed_probe":
            # A synchronous bridge round-trip is deliberately not on the controller thread.
            time.sleep(FRAME_TIMEOUT_S + .1)
            snapshot(ctx)  # producer waits for a read-only probe; watchdog must already have released
            controller.observe(observation, chord)  # late decision must not restart movement
            late_rejected = controller.goal is None
        during = snapshot(ctx)
        time.sleep(max(0, deadline - time.monotonic()) + .12)
        neutral = not ctx.input.held and not ctx.input.held_buttons and controller.rig_error is None
        after = snapshot(ctx)
        time.sleep(.12)
        settled = snapshot(ctx)
    finally:
        controller.close()
    verdict = edge_verdict(display.edges, chord.controls, chord.look, deadline,
                           during.request_s, during.reply_s)
    motion = math.dist(before.origin, during.origin)
    return {"kind": kind, "edges": display.edges, "deadline_s": deadline, **verdict,
            "neutral": neutral and math.dist(after.origin, settled.origin) <= 1,
            "late_rejected": late_rejected, "motion_u": motion, "delta": pose_delta(before, during),
            "before": sampled(before), "during": sampled(during),
            "after": sampled(after), "settled": sampled(settled)}


def controls(ctx, measurements):
    weapons = ctx.probe("weapons")
    trials = [
        control_trial(ctx, "strafe_turn", Chord(("a",), (64, 0), HOLD_S)),
        control_trial(ctx, "move_reload", Chord(("s", "r"), hold_s=HOLD_S)),
        control_trial(ctx, "stop", Chord(("s",), hold_s=HOLD_S), interruption="stop"),
        control_trial(ctx, "stale", Chord(("d",), hold_s=2.5), interruption="stale"),
        control_trial(ctx, "focus_loss", Chord(("a",), hold_s=HOLD_S), interruption="focus_loss"),
        control_trial(ctx, "delayed_probe", Chord(("s",), hold_s=2.5), interruption="delayed_probe"),
        control_trial(ctx, "delayed_planner", Chord(("d",), hold_s=2.5), interruption="delayed_planner"),
    ]
    confirmed = [t["lateness_ms"] for t in trials if t["lateness_ms"] is not None]
    worst = max(confirmed) if confirmed else None
    measurements["release"] = {"budget_ms": RELEASE_BUDGET_MS, "worst_ms": worst,
                               "trials": trials, "weapons_before_reload": weapons}
    release_ok = all(t["balanced"] and t["neutral"] and t["late_rejected"] and t["lateness_ms"] <= RELEASE_BUDGET_MS for t in trials)
    # Fresh Nacht's unmodified, full Colt magazine holds eight.
    full_magazine = weapons.get("current") == "zombie_colt" and "zombie_colt:8" in weapons.get("clips", "").split(",")
    measurements["release"]["full_magazine"] = full_magazine
    overlap_ok = (full_magazine and all(t["overlap"] and t["motion_u"] > 1 for t in trials[:2])
                  and abs(trials[0]["delta"][0]) > .01)
    measurements["checks"]["overlap"] = ctx.check("game_movement_and_chords_overlap", overlap_ok)
    measurements["checks"]["release"] = ctx.check("deadline_release", release_ok, f"worst {worst} ms; {len(confirmed)}/{len(trials)} balanced")


def scenery(ctx, measurements):
    # The green illuminated Station facade is fixed scenery, distinct from the
    # concrete walls and window. Classification never returns a position or
    # chooses a turn; all trials use identical predetermined counts.
    x, y, width, height = ctx.client_region()
    a, b, c, d = STATION_REGION
    region = (x + int(width * a), y + int(height * b),
              int(width * c) - int(width * a), int(height * d) - int(height * b))
    initial = ctx.capture("landmark_reference")
    reference = recognize_station_landmark(capture.read_png(initial.path))

    def recognize(frame):
        return recognize_station_landmark(capture.read_png(frame.path), client_height=height)
    trials = []
    measurements["landmarks"] = {"landmark": "spawn-room green-lit Station facade",
                                  "region_fraction": STATION_REGION,
                                  "tolerance": STATION_TOLERANCE,
                                  "timeout_s": LANDMARK_TIMEOUT_S, "reference": reference,
                                  "trials": trials}
    for moving in (False, True):
        for index in range(5):
            label = f"landmark_{'moving' if moving else 'standing'}_{index}"
            before = snapshot(ctx)
            start = ctx.capture(label + "_initial", region)
            start_score = recognize(start)
            try:
                if moving:
                    ctx.input.key_down("a")
                ctx.input.move_relative(384, 0)
                time.sleep(.12)
            finally:
                if moving:
                    ctx.input.key_up("a")
            time.sleep(SETTLE_S)
            lost = ctx.capture(label + "_lost", region)
            lost_pose = snapshot(ctx)
            lost_score = recognize(lost)
            returned_at = time.monotonic()
            try:
                if moving:
                    ctx.input.key_down("d")
                ctx.input.move_relative(-384, 0)
                time.sleep(.12)
            finally:
                if moving:
                    ctx.input.key_up("d")
            time.sleep(SETTLE_S)
            returned = ctx.capture(label + "_return", region)
            return_pose = snapshot(ctx)
            return_score = recognize(returned)
            elapsed = returned.t_mono_end - returned_at
            movement = [math.dist(before.origin, lost_pose.origin),
                        math.dist(lost_pose.origin, return_pose.origin)]
            motion_ok = all(v > 1 for v in movement) if moving else all(v <= 1 for v in movement)
            ok = (start_score["recognized"] and not lost_score["recognized"]
                  and return_score["recognized"] and elapsed <= LANDMARK_TIMEOUT_S and motion_ok)
            trials.append({"label": label, "moving": moving, "start": start_score,
                           "lost": lost_score, "return": return_score, "movement_u": movement,
                           "before": sampled(before), "lost_pose": sampled(lost_pose),
                           "return_pose": sampled(return_pose), "elapsed_s": elapsed, "passed": ok})
    standing = sum(t["passed"] for t in trials if not t["moving"])
    moving = sum(t["passed"] for t in trials if t["moving"])
    measurements["landmarks"].update(standing=standing, moving=moving)
    measurements["checks"]["landmarks"] = ctx.check("static_scene_reacquisition",
                                                     reference["recognized"] and standing >= 4 and moving >= 4,
                                                     f"standing={standing}/5 moving={moving}/5")


def effective_settings(ctx):
    ctx.tail.poll()
    manifest = json.loads((ctx.menu_rects_path.parent / "manifest.json").read_text())
    ctx.require("test_build_profile", manifest["profile"] == "test")
    # The engine's startup dvar dump includes unchanged values (e.g. m_yaw).
    # Apply subsequent logged changes over that baseline.
    effective = {key.lower(): value for key, value in re.findall(
        r'^\s*([A-Za-z0-9_]+) "([^"]*)"[ \t\r]*$', ctx.tail.text, re.MULTILINE)}
    effective.update({k.lower(): v.strip('"') for k, v in ctx.tail.dvar_snapshot().items()})
    keys = ("cg_fov", "sensitivity", "m_yaw", "m_pitch", "m_filter")
    settings = {"build_id": manifest["build_id"], "capture_backend": capture.available_backend(),
                "input_backend": ctx.input.backend, "client_size": list(ctx.window.client_size),
                "dvars": {key: effective[key] for key in keys if key in effective}}
    if "m_pitch" in settings["dvars"]:
        settings["dvars"]["m_invert"] = str(int(float(settings["dvars"]["m_pitch"]) < 0))
    return settings


def run(ctx):
    ctx.wait_build_parity()
    ctx.refocus()
    settings = effective_settings(ctx)
    directory = ctx.evidence.ensure()
    # A killed or incomplete matching run must not expose an older pass.
    save_record(directory, settings=settings, evidence=[], diagnostic="Diagnostic incomplete")
    measurements = {"pose_trials": [], "checks": {}}
    reason = None
    try:
        scenery(ctx, measurements)
        controls(ctx, measurements)
        axes_and_latency(ctx, measurements)
        pitch_clamp(ctx, measurements)
        failed = [key for key, value in measurements["checks"].items() if not value]
        if failed:
            reason = "Required checks failed: " + ", ".join(failed)
    except Exception as exc:
        reason = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        ctx.input.release_all()
        after_settings = effective_settings(ctx)
        measurements["settings_after"] = after_settings
        if after_settings != settings:
            reason = "Effective settings changed during diagnostic"
        (directory / "measurements.json").write_text(json.dumps(measurements, indent=2) + "\n")
        (directory / "input_log.json").write_text(json.dumps(ctx.input.log, indent=2) + "\n")
        (directory / "effective_settings.json").write_text(json.dumps(settings, indent=2) + "\n")
        evidence = ["measurements.json", "input_log.json", "effective_settings.json"]
        evidence += [str(f.path.relative_to(directory)) for f in ctx.evidence.frames]
        save_record(directory, settings=settings, evidence=evidence, diagnostic=reason,
                    measurements=measurements)
    if reason:
        ctx.fail(reason)
