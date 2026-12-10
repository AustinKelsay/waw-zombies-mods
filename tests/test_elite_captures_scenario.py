"""Offline contracts for the #364 Elite capture scenarios (``tests/scenarios/elite_captures_*.py``)."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
for path in (REPO_ROOT / "scripts", REPO_ROOT / "tests" / "scenarios"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import _common as common  # noqa: E402
import _elite_captures as caps  # noqa: E402
from waw_harness import bridge, scenarios  # noqa: E402

MAPS = ("prototype", "asylum", "sumpf", "factory")
VARIANTS = REPO_ROOT / "mod" / "maps" / "_bz_variants.gsc"


def _gsc_elites() -> dict[str, tuple[str, str]]:
    """elite id -> (kind, callout), read from the variant table in maps\\_bz_variants."""
    out: dict[str, tuple[str, str]] = {}
    current = None
    for line in VARIANTS.read_text().splitlines():
        m = re.match(r'\s*v\.(id|kind|callout) = "([^"]+)";', line)
        if not m:
            continue
        field, value = m.groups()
        if field == "id":
            current = value
            out[current] = ("", "")
        elif current is not None:
            kind, callout = out[current]
            out[current] = (value, callout) if field == "kind" else (kind, value)
    return {vid: v for vid, v in out.items() if vid.startswith("elite_")}


class TestEliteCaptureScenarios(unittest.TestCase):
    def test_one_nightly_enhanced_scenario_per_map(self) -> None:
        registry = scenarios.discover()
        for short in MAPS:
            sid = f"elite_captures_{short}"
            self.assertIn(sid, registry)
            spec = registry[sid].spec
            self.assertEqual(spec.tiers, ("nightly",))
            self.assertEqual(spec.map_name, f"nazi_zombie_{short}")
            self.assertEqual(spec.dvars, common.ENHANCED_DVARS)
            self.assertTrue(spec.fresh_boot)
            self.assertEqual(spec.launch_cmd, "+map")
            self.assertEqual(registry[sid].path.name, f"{sid}.py")

    def test_shi_no_numa_waits_for_a_lit_view_instead_of_the_non_blank_wait(self) -> None:
        registry = scenarios.discover()
        for short in MAPS:
            spec = registry[f"elite_captures_{short}"].spec
            stage = caps.STAGES[short]
            if short == "sumpf":
                self.assertTrue(stage.dark_intro)
                self.assertEqual(spec.render_timeout_s, 0.0)
                self.assertGreater(spec.timeout_s, registry["elite_captures_factory"].spec.timeout_s)
            else:
                self.assertFalse(stage.dark_intro)
                self.assertIsNone(spec.render_timeout_s)
        self.assertGreater(caps.DARK_INTRO_LIT_TIMEOUT_S, caps.LIT_TIMEOUT_S)

    def test_every_shipped_elite_kind_is_captured_with_its_callout(self) -> None:
        shipped = _gsc_elites()
        self.assertEqual({f"elite_{k}" for k in caps.KINDS}, set(shipped))
        for kind in caps.KINDS:
            self.assertEqual(shipped[f"elite_{kind}"], (kind, caps.CALLOUTS[kind]))
        self.assertEqual(caps.KINDS[0], "brute")  # the scheduled Elite, pinned before round 12

    def test_frames_are_labelled_by_map_and_kind(self) -> None:
        labels = {caps.frame_label(s, k) for s in MAPS for k in caps.KINDS}
        self.assertEqual(len(labels), 12)
        self.assertIn("factory_brute", labels)
        self.assertIn("sumpf_volatile", labels)

    def test_stages_hold_the_elite_ahead_of_the_host_on_its_map(self) -> None:
        for short in MAPS:
            stage = caps.STAGES[short]
            self.assertEqual(stage.floor.map_name, f"nazi_zombie_{short}")
            x, y, _ = stage.floor.spot
            px, py, pz = stage.park
            self.assertAlmostEqual(((px - x) ** 2 + (py - y) ** 2) ** 0.5, stage.shot_range, delta=1.0)
            self.assertEqual(pz, stage.floor.spot[2])
        self.assertEqual(caps.STAGES["sumpf"].park, (10500, 480, -527))  # elite_charger_sumpf's capture spot

    def test_commands_are_in_the_bridge_vocabulary(self) -> None:
        for kind in caps.KINDS:
            for cmd in (f"pin_elite {kind}", f"force_elite {kind}",
                        f"move_variant elite_{kind} 1 2 3 0 270 hold", f"move_variant elite_{kind} 1 2 3 1 90 hold"):
                self.assertEqual(bridge.validate_command(cmd), cmd)
        for cmd in ("pin_elite brute", "pin_elite any", "set_round 11", "fill_powerup_cap", "freeze_ai 0", "face 90 5"):
            self.assertEqual(bridge.validate_command(cmd), cmd)

    def test_documented_in_the_verification_runbook(self) -> None:
        doc = (REPO_ROOT / "docs" / "verification.md").read_text()
        for short in MAPS:
            self.assertIn(f"elite_captures_{short}", doc)


if __name__ == "__main__":
    unittest.main()
