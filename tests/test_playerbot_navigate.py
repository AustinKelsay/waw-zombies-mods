"""Offline contracts for engine-guided coarse navigation (#289, operator contract update 2026-12-10).

The navigator steers toward fixed Nacht targets from the probe's own pose (eye and yaw). These tests drive it with
a kinematic 2D stand-in: the look goes through the real MotionEnvelope (fake clock), each walk piece moves the
stand-in, and obstacles refuse motion. No game, device, lease or live frame is touched.
"""

import json
import math
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

from waw_harness import playerbot_navigate as nav  # noqa: E402
from waw_harness import playerbot_repair_trip as repair_trip  # noqa: E402
from waw_harness import playerbot_retrace as retrace  # noqa: E402
from waw_harness.playerbot_motion import BIN_S, MAX_TURN_DEG_PER_S, MotionEnvelope  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "stock_map_entities.json"
STATIONS_SCRIPT = ROOT / "mod" / "maps" / "_bz_stations.gsc"
PROTOTYPE = "nazi_zombie_prototype"


def stock(classname, *, targetname=None, weapon=None):
    entities = json.loads(FIXTURE.read_text(encoding="utf-8"))[PROTOTYPE]
    matches = [e for e in entities if e["classname"] == classname
               and (targetname is None or e.get("targetname") == targetname)
               and (weapon is None or e.get("zombie_weapon_upgrade") == weapon)]
    return matches


class World:
    """Kinematic 2D stand-in. Position and yaw integrate what the navigator dispatched; obstacles refuse motion.

    ``observe`` costs one sample period, as the real probe does, so the tick rate is realistic. The zombie is a
    callable of the clock returning the nearest zombie distance (or None).
    """

    def __init__(self, x=0.0, y=0.0, yaw=0.0, *, obstacles=(), zombie=None):
        self.t = 100.0
        self.x, self.y, self.yaw = x, y, yaw
        self.obstacles = tuple(obstacles)
        self.zombie = zombie or (lambda t: None)
        self.envelope = MotionEnvelope((nav.YAW_DEG_PER_COUNT, .11), clock=lambda: self.t)
        self.walks = []    # (t_start, key, seconds)
        self.packets = []  # (t, yaw_delta)

    def clock(self):
        return self.t

    def sleep(self, seconds):
        self.t += max(0.0, seconds)

    def observe(self):
        self.t += retrace.SAMPLE_S
        return SimpleNamespace(eye=(self.x, self.y, 0.0), yaw=self.yaw, nearest_units=self.zombie(self.t))

    def blocked(self, x, y):
        return any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in self.obstacles)

    def move(self, key, seconds):
        heading = math.radians(self.yaw)
        sign = {"w": 1, "s": -1}.get(key, 0)
        side = {"a": 1, "d": -1}.get(key, 0)
        distance = nav.SPEED_UNITS_S * retrace.SPEED_SCALE[key] * seconds
        steps = max(1, int(distance // 2))
        for _ in range(steps):
            dx = (sign * math.cos(heading) - side * math.sin(heading)) * distance / steps
            dy = (sign * math.sin(heading) + side * math.cos(heading)) * distance / steps
            if self.blocked(self.x + dx, self.y + dy):
                return
            self.x, self.y = self.x + dx, self.y + dy


class Owner:
    """The navigator's one input path. ``look`` paces through the envelope exactly as the port does."""

    def __init__(self, world):
        self.w = world
        self.motion = world.envelope
        self.released = 0
        self.refuse_look = False
        self.refuse_walk = False

    def walk(self, key, seconds):
        if self.refuse_walk:
            return False
        self.w.walks.append((self.w.t, key, seconds))
        self.w.move(key, seconds)
        self.w.t += seconds
        return True

    def look(self, counts):
        if self.refuse_look:
            return 0
        self.w.sleep(self.motion.next_slot_delay())
        applied = self.motion.look(counts, 0)[0]
        if applied:
            delta = applied * self.motion.scales[0]
            self.w.yaw += delta
            self.w.packets.append((self.w.t, delta))
        return applied

    def release(self):
        self.released += 1


def run(world, target, *, radius_s=nav.NAV_MAX_S, owner=None):
    navigator = nav.Navigator(target, started=world.clock(), max_s=radius_s)
    owner = owner or Owner(world)
    evidence = nav.drive(navigator, owner, observe=world.observe, clock=world.clock, sleep=world.sleep)
    return navigator, evidence, owner


def target_at(x, y, *, radius=nav.INTERACT_REACH_UNITS, face=False, name="t"):
    return nav.Target(name, x, y, None, radius, face)


class TargetTableTests(unittest.TestCase):
    def test_kar98k_and_carbine_wall_buys_are_the_stock_weapon_upgrade_triggers(self):
        kar = stock("trigger_use", targetname="weapon_upgrade", weapon="kar98k")
        carbine = stock("trigger_use", targetname="weapon_upgrade", weapon="m1carbine")
        self.assertEqual(len(kar), 1)
        self.assertEqual(len(carbine), 1)
        self.assertEqual(nav.target("kar98k_wall").xyz, tuple(kar[0]["origin"]))
        self.assertEqual(nav.target("m1carbine_wall").xyz, tuple(carbine[0]["origin"]))
        self.assertEqual(nav.target("kar98k_wall").xyz, (-206.0, 242.0, 60.0))
        self.assertEqual(nav.target("m1carbine_wall").xyz, (-94.0, -412.0, 59.0))

    def test_help_door_is_the_midpoint_of_the_stock_zombie_door_pair(self):
        doors = stock("trigger_use", targetname="zombie_door")
        self.assertEqual(len(doors), 2)
        midpoint = tuple(sum(d["origin"][i] for d in doors) / 2 for i in range(2))
        self.assertEqual(nav.target("help_door").xy, midpoint)

    def test_mystery_box_is_the_stock_treasure_chest_trigger(self):
        chests = stock("trigger_use", targetname="treasure_chest_use")
        self.assertEqual(len(chests), 1)
        self.assertEqual(nav.target("mystery_box").xyz, tuple(chests[0]["origin"]))

    def test_station_origins_are_the_literal_spawn_points_in_the_mod_station_specs(self):
        source = STATIONS_SCRIPT.read_text(encoding="utf-8")
        for name, literal in (("station_perks", "( -188, 330, 24 )"), ("station_class", "( 148, 594, 153 )"),
                              ("station_squad", "( 860, 993, 9 )")):
            self.assertIn(literal, source)
            xyz = nav.target(name).xyz
            self.assertEqual(xyz, tuple(float(v) for v in re.findall(r"-?\d+", literal)))

    def test_fighting_spot_is_the_standing_centre_the_repair_trip_already_uses(self):
        self.assertEqual(nav.target("fighting_spot").xy, repair_trip.STANDING_CENTRE)

    def test_a_board_target_is_its_barricade_origin_within_the_repair_trigger(self):
        barricades = repair_trip.load_barricades()
        board = repair_trip.choose_window(barricades, spawn=repair_trip.load_spawn())
        target = nav.board_target(board)
        self.assertEqual(target.xyz, tuple(board["origin"]))
        self.assertEqual(target.radius, board["barricade_footprint"]["radius"])
        self.assertGreater(target.radius, nav.INTERACT_REACH_UNITS, "the walk must reach the 36-unit trigger, not 28")
        self.assertTrue(target.face)

    def test_every_target_has_a_positive_radius_and_an_unknown_name_is_refused(self):
        for name, value in nav.NACHT_TARGETS.items():
            self.assertGreater(value.radius, 0, name)
        with self.assertRaises(KeyError):
            nav.target("teleport_here")


class BearingTests(unittest.TestCase):
    def test_bearing_error_wraps_into_plus_minus_180(self):
        self.assertAlmostEqual(nav.wrap(190.0), -170.0)
        self.assertAlmostEqual(nav.wrap(-190.0), 170.0)
        self.assertAlmostEqual(nav.wrap(45.0), 45.0)

    def test_turn_counts_produce_the_requested_yaw_within_one_count(self):
        for err in (-170.0, -30.0, -4.0, 4.0, 30.0, 150.0):
            counts = round(err / nav.YAW_DEG_PER_COUNT)
            self.assertLessEqual(abs(counts * nav.YAW_DEG_PER_COUNT - err), abs(nav.YAW_DEG_PER_COUNT) / 2 + 1e-9)

    def test_a_positive_error_turns_yaw_up_under_the_signed_calibration(self):
        # Yaw follows atan2 (x east, y north). A target to the left (bearing above yaw) needs positive yaw change.
        counts = round(20.0 / nav.YAW_DEG_PER_COUNT)
        self.assertGreater(counts * nav.YAW_DEG_PER_COUNT, 0)

    def test_frame_splits_a_target_into_forward_and_right_components(self):
        lateral, forward = nav._frame(0.0, -100.0, 0.0)   # straight to the right of +x heading
        self.assertAlmostEqual(forward, 0.0)
        self.assertGreater(lateral, 0)


class NavigatorTickTests(unittest.TestCase):
    def test_a_pose_inside_the_radius_arrives_without_a_walk_piece(self):
        navigator = nav.Navigator(target_at(20.0, 0.0), started=0.0)
        command = navigator.tick(1.0, (0.0, 0.0, 0.0), 0.0)
        self.assertEqual(command.kind, "done")
        self.assertEqual(navigator.outcome, "arrived")
        self.assertLessEqual(navigator.arrival["units"], nav.INTERACT_REACH_UNITS)

    def test_a_facing_target_turns_until_it_faces_the_target_before_arriving(self):
        navigator = nav.Navigator(target_at(10.0, 0.0, face=True), started=0.0)
        command = navigator.tick(1.0, (0.0, 0.0, 0.0), 90.0)
        self.assertEqual(command.kind, "turn")
        self.assertIsNone(navigator.outcome)

    def test_no_engine_pose_fails_closed(self):
        navigator = nav.Navigator(target_at(300.0, 0.0), started=0.0)
        command = navigator.tick(1.0, None, None)
        self.assertEqual(command.kind, "done")
        self.assertEqual(navigator.abort_reason, "no_engine_sample")

    def test_a_zombie_inside_the_threat_radius_aborts_before_any_piece(self):
        navigator = nav.Navigator(target_at(300.0, 0.0), started=0.0)
        command = navigator.tick(1.0, (0.0, 0.0, 0.0), 0.0, nearest_units=nav.THREAT_UNITS - 1)
        self.assertEqual(command.kind, "done")
        self.assertEqual(navigator.abort_reason, "zombie_closed")

    def test_a_zombie_just_outside_the_threat_radius_does_not_abort(self):
        navigator = nav.Navigator(target_at(300.0, 0.0), started=0.0)
        command = navigator.tick(1.0, (0.0, 0.0, 0.0), 0.0, nearest_units=nav.THREAT_UNITS + 1)
        self.assertEqual(command.kind, "walk")

    def test_the_time_cap_aborts_a_navigation_that_runs_too_long(self):
        navigator = nav.Navigator(target_at(300.0, 0.0), started=0.0, max_s=5.0)
        command = navigator.tick(6.0, (0.0, 0.0, 0.0), 0.0)
        self.assertEqual(command.kind, "done")
        self.assertEqual(navigator.abort_reason, "time_cap")

    def test_every_walk_piece_is_positive_and_within_the_port_action_bound(self):
        navigator = nav.Navigator(target_at(300.0, 0.0), started=0.0)
        command = navigator.tick(1.0, (0.0, 0.0, 0.0), 0.0)
        self.assertEqual(command.kind, "walk")
        self.assertEqual(command.key, "w")
        self.assertGreater(command.seconds, 0)
        self.assertLessEqual(command.seconds, nav.PIECE_MAX_S)
        self.assertLessEqual(nav.PIECE_MAX_S, retrace.MAX_HOLD_S)
        self.assertLessEqual(nav.SIDE_STEP_S, nav.PIECE_MAX_S)

    def test_a_long_turn_after_a_forward_piece_is_not_read_as_an_obstacle(self):
        # Walk forward once, then turn in place for longer than the stall window: that is not a blocked path.
        navigator = nav.Navigator(target_at(300.0, 0.0), started=0.0)
        self.assertEqual(navigator.tick(10.0, (0.0, 0.0, 0.0), 0.0).kind, "walk")
        for t in (10.5, 11.2, 11.9):
            command = navigator.tick(t, (0.0, 0.0, 0.0), 90.0)
            self.assertEqual(command.kind, "turn", t)
        self.assertIsNone(navigator.outcome)
        self.assertEqual(navigator.side_steps, 0)

    def test_a_target_on_another_floor_is_refused_without_a_walk(self):
        navigator = nav.Navigator(nav.target("station_class"), started=0.0)
        command = navigator.tick(1.0, (148.0, 500.0, 0.0), 0.0)
        self.assertEqual(command.kind, "done")
        self.assertEqual(navigator.abort_reason, "other_floor")
        self.assertEqual(nav.target("station_class").floor, "upper")
        self.assertEqual(nav.target("kar98k_wall").floor, "ground")

    def test_floor_any_target_aborts_other_floor_when_z_diff_exceeds_z_tol(self):
        upstairs = nav.Target("upstairs_station", 148.0, 594.0, 153.0, nav.INTERACT_REACH_UNITS, face=False, floor="any")
        navigator = nav.Navigator(upstairs, started=0.0)
        command = navigator.tick(1.0, (148.0, 594.0, 50.0), 0.0)
        self.assertEqual(command.kind, "done")
        self.assertEqual(navigator.outcome, "aborted")
        self.assertEqual(navigator.abort_reason, "other_floor")

    def test_floor_any_target_arrives_when_eye_z_is_within_z_tol(self):
        upstairs = nav.Target("upstairs_station", 148.0, 594.0, 153.0, nav.INTERACT_REACH_UNITS, face=False, floor="any")
        navigator = nav.Navigator(upstairs, started=0.0)
        command = navigator.tick(1.0, (148.0, 594.0, 195.0), 0.0)
        self.assertEqual(command.kind, "done")
        self.assertEqual(navigator.outcome, "arrived")
        self.assertIsNone(navigator.abort_reason)
        self.assertEqual(navigator.arrival["z_diff"], 42.0)

    def test_a_large_bearing_error_turns_before_walking(self):
        navigator = nav.Navigator(target_at(-300.0, 0.0), started=0.0)
        command = navigator.tick(1.0, (0.0, 0.0, 0.0), 0.0)
        self.assertEqual(command.kind, "turn")
        self.assertLessEqual(abs(abs(command.counts * nav.YAW_DEG_PER_COUNT) - 180.0), abs(nav.YAW_DEG_PER_COUNT))


class SyntheticTrackTests(unittest.TestCase):
    def test_a_turn_to_a_target_behind_stays_inside_the_motion_envelope(self):
        world = World(yaw=0.0)
        navigator, evidence, _ = run(world, target_at(-300.0, 0.0, face=False))
        self.assertEqual(navigator.outcome, "arrived")
        packets = world.packets
        self.assertGreaterEqual(len(packets), 10)
        speeds = [abs(delta) / BIN_S for _, delta in packets]
        self.assertLessEqual(max(speeds), MAX_TURN_DEG_PER_S + 1e-6)
        self.assertLessEqual(max(speeds), 100.0)
        pairs = list(zip(packets, packets[1:]))
        for (t0, d0), (t1, d1) in pairs:
            if t1 - t0 <= BIN_S * 1.2:
                self.assertLessEqual(abs(abs(d1) - abs(d0)) / BIN_S, 30.0 + 1e-6)

    def test_walking_reaches_a_target_300_units_ahead_inside_the_radius(self):
        world = World()
        navigator, evidence, owner = run(world, target_at(300.0, 0.0))
        self.assertEqual(navigator.outcome, "arrived")
        self.assertLessEqual(evidence["arrival"]["units"], nav.INTERACT_REACH_UNITS)
        self.assertTrue(all(key == "w" for _, key, _ in world.walks))
        self.assertTrue(all(0 < seconds <= nav.PIECE_MAX_S for _, _, seconds in world.walks))

    def test_a_facing_target_ends_with_the_yaw_pointed_at_it(self):
        world = World(yaw=60.0)
        navigator, evidence, _ = run(world, target_at(200.0, 0.0, face=True))
        self.assertEqual(navigator.outcome, "arrived")
        self.assertLess(abs(nav.wrap(0.0 - world.yaw)), nav.TURN_TOL_DEG + 1e-9)
        self.assertGreater(len(world.packets), 0)

    def test_a_small_lateral_offset_is_closed_with_strafe_corrections(self):
        # At yaw 0 the target at +y is to the LEFT of the heading, so the correction is a left strafe ("a").
        world = World()
        navigator, evidence, _ = run(world, target_at(120.0, 25.0))
        self.assertEqual(navigator.outcome, "arrived")
        keys = {key for _, key, _ in world.walks}
        self.assertIn("a", keys)
        self.assertLessEqual(evidence["arrival"]["units"], nav.INTERACT_REACH_UNITS)

    def test_one_obstacle_is_side_stepped_and_the_walk_continues(self):
        world = World(obstacles=[(60.0, -50.0, 200.0, 50.0)])
        navigator, evidence, _ = run(world, target_at(300.0, 0.0))
        self.assertEqual(navigator.outcome, "arrived")
        self.assertGreaterEqual(navigator.side_steps, 1)
        self.assertLessEqual(navigator.side_steps, nav.MAX_SIDE_STEPS)
        self.assertTrue(any(key in ("a", "d") for _, key, _ in world.walks))

    def test_a_fully_blocked_path_aborts_after_the_bounded_side_steps(self):
        world = World(obstacles=[(60.0, -5000.0, 200.0, 5000.0)])
        navigator, evidence, _ = run(world, target_at(300.0, 0.0))
        self.assertEqual(navigator.outcome, "aborted")
        self.assertEqual(navigator.abort_reason, "blocked")
        self.assertEqual(navigator.side_steps, nav.MAX_SIDE_STEPS)

    def test_a_side_step_keeps_one_side_for_the_whole_obstacle(self):
        world = World(obstacles=[(60.0, -5000.0, 200.0, 5000.0)])
        navigator, _, _ = run(world, target_at(300.0, 0.0))
        sides = {key for _, key, _ in world.walks if key in ("a", "d")}
        self.assertEqual(len(sides), 1)
        self.assertEqual(navigator.side_steps, nav.MAX_SIDE_STEPS)

    def test_an_opposite_strafe_waits_out_the_reversal_dwell(self):
        navigator = nav.Navigator(target_at(120.0, 25.0), started=0.0)
        first = navigator.tick(10.0, (0.0, 0.0, 0.0), 0.0)
        self.assertEqual((first.kind, first.key), ("walk", "a"))
        # The bot has drifted to the other side of the line: the correction is now a right strafe.
        early = navigator.tick(10.1, (0.0, 40.0, 0.0), 0.0)
        self.assertEqual(early.kind, "wait")
        late = navigator.tick(10.0 + nav.REVERSAL_DWELL_S, (0.0, 40.0, 0.0), 0.0)
        self.assertEqual((late.kind, late.key), ("walk", "d"))

    def test_a_turn_that_never_closes_aborts_as_turn_stalled(self):
        world = World(yaw=0.0)
        owner = Owner(world)
        owner.refuse_look = True
        navigator, evidence, _ = run(world, target_at(-300.0, 0.0), owner=owner)
        self.assertEqual(navigator.outcome, "aborted")
        self.assertEqual(navigator.abort_reason, "turn_stalled")

    def test_a_refused_walk_fails_closed_and_releases_every_key(self):
        world = World()
        owner = Owner(world)
        owner.refuse_walk = True
        navigator, evidence, _ = run(world, target_at(300.0, 0.0), owner=owner)
        self.assertEqual(navigator.abort_reason, "input_refused")
        self.assertGreaterEqual(owner.released, 1)

    def test_a_zombie_closing_mid_walk_aborts_and_a_later_navigation_resumes_from_the_new_pose(self):
        zombie_on = {"near": True}
        world = World(zombie=lambda t: 300.0 if zombie_on["near"] and t > 101.0 else None)
        navigator, evidence, owner = run(world, target_at(300.0, 0.0))
        self.assertEqual(navigator.outcome, "aborted")
        self.assertEqual(navigator.abort_reason, "zombie_closed")
        after_abort = world.x
        zombie_on["near"] = False
        resumed, _, _ = run(world, target_at(300.0, 0.0), owner=owner)
        self.assertEqual(resumed.outcome, "arrived")
        self.assertGreater(world.x, after_abort)

    def test_the_evidence_records_the_start_pose_the_arrival_and_a_bounded_path(self):
        world = World(x=5.0, y=-3.0, yaw=0.0)
        navigator, evidence, _ = run(world, target_at(200.0, -3.0))
        self.assertEqual(evidence["start"], [5.0, -3.0, 0.0])
        self.assertEqual(evidence["outcome"], "arrived")
        self.assertIsNotNone(evidence["arrival"])
        self.assertGreater(len(evidence["path"]), 1)
        self.assertLessEqual(len(evidence["path"]), nav.PATH_MAX)


if __name__ == "__main__":
    unittest.main()
