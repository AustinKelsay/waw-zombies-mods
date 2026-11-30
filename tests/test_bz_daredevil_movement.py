"""Daredevil ground pound and 4x jump contracts (#120, #121).

Runs the real GSC movement tick against a small 0.05 s jump integrator (stock gravity 800, stock
250 u/s launch). The integrator is a worked-example model, not the engine: live height is only
proven by ``tests/scenarios/daredevil_jump_slam.py``.
"""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from tests.gsc_runtime import FakeDvarStore, GscArray, GscRuntime, UNDEFINED
from tests.waw_sim.domains.classes import BzClassesRuntime, ClassFakeEntity

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
CLASSES_MOD = "maps\\_bz_classes"
HOOKS_MOD = "maps\\_bz_hooks"
RULES_MOD = "maps\\_bz_rules"

FLOOR = 64.0
GRAVITY = 800.0
TARGET_4X = 156  # 4 x the 39u stock jump
TICK_MS = 50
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
        self.assertEqual(edge("stand", "prone", False, False), "prone")
        self.assertEqual(edge("crouch", "prone", False, False), "prone")
        self.assertEqual(edge("stand", "stand", False, True), "melee")
        self.assertEqual(edge("stand", "crouch", False, True), "melee")
        for quiet in (
            ("stand", "stand", False, False), ("stand", "stand", True, True), ("stand", "stand", True, False),
            ("crouch", "crouch", False, False), ("prone", "crouch", False, False), ("crouch", "stand", False, False),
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
        self.z = FLOOR
        self.floor = FLOOR
        self.trace: list[float] = []

    def buy(self, class_id: str) -> None:
        self.gsc.call(HOOKS_MOD, "bz_on_menu_response", self.p1, "bz_station_class", f"buy_class:{class_id}")

    def tick(self) -> None:
        self.p1.set_origin(0, 0, self.z)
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

    def test_corrections_are_bounded_and_never_overshoot(self) -> None:
        def starve(_i: int) -> None:
            if self.vz > 60.0:
                self.vz = 60.0

        self.take_off()
        apex = self.fly(on_tick=starve)
        self.assertLessEqual(apex, TARGET_4X + 4)
        self.assertLessEqual(len(self.p1.velocity_calls), 6)  # 1 boost + at most 5 corrections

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
        for kind in ("crouch", "prone", "melee"):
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
        for kind in ("crouch", "prone", "melee"):
            with self.subTest(kind=kind):
                self.setUp()
                self.press(kind)
                self.take_off()
                self.fly()
                self.assertEqual(self.events("DAREDEVIL_POUND"), [])
                self.assertEqual(self.events("DAREDEVIL_SLAM"), [])

    def test_grounded_presses_and_standing_up_midair_do_nothing(self) -> None:
        self.tick()
        for kind in ("crouch", "prone", "melee"):
            self.press(kind)
            self.tick()
            self.release()
            self.tick()
        self.p1.stance = "crouch"
        self.take_off()
        self.fly(on_tick=lambda i: setattr(self.p1, "stance", "stand") if i == 3 else None)
        self.assertEqual(self.events("DAREDEVIL_POUND"), [])

    def test_portal_use_melee_chord_does_not_pound(self) -> None:
        """USE + MELEE throws the Portal Grenade; releasing USE first must not turn it into a pound."""

        def act(i: int) -> None:
            self.p1.use_pressed = 4 <= i < 8
            self.p1.melee_pressed = 6 <= i < 12

        self.take_off()
        self.fly(on_tick=act)
        self.assertEqual(self.events("DAREDEVIL_POUND"), [])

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
        for part in ("4x jump", "ground pound", "crouch", "prone", "melee", "ledge", "Sprint Burst",
                     "5x headshot", "Slip-Through"):
            self.assertIn(part, desc)
        self.assertNotIn("3x", desc)
        # The old 173-character text filled its 254x100 box; stay close to that.
        self.assertLessEqual(len(desc), 200)


if __name__ == "__main__":
    unittest.main()
