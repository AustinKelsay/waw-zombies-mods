"""Lightweight II 3x jump contracts (#121, #387, ADR-0009; the jump the Daredevil Class used to own).

Runs the real GSC movement tick against a small 0.05 s jump integrator (stock gravity 800, stock
250 u/s launch). ``self.up_cap`` adds the upward speed cap measured on the rig (2026-11-30): the next
move cuts an upward speed to about 300 u/s; downward speed is not cut. The integrator is a
worked-example model, not the engine: live height is only proven by
``tests/scenarios/lightweight_jump_height.py``.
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
PERKS_MOD = "maps\\_bz_perks"
HOOKS_MOD = "maps\\_bz_hooks"
RULES_MOD = "maps\\_bz_rules"

FLOOR = 64.0
GRAVITY = 800.0
TARGET_3X = 117  # 3 x the 39u stock jump
# "Recovered" bar for the model runs: 83% of the target (the old 130u of 156u), well clear of the 58-74u band.
RECOVERED_APEX = 97
TICK_MS = 50
ENGINE_UP_CAP = 300.0  # measured: 300^2 / (2 * 800) = 56u per capped write
MAX_FIXES = 12


class TestMovementRules(unittest.TestCase):
    """Pure math in _bz_rules.gsc, pinned with independent literals."""

    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def rule(self, name: str, *args):
        return self.gsc.call(RULES_MOD, name, *args)

    def test_jump_is_three_times_stock_height_from_one_constant(self) -> None:
        self.assertEqual(self.rule("bz_get_lightweight_jump_mult"), 3.0)
        self.assertAlmostEqual(self.rule("bz_get_lightweight_jump_rise"), TARGET_3X)
        source = (MOD_ROOT / "maps" / "_bz_rules.gsc").read_text(encoding="ascii")
        self.assertEqual(len(re.findall(r"^bz_get_lightweight_jump_mult\(\)", source, re.M)), 1)

    def test_launch_speed_reaches_the_target_from_wherever_the_boost_lands(self) -> None:
        # sqrt(2 * 800 * 117) = 432.7; 20u up only 97u remain: sqrt(2 * 800 * 97) = 394.0
        self.assertAlmostEqual(self.rule("bz_calc_lightweight_launch_vz", 0.0, GRAVITY), 432.7, delta=0.5)
        self.assertAlmostEqual(self.rule("bz_calc_lightweight_launch_vz", 20.0, GRAVITY), 394.0, delta=0.5)
        self.assertEqual(self.rule("bz_calc_lightweight_launch_vz", 117.0, GRAVITY), 0.0)
        self.assertEqual(self.rule("bz_calc_lightweight_launch_vz", 400.0, GRAVITY), 0.0)
        # A take-off below the recorded floor never asks for more than the flat launch.
        self.assertAlmostEqual(self.rule("bz_calc_lightweight_launch_vz", -50.0, GRAVITY), 432.7, delta=0.5)
        # Unknown gravity falls back to stock 800.
        self.assertAlmostEqual(self.rule("bz_calc_lightweight_launch_vz", 0.0, 0), 432.7, delta=0.5)

    def test_cap_is_raised_above_3x_and_5x_but_still_bounds_the_launch(self) -> None:
        cap = self.rule("bz_get_lightweight_launch_vz_cap")
        self.assertGreater(cap, 559.0)  # 5x needs 558.6 u/s
        self.assertLessEqual(cap, 700.0)
        self.assertEqual(self.rule("bz_calc_lightweight_launch_vz", 0.0, 4000.0), cap)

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
        self.gsc.call(HOOKS_MOD, "bz_pre_init")
        self.gsc.call(HOOKS_MOD, "bz_init")
        self.buy_lightweight(tier_2=True)
        self.gsc.sim_time_ms = 10000
        self.vz = 0.0
        self.x = 0.0
        self.z = FLOOR
        self.floor = FLOOR
        self.up_cap = float("inf")
        self.trace: list[float] = []

    def buy_lightweight(self, tier_2: bool, player=None) -> None:
        player = player or self.p1
        self.gsc.call(HOOKS_MOD, "bz_on_menu_response", player, "bz_station_perks", "buy_perk:lightweight")
        if tier_2:
            self.gsc.call(HOOKS_MOD, "bz_on_menu_response", player, "bz_station_perks", "buy_t2:lightweight")

    def tick(self) -> None:
        self.p1.set_origin(self.x, 0, self.z)
        self.p1.set_velocity(0, 0, self.vz)
        calls = len(self.p1.velocity_calls)
        self.gsc.call(PERKS_MOD, "bz_lightweight_movement_tick", self.p1)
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
    def test_apex_is_3x_whatever_the_tick_phase(self) -> None:
        for phase in (0.001, 0.01, 0.025, 0.04, 0.05):
            with self.subTest(phase=phase):
                self.setUp()
                self.take_off(phase)
                self.assertAlmostEqual(self.fly(), TARGET_3X, delta=4)

    def test_apex_is_3x_when_the_boost_is_up_to_four_ticks_late(self) -> None:
        for late in (1, 2, 3, 4):
            with self.subTest(late=late):
                self.setUp()
                self.take_off(0.025)
                for _ in range(late):
                    self.physics()  # the engine still reports the ground / the loop did not run
                self.assertAlmostEqual(self.fly(), TARGET_3X, delta=4)

    def test_apex_recovers_when_the_engine_drops_the_boost_once(self) -> None:
        def drop(i: int) -> None:
            if i == 2:
                self.vz = 100.0

        self.take_off()
        self.assertAlmostEqual(self.fly(on_tick=drop), TARGET_3X, delta=6)
        self.assertGreaterEqual(int(self.events("LIGHTWEIGHT_JUMP")[0]["fixes"]), 1)

    def test_apex_recovers_when_velocity_keeps_reverting_to_the_stock_curve(self) -> None:
        """Model for the 58-74u band: the boost lasts 2 ticks, then the stock jump curve returns."""

        def revert(i: int) -> None:
            if i and i % 3 == 0:
                self.vz = min(self.vz, max(60.0, 250.0 - GRAVITY * (0.025 + 0.05 * i)))

        self.take_off()
        self.assertGreaterEqual(self.fly(on_tick=revert), RECOVERED_APEX)

    def test_corrections_stop_at_twelve_however_often_the_engine_eats_them(self) -> None:
        def starve(i: int) -> None:
            if 1 <= i <= 30:  # after the boost, while still rising
                self.vz = 60.0

        self.take_off()
        self.up_cap = 120.0  # each write gains so little that every correction is used up
        apex = self.fly(on_tick=starve)
        self.assertEqual(int(self.events("LIGHTWEIGHT_JUMP")[0]["fixes"]), MAX_FIXES)
        self.assertEqual(len(self.p1.velocity_calls), 1 + MAX_FIXES)  # 1 boost + 12 corrections
        self.assertLess(apex, TARGET_3X)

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
                    self.assertGreaterEqual(apex, 115)
                    self.assertLessEqual(apex, TARGET_3X + 0.5)
                    jump = self.events("LIGHTWEIGHT_JUMP")[0]
                    fixes = int(jump["fixes"])
                    self.assertTrue(1 <= fixes < MAX_FIXES, fixes)  # the bound is never what ends the climb
                    self.assertEqual(len(self.p1.velocity_calls), 1 + fixes)
                    self.assertTrue(all(v[2] > 40 for v in self.p1.velocity_calls))
                    self.assertGreaterEqual(int(jump["apex"]), 115)
                    found = oracles.diagnose_jump(jump, int(apex))
                    if late != 2:  # two ticks late is either side of the late_application line
                        self.assertEqual(found, ["late_application"] if late > 2 else [])
                    self.assertLessEqual(set(found), {"late_application"})

    def test_cap_model_matches_the_measured_single_write(self) -> None:
        """One capped write lifts the player 56u, as measured; without corrections 3x is out of reach."""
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
                self.assertGreaterEqual(apex, 114)
                self.assertLessEqual(apex, TARGET_3X + 0.5)
                self.assertLessEqual(int(self.events("LIGHTWEIGHT_JUMP")[0]["fixes"]), MAX_FIXES)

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
                self.assertLessEqual(self.fly(on_tick=knock), TARGET_3X + 0.5)
                self.assertEqual([len(self.p1.velocity_calls)], calls)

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
        self.assertEqual(len(self.events("LIGHTWEIGHT_JUMP")), 1)
        self.assertGreater(int(self.events("LIGHTWEIGHT_JUMP")[0]["apex"]), RECOVERED_APEX)

    def test_ceiling_hit_is_not_fought(self) -> None:
        def ceiling(_i: int) -> None:
            if self.z >= FLOOR + 80:
                self.z, self.vz = FLOOR + 80, min(self.vz, 0.0)

        self.take_off()
        self.fly(on_tick=ceiling)
        self.assertEqual(len(self.p1.velocity_calls), 1)

    def test_horizontal_velocity_is_kept_and_only_the_lightweight_ii_owner_is_touched(self) -> None:
        self.tick()
        self.p1.on_ground = False
        self.p1.set_origin(0, 0, FLOOR)
        self.p1.set_velocity(120, -30, 250)
        self.gsc.call(PERKS_MOD, "bz_lightweight_movement_tick", self.p1)
        vx, vy, vz = self.p1.velocity_calls[0]
        self.assertEqual((vx, vy), (120.0, -30.0))
        self.assertAlmostEqual(vz, 432.7, delta=1.0)
        for owned in ("none", "tier_1", "class_assassin"):
            mate = ClassFakeEntity("Mate", ent_num=1, origin=(0, 0, FLOOR))
            mate.set_field("score", 50000)
            self.gsc.players.append(mate)
            if owned == "tier_1":
                self.buy_lightweight(False, mate)
            if owned == "class_assassin":
                self.gsc.call(HOOKS_MOD, "bz_on_menu_response", mate, "bz_station_class", "buy_class:assassin")
            mate.on_ground = False
            mate.set_velocity(100, 0, 250)
            for _ in range(3):
                self.gsc.call(PERKS_MOD, "bz_lightweight_movement_tick", mate)
            self.assertEqual(mate.velocity_calls, [], owned)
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
        self.assertAlmostEqual(self.p1.velocity_calls[0][2], 305.9, delta=2.0)  # sqrt(2 * 400 * 117)

    def test_landing_emits_one_jump_measurement(self) -> None:
        self.take_off()
        self.fly()
        jumps = self.events("LIGHTWEIGHT_JUMP")
        self.assertEqual(len(jumps), 1)
        jump = jumps[0]
        self.assertEqual(jump["player"], "PlayerOne")
        self.assertEqual(jump["target"], "117")
        self.assertAlmostEqual(int(jump["apex"]), TARGET_3X, delta=4)
        for key in ("rise0", "vz0", "boost", "vz1", "fixes", "air_tick", "gravity"):
            self.assertIn(key, jump)
        # One tick after SetVelocity an unclamped boost reads 40 u/s lower (800 u/s^2 * 0.05 s).
        self.assertAlmostEqual(int(jump["boost"]) - int(jump["vz1"]), 40, delta=2)

class TestSlideJumpStacks(MovementBase):
    """A jump out of a Slide (#391) is the stock 250 u/s launch, so Lightweight II boosts it to its own apex."""

    def slide_jump(self, phase: float) -> tuple[float, float, float]:
        """Sprint, crouch into a Slide, slide 3 ticks, then the stand-up that WaW makes of a jump press."""
        p = self.p1
        p.on_ground = True
        for stance, speed in (("stand", 258.0), ("stand", 258.0), ("crouch", 206.0),
                              ("crouch", 300.0), ("crouch", 290.0), ("crouch", 280.0), ("stand", 420.0)):
            p.stance = stance
            p.set_origin(self.x, 0, self.z)
            p.set_velocity(speed, 0, 0)
            self.gsc.call(HOOKS_MOD, "bz_slide_tick", p)
            self.gsc.call(PERKS_MOD, "bz_lightweight_movement_tick", p)
            self.gsc.sim_time_ms += TICK_MS
        launch = p.velocity_calls[-1]
        p.on_ground = False
        self.vz = launch[2]
        self.physics(phase)
        return launch

    def test_slide_jump_reaches_the_lightweight_ii_apex(self) -> None:
        for phase in (0.001, 0.025, 0.05):
            for cap in (float("inf"), ENGINE_UP_CAP):
                with self.subTest(phase=phase, cap=cap):
                    self.setUp()
                    self.up_cap = cap
                    launch = self.slide_jump(phase)
                    self.assertAlmostEqual(launch[0], 280.0, places=3)
                    self.assertAlmostEqual(launch[2], 249.8, delta=0.1)
                    apex = self.fly()
                    self.assertGreaterEqual(apex, 114)
                    self.assertLessEqual(apex, TARGET_3X + 0.5)
                    self.assertEqual(len(self.events("SLIDE_JUMP")), 1)
                    jumps = self.events("LIGHTWEIGHT_JUMP")
                    self.assertEqual(len(jumps), 1)
                    self.assertEqual(jumps[0]["target"], str(TARGET_3X))

    def test_tier_one_alone_keeps_the_stock_slide_jump(self) -> None:
        self.p1.set_field("bz_perks_t2", GscArray())
        self.slide_jump(0.025)
        apex = self.fly()
        self.assertAlmostEqual(apex, 39.0, delta=1.5)
        self.assertEqual(self.events("LIGHTWEIGHT_JUMP"), [])


class TestAirborneWarp(MovementBase):
    """SetOrigin in mid-air (Portal Grenade, Der Riese teleporter): the take-off floor is gone."""

    def jump_and_warp(self, at: int, dz: float, *, floor: float, dx: float = 0.0,
                      grounded: bool = False) -> float:
        """Returns the apex above the arrival floor, from the warp on."""
        peak = [-9999.0]

        def act(i: int) -> None:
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
        return peak[0] - floor

    def test_velocity_killed_by_the_warp_is_not_restored(self) -> None:
        def act(i: int) -> None:
            if i == 6:
                self.z, self.floor = self.z - 300, FLOOR - 300
            if i in (6, 8, 10):
                self.vz = 100.0

        self.take_off()
        self.fly(on_tick=act)
        self.assertEqual(len(self.p1.velocity_calls), 1)

    def test_what_one_tick_can_explain(self) -> None:
        cases = (  # (speed last tick, speed now, dz, dx, warped); 0.15 s of either speed plus 40u
            (500, 460, 25, 14, False), (500, 460, 110, 0, False), (500, 460, 120, 0, True),
            (500, 460, -45, 0, True), (-700, 0, -140, 0, False), (-700, 0, -150, 0, True),
            (0, -700, -140, 0, False), (-700, 460, 105, 0, False), (0, 0, 39, 0, False), (0, 0, 41, 0, True),
            (0, 0, 0, 120, False), (0, 0, 0, 130, True), (0, 0, 0, -130, True),
        )
        for last_vz, vz, dz, dx, expected in cases:
            with self.subTest(case=(last_vz, vz, dz, dx)):
                self.p1.set_field("bz_lw_last_origin", GscArray([10.0, 0.0, 500.0]))
                self.p1.set_field("bz_lw_last_vz", float(last_vz))
                got = self.gsc.call(PERKS_MOD, "bz_lightweight_warped", self.p1,
                                    GscArray([10.0 + dx, 0.0, 500.0 + dz]), GscArray([0.0, 0.0, float(vz)]))
                self.assertEqual(bool(got), expected)

    def test_same_height_warp_is_seen_by_its_horizontal_move(self) -> None:
        self.jump_and_warp(6, 0, dx=2000, floor=FLOOR)
        self.assertEqual(len(self.p1.velocity_calls), self.calls_before)
        self.assertEqual(self.events("LIGHTWEIGHT_JUMP"), [], "a warped jump is no #121 measurement")

    def test_jump_after_a_warp_landing_is_boosted_again(self) -> None:
        self.jump_and_warp(6, -300, floor=FLOOR - 300)
        self.take_off()
        self.assertAlmostEqual(self.fly(), TARGET_3X, delta=4)


class TestZombieHeads(MovementBase):
    """A zombie's or teammate's head stops a fall but is never a floor, so it never boosts a jump."""

    HEAD = FLOOR + 72

    def setUp(self) -> None:
        super().setUp()
        self.zombie.set_field("origin", GscArray([0, 0, FLOOR]))
        self.gsc.bullet_trace_fn = lambda start, end: {"fraction": 1.0, "position": end}

    def on_head(self, z: float = HEAD) -> bool:
        return bool(self.gsc.call(PERKS_MOD, "bz_lightweight_on_head", self.p1, GscArray([0.0, 0.0, z])))

    def test_standing_on_a_zombie_with_no_world_floor_is_on_a_head(self) -> None:
        self.assertTrue(self.on_head())

    def test_jumping_off_a_head_is_not_boosted(self) -> None:
        self.take_off()
        for _ in range(16):
            self.tick()
            self.physics()
        self.z, self.vz, self.p1.on_ground = self.HEAD, 0.0, True
        for _ in range(3):
            self.tick()
        calls = len(self.p1.velocity_calls)
        self.p1.on_ground = False
        self.vz = 250.0
        self.fly()
        self.assertEqual(len(self.p1.velocity_calls), calls)

    def test_jumping_off_a_head_within_the_boost_window_is_not_boosted(self) -> None:
        self.tick()
        self.z, self.vz, self.p1.on_ground = self.HEAD - 30, 0.0, True
        self.tick()
        self.p1.on_ground = False
        self.vz = 250.0
        self.fly()
        self.assertEqual(self.p1.velocity_calls, [])

    def test_real_floor_above_a_zombie_is_still_a_floor(self) -> None:
        self.gsc.bullet_trace_fn = lambda start, end: {"fraction": 0.4, "position": end}
        self.assertFalse(self.on_head())

    def test_zombie_beside_or_level_with_the_player_is_not_underfoot(self) -> None:
        for origin in ((60, 0, FLOOR), (0, 0, FLOOR + 72), (0, 0, FLOOR - 60)):
            with self.subTest(origin=origin):
                self.zombie.set_field("origin", GscArray(list(origin)))
                self.assertFalse(self.on_head())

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
                self.assertAlmostEqual(self.fly(), TARGET_3X, delta=3)

    def test_floor_edge_out_of_the_hull_does_not_hide_a_head(self) -> None:
        # Floor 20u away from the centre: the player stands on the zombie only.
        self.gsc.bullet_trace_fn = lambda start, end: {"fraction": 0.4 if start[0] >= 20 else 1.0, "position": end}
        self.assertTrue(self.on_head())

    def test_teammate_head_is_not_a_floor_and_a_teammate_beside_is_not_underfoot(self) -> None:
        self.zombie.set_field("origin", GscArray([900, 0, FLOOR]))
        mate = ClassFakeEntity("PlayerTwo", ent_num=1, origin=(0, 0, FLOOR))
        self.gsc.players.append(mate)
        self.assertTrue(self.on_head())
        mate.set_origin(60, 0, FLOOR)
        self.assertFalse(self.on_head())

    def test_off_centre_head_is_still_underfoot(self) -> None:
        self.zombie.set_field("origin", GscArray([30, 25, FLOOR]))
        self.assertTrue(self.on_head())

    def test_dead_zombie_is_not_underfoot(self) -> None:
        self.zombie.set_field("health", 0)
        self.assertFalse(self.on_head())


class TestLightweightGates(MovementBase):
    """The jump needs the perk at Tier II, in a session with Base Zombies perks on, and a live player."""

    def jump_calls(self) -> int:
        self.take_off()
        self.fly()
        return len(self.p1.velocity_calls)

    def test_tier_one_alone_has_no_jump(self) -> None:
        self.setUp()
        self.p1.set_field("bz_perks_t2", GscArray())
        self.assertEqual(self.jump_calls(), 0)

    def test_tier_two_jumps(self) -> None:
        self.assertGreater(self.jump_calls(), 0)

    def test_losing_the_perk_on_down_ends_the_jump_and_the_air_state(self) -> None:
        self.take_off()
        self.tick()
        self.assertTrue(self.p1.get_field("bz_lw_in_air"))
        self.gsc.call(HOOKS_MOD, "bz_on_player_downed", self.p1)
        self.assertFalse(self.p1.get_field("bz_lw_in_air"))
        calls = len(self.p1.velocity_calls)
        self.setUp_after_down = True
        self.p1.on_ground = False
        self.vz = 250.0
        self.tick()
        self.assertEqual(len(self.p1.velocity_calls), calls)

    def test_perks_gate_off_means_no_jump(self) -> None:
        self.dvars.set("bz_perks_enabled", "0")
        self.assertEqual(self.jump_calls(), 0)

    def test_a_downed_or_dead_player_is_never_boosted(self) -> None:
        self.p1.set_field("is_in_laststand", True)
        self.assertEqual(self.jump_calls(), 0)


if __name__ == "__main__":
    unittest.main()
