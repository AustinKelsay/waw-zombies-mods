"""Unarranged Solo test-game PlayerPort QA; never a route-cohort recording."""
import json
import math
import os
from pathlib import Path
import subprocess
import time

import _common as common
from waw_harness.playerbot import AttemptAudit, VisibleFrame, ports
from waw_harness.playerbot_combat import AimSettings, GuidedGameCombat, summarize_combat
from waw_harness.playerbot_motion import certify_active_look, measure_motion
from waw_harness.playerbot_navigation import station_visible
from waw_harness.scenarios import Scenario


SCENARIO = Scenario(
    id="playerbot_guided_integration",
    title="Player Bot: integrated game QA and visual landmark recovery",
    map_name="nazi_zombie_prototype", dvars=common.ENHANCED_DVARS, launch_cmd="+map",
    fresh_boot=True, explicit_only=True, tiers=(), timeout_s=330,
)


def run(ctx):
    directory = ctx.evidence.ensure()
    settings = AimSettings()
    root = Path(os.environ["WAW_COMBAT_CALIBRATION_ROOT"])
    expected = os.environ["WAW_GUIDED_CALIBRATION_DIGEST"]
    guidance = settings.provenance(expected)
    ctx.evidence.meta["guidance"] = guidance
    audit = AttemptAudit()
    audit.record("guided_launch", **guidance)
    ctx.wait_build_parity()
    ctx.refocus()
    combat = GuidedGameCombat.calibrated(ctx, settings, root, expected_digest=expected)
    ctx.bridge.audit = audit
    envelope = ctx.input.motion
    x, y, width, height = ctx.client_region()

    # The leased Xvfb uses BGRX pixels, unlike capture.py's RGB(A) images.
    # Only the static scenery reader consumes these pixels; combat receives
    # no image, landmark, direction, or route destination.
    def frame_source():
        started = time.monotonic()
        raw = ctx.input.client_pixels(ctx.window)
        pixels = bytearray(raw)
        pixels[0::4], pixels[2::4] = raw[2::4], raw[0::4]
        return VisibleFrame((started + time.monotonic()) / 2, width, height, bytes(pixels), 4)

    player, _, revoke = ports(ctx, audit, combat=combat, frame_source=frame_source)
    cursor = ctx.tail.cursor()
    start = None
    scene = []
    error = None
    recovered = None
    loss = None
    recovery_attempts = 0
    recoveries = []
    clip = directory / "integration.mp4"
    with (directory / "capture.log").open("w") as capture_log:
        video = subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-f", "x11grab",
             "-framerate", "20", "-video_size", f"{width}x{height}", "-draw_mouse", "0",
             "-i", f"{ctx.display}+{x},{y}", "-c:v", "libx264", "-preset", "ultrafast",
             "-pix_fmt", "yuv420p", "-fps_mode", "passthrough", str(clip)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=capture_log,
        )
        try:
            player.set_phase("navigation")
            start = time.monotonic()
            # The route can see only the static fixture and elapsed time.
            # Its fixed movement schedule deliberately never inspects the
            # private combat track or any observer responses.
            first = player.frame()
            initial = station_visible(first)
            scene.append({"at": first.t_mono, "recognized": initial, "phase": "engagement"})
            ctx.require("initial_static_landmark", initial)
            next_walk = start + 6
            walking_until = start
            walking_name = "strafe_right"
            def search():
                nonlocal recovered, recovery_attempts
                player.set_phase("recovery")
                recovery_attempts += 1
                search_start = time.monotonic()
                attempt = {"loss_at": loss, "search_started": search_start, "reacquired_at": None}
                recoveries.append(attempt)
                while time.monotonic() < search_start + 2.4:
                    visible = player.frame()
                    recognized = station_visible(visible)
                    scene.append({"at": visible.t_mono, "recognized": recognized, "phase": "recovery"})
                    if recognized:
                        recovered = visible.t_mono
                        attempt["reacquired_at"] = recovered
                        break
                    elapsed = time.monotonic() - search_start
                    player.maneuver_tick("reacquire_right" if elapsed < .8 else "reacquire")
                    time.sleep(.005)
                player.set_phase("navigation")

            last_recognized = initial
            last_scene_at = first.t_mono
            while time.monotonic() < start + 210:
                if not ctx.session.alive() or not ctx.input.is_focused(ctx.window):
                    break
                visible = player.frame()
                now = time.monotonic()
                # Static recognition is a route decision, not a per-probe
                # combat dependency. Keep its own bounded observation cadence.
                if now - last_scene_at >= .20:
                    recognized = station_visible(visible)
                    scene.append({"at": visible.t_mono, "recognized": recognized, "phase": "engagement"})
                    last_scene_at = visible.t_mono
                    if last_recognized and not recognized and recovery_attempts < 3:
                        loss = visible.t_mono
                        search()
                        last_recognized = scene[-1]["recognized"]
                        last_scene_at = scene[-1]["at"]
                        continue
                    last_recognized = recognized
                else:
                    recognized = last_recognized
                if recognized and now >= next_walk:
                    walking_until = now + .8
                    next_walk = now + 5
                    walking_name = "retreat" if walking_name == "strafe_right" else "strafe_right"
                if now < walking_until and recognized:
                    player.maneuver_tick(walking_name)
                else:
                    player.combat_tick()
                time.sleep(.005)
            # Finish with a bounded visual search only if the scene is lost.
            if scene and not scene[-1]["recognized"]:
                search()
        except Exception as exc:
            error = str(exc)
            raise
        finally:
            end = time.monotonic()
            try:
                revoke()
            finally:
                if video.poll() is None:
                    try:
                        video.stdin.write(b"q\n")
                        video.stdin.flush()
                        video.wait(timeout=15)
                    except (OSError, subprocess.TimeoutExpired):
                        video.kill()
                        video.wait()
                if video.stdin:
                    video.stdin.close()
            ctx.tail.poll()
            events = [dict(event.fields, event_type=event.event_type, epoch=event.epoch,
                           source_offset=event.offset)
                      for event in ctx.tail.events_since(cursor, family="BZT")
                      if event.event_type in {"COMBAT_SHOT", "COMBAT_SHOT_TARGET", "COMBAT_SCORE", "COMBAT_RELOAD_START"}]
            report = summarize_combat(combat.track, events)
            samples = [r["sample"] for r in combat.track if r.get("sample")]
            # Pose is evaluated only after the visual route has ended.
            excursion = max((math.dist(samples[0]["eye"][:2], s["eye"][:2])
                             for s in samples), default=0) if samples else 0
            # The evidence checker may inspect private pose only AFTER the
            # route finishes. A valid recovery must be one chronology:
            # matched shot -> horizontal displacement -> landmark loss ->
            # deliberate fresh recognition during that search.
            shot_times = [row["decision_at"] for row in report["shot_brackets"]
                          if row["decision_at"] is not None]
            first_shot = min(shot_times, default=None)
            shot_samples = [r for r in combat.track if r.get("sample") and first_shot is not None
                            and r["decision_at"] >= first_shot]
            for attempt in recoveries:
                lost_at = attempt["loss_at"]
                reacquired_at = attempt["reacquired_at"]
                before_loss = [r["sample"] for r in shot_samples if lost_at is not None
                               and r["decision_at"] <= lost_at]
                displacement = max((math.dist(before_loss[0]["eye"][:2], s["eye"][:2])
                                    for s in before_loss), default=0) if before_loss else 0
                attempt["post_shot_horizontal_excursion"] = displacement
                attempt["passed"] = bool(first_shot is not None and lost_at is not None
                                         and reacquired_at is not None and first_shot <= lost_at < reacquired_at
                                         and displacement > 5)
            report.update(guidance=guidance, scene=scene, loss_at=loss, reacquired_at=recovered,
                          eye_horizontal_excursion=excursion, recovery_attempts=recovery_attempts,
                          recovery_evidence=recoveries, diagnostic_only=True, error=error)
            motion = (measure_motion(ctx.input.log, envelope.scales, start=start, end=end, expect_look=False)
                      if start is not None and end > start else {"passed": False})
            certification = certify_active_look(combat.track, audit.records)
            motion.update(envelope_passed=motion["passed"],
                          frame_gaps=[(a["at"], b["at"]) for a, b in zip(scene, scene[1:])
                                      if b["at"] - a["at"] >= .5],
                          clip=str(clip), exceptions=envelope.events)
            motion.update(certification)
            motion["passed"] = bool(motion["envelope_passed"] and certification["passed"]
                                    and not motion["frame_gaps"])
            (directory / "combat-private.json").write_text(json.dumps(
                {"samples": combat.track, "events": events, "report": report}, indent=2, allow_nan=False))
            (directory / "combat-metrics.json").write_text(json.dumps(report, indent=2, allow_nan=False))
            (directory / "motion.json").write_text(json.dumps(motion, indent=2, allow_nan=False))
            (directory / "input_log.json").write_text(json.dumps(ctx.input.log, indent=2, allow_nan=False))
            (directory / "audit.json").write_text(json.dumps(audit.report(), indent=2, allow_nan=False))
            ctx.input.motion = None
    ctx.check("real_shots", report["shots"] > 0)
    ctx.check("real_hit_awards", report["hit_awards"] > 0)
    ctx.check("real_kills", report["kills"] > 0)
    ctx.check("real_reload", report["reload_completions"] > 0)
    ctx.check("close_knife_attempt", report["knife_attempts"] > 0)
    ctx.check("combat_displacement_and_recovery", any(row["passed"] for row in recoveries))
    ctx.check("motion_envelope", motion["passed"])
    ctx.check("video_complete", video.returncode == 0 and clip.is_file() and clip.stat().st_size > 0)
