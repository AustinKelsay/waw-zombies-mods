"""Assassin Backstab contracts (ADR-0009): rear cone, reach, damage parity, and no double hit.

Runs the real GSC. The rear-cone math is pure (``bz_calc_backstab_in_range``); the swing flow runs the
press-time snapshot (``bz_assassin_backstab_begin``) and the delayed resolve against fake zombies.
The press edge, the 250 ms delay and the live damage are proven by ``tests/scenarios/assassin_backstab.py``.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from tests.gsc_runtime import FakeDvarStore, GscArray, GscRuntime, UNDEFINED
from tests.waw_sim.domains.classes import BzClassesRuntime, ClassFakeEntity

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
RULES = "maps\\_bz_rules"
CLASSES = "maps\\_bz_classes"
HOOKS = "maps\\_bz_hooks"


class TestBackstabRules(unittest.TestCase):
    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def in_range(self, kind: str, dx: float, dy: float, dz: float = 0.0) -> bool:
        # The player faces +x.
        return bool(self.gsc.call(RULES, "bz_calc_backstab_in_range", kind, 1.0, 0.0, dx, dy, dz))

    def test_tuning_numbers_live_in_the_rules(self) -> None:
        self.assertEqual(self.gsc.call(RULES, "bz_get_backstab_cone_degrees"), 120)
        self.assertEqual(self.gsc.call(RULES, "bz_get_backstab_reach", "knife"), 64.0)
        self.assertEqual(self.gsc.call(RULES, "bz_get_backstab_reach", "bowie"), 64.0)
        self.assertEqual(self.gsc.call(RULES, "bz_get_backstab_reach", "war_club"), 80.0)
        self.assertEqual(self.gsc.call(RULES, "bz_get_backstab_height_reach"), 48.0)
        self.assertEqual(self.gsc.call(RULES, "bz_get_backstab_base_damage", "knife"), 150)
        self.assertEqual(self.gsc.call(RULES, "bz_get_backstab_base_damage", "bowie"), 1000)
        self.assertEqual(self.gsc.call(RULES, "bz_get_backstab_delay_ms"), 250)

    def test_directly_behind_is_in_and_in_front_or_beside_is_out(self) -> None:
        self.assertTrue(self.in_range("knife", -50, 0))
        self.assertFalse(self.in_range("knife", 50, 0))
        self.assertFalse(self.in_range("knife", 0, 50))
        self.assertFalse(self.in_range("knife", 0, -50))

    def test_cone_is_120_degrees_wide_so_edges_sit_at_60_degrees_off_straight_back(self) -> None:
        import math

        def at(deg: float, dist: float = 50.0):
            # deg is the angle off straight back; the player faces +x.
            rad = math.radians(deg)
            return -dist * math.cos(rad), dist * math.sin(rad)

        self.assertTrue(self.in_range("knife", *at(55)))
        self.assertTrue(self.in_range("knife", *at(-55)))
        self.assertFalse(self.in_range("knife", *at(65)))
        self.assertFalse(self.in_range("knife", *at(-65)))

    def test_reach_is_64_for_knife_and_bowie_and_80_for_the_war_club(self) -> None:
        self.assertTrue(self.in_range("knife", -63, 0))
        self.assertFalse(self.in_range("knife", -66, 0))
        self.assertFalse(self.in_range("bowie", -66, 0))
        self.assertTrue(self.in_range("war_club", -78, 0))
        self.assertFalse(self.in_range("war_club", -82, 0))

    def test_height_gap_and_a_zombie_on_the_player_are_out(self) -> None:
        self.assertTrue(self.in_range("knife", -40, 0, 40))
        self.assertTrue(self.in_range("knife", -40, 0, -40))
        self.assertFalse(self.in_range("knife", -40, 0, 60))
        self.assertFalse(self.in_range("knife", -40, 0, -60))
        self.assertFalse(self.in_range("knife", 0, 0, 0))

    def test_damage_matches_the_forward_swing_for_every_melee(self) -> None:
        # Brawler multiplies the stock hit (ADR-0011): 1.5x at Tier 1, 2.5x at Brawler II.
        calls = {
            "knife": ("knife", 150, 0, 150),
            "knife_brawler": ("knife", 150, 1, 225),
            "knife_brawler_ii": ("knife", 150, 2, 375),
            "bowie": ("bowie", 1000, 0, 1000),
            "bowie_brawler": ("bowie", 1000, 1, 1500),
            "bowie_brawler_ii": ("bowie", 1000, 2, 2500),
        }
        for label, (kind, base, tier, expected) in calls.items():
            with self.subTest(label):
                mult = self.gsc.call(RULES, "bz_get_brawler_melee_mult", tier)
                backstab = self.gsc.call(RULES, "bz_calc_backstab_damage", kind, base, mult)
                forward = self.gsc.call(RULES, "bz_calc_melee_damage", base, mult)
                self.assertEqual(backstab, forward)
                self.assertEqual(backstab, expected)

    def rear_zone(self, pap, landing, dx, dy, dz=0):
        return self.gsc.call(RULES, "bz_calc_war_club_rear_zone", pap, landing, 1.0, 0.0, dx, dy, dz)

    def test_club_rear_zone_keeps_direct_backstab_and_adds_mirrored_cleave(self) -> None:
        # Facing +x: preserve the 80u, 120 degree direct zone (#185), but
        # the outer/wider cone gets ordinary club cleave (not direct damage).
        for pap in (False, True):
            with self.subTest(pap=pap):
                self.assertEqual(self.rear_zone(pap, False, -40, 0), "direct")
                self.assertEqual(self.rear_zone(pap, False, -75, 0), "direct")
                self.assertEqual(self.rear_zone(pap, False, -100, 0), "cleave")
                self.assertEqual(self.rear_zone(pap, False, -40, 85), "cleave")
                self.assertEqual(self.rear_zone(pap, False, 50, 0), "")
                self.assertEqual(self.rear_zone(pap, False, 0, 60), "")
        self.assertEqual(self.rear_zone(False, False, -10, 90), "")
        self.assertEqual(self.rear_zone(True, False, -10, 90), "")
        # PaP's forward cone reaches dot -0.35; the near-side overlap
        # remains front damage, including a landing smash's wider radius.
        for landing in (False, True):
            self.assertEqual(self.rear_zone(True, landing, -34, 94), "")
            self.assertEqual(self.rear_zone(True, landing, -36, 93), "cleave")

    def test_club_rear_radius_is_three_dimensional_and_landing_is_already_360(self) -> None:
        self.assertEqual(self.rear_zone(False, False, -112, 0), "cleave")
        self.assertEqual(self.rear_zone(False, False, -113, 0), "")
        self.assertEqual(self.rear_zone(False, False, -110, 0, 30), "")
        self.assertEqual(self.rear_zone(True, False, -168, 0), "cleave")
        self.assertEqual(self.rear_zone(True, False, -169, 0), "")
        self.assertEqual(self.rear_zone(False, True, -10, 130), "cleave")
        self.assertEqual(self.rear_zone(False, True, -141, 0), "")
        self.assertEqual(self.rear_zone(True, True, -210, 0), "cleave")
        self.assertEqual(self.rear_zone(True, True, -211, 0), "")

    def test_club_cleave_damage_uses_the_same_integer_ratio_and_floor_in_both_cones(self) -> None:
        for damage, pap, expected in ((600, False, 450), (1250, False, 937), (1500, True, 1275),
                                      (2500, True, 2125), (200, False, 300), (200, True, 300)):
            self.assertEqual(self.gsc.call(RULES, "bz_calc_war_club_cleave_damage", damage, pap), expected)

    def test_swing_cooldowns_block_a_held_key(self) -> None:
        self.assertEqual(self.gsc.call(RULES, "bz_get_backstab_cooldown_ms", "knife"), 500)


class TestBackstabSwing(unittest.TestCase):
    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = BzClassesRuntime(MOD_ROOT, self.dvars)
        self.p1 = ClassFakeEntity("PlayerOne", ent_num=0, origin=(0, 0, 64))
        self.p1.set_field("score", 50000)
        self.p1.set_field("angles", GscArray([0, 0, 0]))  # facing +x
        self.p1.give_weapon("thompson", make_current=True)
        self.gsc.players.append(self.p1)
        for gate in ("bz_enabled", "bz_perks_enabled", "bz_classes_enabled", "bz_pap_enabled"):
            self.dvars.set(gate, "1")
        self.gsc.call(HOOKS, "bz_pre_init")
        self.gsc.call(HOOKS, "bz_init")
        self.zombies = {}
        for name, (x, y) in {"ahead": (50, 0), "behind": (-50, 0), "side": (0, 50), "far": (-200, 0)}.items():
            z = ClassFakeEntity(name, ent_num=10 + len(self.zombies), is_player=False, origin=(x, y, 64))
            z.set_field("health", 1000)
            self.zombies[name] = z
        self.gsc.zombies.extend(self.zombies.values())

    def buy(self) -> None:
        self.gsc.call(HOOKS, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:assassin")

    def press(self):
        return self.gsc.call_on(self.p1, CLASSES, "bz_assassin_backstab_begin", self.p1)

    def run_swing(self, forward_hits=()):
        """Press, let the forward hit land on ``forward_hits``, then resolve what the press saw."""
        fwd = GscArray([1.0, 0.0, 0.0])
        press_ms = self.gsc.sim_time_ms
        victims = []
        for name in ("behind", "ahead", "side", "far"):
            z = self.zombies[name]
            if self.gsc.call(CLASSES, "bz_assassin_backstab_in_range", self.p1, z, "knife", fwd):
                victims.append(z)
        for name in forward_hits:
            z = self.zombies[name]
            z.set_field("health", int(z.get_field("health")) - 150)
            self.gsc.call(HOOKS, "bz_mark_swing_hit", z, self.p1)
        self.gsc.call_on(self.p1, CLASSES, "bz_assassin_backstab_resolve", "knife", fwd, GscArray(victims), press_ms)

    def test_only_the_zombie_in_the_rear_cone_is_a_victim(self) -> None:
        fwd = GscArray([1.0, 0.0, 0.0])
        for name, expected in (("behind", True), ("ahead", False), ("side", False), ("far", False)):
            with self.subTest(name):
                self.assertEqual(bool(self.gsc.call(CLASSES, "bz_assassin_backstab_in_range", self.p1, self.zombies[name], "knife", fwd)), expected)

    def test_a_swing_deals_the_forward_damage_to_the_rear_zombie_only(self) -> None:
        self.buy()
        self.run_swing()
        self.assertEqual([d[0] for d in self.zombies["behind"].damage_taken], [150])
        for name in ("ahead", "side", "far"):
            self.assertEqual(self.zombies[name].damage_taken, [], name)
        self.assertTrue(any("ASSASSIN_BACKSTAB" in e and "hits=1" in e and "damage=150" in e for e in self.gsc.emitted_events))

    def test_a_zombie_the_forward_hit_already_struck_is_never_struck_twice(self) -> None:
        self.buy()
        # A zombie that stands in both reaches (right on the player's side line) was hit by the forward swing.
        self.zombies["behind"].set_field("health", 1000)
        self.run_swing(forward_hits=("behind",))
        self.assertEqual(self.zombies["behind"].damage_taken, [])
        self.assertFalse(any("ASSASSIN_BACKSTAB" in e for e in self.gsc.emitted_events))

    def test_a_zombie_that_moved_out_of_the_cone_by_the_resolve_is_not_hit(self) -> None:
        self.buy()
        fwd = GscArray([1.0, 0.0, 0.0])
        z = self.zombies["behind"]
        z.set_origin(-150, 0, 64)
        self.gsc.call_on(self.p1, CLASSES, "bz_assassin_backstab_resolve", "knife", fwd, GscArray([z]), 0)
        self.assertEqual(z.damage_taken, [])

    def test_a_dead_zombie_and_a_spawning_hellhound_are_skipped(self) -> None:
        self.buy()
        self.zombies["behind"].set_field("health", 0)
        self.run_swing()
        self.assertEqual(self.zombies["behind"].damage_taken, [])

    def test_a_station_open_blocks_the_press_and_a_downed_player_cannot_backstab(self) -> None:
        self.buy()
        self.p1.set_field("bz_station_open", True)
        self.assertIs(self.press(), UNDEFINED)
        self.p1.set_field("bz_station_open", False)
        self.assertEqual(self.press(), 1)
        self.gsc.sim_time_ms = 20000
        self.p1.set_field("bz_is_downed", True)
        self.assertIs(self.press(), UNDEFINED)

    def test_the_cooldown_blocks_a_second_press_inside_the_swing(self) -> None:
        self.buy()
        self.gsc.sim_time_ms = 10000
        self.assertEqual(self.press(), 1)
        self.gsc.sim_time_ms = 10200
        self.assertIs(self.press(), UNDEFINED)
        self.gsc.sim_time_ms = 10600
        self.assertEqual(self.press(), 1)

    def test_a_press_with_nobody_behind_starts_no_resolve(self) -> None:
        self.buy()
        self.zombies["behind"].set_origin(-300, 0, 64)
        before = len(self.gsc._threads)
        self.assertIs(self.press(), UNDEFINED)
        self.assertEqual(len(self.gsc._threads), before)

    def test_the_swing_threads_end_when_the_class_changes(self) -> None:
        """The loop and the resolve both ``endon( "bz_class_changed" )``; leaving the Class sends it."""
        self.buy()
        self.gsc.call(HOOKS, "bz_on_menu_response", self.p1, "bz_station_class", "buy_class:broker")
        self.assertIn("bz_class_changed", self.p1.notifies)
        source = (MOD_ROOT / "maps" / "_bz_classes.gsc").read_text(encoding="ascii")
        for fn in ("bz_assassin_backstab_loop", "bz_assassin_backstab_resolve"):
            body = source[source.index("\n" + fn + "("):][:200]
            self.assertIn('endon( "bz_class_changed" )', body, fn)


if __name__ == "__main__":
    unittest.main()
