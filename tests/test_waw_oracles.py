"""Offline tests for the TH-T4 (#141) visual/metric oracles, known-issue checks, and scenario registry."""

from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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

    def test_jump_trace_must_contain_the_whole_flight(self) -> None:
        whole = {"ticks": "50", "z0": "1", "air_ticks": "25", "air_first": "9", "air_last": "33"}
        self.assertTrue(oracles.jump_trace_complete(whole))
        for cut in ({"air_last": "49"}, {"air_first": "0"}, {"air_ticks": "0", "air_first": "-1", "air_last": "-1"}):
            self.assertFalse(oracles.jump_trace_complete(dict(whole, **cut)), cut)

    def test_jump_diagnosis_separates_the_121_hypotheses(self) -> None:
        ok = {"apex": "155", "target": "156", "rise0": "6", "vz0": "230", "boost": "489", "vz1": "449", "fixes": "0",
              "air_tick": "1", "gravity": "800"}
        self.assertEqual(oracles.diagnose_jump(ok, trace_apex=154), [])
        cases = {
            "late_application": dict(ok, air_tick="4", rise0="30"),
            "setvelocity_lost_at_once": dict(ok, vz1="200"),
            "boost_lost_later": dict(ok, boost="290", vz1="250", fixes="3"),
            "gravity_not_800": dict(ok, gravity="600"),
            "apex_below_target": dict(ok, apex="66"),
        }
        for label, fields in cases.items():
            with self.subTest(label):
                self.assertIn(label, oracles.diagnose_jump(fields, trace_apex=int(fields["apex"])))
        self.assertEqual(oracles.diagnose_jump(ok, trace_apex=70), ["trace_disagrees_with_script"])
        # Low with a clean boost: the engine ended the climb (ceiling, clip), not the script.
        self.assertIn("clean_boost_but_low", oracles.diagnose_jump(dict(ok, apex="66"), trace_apex=66))
        self.assertNotIn("clean_boost_but_low", oracles.diagnose_jump(dict(ok, apex="66", fixes="5"), trace_apex=66))

    def test_jump_diagnosis_allows_the_engine_upward_speed_cap(self) -> None:
        """Measured: an upward 487 reads at most 290 a tick later, so corrections are the normal way up."""
        capped = {"apex": "154", "target": "156", "rise0": "6", "vz0": "230", "boost": "487", "vz1": "290", "fixes": "8",
                  "air_tick": "1", "gravity": "800"}
        for vz1 in ("290", "260", "240"):
            for fixes in ("1", "8", "12"):
                for apex in (154, 156):
                    fields = dict(capped, vz1=vz1, fixes=fixes, apex=str(apex))
                    self.assertEqual(oracles.diagnose_jump(fields, trace_apex=apex), [], fields)
        # The 5-correction build: 126-153u is still a failure, and so is one unit under the bar.
        for apex in (126, 138, 144, 153):
            found = oracles.diagnose_jump(dict(capped, apex=str(apex)), trace_apex=apex)
            self.assertEqual(found, ["boost_lost_later", "apex_below_target"], apex)
        self.assertIn("corrections_exhausted",
                      oracles.diagnose_jump(dict(capped, apex="130", fixes="12"), trace_apex=130))
        # Below what the cap explains, the boost really was lost.
        self.assertEqual(oracles.diagnose_jump(dict(capped, vz1="210"), trace_apex=154), ["setvelocity_lost_at_once"])
        # The trace must agree: a script that only says 154 is not proof.
        self.assertIn("trace_disagrees_with_script", oracles.diagnose_jump(capped, trace_apex=130))

    def test_jump_fix_bound_matches_the_shipped_script(self) -> None:
        source = (REPO_ROOT / "mod/maps/_bz_classes.gsc").read_text(encoding="ascii")
        self.assertIn(f"player.bz_daredevil_fixes < {oracles.JUMP_MAX_FIXES} ", source)


# --------------------------------------------------------------------------------------
# Hellhound gait (#123) and elemental FX (#131): deterministic synthetic fixtures
# --------------------------------------------------------------------------------------

def yard(width: int = 360, height: int = 160) -> Image:
    """A textured but static lit yard (fixed pseudo-noise, no randomness)."""
    rows = []
    for y in range(height):
        row = bytearray()
        for x in range(width):
            v = 90 + (x * 7 + y * 13) % 17
            row += bytes((v - 6, v, v + 8))
        rows.append(bytes(row))
    return Image(width, height, 3, rows)


# Leg angles (dx at the paw) per stride phase: gathered, extended, and in between.
STRIDE = ((-14, 10, -8, 16), (16, -12, 14, -10), (2, -4, 4, -2), (-18, 14, -16, 12), (14, -16, 18, -14))


def draw_dog(scene: Image, at: tuple[int, int], legs: tuple[int, int, int, int], scale: float = 1.0) -> Image:
    """Dark dog silhouette: ellipse torso, head, tail, and four legs whose paws move by ``legs``."""
    rows = [bytearray(r) for r in scene.rows]

    def put(x: float, y: float) -> None:
        px, py = round(at[0] + scale * x), round(at[1] + scale * y)
        if 0 <= px < scene.width and 0 <= py < scene.height:
            rows[py][px * 3 : px * 3 + 3] = bytes((24, 22, 26))

    step = 0.5 / scale
    n = lambda lo, hi: (lo + step * i for i in range(int((hi - lo) / step) + 1))  # noqa: E731
    for y in n(-12, 12):
        for x in n(-34, 34):
            if (x / 34) ** 2 + (y / 12) ** 2 <= 1 or ((x - 38) / 10) ** 2 + ((y + 10) / 8) ** 2 <= 1:
                put(x, y)
    for x in n(-52, -30):
        for y in n(-10, -6):
            put(x, y)
    for hip, paw in zip((-26, -18, 18, 26), legs):
        for t in n(0, 30):
            for w in n(-2.5, 2.5):
                put(hip + paw * t / 30 + w, 6 + t)
    return Image(scene.width, scene.height, 3, [bytes(r) for r in rows])


def gallop(count: int = 4, *, animate: bool, scale_step: float = 0.0, spacing: float = 0.25) -> list[tuple[float, Image]]:
    scene = yard()
    frames = []
    for i in range(count):
        legs = STRIDE[i % len(STRIDE)] if animate else STRIDE[0]
        frames.append((10.0 + i * spacing, draw_dog(scene, (90 + 45 * i, 70 + i), legs, 1.0 + scale_step * i)))
    return frames


class TestHellhoundGaitOracle(unittest.TestCase):
    def test_animating_limbs_pass(self) -> None:
        check = oracles.hellhound_gait_check(gallop(animate=True), yard())
        self.assertTrue(check.ok, check.as_dict())
        self.assertEqual(check.reason, "limbs animate")
        self.assertEqual(len(check.changes), 3)

    def test_rigid_bind_pose_glide_fails_although_it_moves(self) -> None:
        check = oracles.hellhound_gait_check(gallop(animate=False), yard())
        self.assertTrue(check.moved)
        self.assertFalse(check.animated)
        self.assertFalse(check.ok)
        self.assertIn("bind pose", check.reason)
        self.assertLess(check.score, 0.04)

    def test_bind_pose_running_at_the_camera_still_fails(self) -> None:
        check = oracles.hellhound_gait_check(gallop(animate=False, scale_step=0.15), yard())
        self.assertTrue(check.moved)
        self.assertFalse(check.ok, check.as_dict())

    def test_animating_dog_growing_at_the_camera_passes(self) -> None:
        self.assertTrue(oracles.hellhound_gait_check(gallop(animate=True, scale_step=0.1), yard()).ok)

    def test_three_frames_are_enough_and_two_are_not(self) -> None:
        self.assertTrue(oracles.hellhound_gait_check(gallop(3, animate=True), yard()).ok)
        self.assertFalse(oracles.hellhound_gait_check(gallop(3, animate=False), yard()).ok)
        with self.assertRaisesRegex(ValueError, "at least 3"):
            oracles.hellhound_gait_check(gallop(2, animate=True), yard())

    def test_frames_closer_than_200ms_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "200 ms apart"):
            oracles.hellhound_gait_check(gallop(animate=True, spacing=0.1), yard())

    def test_an_idle_or_absent_dog_is_never_graded_as_running(self) -> None:
        scene = yard()
        idle = [(i * 0.25, draw_dog(scene, (150, 70), STRIDE[i])) for i in range(4)]
        check = oracles.hellhound_gait_check(idle, scene)
        self.assertFalse(check.ok)
        self.assertEqual(check.reason, "the dog never moved across the frames")
        empty = oracles.hellhound_gait_check([(i * 0.25, scene) for i in range(4)], scene)
        self.assertFalse(empty.ok)
        self.assertIn("only 0 consecutive complete Hellhound", empty.reason)

    def test_frames_before_entry_and_after_exit_are_dropped(self) -> None:
        scene = yard()
        frames = gallop(animate=True)
        burst = [(9.5, scene), (9.75, draw_dog(scene, (0, 70), STRIDE[1]))] + frames + [(11.25, scene)]
        check = oracles.hellhound_gait_check(burst, scene)
        self.assertTrue(check.ok, check.as_dict())
        self.assertEqual(len(check.path), 4)  # the clipped entry frame and the empty ones are not graded

    def test_background_defaults_to_the_burst_median(self) -> None:
        frames = gallop(5, animate=False)
        self.assertFalse(oracles.hellhound_gait_check(frames).ok)
        self.assertTrue(oracles.hellhound_gait_check(gallop(5, animate=True)).ok)

    def test_fire_trail_flicker_does_not_animate_a_bind_pose_dog(self) -> None:
        frames = []
        for i, (t, image) in enumerate(gallop(animate=False)):
            x = 90 + 45 * i
            flame = solid(14 + 5 * (i % 3), 10 + 6 * (i % 2), (250, 150, 40))
            frames.append((t, paste(image, flame, (max(0, x - 80), 40 + 5 * i))))
        check = oracles.hellhound_gait_check(frames, yard())
        self.assertFalse(check.ok, check.as_dict())


def blast(rgb: tuple[int, int, int], radius: int = 22, core: bool = True) -> Image:
    """A dim scene with a coloured glow (and a clipped white core) in the middle."""
    scene = yard(160, 120)
    rows = [bytearray(bytes(max(0, v - 60) for v in r)) for r in scene.rows]
    for y in range(120):
        for x in range(160):
            d = ((x - 80) ** 2 + (y - 60) ** 2) ** 0.5
            if d <= radius:
                fall = 1 - d / radius
                px = [min(255, round(rows[y][x * 3 + c] + rgb[c] * (0.35 + 0.65 * fall))) for c in range(3)]
                if core and d <= 4:
                    px = [255, 255, 255]
                rows[y][x * 3 : x * 3 + 3] = bytes(px)
    return Image(160, 120, 3, [bytes(r) for r in rows])


DARK = Image(160, 120, 3, [bytes(max(0, v - 60) for v in r) for r in yard(160, 120).rows])
ACID_RGB, CRYO_RGB, CYAN_RGB = (70, 190, 105), (120, 124, 160), (60, 150, 165)


class TestElementalFxOracle(unittest.TestCase):
    def test_signatures_classify_each_element(self) -> None:
        self.assertEqual(oracles.fx_signature(DARK, blast(ACID_RGB)).kind, "acid")
        self.assertEqual(oracles.fx_signature(DARK, blast(CRYO_RGB)).kind, "cryo")
        self.assertEqual(oracles.fx_signature(DARK, blast(CYAN_RGB)).kind, "cryo")  # cyan-dominant
        self.assertEqual(oracles.fx_signature(DARK, DARK).kind, "none")
        self.assertEqual(oracles.fx_signature(DARK, blast((190, 120, 40))).kind, "other")  # plain fire
        self.assertEqual(oracles.fx_signature(DARK, blast((150, 150, 150))).kind, "other")  # white flash

    def test_matched_views_pass_from_different_distances(self) -> None:
        for element, rgb in (("acid", ACID_RGB), ("cryo", CRYO_RGB)):
            near, far = blast(rgb, radius=30), blast(rgb, radius=14)
            check = oracles.elemental_fx_check(element, (DARK, near), (DARK, far))
            self.assertTrue(check.ok, check.as_dict())

    def test_swapped_missing_or_shifted_client_fx_fail(self) -> None:
        acid, cryo = blast(ACID_RGB), blast(CRYO_RGB)
        swapped = oracles.elemental_fx_check("acid", (DARK, acid), (DARK, cryo))
        self.assertFalse(swapped.ok)
        self.assertIn("client drew cryo FX, expected acid", swapped.reason)
        missing = oracles.elemental_fx_check("cryo", (DARK, cryo), (DARK, DARK))
        self.assertFalse(missing.ok)
        self.assertIn("client drew none FX", missing.reason)
        host_missing = oracles.elemental_fx_check("cryo", (DARK, DARK), (DARK, cryo))
        self.assertIn("host drew none FX", host_missing.reason)
        # Both are "acid" hues, but the client's is far more saturated than the host's.
        shifted = oracles.elemental_fx_check("acid", (DARK, blast((100, 170, 120))), (DARK, blast((0, 230, 10))))
        self.assertFalse(shifted.ok)
        self.assertIn("colours differ", shifted.reason)
        with self.assertRaises(ValueError):
            oracles.elemental_fx_check("fire", (DARK, acid), (DARK, acid))

    def test_region_ignores_colour_outside_the_blast(self) -> None:
        # A green HUD or viewmodel in the corner must not turn a missing blast into acid.
        hud = paste(DARK, solid(40, 30, (10, 220, 40)), (118, 88))
        self.assertEqual(oracles.fx_signature(DARK, hud).kind, "acid")
        self.assertEqual(oracles.fx_signature(DARK, hud, (50, 30, 60, 55)).kind, "none")

    def test_peak_picks_the_frame_that_shows_the_element(self) -> None:
        ember = blast((190, 120, 40), radius=34)
        frames = [DARK, blast(ACID_RGB, radius=18), ember]
        self.assertIs(oracles.fx_peak("acid", DARK, frames, step=1), frames[1])
        # No acid frame anywhere: the peak is still not acid, so the check fails.
        peak = oracles.fx_peak("acid", DARK, [DARK, ember], step=1)
        self.assertNotEqual(oracles.fx_signature(DARK, peak).kind, "acid")


class TestVisualScenarioGeometry(unittest.TestCase):
    def test_lane_commands_fit_the_bridge_vocabulary(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "tests" / "scenarios"))
        import _visuals

        lane = _visuals.FACTORY_LANE
        self.assertEqual(bridge.validate_command(lane.spawn_command()), lane.spawn_command())
        self.assertEqual(bridge.validate_command(lane.glide_command()), lane.glide_command())
        self.assertGreaterEqual(_visuals.GAIT_INTERVAL_S, oracles.GAIT_MIN_SPACING_S)
        self.assertEqual(_visuals.pixel_region((0.5, 0.25, 0.25, 0.5), 1280, 720), (640, 180, 320, 360))
        self.assertEqual(_visuals.yaw_to((0, 0, 0), (0, 100, 0)), 90)

    def test_client_visual_scenario_is_nightly_and_needs_a_peer(self) -> None:
        registry = scenarios.discover()
        spec = registry["coop_client_visuals"].spec
        self.assertEqual((spec.tiers, spec.requires_peer), (("nightly",), True))
        self.assertFalse(registry["client_visual_calibration"].spec.requires_peer)

    def test_nightly_matrix_covers_every_map_in_every_mode(self) -> None:
        registry = scenarios.discover()
        maps = {"prototype", "asylum", "sumpf", "factory"}
        for mode, dvars in (("classic", ("bz_enabled", "0")), ("enhanced", ("bz_enabled", "1")), ("gauntlet", ("gauntlet_enabled", "1"))):
            for short in maps:
                spec = registry[f"matrix_{mode}_{short}"].spec
                self.assertEqual((spec.map_name, spec.tiers, spec.launch_cmd), (f"nazi_zombie_{short}", ("nightly",), "+map"))
                self.assertTrue(spec.fresh_boot)
                self.assertIn(dvars, spec.dvars)
        import _matrix

        self.assertEqual(set(_matrix.VERRUCKT.wings), {"north", "south"})
        self.assertEqual({s for wing in _matrix.VERRUCKT.wings.values() for s in wing}, {"perks", "class", "arsenal", "pap"})
        self.assertNotIn("pap", _matrix.DER_RIESE.wings["courtyard"])  # native Pack-a-Punch there
        selected = {s.spec.id for s in scenarios.select(registry, [], "pr")}
        self.assertFalse({sid for sid in selected if sid.startswith("matrix_")})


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
        self.assertNotIn("#129", reg["perk_station_first_buy"].spec.known_issues)  # fixed: plain checks now
        self.assertIn("#122", reg["war_club_swing"].spec.known_issues)
        for loaded in reg.values():
            src = loaded.path.read_text()
            for issue in set(__import__("re").findall(r'known_issue\([^)]*?"(#\d+)"', src, __import__("re").S)):
                self.assertIn(issue, loaded.spec.known_issues, f"{loaded.spec.id} uses undeclared {issue}")


class TestCompanionTiersScenario(unittest.TestCase):
    def test_damage_is_read_from_the_arranged_zombie_only(self) -> None:
        scenarios.discover()
        import _companion_tiers as tiers

        def loss(*healths: int) -> int:
            return tiers.lost_health([oracles.ZombieSample(0, 0, 0, h) for h in healths])

        self.assertEqual(loss(tiers.ZOMBIE_HEALTH, 150), 0)  # a fresh spawn is not damage
        self.assertEqual(loss(tiers.ZOMBIE_HEALTH - 1140, 150, tiers.ZOMBIE_HEALTH), 1140)
        self.assertEqual(loss(), 0)
        self.assertTrue(64 + 46 < tiers.TARGET_DISTANCE < 128)  # Companion out of swing reach, player in the splash

    def test_the_rank_check_uses_the_shipped_fire_intervals(self) -> None:
        scenarios.discover()
        import _companion_tiers as tiers
        from tests.test_bz_companions import _setup

        _, gsc, _ = _setup()
        for short, intervals in tiers.INTERVALS_MS.items():
            specs = [gsc.call("maps\\_bz_rules", "bz_get_companion_tier", t, f"nazi_zombie_{short}") for t in range(3)]
            self.assertEqual(tuple(s.get_field("fire_interval_ms") for s in specs), intervals, short)


class TestCompanionVisualsScenario(unittest.TestCase):
    def setUp(self) -> None:
        scenarios.discover()
        import _companion_visuals

        self.visuals = _companion_visuals

    def test_probe_rows_parse_in_hire_order(self) -> None:
        squad = self.visuals.parse_companions({
            "count": "2",
            "c0": "1/-20,30,1/180/char_rus_guard_chernova_zomb/0/400",
            "c1": "2/5,-6,-527/90/char_ger_ansel_body_zomb/1/0",
        })
        self.assertEqual([(c.ident, c.origin, c.model, c.down) for c in squad], [
            ("1", (-20, 30, 1), "char_rus_guard_chernova_zomb", False),
            ("2", (5, -6, -527), "char_ger_ansel_body_zomb", True),
        ])
        self.assertEqual(self.visuals.parse_companions({"count": "0"}), [])

    def test_view_check_rejects_behind_too_near_too_far_and_other_floors(self) -> None:
        view = self.visuals.in_view
        self.assertTrue(view((0, 0, 0), 0, (100, 60, 0)))  # 31 degrees off centre
        self.assertFalse(view((0, 0, 0), 0, (100, 100, 0)))  # 45 degrees: at the frame's edge
        self.assertFalse(view((0, 0, 0), 0, (-100, 0, 0)))
        self.assertFalse(view((0, 0, 0), 0, (20, 0, 0)))
        self.assertFalse(view((0, 0, 0), 0, (300, 0, 0)))
        self.assertFalse(view((0, 0, 0), 0, (100, 0, 100)))
        self.assertTrue(view((0, 0, 0), 350, (100, 0, 0)))  # wraps at 360
        self.assertTrue(view((0, 0, 0), 180, (-100, 0, 0)))

    def test_all_four_maps_expect_the_bodies_the_mod_hires(self) -> None:
        from tests.gsc_runtime import FakeDvarStore, GscRuntime

        gsc = GscRuntime(REPO_ROOT / "mod", FakeDvarStore())
        for short, models in self.visuals.MODELS.items():
            got = tuple(
                gsc.call("maps\\_bz_companions", "bz_companions_get_character", f"nazi_zombie_{short}", slot).get_field("body")
                for slot in (1, 2, 3)  # solo: slot 0 is the player
            )
            self.assertEqual(got, models, short)
            self.assertIn(f"companion_visuals_{short}", scenarios.discover())


    def test_a_screen_that_stays_black_is_recorded_not_failed(self) -> None:
        for lit, key in ((True, "render_variance"), (False, "frames_skipped")):
            recorded = {}
            ctx = mock.MagicMock()
            outcome = {"return_value": 31.0} if lit else {"side_effect": scenarios.ScenarioFailure("still blank")}
            with mock.patch.object(self.visuals, "wait_rendered", **outcome), mock.patch.object(
                self.visuals.common, "record", lambda _ctx, name, value: recorded.update({name: value})
            ):
                self.visuals.wait_for_picture(ctx)
            self.assertEqual(list(recorded), [key])
        self.assertEqual(scenarios.discover()["companion_visuals_sumpf"].spec.render_timeout_s, 0.0)


class TestDaredevilScenarios(unittest.TestCase):
    def height_run(self, *, strict: bool, **jump) -> list[str]:
        scenarios.discover()  # puts tests/scenarios on the path
        import _daredevil

        clears = jump.pop("clears", True)
        result = dict({"apex": 155, "findings": [], "jump": {"apex": "155"}}, **jump)
        with tempfile.TemporaryDirectory() as tmp:
            spec = scenarios.discover()["daredevil_jump_slam"].spec
            bundle = evidence.EvidenceBundle("x", Path(tmp))
            ctx = scenarios.ScenarioContext(spec, None, None, None, None, bundle, Path(tmp) / "r.json",
                                            strict_known_issues=frozenset({"#121"} if strict else ()))
            _daredevil.check_jump_height(ctx, result, clears, 38)
            return list(bundle.errors)

    def test_scenario_runs_the_shared_jump_height_check(self) -> None:
        source = (REPO_ROOT / "tests/scenarios/daredevil_jump_slam.py").read_text(encoding="utf-8")
        self.assertIn("\n        daredevil.check_jump_height(ctx, ", source)

    def test_strict_121_run_fails_on_low_apex_head_and_every_finding(self) -> None:
        self.assertEqual(self.height_run(strict=True), [])
        for label, jump in {
            "apex_reaches_target": {"apex": 140},
            "apex_clears_zombie_head": {"clears": False},
            "jump_findings_empty": {"findings": ["boost_lost_later"]},
            "apex_not_above_target": {"apex": 170},
        }.items():
            with self.subTest(label):
                errors = self.height_run(strict=True, **dict(jump))
                self.assertEqual([e.split(" ")[0].rstrip(":") for e in errors], [label])
        # Only the strict run proves the height; overshoot is always hard.
        self.assertEqual(self.height_run(strict=False, apex=66, clears=False, findings=["late_application"]), [])
        self.assertEqual(len(self.height_run(strict=False, apex=170)), 1)

    def test_live_height_proof_is_documented_as_strict(self) -> None:
        command = "--scenario daredevil_jump_slam --strict-known-issue 121"
        for path in ("docs/verification.md", "tests/scenarios/daredevil_jump_slam.py"):
            self.assertIn(command, (REPO_ROOT / path).read_text(encoding="utf-8"), path)

    def test_pound_scenarios_cover_der_riese_and_nacht(self) -> None:
        reg = scenarios.discover()
        nacht = reg["daredevil_pound_prototype"].spec
        self.assertEqual((nacht.map_name, nacht.tiers, nacht.launch_cmd), ("nazi_zombie_prototype", ("nightly",), "+map"))
        self.assertEqual(reg["daredevil_jump_slam"].spec.known_issues, ("#121",))
        import _daredevil

        self.assertEqual(set(_daredevil.POUND_KEYS), {"crouch", "melee"})
        self.assertEqual(_daredevil.TARGET_RISE, 156)

    def test_pound_zombie_is_out_of_the_knife_but_inside_the_smallest_slam(self) -> None:
        """At 64u the real knife killed the 150 HP zombie before the slam (``pound_melee_hits=0``)."""
        scenarios.discover()
        import _daredevil
        import daredevil_jump_slam as scenario
        from tests.gsc_runtime import GscRuntime

        gsc = GscRuntime(REPO_ROOT / "mod")
        radius = gsc.call("maps\\_bz_rules", "bz_calc_flopper_slam_radius", 100.0)
        dist = math.dist(scenario.STAND, scenario.POUND_ZOMBIE_AT)
        self.assertGreater(dist, _daredevil.KNIFE_REACH)
        self.assertLess(dist, radius - 40)
        source = (REPO_ROOT / "tests/scenarios/daredevil_jump_slam.py").read_text(encoding="utf-8")
        self.assertIn("pound_each_input(ctx, STAND, FACE_YAW, POUND_ZOMBIE_AT)", source)

    def test_pound_hits_needs_a_live_zombie_in_place_before_the_press(self) -> None:
        scenarios.discover()
        import _daredevil

        spot = (-5, -125, 1)
        good = oracles.ZombieSample(-5, -125, 1, 150)
        self.assertEqual(_daredevil.placed_zombie([oracles.ZombieSample(900, 0, 1, 150), good], spot), good)
        self.assertIsNone(_daredevil.placed_zombie([], spot))
        self.assertIsNone(_daredevil.placed_zombie([oracles.ZombieSample(-5, -110, 1, 150)], spot))
        self.assertIsNone(_daredevil.placed_zombie([oracles.ZombieSample(10, -125, 1, 150)], spot))
        self.assertIsNone(_daredevil.placed_zombie([oracles.ZombieSample(-5, -125, 1, 0)], spot))
        self.assertFalse(_daredevil.zombie_hurt(good, [good], spot))
        self.assertFalse(_daredevil.zombie_hurt(None, [], spot))
        self.assertTrue(_daredevil.zombie_hurt(good, [], spot))
        self.assertFalse(_daredevil.zombie_hurt(good, [oracles.ZombieSample(-5, -60, 1, 150)], spot))  # only moved
        self.assertTrue(_daredevil.zombie_hurt(good, [oracles.ZombieSample(-5, -125, 1, 40)], spot))

    def test_shared_constants_match_the_shipped_rules(self) -> None:
        scenarios.discover()
        import _daredevil
        from tests.gsc_runtime import GscRuntime

        gsc = GscRuntime(Path(__file__).resolve().parent.parent / "mod")
        rules = "maps\\_bz_rules"
        self.assertEqual(gsc.call(rules, "bz_get_daredevil_jump_rise"), _daredevil.TARGET_RISE)
        self.assertGreater(_daredevil.COOLDOWN_S * 1000, gsc.call(rules, "bz_get_daredevil_pound_cooldown_ms"))


class TestBridgeTraceValidation(unittest.TestCase):
    def test_trace_commands(self) -> None:
        self.assertEqual(bridge.validate_command("trace  weapon 40"), "trace weapon 40")
        self.assertEqual(bridge.validate_command("p1 trace origin 80"), "p1 trace origin 80")
        for bad in ("trace weapon 0", "p1 trace origin 81", "trace weapon 81", "trace stance 5", "trace weapon", "trace origin x"):
            with self.subTest(bad), self.assertRaises(bridge.BridgeError):
                bridge.validate_command(bad)


if __name__ == "__main__":
    unittest.main()
