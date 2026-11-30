"""Daredevil ground pound and 4x jump contracts (#120, #121).

Runs the real GSC movement tick against a small 0.05 s jump integrator (stock gravity 800, stock
250 u/s launch). ``self.up_cap`` adds the upward speed cap measured on the rig (2026-11-30): the next
move cuts an upward speed to about 300 u/s; downward speed is not cut. The integrator is a
worked-example model, not the engine: live height is only proven by
``tests/scenarios/daredevil_jump_slam.py``.
"""

from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path

from tests.gsc_runtime import FakeDvarStore, GscArray, GscRuntime, UNDEFINED
from tests.waw_sim.domains.classes import BzClassesRuntime, ClassFakeEntity

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from waw_harness import oracles  # noqa: E402

MOD_ROOT = REPO_ROOT / "mod"
CLASSES_MOD = "maps\\_bz_classes"
HOOKS_MOD = "maps\\_bz_hooks"
RULES_MOD = "maps\\_bz_rules"

FLOOR = 64.0
GRAVITY = 800.0
TARGET_4X = 156  # 4 x the 39u stock jump
TICK_MS = 50
ENGINE_UP_CAP = 300.0  # measured: 300^2 / (2 * 800) = 56u per capped write
MAX_FIXES = 12
BURST_FX = "stock_fx:betty_explode"
WAVE_FX = "stock_fx:powerup_grabbed_wave"


class TestMovementRules(unittest.TestCase):
    """Pure math in _bz_rules.gsc, pinned with independent literals."""

    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def rule(self, name: str, *args):
        return self.gsc.call(RULES_MOD, name, *args)

    def test_jump_is_four_times_stock_height_from_one_constant(self) -> None:
        self.assertEqual(self.rule("bz_get_daredevil_jump_mult"), 4.0)
        self.assertAlmostEqual(self.rule("bz_get_daredevil_jump_rise"), TARGET_4X)
        source = (MOD_ROOT / "maps" / "_bz_rules.gsc").read_text(encoding="ascii")
        self.assertEqual(len(re.findall(r"^bz_get_daredevil_jump_mult\(\)", source, re.M)), 1)

    def test_launch_speed_reaches_the_target_from_wherever_the_boost_lands(self) -> None:
        # sqrt(2 * 800 * 156) = 499.6; 20u up only 136u remain: sqrt(2 * 800 * 136) = 466.5
        self.assertAlmostEqual(self.rule("bz_calc_daredevil_launch_vz", 0.0, GRAVITY), 499.6, delta=0.5)
        self.assertAlmostEqual(self.rule("bz_calc_daredevil_launch_vz", 20.0, GRAVITY), 466.5, delta=0.5)
        self.assertEqual(self.rule("bz_calc_daredevil_launch_vz", 156.0, GRAVITY), 0.0)
        self.assertEqual(self.rule("bz_calc_daredevil_launch_vz", 400.0, GRAVITY), 0.0)
        # A take-off below the recorded floor never asks for more than the flat launch.
        self.assertAlmostEqual(self.rule("bz_calc_daredevil_launch_vz", -50.0, GRAVITY), 499.6, delta=0.5)
        # Unknown gravity falls back to stock 800.
        self.assertAlmostEqual(self.rule("bz_calc_daredevil_launch_vz", 0.0, 0), 499.6, delta=0.5)

    def test_cap_is_raised_above_4x_and_5x_but_still_bounds_the_launch(self) -> None:
        cap = self.rule("bz_get_daredevil_launch_vz_cap")
        self.assertGreater(cap, 559.0)  # 5x needs 558.6 u/s
        self.assertLessEqual(cap, 700.0)
        self.assertEqual(self.rule("bz_calc_daredevil_launch_vz", 0.0, 4000.0), cap)

    def test_five_times_is_a_one_line_change(self) -> None:
        source = (MOD_ROOT / "maps" / "_bz_rules.gsc").read_text(encoding="ascii")
        patched = re.sub(r"(bz_get_daredevil_jump_mult\(\)\s*\{\s*return )4\.0;", r"\g<1>5.0;", source)
        self.assertNotEqual(source, patched)
        self.assertEqual(sum(a != b for a, b in zip(source.splitlines(), patched.splitlines())), 1)
        with tempfile.TemporaryDirectory() as tmp:
            maps = Path(tmp) / "maps"
            maps.mkdir()
            (maps / "_bz_rules.gsc").write_text(patched, encoding="ascii")
            five = GscRuntime(Path(tmp))
            self.assertAlmostEqual(five.call(RULES_MOD, "bz_get_daredevil_jump_rise"), 195.0)
            self.assertAlmostEqual(five.call(RULES_MOD, "bz_calc_daredevil_launch_vz", 0.0, GRAVITY), 558.6, delta=0.5)
            # A flat 5x jump (195u) still stays quiet; the 4x threshold (184u) would have slammed.
            self.assertEqual(five.call(RULES_MOD, "bz_calc_daredevil_slam_height", 195.0, 0.0, False), 0)
            self.assertEqual(five.call(RULES_MOD, "bz_calc_daredevil_slam_height", 224.0, 30.0, False), 224.0)

    def test_drop_slam_threshold_follows_the_jump_height(self) -> None:
        slam = lambda fall, drop, pound=False: self.rule("bz_calc_daredevil_slam_height", fall, drop, pound)  # noqa: E731
        self.assertEqual(slam(156.0, 0.0), 0)  # flat 4x jump
        self.assertEqual(slam(183.0, 27.0), 0)  # 4x jump onto a 27u lower step
        self.assertEqual(slam(184.0, 28.0), 184.0)  # threshold = 156 + 28
        self.assertEqual(slam(64.0, 64.0), 64.0)  # walked off a 64u ledge
        self.assertEqual(slam(63.0, 63.0), 0)
        self.assertEqual(slam(200.0, 200.0), 200.0)
        self.assertEqual(slam(156.0, -100.0), 0)  # climbed onto a ledge

    def test_ground_pound_height_has_a_floor_so_it_is_never_a_no_op(self) -> None:
        slam = lambda fall: self.rule("bz_calc_daredevil_slam_height", fall, 0.0, True)  # noqa: E731
        for low in (0.0, 24.0, 63.0, 100.0):
            self.assertEqual(slam(low), 100.0)
        self.assertEqual(slam(156.0), 156.0)
        for height in (slam(0.0), slam(156.0)):
            self.assertGreater(self.rule("bz_calc_flopper_slam_damage", height, 1), 0)
            self.assertGreater(self.rule("bz_calc_flopper_slam_radius", height), 0)
        # Round 1 worked example: 600 damage, 198u radius at the 100u floor.
        self.assertEqual(self.rule("bz_calc_flopper_slam_damage", 100.0, 1), 600)
        self.assertEqual(self.rule("bz_calc_flopper_slam_radius", 100.0), 198)

    def test_pound_input_edges(self) -> None:
        edge = lambda *a: self.rule("bz_calc_daredevil_pound_input", *a)  # noqa: E731
        # (previous stance, stance, melee held before, melee held now)
        self.assertEqual(edge("stand", "crouch", False, False), "crouch")
        self.assertEqual(edge("stand", "stand", False, True), "melee")
        self.assertEqual(edge("stand", "crouch", False, True), "melee")
        for quiet in (
            ("stand", "stand", False, False), ("stand", "stand", True, True), ("stand", "stand", True, False),
            ("crouch", "crouch", False, False), ("prone", "crouch", False, False), ("crouch", "stand", False, False),
            # Prone is no input: the engine holds it back until landing, so a mid-air press is never seen.
            ("stand", "prone", False, False), ("crouch", "prone", False, False),
            (UNDEFINED, "crouch", UNDEFINED, False), (UNDEFINED, "crouch", UNDEFINED, True),
        ):
            self.assertEqual(edge(*quiet), "", quiet)


class MovementBase(unittest.TestCase):
    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = BzClassesRuntime(MOD_ROOT, self.dvars)
        self.p1 = ClassFakeEntity("PlayerOne", ent_num=0, origin=(0, 0, FLOOR))
        self.p1.set_field("score", 50000)
        self.p1.set_field("angles", GscArray([0.0, 0.0, 0.0]))
        self.p1.give_weapon("thompson", make_current=True)
        self.zombie = ClassFakeEntity("ZNear", ent_num=40, is_player=False, origin=(100, 0, FLOOR))
        self.zombie.set_field("health", 100000)
        self.gsc.players.append(self.p1)
        self.gsc.zombies.append(self.zombie)
        for gate in ("bz_enabled", "bz_perks_enabled", "bz_classes_enabled", "bz_pap_enabled"):
            self.dvars.set(gate, "1")
        fx = GscArray()
        fx.set_item("betty_explode", BURST_FX)
        fx.set_item("powerup_grabbed_wave", WAVE_FX)
        self.gsc.level.set_field("_effect", fx)
        self.gsc.call(CLASSES_MOD, "bz_classes_register")
        self.gsc.call(HOOKS_MOD, "bz_pre_init")
        self.gsc.call(HOOKS_MOD, "bz_init")
        self.buy("daredevil")
        self.gsc.sim_time_ms = 10000
        self.vz = 0.0
        self.x = 0.0
        self.z = FLOOR
        self.floor = FLOOR
        self.up_cap = float("inf")
        self.trace: list[float] = []
        self.gsc.bullet_trace_fn = self.trace_world

    def trace_world(self, start, end) -> dict:
        """Downward world trace against the one flat floor."""
        top, bottom = float(start[2]), float(end[2])
        if bottom <= self.floor <= top and top > bottom:
            return {"fraction": (top - self.floor) / (top - bottom), "position": GscArray([start[0], start[1], self.floor])}
        return {"fraction": 1.0, "position": end}

    def buy(self, class_id: str) -> None:
        self.gsc.call(HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", f"buy_class:{class_id}")

    def tick(self) -> None:
        self.p1.set_origin(self.x, 0, self.z)
        self.p1.set_velocity(0, 0, self.vz)
        calls = len(self.p1.velocity_calls)
        self.gsc.call(CLASSES_MOD, "bz_daredevil_movement_tick", self.p1)
        if len(self.p1.velocity_calls) > calls:
            self.vz = self.p1.velocity_calls[-1][2]
        self.trace.append(self.z)
        self.gsc.sim_time_ms += TICK_MS

    def physics(self, seconds: float = 0.05) -> None:
        if self.p1.on_ground:
            return
        self.vz = min(self.vz, self.up_cap)
        self.z += self.vz * seconds - 0.5 * GRAVITY * seconds * seconds
        self.vz -= GRAVITY * seconds
        if self.z <= self.floor and self.vz <= 0:
            self.z, self.vz, self.p1.on_ground = self.floor, 0.0, True

    def take_off(self, phase: float = 0.025) -> None:
        """Grounded tick, then a stock 250 u/s jump ``phase`` s before the next tick."""
        self.tick()
        self.p1.on_ground = False
        self.vz = 250.0
        self.physics(phase)

    def fly(self, ticks: int = 60, on_tick=None) -> float:
        """Run until landed (or ``ticks``); returns the apex above take-off."""
        start = self.floor
        apex = self.z
        for i in range(ticks):
            if on_tick is not None:
                on_tick(i)
            landed = self.p1.on_ground
            self.tick()
            apex = max(apex, self.z)
            if landed:
                break
            self.physics()
            apex = max(apex, self.z)
        return apex - start

    def events(self, kind: str) -> list[dict[str, str]]:
        out = []
        for line in self.gsc.emitted_events:
            if line.startswith(f"BZ_EVENT|{kind}|"):
                out.append(dict(kv.split("=", 1) for kv in line.split("|", 2)[2].split(";")))
        return out


class TestJumpHeight(MovementBase):
    def test_apex_is_4x_whatever_the_tick_phase(self) -> None:
        for phase in (0.001, 0.01, 0.025, 0.04, 0.05):
            with self.subTest(phase=phase):
                self.setUp()
                self.take_off(phase)
                self.assertAlmostEqual(self.fly(), TARGET_4X, delta=4)

    def test_apex_is_4x_when_the_boost_is_up_to_four_ticks_late(self) -> None:
        for late in (1, 2, 3, 4):
            with self.subTest(late=late):
                self.setUp()
                self.take_off(0.025)
                for _ in range(late):
                    self.physics()  # the engine still reports the ground / the loop did not run
                self.assertAlmostEqual(self.fly(), TARGET_4X, delta=4)

    def test_apex_recovers_when_the_engine_drops_the_boost_once(self) -> None:
        def drop(i: int) -> None:
            if i == 2:
                self.vz = 100.0

        self.take_off()
        self.assertAlmostEqual(self.fly(on_tick=drop), TARGET_4X, delta=6)
        self.assertGreaterEqual(int(self.events("DAREDEVIL_JUMP")[0]["fixes"]), 1)

    def test_apex_recovers_when_velocity_keeps_reverting_to_the_stock_curve(self) -> None:
        """Model for the 58-74u band: the boost lasts 2 ticks, then the stock jump curve returns."""

        def revert(i: int) -> None:
            if i and i % 3 == 0:
                self.vz = min(self.vz, max(60.0, 250.0 - GRAVITY * (0.025 + 0.05 * i)))

        self.take_off()
        self.assertGreaterEqual(self.fly(on_tick=revert), 130)

    def test_corrections_stop_at_twelve_however_often_the_engine_eats_them(self) -> None:
        def starve(i: int) -> None:
            if 1 <= i <= 30:  # after the boost, while still rising
                self.vz = 60.0

        self.take_off()
        self.up_cap = 120.0  # each write gains so little that every correction is used up
        apex = self.fly(on_tick=starve)
        self.assertEqual(int(self.events("DAREDEVIL_JUMP")[0]["fixes"]), MAX_FIXES)
        self.assertEqual(len(self.p1.velocity_calls), 1 + MAX_FIXES)  # 1 boost + 12 corrections
        self.assertLess(apex, TARGET_4X)

    def test_correction_is_refused_clearly_below_the_take_off_floor(self) -> None:
        def dip(i: int) -> None:
            if i == 1:
                self.z, self.vz = FLOOR - 25, 100.0  # too small a move to read as a warp

        self.floor = FLOOR - 40
        self.take_off()
        self.fly(on_tick=dip)
        self.assertEqual(len(self.p1.velocity_calls), 1)

    def test_apex_is_reached_under_the_engine_upward_speed_cap(self) -> None:
        for phase in (0.001, 0.01, 0.025, 0.04, 0.05):
            for late in (0, 1, 2, 3, 4):
                with self.subTest(phase=phase, late=late):
                    self.setUp()
                    self.up_cap = ENGINE_UP_CAP
                    self.take_off(phase)
                    for _ in range(late):
                        self.physics()
                    apex = self.fly()
                    self.assertGreaterEqual(apex, 154)
                    self.assertLessEqual(apex, TARGET_4X + 0.5)
                    jump = self.events("DAREDEVIL_JUMP")[0]
                    fixes = int(jump["fixes"])
                    self.assertTrue(1 <= fixes < MAX_FIXES, fixes)  # the bound is never what ends the climb
                    self.assertEqual(len(self.p1.velocity_calls), 1 + fixes)
                    self.assertTrue(all(v[2] > 40 for v in self.p1.velocity_calls))
                    self.assertGreaterEqual(int(jump["apex"]), 154)
                    found = oracles.diagnose_jump(jump, int(apex))
                    if late != 2:  # two ticks late is either side of the late_application line
                        self.assertEqual(found, ["late_application"] if late > 2 else [])
                    self.assertLessEqual(set(found), {"late_application"})
                    self.assertEqual(self.events("DAREDEVIL_SLAM"), [])

    def test_cap_model_matches_the_measured_single_write(self) -> None:
        """One capped write lifts the player 56u, as measured; without corrections 4x is out of reach."""
        self.take_off(0.001)
        self.z, self.vz, self.up_cap = FLOOR, 487.0, ENGINE_UP_CAP
        apex = 0.0
        while self.vz > 0:
            self.physics(0.01)
            apex = max(apex, self.z - FLOOR)
        self.assertAlmostEqual(apex, 56, delta=1)
        self.z, self.vz = FLOOR + 500, -700.0  # a dive is not capped
        self.physics(0.01)
        self.assertAlmostEqual(self.vz, -708.0)

    def test_apex_survives_jitter_and_bunched_moves_under_the_cap(self) -> None:
        """Server ticks of uneven length, as seen on the rig, and a late client's bunched moves."""
        for steps in ((0.03, 0.07), (0.07, 0.03), (0.05, 0.05, 0.1), (0.02, 0.05, 0.08)):
            with self.subTest(steps=steps):
                self.setUp()
                self.up_cap = ENGINE_UP_CAP
                self.take_off(0.025)
                apex = 0.0
                for i in range(60):
                    landed = self.p1.on_ground
                    self.tick()
                    if landed:
                        break
                    self.physics(steps[i % len(steps)])
                    apex = max(apex, self.z - FLOOR)
                self.assertTrue(self.p1.on_ground)
                self.assertGreaterEqual(apex, 153)
                self.assertLessEqual(apex, TARGET_4X + 0.5)
                self.assertLessEqual(int(self.events("DAREDEVIL_JUMP")[0]["fixes"]), MAX_FIXES)

    def test_a_shortfall_of_up_to_20_ups_is_left_alone(self) -> None:
        for short, calls in ((19.0, 1), (22.0, 2)):
            with self.subTest(short=short):
                self.setUp()
                self.take_off()
                self.tick()
                self.physics()
                self.vz -= short  # a clean flight reads exactly the wanted speed
                self.tick()
                self.assertEqual(len(self.p1.velocity_calls), calls)

    def test_a_climb_that_has_all_but_ended_is_not_restarted(self) -> None:
        for vz, calls in ((40.0, 1), (45.0, 2)):
            with self.subTest(vz=vz):
                self.setUp()
                self.take_off()
                self.tick()
                self.physics()
                self.vz = vz
                self.tick()
                self.assertEqual(len(self.p1.velocity_calls), calls)

    def test_clean_flight_needs_no_correction(self) -> None:
        for phase in (0.001, 0.01, 0.025, 0.04, 0.05):
            self.setUp()
            self.take_off(phase)
            self.fly()
            self.assertEqual(len(self.p1.velocity_calls), 1, phase)

    def test_no_correction_after_the_apex(self) -> None:
        """Thrown up again on the way down (explosion): the jump is over, capped flight or not."""
        for cap in (float("inf"), ENGINE_UP_CAP):
            with self.subTest(cap=cap):
                self.setUp()
                self.up_cap = cap
                calls = []

                def knock(i: int) -> None:
                    if self.vz < -300 and not calls:
                        calls.append(len(self.p1.velocity_calls))
                        self.vz = 150.0

                self.take_off()
                self.assertLessEqual(self.fly(on_tick=knock), TARGET_4X + 0.5)
                self.assertEqual([len(self.p1.velocity_calls)], calls)

    def fall_to_touchdown(self, floor: float) -> None:
        """A full boosted jump down to ``floor``; the landing itself is not sampled."""
        self.take_off()
        for _ in range(70):
            self.tick()
            if self.vz < 0:
                self.floor = floor
            self.physics()
            if self.p1.on_ground:
                break
        self.assertTrue(self.p1.on_ground)

    def jump_again(self, since: float) -> None:
        self.p1.on_ground = False
        self.vz = 250.0
        self.physics(since)

    def test_a_jump_at_touchdown_is_a_new_jump_even_when_the_landing_was_never_sampled(self) -> None:
        """Same floor, stairs, a ledge up or down: 4x over the floor really left, and said so."""
        for cap in (float("inf"), ENGINE_UP_CAP):
            for change in (-200.0, -60.0, -30.0, -16.0, 0.0, 8.0, 16.0, 30.0, 60.0):
                for since in (0.01, 0.03, 0.05):
                    with self.subTest(cap=cap, change=change, since=since):
                        self.setUp()
                        self.up_cap = cap
                        self.fall_to_touchdown(FLOOR + change)
                        self.jump_again(since)
                        first = len(self.p1.velocity_calls)
                        self.assertAlmostEqual(self.fly(), TARGET_4X, delta=4)
                        self.assertGreater(len(self.p1.velocity_calls), first)
                        jumps = self.events("DAREDEVIL_JUMP")
                        self.assertEqual(len(jumps), 2)
                        self.assertAlmostEqual(int(jumps[1]["apex"]), TARGET_4X, delta=4)
                        # Landing that far down slams exactly as a sampled landing does.
                        slams = self.gsc.call(RULES_MOD, "bz_calc_daredevil_slam_height", TARGET_4X - change, -change, False) > 0
                        self.assertEqual([e["trigger"] for e in self.events("DAREDEVIL_SLAM")], ["drop"] if slams else [])

    def test_the_slam_of_an_unsampled_landing_is_measured_from_its_floor(self) -> None:
        self.fall_to_touchdown(FLOOR - 200)
        self.jump_again(0.05)
        peak = self.p1.get_field("bz_daredevil_peak_z")
        self.assertAlmostEqual(peak, FLOOR + TARGET_4X, delta=4)
        self.tick()
        slam = self.events("DAREDEVIL_SLAM")[0]
        self.assertEqual(int(slam["height"]), int(peak - (FLOOR - 200)))
        self.fly()
        self.assertEqual(len(self.events("DAREDEVIL_SLAM")), 1)

    def test_a_second_fall_after_an_unsampled_landing_can_slam_again(self) -> None:
        self.fall_to_touchdown(FLOOR - 200)
        self.jump_again(0.03)
        for _ in range(60):
            self.tick()
            if self.vz < 0:
                self.floor = FLOOR - 400
            self.physics()
            if self.p1.on_ground:
                self.tick()
                break
        self.assertEqual(len(self.events("DAREDEVIL_SLAM")), 2)

    def test_a_dive_with_an_unsampled_landing_slams_once_and_the_next_jump_is_whole(self) -> None:
        self.take_off()
        for _ in range(4):
            self.tick()
            self.physics()
        self.p1.stance = "crouch"
        for _ in range(60):
            self.tick()
            self.physics()
            if self.p1.on_ground:
                break
        self.assertTrue(self.p1.on_ground)
        self.assertEqual(len(self.events("DAREDEVIL_POUND")), 1)
        self.jump_again(0.03)
        self.assertAlmostEqual(self.fly(), TARGET_4X, delta=4)
        self.assertEqual([e["trigger"] for e in self.events("DAREDEVIL_SLAM")], ["pound"])

    def knocked(self, *, last_z: float, falling: float, z: float, knock: float, floor: float = FLOOR,
                trace=None, **fields) -> int:
        """Velocity writes caused by one sample: falling at ``last_z``, then rising at ``z`` (over FLOOR)."""
        self.setUp()
        self.take_off()
        for _ in range(40):
            self.tick()
            if self.vz < 0:
                break
            self.physics()
        self.floor = floor
        self.gsc.bullet_trace_fn = trace or self.trace_world
        self.z, self.vz = FLOOR + z, knock
        self.p1.set_field("bz_daredevil_last_origin", GscArray([self.x, 0.0, FLOOR + last_z]))
        self.p1.set_field("bz_daredevil_last_vz", falling)
        for name, value in fields.items():
            self.p1.set_field("bz_daredevil_" + name, value)
        calls = len(self.p1.velocity_calls)
        self.tick()
        return len(self.p1.velocity_calls) - calls

    def test_a_knock_up_is_not_a_missed_landing(self) -> None:
        hit = {"last_z": 10.0, "falling": -450.0, "z": 10.0, "knock": 250.0}
        self.assertEqual(self.knocked(**hit), 1)  # the control: every row below changes one thing
        self.assertEqual(len(self.events("DAREDEVIL_JUMP")), 1)
        for change in (
            {"floor": FLOOR - 400},  # over a pit
            {"floor": FLOOR - 40},  # floor just out of reach of a jump
            {"last_z": 40.0, "falling": -900.0, "z": 40.0},  # already 40u up: not a fresh jump
            {"last_z": 60.0, "falling": -200.0},  # could not have reached the floor in one tick
            {"falling": -140.0},  # was hardly falling
            {"knock": 95.0},  # a bump
            {"boosted": False},  # warp, head, or an unboosted fall
        ):
            with self.subTest(change=change):
                self.assertEqual(self.knocked(**{**hit, **change}), 0)
                self.assertEqual(self.events("DAREDEVIL_JUMP"), [])
                self.assertEqual(self.events("DAREDEVIL_SLAM"), [])

    def test_a_dive_write_the_engine_ignored_is_not_a_landing(self) -> None:
        hit = {"last_z": 10.0, "falling": -450.0, "z": 10.0, "knock": 250.0}
        dive = {"pounding": True, "pound_stall": 0, "pound_last_z": FLOOR}
        for descended, slams in ((False, 0), (True, 1)):
            self.knocked(**hit, **dive, pound_descended=descended)
            self.assertEqual(len(self.events("DAREDEVIL_SLAM")), slams)

    def test_a_missed_landing_on_a_step_counts_the_higher_floor(self) -> None:
        def step(start, end) -> dict:
            floor = FLOOR + 8 if float(start[1]) < 0 else FLOOR
            return {"fraction": 0.5, "position": GscArray([start[0], start[1], floor])}

        self.knocked(last_z=20.0, falling=-450.0, z=16.0, knock=250.0, trace=step)
        self.assertEqual(self.p1.get_field("bz_daredevil_launch_z"), FLOOR + 8)

    def test_the_hull_edge_finds_the_floor_of_a_missed_landing(self) -> None:
        """Centre past a ledge, one hull corner over it: that floor counts."""

        def corner(start, end) -> dict:
            on = float(start[0]) < self.x and float(start[1]) < 0
            return self.trace_world(start, end) if on else {"fraction": 1.0, "position": end}

        hit = {"last_z": 10.0, "falling": -450.0, "z": 10.0, "knock": 250.0}
        self.assertEqual(self.knocked(**hit, trace=corner), 1)
        self.assertEqual(self.knocked(**hit, trace=lambda _start, end: {"fraction": 1.0, "position": end}), 0)

    def test_warp_ends_the_corrections_under_the_cap(self) -> None:
        self.up_cap = ENGINE_UP_CAP
        self.take_off()
        for i in range(3):
            self.tick()
            self.physics()
        self.x += 2000
        calls = len(self.p1.velocity_calls)
        self.assertGreater(calls, 1)
        self.fly()
        self.assertEqual(len(self.p1.velocity_calls), calls)

    def test_boost_window_is_six_airborne_ticks(self) -> None:
        """Knocked upward later in a fall (explosion, jump pad) is not a jump."""
        for quiet, boosts in ((5, 1), (6, 0)):
            with self.subTest(quiet_ticks=quiet):
                self.setUp()
                self.tick()
                self.p1.on_ground = False
                self.vz = 0.0
                for _ in range(quiet):
                    self.tick()
                self.vz = 250.0
                self.tick()
                self.assertEqual(len(self.p1.velocity_calls), boosts)

    def test_laggy_client_moving_three_ticks_at_once_still_jumps_cleanly(self) -> None:
        """A remote client's moves arrive bunched: 0.15 s of flight in one server tick is not a warp."""
        self.take_off(0.05)
        for _ in range(40):
            landed = self.p1.on_ground
            self.tick()
            if landed:
                break
            for _ in range(3):
                self.physics()
        self.assertEqual(len(self.events("DAREDEVIL_JUMP")), 1)
        self.assertGreater(int(self.events("DAREDEVIL_JUMP")[0]["apex"]), 130)
        self.assertEqual(self.events("DAREDEVIL_SLAM"), [])

    def test_ceiling_hit_is_not_fought(self) -> None:
        def ceiling(_i: int) -> None:
            if self.z >= FLOOR + 80:
                self.z, self.vz = FLOOR + 80, min(self.vz, 0.0)

        self.take_off()
        self.fly(on_tick=ceiling)
        self.assertEqual(len(self.p1.velocity_calls), 1)

    def test_horizontal_velocity_is_kept_and_only_the_daredevil_is_touched(self) -> None:
        self.tick()
        self.p1.on_ground = False
        self.p1.set_origin(0, 0, FLOOR)
        self.p1.set_velocity(120, -30, 250)
        self.gsc.call(CLASSES_MOD, "bz_daredevil_movement_tick", self.p1)
        vx, vy, vz = self.p1.velocity_calls[0]
        self.assertEqual((vx, vy), (120.0, -30.0))
        self.assertAlmostEqual(vz, 499.6, delta=1.0)
        for class_id in ("medic", "titan", "broker", None):
            mate = ClassFakeEntity("Mate", ent_num=1, origin=(0, 0, FLOOR))
            mate.set_field("score", 50000)
            self.gsc.players.append(mate)
            if class_id:
                self.gsc.call(HOOKS_MOD, "bz_on_menu_response", mate, "bz_station_class", f"buy_class:{class_id}")
            mate.on_ground = False
            mate.melee_pressed = True
            mate.set_velocity(100, 0, 250)
            self.gsc.call(CLASSES_MOD, "bz_daredevil_movement_tick", mate)
            self.assertEqual(mate.velocity_calls, [], class_id)
        for dvar in ("jump_height", "g_gravity", "g_speed"):
            self.assertEqual(self.dvars.get(dvar), "", f"{dvar} must stay untouched")

    def test_walking_off_a_ledge_or_a_small_bump_is_not_boosted(self) -> None:
        for vz in (-40.0, 30.0, 100.0):
            self.setUp()
            self.tick()
            self.p1.on_ground = False
            self.vz = vz
            self.tick()
            self.assertEqual(self.p1.velocity_calls, [], vz)

    def test_stock_gravity_dvar_is_read_for_the_launch(self) -> None:
        self.dvars.set("g_gravity", "400")
        self.take_off(0.001)
        self.tick()
        self.assertAlmostEqual(self.p1.velocity_calls[0][2], 353.3, delta=2.0)  # sqrt(2 * 400 * 156)

    def test_landing_emits_one_jump_measurement(self) -> None:
        self.take_off()
        self.fly()
        jumps = self.events("DAREDEVIL_JUMP")
        self.assertEqual(len(jumps), 1)
        jump = jumps[0]
        self.assertEqual(jump["player"], "PlayerOne")
        self.assertEqual(jump["target"], "156")
        self.assertAlmostEqual(int(jump["apex"]), TARGET_4X, delta=4)
        for key in ("rise0", "vz0", "boost", "vz1", "fixes", "air_tick", "gravity"):
            self.assertIn(key, jump)
        # One tick after SetVelocity an unclamped boost reads 40 u/s lower (800 u/s^2 * 0.05 s).
        self.assertAlmostEqual(int(jump["boost"]) - int(jump["vz1"]), 40, delta=2)

    def test_fifty_flat_jumps_in_a_row_never_slam(self) -> None:
        for i in range(50):
            self.take_off(0.001 + (i % 10) * 0.005)
            self.fly()
        self.assertEqual(self.events("DAREDEVIL_SLAM"), [])
        self.assertEqual(self.zombie.damage_taken, [])
        self.assertEqual(self.gsc.played_fx, [])


class TestGroundPound(MovementBase):
    def press(self, kind: str) -> None:
        if kind == "melee":
            self.p1.melee_pressed = True
        else:
            self.p1.stance = kind

    def release(self) -> None:
        self.p1.melee_pressed = False
        self.p1.stance = "stand"

    def pound(self, kind: str = "melee", at: int = 6) -> float:
        def act(i: int) -> None:
            if i == at:
                self.press(kind)

        self.take_off()
        apex = self.fly(on_tick=act)
        self.release()
        return apex

    def test_each_input_dives_and_slams_once(self) -> None:
        for kind in ("crouch", "melee"):
            with self.subTest(kind=kind):
                self.setUp()
                self.pound(kind)
                pounds, slams = self.events("DAREDEVIL_POUND"), self.events("DAREDEVIL_SLAM")
                self.assertEqual([p["input"] for p in pounds], [kind])
                self.assertEqual([s["trigger"] for s in slams], ["pound"])
                self.assertEqual(len(self.zombie.damage_taken), 1)
                self.assertTrue(any(v[2] <= -600 for v in self.p1.velocity_calls), "dives down fast")
                self.assertEqual(self.gsc.played_fx[0][0], BURST_FX)
                self.assertIn("couch_slam", self.gsc.played_sounds_at_pos)
                self.assertEqual(len(self.gsc.earthquakes), 1)

    def test_prone_is_not_a_pound_input(self) -> None:
        """WaW holds a mid-air prone back until landing (measured), so it is not offered at all."""
        self.pound("prone")
        self.assertEqual(self.events("DAREDEVIL_POUND"), [])
        self.assertEqual(self.events("DAREDEVIL_SLAM"), [])

    def test_dive_lands_much_sooner_than_a_plain_fall(self) -> None:
        self.take_off()
        self.fly()
        plain = len(self.trace)
        self.setUp()
        self.pound("crouch", at=6)
        self.assertLess(len(self.trace), plain - 8)

    def test_damage_scales_with_fall_height_with_a_floor(self) -> None:
        self.pound("melee", at=1)
        self.assertEqual(self.zombie.damage_taken[0][0], 600)  # 100u floor, round 1
        self.setUp()
        self.pound("melee", at=13)  # at the apex
        self.assertGreater(self.zombie.damage_taken[0][0], 800)
        self.assertLessEqual(self.zombie.damage_taken[0][0], 960)

    def test_held_inputs_from_the_ground_do_not_pound(self) -> None:
        for kind in ("crouch", "melee"):
            with self.subTest(kind=kind):
                self.setUp()
                self.press(kind)
                self.take_off()
                self.fly()
                self.assertEqual(self.events("DAREDEVIL_POUND"), [])
                self.assertEqual(self.events("DAREDEVIL_SLAM"), [])

    def test_grounded_presses_and_standing_up_midair_do_nothing(self) -> None:
        self.tick()
        for kind in ("crouch", "melee"):
            self.press(kind)
            self.tick()
            self.release()
            self.tick()
        self.p1.stance = "crouch"
        self.take_off()
        self.fly(on_tick=lambda i: setattr(self.p1, "stance", "stand") if i == 3 else None)
        self.assertEqual(self.events("DAREDEVIL_POUND"), [])

    def test_melee_pounds_while_use_is_held(self) -> None:
        """USE + MELEE is no Portal chord any more (ActionSlot 2, Base Zombies ADR-0006)."""

        def act(i: int) -> None:
            self.p1.use_pressed = 4 <= i < 8
            self.p1.melee_pressed = 6 <= i < 12

        self.take_off()
        self.fly(on_tick=act)
        self.assertEqual([p["input"] for p in self.events("DAREDEVIL_POUND")], ["melee"])
        self.assertEqual([s["trigger"] for s in self.events("DAREDEVIL_SLAM")], ["pound"])

    def test_press_before_the_clearance_height_is_kept_not_lost(self) -> None:
        # Pressed on the very first airborne tick (6u up): fires once 24u clear, still airborne.
        self.pound("melee", at=0)
        self.assertEqual(len(self.events("DAREDEVIL_POUND")), 1)
        self.assertGreaterEqual(int(self.events("DAREDEVIL_POUND")[0]["rise"]), 24)
        self.assertEqual(len(self.events("DAREDEVIL_SLAM")), 1)

    def test_curb_hop_with_melee_is_not_a_slam(self) -> None:
        """Stairs and curbs flicker airborne for a tick: no pound under the clearance height."""
        self.tick()
        self.p1.on_ground = False
        self.z, self.vz, self.floor = FLOOR - 6, -30.0, FLOOR - 12
        self.press("melee")
        self.tick()
        self.z, self.vz, self.p1.on_ground = FLOOR - 12, 0.0, True
        self.tick()
        # The buffered press dies with the landing.
        self.release()
        self.floor = FLOOR - 12
        self.take_off()
        self.fly()
        self.assertEqual(self.events("DAREDEVIL_POUND"), [])
        self.assertEqual(self.events("DAREDEVIL_SLAM"), [])

    def test_pound_after_walking_off_a_ledge(self) -> None:
        self.tick()
        self.floor = FLOOR - 50  # lower than the 64u drop slam
        self.p1.on_ground = False
        self.vz = 0.0

        def act(i: int) -> None:
            if self.z < FLOOR - 25:
                self.press("melee")

        self.fly(on_tick=act)
        self.assertEqual([s["trigger"] for s in self.events("DAREDEVIL_SLAM")], ["pound"])

    def test_cooldown_blocks_spam_then_clears(self) -> None:
        self.pound()
        self.assertEqual(len(self.events("DAREDEVIL_POUND")), 1)
        landed_at = self.gsc.sim_time_ms
        ready = int(self.p1.get_field("bz_daredevil_pound_ready_at"))
        self.assertGreater(ready, landed_at)
        self.assertLessEqual(ready - landed_at, 2000)
        self.pound(at=2)
        self.assertEqual(len(self.events("DAREDEVIL_POUND")), 1, "still cooling down")
        self.assertEqual(len(self.events("DAREDEVIL_SLAM")), 1)
        self.gsc.sim_time_ms = ready + 1
        self.pound()
        self.assertEqual(len(self.events("DAREDEVIL_POUND")), 2)
        self.assertEqual(len(self.events("DAREDEVIL_SLAM")), 2)

    def test_cooldown_runs_from_impact_not_from_the_press(self) -> None:
        self.take_off()
        self.floor = FLOOR - 1500  # a dive longer than the 1.2 s cooldown
        self.fly(ticks=90, on_tick=lambda i: self.press("melee") if i == 6 else None)
        self.release()
        self.assertEqual(len(self.events("DAREDEVIL_SLAM")), 1)
        impact = self.gsc.sim_time_ms - TICK_MS
        self.assertEqual(int(self.p1.get_field("bz_daredevil_pound_ready_at")), impact + 1200)
        self.pound()
        self.assertEqual(len(self.events("DAREDEVIL_POUND")), 1)

    def test_second_press_during_one_dive_is_ignored(self) -> None:
        def act(i: int) -> None:
            self.p1.melee_pressed = i % 2 == 0
            if i == 8:
                self.p1.stance = "crouch"

        self.take_off()
        self.fly(on_tick=act)
        self.assertEqual(len(self.events("DAREDEVIL_POUND")), 1)
        self.assertEqual(len(self.events("DAREDEVIL_SLAM")), 1)

    def test_ledge_drop_still_slams_without_input_even_on_cooldown(self) -> None:
        self.p1.set_field("bz_daredevil_pound_ready_at", self.gsc.sim_time_ms + 99999)
        self.tick()
        self.floor = FLOOR - 80
        self.p1.on_ground = False
        self.fly()
        slams = self.events("DAREDEVIL_SLAM")
        self.assertEqual([s["trigger"] for s in slams], ["drop"])
        self.assertEqual(int(slams[0]["height"]), 80)

    def test_drop_after_a_real_jump_measures_from_the_floor_left(self) -> None:
        # The floor left behind is the last grounded z, not the first airborne sample.
        self.take_off(0.05)
        self.floor = FLOOR - 60  # 4u short of the 64u rule; the first airborne sample is 11u higher
        self.fly()
        # fall = 156 + 60 = 216 >= 184: slams as a big fall, with the real fall height
        self.assertEqual(len(self.events("DAREDEVIL_SLAM")), 1)
        self.assertAlmostEqual(int(self.events("DAREDEVIL_SLAM")[0]["height"]), 216, delta=4)

    def test_teleport_into_the_air_does_not_count_the_old_floor(self) -> None:
        self.tick()
        self.z, self.vz, self.p1.on_ground = FLOOR + 200, 0.0, False
        self.fly()
        slams = self.events("DAREDEVIL_SLAM")
        self.assertEqual(len(slams), 1)
        self.assertAlmostEqual(int(slams[0]["height"]), 200, delta=2)

    def test_floor_gap_over_64u_is_a_teleport_not_a_take_off(self) -> None:
        # (airborne spot, floor below it, slam expected) relative to the floor left behind
        for start, floor, slams in ((100, 0, 1), (-100, -130, 0)):
            with self.subTest(start=start):
                self.setUp()
                self.tick()
                self.z, self.vz, self.p1.on_ground = FLOOR + start, 0.0, False
                self.floor = FLOOR + floor
                self.fly()
                self.assertEqual(len(self.events("DAREDEVIL_SLAM")), slams)

    def test_leaving_the_class_forgets_the_floor_and_the_held_inputs(self) -> None:
        for field in ("floor", "melee", "stance"):
            with self.subTest(field=field):
                self.setUp()
                self.tick()
                self.buy("titan")
                self.p1.on_ground = False
                if field == "floor":
                    self.z, self.floor = FLOOR - 60, FLOOR - 70  # 70u under the stale floor
                else:
                    self.z = FLOOR + 40
                    self.press("melee" if field == "melee" else "crouch")
                self.buy("daredevil")
                self.fly()
                self.assertEqual(self.events("DAREDEVIL_POUND"), [])
                self.assertEqual(self.events("DAREDEVIL_SLAM"), [])

    def test_dive_is_reasserted_when_the_engine_drops_it(self) -> None:
        def act(i: int) -> None:
            if i == 6:
                self.press("melee")
            if i == 8:
                self.vz = 0.0

        self.take_off()
        self.fly(on_tick=act)
        dives = [v for v in self.p1.velocity_calls if v[2] <= -600]
        self.assertGreaterEqual(len(dives), 2)

    def test_dive_wedged_in_midair_still_slams_once(self) -> None:
        """Stuck on a zombie's head or a clip: never hang, never repeat."""
        self.take_off()
        for i in range(30):
            if i == 6:
                self.press("melee")
            self.tick()
            if i < 6:
                self.physics()
        self.assertEqual(len(self.events("DAREDEVIL_SLAM")), 1)
        self.assertFalse(self.p1.get_field("bz_daredevil_pounding"))

    def test_own_slam_and_fall_immunity_are_unchanged(self) -> None:
        for mod, weapon in (("MOD_FALLING", "none"), ("MOD_EXPLOSIVE", "bz_daredevil_slam")):
            dmg = self.gsc.call_on(
                self.p1, HOOKS_MOD, "bz_player_damage_override", self.p1, self.p1, 80, 0, mod, weapon,
                UNDEFINED, UNDEFINED, "none", 0, 0,
            )
            self.assertEqual(dmg, 0)

    def test_pound_while_slipping_through_a_zombie_restores_contents_after_landing(self) -> None:
        solid = self.p1.contents
        self.take_off()
        self.zombie.set_field("origin", GscArray([20, 0, FLOOR]))
        self.gsc.call(CLASSES_MOD, "bz_daredevil_acquire_ghost_on_zombie", self.p1, self.zombie)
        self.assertEqual(self.p1.contents, 0)

        def act(i: int) -> None:
            if i == 6:
                self.press("melee")
            self.gsc.call(CLASSES_MOD, "bz_daredevil_ghost_tick", self.p1)

        self.fly(on_tick=act)
        self.assertEqual(len(self.events("DAREDEVIL_SLAM")), 1)
        self.gsc.call(CLASSES_MOD, "bz_daredevil_ghost_tick", self.p1)
        self.assertEqual(self.p1.contents, solid)

    def test_swap_down_respawn_and_end_game_clear_a_dive(self) -> None:
        exits = {
            "swap": lambda: self.buy("titan"),
            "down": lambda: self.gsc.call(HOOKS_MOD, "bz_on_player_downed", self.p1),
            "respawn": lambda: self.gsc.call(HOOKS_MOD, "bz_on_player_spawned", self.p1),
            "end_game": lambda: self.gsc.call(HOOKS_MOD, "bz_on_end_game"),
            "teardown": lambda: self.gsc.call(CLASSES_MOD, "bz_class_teardown", self.p1, "daredevil"),
        }
        for name, leave in exits.items():
            with self.subTest(exit=name):
                self.setUp()
                self.take_off()
                for i in range(8):
                    if i == 5:
                        self.press("melee")
                    self.tick()
                    self.physics()
                self.assertTrue(self.p1.get_field("bz_daredevil_pounding"))
                leave()
                for field in ("bz_daredevil_in_air", "bz_daredevil_boosted", "bz_daredevil_pounding",
                              "bz_daredevil_slamming"):
                    self.assertFalse(bool(self.p1.get_field(field)), field)
                self.assertEqual(self.p1.get_field("bz_daredevil_pound_pending"), "")
                # Landing afterwards does not slam from stale state.
                self.p1.on_ground, self.z, self.vz = True, FLOOR, 0.0
                self.tick()
                self.assertEqual(self.events("DAREDEVIL_SLAM"), [])


class TestAirborneWarp(MovementBase):
    """SetOrigin in mid-air (Portal Grenade, Der Riese teleporter): the take-off floor is gone."""

    def jump_and_warp(self, at: int, dz: float, *, floor: float, dx: float = 0.0, pound_at: int = -1,
                      grounded: bool = False) -> float:
        """Returns the apex above the arrival floor, from the warp on."""
        peak = [-9999.0]

        def act(i: int) -> None:
            if i == pound_at:
                self.p1.melee_pressed = True
            if i == at:
                self.z += dz
                self.x += dx
                self.floor = floor
                self.calls_before = len(self.p1.velocity_calls)
                if grounded:
                    self.z, self.vz, self.p1.on_ground = floor, 0.0, True
            if i >= at:
                peak[0] = max(peak[0], self.z)

        self.take_off()
        self.fly(on_tick=act)
        self.p1.melee_pressed = False
        return peak[0] - floor

    def test_downward_warp_never_boosts_again_or_slams(self) -> None:
        for at in (1, 3, 6, 9):
            with self.subTest(at=at):
                self.setUp()
                apex = self.jump_and_warp(at, -300, floor=FLOOR - 300)
                self.assertEqual(len(self.p1.velocity_calls), self.calls_before)
                self.assertLessEqual(apex, TARGET_4X + 4)
                self.assertEqual(self.events("DAREDEVIL_SLAM"), [])

    def test_velocity_killed_by_the_warp_is_not_restored(self) -> None:
        def act(i: int) -> None:
            if i == 6:
                self.z, self.floor = self.z - 300, FLOOR - 300
            if i in (6, 8, 10):
                self.vz = 100.0

        self.take_off()
        self.fly(on_tick=act)
        self.assertEqual(len(self.p1.velocity_calls), 1)
        self.assertEqual(self.events("DAREDEVIL_SLAM"), [])

    def test_upward_warp_does_not_slam(self) -> None:
        for floor in (FLOOR, FLOOR + 300, FLOOR + 450):
            self.setUp()
            self.jump_and_warp(13, 300, floor=floor)
            self.assertEqual(self.events("DAREDEVIL_SLAM"), [])

    def test_pound_after_a_warp_is_measured_from_where_the_warp_ended(self) -> None:
        self.jump_and_warp(13, -300, floor=FLOOR - 300, pound_at=16)
        slams = self.events("DAREDEVIL_SLAM")
        self.assertEqual([s["trigger"] for s in slams], ["pound"])
        self.assertAlmostEqual(int(slams[0]["height"]), 156, delta=6)
        rise = int(self.events("DAREDEVIL_POUND")[0]["rise"])  # 24u clearance from the warp's end
        self.assertTrue(-60 <= rise <= -24, rise)

    def test_what_one_tick_can_explain(self) -> None:
        cases = (  # (speed last tick, speed now, dz, dx, warped); 0.15 s of either speed plus 40u
            (500, 460, 25, 14, False), (500, 460, 110, 0, False), (500, 460, 120, 0, True),
            (500, 460, -45, 0, True), (-700, 0, -140, 0, False), (-700, 0, -150, 0, True),
            (0, -700, -140, 0, False), (-700, 460, 105, 0, False), (0, 0, 39, 0, False), (0, 0, 41, 0, True),
            (0, 0, 0, 120, False), (0, 0, 0, 130, True), (0, 0, 0, -130, True),
        )
        for last_vz, vz, dz, dx, expected in cases:
            with self.subTest(case=(last_vz, vz, dz, dx)):
                self.p1.set_field("bz_daredevil_last_origin", GscArray([10.0, 0.0, 500.0]))
                self.p1.set_field("bz_daredevil_last_vz", float(last_vz))
                got = self.gsc.call(CLASSES_MOD, "bz_daredevil_warped", self.p1,
                                    GscArray([10.0 + dx, 0.0, 500.0 + dz]), GscArray([0.0, 0.0, float(vz)]))
                self.assertEqual(bool(got), expected)

    def test_dive_a_laggy_client_lands_in_one_tick_still_slams(self) -> None:
        self.take_off()
        for i in range(7):
            self.p1.melee_pressed = i == 6
            self.tick()
            if i < 6:
                self.physics()
        self.assertTrue(self.p1.get_field("bz_daredevil_pounding"))
        self.z, self.vz, self.p1.on_ground = self.z - 100, 0.0, True
        self.tick()
        self.assertEqual([s["trigger"] for s in self.events("DAREDEVIL_SLAM")], ["pound"])

    def test_same_height_warp_is_seen_by_its_horizontal_move(self) -> None:
        self.jump_and_warp(6, 0, dx=2000, floor=FLOOR)
        self.assertEqual(len(self.p1.velocity_calls), self.calls_before)
        self.assertEqual(self.events("DAREDEVIL_JUMP"), [], "a warped jump is no #121 measurement")

    def test_warp_straight_onto_a_floor_does_not_slam(self) -> None:
        for pound_at in (-1, 5):
            with self.subTest(pound_at=pound_at):
                self.setUp()
                self.jump_and_warp(7, 0, floor=FLOOR - 300, pound_at=pound_at, grounded=True)
                self.assertEqual(self.events("DAREDEVIL_SLAM"), [])
                # The floor it arrived on is a normal floor again: the next jump is a full one.
                self.take_off()
                self.assertAlmostEqual(self.fly(), TARGET_4X, delta=4)

    def test_warp_cancels_a_dive_and_a_kept_press(self) -> None:
        self.jump_and_warp(8, 0, dx=2000, floor=FLOOR, pound_at=6)
        self.assertEqual(len(self.events("DAREDEVIL_POUND")), 1)
        self.assertEqual(self.events("DAREDEVIL_SLAM"), [])
        self.setUp()
        self.take_off(0.001)
        self.p1.melee_pressed = True
        self.tick()  # kept: not 24u clear yet
        self.assertEqual(self.p1.get_field("bz_daredevil_pound_pending"), "melee")
        self.x += 2000
        self.z += 10
        self.tick()
        self.assertEqual(self.p1.get_field("bz_daredevil_pound_pending"), "")

    def test_jump_after_a_warp_landing_is_boosted_again(self) -> None:
        self.jump_and_warp(6, -300, floor=FLOOR - 300)
        self.take_off()
        self.assertAlmostEqual(self.fly(), TARGET_4X, delta=4)


class TestZombieHeadsAndStalls(MovementBase):
    """A zombie's head is never a floor, and one pound is one slam."""

    HEAD = FLOOR + 72

    def setUp(self) -> None:
        super().setUp()
        self.zombie.set_field("origin", GscArray([0, 0, FLOOR]))
        self.world_floor = False
        self.gsc.bullet_trace_fn = lambda start, end: {
            "fraction": 0.4 if self.world_floor and end[2] < start[2] - 10 else 1.0, "position": end}

    def rest(self, z: float, ticks: int = 3) -> None:
        self.z, self.vz, self.p1.on_ground = z, 0.0, True
        for _ in range(ticks):
            self.tick()

    def step_off(self) -> None:
        self.p1.on_ground = False
        self.fly()

    def triggers(self) -> list[str]:
        return [s["trigger"] for s in self.events("DAREDEVIL_SLAM")]

    def test_landing_on_a_head_and_stepping_off_is_no_ledge_drop(self) -> None:
        self.take_off()
        for _ in range(16):
            self.tick()
            self.physics()
        self.rest(self.HEAD)
        self.step_off()
        self.assertEqual(self.triggers(), [])

    def test_jumping_off_a_head_is_not_boosted_and_does_not_slam(self) -> None:
        self.take_off()
        for _ in range(16):
            self.tick()
            self.physics()
        self.rest(self.HEAD)
        calls = len(self.p1.velocity_calls)
        self.p1.on_ground = False
        self.vz = 250.0
        self.fly()
        self.assertEqual(len(self.p1.velocity_calls), calls)
        self.assertEqual(self.triggers(), [])

    def test_jumping_off_a_head_within_the_boost_window_is_not_boosted(self) -> None:
        self.tick()
        self.rest(self.HEAD - 30, ticks=1)
        self.p1.on_ground = False
        self.vz = 250.0
        self.fly()
        self.assertEqual(self.p1.velocity_calls, [])

    def stall(self, fall_ticks: int, quiet: int) -> None:
        """Press in mid-air, fall ``fall_ticks``, hang for ``quiet`` ticks, then fall free."""
        self.zombie.set_field("origin", GscArray([900, 0, FLOOR]))
        self.take_off()
        for i in range(13 + fall_ticks + quiet):
            self.p1.melee_pressed = i == 12
            self.tick()
            if i < 12 + fall_ticks:
                self.physics()
        self.at_release = self.triggers()

    def test_stall_limits_are_four_ticks_falling_and_eight_from_the_press(self) -> None:
        for fall_ticks, limit in ((1, 4), (0, 8)):
            with self.subTest(fall_ticks=fall_ticks):
                self.setUp()
                self.stall(fall_ticks, limit - 1)
                self.assertEqual(self.at_release, [])
                self.fly()
                self.assertEqual(self.triggers(), ["pound"])
                self.setUp()
                self.stall(fall_ticks, limit)
                self.assertEqual(self.at_release, ["pound"])
                self.fly()
                self.assertEqual(self.triggers(), ["pound"])

    def test_second_pound_after_a_stall_is_not_scored_with_the_first_fall(self) -> None:
        self.stall(3, 4)
        self.assertGreater(int(self.events("DAREDEVIL_SLAM")[0]["height"]), 100)
        self.gsc.sim_time_ms += 1300
        self.p1.melee_pressed = True
        for _ in range(9):
            self.tick()
        self.assertEqual(self.triggers(), ["pound", "pound"])
        self.assertEqual(self.events("DAREDEVIL_SLAM")[1]["height"], "100")

    def test_class_picked_on_a_head_has_no_floor_to_drop_from(self) -> None:
        self.buy("titan")
        self.z, self.vz, self.p1.on_ground = self.HEAD, 0.0, True
        self.buy("daredevil")
        self.rest(self.HEAD)
        self.step_off()
        self.assertEqual(self.triggers(), [])

    def test_pound_on_a_head_slams_once_even_after_stepping_off(self) -> None:
        self.take_off()
        self.p1.melee_pressed = False
        for i in range(8):
            self.p1.melee_pressed = i >= 6
            self.tick()
            self.physics()
        self.p1.melee_pressed = False
        self.rest(self.HEAD)
        self.assertEqual(self.triggers(), ["pound"])
        self.step_off()
        self.assertEqual(self.triggers(), ["pound"])
        # Real floor again: a real ledge slams, still inside the pound cooldown.
        self.zombie.set_field("origin", GscArray([900, 0, FLOOR]))
        self.floor = FLOOR - 80
        self.p1.on_ground = False
        self.fly()
        self.assertEqual(self.triggers(), ["pound", "drop"])

    def test_presses_while_standing_on_a_head_do_nothing(self) -> None:
        self.take_off()
        for _ in range(16):
            self.tick()
            self.physics()
        self.rest(self.HEAD)
        self.p1.melee_pressed = True
        self.rest(self.HEAD)
        self.assertEqual(self.events("DAREDEVIL_POUND"), [])

    def test_ledge_drop_onto_a_head_slams_once(self) -> None:
        # Walked off 200u: the head is a 128u drop and the floor under it must not slam again.
        self.zombie.set_field("origin", GscArray([0, 0, FLOOR - 200]))
        self.tick()
        self.floor = FLOOR - 200
        self.p1.on_ground = False
        while self.z > self.HEAD - 200:
            self.tick()
            self.physics()
        self.rest(self.HEAD - 200)
        self.assertEqual(self.triggers(), ["drop"])
        self.step_off()
        self.assertEqual(self.triggers(), ["drop"])

    def test_ledge_drop_broken_by_a_head_still_slams_on_the_floor(self) -> None:
        # 100u ledge: the head is only 28u down, so the floor is the ledge drop.
        self.zombie.set_field("origin", GscArray([0, 0, FLOOR - 100]))
        self.tick()
        self.floor = FLOOR - 100
        self.p1.on_ground = False
        self.tick()
        self.physics()
        self.rest(self.HEAD - 100)
        self.assertEqual(self.triggers(), [])
        self.step_off()
        self.assertEqual(self.triggers(), ["drop"])

    def test_real_floor_above_a_zombie_is_still_a_floor(self) -> None:
        # A catwalk with a zombie under it: the world trace finds the floor, so the edge is a ledge.
        self.world_floor = True
        self.rest(self.HEAD)
        self.floor = FLOOR
        self.step_off()
        self.assertEqual(self.triggers(), ["drop"])

    def test_zombie_beside_or_level_with_the_player_is_not_underfoot(self) -> None:
        for origin in ((60, 0, FLOOR), (0, 0, FLOOR + 72), (0, 0, FLOOR - 60)):
            with self.subTest(origin=origin):
                self.setUp()
                self.zombie.set_field("origin", GscArray(list(origin)))
                self.rest(self.HEAD)
                self.floor = FLOOR
                self.step_off()
                self.assertEqual(self.triggers(), ["drop"])

    def lip(self, sx: int, sy: int):
        """World floor that starts 10u from the player's centre on the (sx, sy) side only."""
        def trace(start, end):
            hit = (sx * start[0] >= 10 if sx else True) and (sy * start[1] >= 10 if sy else True)
            return {"fraction": 0.4 if hit else 1.0, "position": end}
        return trace

    def test_jump_from_a_floor_edge_with_a_zombie_below_is_still_boosted(self) -> None:
        for sx, sy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            with self.subTest(side=(sx, sy)):
                self.setUp()
                self.zombie.set_field("origin", GscArray([0, 0, FLOOR - 40]))
                self.tick()
                self.gsc.bullet_trace_fn = self.lip(sx, sy)
                self.tick()
                self.p1.on_ground = False
                self.vz = 250.0
                self.physics(0.025)
                self.floor = FLOOR
                self.assertAlmostEqual(self.fly(), 156, delta=3)

    def test_floor_edge_out_of_the_hull_does_not_hide_a_head(self) -> None:
        # Floor 20u away from the centre: the player stands on the zombie only.
        self.gsc.bullet_trace_fn = lambda start, end: {
            "fraction": 0.4 if start[0] >= 20 else 1.0, "position": end}
        self.take_off()
        for _ in range(16):
            self.tick()
            self.physics()
        self.rest(self.HEAD)
        self.step_off()
        self.assertEqual(self.triggers(), [])

    def test_teammate_head_is_not_a_floor(self) -> None:
        mate = ClassFakeEntity("PlayerTwo", ent_num=1, origin=(0, 0, FLOOR))
        self.gsc.players.append(mate)
        self.zombie.set_field("origin", GscArray([900, 0, FLOOR]))
        self.take_off()
        for _ in range(16):
            self.tick()
            self.physics()
        self.rest(self.HEAD)
        self.step_off()
        self.assertEqual(self.triggers(), [])

    def test_teammate_beside_the_player_is_not_underfoot(self) -> None:
        mate = ClassFakeEntity("PlayerTwo", ent_num=1, origin=(60, 0, FLOOR))
        self.gsc.players.append(mate)
        self.zombie.set_field("origin", GscArray([900, 0, FLOOR]))
        self.rest(self.HEAD)
        self.step_off()
        self.assertEqual(self.triggers(), ["drop"])

    def test_off_centre_head_is_still_underfoot(self) -> None:
        self.zombie.set_field("origin", GscArray([30, 25, FLOOR]))
        self.take_off()
        for _ in range(16):
            self.tick()
            self.physics()
        self.rest(self.HEAD)
        self.step_off()
        self.assertEqual(self.triggers(), [])

    def test_dead_zombie_is_not_underfoot(self) -> None:
        self.zombie.set_field("health", 0)
        self.rest(self.HEAD)
        self.step_off()
        self.assertEqual(self.triggers(), ["drop"])

    def test_stalled_dive_slams_once_and_the_fall_after_it_does_not(self) -> None:
        self.take_off()
        for i in range(30):
            self.p1.melee_pressed = i == 13
            self.tick()
            if i < 14:  # descends for a tick, then wedges without "ground"
                self.physics()
            else:
                self.vz = 0.0
            if self.triggers():
                break
        self.assertEqual(self.triggers(), ["pound"])
        self.assertGreater(self.z, FLOOR + 72)  # a 72u+ fall is still to come
        self.zombie.set_field("origin", GscArray([900, 0, FLOOR]))
        self.fly()
        self.assertTrue(self.p1.on_ground)
        self.assertEqual(self.triggers(), ["pound"])
        self.assertEqual(len(self.events("DAREDEVIL_JUMP")), 1)

    def test_dive_the_engine_ignores_slams_once_on_the_floor(self) -> None:
        self.take_off()
        seen = []

        def act(i: int) -> None:
            self.p1.melee_pressed = i == 4
            if i >= 5:  # every dive SetVelocity is overwritten by the plain jump curve
                self.vz = curve[0]
            seen.append((self.z, len(self.triggers())))

        curve = [0.0]
        for i in range(60):
            act(i)
            landed = self.p1.on_ground
            before = self.vz
            self.tick()
            if landed:
                break
            if i == 4:
                self.vz = before
            elif i > 4:
                self.vz = before
            self.physics()
            curve[0] = self.vz
        self.assertTrue(self.p1.on_ground)
        self.assertEqual(self.triggers(), ["pound"])
        self.assertTrue(all(n == 0 for z, n in seen if z > FLOOR + 1), "slammed in mid-air")


class TestSlamFx(MovementBase):
    def slam(self):
        return self.gsc.call(CLASSES_MOD, "bz_daredevil_execute_slam", self.p1, 120, GscArray([0, 0, FLOOR]), "pound")

    def set_effects(self, **keys: str) -> None:
        fx = GscArray()
        for key, value in keys.items():
            fx.set_item(key, value)
        self.gsc.level.set_field("_effect", fx)

    def test_explosion_first_then_map_fallbacks(self) -> None:
        resolve = lambda: self.gsc.call(CLASSES_MOD, "bz_classes_resolve_stock_fx", "slam")  # noqa: E731
        self.assertEqual(resolve(), BURST_FX)
        # Nacht has no betty_explode: the verified all-4-map burst loaded in pre_init.
        self.set_effects(powerup_grabbed_wave=WAVE_FX, mini_nuke="stock_fx:mini_nuke")
        self.assertEqual(resolve(), "fx:misc/fx_exp_raygun_impact")
        self.gsc.level.set_field("bz_class_burst_fx", UNDEFINED)
        self.assertEqual(resolve(), WAVE_FX)

    def test_pre_init_loads_only_the_verified_burst(self) -> None:
        self.assertEqual(self.gsc.load_fx_calls, ["misc/fx_exp_raygun_impact"])
        before = len(self.gsc.load_fx_calls)
        self.slam()
        self.assertEqual(len(self.gsc.load_fx_calls), before, "never LoadFX after the first wait")

    def test_burst_sits_low_and_ahead_with_a_ring_at_the_feet(self) -> None:
        self.p1.set_field("angles", GscArray([0.0, 90.0, 0.0]))
        self.slam()
        burst, ring = self.gsc.played_fx
        self.assertEqual((burst[0], ring[0]), (BURST_FX, WAVE_FX))
        self.assertAlmostEqual(burst[1][0], 0.0, delta=0.5)
        self.assertGreaterEqual(burst[1][1], 48.0)  # ahead of the camera, not inside it
        self.assertLessEqual(burst[1][1], 96.0)
        self.assertLessEqual(burst[1][2], FLOOR + 16)  # floor level, well under the 60u eye
        self.assertEqual(ring[1], (0.0, 0.0, FLOOR))

    def test_burst_never_spawns_inside_a_wall(self) -> None:
        self.gsc.bullet_trace_fn = lambda start, end: {"fraction": 0.5, "position": end}
        self.slam()
        self.assertLessEqual(self.gsc.played_fx[0][1][0], 36.0)
        self.assertGreaterEqual(self.gsc.played_fx[0][1][0], 0.0)

    def test_wave_only_map_plays_it_once(self) -> None:
        self.set_effects(powerup_grabbed_wave=WAVE_FX)
        self.gsc.level.set_field("bz_class_burst_fx", UNDEFINED)
        self.slam()
        self.assertEqual([fx for fx, _ in self.gsc.played_fx], [WAVE_FX])

    def test_classic_mode_and_class_gate_off_load_and_play_nothing(self) -> None:
        dvars = FakeDvarStore()
        gsc = BzClassesRuntime(MOD_ROOT, dvars)
        gsc.call(CLASSES_MOD, "bz_classes_pre_init")
        self.assertEqual(gsc.load_fx_calls, [])


class TestPlayerFacingText(unittest.TestCase):
    def test_class_card_names_the_jump_and_every_pound_input(self) -> None:
        menu = (MOD_ROOT / "ui" / "bz_station_class.menu").read_text(encoding="ascii")
        desc = re.search(r'"desc_class_daredevil".*?text\s+"([^"]+)"', menu, re.S).group(1)
        for part in ("4x jump", "ground pound", "crouch or melee", "ledge", "Sprint Burst",
                     "5x headshot", "Slip-Through"):
            self.assertIn(part, desc)
        self.assertNotIn("3x", desc)
        self.assertNotIn("prone", desc)
        # The old 173-character text filled its 254x100 box; stay close to that.
        self.assertLessEqual(len(desc), 200)


if __name__ == "__main__":
    unittest.main()
