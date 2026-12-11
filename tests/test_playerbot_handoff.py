"""Arrival-to-purchase handoff at a survival wall (#289 operator contract, 2026-12-10).

Take 14 (``289-day-d8/take14``): navigation arrived at ``kar98k_wall`` (17.2 units, reach 28), then the pixel
outline approach ran with no shop: ``shop.json`` shows ``spawn_balance: null``, an empty journal and
``end_reason: outline_gave_up``. The spawn balance was read only in the first 5 s, and navigation alone took 6.4 s.

The handoff reads the rendered prompt on each post-stop frame, buys only through the certified tap and debit poll
(#375), sweeps a bounded amount when no wall prompt is read, and journals every read. The replay test runs real
tesseract on golden corpus crops (tests/fixtures/playerbot_ocr) through the real ShopPolicy and buy_wall.
"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import playerbot_handoff as handoff  # noqa: E402
from waw_harness import playerbot_ocr as ocr  # noqa: E402
from waw_harness.playerbot import FRESH_FRAME_S, IntegrityError  # noqa: E402
from waw_harness.capture import read_png  # noqa: E402
from waw_harness.playerbot_shop import ShopDecision, ShopPolicy, ShopView  # noqa: E402
from waw_harness.playerbot_wallbuy import DebitSettle, buy_wall  # noqa: E402

CORPUS = ROOT / "tests" / "fixtures" / "playerbot_ocr" / "frames"


class FakeClock:
    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now


def frames_from(start, step=0.05):
    """An endless stream of frames, one per ``step`` seconds, each carrying a picture and HUD balance."""
    t = start
    while True:
        yield SimpleNamespace(t_mono=t, picture=None, balance=500, label=None)
        t += step


class OpenSpawnPolicyTests(unittest.TestCase):
    def test_first_pre_spend_balance_opens_the_shop_at_any_time(self):
        # Take 14 read no balance inside its 5 s window; the baseline is pre-spend, not pre-navigation.
        shop = handoff.open_spawn_policy(500, purchases=0)
        self.assertIsInstance(shop, ShopPolicy)
        self.assertEqual(shop.spawn_balance, 500)

    def test_no_baseline_without_a_readable_balance_or_after_a_spend(self):
        self.assertIsNone(handoff.open_spawn_policy(None, purchases=0))
        self.assertIsNone(handoff.open_spawn_policy(500, purchases=1))


class DecisionLabelsTests(unittest.TestCase):
    """The shop validates only its own vocabulary. A live OCR snapshot carries score_t and station_prompt, and
    the take-14 shop would have raised on them the moment it existed (ShopView.from_labels rejects unknown keys)."""

    def test_snapshot_keys_the_shop_does_not_take_are_dropped(self):
        from waw_harness.playerbot_shop import ShopView
        snapshot = {"shop_prompt": "kar98k:gun", "visible_score": 500, "score_t": 12.3,
                    "station_prompt": "station:perk", "equipped": "colt"}
        view = ShopView.from_labels(1.0, handoff.decision_labels(snapshot), room="spawn")
        self.assertEqual((view.prompt, view.balance, view.weapon), ("kar98k:gun", 500, "colt"))

    def test_a_station_prompt_is_unknown_to_the_shop_not_an_error(self):
        from waw_harness.playerbot_shop import ShopView
        view = ShopView.from_labels(1.0, handoff.decision_labels({"shop_prompt": "station:perk",
                                                                  "visible_score": 500}), room=None)
        self.assertIsNone(view.prompt)

    def test_a_certified_prompt_replaces_the_snapshot_prompt(self):
        self.assertEqual(handoff.decision_labels({"shop_prompt": "none"}, certified="kar98k:gun")["shop_prompt"],
                         "kar98k:gun")
        self.assertIsNone(handoff.decision_labels({"shop_prompt": "kar98k:gun"}, certified=None)["shop_prompt"])


class WallHandoffPlannerTests(unittest.TestCase):
    def run_with(self, labels, *, decisions=None, bound_s=handoff.HANDOFF_S, threat=False, active=True):
        """Drive run_handoff over scripted certified reads; ``decisions`` maps a label to a ShopDecision."""
        clock = FakeClock(0.0)
        feed = frames_from(0.0)
        seen, sweeps = [], []
        script = list(labels)
        pending = {"left": 0}

        def read_prompt(frame):
            return script.pop(0) if script else None

        def shop_step(frame, label):
            seen.append(label)
            if decisions is not None and label in decisions:
                return decisions[label]
            return ShopDecision("skip", "unknown_or_absent_prompt")

        def sweep(piece):
            sweeps.append(piece)
            clock.now += 0.4

        plan = handoff.WallHandoff(0.0, bound_s=bound_s)
        end = handoff.run_handoff(plan, next_frame=lambda: next(feed), log=[], read_prompt=read_prompt,
                                  shop_step=shop_step, sweep=sweep, clock=lambda: clock.now,
                                  active=lambda: active, threat=lambda: threat,
                                  pending=lambda: pending["left"] > 0)
        return plan, end, seen, sweeps

    def test_unread_and_empty_reads_reread_in_the_arrival_burst_then_the_wall_prompt_buys_once(self):
        # #289 take 17: an unread prompt is a read that has not finished. The burst re-reads on fresh frames, so the
        # wall prompt is read inside it and no sweep moves the bot off the wall first.
        buy = ShopDecision("use", "wall", 2500, "kar98k:gun")
        plan, end, seen, sweeps = self.run_with([None, "none", "none", "kar98k:gun"],
                                                decisions={"kar98k:gun": buy})
        self.assertEqual(seen, [None, "none", "none", "kar98k:gun"])  # every read reaches the shop
        self.assertEqual(sweeps, [])
        self.assertTrue(plan.attempted)
        self.assertEqual([r["kind"] for r in plan.reads], ["unread", "none", "none", "wall"])
        self.assertEqual(plan.reads[-1]["action"], "use")

    def test_no_wall_prompt_sweeps_inside_the_bound_and_then_ends(self):
        plan, end, seen, sweeps = self.run_with([None] * 200)
        self.assertEqual(end, "no_wall_prompt")
        self.assertGreaterEqual(len(sweeps), 5)
        self.assertEqual(sweeps[:4], ["reacquire", "forward", "reacquire_right", "forward"])
        self.assertEqual(len(plan.reads), len(seen))  # the journal holds every read
        self.assertTrue(all(r["kind"] == "unread" for r in plan.reads))
        self.assertLessEqual(plan.reads[-1]["at"], handoff.HANDOFF_S + 1)

    def test_a_refused_wall_prompt_ends_the_handoff_with_the_policy_reason(self):
        refused = ShopDecision("skip", "short_funds")
        plan, end, seen, sweeps = self.run_with(["kar98k:gun"], decisions={"kar98k:gun": refused})
        self.assertEqual(end, "short_funds")
        self.assertEqual(sweeps, [])
        self.assertEqual(plan.reads[0]["reason"], "short_funds")

    def test_a_stale_wall_read_is_swept_again_not_ended(self):
        stale = ShopDecision("wait", "stale_or_unknown_hud")
        plan, end, seen, sweeps = self.run_with(["kar98k:gun", "kar98k:gun"] + [None] * 200,
                                                decisions={"kar98k:gun": stale})
        self.assertEqual(end, "no_wall_prompt")
        self.assertGreaterEqual(len(sweeps), 2)

    def test_session_loss_and_threat_end_before_any_read(self):
        plan, end, seen, sweeps = self.run_with(["kar98k:gun"], active=False)
        self.assertEqual((end, seen), ("session_lost", []))
        plan, end, seen, sweeps = self.run_with(["kar98k:gun"], threat=True)
        self.assertEqual((end, seen), ("zombie_closed", []))

    def test_summary_carries_every_read_for_the_evidence(self):
        buy = ShopDecision("use", "wall", 2500, "kar98k:gun")
        plan, end, seen, sweeps = self.run_with([None, "kar98k:gun"], decisions={"kar98k:gun": buy})
        summary = plan.summary()
        self.assertEqual([r["prompt"] for r in summary["reads"]], [None, "kar98k:gun"])
        self.assertEqual(summary["reads"][1]["action"], "use")
        self.assertEqual(summary["end_reason"], end)

    def test_piece_cycle_mixes_look_and_step_pieces(self):
        plan = handoff.WallHandoff(0.0)
        pieces = [plan.piece() for _ in range(4)]
        self.assertEqual(set(pieces), {"reacquire", "reacquire_right", "forward"})
        self.assertIn("forward", pieces)


@unittest.skipUnless(ocr.tesseract_binary(), "tesseract is required for the OCR replay")
class TakeFourteenReplayTests(unittest.TestCase):
    """Arrival, certified OCR prompt reads from the golden corpus, one tap, and the rendered debit.

    Each frame carries the golden corpus band that was read on it (real tesseract, real ShopPolicy, real buy_wall).
    The take's timeline: arrival, then reads unreadable, none, none, Kar98k prompt; the purchase's own certified
    frame reads the prompt; the HUD then shows the -200 debit (500 to 300).
    """

    @staticmethod
    def band_picture(frame_id):
        image = read_png(CORPUS / frame_id / "prompt.png")
        return ocr.Picture(image.width, image.height, image.channels, b"".join(image.rows))

    def test_arrival_reads_the_wall_prompt_taps_once_and_confirms_the_debit(self):
        arrival = ["take6-t020", "take13-t000", "take13-t000"]  # wall:combined (unreadable), none, none
        bought = ["take13-t020"] * 12  # kar98k:gun, then the purchase's certified frame and the post-press frames
        bands = iter(arrival + bought)
        pictures = {}
        state = {"debited": False, "presses": 0}
        clock = [100.0]

        def next_frame():
            clock[0] += 0.05
            band = next(bands)
            return SimpleNamespace(t_mono=clock[0], band=band, balance=300 if state["debited"] else 500)

        def read_prompt(frame):
            if frame.band not in pictures:
                pictures[frame.band] = self.band_picture(frame.band)
            label = ocr.read_prompt_band(pictures[frame.band])
            return None if label in (None, "unknown") else label

        policy = {"shop": None}

        def shop_step(frame, label):
            if policy["shop"] is None:
                policy["shop"] = handoff.open_spawn_policy(frame.balance, purchases=0)
            shop = policy["shop"]
            view = ShopView(frame.t_mono, "spawn" if label in handoff.WALL_PROMPTS else None, frame.balance,
                            label, "Colt M1911", 2, 32)
            decision = shop.decide(view, frame.t_mono)
            if decision.action == "use":
                def press(certified):
                    shop.press_started(certified.t_mono)
                    state["debited"] = True  # the rendered -200 debit is what the next frames show
                    state["presses"] += 1
                    return True

                outcome = buy_wall(view.prompt, next_frame=next_frame, log=[], read_prompt=read_prompt,
                                   press=press, back_up=lambda: None)
                self.assertEqual(outcome.outcome, "pressed")
            return decision

        plan = handoff.WallHandoff(clock[0])
        end = handoff.run_handoff(
            plan, next_frame=next_frame, log=[], read_prompt=read_prompt, shop_step=shop_step,
            sweep=lambda piece: None, clock=lambda: clock[0], active=lambda: True, threat=lambda: False,
            pending=lambda: policy["shop"] is not None and policy["shop"].pending is not None)

        self.assertEqual(end, "purchase_resolved")
        self.assertEqual(state["presses"], 1)  # one tap for one rendered prompt
        self.assertEqual([r["kind"] for r in plan.reads][:4], ["unread", "none", "none", "wall"])
        self.assertEqual(plan.reads[3]["action"], "use")
        self.assertEqual(plan.sweeps, [])  # the arrival burst re-reads inside its window; the buy comes before any sweep
        journal = policy["shop"].journal
        self.assertTrue(any(e.get("reason") == "wall" and e.get("action") == "use" for e in journal))
        self.assertTrue(any(e.get("reason") == "wall_hud_confirmed" for e in journal))


class FreshFramePort:
    """The port's freshness rule (playerbot.ports.act): a frame older than FRESH_FRAME_S refuses the action, and
    ``frame()`` takes the frame a following act needs. Time is the fake clock's."""

    def __init__(self, clock):
        self.clock = clock
        self.last = None
        self.acts = []

    def frame(self):
        self.last = SimpleNamespace(t_mono=self.clock.now)
        return self.last

    def act(self, name):
        if self.last is None or not 0 <= self.clock.now - self.last.t_mono < FRESH_FRAME_S:
            raise IntegrityError("guided route lacks fresh focused frame: " + repr(name))
        self.last = None
        self.acts.append(name)


class TakeFifteenSweepOrderTests(unittest.TestCase):
    """Take 15 (289-day-d9/take15): the handoff read an unread prompt after an OCR wait of ~0.9 s, then its sweep
    acted on the frame it had read, which was older than the port's fresh-frame bound. The run aborted with
    ``IntegrityError: gameplay: guided route lacks fresh focused frame: 'forward'`` at 117 s."""

    def run_handoff_with(self, *, refresh):
        clock = FakeClock(0.0)
        port = FreshFramePort(clock)

        def read_prompt(frame):
            clock.now += .9  # the certificate waited for OCR: a frame a whole OCR pass old when the sweep runs
            return None

        def shop_step(frame, label):
            return ShopDecision("skip", "unknown_or_absent_prompt")

        plan = handoff.WallHandoff(0.0, bound_s=3.0)
        return handoff.run_handoff(
            plan, next_frame=port.frame, log=[], read_prompt=read_prompt, shop_step=shop_step,
            sweep=port.act, clock=lambda: clock.now, active=lambda: True, threat=lambda: False,
            pending=lambda: False, refresh=port.frame if refresh else None), port, plan

    def test_without_a_refresh_the_sweep_acts_on_a_stale_frame(self):
        with self.assertRaises(IntegrityError) as raised:
            self.run_handoff_with(refresh=False)
        self.assertIn("'reacquire'", str(raised.exception))

    def test_a_refresh_before_each_sweep_piece_acts_on_a_fresh_frame(self):
        end, port, plan = self.run_handoff_with(refresh=True)
        self.assertEqual(end, "no_wall_prompt")
        # The burst's reads spend part of the bound first, so fewer pieces run; each one that does acts on a fresh frame.
        self.assertGreaterEqual(len(port.acts), 1)
        self.assertEqual(port.acts, plan.sweeps)


class DispatchedUseIsNeverARefusalTests(unittest.TestCase):
    """Take 15's shop returned None for the dispatched Use, so the handoff read it as a refusal and never attempted."""

    def test_a_dispatched_use_is_attempted_and_resolved_not_refused(self):
        clock = FakeClock(0.0)
        feed = frames_from(0.0)
        decided = [ShopDecision("use", "wall", 2500, "kar98k:gun")]
        pending = {"open": True}

        def shop_step(frame, label):
            pending["open"] = False  # the buy resolved inside the step, as the scenario's purchase does
            return decided.pop(0) if decided else None

        plan = handoff.WallHandoff(0.0)
        end = handoff.run_handoff(plan, next_frame=lambda: next(feed), log=[], read_prompt=lambda f: "kar98k:gun",
                                  shop_step=shop_step, sweep=lambda piece: None, clock=lambda: clock.now,
                                  active=lambda: True, threat=lambda: False, pending=lambda: pending["open"])
        self.assertTrue(plan.attempted)
        self.assertEqual(end, "purchase_resolved")

    def test_a_wall_read_with_no_decision_ends_as_no_shop_decision(self):
        clock = FakeClock(0.0)
        feed = frames_from(0.0)
        plan = handoff.WallHandoff(0.0)
        end = handoff.run_handoff(plan, next_frame=lambda: next(feed), log=[], read_prompt=lambda f: "kar98k:gun",
                                  shop_step=lambda frame, label: None, sweep=lambda piece: None,
                                  clock=lambda: clock.now, active=lambda: True, threat=lambda: False,
                                  pending=lambda: False)
        self.assertEqual(end, "no_shop_decision")
        self.assertFalse(plan.attempted)


class Replay:
    """A scripted handoff on a fake clock. Each post-stop frame is 0.45 s after the last (one certificate's cost), each
    read returns the next scripted prompt (``none`` once the script ends), a sweep takes 0.3 s and a fight 0.5 s."""

    def __init__(self, labels, *, threat_window=None, pending_checks=2):
        self.now = 100.0
        self.labels = list(labels)
        self.threat_window = threat_window
        self.pending_checks = pending_checks
        self.pending_left = 0
        self.bought = False
        self.fights = 0
        self.sweeps = []

    def clock(self):
        return self.now

    def next_frame(self):
        self.now += .45
        return SimpleNamespace(t_mono=self.now)

    def read_prompt(self, frame):
        return self.labels.pop(0) if self.labels else "none"

    def shop_step(self, frame, label):
        if label == "kar98k:gun" and not self.bought:
            self.bought = True
            self.pending_left = self.pending_checks
            return SimpleNamespace(action="use", reason="wall")
        return SimpleNamespace(action="skip", reason="unknown_or_absent_prompt")

    def pending(self):
        if self.pending_left <= 0:
            return False
        self.pending_left -= 1
        return True

    def threat(self):
        return self.threat_window is not None and self.threat_window[0] <= self.now < self.threat_window[1]

    def fight(self):
        self.fights += 1
        self.now += .5

    def sweep(self, piece):
        self.sweeps.append(piece)
        self.now += .3

    def run(self, *, effort=None, fight=True):
        plan = handoff.WallHandoff(self.now)
        reason = handoff.run_handoff(plan, next_frame=self.next_frame, log=[], read_prompt=self.read_prompt,
                                     shop_step=self.shop_step, sweep=self.sweep, clock=self.clock,
                                     active=lambda: True, threat=self.threat, pending=self.pending,
                                     fight=self.fight if fight else None, effort=effort)
        return reason, plan


class ArrivalBurstTests(unittest.TestCase):
    """Fast arrival reads: unread re-reads on fresh post-stop frames before any sweep (#289 take 17, item 2)."""

    def test_unread_arrival_reads_repeat_before_any_sweep(self):
        replay = Replay([None, None, None, "kar98k:gun"])
        reason, plan = replay.run()
        self.assertEqual(reason, "purchase_resolved")
        self.assertEqual(replay.sweeps, [])
        self.assertEqual([r["prompt"] for r in plan.reads][:3], [None, None, None])

    def test_a_burst_that_never_reads_a_prompt_still_sweeps_inside_the_bound(self):
        replay = Replay([None] * 40)
        reason, plan = replay.run()
        self.assertEqual(reason, "no_wall_prompt")
        self.assertGreater(len(replay.sweeps), 0)
        self.assertGreater(len(plan.reads), 3)  # the burst re-read before the first sweep


class FightInPlaceTests(unittest.TestCase):
    """A zombie inside the threat radius is fought where the bot stands, then the buy resumes (#289 take 17, item 1)."""

    def test_a_zombie_closing_mid_burst_is_fought_in_place_and_the_buy_resumes_without_a_return(self):
        # Take 17: arrival read unread, a zombie closes during the handoff. Replay: the fight takes three combat ticks,
        # then the reads on the same spot read none, then the wall prompt buys and the purchase resolves.
        replay = Replay([None, None, "none", None, "kar98k:gun"], threat_window=(100.9, 102.0))
        reason, plan = replay.run(effort=handoff.SpawnBuyEffort())
        self.assertEqual(reason, "purchase_resolved")
        self.assertEqual(plan.fights, 3)
        self.assertEqual(replay.fights, 3)
        self.assertEqual(replay.sweeps, [])  # no walk back toward the fighting spot, no shuttle back for retries

    def test_without_a_fight_callable_the_threat_still_ends_the_handoff(self):
        replay = Replay([None], threat_window=(100.0, 200.0))
        reason, _ = replay.run(fight=False)
        self.assertEqual(reason, "zombie_closed")


class SpawnBuyEffortTests(unittest.TestCase):
    """The spawn-buy effort is capped across the take; fights never count against it (#289 take 17, item 1)."""

    def test_reads_spend_the_cap_and_then_the_handoff_ends_so_the_bot_fights_from_where_it_stands(self):
        replay = Replay([None] * 40)
        reason, plan = replay.run(effort=handoff.SpawnBuyEffort(cap_s=1.0))
        self.assertEqual(reason, "effort_exhausted")
        self.assertEqual(replay.fights, 0)

    def test_fight_time_is_not_charged_to_the_buy_effort(self):
        replay = Replay([None] * 40, threat_window=(100.9, 102.0))
        reason, plan = replay.run(effort=handoff.SpawnBuyEffort(cap_s=1.0))
        self.assertGreater(replay.fights, 0)
        self.assertEqual(reason, "effort_exhausted")  # the buy reads spent the cap; the fight spent none of it

    def test_a_spent_cap_stays_spent_across_handoffs(self):
        effort = handoff.SpawnBuyEffort(cap_s=1.0)
        effort.charge(1.2)
        self.assertLessEqual(effort.remaining(), 0.0)


class TakeReplayTests(unittest.TestCase):
    """The evidence sequences, replayed offline. Times are the take's own monotonic clock, re-based to zero."""

    def test_take_16_success_path_reads_the_prompt_arrives_and_resolves_the_purchase(self):
        # Take 16 (shop.json): arrival reads 613.81 unread, 614.86 unread, 615.96 kar98k:gun; the purchase is dispatched
        # from the wall read and its debit settles at 310 from a pre-press 510.
        replay = Replay([None, None, "kar98k:gun"])
        reason, plan = replay.run()
        self.assertEqual(reason, "purchase_resolved")
        self.assertEqual([r["prompt"] for r in plan.reads][:3], [None, None, "kar98k:gun"])
        self.assertEqual(replay.sweeps, [])

    def test_take_16_debit_settles_at_310_from_its_presses_510_balance(self):
        # The debit reads in take 16 were 440, unread, 4, unread and 310; the settle needs two accepted 310s.
        settle = DebitSettle(before=510, price=200, since=0.0)
        for t, value in ((3.4, 440), (3.8, None), (4.5, 4), (5.0, None), (5.6, 310), (6.1, 310)):
            if settle.offer(t, value):
                break
        self.assertTrue(settle.confirmed)
        self.assertEqual(settle.settled, 310)

    def test_take_17_zombie_then_unread_frames_never_walk_back_and_resolve_on_the_wall_prompt(self):
        # Take 17 (shop.json): unread at arrival, a zombie closes, then unread and none frames. The replay fights where it
        # stands, reads again on fresh frames, and buys on the wall prompt with no navigation back to the fighting spot.
        replay = Replay([None, None, None, None, "kar98k:gun"], threat_window=(100.9, 102.0))
        reason, plan = replay.run(effort=handoff.SpawnBuyEffort())
        self.assertEqual(reason, "purchase_resolved")
        self.assertGreater(plan.fights, 0)
        self.assertEqual(replay.sweeps, [])


if __name__ == "__main__":
    unittest.main()
