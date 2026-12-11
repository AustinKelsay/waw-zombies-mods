"""Take-20 replay for #289 (r3push): the recorded round-3 tail and the two aborted repair walks, run offline.

Every input is recorded: the engine eye and yaw, the zombie positions, the weapon state and the board data. The policies
decide from those, and a fake input owner keeps XInput's held-key list so the gate sees what the live loop sees. The
replay is open loop: the bot's own movement does not move the recorded zombies. So these tests check what each gate
decides and how long each key stays down, not how the fight would end.

Recorded tick spacing is about 0.09 to 0.11 s, so a held piece is released at the first tick after its deadline.
"""

import json
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness import playerbot_kite_engine as engine
from waw_harness import playerbot_navigate as nav
from waw_harness import playerbot_repair_trip as repair_trip
from waw_harness import playerbot_survival_mode as mode
from waw_harness.playerbot_combat import AimSettings, CombatDecision, CombatPolicy, CombatSample, ZombieTarget
from waw_harness.playerbot_kite import KITE_MANEUVERS
from waw_harness.playerbot_motion import REVERSAL_DWELL_S, MotionEnvelope

FIXTURES = ROOT / "tests" / "fixtures"
TAIL = FIXTURES / "playerbot_take20_r3_tail.json"
REPAIR_PATHS = FIXTURES / "playerbot_take20_repair_paths.json"
AXES = {"yaw": {"small_step_median": -0.11, "max_count_supported": 512},
        "pitch": {"small_step_median": 0.109765625, "max_count_supported": 256}}
EPS = 1e-6
# A held piece ends at the first recorded tick at or after its deadline, so it overshoots by at most one tick.
MAX_TICK_S = 0.15


class HeldKeyOwner:
    """Key edges with XInput's bookkeeping: a key is in ``held`` from its down edge until its up edge.

    A key down goes through the motion envelope's reversal rule first, as XInput._edge does: a refused key is never
    held and never dispatched.
    """

    def __init__(self, clock):
        self.clock = clock
        self.held = []
        self.edges = []
        self.envelope = MotionEnvelope((-0.11, 0.11), clock=clock)

    def key_down(self, key):
        if not self.envelope.allow_down(key, self.held):
            return False
        if key not in self.held:
            self.held.append(key)
        self.edges.append((self.clock(), "down", key))
        return True

    def key_up(self, key):
        if key in self.held:
            self.held.remove(key)
        self.edges.append((self.clock(), "up", key))
        return True

    def release_all(self):
        for key in list(self.held):
            self.key_up(key)

    def pieces(self):
        """(key, down_at, up_at) for every down edge that is later lifted, in order."""
        open_downs, pieces = {}, []
        for at, edge, key in self.edges:
            if edge == "down":
                open_downs[key] = at
            elif key in open_downs:
                pieces.append((key, open_downs.pop(key), at))
        return pieces


def sample_from(record):
    targets = tuple(ZombieTarget(z["entity"], tuple(z["position"])) for z in (record.get("targets") or []))
    fields = dict(record)
    fields["eye"] = tuple(fields["eye"])
    fields["targets"] = targets
    return CombatSample(**fields)


def replay_round_three(arbitration):
    """Feed the recorded round-3 tail through the live combat order, one recorded tick at a time.

    ``arbitration(held, owned_key)`` is True when the combat loop yields this tick: it then resets the survival piece
    and releases every key, as playerbot.py's combat_tick does, and the survival tick does not run.
    """
    recording = json.loads(TAIL.read_text(encoding="utf-8"))
    ticks = recording["ticks"]
    clock = {"now": ticks[0]["decision_at"]}
    owner = HeldKeyOwner(lambda: clock["now"])
    policy = CombatPolicy(AimSettings(reaction_delay_ms=250, aim_error_sd_deg=0.0, seed=0), AXES)
    pilot = mode.SurvivalPilot(policy)
    pilot.observe_round(3, ticks[0]["decision_at"])
    results = []
    for record in ticks:
        now = record["decision_at"]
        clock["now"] = now
        if arbitration(list(owner.held), pilot.hold.key):
            pilot.hold.release()
            owner.release_all()
            continue
        result = mode.survival_tick(pilot, sample=sample_from(record["sample"]),
                                    decision=CombatDecision(record["action"]), now=now,
                                    inputs=(False, True, ""), owner=owner, allowed=lambda: True,
                                    busy=bool(owner.held))
        results.append((now, result))
    # A piece still down when the recording ends is left unpaired: the recording stops, it is not released.
    return owner, results


def live_arbitration(held, owned_key):
    return mode.combat_arbitration_blocks(allowed=True, held=held, held_buttons=[], owned_key=owned_key)


def engine_pieces(owner, results):
    """(key, down, up) of every engine-guided piece, paired with its key edges by the tick that pressed it."""
    by_down = {round(down, 6): (key, down, up) for key, down, up in owner.pieces()}
    return [by_down[round(now, 6)] for now, result in results
            if result.get("kite_source") == "engine_guided" and result["movement_dispatched"]
            and round(now, 6) in by_down]


def engine_pieces_from(results):
    return [now for now, result in results if result.get("kite_source") == "engine_guided"
            and result["movement_dispatched"]]


def nominal_s(key):
    """The planned length of the one-key piece that presses ``key``, in seconds."""
    return {k: ms for k, ms in KITE_MANEUVERS.values()}[key] / 1000


class ArbitrationTests(unittest.TestCase):
    """The combat loop yields a tick only for a foreign key, a held button, or a closed gate."""

    def test_the_piece_key_the_survival_tick_owns_does_not_yield_the_tick(self):
        self.assertFalse(mode.combat_arbitration_blocks(allowed=True, held=["s"], held_buttons=[], owned_key="s"))

    def test_a_key_the_survival_tick_does_not_own_yields_the_tick(self):
        self.assertTrue(mode.combat_arbitration_blocks(allowed=True, held=["s"], held_buttons=[], owned_key=None))
        self.assertTrue(mode.combat_arbitration_blocks(allowed=True, held=["s", "a"], held_buttons=[], owned_key="s"))

    def test_a_closed_gate_or_a_held_button_yields_the_tick_even_for_the_owned_key(self):
        self.assertTrue(mode.combat_arbitration_blocks(allowed=False, held=["s"], held_buttons=[], owned_key="s"))
        self.assertTrue(mode.combat_arbitration_blocks(allowed=True, held=["s"], held_buttons=[1], owned_key="s"))

    def test_an_idle_tick_is_not_yielded(self):
        self.assertFalse(mode.combat_arbitration_blocks(allowed=True, held=[], held_buttons=[], owned_key=None))


class TakeTwentyKiteHoldTests(unittest.TestCase):
    """The recorded round-3 tail: an engine piece is pressed for its duration, not torn down by the next tick."""

    def test_the_recorded_swarm_produces_engine_pieces_and_each_one_stays_down_for_its_duration(self):
        owner, results = replay_round_three(live_arbitration)
        pieces = engine_pieces(owner, results)
        self.assertGreater(len(pieces), 20, "the recorded swarm should produce engine pieces")
        for key, down, up in pieces:
            self.assertGreaterEqual(up - down, nominal_s(key) - EPS, f"{key} at {down:.3f} was lifted early")
            self.assertLessEqual(up - down, nominal_s(key) + MAX_TICK_S, f"{key} at {down:.3f} overstayed its deadline")

    def test_an_engine_key_change_keeps_the_envelope_reversal_dwell_key_down_to_key_down(self):
        # The envelope measures a reversal from the key-down that set the direction (XInput._edge -> allow_down).
        owner, results = replay_round_three(live_arbitration)
        every = sorted(owner.pieces(), key=lambda piece: piece[1])
        for key, down, _ in engine_pieces(owner, results):
            index = next(i for i, piece in enumerate(every) if round(piece[1], 6) == round(down, 6))
            if index and every[index - 1][0] != key:
                self.assertGreaterEqual(down - every[index - 1][1], REVERSAL_DWELL_S - EPS,
                                        f"{key} at {down:.3f} reversed inside the dwell")

    def test_the_round_budget_does_not_bind_anywhere_in_the_recorded_tail(self):
        # Round 3 asked for 69 engine pieces through its death (replayed with no budget); the budget must not be the
        # reason the bot stopped kiting in the last 90 s.
        _, results = replay_round_three(live_arbitration)
        self.assertNotIn("budget", [r.get("engine_gate") for _, r in results])
        self.assertGreaterEqual(len(engine_pieces_from(results)), 40)

    def test_one_key_is_down_at_a_time_through_the_whole_recorded_tail(self):
        owner, _ = replay_round_three(live_arbitration)
        down_now = set()
        for at, edge, key in owner.edges:
            if edge == "down":
                down_now.add(key)
            else:
                down_now.discard(key)
            self.assertLessEqual(len(down_now), 1, f"two keys down at {at:.3f}")


class TakeTwentyRepairReachTests(unittest.TestCase):
    """The two aborted:blocked board walks: the physical board stops the bot about 34 units from the origin."""

    def test_each_recorded_blocked_walk_arrives_once_it_is_inside_the_board_trigger(self):
        recording = json.loads(REPAIR_PATHS.read_text(encoding="utf-8"))
        boards = {b["targetname"]: b for b in repair_trip.load_barricades()}
        self.assertEqual(len(recording["trips"]), 2)
        for trip in recording["trips"]:
            self.assertEqual(trip["outcome"], "aborted:blocked")
            board = boards[trip["window"]]
            navigator = nav.Navigator(nav.board_target(board), started=trip["start"])
            for t_rel, x, y, yaw in trip["path"]:
                navigator.tick(trip["start"] + t_rel, (x, y, 64.0), yaw)
                if navigator.outcome is not None:
                    break
            self.assertEqual(navigator.outcome, "arrived", trip["window"])
            self.assertLessEqual(navigator.arrival["units"], board["barricade_footprint"]["radius"])

    def test_the_closest_recorded_approach_is_inside_the_trigger_and_outside_the_old_reach(self):
        recording = json.loads(REPAIR_PATHS.read_text(encoding="utf-8"))
        boards = {b["targetname"]: b for b in repair_trip.load_barricades()}
        for trip in recording["trips"]:
            board = boards[trip["window"]]
            ox, oy, _ = board["origin"]
            closest = min(math.hypot(x - ox, y - oy) for _, x, y, _ in trip["path"])
            self.assertLess(closest, board["barricade_footprint"]["radius"])
            self.assertGreater(closest, nav.INTERACT_REACH_UNITS,
                               "the blocked bot never came within the 28-unit arrival reach")


if __name__ == "__main__":
    unittest.main()
