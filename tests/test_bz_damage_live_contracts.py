"""Offline contracts for the #127 live damage scenarios (Flamethrower burn, Acid Sprayer direct and puddle tick).

The scenarios read their expected damage from literals. These tests pin those literals to the GSC formulas
in ``mod/maps/_bz_rules.gsc``, run through tests/gsc_runtime.py, so a balance change (#299) must move the
scenario expectations with it.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

from tests.gsc_runtime import GscRuntime

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
RULES_MOD = "maps\\_bz_rules"
SCENARIOS = REPO_ROOT / "tests" / "scenarios"
for path in (REPO_ROOT / "scripts", SCENARIOS):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import acid_sprayer_damage_factory as acid  # noqa: E402
import cryo_cannon_chain_factory as cryo  # noqa: E402
import flamethrower_dot_damage_factory as flame  # noqa: E402

ROUND = 10


class TestLiveExpectationsMatchTheFormulas(unittest.TestCase):
    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def test_round_health_literal_is_the_mod_estimate_for_round_ten(self) -> None:
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_estimate_round_zombie_health", ROUND), flame.ROUND_HEALTH)
        self.assertEqual(flame.ROUND_HEALTH, acid.ROUND_HEALTH)
        self.assertEqual(flame.ROUND_HEALTH, 1045)

    def test_flamethrower_burn_tick_near_and_far_at_round_ten(self) -> None:
        close = self.gsc.call(RULES_MOD, "bz_calc_flame_dot_damage", ROUND, flame.ROUND_HEALTH, True, False)
        far = self.gsc.call(RULES_MOD, "bz_calc_flame_dot_damage", ROUND, flame.ROUND_HEALTH, False, False)
        self.assertEqual((close, far), (292, 160))
        self.assertEqual(flame.EXPECTED, {"close": close, "far": far})
        # The two phases must sit on either side of the 192u close-range line.
        distances = dict(flame.PHASES)
        self.assertLessEqual(distances["close"], 192)
        self.assertGreater(distances["far"], 192)

    def test_flamethrower_tick_count_is_the_stock_four(self) -> None:
        source = (MOD_ROOT / "maps" / "_bz_elem_stock.gsc").read_text(encoding="latin1")
        self.assertRegex(source, r"bz_get_flame_dot_ticks\(\)\s*\{\s*return 4;")
        self.assertEqual(flame.TICKS, 4)

    def test_acid_direct_and_tick_at_round_ten_for_the_base_sprayer(self) -> None:
        direct = self.gsc.call(RULES_MOD, "bz_calc_acid_direct_damage", ROUND, acid.ROUND_HEALTH, False, False)
        tick = self.gsc.call(RULES_MOD, "bz_calc_acid_tick_damage", ROUND, acid.ROUND_HEALTH, False, False)
        self.assertEqual((direct, tick), (128, 40))
        self.assertEqual((acid.EXPECTED_DIRECT, acid.EXPECTED_TICK), (direct, tick))

    def test_acid_puddle_lasts_twenty_four_quarter_second_ticks(self) -> None:
        duration = self.gsc.call(RULES_MOD, "bz_get_acid_puddle_duration")
        self.assertEqual(duration, acid.PUDDLE_DURATION_S)
        self.assertEqual(acid.TICKS, 24)
        source = (MOD_ROOT / "maps" / "_bz_elem_new.gsc").read_text(encoding="latin1")
        self.assertRegex(source, r"interval = 0\.25;")


    def test_cryo_chain_cap_freeze_and_blast_at_round_ten(self) -> None:
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_cryo_max_chain", False, False), cryo.MAX_CHAIN)
        self.assertEqual(self.gsc.call(RULES_MOD, "bz_get_cryo_freeze_duration"), cryo.DURATION_S)
        blast = self.gsc.call(RULES_MOD, "bz_calc_cryo_blast_damage", ROUND, cryo.ROUND_HEALTH, False, False)
        self.assertEqual(blast, cryo.BLAST_DMG)
        self.assertEqual((cryo.MAX_CHAIN, cryo.DURATION_S, cryo.BLAST_DMG), (9, 5.0, 658))
        # Ten zombies on the line, with the tenth one left out by the nine-link chain.
        self.assertEqual(cryo.ZOMBIES, cryo.MAX_CHAIN + 1)


class TestScenarioRegistration(unittest.TestCase):
    def test_ids_maps_and_tiers(self) -> None:
        self.assertEqual(flame.SCENARIO.id, "flamethrower_dot_damage_factory")
        self.assertEqual(acid.SCENARIO.id, "acid_sprayer_damage_factory")
        self.assertEqual(cryo.SCENARIO.id, "cryo_cannon_chain_factory")
        for spec in (flame.SCENARIO, acid.SCENARIO, cryo.SCENARIO):
            self.assertEqual(spec.map_name, "nazi_zombie_factory")
            self.assertEqual(spec.tiers, ("nightly",))

    def test_weapons_are_the_shipped_names(self) -> None:
        self.assertEqual(flame.WEAPON, "m2_flamethrower_zombie")
        self.assertEqual(acid.WEAPON, "bz_acid_sprayer")
        self.assertEqual(cryo.WEAPON, "bz_cryo_cannon")

    def test_round_health_verb_is_in_the_bridge_vocabulary(self) -> None:
        from waw_harness import bridge

        self.assertIn("round_health", bridge.ARRANGE_VERBS)
        self.assertEqual(bridge.validate_command("round_health 1045"), "round_health 1045")
        agent = (MOD_ROOT / "maps" / "_bzt_agent.gsc").read_text(encoding="latin1")
        self.assertRegex(agent, r'verb == "round_health"')
        self.assertIsNotNone(re.search(r"bzt_agent_round_health\(\s*toks\s*\)", agent))


if __name__ == "__main__":
    unittest.main()
