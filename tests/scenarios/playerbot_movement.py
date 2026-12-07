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
        capture_launch = time.monotonic()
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
                plan = maneuver_plan(name)
                for offset, op, control in plan:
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
                expected = sum(op == "move_relative" for _, op, _ in plan)
                segment = measure_motion(ctx.input.log[before:], motion.scales, start=start, end=finish,
                                         expect_look=bool(expected), expected_look_samples=expected)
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
                try:
                    video.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    video.kill()
                    video.wait()
                    raise
            if video.stdin:
                video.stdin.close()
            report = measure_motion(ctx.input.log, motion.scales, start=started,
                                    end=max(end, started+.001), expect_look=False)
            # Deliberate no-look retreat and dwell are not dropped intervals.
            # Score look continuity per named active-look maneuver instead.
            report["dropped_intervals"] = [gap for s in intervals for gap in s["dropped_intervals"]]
            report["missing_look_samples"] = sum(s["missing_look_samples"] for s in intervals)
            report["passed"] = bool(report["passed"] and len(intervals) == 5
                                    and all(s["passed"] for s in intervals)
                                    and all(s["moving_fraction"] > 0 for s in intervals
                                            if s["name"] != "reacquire"))
            # The video PTS clock is distinct from host command timing. Report
            # gaps; repeated game-render frames remain possible on this rig.
            frame_pts = json.loads(subprocess.check_output(
                ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                 "frame=best_effort_timestamp_time", "-of", "json", str(clip)], text=True))
            pts = [float(frame["best_effort_timestamp_time"]) for frame in frame_pts["frames"]]
            frame_gaps = [b-a for a, b in zip(pts, pts[1:])]
            report["video"] = {"frames": len(pts), "capture_launch_mono": capture_launch,
                               "first_pts_s": pts[0], "last_pts_s": pts[-1],
                               "max_frame_interval_s": max(frame_gaps, default=0),
                               "gaps_over_125ms": sum(gap > .125 for gap in frame_gaps)}
            report["passed"] = report["passed"] and not report["video"]["gaps_over_125ms"]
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
