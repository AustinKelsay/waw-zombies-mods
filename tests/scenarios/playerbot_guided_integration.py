"""Unarranged Solo test-game PlayerPort QA; never a route-cohort recording."""
import json
import math
import os
import sys
from pathlib import Path
import time

import _common as common
from waw_harness.capture import Image, write_png
from waw_harness import bridge
from waw_harness import playerbot_retrace as retrace_mod
from waw_harness import playerbot_station as station
from waw_harness.playerbot import AttemptAudit, GameplayAction, ports
from waw_harness.playerbot_recorder import digest, read_json
from waw_harness.playerbot_capture import RenderedClip
from waw_harness.playerbot_combat import COMBAT_EVIDENCE_EVENTS, AimSettings, GuidedGameCombat, summarize_combat
from waw_harness.playerbot_motion import certify_active_look, measure_motion
from waw_harness.playerbot_integration_evidence import current_loss, match_continuity, measure_maneuver_dwell, recovery_verdict, station_arbitration_verdict
from waw_harness.playerbot_integration_evidence import WALK_BURST_S
from waw_harness.playerbot_hud import load_exemplars, read_prompt
from waw_harness.playerbot_integration_evidence import purchase_corroborated
from waw_harness.playerbot_navigation import recovery_reposition, station_approach_cue
from waw_harness.playerbot_scene import SceneReader, analyze_frame
from waw_harness.playerbot_shop import SHOP_PRICES, ShopPolicy, ShopView, spawn_room_for_prompt
from waw_harness.playerbot_wallbuy import BACK_PIECE_S, BACK_PIECES, FORWARD_PIECE_S, WallHoldScene, buy_wall
from waw_harness.playerbot_approach import COMBAT, END, OUTLINE, SHOP_WAIT, SpawnApproach, departure_deadline, transaction_state
from waw_harness.scenarios import Scenario


# Bounded wait for the first shot before the Station entry (see the main sequence loop).
STATION_SHOT_WAIT_S = 120
# Wall purchase transactions per take: a stopped overshoot retries, but a take never buys without bound.
WALL_TRANSACTIONS = 3

SCENARIO = Scenario(
    id="playerbot_guided_integration",
    title="Player Bot: integrated game QA and visual landmark recovery",
    map_name="nazi_zombie_prototype", dvars=common.ENHANCED_DVARS, launch_cmd="+map",
    fresh_boot=True, explicit_only=True, tiers=(), timeout_s=330,
)


def enable_declared_aid(ctx, audit) -> dict:
    """The test-profile invulnerability aid (#252 finish line): one closed command, engine ACK required.

    The declaration comes from the launch record written before boot (run_playerbot_guided). The
    request, its ACK and the engine's own reply are logged; a missing or refused ACK fails the take.
    """
    launch_path = Path(os.environ["WAW_GUIDED_LAUNCH"])
    audit.declare_aid(launch=read_json(launch_path), launch_sha256=digest(launch_path))
    reply = ctx.bridge.send(bridge.AID_COMMAND, owner=bridge.AID_OWNER)
    aid = {"command": bridge.AID_COMMAND, "seq": reply.seq, "nonce": reply.nonce, "presses": reply.presses,
           "ack": reply.ack.raw, "events": [event.raw for event in reply.events],
           "launch_sha256": digest(launch_path), "label": "aided_movement_diagnostic"}
    ctx.evidence.meta["invulnerability_aid"] = aid
    ctx.require("invulnerability_aid_engine_ack", reply.ok and reply.ack.fields.get("invuln") == "1",
                reply.ack.raw)
    (ctx.evidence.ensure() / "aid.json").write_text(json.dumps(aid, indent=2, allow_nan=False))
    return aid


def spawn_kar98k_confirmed(shop_evidence) -> bool:
    """The spawn Kar98k is bought when the HUD shows the -200 debit (journaled as wall_hud_confirmed)
    and the private engine weapon list recorded at that confirmation holds ``kar98k``."""
    return purchase_corroborated(shop_evidence["purchases"], shop_evidence["purchase_corroboration"])


def run(ctx):
    # The scene reader and the capture pipe share the interpreter with the look loop.
    # A 1 ms GIL hand-off keeps the look slots on time (the default 5 ms lets a frame
    # arrive late and push a route look past the 150 ms certificate).
    previous_interval = sys.getswitchinterval()
    sys.setswitchinterval(min(previous_interval, .001))
    try:
        return _run(ctx)
    finally:
        sys.setswitchinterval(previous_interval)


def _run(ctx):
    directory = ctx.evidence.ensure()
    # Short live diagnostic (#253 overshoot): the take ends right after the spawn approach,
    # so the only verdict is whether the guided purchase charged and changed the weapon.
    spawn_only = os.environ.get("WAW_GUIDED_SPAWN_ONLY") == "1"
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
    # Aided variant only when the pre-boot launch record declared it; otherwise nothing is sent.
    aid_mode = os.environ.get("WAW_GUIDED_AID", "none")
    if aid_mode not in ("none", "invulnerability"):
        ctx.fail(f"Unknown guided aid declaration {aid_mode!r}")
    aid = enable_declared_aid(ctx, audit) if aid_mode == "invulnerability" else None
    game_mode = os.environ.get("WAW_GUIDED_MODE", "standard")
    if game_mode not in ("standard", "survival"):
        ctx.fail(f"Unknown guided mode declaration {game_mode!r}")
    if game_mode == "survival":
        from waw_harness import playerbot_survival_mode as survival_mode
        if aid_mode != "none":
            ctx.fail("Survival mode refuses the invulnerability aid")
        survival_mode.audit_launch(read_json(Path(os.environ["WAW_GUIDED_LAUNCH"])))
        # Scenery recognition and HUD freshness come from the live frame loop; until that
        # feed is connected they read as absent, so kiting stays inert (fail closed).
        combat.survival = survival_mode.SurvivalPilot(combat.policy)
        combat.survival_inputs = lambda: (False, False, ctx.tail.text)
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
    # Every scenery and HUD reading runs on this worker, never on the control loop:
    # a 150 ms reading on the loop is the #252 active-look gap (see playerbot_scene).
    reader = SceneReader(lambda frame: analyze_frame(frame, weapon_exemplars=weapon_exemplars,
                                                     prompt_exemplars=prompt_exemplars))
    approach = {"outline_frames": 0, "turns": 0, "steps": 0, "ended_at": None, "purchased": False}
    shop = None
    wall_transactions = 0
    shop_log = []
    shop_wall_cues = []
    shop_dispatches = []
    interaction = None
    last_walk = None
    station_attempted = False
    station_attempts = 0
    # The last rendered sighting of the static facade, kept across the Station, search and approach states (#252).
    facade_memory = station.FacadeMemory()
    hold_until = start = None
    snapshots = []
    use_windows = []
    purchase_corroboration = []

    def reading_for(visible):
        """The newest completed scene reading, or None while it is stale or pending.

        Every reading that shows the static facade also refreshes the shared last-seen side (#252).
        """
        reader.offer(visible)
        current = reader.latest()
        bounds = (current.station_wide or {}).get("facade_bounds") if current is not None else None
        if bounds:
            facade_memory.observe(current.t_mono, (bounds[0] + bounds[2]) / 2 / width)
        return current

    def wide_scene(visible):
        reading = reading_for(visible)
        return reading.station_wide if reading is not None else {"recognized": False, "lit_pixels": 0}

    def record_scene(visible, phase):
        reading = reading_for(visible)
        recognized = bool(reading is not None and reading.station.get("recognized"))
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
        nonlocal shop, wall_transactions
        reading = reading_for(visible)
        if reading is None:
            return
        if shop is None:
            # The spawn baseline is the first readable HUD balance in the first
            # five seconds, before any income or spend, not one unlucky frame.
            if visible.t_mono - start > 5:
                return
            balance = reading.labels.get("visible_score")
            if balance is None:
                return
            shop = ShopPolicy(balance)
            shop_log.append({"at": visible.t_mono, "event": "spawn_balance", "balance": balance})
        wall = reading.wall
        if wall.recognized and len(shop_wall_cues) < 6:
            shop_wall_cues.append({"at": visible.t_mono, "bounds": wall.bounds,
                                   "fill": round(wall.fill, 3), "aspect": round(wall.aspect, 2)})
            screenshot(visible, f"wall-cue-{len(shop_wall_cues)}.png")

        def view_for(room):
            return ShopView.from_labels(reading.t_mono, reading.labels or {"clip": None}, room=room)

        room = "spawn" if wall.recognized else None
        view = view_for(room)
        # The exact rendered spawn wall prompt is itself the room evidence (#253).
        if spawn_room_for_prompt(view) != room:
            room = spawn_room_for_prompt(view)
            view = view_for(room)
        decision = shop.decide(view, time.monotonic())
        if decision.reason == "wall_hud_confirmed":
            # Private corroboration (#253), recorded at every HUD-confirmed purchase whichever path
            # confirmed the debit (the hold or the post-hold window). The bot never reads it.
            purchase_corroboration.append({"at": visible.t_mono,
                                           "engine_weapons_private": ctx.probe("weapons").get("weapons")})
        if decision.action == "wait":
            return
        if not shop_log or shop_log[-1].get("reason") != decision.reason:
            shop_log.append({"at": visible.t_mono, "action": decision.action, "reason": decision.reason,
                             "balance": view.balance, "weapon": view.weapon, "clip": view.clip,
                             "reserve": view.reserve, "prompt": view.prompt, "room": view.room})
        if decision.action == "use":
            first_edge = len(ctx.input.log)
            press_at = time.monotonic()
            entry = {"at": visible.t_mono, "reason": decision.reason,
                     "max_hold_s": decision.hold_ms / 1000, "press_at": press_at}
            shop_dispatches.append(entry)
            if decision.reason == "wall":
                # Stop, certify a frame captured after the last movement edge, and press only
                # if the prompt still reads on it; an overshoot backs up (bounded) and retries.
                # See waw_harness.playerbot_wallbuy for the rule and the attempt-6 evidence.
                if wall_transactions >= WALL_TRANSACTIONS:
                    shop.abandon(view, "wall_transactions_exhausted")
                    entry.update(abandoned=True, reason="wall_transactions_exhausted")
                    entry["input"] = []
                    return
                wall_transactions += 1
                before, price = view.balance, SHOP_PRICES[view.prompt]

                def press(_certified):
                    since = time.monotonic()
                    # Held until the rendered -price debit on a frame captured after the press began,
                    # or until the bound (#253: the debit alone confirms the buy). Every completed
                    # scene reading is recorded through the whole purchase, so the timeline has no gap.
                    shop.press_started(since)

                    def debited():
                        return wall_scene.poll(player.frame, before=before, price=price, since=since) is not None

                    held = player.hold_use(decision.hold_ms / 1000, debited)
                    entry["held_s"] = held
                    entry["debit_confirmed"] = held is not None
                    if held is not None:
                        screenshot(wall_scene.confirmed, f"wall-bought-{wall_transactions}.png")
                        # Private corroboration (#253): the engine's own weapon list after the debit.
                        # Recorded as purchase evidence only; the bot never reads it to decide.
                        entry["engine_weapons_private"] = ctx.probe("weapons").get("weapons")
                    # Evidence of the rendered result after every press, confirmed or not.
                    screenshot(player.frame(), f"wall-after-press-{wall_transactions}.png")
                    return held is not None

                def back_up():
                    for _ in range(BACK_PIECES):
                        wall_scene.frame(player.frame)  # each back-up piece follows a fresh, recorded frame
                        player.act(GameplayAction("back", BACK_PIECE_S))
                    approach["backups"] = approach.get("backups", 0) + 1

                wall_scene = WallHoldScene(reader, scene, phase="wall_buy")
                outcome = buy_wall(view.prompt, next_frame=lambda: wall_scene.frame(player.frame), log=ctx.input.log,
                                   read_prompt=lambda frame: read_prompt(frame, prompt_exemplars),
                                   press=press, back_up=back_up)
                entry["outcome"] = outcome.outcome
                entry["certification"] = outcome.trace
                if outcome.outcome != "pressed":
                    shop.abandon(view, outcome.outcome)
                    entry.update(abandoned=True, reason=outcome.outcome)
            else:
                player.act(decision.gameplay_action())
            entry["input"] = ctx.input.log[first_edge:]

    def spawn_approach():
        """Bounded frame-driven walk from spawn to the spawn-room wall (#253).

        The planner (waw_harness.playerbot_approach) picks every step from the newest
        rendered frame and the wall transaction state: a recognized outline is centred by
        turns and approached with short forward pieces, and with no outline in view it
        sweeps. It returns control to the combat/route sequence once the wall purchase
        resolves, when the outline gives up, or at its bound. Each step is decided from the
        rendered frame only: no engine coordinate, no probe and no camera aim.
        """
        player.set_phase("navigation")
        plan = SpawnApproach(time.monotonic())
        while True:
            if not ctx.session.alive() or not ctx.input.is_focused(ctx.window):
                break
            visible = player.frame()
            record_scene(visible, "approach")
            shop_step(visible)
            reading = reading_for(visible)
            wall = reading.wall if reading is not None else None
            outline = bool(wall is not None and wall.recognized)
            action = plan.step(time.monotonic(), outline=outline,
                               transaction=transaction_state(shop, wall_transactions > 0))
            if action == END:
                break
            if action == SHOP_WAIT:
                time.sleep(.02)
            elif action == COMBAT:
                # Combat keeps running while the outline is stepped into (#253 no-shooting fix).
                player.combat_tick()
                time.sleep(.01)
            elif action == OUTLINE:
                approach["outline_frames"] += 1
                if wall.center > .58:
                    player.maneuver_tick("reacquire_right")
                    approach["turns"] += 1
                elif wall.center < .42:
                    player.maneuver_tick("reacquire")
                    approach["turns"] += 1
                else:
                    # A short piece, so the loop reads the rendered prompt before the next one (#253).
                    player.act(GameplayAction("forward", FORWARD_PIECE_S))
                    approach["steps"] += 1
            elif action == "forward":
                player.act(GameplayAction("forward", FORWARD_PIECE_S))
                approach["steps"] += 1
            else:
                player.maneuver_tick(action)
                approach["turns"] += 1
        approach["ended_at"] = time.monotonic()
        approach["end_reason"] = plan.end_reason
        approach["purchased"] = any(entry.get("reason") == "wall_hud_confirmed"
                                    for entry in (shop.journal if shop is not None else []))
        player.set_phase("navigation")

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
        direction = station.sweep_maneuver(facade_memory, 0.0)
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
                wide = wide_scene(visible)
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
                # Turn so the partly visible facade moves toward the centre (#252 take 4-6: the old 24.5%
                # threshold turned away from a left-side facade).
                x0, _, x1, _ = wide["facade_bounds"]
                direction = station.turn_toward((x0+x1)/2 / width)
            elif not wide.get("facade_bounds"):
                direction = station.sweep_maneuver(facade_memory, now - search_start)
            player.maneuver_tick(direction)
        player.set_phase("navigation")

    def station_interaction():
        """Walk up to the visible facade, then demonstrate a blocked combat tick (#252 take 4 stall).

        Each rendered reading yields one decision from waw_harness.playerbot_station: turn to centre the
        static facade, walk one forward piece while centred and short of the gate, or press Use at the
        gate. A single cue dropout holds the view; a long loss turns back toward the side the facade was
        last seen. No station coordinate, engine pose or pixel aim is used.
        """
        nonlocal interaction
        player.set_phase("recovery")
        until = time.monotonic() + 22
        attempted_uses = 0
        approach = station.StationApproach(memory=facade_memory)
        previous = None
        while time.monotonic() < until:
            visible = player.frame()
            current = reading_for(visible)
            wide = current.station_wide if current is not None else {"recognized": False, "lit_pixels": 0}
            record_scene(visible, "station_approach")
            scene[-1]["wide_facade"] = wide
            reading = None
            if current is not None and station_approach_cue(wide):
                x0, _, x1, _ = wide["facade_bounds"]
                # ``captured`` is the frame this reading was taken from: the settle rule needs its capture time.
                reading = {"center": (x0+x1)/2 / width, "relative_height": wide["relative_height"],
                           "captured": current.t_mono}
            decision = approach.step(time.monotonic(), reading)
            if previous == "turn" and decision[0] != "turn":
                # A turn burst ends here and the next action is intentional no-look (settle, step or Use).
                # Declared as a boundary so the arc is not counted as a missed or idle active-look gap (#319).
                player.end_maneuver("station_settle")
            previous = decision[0]
            if decision[0] == "hold":
                time.sleep(.02)
                continue
            if decision[0] == "turn":
                if attempted_uses and approach.lost:
                    # A vanished facade after Use may mean a newly opened panel.
                    # Never resume combat until that UI transition is resolved.
                    interaction = {"at": visible.t_mono, "phase": "station", "attempted": True,
                                   "use_attempts": attempted_uses}
                    player.set_phase("station")
                    visible = player.frame()
                    screenshot(visible, "station-after.png")
                    player.combat_tick()
                    return
                # A phase change clears the fresh frame the port needs, so take a new one after it.
                player.set_phase("recovery")
                player.frame()
                player.maneuver_tick(decision[1])
                continue
            if decision[0] == "forward":
                player.set_phase("station")
                player.frame()
                player.act(GameplayAction("forward", decision[1]))
                continue
            # decision == ("use", None): the facade is centred and within the gate.
            player.set_phase("station")
            visible = player.frame()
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
                if not station_approach_cue(wide_scene(visible)):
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

    def retrace_to_facade():
        """Replay the inverse of the route's own input since the facade was last recognized (#252 take 2).

        Walk holds are reversed and look packets counter-turned in the same interleaved order. Yaw and
        history come only from the bot's dispatched input through the signed calibration; no engine pose,
        zombie position or pixel steers it, and frames only confirm the facade. Combat interrupts between
        steps and the replay resumes from where it stopped. Time and walking are capped, the view is then
        trimmed to the recognized yaw, and the existing bounded search follows if the facade is still unseen.
        """
        seen = [row["at"] for row in scene if row["recognized"]]
        if not seen:
            outcome = "no_recognition"
            result = {"outcome": outcome}
        elif ctx.input.motion is None:
            result = {"outcome": "no_envelope"}
        else:
            last_seen = max(seen)
            scale = ctx.input.motion.scales[0]
            target = retrace_mod.yaw_deg(ctx.input.log, until=last_seen, yaw_scale=scale)
            history = retrace_mod.walk_history(ctx.input.log, since=last_seen)
            run = retrace_mod.Retrace(history, started=time.monotonic(), yaw_target=target, yaw_scale=scale)
            names = {"w": "forward", "s": "back", "a": "left", "d": "right"}
            player.set_phase("navigation")
            outcome = None
            last_combat = last_sample = time.monotonic()
            while not run.finished and outcome is None:
                if not ctx.session.alive() or not ctx.input.is_focused(ctx.window):
                    outcome = "interrupted"
                    break
                now = time.monotonic()
                if not run.ready(now):
                    if retrace_mod.sample_due(now, last_sample):
                        # Keep frames and scene labels flowing through idle waits (take 3 gap failure).
                        visible = player.frame()
                        last_sample = time.monotonic()
                        if record_scene(visible, "retrace"):
                            outcome = "reacquired"
                            break
                    if now - last_combat >= 1.0:
                        # Combat owns the camera between steps; the replay resumes after it.
                        player.combat_tick()
                        last_combat = time.monotonic()
                    time.sleep(.005)
                    continue
                visible = player.frame()
                last_sample = time.monotonic()
                if record_scene(visible, "retrace"):
                    outcome = "reacquired"
                    break
                action = run.due(time.monotonic())
                if action is None:
                    continue
                if action[0] == "hold":
                    player.act(GameplayAction(names[action[1]], action[2]))
                else:
                    player.look(action[1])
            if outcome is None:
                outcome = run.limit or "replayed"
                trim_started = time.monotonic()
                while outcome == "replayed" and time.monotonic() - trim_started < retrace_mod.TRIM_MAX_S:
                    yaw_now = retrace_mod.yaw_deg(ctx.input.log, yaw_scale=scale)
                    name = retrace_mod.trim_maneuver(yaw_now, target, scale)
                    if name is None:
                        break
                    visible = player.frame()
                    if record_scene(visible, "retrace"):
                        outcome = "reacquired"
                        break
                    player.maneuver_tick(name)
                if outcome == "replayed" and record_scene(player.frame(), "retrace"):
                    outcome = "reacquired"
            run.finish(outcome)
            result = {**run.evidence(), "outcome": outcome, "history_entries": len(history),
                      "yaw_residual_deg": round(retrace_mod.yaw_deg(ctx.input.log, yaw_scale=scale) - target, 2)}
        ctx.evidence.meta["retrace"] = result
        (directory / "retrace.json").write_text(json.dumps(result, indent=2, allow_nan=False))
        return result

    try:
        try:
            player.set_phase("navigation")
            first = player.frame()
            start = time.monotonic()
            # One bounded wait for the first frame's own reading, before any look packet.
            reader.read_through(first)
            initial = record_scene(first, "engagement")
            ctx.require("initial_static_landmark", initial)
            spawn_approach()
            facade_at_approach_end = bool(scene and scene[-1]["recognized"])
            if not facade_at_approach_end:
                # Take 2: the wall purchase ended with the facade out of view; replay back to where it was seen.
                retrace_to_facade()
            # The spawn HUD balance is the observed funds baseline. An unreadable
            # score disables shopping for the take rather than assuming 500.
            # Shopping baseline: see shop_step (first readable spawn balance).
            # Allow a bounded natural engagement before the first landmark
            # recovery attempt. Early searching can exhaust recovery attempts
            # before the first shot even occurs; elapsed time is a public cue.
            # The natural engagement waits for the facade; a spawn approach that ends without it searches at once (#252 take 1).
            departure_at = departure_deadline(start, approach["ended_at"], facade_visible=facade_at_approach_end)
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
            # The entry gate reads ``recognized`` before the first in-loop scene record (take 7 failed on this).
            recognized = initial
            last_scene_at = first.t_mono
            # The Station waits for the first shot (#319 take 2 entered before any shot). A bounded wait stops
            # a take without shots from skipping the Station entirely.
            fire_rows_seen = 0
            fired = False
            while time.monotonic() < start + 245 and not spawn_only:
                if not ctx.session.alive() or not ctx.input.is_focused(ctx.window):
                    break
                visible = player.frame()
                now = time.monotonic()
                # The Station approach is the sequence terminus and finds the
                # facade itself with bounded reacquire turns, so it does not
                # wait for a currently recognized scene. Once its preconditions
                # hold it outranks further landmark searches, which otherwise
                # consume the remaining sequence in declared recovery phases.
                # The Station approach starts only on a fresh facade detection (not a timer), with the walk
                # coverage and attempt budget met. Until then the normal combat/navigation loop runs.
                # Only new combat rows are scanned: the track grows with every tick.
                for row in combat.track[fire_rows_seen:]:
                    fired = fired or row.get("decision", {}).get("action") == "fire"
                fire_rows_seen = len(combat.track)
                station_ready = station.station_entry_due(
                    now=now, detected=bool(recognized) and now - last_scene_at <= .5,
                    walked=walked >= set(walk_names), attempts=station_attempts,
                    not_before=station_after or 0,
                    shot=fired or now - start > STATION_SHOT_WAIT_S)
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
                    walking_until = now + WALK_BURST_S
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
            if not spawn_only and scene and not scene[-1]["recognized"] and interaction is None:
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
            shop_evidence["spawn_approach"] = approach
            shop_evidence["purchase_corroboration"] = purchase_corroboration
            shop_evidence["dispatched_use"] = shop_dispatches
            (directory / "shop.json").write_text(json.dumps(shop_evidence, indent=2, allow_nan=False))
            report.update(guidance=guidance, scene=scene, loss_at=loss, reacquired_at=recovered,
                          interaction=interaction, station_opens=station_opens, arbitration=arbitration,
                          match_continuity=continuity,
                          eye_horizontal_excursion=excursion, recovery_attempts=recovery_attempts,
                          recovery_evidence=recoveries, diagnostic_only=True, error=error,
                          invulnerability_aid=aid, eligibility=audit.report()["eligibility"])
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
        reader.close()
        if video.process.poll() is None:
            video.close()
    if spawn_only:
        # Harness-side verdict after the take: the bot never read these probes to decide anything.
        engine = {"score": ctx.probe("hud").get("score"), "weapons": ctx.probe("weapons").get("weapons")}
        common.record(ctx, "spawn_only_engine_after", engine)
        ctx.check("spawn_wall_debit_200_with_kar98k", spawn_kar98k_confirmed(shop_evidence),
                  str({"purchases": shop_evidence["purchases"], "engine_after": engine,
                       "outcome": shop_dispatches[-1:]}))
        return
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
    ctx.check("spawn_kar98k_bought_hud_debit", spawn_kar98k_confirmed(shop_evidence),
              str(shop_evidence["purchases"]))
