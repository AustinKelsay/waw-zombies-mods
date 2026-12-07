"""Unarranged Solo test-game PlayerPort QA; never a route-cohort recording."""
import json
import math
import os
from pathlib import Path
import time

import _common as common
from waw_harness.capture import Image, write_png
from waw_harness.playerbot import AttemptAudit, GameplayAction, ports
from waw_harness.playerbot_capture import RenderedClip
from waw_harness.playerbot_combat import COMBAT_EVIDENCE_EVENTS, AimSettings, GuidedGameCombat, summarize_combat
from waw_harness.playerbot_motion import certify_active_look, measure_motion
from waw_harness.playerbot_integration_evidence import current_loss, match_continuity, measure_maneuver_dwell, recovery_verdict, station_arbitration_verdict
from waw_harness.playerbot_hud import load_exemplars, read_score
from waw_harness.playerbot_navigation import recovery_reposition, station_approach_cue, station_scene, station_visible
from waw_harness.playerbot_shop import ShopPolicy, spawn_room_for_prompt, view_from_frame
from waw_harness.playerbot_wall import wall_scene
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

    cursor = ctx.tail.cursor()
    start = None
    scene = []
    error = None
    recovered = None
    loss = None
    recovery_attempts = 0
    recoveries = []
    clip = directory / "integration.mp4"
    video = RenderedClip(ctx.display, (x, y, width, height), clip, directory / "capture.log")
    player, _, revoke = ports(ctx, audit, combat=combat, frame_source=video.frame)
    # #253 shopping from rendered frames only. Labels are the committed visual
    # exemplars; an unlabelled prompt is unknown, so no Use is dispatched for it.
    weapon_exemplars, prompt_exemplars = load_exemplars()
    shop = None
    shop_log = []
    shop_wall_cues = []
    shop_dispatches = []
    interaction = None
    last_walk = None
    station_attempted = False
    station_attempts = 0
    hold_until = start = None
    snapshots = []
    use_windows = []

    def record_scene(visible, phase):
        recognized = station_visible(visible)
        scene.append({"at": visible.t_mono, "recognized": recognized, "phase": phase})
        return recognized

    def screenshot(visible, name):
        # Keep actual capture bytes, defer PNG compression until input and
        # capture have stopped; evidence writing must not delay camera slots.
        snapshots.append((visible, name))

    def shop_step(visible):
        """One rendered-frame shopping decision (#253); journaled, never invented.

        Only ``use`` is dispatched, and only when the policy has an exact,
        recognized prompt. ``reload`` and ``switch`` stay advisory: the combat
        controller owns reloads and weapon selection, so they are not sent twice.
        """
        nonlocal shop
        if shop is None:
            # The spawn baseline is the first readable HUD balance in the first
            # five seconds, before any income or spend, not one unlucky frame.
            if visible.t_mono - start > 5:
                return
            balance = read_score(visible)
            if balance is None:
                return
            shop = ShopPolicy(balance)
            shop_log.append({"at": visible.t_mono, "event": "spawn_balance", "balance": balance})
        wall = wall_scene(visible)
        if wall.recognized and len(shop_wall_cues) < 6:
            shop_wall_cues.append({"at": visible.t_mono, "bounds": wall.bounds,
                                   "fill": round(wall.fill, 3), "aspect": round(wall.aspect, 2)})
            screenshot(visible, f"wall-cue-{len(shop_wall_cues)}.png")
        room = "spawn" if wall.recognized else None
        view = view_from_frame(visible.t_mono, visible, room=room,
                               weapon_exemplars=weapon_exemplars, prompt_exemplars=prompt_exemplars)
        # The exact rendered spawn wall prompt is itself the room evidence (#253).
        if spawn_room_for_prompt(view) != room:
            room = spawn_room_for_prompt(view)
            view = view_from_frame(visible.t_mono, visible, room=room,
                                   weapon_exemplars=weapon_exemplars, prompt_exemplars=prompt_exemplars)
        decision = shop.decide(view, time.monotonic())
        if decision.action == "wait":
            return
        if not shop_log or shop_log[-1].get("reason") != decision.reason:
            shop_log.append({"at": visible.t_mono, "action": decision.action, "reason": decision.reason,
                             "balance": view.balance, "weapon": view.weapon, "clip": view.clip,
                             "reserve": view.reserve, "prompt": view.prompt, "room": view.room})
        if decision.action == "use":
            shop_dispatches.append({"at": visible.t_mono, "reason": decision.reason})
            player.act(decision.gameplay_action())

    def search():
        nonlocal recovered, recovery_attempts, last_walk, hold_until
        player.set_phase("recovery")
        recovery_attempts += 1
        search_start = time.monotonic()
        attempt = {"loss_at": loss, "search_started": search_start, "reacquired_at": None}
        recoveries.append(attempt)
        # If the preceding route arc changes the facade's physical viewing
        # angle, stationary yaw cannot restore an occluded vertical bar.
        # The wide or partial static cue authorizes one bounded inverse arc.
        # The strict narrow calibrated recognizer alone certifies reacquisition.
        return_until = None
        returning = None
        returned = False
        wide_at = -math.inf
        wide = {}
        direction = "reacquire_right"
        while time.monotonic() < search_start + 14:
            visible = player.frame()
            if record_scene(visible, "recovery"):
                recovered = visible.t_mono
                attempt["reacquired_at"] = recovered
                screenshot(visible, f"recovery-{recovery_attempts}.png")
                last_walk = None
                # Dwell on the reacquired landmark before leaving it again. A
                # search is a declared recovery phase with no combat, so
                # back-to-back searches leave the route defenceless.
                hold_until = time.monotonic() + 10
                break
            now = time.monotonic()
            if now - wide_at >= .15:
                wide = station_scene(visible, wide=True)
                wide_at = now
                scene[-1]["wide_facade"] = wide
            if not returned and (reverse := recovery_reposition(wide, last_walk)):
                returning = reverse
                return_until = now + .8
                returned = True
                attempt["displacement_recovery_maneuver"] = returning
                player.set_phase("navigation")
                visible = player.frame()
            if returning is not None:
                if now < return_until and recovery_reposition(wide, last_walk):
                    player.maneuver_tick(returning)
                    continue
                returning = None
                player.set_phase("recovery")
                visible = player.frame()
            if wide["recognized"]:
                x0, _, x1, _ = wide["facade_bounds"]
                direction = "reacquire_right" if (x0+x1)/2 > width*.245 else "reacquire"
            elif not wide.get("facade_bounds"):
                direction = "reacquire_right" if now - search_start < 7 else "reacquire"
            player.maneuver_tick(direction)
        player.set_phase("navigation")

    def station_interaction():
        """Follow the visible facade, then demonstrate a blocked combat tick."""
        nonlocal interaction
        player.set_phase("recovery")
        until = time.monotonic() + 22
        attempted_uses = 0
        while time.monotonic() < until:
            visible = player.frame()
            wide = station_scene(visible, wide=True)
            record_scene(visible, "station_approach")
            scene[-1]["wide_facade"] = wide
            if not station_approach_cue(wide):
                # A vanished facade after Use may mean a newly opened panel.
                # Never resume combat until that UI transition is resolved.
                if attempted_uses:
                    interaction = {"at": visible.t_mono, "phase": "station", "attempted": True,
                                   "use_attempts": attempted_uses}
                    player.set_phase("station")
                    visible = player.frame()
                    screenshot(visible, "station-after.png")
                    player.combat_tick()
                    return
                player.maneuver_tick("reacquire_right")
                continue
            x0, _, x1, _ = wide["facade_bounds"]
            center = (x0+x1)/2 / width
            if not .43 <= center <= .57:
                player.maneuver_tick("reacquire" if center < .43 else "reacquire_right")
                continue
            player.set_phase("station")
            visible = player.frame()
            if wide["relative_height"] < .42 or attempted_uses:
                # Keep forward movement bounded and guided by the actual
                # static facade, never by a private station coordinate.
                player.act(GameplayAction("forward", .18))
                visible = player.frame()
                wide = station_scene(visible, wide=True)
                record_scene(visible, "station_approach")
                if not station_approach_cue(wide) or wide["relative_height"] < .42:
                    player.set_phase("recovery")
                    continue
            if attempted_uses >= 4:
                break
            screenshot(visible, f"station-before-{attempted_uses+1}.png")
            ctx.tail.poll()
            before_offset = ctx.tail.cursor()
            use_started = time.monotonic()
            first_edge = len(ctx.input.log)
            player.combat_tick()
            player.frame()
            player.act(GameplayAction("use", .3))
            attempted_uses += 1
            # Retain live rendered scene cadence while waiting for the UI.
            opened = False
            for _ in range(4):
                visible = player.frame()
                record_scene(visible, "station")
                if not station_approach_cue(station_scene(visible, wide=True)):
                    opened = True
                    break
            screenshot(visible, f"station-after-{attempted_uses}.png")
            player.combat_tick()
            ctx.tail.poll()
            use_windows.append({"started": use_started, "ended": time.monotonic(),
                                "before_offset": before_offset, "after_offset": ctx.tail.cursor(),
                                "input": ctx.input.log[first_edge:]})
            if opened:
                interaction = {"at": visible.t_mono, "phase": "station", "attempted": True,
                               "use_attempts": attempted_uses}
                return
            player.set_phase("recovery")
        if attempted_uses:
            interaction = {"at": time.monotonic(), "phase": "station", "attempted": True,
                           "use_attempts": attempted_uses}
            player.set_phase("station")
            return
        player.set_phase("navigation")

    try:
        try:
            player.set_phase("navigation")
            first = player.frame()
            start = time.monotonic()
            initial = record_scene(first, "engagement")
            ctx.require("initial_static_landmark", initial)
            # The spawn HUD balance is the observed funds baseline. An unreadable
            # score disables shopping for the take rather than assuming 500.
            # Shopping baseline: see shop_step (first readable spawn balance).
            # Allow a bounded natural engagement before the first landmark
            # recovery attempt. Early searching can exhaust recovery attempts
            # before the first shot even occurs; elapsed time is a public cue.
            departure_at = start + 85
            # The named arcs themselves need no engagement gate: they are the
            # bounded kite loop #252 asks for, and they must run while the
            # spawn-room landmark is still in view or the route never leaves
            # its first stance.
            next_walk = start + 20
            loss_retries = 0
            walking_until = start
            walk_names = ("strafe_left", "retreat", "reposition", "reload_walk")
            walk_index = 0
            walked = set()
            station_after = None
            walking_name = walk_names[walk_index]
            last_recognized = initial
            last_scene_at = first.t_mono
            while time.monotonic() < start + 245:
                if not ctx.session.alive() or not ctx.input.is_focused(ctx.window):
                    break
                visible = player.frame()
                now = time.monotonic()
                # The Station approach is the sequence terminus and finds the
                # facade itself with bounded reacquire turns, so it does not
                # wait for a currently recognized scene. Once its preconditions
                # hold it outranks further landmark searches, which otherwise
                # consume the remaining sequence in declared recovery phases.
                station_ready = (recovered is not None and now >= start + 110
                                 and walked >= set(walk_names) and station_attempts < 3
                                 and now >= (station_after or 0))
                if now - last_scene_at >= .20:
                    recognized = record_scene(visible, "engagement")
                    shop_step(visible)
                    last_scene_at = visible.t_mono
                    if recognized:
                        loss = None
                        loss_retries = 0
                    elif last_recognized or loss is None:
                        loss = visible.t_mono
                        loss_retries = 0
                    # A facade that stays lost must not end the search after two
                    # tries: #252 requires reacquisition after combat or a
                    # shove. A failed search is still a declared recovery phase
                    # with no combat, so the per-episode retries stay bounded
                    # and a reacquisition holds the landmark before leaving it.
                    if (not station_ready and not recognized and now >= departure_at
                            and recovery_attempts < 8 and loss_retries < 2
                            and now >= (hold_until or 0)
                            and (last_recognized or now >= next_walk)):
                        loss_retries += 1
                        screenshot(visible, f"loss-{recovery_attempts+1}.png")
                        search()
                        last_recognized = scene[-1]["recognized"]
                        last_scene_at = scene[-1]["at"]
                        next_walk = time.monotonic() + 5
                        continue
                    last_recognized = recognized
                else:
                    recognized = last_recognized
                # The Station approach finds the facade itself with bounded
                # reacquire turns, so it does not wait for a currently
                # recognized scene; a bounded retry keeps a failed approach
                # from consuming the rest of the sequence.
                if station_ready:
                    station_attempts += 1
                    station_interaction()
                    if interaction:
                        break
                    station_after = time.monotonic() + 8
                    next_walk = time.monotonic() + 5
                    continue
                if recognized and now >= next_walk:
                    walking_until = now + .8
                    next_walk = now + 3
                    walking_name = walk_names[walk_index % len(walk_names)]
                    walk_index += 1
                    walked.add(walking_name)
                if now < walking_until and recognized:
                    player.maneuver_tick(walking_name)
                    last_walk = walking_name
                else:
                    player.combat_tick()
                time.sleep(.005)
            if scene and not scene[-1]["recognized"] and interaction is None:
                # The sequence-exit fallback is a fresh episode, not the stale
                # stamp left by an earlier search that never reacquired.
                loss = current_loss(scene) or loss
                search()
                if scene[-1]["recognized"] and not station_attempted:
                    station_interaction()
        except Exception as exc:
            error = str(exc)
            raise
        finally:
            end = time.monotonic()
            ctx.tail.poll()
            terminal_end = ctx.tail.cursor()
            try:
                revoke()
            finally:
                video.close()
            for visible, name in snapshots:
                stride = visible.width * visible.channels
                rows = [visible.pixels[i:i+stride] for i in range(0, len(visible.pixels), stride)]
                write_png(Image(visible.width, visible.height, visible.channels, rows), directory / name)
            ctx.tail.poll()
            events = [dict(event.fields, event_type=event.event_type, epoch=event.epoch,
                           source_offset=event.offset)
                      for event in ctx.tail.events_since(cursor, family="BZT")
                      if event.event_type in COMBAT_EVIDENCE_EVENTS]
            report = summarize_combat(combat.track, events, console_text=ctx.tail.text)
            samples = [r["sample"] for r in combat.track if r.get("sample")]
            # Pose is evaluated only after the visual route has ended.
            excursion = max((math.dist(samples[0]["eye"][:2], s["eye"][:2])
                             for s in samples), default=0) if samples else 0
            recoveries = recovery_verdict(combat.track, report["shot_brackets"], recoveries, scene, audit.records)
            terminal_events = [dict(event.fields, source_offset=event.offset)
                               for event in ctx.tail.events_since(cursor, family="BZ_EVENT", event_type="END_GAME")
                               if event.offset < terminal_end]
            continuity = match_continuity(combat.track, terminal_events)
            station_opens = [dict(event.fields, source_offset=event.offset)
                             for event in ctx.tail.events_since(cursor, family="BZ_EVENT", event_type="STATION_OPEN")]
            arbitration = station_arbitration_verdict(use_windows, station_opens, audit.records, combat.track)
            journal = shop.journal if shop is not None else []
            shop_evidence = {
                "enabled": shop is not None,
                "spawn_balance": shop.spawn_balance if shop is not None else None,
                "exemplar_labels": {"name": sorted({item.label for item in weapon_exemplars}),
                                    "prompt": sorted({item.label for item in prompt_exemplars})},
                "wall_cues": shop_wall_cues,
                "ticks": shop_log,
                "dispatched_use": shop_dispatches,
                "purchases": [entry for entry in journal if entry.get("reason") == "wall_hud_confirmed"],
                "journal": journal,
            }
            (directory / "shop.json").write_text(json.dumps(shop_evidence, indent=2, allow_nan=False))
            report.update(guidance=guidance, scene=scene, loss_at=loss, reacquired_at=recovered,
                          interaction=interaction, station_opens=station_opens, arbitration=arbitration,
                          match_continuity=continuity,
                          eye_horizontal_excursion=excursion, recovery_attempts=recovery_attempts,
                          recovery_evidence=recoveries, diagnostic_only=True, error=error)
            motion = (measure_motion(ctx.input.log, envelope.scales, start=start, end=end, expect_look=False)
                      if start is not None and end > start else {"passed": False})
            certification = certify_active_look(combat.track, audit.records)
            motion.update(envelope_passed=motion["passed"],
                          frame_gaps=video.report()["delivery_gaps"],
                          scene_label_gaps=[(a["at"], b["at"]) for a,b in zip(scene, scene[1:])
                                            if b["at"] - a["at"] >= .5],
                          clip=str(clip), exceptions=envelope.events, capture=video.report(),
                          maneuver_dwell=measure_maneuver_dwell(audit.records))
            motion.update(certification)
            motion["passed"] = bool(motion["envelope_passed"] and certification["passed"]
                                    and not motion["frame_gaps"] and not motion["scene_label_gaps"]
                                    and not motion["capture"]["capture_pts_gaps"])
            (directory / "combat-private.json").write_text(json.dumps(
                {"samples": combat.track, "events": events, "report": report}, indent=2, allow_nan=False))
            (directory / "combat-metrics.json").write_text(json.dumps(report, indent=2, allow_nan=False))
            (directory / "motion.json").write_text(json.dumps(motion, indent=2, allow_nan=False))
            (directory / "input_log.json").write_text(json.dumps(ctx.input.log, indent=2, allow_nan=False))
            (directory / "input_attempt_log.json").write_text(json.dumps(ctx.input.attempt_log, indent=2, allow_nan=False))
            (directory / "audit.json").write_text(json.dumps(audit.report(), indent=2, allow_nan=False))
            ctx.input.motion = None
    finally:
        if video.process.poll() is None:
            video.close()
    ctx.check("real_shots", report["shots"] > 0)
    ctx.check("real_hit_awards", report["hit_awards"] > 0)
    ctx.check("real_kills", report["kills"] > 0)
    ctx.check("real_reload", report["reload_completions"] > 0)
    ctx.check("close_knife_attempt", report["knife_attempts"] > 0)
    ctx.check("combat_displacement_and_recovery", any(row["passed"] for row in recoveries))
    ctx.check("single_match_continuity", continuity["passed"])
    ctx.check("motion_envelope", motion["passed"])
    ctx.check("walk_reload_overlap", motion["maneuver_dwell"].get("reload_walk", {}).get("reload_overlap_s", 0) > 0)
    ctx.check("shot_notification_pose", report["angular_error_denominator"] == report["shots"] and report["shots"] > 0)
    ctx.check("live_interaction_arbitration", bool(interaction and any(window["passed"] for window in arbitration)))
    ctx.check("video_complete", video.process.returncode == 0 and not video.errors and clip.is_file() and clip.stat().st_size > 0)
