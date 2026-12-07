"""Explicit static-scenery navigation diagnostic, outside the route cohort.

A bounded departure uses the named walk/turn plan. Return is accepted only
from a fresh rendered observation of the fixed green-lit Station facade.
There is deliberately no combat or engine geometry in this diagnostic.
"""
import json
import math
import subprocess
import time
from threading import Event, Thread

import _common as common
from waw_harness import capture
from waw_harness.playerbot import VisibleFrame
from waw_harness.playerbot_calibration import effective_settings, load_latest
from waw_harness.playerbot_motion import MotionEnvelope, maneuver_plan, measure_motion
from waw_harness.playerbot_navigation import VisibleNavigation, station_visible
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="playerbot_landmark_reacquire",
    title="Player Bot: rendered static landmark reacquisition (#252)",
    map_name="nazi_zombie_prototype",
    dvars=common.ENHANCED_DVARS, launch_cmd="+map", fresh_boot=True,
    explicit_only=True, tiers=(), timeout_s=100,
)


def run(ctx):
    ctx.wait_build_parity()
    ctx.refocus()
    settings = effective_settings(ctx)
    calibration_path, calibration = load_latest(ctx.evidence.root / "playerbot_look_calibration", settings)
    envelope = MotionEnvelope.from_calibration(calibration)
    ctx.input.motion = envelope
    directory = ctx.evidence.ensure()
    clip = directory / "landmark.mp4"
    x, y, width, height = ctx.client_region()
    frames = []
    errors = []
    quit_capture = Event()

    def observe():
        try:
            while not quit_capture.is_set():
                label = f"scene_{len(frames):04d}"
                grabbed = capture.capture_frame(ctx.display, directory / "frames" / f"{label}.png",
                                                label=label, region=ctx.client_region(), fast_png=True)
                image = capture.read_png(grabbed.path)
                visible = VisibleFrame(grabbed.t_mono, image.width, image.height,
                                       b"".join(image.rows), image.channels)
                frames.append((grabbed, visible, station_visible(visible)))
        except Exception as exc:
            errors.append(str(exc))

    worker = Thread(target=observe, name="playerbot-landmark-frames", daemon=True)
    start = end = None
    lost = recovered = None
    initial = False
    report = {}
    with (directory / "capture.log").open("w") as capture_log:
        video = subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-f", "x11grab",
             "-framerate", "20", "-video_size", f"{width}x{height}", "-draw_mouse", "0",
             "-i", f"{ctx.display}+{x},{y}", "-c:v", "libx264", "-preset", "ultrafast",
             "-pix_fmt", "yuv420p", "-fps_mode", "passthrough", str(clip)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=capture_log,
        )
        worker.start()
        try:
            ready = time.monotonic() + 3
            while not frames and time.monotonic() < ready and not errors:
                time.sleep(.01)
            ctx.require("capture_ready", bool(frames) and not errors and video.poll() is None)
            initial = frames[-1][2]
            ctx.require("initial_static_facade", initial)
            start = time.monotonic()

            # Stop on the first fresh observation in which the fixed landmark is
            # absent. The departure direction is a declared named maneuver, not
            # chosen from engine geometry or movable actors.
            for _ in range(2):
                maneuver_start = time.monotonic()
                last_look = -math.inf
                for offset, op, control in maneuver_plan("strafe_right"):
                    due = max(maneuver_start + offset / 1000,
                              last_look + .101 if op == "move_relative" else -math.inf)
                    time.sleep(max(0, due - time.monotonic()))
                    latest = frames[-1]
                    ctx.require("fresh_focused_scene", not errors and
                                0 <= time.monotonic() - latest[0].t_mono < .5 and
                                ctx.input.is_focused(ctx.window))
                    if latest[0].t_mono >= start and not latest[2]:
                        lost = latest[0].t_mono
                        break
                    if op == "move_relative":
                        ctx.input.move_relative(*control)
                        last_look = time.monotonic()
                    else:
                        getattr(ctx.input, op)(control)
                ctx.input.release_all()
                if lost is not None:
                    break
            ctx.require("fresh_landmark_loss", lost is not None)

            navigator = VisibleNavigation()
            seen = -math.inf
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline:
                grabbed, visible, _ = frames[-1]
                if visible.t_mono <= seen:
                    time.sleep(.01)
                    continue
                seen = visible.t_mono
                now = time.monotonic()
                ctx.require("fresh_recovery_scene", not errors and
                            0 <= now - visible.t_mono < .5 and ctx.input.is_focused(ctx.window))
                tick = navigator.step(visible, now=now)
                if tick.landmark == "recovery":
                    recovered = grabbed.t_mono
                    break
                if tick.chord.look != (0, 0):
                    ctx.input.move_relative(*tick.chord.look)
            end = time.monotonic()
            ctx.check("landmark_reacquired", recovered is not None)
            time.sleep(.25)
        finally:
            ctx.input.release_all()
            ctx.input.motion = None
            quit_capture.set()
            worker.join(timeout=6)
            if video.poll() is None:
                video.stdin.write(b"q\n")
                video.stdin.flush()
                try:
                    video.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    video.kill()
                    video.wait()
            if video.stdin:
                video.stdin.close()
            end = end or time.monotonic()
            if start is not None and end > start:
                report = measure_motion(ctx.input.log, envelope.scales, start=start, end=end, expect_look=False)
            rows = []
            for grabbed, _, recognized in frames:
                held = set()
                for at, op, key in ctx.input.log:
                    if at > grabbed.t_mono:
                        break
                    if op == "key_down" and key in "wasd":
                        held.add(key)
                    elif op == "key_up":
                        held.discard(key)
                rows.append({"path": str(grabbed.path.relative_to(directory)), "at": grabbed.t_mono,
                             "recognized": recognized, "moving": bool(held), "sha256": grabbed.sha256})
            report.update(initial_recognized=initial, loss_at=lost, reacquired_at=recovered,
                          recognition_samples=rows, recognized_while_moving=sum(
                              row["moving"] and row["recognized"] for row in rows),
                          frame_errors=errors, calibration=str(calibration_path), clip=str(clip),
                          diagnostic_only=True, aim_source="none",
                          note="Scripted bounded departure and visual return; no combat; motion metrics do not certify continuous active look slots.")
            (directory / "motion.json").write_text(json.dumps(report, indent=2) + "\n")
            (directory / "input_log.json").write_text(json.dumps(ctx.input.log, indent=2) + "\n")
    ctx.require("frame_worker_stopped", not worker.is_alive())
    ctx.require("recognized_while_moving", report["recognized_while_moving"] > 0)
    ctx.require("video_complete", video.returncode == 0 and clip.stat().st_size > 0)
    ctx.require("same_effective_settings", effective_settings(ctx) == settings)
    ctx.require("motion_limits", report.get("passed", False), json.dumps(report))
