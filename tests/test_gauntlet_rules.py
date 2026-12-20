"""Offline contract tests for mod/maps/_gauntlet_rules.gsc.

All assertions execute the actual WaW 1.7 GSC script directly via GscRuntime
using independently worked-out expected literals (no formula mirroring).
"""

from __future__ import annotations

from pathlib import Path
import unittest

from tests.gsc_runtime import GscRuntime, UNDEFINED

MOD_ROOT = Path(__file__).resolve().parent.parent / "mod"
RULES_MOD = "maps\\_gauntlet_rules"


class TestGauntletRulesStages(unittest.TestCase):
    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def test_chronological_four_map_table_and_ascii_display_names(self) -> None:
        self.assertEqual(self.gsc.call(RULES_MOD, "get_stage_count"), 4)

        expected = [
            (1, "nazi_zombie_prototype", "Nacht der Untoten"),
            (2, "nazi_zombie_asylum", "Verruckt"),
            (3, "nazi_zombie_sumpf", "Shi No Numa"),
            (4, "nazi_zombie_factory", "Der Riese"),
        ]
        maps_arr = self.gsc.call(RULES_MOD, "get_stage_maps").to_list()
        self.assertEqual(
            maps_arr,
            [
                "nazi_zombie_prototype",
                "nazi_zombie_asylum",
                "nazi_zombie_sumpf",
                "nazi_zombie_factory",
            ],
        )

        for stage_num, map_name, display_name in expected:
            self.assertEqual(self.gsc.call(RULES_MOD, "get_map_for_stage", stage_num), map_name)
            self.assertEqual(
                self.gsc.call(RULES_MOD, "get_display_name_for_stage", stage_num), display_name
            )
            self.assertEqual(
                self.gsc.call(RULES_MOD, "get_display_name_for_map", map_name), display_name
            )
            self.assertEqual(self.gsc.call(RULES_MOD, "stage_index_for_map", map_name), stage_num)
            # Display names must be strictly ASCII-safe for WaW HUD font rendering.
            self.assertTrue(display_name.isascii())

    def test_run_exclusions_filter_rolls_without_changing_installed_maps(self):
        self.gsc.dvars.set("bz_kino_installed", "1")
        maps = self.gsc.call(RULES_MOD, "get_stage_maps").to_list()
        for mask in range(32):
            for i, name in enumerate(("prototype", "asylum", "sumpf", "factory", "kino")):
                self.gsc.dvars.set("gauntlet_excl_" + name, str((mask >> i) & 1))
            for current in maps:
                allowed = {m for i, m in enumerate(maps) if m != current and not mask & (1 << i)}
                self.assertIn(self.gsc.call(RULES_MOD, "roll_next_map", current), allowed or {current})
        self.assertEqual(self.gsc.call(RULES_MOD, "get_stage_maps").to_list(), maps)

    def test_excluded_start_rejoins_the_pool_and_repeats_if_alone(self):
        self.gsc.dvars.set("bz_kino_installed", "1")
        maps = self.gsc.call(RULES_MOD, "get_stage_maps").to_list()
        for current in maps:
            for name in ("prototype", "asylum", "sumpf", "factory", "kino"):
                self.gsc.dvars.set("gauntlet_excl_" + name, "1")
            run = self.gsc.call(r"maps\_gauntlet_state", "init_fresh_run", "run_42", current)
            self.assertEqual((run.current_map, run.next_map), (current, current))
            for name in maps:
                key = self.gsc.call(RULES_MOD, "exclusion_key", name)
                self.assertEqual(self.gsc.dvars.get(key), "0" if name == current else "1")

    def test_kino_requires_install_flag_and_adds_a_destination_without_extending_cycles(self) -> None:
        stock = ["nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf", "nazi_zombie_factory"]
        kino = "kinodertoten"
        for flag in ("", "0", "2", "-1"):
            self.gsc.dvars.set("bz_kino_installed", flag)
            self.assertEqual(self.gsc.call(RULES_MOD, "get_stage_maps").to_list(), stock)
            self.assertFalse(self.gsc.call(RULES_MOD, "is_valid_stage_map", kino))
            self.assertIs(self.gsc.call(RULES_MOD, "get_display_name_for_map", kino), UNDEFINED)

        self.gsc.dvars.set("bz_kino_installed", "1")
        self.assertEqual(self.gsc.call(RULES_MOD, "get_stage_count"), 5)
        self.assertEqual(self.gsc.call(RULES_MOD, "get_stage_maps").to_list(), [*stock, kino])
        self.assertEqual(self.gsc.call(RULES_MOD, "get_map_for_stage", 5), kino)
        self.assertEqual(self.gsc.call(RULES_MOD, "stage_index_for_map", "KINODERTOTEN"), 5)
        self.assertEqual(self.gsc.call(RULES_MOD, "get_display_name_for_map", kino), "Kino der Toten")
        self.assertEqual(self.gsc.call(RULES_MOD, "get_cycle_for_stage", 5), 2)
        self.assertEqual(self.gsc.call(RULES_MOD, "parse_cycle_order", ",".join(stock)).to_list(), stock)
        for current in [*stock, kino]:
            seen = {self.gsc.call(RULES_MOD, "roll_next_map", current.upper()) for _ in range(80)}
            self.assertEqual(seen, {*stock, kino} - {current})

    def test_stage_lookup_case_insensitivity_and_invalid_inputs(self) -> None:
        self.assertEqual(self.gsc.call(RULES_MOD, "stage_index_for_map", "NAZI_ZOMBIE_ASYLUM"), 2)
        self.assertEqual(self.gsc.call(RULES_MOD, "stage_index_for_map", "Nazi_Zombie_Factory"), 4)
        self.assertEqual(self.gsc.call(RULES_MOD, "stage_index_for_map", "mak"), 0)
        self.assertEqual(self.gsc.call(RULES_MOD, "stage_index_for_map", ""), 0)
        self.assertEqual(self.gsc.call(RULES_MOD, "stage_index_for_map", UNDEFINED), 0)

        self.assertIs(self.gsc.call(RULES_MOD, "get_map_for_stage", 0), UNDEFINED)
        self.assertIs(self.gsc.call(RULES_MOD, "get_map_for_stage", 5), UNDEFINED)
        self.assertIs(self.gsc.call(RULES_MOD, "get_display_name_for_stage", 0), UNDEFINED)
        self.assertIs(self.gsc.call(RULES_MOD, "get_display_name_for_stage", 5), UNDEFINED)
        self.assertIs(self.gsc.call(RULES_MOD, "get_display_name_for_map", "unknown_map"), UNDEFINED)

    def test_stage_and_cycle_advancement_with_continuous_rounds_and_announced_map(self) -> None:
        for current, destination, completed, span, expected in (
            (1, "nazi_zombie_asylum", 5, 5, (1, 2, 6, 10)),
            (2, "nazi_zombie_sumpf", 10, 4, (1, 3, 11, 14)),
            (3, "nazi_zombie_factory", 14, 6, (1, 4, 15, 20)),
            (4, "nazi_zombie_prototype", 20, 5, (2, 5, 21, 25)),
        ):
            info = self.gsc.call(RULES_MOD, "get_next_stage_state", current, destination, completed, span)
            self.assertEqual((info.cycle, info.stage, info.start_round, info.target_round), expected)
            self.assertEqual(info.map_name, destination)
            self.assertEqual(info.prep_duration, 45)


    def test_next_map_roll_never_repeats_and_all_three_destinations_are_possible(self) -> None:
        all_maps = set(self.gsc.call(RULES_MOD, "get_stage_maps").to_list())
        for current in all_maps:
            seen = {self.gsc.call(RULES_MOD, "roll_next_map", current) for _ in range(120)}
            self.assertEqual(seen, all_maps - {current})


    def test_parse_and_format_cycle_order_validation(self) -> None:
        raw = "nazi_zombie_prototype,nazi_zombie_sumpf,nazi_zombie_factory,nazi_zombie_asylum"
        parsed = self.gsc.call(RULES_MOD, "parse_cycle_order", raw)
        self.assertEqual(
            parsed.to_list(),
            ["nazi_zombie_prototype", "nazi_zombie_sumpf", "nazi_zombie_factory", "nazi_zombie_asylum"],
        )
        self.assertEqual(self.gsc.call(RULES_MOD, "format_cycle_order", parsed), raw)
        # Reject duplicates, missing maps, unknown maps, and empty strings
        self.assertIs(self.gsc.call(RULES_MOD, "parse_cycle_order", ""), UNDEFINED)
        self.assertIs(
            self.gsc.call(RULES_MOD, "parse_cycle_order", "nazi_zombie_prototype,nazi_zombie_prototype,nazi_zombie_sumpf,nazi_zombie_factory"),
            UNDEFINED,
        )
        self.assertIs(
            self.gsc.call(RULES_MOD, "parse_cycle_order", "nazi_zombie_prototype,nazi_zombie_asylum,nazi_zombie_sumpf"),
            UNDEFINED,
        )
        self.assertIs(
            self.gsc.call(RULES_MOD, "parse_cycle_order", "nazi_zombie_prototype,nazi_zombie_asylum,nazi_zombie_sumpf,bogus"),
            UNDEFINED,
        )

    def test_stage_span_rolls_in_five_to_eight(self) -> None:
        # Playtest 3: Stages switch every 5-8 rounds, rolled per Stage.
        self.assertEqual(self.gsc.call(RULES_MOD, "get_min_stage_span"), 5)
        self.assertEqual(self.gsc.call(RULES_MOD, "get_max_stage_span"), 8)
        self.assertEqual(self.gsc.call(RULES_MOD, "get_default_stage_span"), 6)
        rolls = [self.gsc.call(RULES_MOD, "roll_stage_span") for _ in range(240)]
        self.assertEqual(set(rolls), {5, 6, 7, 8})
        mean = sum(rolls) / len(rolls)
        self.assertAlmostEqual(mean, 6.5, delta=0.4)
        self.assertEqual(self.gsc.call(RULES_MOD, "compute_stage_target_round", 1, 4), 4)
        self.assertEqual(self.gsc.call(RULES_MOD, "compute_stage_target_round", 1, 5), 5)
        self.assertEqual(self.gsc.call(RULES_MOD, "compute_stage_target_round", 1, 6), 6)
        self.assertEqual(self.gsc.call(RULES_MOD, "compute_stage_target_round", 11, 5), 15)

    def test_full_three_cycle_stage_walk_and_cycle_formula(self) -> None:
        current_map = "nazi_zombie_factory"
        completed = 5
        for stage, expected_cycle in enumerate([1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4], 1):
            next_map = self.gsc.call(RULES_MOD, "roll_next_map", current_map)
            self.assertNotEqual(next_map, current_map)
            nxt = self.gsc.call(RULES_MOD, "get_next_stage_state", stage, next_map, completed, 5)
            self.assertEqual((nxt.stage, nxt.cycle), (stage + 1, expected_cycle))
            self.assertEqual(nxt.map_name, next_map)
            self.assertEqual((nxt.start_round, nxt.target_round), (completed + 1, completed + 5))
            current_map, completed = next_map, nxt.target_round
        low = self.gsc.call(RULES_MOD, "get_stage_info", 0, current_map)
        self.assertEqual((low.cycle, low.stage), (1, 1))
        high = self.gsc.call(RULES_MOD, "get_stage_info", 42, current_map)
        self.assertEqual((high.cycle, high.stage), (11, 42))


class TestGauntletRulesRoundBandsAndPrep(unittest.TestCase):
    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def test_default_continuous_round_bands_across_cycles(self) -> None:
        # Default 6-round continuous progression: C1 S1=R1..6, C2 S1=R25..30, C3 S1=R49..54
        expected_cycle_starts = [
            (1, 1, 6),
            (2, 25, 30),
            (3, 49, 54),
            (4, 73, 78),
        ]
        for cycle, exp_start, exp_target in expected_cycle_starts:
            self.assertEqual(self.gsc.call(RULES_MOD, "get_cycle_start_round", cycle), exp_start)
            self.assertEqual(self.gsc.call(RULES_MOD, "get_cycle_target_round", cycle), exp_target)

        # Stage 3 of Cycle 1 defaults to R13..R18 (Prep Phase active since start_round > 1)
        info = self.gsc.call(RULES_MOD, "get_stage_info", 3, "nazi_zombie_sumpf")
        self.assertEqual((info.cycle, info.stage, info.start_round, info.target_round, info.prep_duration), (1, 3, 13, 18, 45))

    def test_target_round_reached_boundaries(self) -> None:
        self.assertFalse(self.gsc.call(RULES_MOD, "is_target_round_reached", 4, 5))
        self.assertTrue(self.gsc.call(RULES_MOD, "is_target_round_reached", 5, 5))
        self.assertTrue(self.gsc.call(RULES_MOD, "is_target_round_reached", 6, 5))
        self.assertFalse(self.gsc.call(RULES_MOD, "is_target_round_reached", 14, 15))
        self.assertTrue(self.gsc.call(RULES_MOD, "is_target_round_reached", 15, 15))
        self.assertFalse(self.gsc.call(RULES_MOD, "is_target_round_reached", UNDEFINED, 10))

    def test_prep_phase_duration_by_start_round(self) -> None:
        self.assertEqual(self.gsc.call(RULES_MOD, "get_prep_phase_duration", 0), 0)
        self.assertEqual(self.gsc.call(RULES_MOD, "get_prep_phase_duration", 1), 0)
        self.assertEqual(self.gsc.call(RULES_MOD, "get_prep_phase_duration", 2), 45)
        self.assertEqual(self.gsc.call(RULES_MOD, "get_prep_phase_duration", 5), 45)
        self.assertEqual(self.gsc.call(RULES_MOD, "get_prep_phase_duration", 10), 45)


class TestGauntletRulesPointsFloor(unittest.TestCase):
    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def test_points_floor_table(self) -> None:
        self.assertEqual(self.gsc.call(RULES_MOD, "get_points_floor", 1), 500)
        self.assertEqual(self.gsc.call(RULES_MOD, "get_points_floor", 0), 500)
        self.assertEqual(self.gsc.call(RULES_MOD, "get_points_floor", -5), 500)
        # v0.9.12: 100 per starting round, clamped to 500-2000.
        self.assertEqual(self.gsc.call(RULES_MOD, "get_points_floor", 5), 500)
        self.assertEqual(self.gsc.call(RULES_MOD, "get_points_floor", 10), 1000)
        self.assertEqual(self.gsc.call(RULES_MOD, "get_points_floor", 15), 1500)
        self.assertEqual(self.gsc.call(RULES_MOD, "get_points_floor", 20), 2000)
        self.assertEqual(self.gsc.call(RULES_MOD, "get_points_floor", 50), 2000)

    def test_apply_points_floor_preserves_surplus_and_tops_up_deficits(self) -> None:
        # Cycle 1 (starting round 1, floor 500)
        self.assertEqual(self.gsc.call(RULES_MOD, "apply_points_floor", 0, 1), 500)
        self.assertEqual(self.gsc.call(RULES_MOD, "apply_points_floor", 250, 1), 500)
        self.assertEqual(self.gsc.call(RULES_MOD, "apply_points_floor", 500, 1), 500)
        self.assertEqual(self.gsc.call(RULES_MOD, "apply_points_floor", 4320, 1), 4320)

        # Starting round 10, floor 1000
        self.assertEqual(self.gsc.call(RULES_MOD, "apply_points_floor", 12450, 10), 12450)
        self.assertEqual(self.gsc.call(RULES_MOD, "apply_points_floor", 1000, 10), 1000)
        self.assertEqual(self.gsc.call(RULES_MOD, "apply_points_floor", 990, 10), 1000)
        self.assertEqual(self.gsc.call(RULES_MOD, "apply_points_floor", 0, 10), 1000)
        self.assertEqual(self.gsc.call(RULES_MOD, "apply_points_floor", -200, 10), 1000)
        self.assertEqual(self.gsc.call(RULES_MOD, "apply_points_floor", UNDEFINED, 10), 1000)


class TestGauntletRulesStockZombieScaling(unittest.TestCase):
    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def test_stock_waw_iterative_integer_zombie_health(self) -> None:
        # Exact vanilla WaW 1.7 _zombiemode::ai_calculate_health() integers:
        # R1=150; R2..9 += 100; R10+ += Int(health * 0.1)
        expected_health = [
            (1, 150),
            (2, 250),
            (3, 350),
            (9, 950),
            (10, 1045),
            (11, 1149),
            (12, 1263),
            (15, 1679),
            (20, 2701),
            (25, 4348),
            (30, 7000),
        ]
        for round_num, exp_hp in expected_health:
            self.assertEqual(
                self.gsc.call(RULES_MOD, "calculate_zombie_health", round_num),
                exp_hp,
                msg=f"Health mismatch at Round {round_num}",
            )

        # Clamps non-positive rounds defensively to Round 1
        self.assertEqual(self.gsc.call(RULES_MOD, "calculate_zombie_health", 0), 150)
        self.assertEqual(self.gsc.call(RULES_MOD, "calculate_zombie_health", -3), 150)

    def test_stock_waw_zombie_move_speed(self) -> None:
        self.assertEqual(self.gsc.call(RULES_MOD, "calculate_zombie_move_speed", 1), 8)
        self.assertEqual(self.gsc.call(RULES_MOD, "calculate_zombie_move_speed", 5), 40)
        self.assertEqual(self.gsc.call(RULES_MOD, "calculate_zombie_move_speed", 10), 80)
        self.assertEqual(self.gsc.call(RULES_MOD, "calculate_zombie_move_speed", 15), 120)
        self.assertEqual(self.gsc.call(RULES_MOD, "calculate_zombie_move_speed", 20), 160)
        self.assertEqual(self.gsc.call(RULES_MOD, "calculate_zombie_move_speed", 0), 8)

    def test_stock_waw_zombie_spawn_delay_decay_and_floor(self) -> None:
        # Default base delay = 2.0 (stock raw/_zombiemode.gsc / Der Riese)
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "calculate_zombie_spawn_delay", 1), 2.0, places=6
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "calculate_zombie_spawn_delay", 2), 1.9, places=6
        )
        # Round 10: 2.0 * 0.95^9 = 1.26049887...
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "calculate_zombie_spawn_delay", 10), 1.26049887, places=5
        )
        # Round 15: 2.0 * 0.95^14 = 0.97535024...
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "calculate_zombie_spawn_delay", 15), 0.97535024, places=5
        )
        # High round hits exact 0.08 floor and never dips below it
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "calculate_zombie_spawn_delay", 70), 0.08, places=6
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "calculate_zombie_spawn_delay", 120), 0.08, places=6
        )

        # Optional per-map base delay (3.0 on Nacht/Verruckt/Shi No Numa)
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "calculate_zombie_spawn_delay", 1, 3.0), 3.0, places=6
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "calculate_zombie_spawn_delay", 10, 3.0), 1.89074830, places=5
        )
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "calculate_zombie_spawn_delay", 100, 3.0), 0.08, places=6
        )
        # Tiny base delay is still clamped at 0.08 floor
        self.assertAlmostEqual(
            self.gsc.call(RULES_MOD, "calculate_zombie_spawn_delay", 1, 0.02), 0.08, places=6
        )

    def test_pre_round_zombie_health_avoids_double_scaling(self) -> None:
        self.assertEqual(self.gsc.call(RULES_MOD, "calculate_pre_round_zombie_health", 1), 150)
        self.assertEqual(self.gsc.call(RULES_MOD, "calculate_pre_round_zombie_health", 2), 150)
        self.assertEqual(self.gsc.call(RULES_MOD, "calculate_pre_round_zombie_health", 10), 950)
        self.assertEqual(self.gsc.call(RULES_MOD, "calculate_pre_round_zombie_health", 15), 1527)
        self.assertEqual(self.gsc.call(RULES_MOD, "calculate_pre_round_zombie_health", 20), 2456)

        # Simulate stock _zombiemode.gsc::ai_calculate_health() for rounds 1..30:
        # applying stock ai_calculate_health() once to pre-round health MUST equal exact round health.
        for round_num in range(1, 31):
            pre = self.gsc.call(RULES_MOD, "calculate_pre_round_zombie_health", round_num)
            expected = self.gsc.call(RULES_MOD, "calculate_zombie_health", round_num)
            if round_num >= 10:
                after_stock_step = pre + int(pre * 0.1)
            elif round_num > 1:
                after_stock_step = int(pre + 100)
            else:
                after_stock_step = pre
            self.assertEqual(
                after_stock_step,
                expected,
                msg=f"Stock ai_calculate_health step mismatch at Round {round_num}",
            )


class TestGauntletRulesHellhounds(unittest.TestCase):
    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def test_map_has_hellhounds(self) -> None:
        self.assertFalse(self.gsc.call(RULES_MOD, "map_has_hellhounds", "nazi_zombie_prototype"))
        self.assertFalse(self.gsc.call(RULES_MOD, "map_has_hellhounds", "nazi_zombie_asylum"))
        self.assertTrue(self.gsc.call(RULES_MOD, "map_has_hellhounds", "nazi_zombie_sumpf"))
        self.assertTrue(self.gsc.call(RULES_MOD, "map_has_hellhounds", "nazi_zombie_factory"))
        self.assertTrue(self.gsc.call(RULES_MOD, "map_has_hellhounds", "NAZI_ZOMBIE_FACTORY"))
        self.assertFalse(self.gsc.call(RULES_MOD, "map_has_hellhounds", "unknown"))
        self.assertFalse(self.gsc.call(RULES_MOD, "map_has_hellhounds", UNDEFINED))

    def test_compute_next_dog_round_relative_to_stage_band(self) -> None:
        # Cycle 2 (rounds 10..15): offset 2..4 schedules rounds 12..14
        self.assertEqual(self.gsc.call(RULES_MOD, "compute_next_dog_round", 10, 15, 2), 12)
        self.assertEqual(self.gsc.call(RULES_MOD, "compute_next_dog_round", 10, 15, 3), 13)
        self.assertEqual(self.gsc.call(RULES_MOD, "compute_next_dog_round", 10, 15, 4), 14)
        # Offset beyond target_round clamps to target_round
        self.assertEqual(self.gsc.call(RULES_MOD, "compute_next_dog_round", 10, 15, 8), 15)
        self.assertEqual(self.gsc.call(RULES_MOD, "compute_next_dog_round", 10, 12, 4), 12)

        # Cycle 3 (rounds 15..20) and Cycle 4 (rounds 20..25)
        self.assertEqual(self.gsc.call(RULES_MOD, "compute_next_dog_round", 15, 20, 2), 17)
        self.assertEqual(self.gsc.call(RULES_MOD, "compute_next_dog_round", 15, 20, 4), 19)
        self.assertEqual(self.gsc.call(RULES_MOD, "compute_next_dog_round", 20, 25, 3), 23)

        # Defensive edges: never schedules on opening start_round itself
        self.assertEqual(self.gsc.call(RULES_MOD, "compute_next_dog_round", 10, 15, 0), 11)
        self.assertEqual(self.gsc.call(RULES_MOD, "compute_next_dog_round", 10, 15, -3), 11)
        self.assertEqual(self.gsc.call(RULES_MOD, "compute_next_dog_round", 10, 10, 2), 12)
        self.assertEqual(self.gsc.call(RULES_MOD, "compute_next_dog_round", 10, UNDEFINED, 3), 13)


if __name__ == "__main__":
    unittest.main()
