"""Offline tests for the TH-T4 (#141) visual/metric oracles, known-issue checks, and scenario registry."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from waw_harness import bridge, evidence, oracles, scenarios  # noqa: E402
from waw_harness.capture import Image, solid  # noqa: E402

CLIENT_ORIGIN = (3, 58)
CLIENT_SIZE = (1280, 720)


def checker(width: int, height: int, cell: int, lo: int = 40, hi: int = 200) -> Image:
    rows = []
    for y in range(height):
        row = bytearray()
        for x in range(width):
            v = hi if ((x // cell) + (y // cell)) % 2 else lo
            row += bytes((v, v, v))
        rows.append(bytes(row))
    return Image(width, height, 3, rows)


def paste(base: Image, patch: Image, at: tuple[int, int]) -> Image:
    rows = [bytearray(r) for r in base.rows]
    c = base.channels
    for y in range(patch.height):
        for x in range(patch.width):
            px = patch.pixel(x, y)
            rows[at[1] + y][(at[0] + x) * c:(at[0] + x) * c + c] = bytes(px[:c])
    return Image(base.width, base.height, c, [bytes(r) for r in rows])


class TestPerkLaneGeometry(unittest.TestCase):
    def test_lane_covers_four_stock_slots_at_1280x720(self) -> None:
        # scale 1.5: icons 36px, step 45px, bottom edge 105px above the client bottom (y=-70).
        x, y, w, h = oracles.perk_icon_lane_region(CLIENT_ORIGIN, CLIENT_SIZE, slots=4, pad=6)
        self.assertEqual((x, y), (3, 58 + 720 - 105 - 36 - 6))
        self.assertEqual((w, h), (int(1.5 * (30 * 3 + 24)) + 12, 36 + 12))

    def test_slot_region_steps_by_45px(self) -> None:
        s0 = oracles.perk_icon_slot_region(CLIENT_ORIGIN, CLIENT_SIZE, 0, pad=0)
        s2 = oracles.perk_icon_slot_region(CLIENT_ORIGIN, CLIENT_SIZE, 2, pad=0)
        self.assertEqual(s0, (3, 58 + 720 - 105 - 36, 36, 36))
        self.assertEqual(s2[0] - s0[0], 90)


class TestHudRegionOracle(unittest.TestCase):
    def test_icon_over_the_empty_hud_control_reads_as_drawn(self) -> None:
        negative = checker(120, 48, 6)
        icon = solid(36, 36, (230, 40, 40))
        positive = paste(negative, icon, (6, 6))
        result = oracles.hud_region_check(negative, positive)
        self.assertTrue(result.drawn)
        self.assertAlmostEqual(result.changed_fraction, (36 * 36) / (120 * 48), places=3)

    def test_unchanged_or_noisy_lane_is_not_drawn(self) -> None:
        negative = checker(120, 48, 6)
        self.assertFalse(oracles.hud_region_check(negative, negative).drawn)
        # Sub-threshold noise (encoder/lighting flicker) never counts.
        noisy = Image(120, 48, 3, [bytes(min(255, b + 10) for b in row) for row in negative.rows])
        self.assertFalse(oracles.hud_region_check(negative, noisy).drawn)
        # One stray 8x8 speck (2.2% of the lane) stays under the 8% bar.
        speck = paste(negative, solid(8, 8, (255, 255, 0)), (60, 20))
        self.assertFalse(oracles.hud_region_check(negative, speck).drawn)


class TestBurstOracle(unittest.TestCase):
    def test_dust_over_the_center_is_detail_loss_but_shake_is_not(self) -> None:
        baseline = checker(64, 64, 4)
        shaken = checker(64, 64, 4)  # same edge content, as after a camera shake
        shaken = Image(64, 64, 3, [r[6:] + r[:6] for r in shaken.rows])
        dust = solid(64, 64, (150, 120, 90))
        self.assertLess(oracles.detail_loss(baseline, shaken), 0.05)
        self.assertGreater(oracles.detail_loss(baseline, dust), 0.95)
        half = paste(baseline, solid(64, 32, (150, 120, 90)), (0, 0))
        self.assertAlmostEqual(oracles.detail_loss(baseline, half), 0.5, delta=0.06)

    def test_burst_metrics_measure_peak_and_obscured_span(self) -> None:
        base = checker(32, 32, 4)
        dust = solid(32, 32, (150, 120, 90))
        frames = [(10.0, base), (10.1, dust), (10.2, dust), (10.3, base), (10.4, base)]
        m = oracles.burst_metrics(base, frames, over=0.5, interval_s=0.1)
        self.assertEqual(m.frames_over, 2)
        self.assertAlmostEqual(m.obscured_s, 0.2, places=6)
        self.assertGreater(m.peak, 0.95)
        self.assertEqual(oracles.burst_metrics(base, [], interval_s=0.1).obscured_s, 0.0)
        clean = oracles.burst_metrics(base, [(0.0, base), (0.1, base)], interval_s=0.1)
        self.assertEqual((clean.frames_over, clean.obscured_s), (0, 0.0))


class TestTraceOracles(unittest.TestCase):
    def test_current_war_club_swap_cycle(self) -> None:
        # primary -> club raise -> primary: two swaps, 0.9 s off the primary.
        m = oracles.weapon_swap_metrics("kar98k@0+3,bz_war_club@3+18,kar98k@21+19", "kar98k")
        self.assertEqual((m["swaps"], m["off_primary_ticks"], m["recovery_ms"]), (2, 18, 900))
        self.assertTrue(m["ends_on_primary"])

    def test_smooth_swing_and_unrecovered_swing(self) -> None:
        smooth = oracles.weapon_swap_metrics("kar98k@0+40", "kar98k")
        self.assertEqual((smooth["swaps"], smooth["recovery_ms"], smooth["first_off_tick"]), (0, None, None))
        stuck = oracles.weapon_swap_metrics("kar98k@0+2,bz_war_club@2+38", "kar98k")
        self.assertEqual((stuck["swaps"], stuck["recovery_ms"], stuck["ends_on_primary"]), (1, None, False))
        self.assertEqual(oracles.parse_runs("-"), [])

    def test_jump_clearance_is_vertical_only(self) -> None:
        # 3x Daredevil jump (~117u) from the zombie's floor clears a 72u head by 45u.
        c = oracles.jump_clearance({"z0": "1", "zmax": "118", "air_ticks": "14"}, zombie_z=1)
        self.assertEqual((c["jump_height"], c["head_z"], c["apex_above_head"], c["clears_head"]), (117, 73, 45, True))
        stock = oracles.jump_clearance({"z0": "1", "zmax": "40"}, zombie_z=1)
        self.assertFalse(stock["clears_head"])


class TestProbeParsers(unittest.TestCase):
    def test_icon_list_and_layout_problems(self) -> None:
        icons = oracles.parse_icon_list("specialty_armorvest:bz_icon_perk_jugg_t2:0:-70,bz_perk_ap:bz_icon_perk_armorpiercing:30:-70")
        self.assertEqual([(i.key, i.slot) for i in icons], [("specialty_armorvest", 0), ("bz_perk_ap", 1)])
        self.assertEqual(oracles.icon_layout_problems(icons), [])
        self.assertEqual(oracles.parse_icon_list("-"), [])
        bad = oracles.parse_icon_list("a:s:0:-70,b:s:0:-70,c:s:15:-40")
        self.assertEqual(oracles.icon_layout_problems(bad), ["two icons at x=0", "c off lane at (15,-40)"])

    def test_door_debris_and_ai_parsers(self) -> None:
        doors = oracles.parse_door_list("-443/-98/door/1/1000,315/-234/elec/0/0")
        self.assertEqual(doors[0], oracles.Blocker(-443, -98, "door", True, 1000))
        self.assertEqual(oracles.nearest_blocker(doors, 300, -200).kind, "elec")
        self.assertEqual(oracles.parse_debris_list("1050/-1007/1250")[0].cost, 1250)
        ai = oracles.parse_ai({"count": "2", "z0": "-40,-196,1/150", "z1": "900,10,40/150"})
        self.assertEqual(ai[0], oracles.ZombieSample(-40, -196, 1, 150))
        self.assertEqual(len(ai), 2)


class TestKnownIssueChecks(unittest.TestCase):
    def test_known_red_does_not_fail_and_strict_does(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = evidence.EvidenceBundle("s", Path(tmp))
            self.assertFalse(bundle.known_issue("t1_icon", False, "#129", "missing"))
            self.assertTrue(bundle.passed)
            self.assertEqual(bundle.known_issues[0]["state"], "known_red")
            bundle.known_issue("t2_icon", True, "#129")
            self.assertEqual(bundle.known_issues[1]["state"], "known_resolved")
            bundle.known_issue("t1_icon_strict", False, "#129", "missing", strict=True)
            self.assertFalse(bundle.passed)
            self.assertIn("t1_icon_strict [#129, strict]: missing", bundle.errors)
            report = json.loads(bundle.finalize().read_text())
            self.assertEqual([k["state"] for k in report["known_issues"]], ["known_red", "known_resolved", "fail"])

    def test_strict_set_from_flags_and_env(self) -> None:
        self.assertEqual(scenarios.strict_known_issues_from(["129"], env={}), frozenset({"#129"}))
        self.assertEqual(scenarios.strict_known_issues_from([], env={"WAW_STRICT_KNOWN_ISSUES": "#122, all"}),
                         frozenset({"#122", "all"}))
        self.assertEqual(scenarios.strict_known_issues_from([], env={}), frozenset())

    def test_context_rejects_undeclared_known_issues(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            spec = scenarios.Scenario(id="x", title="x", map_name="m", known_issues=("#129",))
            bundle = evidence.EvidenceBundle("x", Path(tmp))
            ctx = scenarios.ScenarioContext(spec, None, None, None, None, bundle, Path(tmp) / "r.json",
                                            strict_known_issues=frozenset({"#129"}))
            with self.assertRaises(scenarios.ScenarioFailure):
                ctx.known_issue("y", False, "#999")
            ctx.known_issue("z", False, "#129")
            self.assertFalse(bundle.passed)  # strict for #129


class TestScenarioRegistryTh4(unittest.TestCase):
    PLAYTHROUGHS = (
        "perk_station_first_buy", "classic_mode_isolation", "solo_down_controls",
        "war_club_swing", "daredevil_jump_slam", "world_state_door_power",
    )

    def test_playthrough_scenarios_are_pr_tier_and_use_map_not_devmap(self) -> None:
        reg = scenarios.discover()
        for sid in self.PLAYTHROUGHS:
            with self.subTest(sid):
                self.assertIn(sid, reg)
                spec = reg[sid].spec
                self.assertEqual(spec.launch_cmd, "+map", "playthrough claims never use +devmap")
                self.assertEqual(spec.map_name, "nazi_zombie_factory")
                self.assertIn("pr", spec.tiers)
        self.assertNotIn("_common", reg)

    def test_fresh_boot_scenarios_never_share_a_boot(self) -> None:
        reg = scenarios.discover()
        groups = scenarios.group_by_boot(scenarios.select(reg, list(self.PLAYTHROUGHS)))
        for group in groups:
            if any(s.spec.fresh_boot for s in group):
                self.assertEqual(len(group), 1, [s.spec.id for s in group])
        for sid in ("perk_station_first_buy", "solo_down_controls", "classic_mode_isolation"):
            self.assertTrue(reg[sid].spec.fresh_boot, sid)
        self.assertEqual(reg["classic_mode_isolation"].spec.dvars, (("gauntlet_enabled", "0"), ("bz_enabled", "0")))

    def test_known_issues_are_declared_where_expected(self) -> None:
        reg = scenarios.discover()
        self.assertIn("#129", reg["perk_station_first_buy"].spec.known_issues)
        self.assertIn("#122", reg["war_club_swing"].spec.known_issues)
        for loaded in reg.values():
            src = loaded.path.read_text()
            for issue in set(__import__("re").findall(r'known_issue\([^)]*?"(#\d+)"', src, __import__("re").S)):
                self.assertIn(issue, loaded.spec.known_issues, f"{loaded.spec.id} uses undeclared {issue}")


class TestBridgeTraceValidation(unittest.TestCase):
    def test_trace_commands(self) -> None:
        self.assertEqual(bridge.validate_command("trace  weapon 40"), "trace weapon 40")
        self.assertEqual(bridge.validate_command("p1 trace origin 80"), "p1 trace origin 80")
        for bad in ("trace weapon 0", "p1 trace origin 81", "trace weapon 81", "trace stance 5", "trace weapon", "trace origin x"):
            with self.subTest(bad), self.assertRaises(bridge.BridgeError):
                bridge.validate_command(bad)


if __name__ == "__main__":
    unittest.main()
