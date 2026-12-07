"""Explicit #252 cinematic-movement diagnostic on the leased game display.

This is a scripted diagnostic, not a reference-route or combat result.
"""
import json
import math
import subprocess
import time

import _common as common
from waw_harness.playerbot_calibration import effective_settings, load_latest
from waw_harness.playerbot_motion import MotionEnvelope, maneuver_plan, measure_motion
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="playerbot_movement",
    title="Player Bot: calibrated movement and shared camera envelope (#252)",
    map_name="nazi_zombie_prototype",
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    explicit_only=True,
    tiers=(),
    timeout_s=90,
)


def run(ctx):
    ctx.wait_build_parity()
    ctx.refocus()
    settings = effective_settings(ctx)
    calibration_path, calibration = load_latest(
        ctx.evidence.root / "playerbot_look_calibration", settings)
    motion = MotionEnvelope.from_calibration(calibration)
    ctx.input.motion = motion
    directory = ctx.evidence.ensure()
    clip = directory / "movement.mp4"
    # Capture just the leased game client continuously, with original timeline.
    x, y, width, height = ctx.client_region()
    with (directory / "capture.log").open("w") as capture_log:
        video = subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-f", "x11grab",
             "-framerate", "20", "-video_size", f"{width}x{height}", "-draw_mouse", "0",
             "-i", f"{ctx.display}+{x},{y}", "-c:v", "libx264", "-preset", "ultrafast",
             "-pix_fmt", "yuv420p", "-fps_mode", "passthrough", str(clip)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=capture_log)
        intervals = []
        started = end = time.monotonic()
        try:
            time.sleep(.6)
            ctx.require("capture_started", video.poll() is None)
            ctx.capture("initial_scene")
            started = time.monotonic()
            for name in ("strafe_left", "retreat", "reposition", "reacquire", "strafe_right"):
                start = time.monotonic()
                before = len(ctx.input.log)
                last_look = -math.inf
                for offset, op, control in maneuver_plan(name):
                    # Space real look dispatches, never catch up missed slots.
                    due = max(start + offset / 1000,
                              last_look + .101 if op == "move_relative" else -math.inf)
                    time.sleep(max(0, due-time.monotonic()))
                    ctx.require("focused_" + name, ctx.input.is_focused(ctx.window))
                    if op == "move_relative":
                        ctx.input.move_relative(*control)
                        last_look = time.monotonic()
                    else:
                        getattr(ctx.input, op)(control)
                time.sleep(max(0, start + .8-time.monotonic()))
                finish = time.monotonic()
                segment = measure_motion(ctx.input.log[before:], motion.scales, start=start, end=finish)
                intervals.append({"name": name, "start_s": start, "end_s": finish, **segment})
                time.sleep(.15)
            end = time.monotonic()
            ctx.capture("final_scene")
            time.sleep(.5)
        finally:
            ctx.input.release_all()
            ctx.input.motion = None
            if video.poll() is None:
                video.stdin.write(b"q\n")
                video.stdin.flush()
                video.wait(timeout=15)
            if video.stdin:
                video.stdin.close()
            report = measure_motion(ctx.input.log, motion.scales, start=started, end=max(end, started+.001))
            # Deliberate no-look retreat and dwell are not dropped intervals.
            # Score look continuity per named active-look maneuver instead.
            look_segments = [s for s in intervals if s["name"] != "retreat"]
            report["dropped_intervals"] = [gap for s in look_segments for gap in s["dropped_intervals"]]
            report["passed"] = bool(len(look_segments) == 4 and all(s["passed"] for s in look_segments)
                                        and report["peak_turn_deg_s"] <= 100
                                        and report["p95_velocity_change_deg_s"] <= 30
                                        and all(t >= .4 for t in report["reversal_intervals_s"]))
            report.update(settings=settings, calibration=str(calibration_path),
                          signed_scales=motion.scales, maneuvers=intervals,
                          exceptions=motion.events, clip=str(clip))
            (directory / "motion.json").write_text(json.dumps(report, indent=2) + "\n")
            (directory / "input_log.json").write_text(json.dumps(ctx.input.log, indent=2) + "\n")
            ctx.evidence.meta["motion_report"] = str(directory / "motion.json")
            ctx.evidence.meta["motion_clip"] = str(clip)
    ctx.require("same_effective_settings", effective_settings(ctx) == settings)
    ctx.require("video_complete", video.returncode == 0 and clip.stat().st_size > 0)
    ctx.require("motion_limits", report["passed"], json.dumps(report))
