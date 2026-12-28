"""Integration & contract tests for the hard-cut generic Reflex controller."""
from __future__ import annotations

from contextlib import nullcontext
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness import finite_reflex as reflex_mod
from waw_harness import finite_replay as replay_mod
from waw_harness.input import GameWindow
from waw_harness.logtail import LogTail
from waw_harness.playerbot_combat import CombatSample, ZombieTarget


def _make_sample(seq=1, engine_ms=1000, eye=(0, 0, 60), yaw=0.0, pitch=0.0,
                 weapon="m1carbine", clip=15, stock=90, targets=(), weapon_busy=False):
    return CombatSample(
        seq=seq, epoch=1, generation=1, engine_ms=engine_ms,
        started=10.0 + seq * 0.1, ended=10.0 + seq * 0.1 + 0.01,
        eye=eye, yaw=yaw, pitch=pitch, weapon=weapon, clip=clip, stock=stock,
        targets=tuple(targets), weapon_busy=weapon_busy,
    )


class GenericReflexTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.tail = LogTail(None)
        self.tail.feed(
            "Loading fastfile 'nazi_zombie_factory_load'\n"
            "------ Server Initialization ------\n"
            "BZ_EVENT|ROUND_START|round=2;players=1\n"
            "GAUNTLET_EVENT|POINTS_APPLIED|points=2600\n"
        )
        self.engine = Mock(tail=self.tail, appdata=self.out, owns_prefix=True)
        self.x = Mock()
        self.x.is_focused.return_value = True
        self.x.hold_until.return_value = None
        self.player = Mock(
            engine=self.engine,
            x=self.x,
            out=self.out,
            win=GameWindow(1, "CoDWaW", (0, 0), (1280, 720)),
            stage_cursor=0,
        )
        self.player.elapsed.return_value = 12.0
        self.reflex = reflex_mod.Reflex(self.player)
        # Stub bridge probes so unit tests stay deterministic without F11 waits.
        self.reflex.ctx.bridge.send = Mock(side_effect=RuntimeError("offline_unit_test"))

    def test_parse_order_validates_goals_styles_and_extended_fields(self):
        self.assertEqual(
            reflex_mod.parse_order('{"goal":"thompson","style":"aggressive","first":"save_gun"}'),
            {"goal": "thompson", "style": "aggressive", "first": "save_gun"},
        )
        self.assertEqual(
            reflex_mod.parse_order('{"goal":"explore","style":"mobile","perk":["juggernog","t2:brawler"],"tactics":["sprint","grenade"]}'),
            {"goal": "explore", "style": "mobile", "perk": ["juggernog", "t2:brawler"], "tactics": ["sprint", "grenade"]},
        )
        for bad in (
            '{"goal":"unknown","style":"aggressive"}',
            '{"goal":"center","style":"aggressive","first":"save_gun"}',
            '{"goal":"center","style":"aggressive","extra":1}',
            '{"goal":"perks","style":"aggressive","perk":"not_a_perk"}',
            '{"goal":"class","style":"mobile","class_id":["broker"]}',
            '{"goal":"pap","style":"mobile","pap":{}}',
            '{"goal":"explore","style":"mobile","wall_item":[]}',
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                reflex_mod.parse_order(bad)

    def test_der_riese_wall_trip_turns_when_combat_yields_the_camera(self):
        # First lost turn from the live run. The nearest zombie is 243.8 units away.
        sample = _make_sample(seq=882, engine_ms=52250, eye=(-44, 426, 153), yaw=18.87,
                              pitch=27.16, weapon="zombie_colt", clip=6, stock=24,
                              targets=(ZombieTarget(679, (167, 483, 45)), ZombieTarget(682, (-149, -327, 28))))
        self.reflex.set_order({"goal": "center", "style": "aggressive"})
        wall = reflex_mod.nav.Target("wall_gewehr43", 61, 521, 65, 28, face=True, floor="any")
        self.reflex.goal_planner.plan = Mock(return_value=Mock(key="stock_wall:gewehr43", target=wall))
        with patch.object(reflex_mod.combat, "sample_game", return_value=sample):
            self.reflex.tick()
        rows = replay_mod.load_trace(self.out / "trace.jsonl")
        self.assertFalse(rows[0]["context"]["combat_enabled"])
        self.assertEqual(rows[0]["plan"]["aim"]["source"], "navigation")
        self.x.move_relative.assert_called_once()
        self.assertTrue(replay_mod.replay_trace(rows)[0]["matches_recorded"])

    def test_starter_trip_uses_measured_descent_before_the_railing(self):
        bot = self.reflex
        target = reflex_mod.nav.Target("rifle", 61, 521, 65, 30, floor="any")
        goal = Mock(key="stock_wall:gewehr43", target=target, reason="arm_starter_weapon")
        bot.goal_planner.plan = Mock(return_value=goal)
        bot.world.spatial.record_wall_scan(23, 99, 143, 93, [400] * 16, drops=(95,) * 3 + (0,) * 13)
        sample = _make_sample(eye=(23, 99, 153), yaw=85, weapon="zombie_colt")
        move, aim, use = bot._propose_navigation(sample, 310, 1.0, "aggressive", set())
        self.assertEqual((move.reason, move.keys, aim, use), ("nav_descent", "wd", None, None))
        self.assertEqual(bot.active_goal, goal)

    def test_only_lower_threats_interrupt_wall_trip_without_lateral_drift(self):
        # The first combat tick on the Dec 28 Der Riese wall trip. Strafing
        # left here carried the player into the rail at y=446, still upstairs.
        bot = self.reflex
        bot.set_order({"goal": "center", "style": "aggressive"})
        bot.world.interactables.ingest_probe_records([
            {"group": "stock_walls", "list": "zombie_m1carbine/480,31,129|zombie_gewehr43/61,521,65"},
        ], map_name=bot.world.map_name)
        bot.world.spatial.record_wall_scan(31, 191, 143, 93, [400, 355, 400, 400, 295, 300] + [400] * 10)
        below = (ZombieTarget(683, (138, 360, 45)), ZombieTarget(682, (150, 405, 44)))
        sample = _make_sample(seq=900, engine_ms=53000, eye=(30, 187, 153), yaw=84.87,
                              weapon="zombie_colt", clip=6, stock=24, targets=below)
        with patch.object(reflex_mod.combat, "sample_game", return_value=sample), \
             patch.object(reflex_mod.time, "monotonic", return_value=sample.ended):
            bot.tick()
        rows = replay_mod.load_trace(self.out / "trace.jsonl")
        self.assertEqual(rows[0]["context"]["goal"], "stock_wall:gewehr43")
        self.assertEqual(rows[0]["dispatched"]["keys"], "")
        self.assertTrue(rows[0]["context"]["combat_enabled"])
        self.assertEqual(rows[0]["plan"]["aim"]["source"], "combat")
        self.assertTrue(replay_mod.replay_trace(rows)[0]["matches_recorded"])

    def test_stop_above_wall_is_brief_and_yields_to_same_floor_or_close_threats(self):
        bot = self.reflex
        target = reflex_mod.nav.Target("wall_gewehr43", 61, 521, 65, 28, face=True, floor="any")
        goal = Mock(key="stock_wall:gewehr43", target=target, reason="arm_starter_weapon")
        bot.goal_planner.plan = Mock(return_value=goal)
        below = ZombieTarget(1, (138, 360, 45))

        def move(now, targets=(below,), clip=6):
            sample = _make_sample(eye=(30, 187, 153), weapon="zombie_colt", clip=clip, targets=targets)
            nearest = min(math.dist(t.position, sample.eye) for t in targets)
            return bot._propose_navigation(sample, nearest, now, "aggressive", set())[0]

        self.assertEqual(move(10).reason, "hold_high_ground")
        self.assertIsNone(move(10.1, targets=(below, ZombieTarget(2, (190, 187, 153)))))
        self.assertIsNone(move(10.2, targets=(ZombieTarget(1, (70, 187, 45)),)))
        self.assertIsNone(move(10.3, clip=0))
        self.assertIsNone(move(13.1))

    def test_walk_only_approach_finishes_without_aiming_or_using_station(self):
        bot = self.reflex
        goal = Mock(key="approach:perks", target=reflex_mod.nav.Target("approach", 0, 0, 60, 50),
                    interact_action=None)
        bot.goal_planner.plan = Mock(return_value=goal)
        proposals = bot._propose_navigation(_make_sample(pitch=36), math.inf, 10, "aggressive", set())
        self.assertEqual(proposals, (None, None, None))
        self.assertIsNone(bot.route)
        self.assertIsNone(bot.active_goal)

    def test_obstacle_bypass_respects_route_deadline_across_combat(self):
        bot = self.reflex
        goal = Mock(key="station:perks:perk:quick_revive", target=reflex_mod.nav.target("station_perks"))
        bot.goal_planner.plan = Mock(return_value=goal)
        bot.goal_planner.note_unreachable = Mock()
        bot.steerer.choose = Mock(return_value=Mock(keys="d"))
        bot._blocked_key = "w"

        def move(now, nearest=math.inf):
            return bot._propose_navigation(_make_sample(), nearest, now, "aggressive", set())[0]

        self.assertEqual(move(10).reason, "nav_obstacle_bypass")
        self.assertIsNone(move(37, nearest=80))  # One second of navigation left.
        self.assertEqual(move(80).reason, "nav_obstacle_bypass")
        self.assertIsNone(move(82))
        bot.goal_planner.note_unreachable.assert_called_once_with(goal.key, 82, reason="time_cap")
        self.assertIsNone(bot.route)

    def test_wall_use_faces_the_offer_after_coasting_to_a_stop(self):
        # A Der Riese run lined up while walking, then coasted 25 units
        # before Use. The rifle prompt was visible but the purchase failed.
        bot = self.reflex
        target = reflex_mod.nav.Target("wall_gewehr43", 61, 521, 65, 30, face=True)
        goal = Mock(key="stock_wall:gewehr43", target=target, interact_action="stock_wall", payload={})
        bot.goal_planner.plan = Mock(return_value=goal)
        bot._held_keys = "w"
        def approach(y, yaw=119.18):
            sample = _make_sample(eye=(73, y, 57), yaw=yaw)
            return bot._propose_navigation(sample, math.inf, 10, "aggressive", set())
        self.assertIsNone(approach(496)[2])
        bot._held_keys = ""
        self.assertIsNone(approach(507)[2])
        self.assertIsNone(approach(521)[2])
        self.assertEqual(approach(521)[1].reason, "nav_turn")
        self.assertEqual(approach(521, 180)[2].action, "stock_wall")

    def test_tick_records_full_trace_and_replays_cleanly_offline(self):
        self.reflex.set_order({"goal": "hold", "style": "aggressive"})
        # Seed a 16-ray wall scan: wall on the west (180 deg = ray 8), open east/north/south.
        rays = [400] * 16
        rays[8] = 35
        self.reflex.world.spatial.record_wall_scan(0, 0, 60, 10, rays, engine_ms=1000)

        samples = [
            _make_sample(seq=1, engine_ms=1000, eye=(0, 0, 60), yaw=0.0,
                         targets=(ZombieTarget(1, (120, 40, 60)),)),
            _make_sample(seq=2, engine_ms=1100, eye=(0, 10, 60), yaw=0.0,
                         targets=(ZombieTarget(1, (110, 35, 60)),)),
            _make_sample(seq=3, engine_ms=1500, eye=(0, 20, 60), yaw=18.4,
                         targets=(ZombieTarget(1, (100, 30, 60)),)),
        ]
        now_seq = [10.12, 10.22, 10.62]
        with patch.object(reflex_mod.combat, "sample_game", side_effect=samples), \
             patch.object(reflex_mod.time, "monotonic", side_effect=lambda: now_seq[0] if len(now_seq) == 1 else now_seq.pop(0)), \
             patch.object(reflex_mod.combat, "dispatch_combat", return_value=True):
            for _ in range(3):
                self.reflex.tick()

        trace_path = self.out / "trace.jsonl"
        self.assertTrue(trace_path.is_file())
        records = replay_mod.load_trace(trace_path)
        self.assertEqual(len(records), 3)
        # Tick 1 issues a look; Tick 2 (100ms later, yaw unchanged) MUST NOT double-queue a look!
        self.assertIsNotNone(records[0]["dispatched"]["look"])
        self.assertIsNone(records[1]["dispatched"]["look"])
        reasons_t2 = {r["reason"] for r in records[1]["plan"]["rejections"]}
        self.assertIn("look_in_flight", reasons_t2)

        summary = replay_mod.summarize_trace(records)
        self.assertEqual(summary["double_queued_look_violations"], 0)
        self.assertEqual(summary["sprint_during_reload_violations"], 0)
        # Replaying the recorded trace offline succeeds with zero invariant violations.
        replayed = replay_mod.replay_trace(records)
        self.assertEqual(len(replayed), 3)
        self.assertTrue(all(t["matches_recorded"] for t in replayed))

    def test_replay_respects_navigation_and_pre_dispatch_reload_state(self):
        self.reflex.set_order({"goal": "center", "style": "aggressive"})
        # A target in range but distant enough to keep shopping.
        distant = _make_sample(targets=(ZombieTarget(42, (440, 120, 60)),))
        nav = reflex_mod.arbiter.MovementProposal(keys="w", source="navigation", priority=30)
        dry = _make_sample(seq=2, engine_ms=1100, clip=3)
        with patch.object(reflex_mod.combat, "sample_game", side_effect=[distant, dry]), \
             patch.object(reflex_mod.time, "monotonic", side_effect=[10.12, 10.22]), \
             patch.object(self.reflex, "_propose_navigation", side_effect=[(nav, None, None), (None, None, None)]), \
             patch.object(self.reflex, "_dispatch_weapon", return_value=True):
            self.reflex.tick()
            self.reflex.tick()
        records = replay_mod.load_trace(self.out / "trace.jsonl")
        self.assertFalse(records[0]["proposals"]["weapon"])
        self.assertEqual(records[1]["dispatched"]["weapon_action"], "reload")
        self.assertEqual([t["matches_recorded"] for t in replay_mod.replay_trace(records)], [True, True])
        self.assertTrue(records[1]["context"]["want_reload_window"])

    def test_legacy_trace_records_fire_deadline_after_the_shot(self):
        self.reflex.set_order({"goal": "hold", "style": "aggressive"})
        target = ZombieTarget(42, (120, 0, 60))
        samples = [_make_sample(seq=i, engine_ms=ms, targets=(target,))
                   for i, ms in [(1, 1000), (2, 1100)]]
        with patch.object(reflex_mod.combat, "sample_game", side_effect=samples), \
             patch.object(reflex_mod.time, "monotonic", side_effect=[10.12, 10.22]), \
             patch.object(self.reflex, "_dispatch_weapon", return_value=True):
            self.reflex.tick()
            self.reflex._next_rifle_ms = 1300
            self.reflex.tick()
        records = replay_mod.load_trace(self.out / "trace.jsonl")
        self.assertEqual([r["plan"]["weapon"]["action"] for r in records], ["fire", "wait"])
        for record in records:
            ctx = record["context"]
            del ctx["combat_enabled"]
            ctx["next_fire_ms"] = 1300
        self.assertTrue(all(t["matches_recorded"] for t in replay_mod.replay_trace(records)))

    def test_gewehr_tracks_a_crossing_target_at_sighted_sensitivity(self):
        bot = self.reflex
        self.x.hold_button.return_value = nullcontext()
        # Measured on Der Riese. Once sighted, 0.04 degrees per count
        # puts a 3.4 degree correction within the 4.5-unit fire tolerance.
        target = ZombieTarget(7, (210, -12, 50))
        def observe(t, yaw):
            return _make_sample(engine_ms=t, weapon="zombie_gewehr43", yaw=yaw, targets=(target,))
        samples = [observe(1400, 0), observe(1500, -3.28), None]
        with patch.object(reflex_mod.combat, "sample_game", side_effect=samples), \
             patch.object(reflex_mod.combat, "dispatch_combat", return_value=True) as fire:
            self.assertTrue(bot.aim_rifle(observe(1000, 0), 7))
        self.x.move_relative.assert_called_once_with(82, 0)
        self.assertAlmostEqual(bot.arbiter.look_flight[3], -3.28)
        fire.assert_called_once()

    def test_failed_ads_shot_still_leaves_a_camera_correction_in_flight(self):
        self.reflex.set_order({"goal": "hold", "style": "aggressive"})
        first = _make_sample(weapon="kar98k", clip=5, targets=(ZombieTarget(1, (300, 0, 49)),))
        second = _make_sample(seq=2, engine_ms=1100, weapon="kar98k", clip=5,
                              targets=(ZombieTarget(2, (300, 80, 49)),))

        def lost_target(proposal, sample, *_):
            self.assertEqual(proposal.action, "ads_fire")
            self.reflex.arbiter.commit_look(sample, 10.18, 60, 0)
            return False

        with patch.object(reflex_mod.combat, "sample_game", side_effect=[first, second]), \
             patch.object(reflex_mod.time, "monotonic", side_effect=[10.12, 10.22]), \
             patch.object(self.reflex, "_dispatch_weapon", side_effect=lost_target):
            self.reflex.tick()
            self.reflex.tick()
        records = replay_mod.load_trace(self.out / "trace.jsonl")
        self.assertIn("ads_look_flight", records[0]["dispatched"])
        self.assertEqual(records[0]["dispatched"]["ads_clicks"], 0)
        self.assertEqual(records[0]["dispatched"]["weapon_action"], "wait")
        self.assertIn("look_in_flight", [r["reason"] for r in records[1]["plan"]["rejections"]])
        self.assertTrue(all(t["matches_recorded"] for t in replay_mod.replay_trace(records)))

    def test_sprint_never_cancels_reload_and_never_spins_camera(self):
        self.reflex.set_order({"goal": "hold", "style": "mobile", "tactics": ["sprint"]})
        sample = _make_sample(
            seq=1, engine_ms=1000, eye=(0, 0, 60), yaw=0.0,
            weapon="thompson", clip=0, stock=120,
            targets=(ZombieTarget(1, (90, 0, 60)), ZombieTarget(2, (110, 30, 60))),
        )
        # Pretend a reload is already in flight.
        self.reflex.combat_proposer.reload_at = 9.8
        self.reflex.combat_proposer.reload_clip = 0
        self.reflex.combat_proposer.reload_weapon = "thompson"

        with patch.object(reflex_mod.combat, "sample_game", return_value=sample), \
             patch.object(reflex_mod.time, "monotonic", return_value=10.1):
            self.reflex.tick()

        records = replay_mod.load_trace(self.out / "trace.jsonl")
        self.assertFalse(records[0]["dispatched"]["sprint"])
        self.assertEqual(replay_mod.summarize_trace(records)["sprint_during_reload_violations"], 0)

    def test_restores_full_gauntlet_bz_state_on_stage_reset(self):
        self.tail.feed(
            "GAUNTLET_EVENT|PERKS_RESTORED|map=nazi_zombie_factory;perks=specialty_armorvest,specialty_quickrevive\n"
            "BZ_EVENT|GAUNTLET_BZ_RESTORED|map=nazi_zombie_factory;class=broker;t1=3;t2=1;apex=1;"
            "war_club=1;brawler=1;melee_slot=war_club;gear=pg:2;weapons=thompson;bz_weapons=1;bz_dpap=1\n"
        )
        self.reflex.reset()
        self.assertEqual(self.reflex.world.active_class, "broker")
        self.assertEqual(self.reflex.world.melee_slot, "war_club")
        self.assertTrue(self.reflex.world.has_portal_grenade)
        self.assertIn("juggernog", self.reflex.world.perks)
        self.assertIn("quick_revive", self.reflex.world.perks)

    def test_trace_keeps_new_wall_rays_only_when_the_probe_succeeds(self):
        bot = self.reflex
        bot.set_order({"goal": "hold", "style": "aggressive"})
        bot._interactables_probed = True
        fields = dict(x="0", y="0", floor="0", walls="40," + ",".join(["400"] * 15))
        reply = Mock(ok=True, probes=True)
        reply.probe_fields.return_value = dict(fields, seq="42")
        bot.ctx.bridge.send = Mock(return_value=reply)
        with patch.object(reflex_mod.combat, "sample_game", side_effect=[_make_sample(), _make_sample(seq=2)]):
            bot.tick()
            bot.tick()
        rows = replay_mod.load_trace(self.out / "trace.jsonl")
        self.assertEqual(rows[0]["context"]["wall_scan"], fields)
        self.assertNotIn("wall_scan", rows[1]["context"])
        replayed = reflex_mod.world_mod.WorldState().spatial
        self.assertTrue(replayed.ingest_wall_probe(rows[0]["context"]["wall_scan"]))
        self.assertEqual(replayed.ray_clearance((0, 0, 60), 0), 40)

    def test_empty_reload_can_refresh_wall_rays_before_a_dead_end(self):
        # Der Riese, round 3. The bot backed beyond its scan while empty,
        # then stalled at (300, 188) with two zombies closing in.
        bot = self.reflex
        bot.world.spatial.ingest_wall_probe(dict(
            x="267", y="328", floor="32", walls="92,97,104,193,400,344,296,250,210,250,327,400,400,173,130,99",
        ))
        fields = dict(x="291", y="244", floor="49", walls=",".join(["100"] * 16))
        reply = Mock(ok=True, probes=True)
        reply.probe_fields.return_value = fields
        bot.ctx.bridge.send = Mock(return_value=reply)
        bot.world.reloading = True
        sample = _make_sample(engine_ms=271950, eye=(291, 244, 106), clip=0, stock=69,
                              weapon="zombie_gewehr43", targets=(ZombieTarget(698, (167, 268, 43)),))
        distance = math.dist(sample.eye, sample.targets[0].position)
        self.assertIsNone(bot._maybe_scan_walls(_make_sample(eye=sample.eye, clip=3), distance, 510.4))
        self.assertIsNone(bot._maybe_scan_walls(sample, 127, 510.5))
        bot.ctx.bridge.send.assert_not_called()
        self.assertEqual(bot._maybe_scan_walls(sample, distance, 510.648), fields)
        self.assertFalse(bot.world.spatial.needs_wall_scan((300, 188, 111)))
        bot.ctx.bridge.send.assert_called_once()

    def test_held_forward_after_turn_records_the_wall_ahead(self):
        bot = self.reflex
        forward = reflex_mod.arbiter.MovementProposal(keys="w")
        first = _make_sample(engine_ms=1000, yaw=0)
        turned = _make_sample(engine_ms=1400, eye=(30, 25, 60), yaw=90)
        blocked = _make_sample(engine_ms=1600, eye=turned.eye, yaw=90)
        bot._apply_movement(forward, first)
        bot._update_stall_detector(turned)
        bot._apply_movement(forward, turned)
        bot._update_stall_detector(blocked)
        penalty = bot.world.spatial.stall_penalty
        self.assertGreater(penalty(blocked.eye, math.pi / 2, 1600), 0)
        self.assertEqual(penalty(blocked.eye, 0, 1600), 0)

    def test_probe_time_before_keydown_does_not_count_as_walking(self):
        # The first platform sample preceded the walls reply by 100 game ms.
        # The next stationary sample came just before the first forward step.
        bot = self.reflex
        fields = dict(x="23", y="99", floor="93", walls=",".join(["400"] * 16))
        reply = Mock(ok=True, probes=True)
        reply.probe_fields.return_value = fields
        reply.ack.fields = {"t": "10950"}
        bot.ctx.bridge.send = Mock(return_value=reply)
        first = _make_sample(engine_ms=10850, eye=(23, 99, 153), yaw=85)
        bot._maybe_scan_walls(first, 310, 1.0)
        bot._apply_movement(reflex_mod.arbiter.MovementProposal(keys="w"), first)
        bot._update_stall_detector(_make_sample(engine_ms=11050, eye=first.eye, yaw=85))
        self.assertIsNone(bot._blocked_key)
        bot._update_stall_detector(_make_sample(engine_ms=11150, eye=first.eye, yaw=85))
        self.assertEqual(bot._blocked_key, "w")

    def test_stall_window_starts_at_last_progress(self):
        bot = self.reflex
        step = reflex_mod.arbiter.MovementProposal(keys="sa")
        for t, pos in [(235350, (293, 234, 107)), (235500, (299, 217, 110)),
                       (235650, (307, 194, 114)), (235850, (307, 194, 115))]:
            sample = _make_sample(engine_ms=t, eye=pos, yaw=157.1)
            bot._update_stall_detector(sample)
            bot._apply_movement(step, sample)
        self.assertEqual(bot._blocked_key, "sa")
        self.assertEqual(bot.world.spatial.stall_count, 1)

    def test_bypass_continues_after_one_strafe_at_a_blocked_edge(self):
        bot = self.reflex
        target = reflex_mod.nav.Target("rifle", 300, 0, 60, 30)
        bot.goal_planner.plan = Mock(return_value=Mock(key="stock_wall:rifle", target=target))
        bot.world.spatial.record_stall((0, 0, 60), 0, 1000)
        bot.steerer.choose = Mock(return_value=Mock(keys="d"))
        for y, expected in [(-5, "nav_obstacle_bypass"), (-100, "nav_turn")]:
            sample = _make_sample(eye=(0, y, 60), engine_ms=1150)
            move, _, _ = bot._propose_navigation(sample, math.inf, 10, "aggressive", set())
            self.assertEqual(move.reason, expected)

    def test_stall_detection_records_blocked_edge_in_spatial_map(self):
        self.reflex.set_order({"goal": "hold", "style": "aggressive"})
        s1 = _make_sample(seq=1, engine_ms=1000, eye=(0, 0, 60), yaw=0.0,
                          targets=(ZombieTarget(1, (100, 0, 60)),))
        s2 = _make_sample(seq=2, engine_ms=1250, eye=(1, 0, 60), yaw=0.0,
                          targets=(ZombieTarget(1, (95, 0, 60)),))
        with patch.object(reflex_mod.combat, "sample_game", side_effect=[s1, s2]), \
             patch.object(reflex_mod.time, "monotonic", side_effect=[10.1, 10.1, 10.35, 10.35]):
            self.reflex.tick()
            self.reflex.tick()
        self.assertGreaterEqual(self.reflex.world.spatial.stall_count, 1)
        rows = replay_mod.load_trace(self.out / "trace.jsonl")
        event, = replay_mod.summarize_trace(rows)["stall_events"]
        self.assertEqual(event["engine_ms"], 1250)
        self.assertEqual(event["eye"], [1, 0, 60])
        self.assertEqual(event["blocked_keys"], rows[0]["dispatched"]["keys"])
        self.assertEqual(event["next_keys"], rows[1]["dispatched"]["keys"])
        self.assertEqual(event["threat_distance"], 94)
        # Old traces carry the stall flag but only log the new movement.
        del rows[1]["context"]["blocked_keys"]
        self.assertIsNone(replay_mod.summarize_trace(rows)["stall_events"][0]["blocked_keys"])


    def test_works_on_non_nacht_map_with_probe_interactables(self):
        fake_reply = Mock(
            ok=True,
            probes=[Mock()],
            probe_records=Mock(return_value=[
                {"group": "stations", "list": "perks/-293,-140,20"},
                {"group": "stock_walls", "list": "gewehr43/61,521,65"},
                {"group": "barriers", "list": "-"},
                {"group": "wallbuys", "list": "-"},
                {"group": "box", "list": "-"},
            ]),
        )
        self.reflex.ctx.bridge.send = Mock(return_value=fake_reply)
        self.reflex.set_order({"goal": "perks", "style": "aggressive"})
        s1 = _make_sample(seq=1, engine_ms=1000, eye=(-100, -140, 60), yaw=0.0, weapon="gewehr43", clip=10, stock=80)
        with patch.object(reflex_mod.combat, "sample_game", return_value=s1), \
             patch.object(reflex_mod.time, "monotonic", return_value=10.1):
            self.reflex.tick()
        self.assertIsNotNone(self.reflex.active_goal)
        self.assertEqual(self.reflex.active_goal.kind, "station")
        self.assertEqual(self.reflex.active_goal.item, "juggernog")


if __name__ == "__main__":
    unittest.main()
