"""Explicit local game-camera diagnostic; rendered pixels never drive look trials."""

import json
import math
import time
from dataclasses import asdict

import _common as common
from waw_harness import capture
from waw_harness.playerbot_calibration import (LOOK_MAGNITUDES, STATION_REGION, STATION_TOLERANCE, Pose, edge_verdict, effective_settings, pose_delta,
                                               recognize_station_landmark, save_record, summarize_pose_trials, transition_bounds)
from waw_harness.playerbot_controls import Chord, Observation, PlayerController
from waw_harness.scenarios import Scenario, wait_rendered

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
REPETITIONS = 2
RELEASE_BUDGET_MS = 100
FRAME_TIMEOUT_S = 1.5
HOLD_S = 0.75
OVERLAP_SAMPLE_DELAY_S = 0.25
RELEASE_SETTLE_MS = 450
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


def snapshot_after(ctx, start, elapsed_ms):
    """Allow a fixed amount of game time for braking, regardless of render speed."""
    deadline = time.monotonic() + 4
    pose = start
    while pose.engine_ms - start.engine_ms < elapsed_ms:
        if time.monotonic() >= deadline or pose.engine_ms < start.engine_ms:
            ctx.fail("Game clock stalled or reset during the release check")
        left = elapsed_ms - (pose.engine_ms - start.engine_ms)
        time.sleep(left / 1000)
        pose = snapshot(ctx)
    return pose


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
            for magnitude in LOOK_MAGNITUDES:
                for sign in (1, -1):
                    counts = [0, 0]
                    counts[axis] = sign * magnitude
                    trials.append(look_trial(ctx, f"axis_{repeat}_{axis}_{sign}_{magnitude}", tuple(counts)))
    axes, latency, axis_ok, latency_ok = summarize_pose_trials(trials)
    measurements["axes"] = axes
    measurements["latency"] = latency
    measurements["checks"]["axis_response"] = ctx.check("signed_axis_response", axis_ok,
                                                         json.dumps(axes))
    measurements["checks"]["latency"] = ctx.check("pose_latency_resolved", latency_ok,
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
    # Two full frames must be saved before dispatch. Use the recorder's
    # lossless encoding so compression doesn't consume the freshness budget.
    frame = ctx.capture(kind + "_goal", fast_png=True)
    goal = controller.observe(Observation.from_frame(frame, b"", "diagnostic"))
    if goal is None or not controller.reply(goal.token, "diagnostic"):
        controller.close()
        ctx.fail("Failed to install diagnostic goal")
    late_rejected = True
    try:
        frame = ctx.capture(kind + "_input", fast_png=True)
        observation = Observation.from_frame(frame, b"", "diagnostic")
        dispatch = time.monotonic()
        controller.observe(observation, chord)
        deadline = min(dispatch + chord.hold_s, observation.captured_at + FRAME_TIMEOUT_S)
        if interruption == "stop":
            deadline = min(deadline, time.monotonic())
            controller.cancel()
        elif interruption == "focus_loss":
            deadline = min(deadline, time.monotonic())
            ctx.input.focus_root()
            ctx.require("actual_focus_loss", not ctx.input.is_focused(ctx.window))
            # The watchdog must observe real focus loss, not a manual release.
            until = deadline + RELEASE_BUDGET_MS / 1000
            while controller.focused and time.monotonic() < until:
                time.sleep(.005)
            ctx.require("focus_watchdog_notified", not controller.focused)
        elif interruption == "stale":
            deadline = observation.captured_at + FRAME_TIMEOUT_S
        elif interruption == "delayed_planner":
            newer = ctx.capture(kind + "_request", fast_png=True)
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
        if interruption is None:
            # A probe on the same dispatch frame can precede the game's input
            # processing. Keep the keys held while sampling after a bounded delay.
            time.sleep(OVERLAP_SAMPLE_DELAY_S)
        during = snapshot(ctx)
        # Release confirmation above is still measured against the original
        # local deadline. Allow ordinary engine inertia to settle separately.
        time.sleep(max(0, deadline - time.monotonic()) + RELEASE_BUDGET_MS / 1000)
        neutral = not ctx.input.held and not ctx.input.held_buttons and controller.rig_error is None
        braking = snapshot(ctx)
        after = snapshot_after(ctx, braking, RELEASE_SETTLE_MS)
        settled = snapshot_after(ctx, after, 120)
        neutral = neutral and not ctx.input.held and not ctx.input.held_buttons and controller.rig_error is None
    finally:
        controller.close()
    verdict = edge_verdict(display.edges, chord.controls, chord.look, deadline,
                           during.request_s, during.reply_s)
    motion = math.dist(before.origin, during.origin)
    return {"kind": kind, "edges": display.edges, "deadline_s": deadline, **verdict,
            "neutral": neutral and math.dist(after.origin, settled.origin) <= 1
            and pose_delta(after, settled) == (0, 0),
            "late_rejected": late_rejected, "motion_u": motion, "delta": pose_delta(before, during),
            "before": sampled(before), "during": sampled(during),
            "braking": sampled(braking), "after": sampled(after), "settled": sampled(settled)}


def controls(ctx, measurements):
    weapons = ctx.probe("weapons")
    trials = []
    measurements["release"] = {"budget_ms": RELEASE_BUDGET_MS, "settle_s": RELEASE_SETTLE_MS / 1000,
                               "settle_clock": "engine",
                               "overlap_sample_delay_s": OVERLAP_SAMPLE_DELAY_S, "trials": trials,
                               "weapons_before_reload": weapons}
    plan = (
        ("strafe_turn", Chord(("a",), (64, 0), HOLD_S), None),
        ("move_reload", Chord(("s", "r"), hold_s=HOLD_S), None),
        ("stop", Chord(("s",), hold_s=HOLD_S), "stop"),
        ("stale", Chord(("d",), hold_s=2.5), "stale"),
        ("focus_loss", Chord(("a",), hold_s=HOLD_S), "focus_loss"),
        ("delayed_probe", Chord(("s",), hold_s=2.5), "delayed_probe"),
        ("delayed_planner", Chord(("d",), hold_s=2.5), "delayed_planner"),
    )
    for name, chord, interruption in plan:
        trials.append(control_trial(ctx, name, chord, interruption=interruption))
    confirmed = [t["lateness_ms"] for t in trials if t["lateness_ms"] is not None]
    worst = max(confirmed) if confirmed else None
    measurements["release"]["worst_ms"] = worst
    release_ok = all(t["balanced"] and t["neutral"] and t["late_rejected"] and t["lateness_ms"] <= RELEASE_BUDGET_MS for t in trials)
    # Fresh Nacht's unmodified, full Colt magazine holds eight.
    full_magazine = weapons.get("current") == "zombie_colt" and "zombie_colt:8" in weapons.get("clips", "").split(",")
    measurements["release"]["full_magazine"] = full_magazine
    overlap_ok = (full_magazine and all(t["overlap"] and t["motion_u"] > 1 for t in trials[:2])
                  and abs(trials[0]["delta"][0]) > .01)
    measurements["checks"]["overlap"] = ctx.check("game_movement_and_chords_overlap", overlap_ok)
    measurements["checks"]["release"] = ctx.check("deadline_release", release_ok, f"worst {worst} ms; {len(confirmed)}/{len(trials)} balanced")


def scenery(ctx, measurements):
    # The first non-black picture can still be deep in Nacht's intro fade.
    # Check the centre window's contrast before looking for the green lights
    # on the left. A missing facade must still fail the very first reading.
    measurements["spawn_variance"] = wait_rendered(
        ctx.display, ctx.window, ctx.evidence.ensure() / ".spawn_probe.png",
        timeout_s=18, min_variance=1050,
    )
    # The centre can already show the courtyard while the darker
    # interior is still fading in. Give it half a second of game time.
    snapshot_after(ctx, snapshot(ctx), 500)
    # The green illuminated Station facade is fixed scenery, distinct from the
    # concrete walls and window. Classification never returns a position or
    # chooses a turn; all trials use identical predetermined counts.
    x, y, width, height = ctx.client_region()
    a, b, c, d = STATION_REGION
    region = (x + int(width * a), y + int(height * b),
              int(width * c) - int(width * a), int(height * d) - int(height * b))
    initial = ctx.capture("landmark_reference", fast_png=True)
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
            start = ctx.capture(label + "_initial", region, fast_png=True)
            start_score = recognize(start)
            outbound, inbound = ("a", "d") if index % 2 == 0 else ("d", "a")
            try:
                if moving:
                    ctx.input.key_down(outbound)
                ctx.input.move_relative(384, 0)
                time.sleep(.23 if moving else .12)
            finally:
                if moving:
                    ctx.input.key_up(outbound)
            time.sleep(SETTLE_S)
            lost = ctx.capture(label + "_lost", region, fast_png=True)
            lost_pose = snapshot(ctx)
            lost_score = recognize(lost)
            returned_at = time.monotonic()
            try:
                if moving:
                    ctx.input.key_down(inbound)
                ctx.input.move_relative(-384, 0)
                time.sleep(.23 if moving else .12)
            finally:
                if moving:
                    ctx.input.key_up(inbound)
            time.sleep(SETTLE_S)
            returned = ctx.capture(label + "_return", region, fast_png=True)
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
