"""Sprint-to-crouch Slide contracts (#169).

Runs the real slide tick in ``_bz_hooks.gsc`` on a fake player whose stance, ground state and
velocity the test sets each 0.05 s tick. Speeds are worked-example literals from the rig's measured
movement (walking 170-195 u/s, sprinting about 250-265 u/s); the engine's own movement is only
proven live by ``tests/scenarios/slide_sprint_crouch.py`` and ``slide_jump.py`` (#391).
"""

from __future__ import annotations

import unittest
from pathlib import Path

from tests.gsc_runtime import UNDEFINED, FakeDvarStore, GscArray, GscRuntime
from tests.waw_sim.domains.classes import BzClassesRuntime, ClassFakeEntity

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
HOOKS_MOD = "maps\\_bz_hooks"
RULES_MOD = "maps\\_bz_rules"
TICK_MS = 50

SPRINT = 258.0
WALK = 185.0


class TestSlideRules(unittest.TestCase):
    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def rule(self, name: str, *args):
        return self.gsc.call(RULES_MOD, name, *args)

    def test_multiplier_decays_linearly_from_start_to_one(self) -> None:
        self.assertAlmostEqual(self.rule("bz_calc_slide_mult", 0), 3.0)
        self.assertAlmostEqual(self.rule("bz_calc_slide_mult", 450), 2.0)
        self.assertAlmostEqual(self.rule("bz_calc_slide_mult", 900), 1.0)
        self.assertAlmostEqual(self.rule("bz_calc_slide_mult", 5000), 1.0)
        self.assertAlmostEqual(self.rule("bz_calc_slide_mult", -10), 3.0)

    def test_a_grounded_stand_up_is_the_jump_and_every_other_exit_keeps_its_reason(self) -> None:
        # WaW stands a crouched player up on Jump (#391): on the ground, crouch -> stand is the jump.
        self.assertEqual(self.rule("bz_slide_end_reason", True, "stand", 300, 250.0), "jump")
        self.assertEqual(self.rule("bz_slide_end_reason", True, "stand", 50, 5.0), "jump")
        self.assertEqual(self.rule("bz_slide_end_reason", False, "stand", 300, 250.0), "airborne")
        self.assertEqual(self.rule("bz_slide_end_reason", False, "crouch", 300, 250.0), "airborne")
        self.assertEqual(self.rule("bz_slide_end_reason", True, "prone", 300, 250.0), "stance")
        self.assertEqual(self.rule("bz_slide_end_reason", True, "crouch", 900, 250.0), "done")
        self.assertEqual(self.rule("bz_slide_end_reason", True, "crouch", 250, 10.0), "blocked")
        self.assertIs(self.rule("bz_slide_end_reason", True, "crouch", 150, 10.0), UNDEFINED)
        self.assertIs(self.rule("bz_slide_end_reason", True, "crouch", 850, 250.0), UNDEFINED)

    def test_slide_jump_launches_at_the_stock_jump_speed(self) -> None:
        # sqrt(2 x 800 x 39) = 249.8 u/s: the stock 39u apex. Unknown gravity falls back to 800.
        self.assertAlmostEqual(self.rule("bz_calc_slide_jump_vz", 800), 249.8, delta=0.1)
        self.assertAlmostEqual(self.rule("bz_calc_slide_jump_vz", 0), 249.8, delta=0.1)
        self.assertAlmostEqual(self.rule("bz_calc_slide_jump_vz", 400), 176.6, delta=0.1)

    def test_sprint_speed_sits_between_measured_walk_and_sprint(self) -> None:
        self.assertFalse(self.rule("bz_slide_is_sprint_speed", 195.0, 1.0))
        self.assertTrue(self.rule("bz_slide_is_sprint_speed", 250.0, 1.0))
        # A heavy weapon's sprint (0.85 x 258 = 219) still counts.
        self.assertTrue(self.rule("bz_slide_is_sprint_speed", 219.0, 1.0))

    def test_sprint_speed_scales_up_with_a_faster_player_only(self) -> None:
        # 1.3x composed scale: walking 1.3 x 185 = 240 is not a sprint, 1.3 x 258 = 335 is.
        self.assertFalse(self.rule("bz_slide_is_sprint_speed", 240.0, 1.3))
        self.assertTrue(self.rule("bz_slide_is_sprint_speed", 335.0, 1.3))
        # A slowed player keeps the stock threshold.
        self.assertTrue(self.rule("bz_slide_is_sprint_speed", 215.0, 0.8))


class SlideBase(unittest.TestCase):
    gates = ("bz_enabled", "bz_perks_enabled", "bz_classes_enabled", "bz_pap_enabled")

    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = BzClassesRuntime(MOD_ROOT, self.dvars)
        self.p1 = self.make_player("PlayerOne", 0)
        for gate in self.gates:
            self.dvars.set(gate, "1")
        self.gsc.call(HOOKS_MOD, "bz_pre_init")
        self.gsc.call(HOOKS_MOD, "bz_init")
        self.gsc.sim_time_ms = 10000

    def make_player(self, name: str, ent_num: int) -> ClassFakeEntity:
        p = ClassFakeEntity(name, ent_num=ent_num, origin=(0, 0, 64))
        p.set_field("angles", GscArray([0.0, 0.0, 0.0]))
        self.gsc.players.append(p)
        return p

    def tick(self, player=None, *, stance: str = "stand", speed: float = 0.0, ground: bool = True,
             advance: bool = True):
        p = player or self.p1
        p.stance = stance
        p.on_ground = ground
        p.set_velocity(speed, 0.0, 0.0)
        result = self.gsc.call(HOOKS_MOD, "bz_slide_tick", p)
        if advance:
            self.gsc.sim_time_ms += TICK_MS
        return None if result is UNDEFINED else result

    def sprint_then_crouch(self, player=None, *, speed: float = SPRINT):
        self.tick(player, stance="stand", speed=speed)
        self.tick(player, stance="stand", speed=speed)
        return self.tick(player, stance="crouch", speed=speed * 0.8)

    def events(self, kind: str) -> list[str]:
        return [e for e in self.gsc.emitted_events if f"|{kind}|" in e]

    def applied_scale(self, player=None) -> float:
        return (player or self.p1).speed_scale_calls[-1]


class TestSlideStarts(SlideBase):
    def test_crouch_from_a_grounded_sprint_starts_one_slide(self) -> None:
        self.assertEqual(self.sprint_then_crouch(), "start")
        # The first slide tick writes the sprint's velocity back once, 1.1x.
        self.assertEqual(len(self.p1.velocity_calls), 1)
        self.assertAlmostEqual(self.p1.velocity_calls[0][0], SPRINT * 1.1, places=3)
        self.assertAlmostEqual(self.applied_scale(), 3.0)
        starts = self.events("SLIDE_START")
        self.assertEqual(len(starts), 1)
        self.assertIn("speed=258", starts[0])

    def test_crouch_from_a_walk_or_standstill_is_ordinary(self) -> None:
        self.tick(stance="stand", speed=WALK)
        self.assertIsNone(self.tick(stance="crouch", speed=WALK * 0.8))
        self.tick(stance="stand", speed=0.0)
        self.assertIsNone(self.tick(stance="crouch", speed=0.0))
        self.assertEqual(self.p1.velocity_calls, [])
        self.assertEqual(self.events("SLIDE_START"), [])

    def test_crouch_in_midair_is_ordinary(self) -> None:
        self.tick(stance="stand", speed=SPRINT, ground=False)
        self.assertIsNone(self.tick(stance="crouch", speed=SPRINT, ground=False))
        self.assertEqual(self.events("SLIDE_START"), [])

    def test_landing_crouched_does_not_reuse_air_speed_as_a_sprint(self) -> None:
        self.tick(speed=SPRINT)
        self.tick(speed=300.0, ground=False)
        self.assertIsNone(self.tick(stance="crouch", speed=100.0))
        self.assertEqual(self.p1.velocity_calls, [])
        self.assertEqual(self.events("SLIDE_START"), [])
        self.assertEqual(self.sprint_then_crouch(), "start")

    def test_prone_from_a_sprint_is_ordinary(self) -> None:
        self.tick(stance="stand", speed=SPRINT)
        self.assertIsNone(self.tick(stance="prone", speed=SPRINT))
        self.assertEqual(self.events("SLIDE_START"), [])


class TestSlideEnds(SlideBase):
    def test_slide_decays_then_hands_back_ordinary_crouch(self) -> None:
        self.sprint_then_crouch()
        results = [self.tick(stance="crouch", speed=200.0) for _ in range(18)]
        self.assertEqual(results[:17], ["slide"] * 17)
        self.assertEqual(results[17], "done")
        self.assertAlmostEqual(self.applied_scale(), 1.0)
        self.assertIn("reason=done", self.events("SLIDE_END")[0])
        # Holding crouch afterwards never starts another slide.
        for _ in range(20):
            self.assertIsNone(self.tick(stance="crouch", speed=120.0))
        self.assertEqual(len(self.events("SLIDE_START")), 1)

    def test_scale_falls_tick_by_tick(self) -> None:
        self.sprint_then_crouch()
        scales = []
        for _ in range(6):
            self.tick(stance="crouch", speed=220.0)
            scales.append(self.applied_scale())
        self.assertEqual(scales, sorted(scales, reverse=True))
        self.assertLess(scales[-1], 3.0)
        self.assertGreater(scales[-1], 1.0)

    def test_obstruction_ends_the_slide_after_the_grace_window(self) -> None:
        self.sprint_then_crouch()
        # Inside the 200 ms grace a stopped player keeps sliding (the kick has not landed yet).
        self.assertEqual(self.tick(stance="crouch", speed=10.0), "slide")
        self.assertEqual(self.tick(stance="crouch", speed=10.0), "slide")
        self.assertEqual(self.tick(stance="crouch", speed=10.0), "slide")
        self.assertEqual(self.tick(stance="crouch", speed=10.0), "blocked")
        self.assertAlmostEqual(self.applied_scale(), 1.0)

    def test_leaving_the_ground_ends_the_slide(self) -> None:
        self.sprint_then_crouch()
        self.assertEqual(self.tick(stance="crouch", speed=250.0, ground=False), "airborne")
        self.assertAlmostEqual(self.applied_scale(), 1.0)

    def test_going_prone_ends_the_slide_without_a_jump(self) -> None:
        self.sprint_then_crouch()
        self.assertEqual(self.tick(stance="prone", speed=250.0), "stance")
        self.assertAlmostEqual(self.applied_scale(), 1.0)
        self.assertEqual(len(self.p1.velocity_calls), 1)  # the kick only
        self.assertEqual(self.events("SLIDE_JUMP"), [])

    def test_going_down_ends_the_slide_and_revive_moves_normally(self) -> None:
        self.sprint_then_crouch()
        self.p1.set_field("revivetrigger", self.p1)
        self.assertEqual(self.tick(stance="prone", speed=0.0), "downed")
        self.assertAlmostEqual(self.applied_scale(), 1.0)
        self.assertIn("reason=downed", self.events("SLIDE_END")[0])
        self.p1.set_field("revivetrigger", UNDEFINED)
        self.gsc.sim_time_ms += 2000
        # Revived: crouching from the revive stance is ordinary, a fresh sprint slides again.
        self.assertIsNone(self.tick(stance="crouch", speed=0.0))
        self.assertEqual(self.sprint_then_crouch(), "start")

    def test_a_new_slide_waits_for_the_cooldown(self) -> None:
        self.sprint_then_crouch()
        self.assertEqual(self.tick(stance="stand", speed=SPRINT), "jump")
        # 50 ms after the end: still cooling down.
        self.assertIsNone(self.tick(stance="crouch", speed=SPRINT))
        self.gsc.sim_time_ms += 500
        self.assertEqual(self.sprint_then_crouch(), "start")


class TestSlideJump(SlideBase):
    """One jump press mid-slide (#391): WaW stands the player up, the slide turns that into a jump."""

    def launch(self):
        return self.p1.velocity_calls[-1]

    def test_one_jump_press_launches_with_the_slides_flat_velocity(self) -> None:
        self.sprint_then_crouch()
        for _ in range(5):
            self.assertEqual(self.tick(stance="crouch", speed=300.0), "slide")
        # The stand-up tick's own speed (the slide multiplier on a standing move) is not the slide's.
        self.assertEqual(self.tick(stance="stand", speed=420.0), "jump")
        self.assertEqual(len(self.p1.velocity_calls), 2)  # the kick, then the jump
        vx, vy, vz = self.launch()
        self.assertAlmostEqual(vx, 300.0, places=3)
        self.assertAlmostEqual(vy, 0.0, places=3)
        self.assertAlmostEqual(vz, 249.8, delta=0.1)
        self.assertAlmostEqual(self.applied_scale(), 1.0)
        ends = self.events("SLIDE_END")
        self.assertEqual(len(ends), 1)
        self.assertIn("reason=jump", ends[0])
        self.assertIn("ms=300", ends[0])
        jumps = self.events("SLIDE_JUMP")
        self.assertEqual(len(jumps), 1)
        for field in ("player=PlayerOne", "vz=249", "speed=300", "ms=300"):
            self.assertIn(field, jumps[0])

    def test_a_jump_on_the_first_tick_keeps_the_kicked_sprint(self) -> None:
        self.sprint_then_crouch()
        self.assertEqual(self.tick(stance="stand", speed=150.0), "jump")
        vx, _, vz = self.launch()
        self.assertAlmostEqual(vx, SPRINT * 1.1, places=3)
        self.assertAlmostEqual(vz, 249.8, delta=0.1)
        self.assertIn("speed=283", self.events("SLIDE_JUMP")[0])

    def test_the_jump_keeps_the_slides_direction(self) -> None:
        self.sprint_then_crouch()
        self.p1.stance = "crouch"
        self.p1.set_velocity(-120.0, 160.0, 0.0)
        self.assertEqual(self.gsc.call(HOOKS_MOD, "bz_slide_tick", self.p1), "slide")
        self.gsc.sim_time_ms += TICK_MS
        self.assertEqual(self.tick(stance="stand", speed=90.0), "jump")
        vx, vy, _ = self.launch()
        self.assertAlmostEqual(vx, -120.0, places=3)
        self.assertAlmostEqual(vy, 160.0, places=3)
        self.assertIn("speed=200", self.events("SLIDE_JUMP")[0])

    def test_the_launch_follows_the_servers_gravity(self) -> None:
        self.dvars.set("g_gravity", "400")
        self.sprint_then_crouch()
        self.tick(stance="stand", speed=250.0)
        self.assertAlmostEqual(self.launch()[2], 176.6, delta=0.1)

    def test_no_launch_outside_an_active_slide(self) -> None:
        # A walk crouch, then standing up: an ordinary stand.
        self.tick(stance="stand", speed=WALK)
        self.tick(stance="crouch", speed=WALK * 0.8)
        self.assertIsNone(self.tick(stance="stand", speed=WALK))
        # A finished slide, then standing up.
        self.sprint_then_crouch()
        for _ in range(18):
            self.tick(stance="crouch", speed=200.0)
        self.assertIn("reason=done", self.events("SLIDE_END")[-1])
        self.assertIsNone(self.tick(stance="stand", speed=150.0))
        # A slide that hit a wall, then standing up.
        self.gsc.sim_time_ms += 1000
        self.sprint_then_crouch()
        for _ in range(4):
            self.tick(stance="crouch", speed=10.0)
        self.assertIn("reason=blocked", self.events("SLIDE_END")[-1])
        self.assertIsNone(self.tick(stance="stand", speed=0.0))
        self.assertEqual(len(self.p1.velocity_calls), 2)  # the two kicks only
        self.assertEqual(self.events("SLIDE_JUMP"), [])

    def test_a_stand_in_the_air_is_not_a_second_jump(self) -> None:
        self.sprint_then_crouch()
        self.assertEqual(self.tick(stance="stand", speed=250.0, ground=False), "airborne")
        self.assertEqual(len(self.p1.velocity_calls), 1)
        self.assertEqual(self.events("SLIDE_JUMP"), [])

    def test_a_downed_or_gated_player_never_jumps(self) -> None:
        self.sprint_then_crouch()
        self.p1.set_field("revivetrigger", self.p1)
        self.assertEqual(self.tick(stance="stand", speed=250.0), "downed")
        self.p1.set_field("revivetrigger", UNDEFINED)
        self.gsc.sim_time_ms += 1000
        self.sprint_then_crouch()
        self.dvars.set("bz_slide_enabled", "0")
        self.assertEqual(self.tick(stance="stand", speed=250.0), "gate")
        self.assertEqual(len(self.p1.velocity_calls), 2)  # the two kicks only
        self.assertEqual(self.events("SLIDE_JUMP"), [])

    def test_a_new_slide_after_a_slide_jump_waits_for_the_cooldown(self) -> None:
        self.sprint_then_crouch()
        self.assertEqual(self.tick(stance="stand", speed=250.0), "jump")
        self.tick(stance="stand", speed=SPRINT, ground=False)
        self.assertIsNone(self.tick(stance="crouch", speed=SPRINT))
        self.gsc.sim_time_ms += 500
        self.assertEqual(self.sprint_then_crouch(), "start")

    def test_landing_into_a_crouch_slides_again_once_cooled_down(self) -> None:
        self.sprint_then_crouch()
        self.tick(stance="stand", speed=300.0)
        for _ in range(12):
            self.tick(stance="stand", speed=300.0, ground=False)
        self.tick(stance="stand", speed=300.0)
        self.assertEqual(self.tick(stance="crouch", speed=280.0), "start")
        self.assertAlmostEqual(self.applied_scale(), 3.0)

    def test_coop_players_jump_out_of_their_own_slides(self) -> None:
        p2 = self.make_player("PlayerTwo", 1)
        self.sprint_then_crouch()
        self.tick(p2, stance="stand", speed=WALK, advance=False)
        self.tick(p2, stance="crouch", speed=WALK * 0.8, advance=False)
        self.assertIsNone(self.tick(p2, stance="stand", speed=WALK, advance=False))
        self.assertEqual(self.tick(stance="stand", speed=250.0), "jump")
        self.assertEqual(p2.velocity_calls, [])
        self.assertIn("player=PlayerOne", self.events("SLIDE_JUMP")[0])


class TestSlideComposes(SlideBase):
    def test_composed_speed_bonus_rides_under_the_slide(self) -> None:
        self.gsc.call(HOOKS_MOD, "bz_set_speed_modifier", self.p1, "test_burst", 1.1)
        self.gsc.call(HOOKS_MOD, "bz_recompute_player_speed", self.p1)
        # 1.1x: a 1.1 x 195 = 215 walk is not a sprint (threshold 231), 1.1 x 258 = 284 is.
        self.assertIsNone(self.sprint_then_crouch(speed=215.0))
        self.gsc.sim_time_ms += 1000
        self.assertEqual(self.sprint_then_crouch(speed=284.0), "start")
        self.assertAlmostEqual(self.applied_scale(), 1.1 * 3.0)
        for _ in range(18):
            self.tick(stance="crouch", speed=200.0)
        self.assertAlmostEqual(self.applied_scale(), 1.1)

    def test_slide_scale_is_capped(self) -> None:
        self.gsc.call(HOOKS_MOD, "bz_set_speed_modifier", self.p1, "test_burst", 1.5)
        self.gsc.call(HOOKS_MOD, "bz_recompute_player_speed", self.p1)
        self.assertEqual(self.sprint_then_crouch(speed=390.0), "start")
        self.assertAlmostEqual(self.applied_scale(), 3.6)

    def test_coop_players_slide_independently(self) -> None:
        p2 = self.make_player("PlayerTwo", 1)
        self.tick(p2, stance="stand", speed=WALK, advance=False)
        self.assertEqual(self.sprint_then_crouch(), "start")
        p2_calls = len(p2.speed_scale_calls)
        self.tick(p2, stance="stand", speed=WALK, advance=False)
        self.tick(stance="crouch", speed=220.0)
        self.assertEqual(len(p2.speed_scale_calls), p2_calls)
        self.assertEqual(self.sprint_then_crouch(p2), "start")
        self.assertIn("player=PlayerTwo", self.events("SLIDE_START")[-1])


class TestSlideGates(SlideBase):
    def test_forced_stand_during_control_handoff_cannot_launch_a_jump(self) -> None:
        for owner, field, value, reason in (
            (self.gsc.level, "coop_held", True, "locked"),
            (self.gsc.level, "gauntlet_stage_clearing", True, "locked"),
            (self.p1, "teleport_origin", GscArray([12, 20, 64]), "locked"),
            (self.p1, "reviveProgressBar", True, "locked"),
            (self.p1, "in_last_stand", True, "downed"),
            (self.p1, "sessionstate", "spectator", "downed"),
            (self.p1, "is_zombie", True, "downed"),
        ):
            with self.subTest(field=field):
                self.gsc.sim_time_ms += 2000
                self.assertEqual(self.sprint_then_crouch(), "start")
                kicks = len(self.p1.velocity_calls)
                owner.set_field(field, value)
                result = self.tick(stance="stand", speed=SPRINT)
                self.gsc.sim_time_ms += 2000
                self.tick(speed=SPRINT)
                owner.set_field(field, UNDEFINED)
                self.assertEqual(result, reason)
                self.assertFalse(self.p1.bz_slide_active)
                self.assertAlmostEqual(self.applied_scale(), 1.0)
                self.assertEqual(len(self.p1.velocity_calls), kicks)
                self.assertEqual(self.events("SLIDE_JUMP"), [])
                self.assertIsNone(self.tick(stance="crouch", speed=SPRINT))

    def test_menu_only_blocks_the_player_who_opened_it(self) -> None:
        guest = self.make_player("PlayerTwo", 1)
        self.p1.set_field("coop_menu", True)
        self.assertIsNone(self.sprint_then_crouch())
        self.assertEqual(self.sprint_then_crouch(guest), "start")
        self.p1.set_field("coop_menu", False)
        self.assertEqual(self.sprint_then_crouch(), "start")

    def test_disabling_the_gate_restores_stock_and_ends_a_slide(self) -> None:
        self.sprint_then_crouch()
        self.dvars.set("bz_slide_enabled", "0")
        self.assertEqual(self.tick(stance="crouch", speed=220.0), "gate")
        self.assertAlmostEqual(self.applied_scale(), 1.0)
        self.gsc.sim_time_ms += 1000
        self.assertIsNone(self.sprint_then_crouch())
        self.assertEqual(len(self.events("SLIDE_START")), 1)

    def test_classic_mode_never_slides(self) -> None:
        self.dvars.set("bz_enabled", "0")
        self.assertIsNone(self.sprint_then_crouch())
        self.assertEqual(self.p1.velocity_calls, [])
        self.assertEqual(self.p1.speed_scale_calls, [])
        self.assertEqual(self.events("SLIDE_START"), [])


class TestSlideGauntlet(SlideBase):
    gates = ("gauntlet_enabled",)

    def test_gauntlet_slides_with_the_enhancements_coupled(self) -> None:
        self.assertEqual(self.sprint_then_crouch(), "start")


class TestSlideWiring(unittest.TestCase):
    def test_every_connected_player_runs_the_slide_loop(self) -> None:
        source = (MOD_ROOT / "maps" / "_bz_hooks.gsc").read_text(encoding="ascii")
        connect = source.split("\nbz_on_player_connect( player )", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("player thread bz_slide_loop();", connect)


if __name__ == "__main__":
    unittest.main()
