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
from waw_harness.playerbot_wallbuy import buy_wall  # noqa: E402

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

    def test_unread_and_empty_reads_sweep_then_the_wall_prompt_buys_once(self):
        buy = ShopDecision("use", "wall", 2500, "kar98k:gun")
        plan, end, seen, sweeps = self.run_with([None, "none", "none", "kar98k:gun"],
                                                decisions={"kar98k:gun": buy})
        self.assertEqual(seen, [None, "none", "none", "kar98k:gun"])  # every read reaches the shop
        self.assertEqual(sweeps, ["reacquire", "forward", "reacquire_right"])  # three bounded pieces before the buy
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
        self.assertEqual(plan.sweeps, ["reacquire", "forward", "reacquire_right"])  # three bounded pieces, then the buy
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
        self.assertEqual(port.acts[:3], ["reacquire", "forward", "reacquire_right"])
        self.assertEqual(plan.sweeps[:3], ["reacquire", "forward", "reacquire_right"])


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


if __name__ == "__main__":
    unittest.main()
