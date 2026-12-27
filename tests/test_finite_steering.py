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
