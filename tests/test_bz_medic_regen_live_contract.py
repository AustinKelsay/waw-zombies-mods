"""Offline contracts for the #127 Field Medic cadence scenario (``medic_ammo_regen_factory``).

The scenario's expected interval is a literal. These tests pin it to ``bz_get_medic_ammo_regen_interval`` in
``mod/maps/_bz_rules.gsc`` (through tests/gsc_runtime.py), check that the tolerance window is the one the
scenario's docstring justifies, and check that the telemetry it measures carries the game-time field.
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

import medic_ammo_regen_factory as regen  # noqa: E402


class TestMedicRegenScenarioMatchesTheMod(unittest.TestCase):
    def setUp(self) -> None:
        self.gsc = GscRuntime(MOD_ROOT)

    def test_scenario_interval_is_the_mod_interval(self) -> None:
        self.assertAlmostEqual(self.gsc.call(RULES_MOD, "bz_get_medic_ammo_regen_interval"), regen.INTERVAL_S, places=6)
        self.assertEqual(regen.INTERVAL_S, 23.0)

    def test_scenario_id_and_map(self) -> None:
        self.assertEqual(regen.SCENARIO.id, "medic_ammo_regen_factory")
        self.assertEqual(regen.SCENARIO.map_name, "nazi_zombie_factory")

    def test_tolerance_window_covers_23s_and_excludes_the_old_15s(self) -> None:
        self.assertLessEqual(regen.LOW_S, regen.INTERVAL_S)
        self.assertGreaterEqual(regen.HIGH_S, regen.INTERVAL_S)
        self.assertGreater(regen.LOW_S, 15.0, "the pre-#152 15 s interval must fail")
        self.assertLess(regen.HIGH_S, 30.0)
        # 46 half-second slices per tick, each overshooting by at most one 50 ms frame.
        self.assertEqual(regen.SLICES_PER_TICK, 46)
        self.assertAlmostEqual(regen.HIGH_S, 23.0 + 46 * 0.05, places=9)
        self.assertAlmostEqual(regen.LOW_S, 22.5, places=9)

    def test_loop_slices_match_the_window_arithmetic(self) -> None:
        source = (MOD_ROOT / "maps" / "_bz_classes.gsc").read_text(encoding="latin1")
        self.assertIn("wait( 0.5 );", source)
        self.assertIn("if ( elapsed >= interval )", source)
        self.assertEqual(regen.SLICE_S, 0.5)


class TestMedicRegenTelemetryCarriesGameTime(unittest.TestCase):
    def test_medic_ammo_regen_event_has_a_getTime_field(self) -> None:
        source = (MOD_ROOT / "maps" / "_bz_classes.gsc").read_text(encoding="latin1")
        match = re.search(r'bz_log_emit\( "MEDIC_AMMO_REGEN", ', source)
        self.assertIsNotNone(match)
        block = source[: match.start()].splitlines()[-8:]
        self.assertTrue(any(re.search(r'fields\[\d\] = bz_log_kv\( "t", GetTime\(\) \);', line) for line in block),
                        "MEDIC_AMMO_REGEN must carry t=GetTime() in the same function")

    def test_the_time_field_adds_no_cross_file_reference(self) -> None:
        # The #127 zero-net-reference budget: the field uses the file's own bz_log_kv wrapper and the
        # GetTime builtin, so the t= line names no maps\\<file>::<fn> reference.
        source = (MOD_ROOT / "maps" / "_bz_classes.gsc").read_text(encoding="latin1")
        line = next(ln for ln in source.splitlines() if 'bz_log_kv( "t", GetTime() )' in ln)
        self.assertNotIn("maps\\", line)


if __name__ == "__main__":
    unittest.main()
