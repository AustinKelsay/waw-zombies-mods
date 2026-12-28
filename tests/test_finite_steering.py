"""Unit tests for the pure, map-agnostic open-space trajectory steerer."""
from __future__ import annotations

import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness.finite_steering import HEADINGS, OpenSpaceSteerer, SteeringDecision
from waw_harness.finite_world import SpatialMap
from waw_harness import playerbot_combat as combat


def _sample(
    eye=(0, 0, 50),
    yaw=0.0,
    targets=(),
    engine_ms=1000,
    weapon="m1carbine",
):
    zombies = tuple(
        combat.ZombieTarget(i + 1, pos) if isinstance(pos, tuple) else pos
        for i, pos in enumerate(targets)
    )
    return combat.CombatSample(
        seq=1,
        epoch=1,
        generation=0,
        engine_ms=engine_ms,
        started=0.0,
        ended=0.0,
        eye=eye,
        yaw=yaw,
        pitch=0.0,
        weapon=weapon,
        clip=8,
        stock=32,
        targets=zombies,
    )


class OpenSpaceSteererTests(unittest.TestCase):
    def test_ads_plant_and_hysteresis(self):
        steerer = OpenSpaceSteerer()
        spatial = SpatialMap()

        # Fresh: nearest=195 >= 190 -> plants for ADS
        d1 = steerer.choose(_sample(targets=[(195, 0, 50)]), spatial, prefer_ads_plant=True)
        self.assertEqual(d1.keys, "")
        self.assertEqual(d1.reason, "ads_plant")

        # Stay planted down to 175u
        d2 = steerer.choose(_sample(targets=[(178, 0, 50)]), spatial, prefer_ads_plant=True)
        self.assertEqual(d2.keys, "")
        self.assertEqual(d2.reason, "ads_plant")

        # Break plant below 175u -> starts evading
        d3 = steerer.choose(_sample(targets=[(160, 0, 50)]), spatial, prefer_ads_plant=True)
        self.assertNotEqual(d3.keys, "")
        self.assertEqual(d3.reason, "open_space")

        # After breaking plant, 195u is NOT enough to re-plant (requires >= 200u)
        d4 = steerer.choose(
            _sample(targets=[(195, 0, 50)]),
            spatial,
            current_heading=d3.heading_rad,
            prefer_ads_plant=True,
        )
        self.assertNotEqual(d4.reason, "ads_plant")
        self.assertNotEqual(d4.keys, "")

        # Above 200u -> re-plants
        d5 = steerer.choose(
            _sample(targets=[(205, 0, 50)]),
            spatial,
            current_heading=d4.heading_rad,
            prefer_ads_plant=True,
        )
        self.assertEqual(d5.keys, "")
        self.assertEqual(d5.reason, "ads_plant")

        # Reloading disables ADS plant
        d6 = steerer.choose(_sample(targets=[(220, 0, 50)]), spatial, reloading=True, prefer_ads_plant=True)
        self.assertNotEqual(d6.keys, "")
        self.assertEqual(d6.reason, "open_space")

    def test_idle_no_threats_thresholds(self):
        steerer = OpenSpaceSteerer()
        spatial = SpatialMap()

        # No zombies, no goal -> no_threats
        d0 = steerer.choose(_sample(targets=[]), spatial)
        self.assertEqual((d0.keys, d0.reason), ("", "no_threats"))

        # Stationary threshold is 175u: 185u is idle, 160u engages
        d1 = steerer.choose(_sample(targets=[(185, 0, 50)]), spatial)
        self.assertEqual((d1.keys, d1.reason), ("", "no_threats"))

        d2 = steerer.choose(_sample(targets=[(160, 0, 50)]), spatial)
        self.assertNotEqual(d2.keys, "")
        self.assertEqual(d2.reason, "open_space")

        # Already moving threshold is 210u: 195u stays moving, 220u stops
        d3 = steerer.choose(_sample(targets=[(195, 0, 50)]), spatial, current_heading=math.pi)
        self.assertNotEqual(d3.keys, "")

        d4 = steerer.choose(_sample(targets=[(220, 0, 50)]), spatial, current_heading=math.pi)
        self.assertEqual((d4.keys, d4.reason), ("", "no_threats"))

        # Reloading threshold is 280u: 250u kites, 300u idles
        d5 = steerer.choose(_sample(targets=[(250, 0, 50)]), spatial, reloading=True)
        self.assertNotEqual(d5.keys, "")

        d6 = steerer.choose(_sample(targets=[(300, 0, 50)]), spatial, reloading=True)
        self.assertEqual((d6.keys, d6.reason), ("", "no_threats"))

    def test_avoids_walls_and_corners_toward_open_space(self):
        steerer = OpenSpaceSteerer()
        spatial = SpatialMap()
        # Zombie is to the west (-100, 0). Player faces west (yaw=180).
        # East (straight backpedal) is a tight corner (rays 14,15,0,1,2 = 55u),
        # while south (ray 12 = 270 deg) is wide open (400u across sector).
        dists = [
            55, 55, 55, 80,   # E, ENE, NE, NNE
            90, 120, 180, 220,  # N, NNW, NW, WNW
            260, 320, 400, 400,  # W, WSW, SW, SSW
            400, 400, 55, 55,  # S, SSE, SE, ESE
        ]
        spatial.record_wall_scan(0.0, 0.0, 50.0, 0.0, dists, engine_ms=1000)

        dec = steerer.choose(_sample(yaw=180.0, targets=[(-100, 0, 50)]), spatial)
        self.assertEqual(dec.reason, "open_space")
        # Facing west (180°): "a" moves south (-90° world), "s" moves east (0° world into corner).
        self.assertNotEqual(dec.keys, "s")
        self.assertIn(dec.keys, ("a", "sa", "wa"))

    def test_hard_wall_filter_rejects_wall_slam_and_detects_cornered(self):
        steerer = OpenSpaceSteerer()
        spatial = SpatialMap()
        # Every direction is blocked by walls < 46u -> cornered!
        spatial.record_wall_scan(0.0, 0.0, 50.0, 0.0, [30] * 16, engine_ms=1000)
        dec = steerer.choose(_sample(targets=[(100, 0, 50)]), spatial)
        self.assertEqual(dec.keys, "")
        self.assertEqual(dec.reason, "cornered")
        self.assertIsNone(dec.heading_rad)

        # Open ONLY north (ray 4 = 90 deg -> key "a" when yaw=0)
        dists = [25] * 16
        dists[4] = 300
        spatial.record_wall_scan(0.0, 0.0, 50.0, 0.0, dists, engine_ms=1100)
        dec2 = steerer.choose(_sample(yaw=0.0, targets=[(100, 0, 50)]), spatial)
        self.assertEqual(dec2.keys, "a")
        self.assertEqual(dec2.reason, "open_space")

    def test_reload_escape_does_not_count_separation_beyond_a_corner(self):
        # Der Riese, Dec 27 tick 235350, reduced to the four nearest threats.
        # That trace had no wall data. Model a corner 49u east and 56u south.
        sample = _sample(
            eye=(293, 234, 107), yaw=157.1, engine_ms=235350,
            targets=[(241, 349, 71), (244, 399, 72), (223, 401, 61), (103, 73, 45)],
        )
        spatial = SpatialMap()
        rays = [49, 53, 69, 128, 400, 400, 400, 400, 400, 146, 79, 61, 56, 61, 69, 53]
        spatial.record_wall_scan(*sample.eye, 47, rays, engine_ms=sample.engine_ms)
        previous = math.radians(sample.yaw + HEADINGS["sa"])
        decision = OpenSpaceSteerer().choose(sample, spatial, current_heading=previous, reloading=True)
        self.assertLess(spatial.ray_clearance(sample.eye, previous), 62)
        self.assertEqual(decision.keys, "wa")
        self.assertGreater(spatial.ray_clearance(sample.eye, decision.heading_rad), 150)

    def test_visited_floor_bonus_stops_at_exposed_wall(self):
        spatial = SpatialMap(visit_xy=8)
        spatial.record_wall_scan(0, 0, 50, 0, [60] + [400] * 15)
        sample = _sample(targets=[(-120, 0, 50)])
        steerer = OpenSpaceSteerer()
        baseline = steerer.choose(sample, spatial).candidate_scores["w"]
        spatial.record_position((80, 0, 50))  # beyond the wall
        self.assertEqual(steerer.choose(sample, spatial).candidate_scores["w"], baseline)
        spatial.record_position((60, 0, 50))
        self.assertGreater(steerer.choose(sample, spatial).candidate_scores["w"], baseline)

    def test_escape_checks_entire_stride_when_turning_past_a_zombie(self):
        # Dec 22 traces, reduced to the nearby targets. The old 35u sample
        # missed the closest approach at 14u, 21u and 47u respectively.
        for tick, eye, yaw, held, targets, clearance in (
            (359350, (-99, -762, 63), 140.62, "d", [(-94, -748, 51), (-124, -781, 50)], 13.1),
            (359850, (-75, -777, 60), -163.05, "sd", [(-82, -750, 51), (-117, -777, 51), (-7, -777, 67)], 23.3),
            (298900, (245, 199, 83), 104.65, "wa", [(256, 259, 79), (186, 191, 43)], 55.1),
        ):
            with self.subTest(tick=tick):
                decision = OpenSpaceSteerer().choose(
                    _sample(eye=eye, yaw=yaw, targets=targets, engine_ms=tick),
                    current_heading=math.radians(yaw + HEADINGS[held]),
                )
                self.assertIn(decision.keys, HEADINGS)
                angle = math.radians(yaw + HEADINGS[decision.keys])
                # Independently sample each unit of the chosen 80u stride.
                path = [(eye[0] + i * math.cos(angle), eye[1] + i * math.sin(angle), eye[2]) for i in range(81)]
                self.assertGreater(min(math.dist(p, foe) for p in path for foe in targets), clearance)

    def test_nearby_zombie_does_not_hide_another_in_the_escape_path(self):
        # Round-three escapes from Dec 22 and 27. A zombie already close
        # to the player used to mask a second one in the proposed stride.
        for tick, eye, yaw, held, targets in (
            (299000, (228, 209, 75), 84.19, "wa",
             [(186, 189, 45), (257, 258, 79), (241, 282, 69), (284, 270, 93)]),
            (359750, (-83, -752, 63), -163.05, "s",
             [(-83, -749, 52), (-117, -767, 49), (-4, -778, 67), (-57, -644, 48)]),
            (236850, (315, 202, 118), 111.78, "d",
             [(294, 229, 93), (281, 275, 87), (264, 298, 81)]),
        ):
            with self.subTest(tick=tick):
                spatial = SpatialMap()
                if tick == 359750:
                    spatial.record_position((0, -735, 78))
                if tick == 236850:
                    # Nearest wall scan from a later Der Riese run at 76.75 s.
                    rays = [117, 127, 146, 260, 400, 400, 261, 223, 185, 219, 261, 400, 93, 101, 132, 107]
                    spatial.record_wall_scan(242, 261, 69, 19, rays)
                decision = OpenSpaceSteerer().choose(
                    _sample(eye=eye, yaw=yaw, targets=targets, engine_ms=tick), spatial,
                    current_heading=math.radians(yaw + HEADINGS[held]),
                )
                self.assertIn(decision.keys, HEADINGS)
                angle = decision.heading_rad
                path = [(eye[0] + i * math.cos(angle), eye[1] + i * math.sin(angle), eye[2]) for i in range(81)]
                for target in targets:
                    limit = min(68.0, math.dist(eye, target) - 6.0)
                    self.assertGreaterEqual(min(math.dist(p, target) for p in path), limit)

    def test_open_lane_does_not_pull_bot_back_into_a_close_pack(self):
        # Round 4 wipes at 340400 and 346150 ms. Both bots held wd into a
        # wide lane despite another clear stride preserving their buffer.
        cases = [
            (
                (73, 546, 57), -39.31, (99, 515, 48),
                [241, 261, 289, 129, 131, 109, 59, 45, 41, 45, 59, 127, 400, 375, 281, 261],
                [(175, 583, 41), (187, 518, 45), (151, 438, 45), (124, 407, 44)],
            ),
            (
                (-282, -133, 57), 60.1, (-281, -148, 48),
                [400, 400, 240, 303, 400, 55, 29, 27, 24, 27, 29, 160, 221, 309, 237, 400],
                [(-247, -51, 45), (-217, -202, 42), (-244, -17, 45)],
            ),
        ]
        for eye, yaw, origin, rays, targets in cases:
            with self.subTest(eye=eye):
                spatial = SpatialMap()
                spatial.record_wall_scan(*origin, -2, rays)
                decision = OpenSpaceSteerer().choose(
                    _sample(eye, yaw, targets), spatial,
                    current_heading=math.radians(yaw + HEADINGS["wd"]),
                )
                heading = decision.heading_rad
                self.assertIsNotNone(heading)
                self.assertGreaterEqual(spatial.ray_clearance(eye, heading), 80)
                x, y, z = eye
                gap = min(
                    math.dist((x + i * math.cos(heading), y + i * math.sin(heading), z), foe)
                    for i in range(81) for foe in targets
                )
                self.assertGreaterEqual(gap, min(100, min(math.dist(eye, f) for f in targets) - 6))

    def test_repeated_stalls_allow_a_clear_half_stride_along_a_wall(self):
        # Der Riese, 333700 ms. The two southbound headings looked open
        # on the rays but both left us pressed against the same corner.
        spatial = SpatialMap()
        spatial.record_wall_scan(-578, 489, 48, -2,
                                 [400, 400, 230, 170, 157, 49, 26, 20, 19, 20, 21, 23, 396, 148, 117, 76],
                                 engine_ms=333150)
        sample = _sample(eye=(-575, 489, 57), yaw=29.41, engine_ms=333700,
                         targets=[(-496, 534, 43), (-491, 548, 45), (-469, 499, 41), (-462, 566, 45)])
        previous = math.radians(sample.yaw + HEADINGS["d"])
        spatial.record_stall((-578, 489, 57), math.radians(27.98 + HEADINGS["sd"]), 333500)
        steerer = OpenSpaceSteerer()
        # One miss should still respect the usual wall cutoff.
        first = steerer.choose(sample, spatial, current_heading=previous, blocked_key="d", reloading=True)
        self.assertEqual(first.keys, "sd")
        spatial.record_stall(sample.eye, previous, sample.engine_ms)
        escape = steerer.choose(sample, spatial, current_heading=previous, blocked_key="d", reloading=True)
        self.assertEqual(escape.keys, "a")
        self.assertGreaterEqual(spatial.ray_clearance(sample.eye, escape.heading_rad), 40)
        # Don't push along the same wall if another zombie fills that gap.
        blocked = _sample(sample.eye, sample.yaw, [*sample.targets, (-594, 524, 48)], sample.engine_ms)
        self.assertNotEqual(steerer.choose(blocked, spatial, current_heading=previous, blocked_key="d",
                                           reloading=True).keys, "a")

    def test_avoids_running_through_zombie(self):
        steerer = OpenSpaceSteerer()
        spatial = SpatialMap()
        # Zombie directly ahead at (60, 0, 50); goal is directly behind zombie at (300, 0).
        # Even with a goal straight east, survival dominates (nearest=60 < 100 -> threat_scale=0)
        # and path clearance penalizes "w".
        dec = steerer.choose(
            _sample(yaw=0.0, targets=[(60, 0, 50)]),
            spatial,
            goal_xy=(300.0, 0.0),
        )
        self.assertEqual(dec.reason, "open_space")
        self.assertNotIn(dec.keys, ("w", "wa", "wd"))
        self.assertLess(dec.candidate_scores["w"], dec.candidate_scores["s"])

    def test_soft_goal_pull_steers_when_safe_and_yields_when_close(self):
        steerer = OpenSpaceSteerer()
        spatial = SpatialMap()
        spatial.record_wall_scan(0.0, 0.0, 50.0, 0.0, [400] * 16, engine_ms=1000)

        # Safe: no zombies, goal to the north (0, 300), yaw=0 -> "a" (90 deg)
        d_free = steerer.choose(_sample(yaw=0.0, targets=[]), spatial, goal_xy=(0.0, 300.0))
        self.assertEqual(d_free.keys, "a")
        self.assertEqual(d_free.reason, "goal_steer")

        # Distant zombie to the south (0, -260), goal to the north (0, 300) -> still steers north!
        d_safe = steerer.choose(
            _sample(yaw=0.0, targets=[(0, -260, 50)]),
            spatial,
            goal_xy=(0.0, 300.0),
        )
        self.assertEqual(d_safe.keys, "a")
        self.assertEqual(d_safe.reason, "goal_steer")

        # Very close zombie to the north (0, 80), goal to the north (0, 300):
        # nearest = 80 < 100 => threat_scale == 0.0 => survival completely overrides goal pull!
        d_close = steerer.choose(
            _sample(yaw=0.0, targets=[(0, 80, 50)]),
            spatial,
            goal_xy=(0.0, 300.0),
        )
        self.assertEqual(d_close.reason, "open_space")
        self.assertIn(d_close.keys, ("d", "sd", "wd"))

    def test_stall_penalty_and_blocked_key_avoidance(self):
        steerer = OpenSpaceSteerer()
        spatial = SpatialMap()
        spatial.record_wall_scan(0.0, 0.0, 50.0, 0.0, [400] * 16, engine_ms=1000)

        # Goal straight ahead (east, key "w"), but we just stalled heading east
        spatial.record_stall((0.0, 0.0, 50.0), 0.0, engine_ms=1000)
        dec = steerer.choose(
            _sample(yaw=0.0, targets=[], engine_ms=1200),
            spatial,
            goal_xy=(300.0, 0.0),
        )
        self.assertNotEqual(dec.keys, "w")

        # Explicit blocked_key is rejected whenever alternatives exist
        dec2 = steerer.choose(
            _sample(yaw=0.0, targets=[], engine_ms=10000),
            spatial,
            goal_xy=(300.0, 0.0),
            blocked_key="w",
        )
        self.assertNotEqual(dec2.keys, "w")

    def test_heading_continuity_and_visited_floor_bonus(self):
        steerer = OpenSpaceSteerer()
        spatial = SpatialMap()
        spatial.record_wall_scan(0.0, 0.0, 50.0, 0.0, [400] * 16, engine_ms=1000)

        # Symmetric zombie straight ahead; current_heading = +90 deg (north, "a") beats -90 deg ("d")
        dec_north = steerer.choose(
            _sample(yaw=0.0, targets=[(120, 0, 50)]),
            spatial,
            current_heading=math.pi / 2,
        )
        self.assertGreater(dec_north.candidate_scores["a"], dec_north.candidate_scores["d"])

        # Symmetric without current_heading, but north end-point is visited floor -> "a" beats "d"
        spatial.record_position((0.0, 80.0, 50.0))
        dec_visited = steerer.choose(
            _sample(yaw=0.0, targets=[(120, 0, 50)]),
            spatial,
        )
        self.assertGreater(dec_visited.candidate_scores["a"], dec_visited.candidate_scores["d"])

    def test_headings_table_complete_and_decision_contains_all_candidates(self):
        self.assertEqual(set(HEADINGS.keys()), {"w", "wa", "a", "sa", "s", "sd", "d", "wd"})
        steerer = OpenSpaceSteerer()
        dec = steerer.choose(_sample(targets=[(120, 0, 50)]), SpatialMap())
        self.assertIsInstance(dec, SteeringDecision)
        self.assertEqual(set(dec.candidate_scores.keys()), set(HEADINGS.keys()) | {""})


if __name__ == "__main__":
    unittest.main()
