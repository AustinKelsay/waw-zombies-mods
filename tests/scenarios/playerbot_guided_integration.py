"""Unarranged Solo test-game PlayerPort QA; never a route-cohort recording."""
import json
import collections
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
from waw_harness import playerbot_sequence as sequence_mod
from waw_harness.playerbot import AttemptAudit, GameplayAction, ports
from waw_harness.playerbot_recorder import digest, read_json
from waw_harness.playerbot_capture import RenderedClip
from waw_harness.playerbot_combat import COMBAT_EVIDENCE_EVENTS, AimSettings, GuidedGameCombat, sample_game, summarize_combat
from waw_harness.playerbot_motion import certify_active_look, measure_motion
from waw_harness.playerbot_integration_evidence import match_continuity, measure_maneuver_dwell, recovery_verdict, station_arbitration_verdict
from waw_harness.playerbot_ocr_worker import CERTIFY_WAIT_S, OcrWorker

# A certified frame's prompt read may wait this long for its own OCR reading (off the look tick, in the purchase path).
# A certificate's own bound (#289 take 17): its read never waits behind background work.
WALL_OCR_WAIT_S = CERTIFY_WAIT_S
from waw_harness.playerbot_integration_evidence import purchase_corroborated
from waw_harness.playerbot_navigation import recovery_reposition, station_approach_cue
from waw_harness.playerbot_scene import SceneReader, SceneTimeline, analyze_frame
from waw_harness.playerbot_shop import (AMMO_REFILL, FRESH_S, SHOP_PRICES, ShopView, spawn_room_for_prompt,
                                        wall_press_may_have_debited)
from waw_harness import playerbot_survival_mode as survival_mode
from waw_harness import playerbot_resupply as resupply_mod
from waw_harness import playerbot_panel as panel
from waw_harness import playerbot_evidence_writer as evidence_writer
from waw_harness import playerbot_repair_trip as repair_trip
from waw_harness import playerbot_navigate as navigate
from waw_harness import playerbot_handoff as handoff_mod
from waw_harness.playerbot_wallbuy import (BACK_PIECE_S, BACK_PIECES, DEBIT_SETTLE_MAX_S, FORWARD_PIECE_S, TAP_HOLD_S,
                                           POST_STOP_MAX_FRAMES, WallHoldScene, ammo_verdict, await_debit, buy_wall,
                                           repress_allowed, weapon_corroboration)
from waw_harness.playerbot_approach import (COMBAT, END, OUTLINE, READING_WAIT, SHOP_WAIT, SpawnApproach,
                                            departure_deadline, spawn_transaction)
from waw_harness.scenarios import Scenario


# Wall purchase transactions per take: a stopped overshoot retries, but a take never buys without bound.
WALL_TRANSACTIONS = 3
# Survival (#289) refills a dry Kar98k several times across five rounds; still bounded per take.
SURVIVAL_WALL_TRANSACTIONS = 8
RESUPPLY_TRIPS_MAX = 4
SPAWN_GUN_TRIES = 3
SPAWN_GUN_RETRY_S = 20.0
REPAIR_POLL_S = 2.0
# The frame-driven spawn approach has no zombie distance of its own, so survival samples the engine this often.
APPROACH_THREAT_CHECK_S = 0.5
# The survival spawn baseline is read this long at most before the first move (#289 take 14: it never was).
SPAWN_BALANCE_WAIT_S = 2.0

SCENARIO = Scenario(
    id="playerbot_guided_integration",
    title="Player Bot: integrated game QA and visual landmark recovery",
    map_name="nazi_zombie_prototype", dvars=common.ENHANCED_DVARS, launch_cmd="+map",
    fresh_boot=True, explicit_only=True, tiers=(), timeout_s=1560,  # survival bound 25 min plus boot and teardown
)


class RepairPort:
    """The repair trip's one input path (#289): the shared player port, one bounded action or look at a time.

    Walks go through ``act`` (fresh-frame and phase gates, one press released on exit) and looks through the port's
    own look gate. Each look request takes a fresh frame first, because the port consumes its frame.
    """

    NAMES = {"w": "forward", "s": "back", "a": "left", "d": "right"}

    def __init__(self, player, input_owner):
        self.player = player
        self.input_owner = input_owner

    def walk(self, key, seconds):
        self.player.act(GameplayAction(self.NAMES[key], seconds))
        return True

    def look(self, counts):
        self.player.frame()
        return self.player.look((counts, 0))[0]

    def hold_use(self, max_s, confirmed):
        return self.player.hold_use(max_s, confirmed)

    def release(self):
        self.input_owner.release_all()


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
    survival_pilot = None
    # Between-waves board repair (#289): built in survival only; the aided Station diagnostic never reaches it.
    repair_loop = None
    if game_mode == "survival":
        if aid_mode != "none":
            ctx.fail("Survival mode refuses the invulnerability aid")
        survival_mode.audit_launch(read_json(Path(os.environ["WAW_GUIDED_LAUNCH"])))
        # The frame-fed inputs for kiting are attached once the scene reader exists (below).
        survival_pilot = survival_mode.SurvivalPilot(combat.policy)
        combat.survival = survival_pilot
        repair_loop = repair_trip.RepairLoop(survival_pilot, barricades=repair_trip.load_barricades(),
                                             spawn=repair_trip.load_spawn())
    station_allowed = survival_mode.station_terminus_enabled(game_mode)
    wall_limit = SURVIVAL_WALL_TRANSACTIONS if survival_pilot is not None else WALL_TRANSACTIONS
    # The loop bound: 245 s for the aided diagnostic, a long bound for survival (ends on round 6 or game over).
    run_s = survival_mode.run_seconds(game_mode)
    spawn_gun = {"tries": 0, "last": -math.inf}
    # The spawn-buy effort across the whole take: reads, sweeps and certificates. A fight in place never counts (#289 take 17).
    spawn_effort = handoff_mod.SpawnBuyEffort()
    # Survival evidence: resupply requests, walk-backs and repair decisions, all from frames.
    resupply = {"pending": None, "trips": 0, "log": []}
    repair_log = []
    repair_next = 0.0
    repair_frames = []
    gun_state = {"dry": False}
    envelope = ctx.input.motion
    x, y, width, height = ctx.client_region()

    cursor = ctx.tail.cursor()
    start = None
    scene = []
    # Every completed scene reading, in completion order (SceneTimeline). The gap check reads this, not the sampled rows.
    scene_timeline = []
    error = None
    recovered = None
    seq = None
    recovery_attempts = 0
    recoveries = []
    clip = directory / "integration.mp4"
    video = RenderedClip(ctx.display, (x, y, width, height), clip, directory / "capture.log")
    def pump_frames():
        """Keep frames and scene readings flowing while the control thread holds a key or waits on OCR (#289 take 14).

        A held walk piece or a certificate wait used to park the frame consumer for its whole length: the take's
        15 frame gaps of 0.55 s each overlapped one 0.5 s walk piece. Pumping consumes the newest fresh frame and
        offers it to the scene reader, and never waits.
        """
        timeline.observe(video.pump(), "pump")

    def next_frame():
        # Navigation also takes fresh frames for turns without consulting a
        # landmark. Those frames need the same independent scene coverage.
        return timeline.observe(video.frame(), "control")

    player, _, revoke = ports(ctx, audit, combat=combat, frame_source=next_frame, hold_pump=pump_frames)
    # #253 shopping from rendered frames only. Labels are the committed visual
    # exemplars; an unlabelled prompt is unknown, so no Use is dispatched for it.
    # OCR reads the rendered text: no labelled exemplars (playerbot_ocr).
    weapon_exemplars, prompt_exemplars = (), ()
    # Every scenery and HUD reading runs on this worker, never on the control loop:
    # a 150 ms reading on the loop is the #252 active-look gap (see playerbot_scene).
    # Text (prompt, panel, HUD points, weapon name) is read by the OCR worker on its own thread (#289 2026-12-10,
    # about 0.9 s a frame): the scene reader only takes its latest fresh results, and the control loop never waits.
    ocr = OcrWorker()
    ocr.set_phase("shop")
    reader = SceneReader(lambda frame: analyze_frame(frame, weapon_exemplars=weapon_exemplars,
                                                     prompt_exemplars=prompt_exemplars, ocr=ocr))
    timeline = SceneTimeline(reader, scene_timeline)
    scene_status = collections.Counter()

    def certified_score(frame):
        """The rendered score certified on exactly this frame (#289 take 15). Never the background snapshot."""
        return ocr.wait_for("score", frame, timeout=WALL_OCR_WAIT_S, pump=pump_frames)
    if survival_pilot is not None:
        # Kiting scenery and HUD freshness come only from the newest completed rendered reading;
        # an absent or stale reading fails closed inside frame_inputs.
        def survival_scene_inputs():
            # Evidence only, one count per survival tick: whether scenery was in view or the reading was too old.
            current = reader.latest()
            if current is None:
                scene_status["stale_reading" if reader.age() is not None else "no_reading"] += 1
            elif current.station.get("recognized") is True:
                scene_status["facade_narrow"] += 1
            elif current.station_wide.get("recognized") is True:
                scene_status["facade_wide_only"] += 1
            else:
                scene_status["no_facade"] += 1
            return survival_mode.frame_inputs(current, log_text=ctx.tail.text)

        combat.survival_inputs = survival_scene_inputs
    approach = {"outline_frames": 0, "turns": 0, "steps": 0, "ended_at": None, "purchased": False}
    shop = None
    last_decision = None
    wall_transactions = 0
    shop_log = []
    shop_wall_cues = []
    shop_dispatches = []
    interaction = None
    last_walk = None
    # The last rendered sighting of the static facade, kept across the Station, search and approach states (#252).
    facade_memory = station.FacadeMemory()
    start = None
    snapshots = []
    use_windows = []
    # Each Station close: the native STATION_CLOSE confirmation after Escape, or why it was not pressed (#319 take 2).
    station_closes = []
    purchase_corroboration = []

    def reading_for(visible):
        """The newest completed scene reading, or None while it is stale or pending.

        Every reading that shows the static facade also refreshes the shared last-seen side (#252).
        """
        timeline.drain("control")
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
        if seq is not None:
            # Every rendered reading feeds the sequence, whichever phase took it (#319).
            seq.on_reading(visible.t_mono, recognized=recognized)
        return recognized

    def screenshot(visible, name):
        # Keep actual capture bytes, defer PNG compression until input and
        # capture have stopped; evidence writing must not delay camera slots.
        snapshots.append((visible, name))

    def open_shop(balance, t):
        """The spawn baseline: the first readable HUD balance before any purchase (#289 take 14).

        Take 14 read its balance only inside a 5 s window from the start, and navigation to the wall took 6.4 s, so
        the shop never opened and every later decision was missing. Nothing is spent before the first purchase.
        """
        nonlocal shop
        shop = handoff_mod.open_spawn_policy(balance, purchases=wall_transactions)
        shop_log.append({"at": t, "event": "spawn_balance", "balance": balance})
        if survival_pilot is not None:
            survival_pilot.set_spawn_balance(balance)

    def certified_refill(frame, sample):
        """Use the stopped frame's prompt and balance, even when the background score is still legible."""
        label, balance = ocr.wait_for("refill", frame, timeout=FRESH_S, pump=pump_frames) or (None, None)
        return resupply_mod.refill_view(frame.t_mono, label, balance, vars(sample) if sample else None,
                                        owned="kar98k:gun" in shop.purchased)

    def shop_step(visible, certified_prompt=handoff_mod.NO_CERTIFICATE, *, refill=None):
        """One rendered-frame shopping decision (#253); journaled, never invented.

        Only ``use`` is dispatched, and only when the policy has an exact,
        recognized prompt. ``reload`` and ``switch`` stay advisory: the combat
        controller owns reloads and weapon selection, so they are not sent twice.
        ``certified_prompt`` is the OCR prompt read on this exact post-stop frame (the wall handoff); without it the
        prompt is the newest snapshot. Returns the ShopDecision made, or None before the baseline exists.
        """
        nonlocal shop, wall_transactions, last_decision
        last_decision = None
        reading = reading_for(visible)
        if reading is None:
            return last_decision
        if shop is None:
            if wall_transactions:
                return last_decision
            balance = reading.labels.get("visible_score")
            if balance is None:
                if not shop_log or shop_log[-1].get("event") != "spawn_balance_unread":
                    shop_log.append({"at": visible.t_mono, "event": "spawn_balance_unread"})
                return last_decision
            open_shop(balance, visible.t_mono)
        wall = reading.wall
        if wall.recognized and len(shop_wall_cues) < 6:
            shop_wall_cues.append({"at": visible.t_mono, "bounds": wall.bounds,
                                   "fill": round(wall.fill, 3), "aspect": round(wall.aspect, 2)})
            screenshot(visible, f"wall-cue-{len(shop_wall_cues)}.png")

        if refill is not None:
            view = refill
        else:
            labels = handoff_mod.decision_labels(reading.labels, certified=certified_prompt)
            view = ShopView.from_labels(reading.t_mono, labels or {"clip": None},
                                        room="spawn" if wall.recognized else None)
            if spawn_room_for_prompt(view) != view.room:
                view = ShopView.from_labels(reading.t_mono, labels, room="spawn")
            if survival_pilot is not None:
                view = resupply_mod.loadout_view(view, resupply_mod.latest_sample(combat.track),
                                                 guns_owned=resupply_mod.confirmed_guns(shop.journal))
        room = view.room
        if survival_pilot is not None:
            # Resupply has priority over a repair trip while the gun is dry (#289): the repair waits.
            gun_state["dry"] = view.depleted
        if certified_prompt is not handoff_mod.NO_CERTIFICATE:
            # Every certified read is journaled before the decision it leads to, whatever the decision (#289).
            shop.decision(view, "read", "certified_prompt", prompt=certified_prompt, frame_t=visible.t_mono)
        decision = shop.decide(view, time.monotonic())
        last_decision = decision
        if survival_pilot is not None and room is None and shop.can_resupply(view.weapon):
            # Away from the spawn wall a low or dry gun asks for a trip: the Kar98k, its refill or the Carbine (#289).
            request = survival_mode.resupply_request(
                survival_pilot, view, time.monotonic(),
                kar98k_tries=resupply_mod.gun_presses(shop.journal, "kar98k:gun"),
                may_have_debited=wall_press_may_have_debited(shop.journal))
            if request is not None and resupply["pending"] is None and resupply["trips"] < RESUPPLY_TRIPS_MAX:
                resupply["pending"] = {"at": visible.t_mono, "reason": request.reason, "target": request.target,
                                       "balance": view.balance, "weapon": view.weapon,
                                       "clip": view.clip, "reserve": view.reserve}
        if decision.reason == "wall_hud_confirmed":
            # Private corroboration (#253), recorded at every HUD-confirmed purchase whichever path
            # confirmed the debit (the hold or the post-hold window). The bot never reads it.
            purchase_corroboration.append({"at": visible.t_mono,
                                           "engine_weapons_private": ctx.probe("weapons").get("weapons")})
        if decision.action == "wait":
            return last_decision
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
                if wall_transactions >= wall_limit:
                    shop.abandon(view, "wall_transactions_exhausted")
                    entry.update(abandoned=True, reason="wall_transactions_exhausted")
                    entry["input"] = []
                    return last_decision
                wall_transactions += 1
                price = SHOP_PRICES[view.prompt]
                # The purchase is judged against the balance certified on the frame read just before the press, not the
                # decision read, which can be seconds older (#289 take 16: decided at 500, pressed at 510, settled at 310).
                debit_state = {}
                refilling = view.prompt == AMMO_REFILL

                def purchase_frame():
                    if refilling:
                        # The last combat tick predates the walk. Sample between dispatches, never during Use.
                        debit_state["sample"] = sample_game(ctx, clock=time.monotonic)
                    return wall_scene.frame(player.frame)

                def purchase_prompt(frame):
                    if not refilling:
                        return ocr.wait_for("prompt", frame, timeout=WALL_OCR_WAIT_S, pump=pump_frames)
                    offer = certified_refill(frame, debit_state["sample"])
                    debit_state["offer"] = offer
                    if offer.clip == 0 and offer.reserve:
                        return None  # The shop would reload before buying.
                    if 0 <= time.monotonic() - offer.t <= FRESH_S:
                        return offer.prompt
                    return None

                def purchase_score(frame):
                    return debit_state["offer"].balance if refilling else certified_score(frame)

                def press(certified):
                    pre = purchase_score(certified)
                    before_press = pre if pre is not None else view.balance
                    since = time.monotonic()
                    shop.press_started(since, balance=before_press, refill=debit_state.get("offer"))
                    # One tap: Use is held TAP_HOLD_S and released (a Station prompt or an open panel ends
                    # it at once, #289 take 10), then the rendered debit settles on frames captured after the press
                    # (#289 take 16: the count takes about 2.2 s; the debit is judged by DebitSettle, not one read).
                    tap_started = time.monotonic()
                    player.hold_use(TAP_HOLD_S, lambda: False, vetoed=lambda: veto_on(player.frame()))
                    tapped_s = round(time.monotonic() - tap_started, 3)
                    # The window runs from the PRESS (DEBIT_SETTLE_MAX_S); each poll certifies the score on its own fresh frame.
                    settle = await_debit(wall_scene, player.frame, until=since + DEBIT_SETTLE_MAX_S, before=before_press,
                                         price=price, since=since, read_score=certified_score, pause=lambda: time.sleep(.05))
                    debit_state.update(settle=settle, before=before_press)
                    confirmed = settle.confirmed
                    entry["held_s"] = tapped_s
                    entry["debit_confirmed"] = confirmed
                    entry["pre_press_balance"] = {"balance": before_press,
                                                  "source": "certified_frame" if pre is not None else "decision"}
                    entry["debit"] = settle.summary()
                    if refilling:
                        entry["ammo_verdict"] = ammo_verdict(settle, view.prompt, before_press)
                    entry["debit_reads"] = list(wall_scene.reads)
                    if confirmed:
                        screenshot(wall_scene.confirmed, f"wall-bought-{wall_transactions}.png")
                        # Corroboration only (#289 take 16): the equipped-weapon name band after the settle, never a gate.
                        band = ocr.wait_for("name", player.frame(), timeout=WALL_OCR_WAIT_S, pump=pump_frames)
                        entry["weapon_band"] = band
                        entry["weapon_corroboration"] = weapon_corroboration(view.prompt, band)
                        # Private corroboration (#253): the engine's own weapon list after the debit.
                        # Recorded as purchase evidence only; the bot never reads it to decide.
                        entry["engine_weapons_private"] = ctx.probe("weapons").get("weapons")
                    # Evidence of the rendered result after every press, confirmed or not.
                    screenshot(player.frame(), f"wall-after-press-{wall_transactions}.png")
                    return confirmed

                def back_up():
                    for _ in range(BACK_PIECES):
                        wall_scene.frame(player.frame)  # each back-up piece follows a fresh, recorded frame
                        player.act(GameplayAction("back", BACK_PIECE_S))
                    approach["backups"] = approach.get("backups", 0) + 1

                wall_scene = WallHoldScene(reader, scene, phase="wall_buy", timeline=timeline)

                def veto_on(frame):
                    """The reason Use is forbidden now: a Station prompt or an open panel (#289 take 10).

                    The hold polls every tick, so this reads only the worker's latest fresh results and never waits.
                    A wall-buy prompt is never a panel (panel.panel_from_results), so a bright wall cannot veto a
                    real Kar98k prompt (#289 take 13).
                    """
                    wall_scene.observe(frame)
                    prompt = ocr.value("prompt")
                    station = prompt if prompt is not None and prompt.startswith("station:") else None
                    return panel.use_veto(panel_open=panel.panel_from_results(ocr.value("panel"), prompt),
                                          station_prompt=station)

                def close_open_panel():
                    """Release every key and close an open panel with bounded Escape presses (#289 take 10).

                    Each Escape follows a fresh frame and the phase gate. A closure is logged as ``panel_closed``.
                    An unreadable frame is never read as closed, so a guard that cannot read the panel does nothing.
                    """
                    guard = panel.PanelGuard()
                    verdict, paused = "clear", False
                    for _ in range(panel.MAX_ESCAPES + 1 + panel.CONFIRM_FRAMES):
                        frame = player.frame()
                        verdict = guard.observe(ocr.wait_for("panel", frame, pump=pump_frames), at=time.monotonic())
                        if verdict == "confirming":
                            continue  # a second fresh frame must agree before any Escape (#289 take 13)
                        if verdict != "escape":
                            break
                        # Escape with no panel open would open the game menu: the frame detector alone is not
                        # enough (take 11 pressed Escape on a false positive), so require the native open too.
                        ctx.tail.poll()
                        if not ctx.tail.events_since(panel_offset, family="BZ_EVENT", event_type="STATION_OPEN"):
                            shop_log.append({"at": time.monotonic(), "event": "panel_escape_vetoed",
                                             "reason": "no_native_station_open"})
                            verdict = "no_native_open"
                            break
                        player.set_phase("paused")  # releases every key and resets the combat owner
                        paused = True
                        # A phase change clears the port's fresh frame; take one before any input (take 11).
                        player.frame()
                        player.act(GameplayAction("menu_back", .08))  # Escape, the one bounded close
                        time.sleep(panel.FRAME_LAG_S)
                    shop_log.extend(guard.evidence)
                    if paused and verdict == "clear":
                        player.set_phase("navigation")
                    elif paused:
                        shop_log.append({"at": time.monotonic(), "event": "panel_not_closed", "verdict": verdict})
                    return verdict

                ctx.tail.poll()
                panel_offset = ctx.tail.cursor()
                # Certification reads the prompt on each certified frame itself (exact frame, bounded wait); the
                # hold and the debit poll run at the fast score cadence (#289 item 4).
                ocr.set_phase("wall_buy")
                ocr.set_fast_score(True)
                try:
                    outcome = buy_wall(view.prompt, next_frame=purchase_frame, log=ctx.input.log,
                                       read_prompt=purchase_prompt, press=press, back_up=back_up, veto=veto_on,
                                       max_frames=1 if refilling else POST_STOP_MAX_FRAMES,
                                       debit_absent=lambda frame: repress_allowed(debit_state.get("settle"),
                                                                                  purchase_score(frame),
                                                                                  debit_state.get("before")))
                finally:
                    ocr.set_fast_score(False)
                    ocr.set_phase("shop")
                entry["outcome"] = outcome.outcome
                entry["certification"] = outcome.trace
                result = shop.wall_result(view, outcome, debit_state.get("settle"))
                if result is not None:
                    entry.update(abandoned=True, reason=result.reason)
                # The panel check runs after every wall transaction, whatever it resolved as.
                entry["panel_after"] = close_open_panel()
            else:
                player.act(decision.gameplay_action())
            entry["input"] = ctx.input.log[first_edge:]
        # Every path returns its decision: the handoff reads a None as "no decision", never as a use (#289 take 15).
        return decision

    repair_port = RepairPort(player, ctx.input)

    def repair_observe():
        """One fresh observation between dispatches: a frame, its scene reading and an engine sample (#289).

        Called only between dispatches: the engine probe may press a key, so it never runs while a walk key or
        the held Use is down.
        """
        frame = player.frame()
        recognized = record_scene(frame, "repair")
        return repair_trip.observe_frame(frame, reader.latest(), sample_game(ctx, clock=time.monotonic),
                                         recognized=recognized)

    def repair_arrival():
        """Read the stopped player's exact frame, then recheck threats before Use."""
        frame = player.frame()
        recognized = record_scene(frame, "repair")
        points = ocr.wait_for("repair_balance", frame, timeout=FRESH_S, pump=pump_frames)
        return repair_trip.observe_board(frame, points, sample_game(ctx, clock=time.monotonic),
                                         recognized=recognized)

    def repair_read():
        """A balance-only observation for the held Use's confirmation. No engine probe while Use is held."""
        frame = player.frame()
        return repair_trip.observe_frame(frame, reader.latest(), None, recognized=False)

    def repair_capture(observation):
        """Retain the window and prompt that the bot actually saw (#289)."""
        index = len(repair_frames) + 1
        window = repair_loop.window["targetname"]
        name = f"repair-capture-{index:02d}-round{survival_pilot.round_number}-{window}.png"
        snapshots.append((observation.frame, name))
        repair_frames.append({"file": name, "t": round(observation.t, 3), "round": survival_pilot.round_number,
                              "window": window, "prompt": observation.prompt})

    def navigate_to(name, *, reason):
        """One engine-guided navigation to a fixed Nacht target between dispatches (#289, playerbot_navigate).

        Survival only. Each piece is one bounded walk or look after a fresh observation, and a zombie inside the threat
        radius aborts it so combat resumes. Nothing here presses Use: buys and repairs stay behind the rendered prompt.
        Every navigation is recorded in the survival evidence with its start pose, path, arrival and abort reason.
        """
        # A phase change clears the port's fresh frame, and a recovery or menu phase refuses walks: navigation owns its own.
        player.set_phase("navigation")
        navigator = navigate.Navigator(navigate.target(name), started=time.monotonic())
        evidence = navigate.drive(navigator, repair_port, observe=repair_observe, clock=time.monotonic,
                                  sleep=time.sleep)
        survival_pilot.navigation_trips.append({"reason": reason,
                                                "navigation_source": survival_mode.NAVIGATION_SOURCE, **evidence})
        return evidence

    def approach_wall(wall_name, reason):
        """Survival: navigate to a wall, then the OCR-certified wall handoff (#289). Standard: the pixel approach alone.

        The hand-off happens only after an arrival. A navigation that a zombie or a blocked path ended skips it, so
        nothing walks toward a wall with a zombie inside the threat radius; the loop retries the spawn buy.
        The standard path is the aided diagnostic, which keeps the outline approach (survival retired it).
        """
        if survival_pilot is None:
            spawn_approach()
            return True
        if navigate_to(wall_name, reason=reason)["outcome"] != "arrived":
            approach["ended_at"] = time.monotonic()
            approach["end_reason"] = "navigation_not_arrived"
            return False
        wall_handoff(wall_name, reason)
        return True

    def spawn_approach():
        """Bounded frame-driven walk from spawn to the spawn-room wall (#253). Standard (aided diagnostic) only.

        The planner (waw_harness.playerbot_approach) picks every step from the newest
        rendered frame and the wall transaction state: a recognized outline is centred by
        turns and approached with short forward pieces, and with no outline in view it
        sweeps. It returns control to the combat/route sequence once the wall purchase
        resolves, when the outline gives up, or at its bound. Each step is decided from the
        rendered frame only: no engine coordinate, no probe and no camera aim.
        """
        player.set_phase("navigation")
        plan = SpawnApproach(time.monotonic())
        threat_check_at = 0.0
        threat_ended = False
        approach_presses = wall_transactions  # only presses made inside this approach count (#289 take 13)
        while True:
            if not ctx.session.alive() or not ctx.input.is_focused(ctx.window):
                break
            if survival_pilot is not None and time.monotonic() >= threat_check_at:
                # A zombie inside the threat radius ends the approach, so combat owns the body (#289). Every piece
                # below is one bounded action, so no key is held here and the engine probe is safe to read.
                threat_check_at = time.monotonic() + APPROACH_THREAT_CHECK_S
                distance, _ = survival_mode.nearest_aim(sample_game(ctx, clock=time.monotonic))
                if distance is not None and distance <= navigate.THREAT_UNITS:
                    threat_ended = True
                    break
            visible = player.frame()
            record_scene(visible, "approach")
            shop_step(visible)
            reading = reading_for(visible)
            wall = reading.wall if reading is not None else None
            outline = bool(wall is not None and wall.recognized)
            # A forward piece is decided only from a settled reading (#289 pass 4): no movement on an unread scene.
            action = plan.step(time.monotonic(), outline=outline,
                               transaction=spawn_transaction(shop, wall_transactions, approach_presses),
                               center=wall.center if outline else None,
                               reading_t=reading.t_mono if reading is not None else None)
            if action == END:
                break
            if action in (SHOP_WAIT, READING_WAIT):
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
        approach["end_reason"] = "zombie_closed" if threat_ended else plan.end_reason
        approach["purchased"] = any(entry.get("reason") == "wall_hud_confirmed"
                                    for entry in (shop.journal if shop is not None else []))
        player.set_phase("navigation")

    def wall_handoff(wall_name, reason):
        """Survival arrival at a wall: the OCR-certified buy, with no pixel outline approach (#289 contract 2026-12-10).

        The planner and its journal live in waw_harness.playerbot_handoff. Each pass reads the rendered prompt on one
        post-stop frame through the OCR worker; shop_step journals that read and its decision, and buys only through the
        certified tap and debit poll (#375). With no wall prompt read, one bounded piece (a look or a short step) moves
        the bot, and the next pass re-reads. A zombie inside the threat radius is fought in place and the buy resumes on the
        same spot (#289 take 17). A lost session, the spawn-buy effort cap or the bound ends it.
        """
        player.set_phase("navigation")
        plan = handoff_mod.WallHandoff(time.monotonic())
        refill_trip = (reason == "resupply" and wall_name == "kar98k_wall" and shop is not None
                       and "kar98k:gun" in shop.purchased)
        threat_next = 0.0
        wall_sample = refill = None

        def threat():
            nonlocal threat_next, wall_sample
            if time.monotonic() < threat_next:
                return False
            threat_next = time.monotonic() + APPROACH_THREAT_CHECK_S
            wall_sample = sample_game(ctx, clock=time.monotonic)
            distance, _ = survival_mode.nearest_aim(wall_sample)
            return distance is not None and distance <= navigate.THREAT_UNITS

        def read_certified(frame):
            nonlocal refill
            if refill_trip:
                refill = certified_refill(frame, wall_sample)
                return refill.prompt
            return ocr.wait_for("prompt", frame, timeout=WALL_OCR_WAIT_S, pump=pump_frames)

        def shop_on(frame, label):
            record_scene(frame, "handoff")
            return shop_step(frame, certified_prompt=label, refill=refill)

        def sweep(piece):
            if piece == "forward":
                player.act(GameplayAction("forward", FORWARD_PIECE_S))
            else:
                player.maneuver_tick(piece)

        def fight():
            """One combat tick in place (#289 take 17): the combat controller owns the body while a zombie is near."""
            player.frame()
            player.combat_tick()
            time.sleep(.01)

        outcome = handoff_mod.run_handoff(
            plan, next_frame=player.frame, log=ctx.input.log, read_prompt=read_certified, shop_step=shop_on,
            sweep=sweep, clock=time.monotonic,
            active=lambda: ctx.session.alive() and ctx.input.is_focused(ctx.window),
            threat=threat, pending=lambda: shop is not None and shop.pending is not None,
            refresh=player.frame, fight=fight, effort=spawn_effort)
        spawn_effort.charge(plan.effort_s(time.monotonic()))
        approach["ended_at"] = time.monotonic()
        approach["end_reason"] = outcome
        approach["purchased"] = any(entry.get("reason") == "wall_hud_confirmed"
                                    for entry in (shop.journal if shop is not None else []))
        approach["handoff"] = {"wall": wall_name, "reason": reason, **plan.summary()}
        player.set_phase("navigation")

    def search():
        """One recovery attempt for a post-shot loss (#252, #319). Returns True only on a strict return.

        The side-aware sweep runs first. If the facade is still unseen, one bounded retrace joins this same
        attempt. A strict recognition ends the attempt and is recorded as the recovery frame.
        """
        nonlocal recovered, recovery_attempts, last_walk
        player.set_phase("recovery")
        recovery_attempts += 1
        search_start = time.monotonic()
        attempt = {"loss_at": seq.loss.at if seq.loss is not None else None,
                   "search_started": search_start, "reacquired_at": None}
        recoveries.append(attempt)
        seq.note_move(search_start, "search")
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
        while time.monotonic() < search_start + sequence_mod.SEARCH_SWEEP_S:
            visible = player.frame()
            if record_scene(visible, "recovery"):
                attempt["reacquired_at"] = recovered = visible.t_mono
                screenshot(visible, f"recovery-{recovery_attempts}.png")
                last_walk = None
                player.set_phase("navigation")
                return True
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
                direction = station.recovery_turn((x0+x1)/2 / width)  # into the strict region, not the middle (#319 take 3)
            elif not wide.get("facade_bounds"):
                direction = station.sweep_maneuver(facade_memory, now - search_start)
            player.maneuver_tick(direction)
        if seq.loss is not None and seq.loss.eligible:
            # The sweep did not reacquire: one bounded retrace inside this same attempt (#319 step 2).
            result = retrace_to_facade(phase="recovery")
            attempt["retrace_outcome"] = result["outcome"]
            if result["outcome"] == "reacquired":
                attempt["reacquired_at"] = recovered = scene[-1]["at"]
                return True
        player.set_phase("navigation")
        return False

    def close_station_panel(open_offset):
        """Close the open perks panel the normal way, Escape, and confirm it from the native STATION_CLOSE line.

        Escape is pressed only after a native STATION_OPEN is in the log: with no panel open it would open the game
        menu. Returns whether the close was confirmed. An unconfirmed close leaves combat held in the station phase.
        """
        if not ctx.tail.events_since(open_offset, family="BZ_EVENT", event_type="STATION_OPEN"):
            station_closes.append({"closed": False, "reason": "no_native_open"})
            return False
        player.set_phase("menu")
        # The port needs a fresh focused frame before any input; a phase change clears it.
        player.frame()
        ctx.tail.poll()
        close_offset = ctx.tail.cursor()
        escaped_at = time.monotonic()
        player.act(GameplayAction("menu_back", .08))
        closed = False
        while time.monotonic() - escaped_at < 3.0:
            ctx.tail.poll()
            if ctx.tail.events_since(close_offset, family="BZ_EVENT", event_type="STATION_CLOSE"):
                closed = True
                break
            time.sleep(.05)
        station_closes.append({"closed": closed, "escape_at": escaped_at,
                               "reason": "native_close" if closed else "no_native_close"})
        player.set_phase("navigation" if closed else "station")
        return closed

    def station_interaction():
        """Walk up to the visible facade, then demonstrate a blocked combat tick (#252 take 4 stall).

        Each rendered reading yields one decision from waw_harness.playerbot_station: turn to centre the
        static facade, walk one forward piece while centred and short of the gate, or press Use at the
        gate. A single cue dropout holds the view; a long loss turns back toward the side the facade was
        last seen. No station coordinate, engine pose or pixel aim is used.
        """
        nonlocal interaction
        player.set_phase("recovery")
        phase_now = "recovery"
        last_use_offset = None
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
                    # Never resume combat until that UI transition is resolved, by the native log, not the cue alone.
                    interaction = {"at": visible.t_mono, "phase": "station", "attempted": True,
                                   "use_attempts": attempted_uses}
                    player.set_phase("station")
                    phase_now = "station"
                    visible = player.frame()
                    screenshot(visible, "station-after.png")
                    player.combat_tick()
                    if last_use_offset is not None and ctx.tail.events_since(
                            last_use_offset, family="BZ_EVENT", event_type="STATION_OPEN"):
                        close_station_panel(last_use_offset)
                        phase_now = "navigation" if station_closes[-1]["closed"] else "station"
                        return True
                    player.set_phase("navigation")
                    phase_now = "navigation"
                    return False
                if station.turn_needs_frame(phase_now):
                    # A phase change clears the fresh frame the port needs, so take a new one after it. An unchanged
                    # phase keeps this reading's own frame: a second wait here stretched the first look packet of
                    # every turn past the 150 ms cadence (#319 take 2 active-look gaps).
                    player.set_phase("recovery")
                    phase_now = "recovery"
                    player.frame()
                player.maneuver_tick(decision[1])
                continue
            if decision[0] == "forward":
                player.set_phase("station")
                phase_now = "station"
                player.frame()
                player.act(GameplayAction("forward", decision[1]))
                continue
            # decision == ("use", None): the facade is centred and within the gate.
            player.set_phase("station")
            phase_now = "station"
            visible = player.frame()
            if attempted_uses >= 4:
                break
            screenshot(visible, f"station-before-{attempted_uses+1}.png")
            ctx.tail.poll()
            before_offset = ctx.tail.cursor()
            last_use_offset = before_offset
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
            # The native STATION_OPEN line decides as well as the frame cue: an unseen panel is still a panel.
            native = bool(ctx.tail.events_since(before_offset, family="BZ_EVENT", event_type="STATION_OPEN"))
            interaction = {"at": visible.t_mono, "phase": "station", "attempted": True,
                           "use_attempts": attempted_uses, "native_open": native}
            if native:
                # Blocked combat ticks were recorded around the Use above. Close the panel the normal way, then resume.
                close_station_panel(before_offset)
                phase_now = "navigation" if station_closes[-1]["closed"] else "station"
                return True
            player.set_phase("recovery")
            phase_now = "recovery"
        player.set_phase("navigation")
        phase_now = "navigation"
        return False

    def retrace_to_facade(phase="retrace"):
        """Replay the inverse of the route's own input since the facade was last recognized (#252 take 2).

        Walk holds are reversed and look packets counter-turned in the same interleaved order. Yaw and
        history come only from the bot's dispatched input through the signed calibration; no engine pose,
        zombie position or pixel steers it, and frames only confirm the facade. Combat interrupts between
        steps and the replay resumes from where it stopped. Time and walking are capped, the view is then
        trimmed to the recognized yaw. The caller decides what follows: a recovery attempt searches, a pre-shot retrace does not.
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
            if seq is not None:
                seq.note_move(run.started, "retrace")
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
                        if record_scene(visible, phase):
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
                if record_scene(visible, phase):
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
                    if record_scene(visible, phase):
                        outcome = "reacquired"
                        break
                    player.maneuver_tick(name)
                if outcome == "replayed" and record_scene(player.frame(), phase):
                    outcome = "reacquired"
            run.finish(outcome)
            result = {**run.evidence(), "outcome": outcome, "phase": phase, "history_entries": len(history),
                      "yaw_residual_deg": round(retrace_mod.yaw_deg(ctx.input.log, yaw_scale=scale) - target, 2)}
        ctx.evidence.meta["retrace"] = result
        (directory / "retrace.json").write_text(json.dumps(result, indent=2, allow_nan=False))
        return result

    def run_sequence_action(action):
        """Run one action the sequence asked for and report how it ended to the sequence.

        The controller starts a retrace or recovery only when it can finish before the loop's end, so the same
        call serves the loop and the sequence exit. A Station that opened is closed again and the loop goes on
        (#319 take 2): the sequence records one opened entry and starts nothing further for the Station.
        """
        if action.kind == "station":
            opened = station_interaction()
            seq.finish(time.monotonic(), "opened" if opened else "not_opened")
        elif action.kind == "retrace":
            outcome = retrace_to_facade(phase="retrace")["outcome"]
            seq.finish(time.monotonic(), outcome)
        elif action.kind == "recover":
            outcome = "reacquired" if search() else "timeout"
            seq.finish(time.monotonic(), outcome)

    try:
        try:
            player.set_phase("navigation")
            first = player.frame()
            start = time.monotonic()
            # One bounded wait for the first frame's own reading, before any look packet.
            reader.read_through(first)
            initial = record_scene(first, "engagement")
            ctx.require("initial_static_landmark", initial)
            if survival_pilot is not None and shop is None:
                # The spawn HUD baseline is certified from this first frame before the engine-guided walk (#289 take 14:
                # a 5 s window from the start closed during navigation). Nothing is spent yet, so it is the true baseline.
                balance = ocr.wait_for("score", first, timeout=SPAWN_BALANCE_WAIT_S, pump=pump_frames)
                if balance is not None:
                    open_shop(balance, first.t_mono)
            approach_wall("kar98k_wall", "spawn_kar98k")
            facade_at_approach_end = bool(scene and scene[-1]["recognized"])
            if not facade_at_approach_end:
                if survival_pilot is not None:
                    # Survival returns to the fighting spot by navigation, not by replaying the approach (#289). Once the
                    # spawn-buy effort is spent the bot fights from where it stands (#289 take 17).
                    if approach.get("end_reason") != "effort_exhausted":
                        navigate_to("fighting_spot", reason="spawn_return")
                else:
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
            # One phase decision per fresh rendered reading (#319). The sequence owns the order: engagement after
            # the debit and a strict sighting, walk pieces only after a dispatched fire, a loss and its recovery,
            # and the Station last. Ordinary combat ticks run whenever the sequence does not take over.
            seq = sequence_mod.Sequence(started=start, departure_at=departure_at, end_at=start + run_s)
            if approach["purchased"]:
                seq.mark_debited(approach["ended_at"])
            # The controller starts from the reading the approach ended on, so a dropout is timed from there.
            seq.on_reading(scene[-1]["at"], recognized=scene[-1]["recognized"])
            last_scene_at = first.t_mono
            fire_rows_seen = 0
            while (time.monotonic() < start + run_s and not spawn_only
                   and not (survival_pilot is not None and survival_pilot.finished())):
                if not ctx.session.alive() or not ctx.input.is_focused(ctx.window):
                    break
                visible = player.frame()
                now = time.monotonic()
                if survival_pilot is not None:
                    # Round and game-over evidence from the BZ log, every pass (the loop may not run a combat tick).
                    survival_pilot.observe_log(ctx.tail.text, now)
                # Only the bot's own dispatched fire rows. Host shot brackets stay in post-run grading.
                for row in combat.track[fire_rows_seen:]:
                    if row.get("decision", {}).get("action") == "fire" and row.get("dispatched"):
                        seq.note_fire(row["decision_at"])
                fire_rows_seen = len(combat.track)
                if now - last_scene_at >= .20:
                    record_scene(visible, "engagement")
                    shop_step(visible)
                    last_scene_at = visible.t_mono
                action = seq.next_action(time.monotonic())
                if survival_pilot is not None and now >= repair_next:
                    # Between-wave repair entry point, fed from the newest rendered reading (#289).
                    # The board state has no calibrated reader yet, so this fails closed as board_not_open.
                    repair_next = now + REPAIR_POLL_S
                    current = reader.latest()
                    if current is not None and len(repair_log) < 400:
                        plan = survival_pilot.repair_plan(
                            t=current.t_mono, window="unobserved", prompt=current.labels.get("shop_prompt"),
                            balance=current.labels.get("visible_score"), board=None, now=now)
                        repair_log.append({"at": current.t_mono, "action": plan.action, "reason": plan.reason})
                owned_gun = any(e.get("reason") == "wall_hud_confirmed" and (e.get("before") or {}).get("prompt") == "kar98k:gun"
                                for e in (shop.journal if shop is not None else []))
                # A press counts only if it may have debited: held_s is recorded after every press, debit or not (take 5).
                pressed_wall = wall_press_may_have_debited(shop.journal if shop is not None else [])
                if (survival_pilot is not None and shop is not None and not owned_gun and not pressed_wall
                        and shop.spawn_balance >= SHOP_PRICES["kar98k:gun"] and spawn_gun["tries"] < SPAWN_GUN_TRIES
                        and now - spawn_gun["last"] >= SPAWN_GUN_RETRY_S and not spawn_only
                        and spawn_effort.remaining() > 0):
                    # The spawn Kar98k was never bought (take 1): re-approach the spawn wall, bounded, while no
                    # wall press has happened (a press may have debited, so it never retries). Fresh-offer and
                    # single-debit rules still apply inside shop_step.
                    spawn_gun["tries"] += 1
                    spawn_gun["last"] = now
                    approach_wall("kar98k_wall", "spawn_kar98k_retry")
                    if survival_pilot is not None and approach.get("end_reason") != "effort_exhausted":
                        navigate_to("fighting_spot", reason="spawn_kar98k_retry_return")
                    continue
                if survival_pilot is not None and resupply["pending"] is not None and not spawn_only:
                    # Walk back to the spawn wall and let the shop loop see the refill prompt on a fresh frame.
                    request, resupply["pending"] = resupply["pending"], None
                    resupply["trips"] += 1
                    trip = {**request, "started": time.monotonic()}
                    confirmed_before = sum(1 for e in (shop.journal if shop is not None else [])
                                           if e.get("reason") == "wall_hud_confirmed")
                    wall = "m1carbine_wall" if request.get("target") == "carbine" else "kar98k_wall"
                    trip["wall_arrived"] = approach_wall(wall, "resupply")
                    if survival_pilot is not None:
                        trip["return"] = navigate_to("fighting_spot", reason="resupply_return")["outcome"]
                    elif not (scene and scene[-1]["recognized"]):
                        # Back to where the facade was last seen, as after the spawn purchase, so the trip returns (#289).
                        trip["return"] = retrace_to_facade(phase="resupply_retrace")["outcome"]
                    confirmed_after = sum(1 for e in (shop.journal if shop is not None else [])
                                          if e.get("reason") == "wall_hud_confirmed")
                    trip.update(ended=time.monotonic(), ended_reason=approach.get("end_reason"),
                                purchases_confirmed_on_trip=confirmed_after - confirmed_before)
                    resupply["log"].append(trip)
                    continue
                if repair_loop is not None and not spawn_only:
                    # Between-waves board repair (#289): one trip at a time, never beside a pending resupply or a dry gun.
                    repair_record = repair_loop.step(time.monotonic(), owner=repair_port, observe=repair_observe,
                                                     read_frame=repair_read, clock=time.monotonic, sleep=time.sleep,
                                                     capture=repair_capture, arrival=repair_arrival,
                                                     resupply_busy=resupply["pending"] is not None,
                                                     gun_dry=gun_state["dry"])
                    if repair_record is not None:
                        combat.reset()
                        continue
                kind = action.kind
                if kind == "station" and not station_allowed:
                    # Survival never enters the Station terminus (#225): the combat tick runs instead.
                    kind = "combat"
                if kind in ("station", "retrace", "recover"):
                    # The engagement continues after a Station: it is closed again, and combat runs to the window end.
                    run_sequence_action(action)
                elif kind == "walk":
                    if action.trigger == "scheduled":
                        seq.note_move(time.monotonic(), action.name)
                    player.maneuver_tick(action.name)
                    last_walk = action.name
                    time.sleep(.005)
                else:
                    player.combat_tick()
                    time.sleep(.005)
            if not spawn_only and interaction is None and scene:
                # Sequence exit runs through the same gates as the loop (#319). After the loop's end the controller
                # starts no retrace or recovery, so only the Station's own gate can open here.
                exit_action = seq.next_action(time.monotonic())
                if station_allowed or exit_action.kind != "station":
                    run_sequence_action(exit_action)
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
            shop_evidence = evidence_writer.shop_evidence(
                enabled=shop is not None, spawn_balance=shop.spawn_balance if shop is not None else None,
                name_labels=sorted({item.label for item in weapon_exemplars}),
                prompt_labels=sorted({item.label for item in prompt_exemplars}),
                wall_cues=shop_wall_cues, ticks=shop_log, dispatched_use=shop_dispatches, journal=journal,
                spawn_approach=approach, purchase_corroboration=purchase_corroboration,
                ocr_informational=ocr.informational())
            all_losses = (seq.losses + ([seq.loss] if seq.loss is not None else [])) if seq is not None else []
            report.update(guidance=guidance, scene=scene, scene_timeline=scene_timeline, reacquired_at=recovered,
                          loss_at=(all_losses[-1].at if all_losses else None),
                          sequence=(seq.log if seq is not None else []),
                          sequence_losses=[vars(item) for item in all_losses],
                          interaction=interaction, station_opens=station_opens, arbitration=arbitration,
                          station_closes=station_closes,
                          match_continuity=continuity,
                          eye_horizontal_excursion=excursion, recovery_attempts=recovery_attempts,
                          recovery_evidence=recoveries, diagnostic_only=True, error=error,
                          invulnerability_aid=aid, eligibility=audit.report()["eligibility"])
            motion = (measure_motion(ctx.input.log, envelope.scales, start=start, end=end, expect_look=False)
                      if start is not None and end > start else {"passed": False})
            certification = certify_active_look(combat.track, audit.records)
            motion.update(envelope_passed=motion["passed"],
                          frame_gaps=video.report()["delivery_gaps"],
                          scene_label_gaps=[(a["at"], b["at"]) for a,b in zip(scene_timeline, scene_timeline[1:])
                                            if b["at"] - a["at"] >= .5],
                          clip=str(clip), exceptions=envelope.events, capture=video.report(),
                          maneuver_dwell=measure_maneuver_dwell(audit.records))
            motion.update(certification)
            motion["passed"] = bool(motion["envelope_passed"] and certification["passed"]
                                    and not motion["frame_gaps"] and not motion["scene_label_gaps"]
                                    and not motion["capture"]["capture_pts_gaps"])
            evidence_writer.write_evidence_files(directory, {
                "shop.json": shop_evidence,
                "combat-private.json": {"samples": combat.track, "events": events, "report": report},
                "combat-metrics.json": report,
                "motion.json": motion,
                **({"survival.json": evidence_writer.survival_evidence(
                    pilot=survival_pilot, resupply_log=resupply["log"], resupply_pending=resupply["pending"],
                    repair_log=repair_log, repair_frames=repair_frames, track=combat.track,
                    scene_status=scene_status, spawn_gun_tries=spawn_gun["tries"], run_s=run_s)}
                   if survival_pilot is not None else {}),
                "input_log.json": ctx.input.log,
                "input_attempt_log.json": ctx.input.attempt_log,
                "audit.json": audit.report(),
            })
            ctx.input.motion = None
    finally:
        reader.close()
        ocr.close()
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
    for name, passed, detail in evidence_writer.report_checks(report, continuity=continuity, motion=motion,
                                                              recoveries=recoveries):
        ctx.check(name, passed, detail)
    if survival_mode.station_checks_applicable(game_mode):
        ctx.check("live_interaction_arbitration", bool(interaction and any(window["passed"] for window in arbitration)))
    ctx.check("video_complete", video.process.returncode == 0 and not video.errors and clip.is_file() and clip.stat().st_size > 0)
    ctx.check("spawn_kar98k_bought_hud_debit", spawn_kar98k_confirmed(shop_evidence),
              str(shop_evidence["purchases"]))
