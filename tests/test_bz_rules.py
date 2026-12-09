"""Offline TDD contract suite for Base Zombies rules and player state engine.

Executes real WaW 1.7 GSC scripts (mod/maps/_bz_rules.gsc and
mod/maps/_bz_state.gsc) directly via tests/gsc_runtime.py using independent
worked-example literals from Spec #11 and Ticket #13.
"""

from __future__ import annotations

from pathlib import Path
import re
import unittest

from tests.gsc_runtime import GscRuntime, GscStruct, UNDEFINED

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
RULES_MOD = "maps\\_bz_rules"
STATE_MOD = "maps\\_bz_state"
RULES_GSC = MOD_ROOT / "maps" / "_bz_rules.gsc"
STATE_GSC = MOD_ROOT / "maps" / "_bz_state.gsc"


class TestBzRulesCatalog(unittest.TestCase):
    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def test_standard_perks_catalog_prices_and_ascii_names(self) -> None:
        ids = self.gsc.call(RULES_MOD, "bz_get_standard_perk_ids").to_list()
        self.assertEqual(
            ids,
            [
                "juggernog",
                "speed_cola",
                "double_tap",
                "quick_revive",
                "staminup",
                "mule_kick",
                "ap",
                "lucky",
                "lightweight",
                "brawler",
            ],
        )

        expected = [
            ("juggernog", 2500, "Juggernog"),
            ("speed_cola", 3000, "Speed Cola"),
            ("double_tap", 2000, "Double Tap"),
            ("quick_revive", 1500, "Quick Revive"),
            ("staminup", 2000, "Stamin-Up"),
            ("mule_kick", 4000, "Mule Kick"),
            ("ap", 3000, "Armor Piercing"),
            ("lucky", 2500, "Lucky"),
            ("lightweight", 2500, "Lightweight"),
            ("brawler", 2500, "Brawler"),
        ]
        for perk_id, price, display_name in expected:
            self.assertTrue(self.gsc.call(RULES_MOD, "bz_is_valid_standard_perk", perk_id))
            self.assertTrue(self.gsc.call(RULES_MOD, "bz_is_valid_standard_perk", perk_id.upper()))
            self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_standard_perk_price", perk_id), price)
            name = self.gsc.call(RULES_MOD, "bz_get_item_display_name", "perk", perk_id)
            self.assertEqual(name, display_name)
            self.assertTrue(name.isascii())

            info = self.gsc.call(RULES_MOD, "bz_get_item_info", "perk", perk_id)
            self.assertEqual(info.category, "perk")
            self.assertEqual(info.id, perk_id)
            self.assertEqual(info.price, price)
            self.assertEqual(info.display_name, display_name)
            self.assertEqual(info.prereq, "")

        self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_valid_standard_perk", "phd_flopper"))
        self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_valid_standard_perk", ""))
        self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_valid_standard_perk", UNDEFINED))
        self.assertIs(self.gsc.call(RULES_MOD, "bz_get_standard_perk_price", "unknown"), UNDEFINED)

    def test_perk_tier_2_catalog_prices_and_prerequisites(self) -> None:
        ids = self.gsc.call(RULES_MOD, "bz_get_perk_t2_ids").to_list()
        self.assertEqual(
            ids,
            [
                "juggernog",
                "speed_cola",
                "double_tap",
                "quick_revive",
                "staminup",
                "mule_kick",
                "ap",
                "lucky",
                "lightweight",
                "brawler",
            ],
        )

        expected_names = {
            "juggernog": "Juggernog II",
            "speed_cola": "Speed Cola II",
            "double_tap": "Double Tap II",
            "quick_revive": "Quick Revive II",
            "staminup": "Stamin-Up II",
            "mule_kick": "Mule Kick II",
            "ap": "Armor Piercing II",
            "lucky": "Lucky II",
            "lightweight": "Lightweight II",
            "brawler": "Brawler II",
        }
        # 2x the matching Standard Perk price (#125), as independent literals.
        expected_prices = {
            "juggernog": 5000,
            "speed_cola": 6000,
            "double_tap": 4000,
            "quick_revive": 3000,
            "staminup": 4000,
            "mule_kick": 8000,
            "ap": 6000,
            "lucky": 5000,
            "lightweight": 5000,
            "brawler": 5000,
        }
        for perk_id, display_name in expected_names.items():
            price = expected_prices[perk_id]
            self.assertTrue(self.gsc.call(RULES_MOD, "bz_is_valid_perk_t2", perk_id))
            self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_perk_t2_price", perk_id), price)
            self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_perk_t2_price", perk_id.upper()), price)
            self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_perk_t2_prereq", perk_id), perk_id)
            name = self.gsc.call(RULES_MOD, "bz_get_item_display_name", "perk_t2", perk_id)
            self.assertEqual(name, display_name)
            self.assertTrue(name.isascii())

            info = self.gsc.call(RULES_MOD, "bz_get_item_info", "perk_t2", perk_id)
            self.assertEqual(info.price, price)
            self.assertEqual(info.prereq, perk_id)

        self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_valid_perk_t2", "bogus"))
        self.assertIs(self.gsc.call(RULES_MOD, "bz_get_perk_t2_price", "bogus"), UNDEFINED)
        self.assertIs(self.gsc.call(RULES_MOD, "bz_get_perk_t2_prereq", "bogus"), UNDEFINED)

    def test_perk_tier_2_price_is_derived_from_the_standard_price_never_duplicated(self) -> None:
        # Prices themselves are literals in the table above; this only guards the derivation.
        src = RULES_GSC.read_text(encoding="latin1")
        body = re.search(r"^bz_get_perk_t2_price\(.*?^\}", src, re.M | re.S).group(0)
        self.assertIn("bz_get_standard_perk_price( perk_id )", body)
        self.assertIsNone(re.search(r"\d{2,}", body), "Tier 2 must not hard-code any price")

    def test_apex_perks_catalog_and_prices(self) -> None:
        ids = self.gsc.call(RULES_MOD, "bz_get_apex_perk_ids").to_list()
        self.assertEqual(
            ids,
            ["double_ammo", "lightweight_heavy", "second_chance", "blast_shield", "grenadier"],
        )

        expected = [
            ("double_ammo", 10000, "Double Ammo"),
            ("lightweight_heavy", 10000, "Lightweight Heavy"),
            ("second_chance", 10000, "Second Chance"),
            ("blast_shield", 10000, "Blast Shield"),
            ("grenadier", 10000, "Grenadier"),
        ]
        for apex_id, price, display_name in expected:
            self.assertTrue(self.gsc.call(RULES_MOD, "bz_is_valid_apex_perk", apex_id))
            self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_apex_perk_price", apex_id), price)
            name = self.gsc.call(RULES_MOD, "bz_get_item_display_name", "apex", apex_id)
            self.assertEqual(name, display_name)
            self.assertTrue(name.isascii())

        self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_valid_apex_perk", "juggernog"))
        self.assertIs(self.gsc.call(RULES_MOD, "bz_get_apex_perk_price", "juggernog"), UNDEFINED)

    def test_classes_catalog_and_prices(self) -> None:
        ids = self.gsc.call(RULES_MOD, "bz_get_class_ids").to_list()
        self.assertEqual(
            ids,
            ["medic", "titan", "assassin", "broker"],
        )

        expected = [
            ("medic", 7000, "Field Medic"),
            ("titan", 7000, "Titan"),
            ("assassin", 7000, "Assassin"),
            ("broker", 7000, "Broker"),
        ]
        for class_id, price, display_name in expected:
            self.assertTrue(self.gsc.call(RULES_MOD, "bz_is_valid_class", class_id))
            self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_class_price", class_id), price)
            name = self.gsc.call(RULES_MOD, "bz_get_item_display_name", "class", class_id)
            self.assertEqual(name, display_name)
            self.assertTrue(name.isascii())

        self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_valid_class", "tank"))
        self.assertIs(self.gsc.call(RULES_MOD, "bz_get_class_price", "tank"), UNDEFINED)

    def test_pap_expansion_catalog_and_prices(self) -> None:
        ids = self.gsc.call(RULES_MOD, "bz_get_pap_upgrade_ids").to_list()
        # ADR-0011 retired the PaP Knife and PaP Bowie (Brawler replaces them).
        self.assertEqual(ids, ["double_pap", "pap_cluster"])

        expected = [
            ("double_pap", 5000, "Double Pack-a-Punch"),
            ("pap_cluster", 5000, "PaP Cluster Grenade"),
        ]
        for upgrade_id, price, display_name in expected:
            self.assertTrue(self.gsc.call(RULES_MOD, "bz_is_valid_pap_upgrade", upgrade_id))
            self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_pap_upgrade_price", upgrade_id), price)
            name = self.gsc.call(RULES_MOD, "bz_get_item_display_name", "pap", upgrade_id)
            self.assertEqual(name, display_name)
            self.assertTrue(name.isascii())

        for retired in ("pap_knife", "pap_bowie"):
            self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_valid_pap_upgrade", retired))
            self.assertIs(self.gsc.call(RULES_MOD, "bz_get_pap_upgrade_price", retired), UNDEFINED)
            self.assertIs(self.gsc.call(RULES_MOD, "bz_get_item_display_name", "pap", retired), UNDEFINED)
        self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_valid_pap_upgrade", "triple_pap"))
        self.assertIs(self.gsc.call(RULES_MOD, "bz_get_pap_upgrade_price", "triple_pap"), UNDEFINED)
        self.assertIs(self.gsc.call(RULES_MOD, "bz_get_item_info", "unknown_cat", "juggernog"), UNDEFINED)


class TestBzRulesBalancePass(unittest.TestCase):
    """Playtest 2 balance pass (#127) and the v0.11.0 Flamethrower/Acid nerf: every tuned value as an independent literal."""

    TIERS = ((False, False), (True, False), (True, True))  # base / PaP / Double PaP

    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def _damage(self, func: str, zombie_health: int) -> list[int]:
        return [self.gsc.call(RULES_MOD, func, 10, zombie_health, pap, dpap) for pap, dpap in self.TIERS]

    def test_acid_sprayer_direct_damage_percentages_and_floors(self) -> None:
        # 12.25% / 19.6% / 29.4% of 2010 HP = 246.2 / 393.9 / 590.9 (0.7x the #127 values)
        self.assertEqual(self._damage("bz_calc_acid_direct_damage", 2010), [246, 393, 590])
        self.assertEqual(self._damage("bz_calc_acid_direct_damage", 150), [69, 137, 221])

    def test_acid_sprayer_tick_damage_percentages_and_floors(self) -> None:
        # 3.92% / 6.37% / 9.8% of 2010 HP = 78.8 / 128.0 / 196.98 (0.7x the #127 values)
        self.assertEqual(self._damage("bz_calc_acid_tick_damage", 2010), [78, 128, 196])
        self.assertEqual(self._damage("bz_calc_acid_tick_damage", 150), [22, 42, 69])

    def test_acid_brittle_and_puddle_duration(self) -> None:
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_get_acid_brittle_mult"), 1.25, places=6)
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_get_acid_puddle_duration"), 6.0, places=6)

    def test_cryo_cannon_blast_percentages_and_floors(self) -> None:
        # 63% / 91% / 126% of 2010 HP = 1266.3 / 1829.1 / 2532.6
        self.assertEqual(self._damage("bz_calc_cryo_blast_damage", 2010), [1266, 1829, 2532])
        self.assertEqual(self._damage("bz_calc_cryo_blast_damage", 150), [490, 980, 1680])

    def test_cryo_freeze_chain_and_shatter(self) -> None:
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_get_cryo_freeze_duration"), 5.0, places=6)
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_get_cryo_shatter_mult"), 2.5, places=6)
        chains = [self.gsc.call(RULES_MOD, "bz_get_cryo_max_chain", pap, dpap) for pap, dpap in self.TIERS]
        self.assertEqual(chains, [9, 12, 16])
        for (pap, dpap), max_chain in zip(self.TIERS, (9, 12, 16)):
            cfg = self.gsc.call(RULES_MOD, "bz_get_cryo_chain_config", pap, dpap)
            self.assertEqual(cfg.max_chain, max_chain)
            self.assertAlmostEqual(cfg.duration, 5.0, places=6)

    def test_field_medic_ammo_regen_interval(self) -> None:
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_get_medic_ammo_regen_interval"), 23.0, places=6)


class TestBzRulesMath(unittest.TestCase):
    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def test_max_primary_weapons_mule_kick_tiers(self) -> None:
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_max_primary_weapons", False, False), 2)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_max_primary_weapons", True, False), 3)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_max_primary_weapons", True, True), 4)
        # Tier 2 without Tier 1 prerequisite must not grant extra slots
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_max_primary_weapons", False, True), 2)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_max_primary_weapons", UNDEFINED, UNDEFINED), 2)

    def test_max_health_juggernog_tiers_and_titan_stacking(self) -> None:
        # Non-Titan health progression
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_max_health", False, False, ""), 100)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_max_health", True, False, ""), 160)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_max_health", True, True, ""), 220)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_max_health", True, True, "medic"), 220)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_max_health", True, True, "assassin"), 220)

        # Titan 2x health stacking (200 / 320 / 440)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_max_health", False, False, "titan"), 200)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_max_health", True, False, "titan"), 320)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_max_health", True, True, "titan"), 440)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_max_health", True, True, "TITAN"), 440)

        # Juggernog II without Juggernog I prerequisite falls back to base HP
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_max_health", False, True, ""), 100)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_max_health", False, True, "titan"), 200)

    def test_move_speed_scale_staminup_and_lightweight_heavy(self) -> None:
        # Baseline pistol/SMG (1.0)
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_move_speed_scale", False, False, False, 1.0),
            1.0,
            places=6,
        )
        # Stamin-Up I (+15%) and Stamin-Up II (+25%, replaces +15%)
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_move_speed_scale", True, False, False, 1.0),
            1.15,
            places=6,
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_move_speed_scale", True, True, False, 1.0),
            1.25,
            places=6,
        )
        # Stamin-Up II without Stamin-Up I falls back to 1.0
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_move_speed_scale", False, True, False, 1.0),
            1.0,
            places=6,
        )
        # Lightweight Heavy cancels 0.80 LMG speed penalty (1.0 / 0.80 = 1.25 -> effective 0.80 * 1.25 = 1.0)
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_move_speed_scale", False, False, True, 0.8),
            1.25,
            places=6,
        )
        # Lightweight Heavy does not over-buff an already-fast 1.0 weapon
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_move_speed_scale", False, False, True, 1.0),
            1.0,
            places=6,
        )
        # Full multiplicative composition: Stamin-Up II (1.25) * LMG compensation (1.25) = 1.5625
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_move_speed_scale", True, True, True, 0.8),
            1.5625,
            places=6,
        )
        # Defensive clamping when weapon_move_scale is undefined or non-positive
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_move_speed_scale", False, False, True, 0.0),
            1.0,
            places=6,
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_move_speed_scale", False, False, True, UNDEFINED),
            1.0,
            places=6,
        )

    def test_bullet_damage_multiplier_and_limb_bonus_stacking(self) -> None:
        # Baseline
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_bullet_damage_mult", False, False, False, False, "", False, False),
            1.0,
            places=6,
        )
        # Individual modifiers
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_bullet_damage_mult", True, False, False, False, "", False, False),
            1.35,
            places=6,
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_bullet_damage_mult", True, True, False, False, "", False, False),
            1.6,
            places=6,
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_bullet_damage_mult", False, False, True, False, "", False, False),
            1.25,
            places=6,
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_bullet_damage_mult", False, False, False, True, "", False, False),
            1.75,
            places=6,
        )
        # Titan stationary 2x (only when stationary)
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_bullet_damage_mult", False, False, False, False, "titan", True, False),
            2.0,
            places=6,
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_bullet_damage_mult", False, False, False, False, "titan", False, False),
            1.0,
            places=6,
        )
        # Assassin headshot 5x (only on headshot)
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_bullet_damage_mult", False, False, False, False, "assassin", False, True),
            5.0,
            places=6,
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_bullet_damage_mult", False, False, False, False, "assassin", False, False),
            1.0,
            places=6,
        )
        # AP II + DT II + Double PaP = 1.6 * 1.25 * 1.75 = 3.5
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_bullet_damage_mult", True, True, True, True, "medic", True, True),
            3.5,
            places=6,
        )
        # Full Titan stationary stack = 3.5 * 2.0 = 7.0
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_bullet_damage_mult", True, True, True, True, "titan", True, False),
            7.0,
            places=6,
        )
        # Full Assassin headshot stack = 3.5 * 5.0 = 17.5
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_bullet_damage_mult", True, True, True, True, "assassin", False, True),
            17.5,
            places=6,
        )
        # AP II without AP I prereq must not apply
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_bullet_damage_mult", False, True, False, False, "", False, False),
            1.0,
            places=6,
        )

        # AP II armor/limb bonus multiplier
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_limb_damage_mult", True, True, "right_leg_upper"),
            1.25,
            places=6,
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_limb_damage_mult", True, True, "torso_lower"),
            1.25,
            places=6,
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_limb_damage_mult", True, True, "head"),
            1.0,
            places=6,
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_limb_damage_mult", True, False, "right_leg_upper"),
            1.0,
            places=6,
        )

    def test_ray_gun_damage_mult_is_1_25_for_base_and_upgraded(self) -> None:
        # #307: the scripted Ray Gun factor, pinned for both weapon names.
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_get_ray_gun_dmg_mult"), 1.25, places=6)
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_calc_weapon_damage_mult", "ray_gun", False), 1.25, places=6)
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_weapon_damage_mult", "ray_gun_upgraded", False), 1.25, places=6
        )
        # Stacks multiplicatively with Double PaP: 1.25 * 1.75 = 2.1875
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_calc_weapon_damage_mult", "ray_gun", True), 2.1875, places=6)
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_weapon_damage_mult", "ray_gun_upgraded", True), 2.1875, places=6
        )

    def test_weapon_damage_mult_unchanged_for_other_weapons(self) -> None:
        # #307: every other weapon keeps the exact Double PaP factor, and 1.0 without it.
        for weapon in ("thompson", "thompson_upgraded", "tesla_gun", "tesla_gun_upgraded", "zombie_colt", ""):
            with self.subTest(weapon=weapon):
                self.assertAlmostEqual(
                    self.gsc.call(RULES_MOD, "bz_calc_weapon_damage_mult", weapon, False), 1.0, places=6
                )
                self.assertAlmostEqual(
                    self.gsc.call(RULES_MOD, "bz_calc_weapon_damage_mult", weapon, True), 1.75, places=6
                )
        # The bullet chain itself is untouched by the Ray Gun factor.
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_bullet_damage_mult", True, True, True, True, "medic", True, True),
            3.5,
            places=6,
        )

    def test_brawler_tiers_and_melee_multipliers(self) -> None:
        # ADR-0011: Brawler 1.5x, Brawler II 2.5x on every melee hit; a Tier II flag without Tier I is no Brawler.
        tier = lambda t1, t2: self.gsc.call(RULES_MOD, "bz_calc_brawler_tier", t1, t2)  # noqa: E731
        self.assertEqual(tier(False, False), 0)
        self.assertEqual(tier(True, False), 1)
        self.assertEqual(tier(True, True), 2)
        self.assertEqual(tier(False, True), 0)
        self.assertEqual(tier(UNDEFINED, UNDEFINED), 0)
        mult = lambda t: self.gsc.call(RULES_MOD, "bz_get_brawler_melee_mult", t)  # noqa: E731
        self.assertAlmostEqual(mult(0), 1.0, places=6)
        self.assertAlmostEqual(mult(1), 1.5, places=6)
        self.assertAlmostEqual(mult(2), 2.5, places=6)
        self.assertAlmostEqual(mult(UNDEFINED), 1.0, places=6)

    def test_melee_damage_is_the_stock_hit_times_brawler(self) -> None:
        dmg = lambda base, m: self.gsc.call(RULES_MOD, "bz_calc_melee_damage", base, m)  # noqa: E731
        # Knife 150: 150 / 225 / 375. Bowie 1000: 1000 / 1500 / 2500.
        self.assertEqual(dmg(150, 1.0), 150)
        self.assertEqual(dmg(150, 1.5), 225)
        self.assertEqual(dmg(150, 2.5), 375)
        self.assertEqual(dmg(1000, 1.0), 1000)
        self.assertEqual(dmg(1000, 1.5), 1500)
        self.assertEqual(dmg(1000, 2.5), 2500)
        # Rounded down, never negative, and a missing multiplier is 1x.
        self.assertEqual(dmg(101, 1.5), 151)
        self.assertEqual(dmg(-5, 2.5), 0)
        self.assertEqual(dmg(150, UNDEFINED), 150)
        self.assertEqual(dmg(UNDEFINED, 1.0), 150)
        # The Backstab deals exactly the forward hit's damage.
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_backstab_damage", "knife", 150, 2.5), 375)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_backstab_damage", "bowie", 1000, 1.5), 1500)

    def test_broker_points_aura_never_double_stacks_and_mystery_box_discount(self) -> None:
        # Points multiplier (Playtest 4 retune, #265): Broker 1.5x, ally inside the aura 1.25x, else 1.0x.
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_calc_points_mult", "", False), 1.0, places=6)
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_calc_points_mult", "titan", False), 1.0, places=6)
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_calc_points_mult", "titan", True), 1.25, places=6)
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_calc_points_mult", "", True), 1.25, places=6)
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_calc_points_mult", "broker", False), 1.5, places=6)
        # Broker near another Broker MUST stay 1.5 (never 1.5 x 1.25 or 2.75)
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_calc_points_mult", "broker", True), 1.5, places=6)
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_calc_points_mult", "BROKER", True), 1.5, places=6)

        # Mystery Box 50% discount for Broker
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_box_cost", 950, "broker"), 475)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_box_cost", 10, "broker"), 5)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_box_cost", 950, ""), 950)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_calc_box_cost", 950, "assassin"), 950)

    def test_max_grenades_cluster_grenade_and_reserve_ammo(self) -> None:
        # Max grenades
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_max_grenades"), 4)

        # PaP Cluster Grenade round-scaled lethal blast + mini-clusters
        c1 = self.gsc.call(RULES_MOD, "bz_calc_cluster_grenade_damage", 1, 150)
        self.assertEqual(c1.primary_damage, 1500)
        self.assertEqual(c1.mini_damage, 750)
        self.assertEqual(c1.mini_count, 4)

        c20 = self.gsc.call(RULES_MOD, "bz_calc_cluster_grenade_damage", 20, 2701)
        self.assertEqual(c20.primary_damage, 3376)
        self.assertEqual(c20.mini_damage, 1755)
        self.assertGreater(c20.primary_damage, 2701)

        c50 = self.gsc.call(RULES_MOD, "bz_calc_cluster_grenade_damage", 50, 47228)
        self.assertEqual(c50.primary_damage, 59035)
        self.assertEqual(c50.mini_damage, 30698)
        self.assertGreater(c50.primary_damage, 47228)

        # Fallback round scaling when zombie_health is undefined
        c30_auto = self.gsc.call(RULES_MOD, "bz_calc_cluster_grenade_damage", 30, UNDEFINED)
        self.assertEqual(c30_auto.primary_damage, 8750)
        self.assertEqual(c30_auto.mini_damage, 4550)

        # Reserve ammo multiplier (Double Ammo 2.0x + Double PaP 1.5x -> 3.0x)
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_reserve_ammo_mult", False, False), 1.0, places=6
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_reserve_ammo_mult", True, False), 2.0, places=6
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_reserve_ammo_mult", False, True), 1.5, places=6
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_reserve_ammo_mult", True, True), 3.0, places=6
        )

    def test_revive_time_invuln_solo_revives_and_self_damage_immunity(self) -> None:
        # Revive timing: base 3.0s
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_revive_time", 3.0, False, False, ""), 3.0, places=6
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_revive_time", 3.0, True, False, ""), 1.5, places=6
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_revive_time", 3.0, True, True, ""), 0.9, places=6
        )
        # Field Medic without QR = 2x faster (1.5s); with QR = instant (0.0s)
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_revive_time", 3.0, False, False, "medic"), 1.5, places=6
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_revive_time", 3.0, True, False, "medic"), 0.0, places=6
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_calc_revive_time", 3.0, True, True, "medic"), 0.0, places=6
        )

        # Quick Revive II post-revive invuln (2s) and +1 extra Solo revive
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_get_post_revive_invuln_duration", True, True), 2.0, places=6
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "bz_get_post_revive_invuln_duration", True, False), 0.0, places=6
        )
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_extra_solo_revives", True, True), 2)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_extra_solo_revives", True, False), 1)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_extra_solo_revives", False, False), 0)

        # Self-damage immunity: Blast Shield = fall, fire, explosive and splash; no Class grants any (ADR-0009)
        for dmg_type in ("explosive", "splash", "fire", "fall"):
            self.assertTrue(self.gsc.call(RULES_MOD, "bz_is_self_damage_immune", True, "", dmg_type))
            self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_self_damage_immune", False, "", dmg_type))
        for class_id in ("medic", "titan", "assassin", "broker", "daredevil"):
            for dmg_type in ("fall", "slam", "fire", "explosive"):
                self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_self_damage_immune", False, class_id, dmg_type))
        self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_self_damage_immune", True, "", "slam"))
        # Lightweight (either tier) is the only fall-damage immunity outside Blast Shield.
        self.assertTrue(self.gsc.call(RULES_MOD, "bz_is_fall_damage_immune", True))
        self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_fall_damage_immune", False))
        self.assertFalse(self.gsc.call(RULES_MOD, "bz_is_fall_damage_immune", UNDEFINED))


def _make_player(score: int | None = 500) -> GscStruct:
    player = GscStruct()
    if score is not None:
        player.set_field("score", score)
    return player


class TestBzStatePurchases(unittest.TestCase):
    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def test_init_player_sets_clean_defaults_and_preserves_existing_score(self) -> None:
        p = _make_player(2500)
        self.gsc.call(STATE_MOD, "bz_state_init_player", p)

        self.assertTrue(p.bz_initialized)
        self.assertEqual(p.score, 2500)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_class", p), "")
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_max_primary_weapons", p), 2)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_max_health", p), 100)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_max_grenades", p), 4)
        self.assertFalse(p.bz_pap_cluster)
        self.assertEqual(p.bz_melee_slot, "knife")
        self.assertFalse(p.bz_owns_boomerang)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_brawler_tier", p), 0)
        self.assertAlmostEqual(self.gsc.call(STATE_MOD, "bz_state_get_melee_damage_mult", p), 1.0, places=6)
        self.assertFalse(p.bz_second_chance_ready)

        # Undefined score initializes cleanly to 0
        p_no_score = _make_player(None)
        self.gsc.call(STATE_MOD, "bz_state_init_player", p_no_score)
        self.assertEqual(p_no_score.score, 0)

    def test_buy_standard_perks_happy_paths_and_rejections(self) -> None:
        p = _make_player(20000)
        self.gsc.call(STATE_MOD, "bz_state_init_player", p)

        # Buy all 7 Standard Perks; exact total cost = 2500+3000+2000+1500+2000+4000+3000 = 18000
        buys = [
            ("juggernog", 2500, 17500),
            ("speed_cola", 3000, 14500),
            ("double_tap", 2000, 12500),
            ("quick_revive", 1500, 11000),
            ("staminup", 2000, 9000),
            ("mule_kick", 4000, 5000),
            ("ap", 3000, 2000),
        ]
        for perk_id, cost, expected_score in buys:
            res = self.gsc.call(STATE_MOD, "bz_try_buy_perk", p, perk_id)
            self.assertTrue(res.ok)
            self.assertEqual(res.status, "ok")
            self.assertEqual(res.item_id, perk_id)
            self.assertEqual(res.cost, cost)
            self.assertEqual(res.remaining_score, expected_score)
            self.assertEqual(p.score, expected_score)
            self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_has_perk", p, perk_id))

        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_max_health", p), 160)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_max_primary_weapons", p), 3)

        # Duplicate purchase rejected with no score deduction
        dup = self.gsc.call(STATE_MOD, "bz_try_buy_perk", p, "JUGGERNOG")
        self.assertFalse(dup.ok)
        self.assertEqual(dup.status, "already_owned")
        self.assertEqual(p.score, 2000)

        # Invalid perk rejected with no score deduction
        inv = self.gsc.call(STATE_MOD, "bz_try_buy_perk", p, "electric_cherry")
        self.assertFalse(inv.ok)
        self.assertEqual(inv.status, "invalid_item")
        self.assertEqual(inv.cost, 0)
        self.assertEqual(p.score, 2000)

        # Insufficient points rejected with no score deduction
        p_broke = _make_player(3990)
        self.gsc.call(STATE_MOD, "bz_state_init_player", p_broke)
        insuff = self.gsc.call(STATE_MOD, "bz_try_buy_perk", p_broke, "mule_kick")
        self.assertFalse(insuff.ok)
        self.assertEqual(insuff.status, "insufficient_points")
        self.assertEqual(insuff.cost, 4000)
        self.assertEqual(p_broke.score, 3990)
        self.assertFalse(self.gsc.call(STATE_MOD, "bz_state_has_perk", p_broke, "mule_kick"))

    def test_buy_perk_tier_2_enforces_prereq_and_unlocks_tier2_caps(self) -> None:
        p = _make_player(25000)
        self.gsc.call(STATE_MOD, "bz_state_init_player", p)

        # Missing base perk prerequisite -> missing_prereq (even with plenty of points)
        no_prereq = self.gsc.call(STATE_MOD, "bz_try_buy_perk_t2", p, "mule_kick")
        self.assertFalse(no_prereq.ok)
        self.assertEqual(no_prereq.status, "missing_prereq")
        self.assertEqual(p.score, 25000)
        self.assertFalse(self.gsc.call(STATE_MOD, "bz_state_has_perk_t2", p, "mule_kick"))

        # Buy Mule Kick I (4000) then Mule Kick II (8000) -> 4 primary weapon slots
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_try_buy_perk", p, "mule_kick").status, "ok")
        mk2 = self.gsc.call(STATE_MOD, "bz_try_buy_perk_t2", p, "mule_kick")
        self.assertTrue(mk2.ok)
        self.assertEqual(mk2.status, "ok")
        self.assertEqual(mk2.cost, 8000)
        self.assertEqual(p.score, 13000)
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_has_perk_t2", p, "mule_kick"))
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_max_primary_weapons", p), 4)

        # Buy Juggernog I (2500) then Juggernog II (5000) -> 220 HP
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_try_buy_perk", p, "juggernog").status, "ok")
        j2 = self.gsc.call(STATE_MOD, "bz_try_buy_perk_t2", p, "juggernog")
        self.assertTrue(j2.ok)
        self.assertEqual(j2.cost, 5000)
        self.assertEqual(p.score, 5500)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_max_health", p), 220)

        # Duplicate T2 rejected
        dup = self.gsc.call(STATE_MOD, "bz_try_buy_perk_t2", p, "juggernog")
        self.assertEqual(dup.status, "already_owned")
        self.assertEqual(p.score, 5500)

        # Insufficient points on unlocked T2
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_try_buy_perk", p, "ap").status, "ok")  # 2500 left
        p.score = 5990
        insuff = self.gsc.call(STATE_MOD, "bz_try_buy_perk_t2", p, "ap")
        self.assertEqual(insuff.status, "insufficient_points")
        self.assertEqual(insuff.cost, 6000)
        self.assertEqual(p.score, 5990)

        # Invalid T2 ID
        inv = self.gsc.call(STATE_MOD, "bz_try_buy_perk_t2", p, "double_ammo")
        self.assertEqual(inv.status, "invalid_item")

    def test_buy_apex_perks_and_second_chance_arming(self) -> None:
        p = _make_player(55000)
        self.gsc.call(STATE_MOD, "bz_state_init_player", p)

        for apex_id in ("double_ammo", "lightweight_heavy", "second_chance", "blast_shield", "grenadier"):
            res = self.gsc.call(STATE_MOD, "bz_try_buy_apex", p, apex_id)
            self.assertTrue(res.ok)
            self.assertEqual(res.status, "ok")
            self.assertEqual(res.cost, 10000)
            self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_has_apex", p, apex_id))

        self.assertEqual(p.score, 5000)
        # Buying Second Chance immediately arms it for the current round
        self.assertTrue(p.bz_second_chance_ready)

        # Duplicate rejected
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_try_buy_apex", p, "blast_shield").status, "already_owned")
        # Invalid rejected
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_try_buy_apex", p, "god_mode").status, "invalid_item")

        # Insufficient points rejected
        p2 = _make_player(9990)
        self.gsc.call(STATE_MOD, "bz_state_init_player", p2)
        insuff = self.gsc.call(STATE_MOD, "bz_try_buy_apex", p2, "double_ammo")
        self.assertEqual(insuff.status, "insufficient_points")
        self.assertEqual(insuff.cost, 10000)
        self.assertEqual(p2.score, 9990)

    def test_buy_and_swap_classes_updates_derived_stats(self) -> None:
        p = _make_player(24000)
        self.gsc.call(STATE_MOD, "bz_state_init_player", p)
        self.gsc.call(STATE_MOD, "bz_try_buy_perk", p, "juggernog")      # -2500 -> 21500
        self.gsc.call(STATE_MOD, "bz_try_buy_perk_t2", p, "juggernog")   # -5000 -> 16500

        # Buy Titan (7,000) -> 440 HP with Juggernog II
        c1 = self.gsc.call(STATE_MOD, "bz_try_buy_class", p, "titan")
        self.assertTrue(c1.ok)
        self.assertEqual(c1.status, "ok")
        self.assertEqual(c1.cost, 7000)
        self.assertEqual(c1.previous_class, "")
        self.assertFalse(c1.swapped)
        self.assertEqual(p.score, 9500)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_class", p), "titan")
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_max_health", p), 440)

        # Buying the same active class is rejected as already_owned
        same = self.gsc.call(STATE_MOD, "bz_try_buy_class", p, "TITAN")
        self.assertFalse(same.ok)
        self.assertEqual(same.status, "already_owned")
        self.assertEqual(p.score, 9500)

        # Swapping to Assassin (7,000) reports previous_class="titan" and drops HP back to 220; grenade cap stays 4
        c2 = self.gsc.call(STATE_MOD, "bz_try_buy_class", p, "assassin")
        self.assertTrue(c2.ok)
        self.assertEqual(c2.status, "ok")
        self.assertEqual(c2.previous_class, "titan")
        self.assertTrue(c2.swapped)
        self.assertEqual(p.score, 2500)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_class", p), "assassin")
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_max_health", p), 220)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_max_grenades", p), 4)

        # Insufficient points to swap to Broker (need 7000, have 2500)
        insuff = self.gsc.call(STATE_MOD, "bz_try_buy_class", p, "broker")
        self.assertEqual(insuff.status, "insufficient_points")
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_class", p), "assassin")
        self.assertEqual(p.score, 2500)

        # Invalid class rejected
        inv = self.gsc.call(STATE_MOD, "bz_try_buy_class", p, "necromancer")
        self.assertEqual(inv.status, "invalid_item")

    def test_buy_pap_upgrades_and_double_pap_weapon_flags(self) -> None:
        p = _make_player(27500)
        self.gsc.call(STATE_MOD, "bz_state_init_player", p)

        # Double PaP rejected if weapon not Tier 1 PaP'd or empty weapon name
        no_pap = self.gsc.call(STATE_MOD, "bz_try_buy_pap_upgrade", p, "double_pap", "zombie_ppsh", False)
        self.assertEqual(no_pap.status, "missing_prereq")
        no_weap = self.gsc.call(STATE_MOD, "bz_try_buy_pap_upgrade", p, "double_pap", "", True)
        self.assertEqual(no_weap.status, "missing_prereq")
        self.assertEqual(p.score, 27500)

        # Double PaP succeeds on PaP'd PPSH (5,000 pts test cap)
        dp1 = self.gsc.call(STATE_MOD, "bz_try_buy_pap_upgrade", p, "double_pap", "zombie_ppsh_upgraded", True)
        self.assertTrue(dp1.ok)
        self.assertEqual(dp1.status, "ok")
        self.assertEqual(dp1.cost, 5000)
        self.assertEqual(p.score, 22500)
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_is_weapon_double_pap", p, "zombie_ppsh_upgraded"))
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_is_weapon_double_pap", p, "ZOMBIE_PPSH_UPGRADED"))
        self.assertFalse(self.gsc.call(STATE_MOD, "bz_state_is_weapon_double_pap", p, "zombie_mg42_upgraded"))

        # Re-buying Double PaP on the SAME weapon -> already_owned
        dp_dup = self.gsc.call(STATE_MOD, "bz_try_buy_pap_upgrade", p, "double_pap", "zombie_ppsh_upgraded", True)
        self.assertEqual(dp_dup.status, "already_owned")
        self.assertEqual(p.score, 22500)

        # Buying Double PaP on a SECOND distinct PaP'd weapon succeeds (5,000 pts test cap)
        dp2 = self.gsc.call(STATE_MOD, "bz_try_buy_pap_upgrade", p, "double_pap", "zombie_mg42_upgraded", True)
        self.assertTrue(dp2.ok)
        self.assertEqual(p.score, 17500)
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_is_weapon_double_pap", p, "zombie_mg42_upgraded"))

        # Direct mark/unmark helpers work cleanly
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_unmark_weapon_double_pap", p, "zombie_mg42_upgraded"))
        self.assertFalse(self.gsc.call(STATE_MOD, "bz_state_is_weapon_double_pap", p, "zombie_mg42_upgraded"))
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_mark_weapon_double_pap", p, "zombie_mg42_upgraded"))
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_is_weapon_double_pap", p, "zombie_mg42_upgraded"))
        self.assertFalse(self.gsc.call(STATE_MOD, "bz_state_mark_weapon_double_pap", p, ""))

        # The retired PaP Knife and PaP Bowie (ADR-0011) are no longer sold and charge nothing.
        for retired in ("pap_knife", "pap_bowie"):
            res = self.gsc.call(STATE_MOD, "bz_try_buy_pap_upgrade", p, retired, "", True)
            self.assertEqual(res.status, "invalid_item")
            self.assertEqual(p.score, 17500)

        # PaP Cluster Grenade (5,000 pts)
        pc = self.gsc.call(STATE_MOD, "bz_try_buy_pap_upgrade", p, "pap_cluster")
        self.assertTrue(pc.ok)
        self.assertEqual(pc.cost, 5000)
        self.assertEqual(p.score, 12500)
        self.assertTrue(p.bz_pap_cluster)
        p.set_field("score", 2500)

        # Insufficient points for another Double PaP (need 5,000, have 2,500)
        insuff = self.gsc.call(STATE_MOD, "bz_try_buy_pap_upgrade", p, "double_pap", "ray_gun_upgraded", True)
        self.assertEqual(insuff.status, "insufficient_points")
        self.assertEqual(p.score, 2500)

        # Invalid PaP upgrade ID
        inv = self.gsc.call(STATE_MOD, "bz_try_buy_pap_upgrade", p, "pap_monkey")
        self.assertEqual(inv.status, "invalid_item")


    def test_melee_slot_holds_one_wall_buy_weapon_and_brawler_scales_it(self) -> None:
        """ADR-0011: buying a melee weapon replaces the one in the slot; the same one is already owned."""
        p = _make_player(30000)
        self.gsc.call(STATE_MOD, "bz_state_init_player", p)
        slot_for = lambda gear: self.gsc.call(RULES_MOD, "bz_get_melee_slot_for_gear", gear)  # noqa: E731
        self.assertEqual(slot_for("equip_bowie"), "bowie")
        self.assertEqual(slot_for("war_club"), "war_club")
        self.assertEqual(slot_for("blade_boomerang"), "boomerang")
        self.assertEqual(slot_for("portal_grenade"), "")
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_special_gear_ids").to_list(),
                         ["equip_bowie", "war_club", "blade_boomerang", "portal_grenade"])
        for gear, price in (("equip_bowie", 3000), ("war_club", 5000), ("blade_boomerang", 5000), ("portal_grenade", 5000)):
            self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_special_gear_price", gear), price)
        self.assertIs(self.gsc.call(RULES_MOD, "bz_get_special_gear_price", "pap_war_club"), UNDEFINED)

        bowie = self.gsc.call(STATE_MOD, "bz_try_buy_special_gear", p, "equip_bowie")
        self.assertTrue(bowie.ok)
        self.assertEqual((bowie.cost, p.score, p.bz_melee_slot), (3000, 27000, "bowie"))
        self.assertTrue(p.bz_owns_bowie)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_try_buy_special_gear", p, "equip_bowie").status, "already_owned")
        self.assertEqual(p.score, 27000)

        club = self.gsc.call(STATE_MOD, "bz_try_buy_special_gear", p, "war_club")
        self.assertTrue(club.ok)
        self.assertTrue(club.swapped)
        self.assertEqual(club.previous_slot, "bowie")
        self.assertEqual((p.score, p.bz_melee_slot), (22000, "war_club"))
        self.assertFalse(p.bz_owns_bowie)
        self.assertTrue(p.bz_owns_war_club)

        boom = self.gsc.call(STATE_MOD, "bz_try_buy_special_gear", p, "blade_boomerang")
        self.assertTrue(boom.ok)
        self.assertEqual((p.score, p.bz_melee_slot), (17000, "boomerang"))
        self.assertFalse(p.bz_owns_war_club)
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_owns_boomerang", p))
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_try_buy_special_gear", p, "blade_boomerang").status, "already_owned")

        # Rebuying the War Club costs full price again: the slot no longer holds it.
        p.set_field("score", 4999)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_try_buy_special_gear", p, "war_club").status, "insufficient_points")
        self.assertEqual(p.bz_melee_slot, "boomerang")
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_try_buy_special_gear", p, "pap_war_club").status, "invalid_item")

        # Brawler: 2,500 then Brawler II 5,000; the multiplier follows the tier.
        p.set_field("score", 7500)
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_try_buy_perk", p, "brawler").ok)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_brawler_tier", p), 1)
        self.assertAlmostEqual(self.gsc.call(STATE_MOD, "bz_state_get_melee_damage_mult", p), 1.5, places=6)
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_try_buy_perk_t2", p, "brawler").ok)
        self.assertEqual(p.score, 0)
        self.assertAlmostEqual(self.gsc.call(STATE_MOD, "bz_state_get_melee_damage_mult", p), 2.5, places=6)


class TestBzStateLifecycle(unittest.TestCase):
    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def test_downed_clears_perks_t2_apex_and_excess_weapons_while_preserving_class_and_pap(self) -> None:
        p = _make_player(250000)
        self.gsc.call(STATE_MOD, "bz_state_init_player", p)

        # Equip full endgame build: 9 perks with Tier II (Brawler included), all 5 Apex, Titan class,
        # Double PaP x2, PaP Cluster, and a War Club in the Melee Slot.
        for perk_id in ("juggernog", "speed_cola", "double_tap", "quick_revive", "staminup", "mule_kick", "ap", "lucky", "brawler"):
            self.assertTrue(self.gsc.call(STATE_MOD, "bz_try_buy_perk", p, perk_id).ok)
            self.assertTrue(self.gsc.call(STATE_MOD, "bz_try_buy_perk_t2", p, perk_id).ok)
        for apex_id in ("double_ammo", "lightweight_heavy", "second_chance", "blast_shield", "grenadier"):
            self.assertTrue(self.gsc.call(STATE_MOD, "bz_try_buy_apex", p, apex_id).ok)

        self.assertTrue(self.gsc.call(STATE_MOD, "bz_try_buy_class", p, "titan").ok)
        self.assertTrue(
            self.gsc.call(STATE_MOD, "bz_try_buy_pap_upgrade", p, "double_pap", "zombie_ppsh_upgraded", True).ok
        )
        self.assertTrue(
            self.gsc.call(STATE_MOD, "bz_try_buy_pap_upgrade", p, "double_pap", "zombie_mg42_upgraded", True).ok
        )
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_try_buy_pap_upgrade", p, "pap_cluster").ok)
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_try_buy_special_gear", p, "war_club").ok)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_brawler_tier", p), 2)

        score_before_down = p.score
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_max_health", p), 440)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_max_primary_weapons", p), 4)

        # Player goes down while carrying 4 primary weapons
        summary = self.gsc.call(STATE_MOD, "bz_state_on_player_downed", p, 4)

        # Excess Mule Kick weapon slots reported accurately
        self.assertEqual(summary.prev_max_weapons, 4)
        self.assertEqual(summary.new_max_weapons, 2)
        self.assertEqual(summary.excess_weapon_slots, 2)
        self.assertEqual(summary.cleared_perks.size, 9)
        self.assertEqual(summary.cleared_perks_t2.size, 9)
        self.assertEqual(summary.cleared_apex.size, 5)

        # All Standard Perks, Perk Tier 2, Apex Perks, and Second Chance cleared
        for perk_id in ("juggernog", "speed_cola", "double_tap", "quick_revive", "staminup", "mule_kick", "ap", "lucky", "brawler"):
            self.assertFalse(self.gsc.call(STATE_MOD, "bz_state_has_perk", p, perk_id))
            self.assertFalse(self.gsc.call(STATE_MOD, "bz_state_has_perk_t2", p, perk_id))
        for apex_id in ("double_ammo", "lightweight_heavy", "second_chance", "blast_shield", "grenadier"):
            self.assertFalse(self.gsc.call(STATE_MOD, "bz_state_has_apex", p, apex_id))
        self.assertFalse(p.bz_second_chance_ready)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_max_primary_weapons", p), 2)

        # Strictly preserved: Class (Titan -> 200 HP base), Double PaP flags, PaP Melee/Cluster, Score
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_class", p), "titan")
        self.assertEqual(summary.preserved_class, "titan")
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_max_health", p), 200)
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_is_weapon_double_pap", p, "zombie_ppsh_upgraded"))
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_is_weapon_double_pap", p, "zombie_mg42_upgraded"))
        self.assertTrue(p.bz_pap_cluster)
        self.assertTrue(summary.preserved_pap_cluster)
        # Brawler is a Standard Perk: lost on a down. The Melee Slot weapon is kept.
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_brawler_tier", p), 0)
        self.assertAlmostEqual(self.gsc.call(STATE_MOD, "bz_state_get_melee_damage_mult", p), 1.0, places=6)
        self.assertEqual(summary.preserved_melee_slot, "war_club")
        self.assertTrue(summary.preserved_war_club)
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_melee_slot", p), "war_club")
        self.assertEqual(p.score, score_before_down)

        # Trying to buy Juggernog II right after down is blocked by missing_prereq until Jugg I is re-bought
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_try_buy_perk_t2", p, "juggernog").status, "missing_prereq")
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_try_buy_perk", p, "juggernog").status, "ok")
        self.assertEqual(self.gsc.call(STATE_MOD, "bz_state_get_max_health", p), 320)

    def test_downed_excess_mule_kick_slot_edge_cases(self) -> None:
        # Mule Kick I holding 3 weapons -> 1 excess slot
        p1 = _make_player(10000)
        self.gsc.call(STATE_MOD, "bz_state_init_player", p1)
        self.gsc.call(STATE_MOD, "bz_try_buy_perk", p1, "mule_kick")
        s1 = self.gsc.call(STATE_MOD, "bz_state_on_player_downed", p1, 3)
        self.assertEqual((s1.prev_max_weapons, s1.new_max_weapons, s1.excess_weapon_slots), (3, 2, 1))

        # Mule Kick II holding only 2 weapons -> 0 excess slots to drop
        p2 = _make_player(20000)
        self.gsc.call(STATE_MOD, "bz_state_init_player", p2)
        self.gsc.call(STATE_MOD, "bz_try_buy_perk", p2, "mule_kick")
        self.gsc.call(STATE_MOD, "bz_try_buy_perk_t2", p2, "mule_kick")
        s2 = self.gsc.call(STATE_MOD, "bz_state_on_player_downed", p2, 2)
        self.assertEqual((s2.prev_max_weapons, s2.new_max_weapons, s2.excess_weapon_slots), (4, 2, 0))

        # Mule Kick II with omitted weapon count -> defaults to prev_max - 2 = 2
        p3 = _make_player(20000)
        self.gsc.call(STATE_MOD, "bz_state_init_player", p3)
        self.gsc.call(STATE_MOD, "bz_try_buy_perk", p3, "mule_kick")
        self.gsc.call(STATE_MOD, "bz_try_buy_perk_t2", p3, "mule_kick")
        s3 = self.gsc.call(STATE_MOD, "bz_state_on_player_downed", p3)
        self.assertEqual((s3.prev_max_weapons, s3.new_max_weapons, s3.excess_weapon_slots), (4, 2, 2))

        # No Mule Kick -> 0 excess slots
        p4 = _make_player(5000)
        self.gsc.call(STATE_MOD, "bz_state_init_player", p4)
        s4 = self.gsc.call(STATE_MOD, "bz_state_on_player_downed", p4, 2)
        self.assertEqual((s4.prev_max_weapons, s4.new_max_weapons, s4.excess_weapon_slots), (2, 2, 0))

    def test_round_start_recharges_second_chance(self) -> None:
        p = _make_player(40000)
        self.gsc.call(STATE_MOD, "bz_state_init_player", p)

        # Without Second Chance
        self.assertFalse(self.gsc.call(STATE_MOD, "bz_state_try_consume_second_chance", p))
        r0 = self.gsc.call(STATE_MOD, "bz_state_on_round_start", p)
        self.assertFalse(r0.second_chance_recharged)

        # Buy Second Chance (10k)
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_try_buy_apex", p, "second_chance").ok)

        # Second Chance triggers once per round, then rejects a second lethal hit in the same round
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_try_consume_second_chance", p))
        self.assertFalse(p.bz_second_chance_ready)
        self.assertFalse(self.gsc.call(STATE_MOD, "bz_state_try_consume_second_chance", p))

        # Round start recharges Second Chance
        r1 = self.gsc.call(STATE_MOD, "bz_state_on_round_start", p)
        self.assertTrue(r1.second_chance_recharged)
        self.assertTrue(p.bz_second_chance_ready)

        # Second Chance works again in the new round
        self.assertTrue(self.gsc.call(STATE_MOD, "bz_state_try_consume_second_chance", p))

        # After going down: Second Chance is lost (not recharged next round)
        self.gsc.call(STATE_MOD, "bz_state_on_player_downed", p, 2)
        r2 = self.gsc.call(STATE_MOD, "bz_state_on_round_start", p)
        self.assertFalse(r2.second_chance_recharged)
        self.assertFalse(p.bz_second_chance_ready)


class TestBzWaw17SyntaxCompliance(unittest.TestCase):
    def _strip_comments(self, source: str) -> str:
        no_block = re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)
        return re.sub(r"//[^\n]*", "", no_block)

    def test_bz_rules_and_state_are_valid_waw17_gsc_with_no_foreach_or_endon(self) -> None:
        gsc = GscRuntime(MOD_ROOT)
        rules_fns = gsc.load_module(RULES_MOD)
        state_fns = gsc.load_module(STATE_MOD)

        self.assertIn("bz_calc_max_health", rules_fns)
        self.assertIn("bz_calc_bullet_damage_mult", rules_fns)
        self.assertIn("bz_state_init_player", state_fns)
        self.assertIn("bz_state_on_player_downed", state_fns)
        self.assertIn("bz_state_on_round_start", state_fns)

        for path in (RULES_GSC, STATE_GSC):
            raw = path.read_text(encoding="utf-8")
            self.assertTrue(raw.isascii(), msg=f"Non-ASCII characters found in {path.name}")
            code = self._strip_comments(raw)
            self.assertIsNone(
                re.search(r"\bforeach\b", code, flags=re.IGNORECASE),
                msg=f"Forbidden WaW 1.7 'foreach' syntax found in {path.name}",
            )
            self.assertIsNone(
                re.search(r"\bendon\s*\(", code, flags=re.IGNORECASE),
                msg=f"Forbidden 'endon(' in pure sync module {path.name}",
            )


if __name__ == "__main__":
    unittest.main()
