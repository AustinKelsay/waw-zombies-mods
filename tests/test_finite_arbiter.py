"""Offline sequence tests for single-owner action arbitration, CombatProposer, and replay."""
from __future__ import annotations

from dataclasses import replace
import math
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import finite_arbiter as arbiter_mod
from waw_harness import finite_replay as replay_mod
from waw_harness import playerbot_combat as combat
from waw_harness.finite_arbiter import (
    ActionArbiter,
    AimProposal,
    CombatProposer,
    InteractProposal,
    MovementProposal,
    TickRecord,
    WeaponProposal,
    deserialize_sample,
    serialize_sample,
)


def make_sample(
    weapon: str = "m1carbine",
    distance: float = 180.0,
    *,
    seq: int = 1,
    epoch: int = 1,
    generation: int = 0,
    engine_ms: int = 1000,
    now: float = 10.0,
    eye: tuple[int, int, int] = (0, 0, 50),
    yaw: float = 0.0,
    pitch: float = 0.0,
    clip: int = 15,
    stock: int = 90,
    targets: tuple[combat.ZombieTarget, ...] | None = None,
    weapon_busy: bool = False,
    ack_offset: int | None = 42,
) -> combat.CombatSample:
    if targets is None:
        targets = (combat.ZombieTarget(2, (eye[0] + int(round(distance)), eye[1], eye[2])),)
    return combat.CombatSample(
        seq=seq,
        epoch=epoch,
        generation=generation,
        engine_ms=engine_ms,
        started=now,
        ended=now,
        eye=eye,
        yaw=yaw,
        pitch=pitch,
        weapon=weapon,
        clip=clip,
        stock=stock,
        targets=targets,
        weapon_busy=weapon_busy,
        ack_offset=ack_offset,
    )


class ActionArbiterCameraAndInvariantsTests(unittest.TestCase):
    def test_zero_double_queued_looks_and_resume_on_land_or_settle(self):
        arbiter = ActionArbiter()
        s1 = make_sample(seq=1, engine_ms=1000, now=10.0, yaw=0.0, pitch=0.0)
        aim1 = AimProposal(look=(-100, 0), source="combat", priority=60, reason="target_align")

        # Tick 1: look is accepted and committed (+11.0 deg yaw since yaw rate is -0.11).
        plan1 = arbiter.resolve(s1, now=10.0, aim_proposals=[aim1], threat_distance=180.0)
        self.assertEqual(plan1.aim, aim1)
        arbiter.commit_look(s1, 10.0, *plan1.aim.look)
        self.assertTrue(arbiter.look_in_flight(s1, 10.05))

        # Tick 2: 50ms later, camera yaw hasn't moved yet -> MUST reject with look_in_flight.
        s2 = make_sample(seq=2, engine_ms=1050, now=10.05, yaw=0.0, pitch=0.0)
        plan2 = arbiter.resolve(s2, now=10.05, aim_proposals=[aim1], threat_distance=180.0)
        self.assertIsNone(plan2.aim)
        self.assertIn({"kind": "aim", "source": "combat", "reason": "look_in_flight"}, plan2.rejections)

        # Tick 3: camera lands within LOOK_LANDED_DEG (11.0 deg -> 10.8 deg) -> immediately resumes!
        s3 = make_sample(seq=3, engine_ms=1100, now=10.10, yaw=10.8, pitch=0.0)
        aim3 = AimProposal(look=(-20, 0), source="combat", priority=60, reason="fine_align")
        plan3 = arbiter.resolve(s3, now=10.10, aim_proposals=[aim3], threat_distance=180.0)
        self.assertEqual(plan3.aim, aim3)
        arbiter.commit_look(s3, 10.10, *plan3.aim.look)

        # Tick 4: camera never moves, but LOOK_SETTLE_S (0.35s) elapses -> timeout unlocks camera.
        s4 = make_sample(seq=4, engine_ms=1500, now=10.50, yaw=10.8, pitch=0.0)
        plan4 = arbiter.resolve(s4, now=10.50, aim_proposals=[aim3], threat_distance=180.0)
        self.assertEqual(plan4.aim, aim3)

    def test_single_camera_owner_blocks_escape_spin_and_prefers_combat(self):
        arbiter = ActionArbiter()
        sample = make_sample(seq=1, now=10.0, yaw=0.0)
        breakaway_aim = AimProposal(look=(256, 0), source="sprint_breakaway", priority=90, reason="spin")
        nav_aim = AimProposal(look=(120, 0), source="navigation", priority=60, reason="route_turn")
        combat_aim = AimProposal(look=(-45, 5), source="combat", priority=60, reason="target_align")

        plan = arbiter.resolve(
            sample,
            now=10.0,
            aim_proposals=[breakaway_aim, nav_aim, combat_aim],
            threat_distance=150.0,
        )
        self.assertEqual(plan.aim, combat_aim)
        reasons = {(r["source"], r["reason"]) for r in plan.rejections}
        self.assertIn(("sprint_breakaway", "escape_cannot_spin_camera"), reasons)
        self.assertIn(("navigation", "combat_owns_camera"), reasons)

        # When route is completely clear of threats, navigation aim is allowed.
        clear = make_sample(seq=2, now=10.5, targets=())
        plan_clear = arbiter.resolve(clear, now=10.5, aim_proposals=[nav_aim], threat_distance=float("inf"))
        self.assertEqual(plan_clear.aim, nav_aim)

    def test_uncontested_route_can_turn_just_outside_combat_range(self):
        # Der Riese, empty Colt, wall-buy trip. At 252 units navigation
        # suppressed combat but the camera still waited for a combat aim.
        arbiter = ActionArbiter()
        nav = AimProposal(look=(120, 0), source="navigation", priority=60, reason="route_turn")
        combat_aim = AimProposal(look=(-45, 5), source="combat", priority=50, reason="target_align")
        for distance, extra, expected in ((240, [], None), (241, [], nav), (252, [], nav),
                                          (252, [combat_aim], combat_aim)):
            sample = make_sample("zombie_colt", distance, clip=0, stock=0)
            plan = arbiter.resolve(sample, now=10, aim_proposals=[nav, *extra], threat_distance=distance)
            self.assertEqual(plan.aim, expected, distance)

    def test_simultaneous_firing_and_strafing_and_ads_downgrade(self):
        arbiter = ActionArbiter()
        sample = make_sample("m1carbine", 140.0, seq=1, now=10.0)
        strafe = MovementProposal(keys="a", sprint=False, source="steering", priority=60, reason="kite")
        hipfire = WeaponProposal(action="fire", entity=2, source="combat", priority=70, reason="close_passing_fire")

        plan = arbiter.resolve(
            sample,
            now=10.0,
            movement_proposals=[strafe],
            weapon_proposals=[hipfire],
            threat_distance=140.0,
        )
        self.assertEqual(plan.movement.keys, "a")
        self.assertEqual(plan.weapon.action, "fire")
        self.assertEqual(plan.rejections, [])

        # ADS fire while moving downgrades to hipfire and logs rejection; ads_only rejects to wait.
        ads_wp = WeaponProposal(action="ads_fire", entity=2, source="combat", priority=65, reason="ads_rifle")
        plan_ads = arbiter.resolve(
            sample, now=10.1, movement_proposals=[strafe], weapon_proposals=[ads_wp], threat_distance=200.0,
        )
        self.assertEqual(plan_ads.weapon.action, "fire")
        self.assertIn(
            {"kind": "weapon", "source": "combat", "reason": "ads_downgraded_while_moving"},
            plan_ads.rejections,
        )

        ads_only = WeaponProposal(action="ads_fire", entity=2, source="combat", priority=65, reason="ads_only")
        plan_ads_only = arbiter.resolve(
            sample, now=10.2, movement_proposals=[strafe], weapon_proposals=[ads_only], threat_distance=200.0,
        )
        self.assertEqual(plan_ads_only.weapon.action, "wait")
        self.assertIn(
            {"kind": "weapon", "source": "combat", "reason": "ads_requires_still"},
            plan_ads_only.rejections,
        )

    def test_reload_blocks_sprint_and_holds_heading_on_dry_escape(self):
        arbiter = ActionArbiter()
        dry = make_sample("thompson", 120.0, seq=1, now=10.0, clip=0, stock=120)
        move = MovementProposal(keys="w", sprint=True, source="steering", priority=60, reason="kite")
        aim = AimProposal(look=(-80, 0), source="combat", priority=50, reason="track_during_reload")

        plan = arbiter.resolve(
            dry,
            now=10.0,
            reloading=True,
            movement_proposals=[move],
            aim_proposals=[aim],
            threat_distance=120.0,
        )
        self.assertEqual(plan.movement.keys, "w")
        self.assertFalse(plan.movement.sprint)
        self.assertIsNone(plan.aim)
        reasons = {r["reason"] for r in plan.rejections}
        self.assertIn("reload_blocks_sprint", reasons)
        self.assertIn("hold_heading_during_dry_reload", reasons)

        # Firing or starting reload also strips sprint so firing/reloading is never cancelled.
        loaded = make_sample("thompson", 120.0, seq=2, now=10.2, clip=20, stock=120)
        fire = WeaponProposal(action="fire", entity=2, source="combat", priority=70, reason="ranged_fire")
        plan_fire = arbiter.resolve(
            loaded,
            now=10.2,
            reloading=False,
            movement_proposals=[move],
            weapon_proposals=[fire],
            threat_distance=120.0,
        )
        self.assertFalse(plan_fire.movement.sprint)
        self.assertEqual(plan_fire.weapon.action, "fire")
        self.assertIn({"kind": "movement", "source": "steering", "reason": "action_disables_sprint"}, plan_fire.rejections)

    def test_sprint_requires_forward_and_crouch_requires_still(self):
        arbiter = ActionArbiter()
        sample = make_sample(seq=1, now=10.0)

        for bad_keys in ("s", "a", "d", "sa", "sd", ""):
            mv = MovementProposal(keys=bad_keys, sprint=True, source="nav", priority=50)
            plan = arbiter.resolve(sample, now=10.0, movement_proposals=[mv], threat_distance=400.0)
            self.assertFalse(plan.movement.sprint, f"sprint should be stripped for keys={bad_keys!r}")
            self.assertIn({"kind": "movement", "source": "nav", "reason": "sprint_requires_forward"}, plan.rejections)

        for good_keys in ("w", "wa", "wd"):
            mv = MovementProposal(keys=good_keys, sprint=True, source="nav", priority=50)
            plan = arbiter.resolve(sample, now=10.0, movement_proposals=[mv], threat_distance=400.0)
            self.assertTrue(plan.movement.sprint, f"sprint should be allowed for keys={good_keys!r}")

        # Crouch stripped when moving or jumping.
        crouch_move = MovementProposal(keys="a", crouch=True, source="tactics", priority=50)
        plan_cm = arbiter.resolve(sample, now=10.0, movement_proposals=[crouch_move], threat_distance=400.0)
        self.assertFalse(plan_cm.movement.crouch)
        self.assertIn({"kind": "movement", "source": "tactics", "reason": "crouch_requires_still"}, plan_cm.rejections)

        crouch_still = MovementProposal(keys="", crouch=True, source="tactics", priority=50)
        plan_cs = arbiter.resolve(sample, now=10.0, movement_proposals=[crouch_still], threat_distance=400.0)
        self.assertTrue(plan_cs.movement.crouch)

    def test_blocking_interaction_gate_and_safety_checks(self):
        arbiter = ActionArbiter()
        sample = make_sample(seq=1, now=10.0)
        ix = InteractProposal(action="station", target_name="perks", payload={"item": "juggernog"}, priority=80)
        mv = MovementProposal(keys="w", sprint=True, source="nav", priority=50)
        wp = WeaponProposal(action="fire", entity=2, source="combat", priority=60)
        aim = AimProposal(look=(-30, 0), source="combat", priority=60)

        # Threat too close -> interact rejected, combat proceeds.
        unsafe = arbiter.resolve(
            sample, now=10.0, movement_proposals=[mv], aim_proposals=[aim],
            weapon_proposals=[wp], interact_proposals=[ix], threat_distance=180.0,
        )
        self.assertIsNone(unsafe.interact)
        self.assertIn({"kind": "interact", "source": "planner", "reason": "threat_close"}, unsafe.rejections)
        self.assertEqual(unsafe.weapon.action, "fire")

        # Reloading -> interact rejected.
        reloading_plan = arbiter.resolve(
            sample, now=10.0, reloading=True, interact_proposals=[ix], threat_distance=500.0,
        )
        self.assertIsNone(reloading_plan.interact)
        self.assertIn({"kind": "interact", "source": "planner", "reason": "reloading"}, reloading_plan.rejections)

        # Weapon busy -> interact rejected AND weapon rejected.
        busy_sample = make_sample(seq=2, now=10.1, weapon_busy=True)
        busy_plan = arbiter.resolve(
            busy_sample, now=10.1, weapon_proposals=[wp], interact_proposals=[ix], threat_distance=500.0,
        )
        self.assertIsNone(busy_plan.interact)
        self.assertEqual(busy_plan.weapon.action, "wait")
        reasons = {(r["kind"], r["reason"]) for r in busy_plan.rejections}
        self.assertIn(("interact", "weapon_busy"), reasons)
        self.assertIn(("weapon", "weapon_busy"), reasons)

        # Safe -> interact wins and suppresses movement, weapon, and lower-priority aim.
        safe = arbiter.resolve(
            sample, now=10.2, movement_proposals=[mv], aim_proposals=[aim],
            weapon_proposals=[wp], interact_proposals=[ix], threat_distance=400.0,
        )
        self.assertEqual(safe.interact, ix)
        self.assertEqual(safe.movement.keys, "")
        self.assertFalse(safe.movement.sprint)
        self.assertEqual(safe.weapon.action, "wait")
        self.assertIsNone(safe.aim)


class CombatProposerTests(unittest.TestCase):
    def test_passing_shot_accounts_for_relative_strafe_until_weapon_fired(self):
        # Der Riese rounds 3 and 4. COMBAT_SHOT_TARGET supplied the last
        # two positions for validation only, 100 game ms after the decision.
        for reason, entity, t, eye, pos, yaw, pitch, fired_eye, fired_pos in (
            ("close_passing_fire", 683, 338750, ((164, 389, 57), (158, 390, 57)), ((154, 292, 44), (157, 296, 43)),
             -93.21, 6.33, (145.64, 394.88, 57.12), (164.03, 303.42, 45.13)),
            ("close_passing_fire", 682, 343800, ((-214, 41, 57), (-208, 45, 57)), ((-113, -88, 42), (-116, -86, 43)),
             -51.76, 6.31, (-197.96, 53.14, 57.12), (-125.01, -83.38, 44.97)),
            # Shots 104 and 115 used the wider knife-range hipfire cone.
            # At weapon_fired the targets were over 24 units off the firing line.
            ("close_hipfire", 711, 321150, ((-657, 176, 65), (-652, 180, 65)), ((-617, 136, 52), (-621, 140, 53)),
             -38.94, 11.42, (-639.52, 187.97, 65.62), (-624.12, 144.45, 55.06)),
            ("close_hipfire", 682, 330500, ((-245, 559, 57), (-254, 559, 57)), ((-263, 614, 45), (-263, 614, 46)),
             111.14, 17.48, (-273.45, 561.64, 57.12), (-263.73, 615.79, 46.51)),
            # Beyond the 165-unit passing cone the bot still fires from the hip
            # while evading. Shots 80 and 82 earned no damage in the same retreat.
            ("ranged_fire", 682, 218300, ((92, -362, 57), (90, -367, 57)), ((37, -194, 45), (38, -197, 45)),
             108.44, 3.52, (85.27, -378.54, 57.12), (38.91, -202.96, 43.91)),
            ("ranged_fire", 682, 219950, ((-37, -500, 57), (-40, -503, 58)), ((39, -250, 45), (39, -251, 45)),
             73.79, 2.64, (-48.64, -516.89, 62.31), (40.53, -255.03, 45.46)),
        ):
            with self.subTest(entity=entity, reason=reason, engine_ms=t):
                proposer = CombatProposer()
                for i in range(2):
                    sample = make_sample("zombie_gewehr43", seq=i+1, engine_ms=t-50+i*50,
                                         eye=eye[i], yaw=yaw, pitch=pitch,
                                         targets=(combat.ZombieTarget(entity, pos[i]),))
                    aim, shot = proposer.propose(sample, now=10, round_number=4, evading=True)
                self.assertEqual((shot.action, shot.reason, shot.entity), ("fire", reason, entity))
                self.assertIsNotNone(aim)
                self.assertEqual(aim.look[1], 0)
                self.assertLessEqual(abs(aim.look[0]), 256)
                correction = aim.look[0] * proposer.yaw_rate
                if reason != "close_hipfire":
                    self.assertLessEqual(abs(correction), 12.0)
                error = combat.pose_error(fired_pos, fired_eye, yaw + correction, pitch)
                self.assertLess(abs(math.radians(error[0])) * math.dist(fired_eye, fired_pos), 9)

    def test_knife_range_lead_is_specific_to_evading_with_a_gewehr(self):
        for weapon, evading in (("zombie_gewehr43", False), ("m1carbine", True)):
            proposer = CombatProposer()
            for i, y in enumerate((3, 11)):
                sample = make_sample(weapon, seq=i+1, engine_ms=1000+i*50,
                                     targets=(combat.ZombieTarget(7, (50, y, 50)),))
                aim, shot = proposer.propose(sample, now=10, round_number=4, evading=evading)
            self.assertEqual(shot.reason, "close_hipfire")
            self.assertIsNone(aim)

    def test_passing_shot_ignores_old_or_unrelated_motion(self):
        for delta, entity, y in ((150, 2, -16), (50, 9, -16), (50, 2, -90), (50, 2, 0)):
            proposer = CombatProposer()
            start = make_sample("gewehr43", targets=(combat.ZombieTarget(entity, (120, y, 50)),))
            proposer.propose(start, now=10, round_number=4, evading=True)
            aligned = make_sample("gewehr43", distance=120, seq=2, engine_ms=1000+delta)
            aim, shot = proposer.propose(aligned, now=10, round_number=4, evading=True)
            self.assertEqual(shot.action, "fire")
            self.assertIsNone(aim)

    def test_keep_loaded_rounds_while_a_pack_interrupts_navigation(self):
        proposer = CombatProposer()
        # Last two partial reloads on Der Riese. Both packs closed to
        # under 120 units during the three-second animation.
        for distance, clip in ((236, 4), (239, 3)):
            sample = make_sample("zombie_gewehr43", distance, clip=clip)
            pack = replace(sample, targets=sample.targets + (combat.ZombieTarget(9, (310, 50, 50)),))
            self.assertFalse(proposer.want_reload_window(pack, distance))
            self.assertTrue(proposer.want_reload_window(sample, distance))
            farther = replace(pack, targets=(combat.ZombieTarget(8, (300, 0, 50)), pack.targets[1]))
            self.assertTrue(proposer.want_reload_window(farther, 300))

    def test_slow_game_does_not_retry_reload_just_before_the_clip_fills(self):
        proposer = CombatProposer()
        dry = make_sample("zombie_gewehr43", 123, clip=0, stock=81, engine_ms=233900)
        _, reload = proposer.propose(dry, now=10, round_number=3)
        self.assertEqual(reload.action, "reload")
        proposer.commit_dispatched(ActionArbiter().resolve(dry, now=10, weapon_proposals=[reload]), dry, 10)
        # Dec 27 Der Riese, 4.08 s on the host but only 1.9 s in-game.
        pending = replace(dry, seq=2, engine_ms=235800, started=14.08, ended=14.08)
        _, wp = proposer.propose(pending, now=14.08, round_number=3)
        self.assertEqual(wp.reason, "reload_pending")
        restored = replace(pending, seq=3, engine_ms=236000, started=14.5, ended=14.5, clip=10, stock=71)
        # The clip was full and combat_busy false, but none of the next 12 clicks fired.
        self.assertTrue(proposer.is_reloading(restored))
        self.assertEqual(proposer.propose(restored, now=14.5, round_number=3)[1].reason, "reload_pending")
        close = make_sample("zombie_gewehr43", 55, seq=4, now=15.7, engine_ms=236600, clip=10, stock=71)
        self.assertEqual(proposer.propose(close, now=15.7, round_number=3)[1].action, "knife")
        ready = replace(restored, seq=5, engine_ms=237900, started=18.0, ended=18.0)
        self.assertFalse(proposer.is_reloading(ready))
        self.assertEqual(proposer.propose(ready, now=18, round_number=3)[1].action, "fire")

    def test_rifle_reload_locks_fire_until_animation_finishes_with_perk_scaling(self):
        for gun, clip, perks, duration in (
            ("zombie_gewehr43_upgraded", 4, set(), 3000),
            ("m1carbine", 0, set(), 3700),
            ("zombie_m1carbine", 4, set(), 2900),
            ("zombie_gewehr43", 0, {"speed_cola"}, 2000),
            ("zombie_gewehr43", 0, {"speed_cola", "t2:speed_cola"}, 1400),
        ):
            with self.subTest(gun=gun, clip=clip, perks=perks):
                proposer = CombatProposer()
                low = make_sample(gun, 250, clip=clip, pitch=-2.75)  # line up the 12-unit ADS aim offset
                _, wp = proposer.propose(low, now=10, round_number=3, perks=perks, want_reload_window=True)
                self.assertEqual(wp.action, "reload")
                proposer.commit_dispatched(ActionArbiter().resolve(low, now=10, weapon_proposals=[wp]), low, 10)
                full = replace(low, seq=2, clip=10, engine_ms=1000 + duration - 50, started=16, ended=16)
                self.assertEqual(proposer.propose(full, now=16, round_number=3, perks=perks)[1].reason,
                                 "reload_pending")
                ready = replace(full, seq=3, engine_ms=1000 + duration, started=16.1, ended=16.1)
                self.assertEqual(proposer.propose(ready, now=16.1, round_number=3, perks=perks)[1].action,
                                 "ads_fire")

    def test_partial_semi_auto_reload_waits_for_ammo_transfer_before_firing(self):
        proposer = CombatProposer()
        low = make_sample("zombie_gewehr43", 250, clip=4, engine_ms=75650)
        _, wp = proposer.propose(low, now=10, round_number=2, want_reload_window=True)
        self.assertEqual(wp.action, "reload")
        proposer.commit_dispatched(ActionArbiter().resolve(low, now=10, weapon_proposals=[wp]), low, 10)
        pending = replace(low, seq=2, engine_ms=77600, started=14.1, ended=14.1)
        _, wp = proposer.propose(pending, now=14.1, round_number=2, evading=True)
        self.assertEqual(wp.reason, "reload_pending")

    def test_knife_after_transfer_keeps_its_cooldown_when_reload_finishes(self):
        proposer = CombatProposer()
        dry = make_sample("zombie_gewehr43", 45, clip=0)
        _, reload = proposer.propose(dry, now=10, round_number=3)
        proposer.commit_dispatched(ActionArbiter().resolve(dry, now=10, weapon_proposals=[reload]), dry, 10)
        close = replace(dry, seq=2, clip=10, engine_ms=4900, started=17, ended=17)
        _, strike = proposer.propose(close, now=17, round_number=3)
        self.assertEqual(strike.action, "knife")
        proposer.commit_dispatched(ActionArbiter().resolve(close, now=17, weapon_proposals=[strike]), close, 17)
        ready = replace(close, seq=3, engine_ms=5000, started=17.2, ended=17.2)
        self.assertEqual(proposer.propose(ready, now=17.2, round_number=3)[1].action, "wait")

    def test_dropped_reload_can_still_retry(self):
        proposer = CombatProposer()
        dry = make_sample("zombie_gewehr43", 123, clip=0)
        _, wp = proposer.propose(dry, now=10, round_number=3)
        proposer.commit_dispatched(ActionArbiter().resolve(dry, now=10, weapon_proposals=[wp]), dry, 10)
        later = replace(dry, seq=2, engine_ms=5100, started=15, ended=15)
        self.assertEqual(proposer.propose(later, now=15, round_number=3)[1].action, "reload")

    def test_strike_only_after_repeated_dispatched_semi_auto_shots_without_a_clip_debit(self):
        for dispatched, remaining, expected in ((True, 10, "knife"), (True, 9, "fire"), (False, 10, "fire")):
            with self.subTest(dispatched=dispatched, remaining=remaining):
                proposer = CombatProposer()
                for i in range(4):
                    now = 10 + 0.2 * i
                    sample = make_sample("zombie_gewehr43", 95, clip=10, stock=71, seq=i + 1,
                                         engine_ms=236200 + i * 100, now=now)
                    _, wp = proposer.propose(sample, now=now, round_number=3)
                    self.assertEqual(wp.action, "fire")
                    if dispatched:
                        plan = ActionArbiter().resolve(sample, now=now, weapon_proposals=[wp])
                        proposer.commit_dispatched(plan, sample, now)
                # Actual first in-range encounter after four clicks, Dec 27 Der Riese.
                close = make_sample("zombie_gewehr43", seq=5, now=10.8, engine_ms=236600, clip=remaining,
                                    stock=71, eye=(298, 193, 110), yaw=111.78, pitch=17.4,
                                    targets=(combat.ZombieTarget(699, (284, 248, 90)),))
                _, wp = proposer.propose(close, now=10.8, round_number=3)
                self.assertEqual(wp.action, expected)

    def test_turn_toward_zombie_entering_knife_range_even_before_it_is_in_the_cone(self):
        # Nacht, Dec 22, engine time 195750. Tracking 321 turns left while 326 closes on the right.
        proposer = CombatProposer()
        proposer.target = 321
        sample = make_sample(
            "kar98k", eye=(-154, 562, 61), yaw=-78.26, pitch=9.4, weapon_busy=True,
            targets=(combat.ZombieTarget(326, (-120, 515, 48)), combat.ZombieTarget(321, (-164, 495, 50))),
        )
        aim, weapon = proposer.propose(sample, now=10, round_number=2, evading=True)
        self.assertEqual((weapon.entity, weapon.action, weapon.reason), (326, "wait", "close_knife_align"))
        self.assertLess(aim.look[0], 0)

    def test_keep_a_strike_ready_target_when_a_closer_one_is_behind(self):
        proposer = CombatProposer()
        behind, front = combat.ZombieTarget(1, (-35, 0, 50)), combat.ZombieTarget(2, (55, 0, 50))
        for style in ("aggressive", "melee"):
            for tracked in (None, behind.entity, front.entity):
                with self.subTest(style=style, tracked=tracked):
                    proposer.target = tracked
                    sample = make_sample("kar98k", targets=(behind, front))
                    _, weapon = proposer.propose(sample, now=10, style=style)
                    self.assertEqual((weapon.entity, weapon.action), (front.entity, "knife"))

    def test_break_distant_lock_for_close_threat_but_do_not_chase_small_differences(self):
        proposer = CombatProposer()
        proposer.target = 323
        # Nacht, Dec 22, engine time 199650. The nearer zombie is 172 units away, the other 526.
        near = combat.ZombieTarget(312, (-138, 391, 49))
        far = combat.ZombieTarget(323, (-133, 36, 48))
        sample = make_sample("kar98k", eye=(-151, 562, 61), yaw=-85.61, pitch=1.3, targets=(near, far))
        _, weapon = proposer.propose(sample, now=10, round_number=2, evading=True)
        self.assertEqual(weapon.entity, near.entity)
        other = combat.ZombieTarget(323, (-140, 400, 48))
        _, weapon = proposer.propose(replace(sample, targets=(near, other), seq=2), now=10.1, round_number=2)
        self.assertEqual(weapon.entity, near.entity)

    def test_close_range_combat_passing_shot_dry_reload_splash_and_bounded_pitch(self):
        # Attach a real CombatPolicy to confirm CombatProposer NEVER mutates it post-hoc.
        policy = combat.CombatPolicy(combat.AimSettings(0, 0), arbiter_mod.DEFAULT_AXES)
        proposer = CombatProposer(policy=policy)

        # 1. Close-range off-axis zombie at 25u below eye level -> bounded pitch |dy| <= 60!
        close_off = make_sample(
            "m1carbine", 25.0, seq=1, now=10.0, clip=9, stock=53,
            eye=(110, 266, 61), yaw=0.0, pitch=0.0,
            targets=(combat.ZombieTarget(2, (110, 291, 42)),),
        )
        aim, wp = proposer.propose(close_off, now=10.0, round_number=3, style="aggressive", evading=True)
        self.assertIsNotNone(aim)
        self.assertLessEqual(abs(aim.look[1]), 60)
        self.assertLessEqual(abs(aim.look[0]), 256)
        self.assertEqual(wp.action, "wait")

        # 2. Close-range passing hipfire while strafing (aligned within torso cone) -> fire!
        passing = make_sample(
            "m1carbine", 90.0, seq=2, now=10.2, clip=9, stock=53,
            eye=(0, 0, 50), yaw=4.0, pitch=0.0,
            targets=(combat.ZombieTarget(2, (90, 0, 50)),),
        )
        aim_p, wp_p = proposer.propose(passing, now=10.2, round_number=3, style="aggressive", evading=True)
        self.assertIsNone(aim_p)
        self.assertEqual(wp_p.action, "fire")
        self.assertEqual(wp_p.reason, "close_passing_fire")
        # Calling propose() does NOT commit cooldown until commit_dispatched() is called.
        self.assertEqual(proposer.next_action, 0.0)

        # 3. Close-range dry clip -> reload without fighting policy.reload_at!
        dry_close = make_sample(
            "m1carbine", 40.0, seq=3, now=10.3, clip=0, stock=53,
            eye=(0, 0, 50), yaw=0.0, pitch=0.0,
            targets=(combat.ZombieTarget(2, (40, 0, 50)),),
        )
        aim_d, wp_d = proposer.propose(dry_close, now=10.3, round_number=3, style="aggressive", evading=True)
        self.assertIsNone(aim_d)
        self.assertEqual(wp_d.action, "reload")
        self.assertIsNone(proposer.reload_at)
        # Commit dispatched reload -> sets reload_at cleanly.
        plan_reload = ActionArbiter().resolve(dry_close, now=10.3, weapon_proposals=[wp_d], threat_distance=40.0)
        proposer.commit_dispatched(plan_reload, dry_close, 10.3)
        self.assertEqual(proposer.reload_at, 10.3)
        self.assertTrue(proposer.is_reloading(dry_close))

        # 4. Splash safety for Ray Gun at 90u without Blast Shield -> refuses fire!
        ray_close = make_sample("ray_gun", 90.0, seq=4, now=15.0, clip=20, stock=160, yaw=0.0, pitch=0.0)
        _, wp_ray = proposer.propose(ray_close, now=15.0, round_number=4, style="aggressive", perks=set())
        self.assertEqual(wp_ray.action, "wait")
        self.assertEqual(wp_ray.reason, "splash_danger")

        # With Blast Shield, 90u is safe -> fires!
        _, wp_ray_bs = proposer.propose(ray_close, now=15.1, round_number=4, style="aggressive", perks={"blast_shield"})
        self.assertEqual(wp_ray_bs.action, "fire")

        # 5. ADS rifle fire when still at range >= ads_min_dist (175u for m1carbine).
        # Target at z=38 so headshot aim point (z + headshot_z=12 -> z=50) aligns with pitch=0.
        ranged_m1 = make_sample(
            "m1carbine", 250.0, seq=5, now=15.5, clip=10, stock=80, yaw=0.0, pitch=0.0,
            targets=(combat.ZombieTarget(2, (250, 0, 38)),),
        )
        _, wp_ads = proposer.propose(ranged_m1, now=15.5, round_number=4, style="careful", evading=False)
        self.assertEqual(wp_ads.action, "ads_fire")

        # 6. Reload window during a safe gap when clip is low.
        low_gap = make_sample("thompson", 300.0, seq=6, now=16.0, clip=5, stock=100, yaw=0.0, pitch=0.0)
        _, wp_rw = proposer.propose(low_gap, now=16.0, round_number=4, want_reload_window=True)
        self.assertEqual(wp_rw.action, "reload")
        self.assertEqual(wp_rw.reason, "reload_window")

        # 7. Melee preference (melee style + boomerang reach).
        melee_sample = make_sample("thompson", 180.0, seq=7, now=16.5, clip=20, stock=100, yaw=0.0, pitch=0.0)
        _, wp_melee = proposer.propose(
            melee_sample, now=16.5, round_number=4, style="melee", melee_slot="boomerang",
        )
        self.assertEqual(wp_melee.action, "knife")
        self.assertEqual(wp_melee.reason, "prefer_melee")

        # Confirm attached CombatPolicy was NEVER mutated!
        self.assertIsNone(policy.look_flight)
        self.assertEqual(policy.next_action, 0.0)
        self.assertIsNone(policy.reload_at)


class OfflineReplayAndMetricsTests(unittest.TestCase):
    def test_roundtrip_serialize_replay_and_summarize_trace(self):
        arbiter = ActionArbiter()
        proposer = CombatProposer()

        # Sequence:
        # 1) Off-axis target -> combat look dispatched.
        # 2) 50ms later, yaw hasn't moved -> look rejected with look_in_flight (0 double-queued violations).
        # 3) Camera lands aligned, strafe 'a' + fire both dispatch simultaneously.
        # 4) Dry clip -> reload dispatched while attempting sprint -> sprint stripped (0 sprint-reload violations).
        # 5) Stalled movement ticks while clip restores.
        steps = [
            (
                10.00,
                make_sample("m1carbine", 140.0, seq=1, engine_ms=1000, now=10.00, eye=(0, 0, 50), yaw=0.0, pitch=0.0,
                            clip=10, stock=90, targets=(combat.ZombieTarget(2, (120, 65, 50)),)),
                [MovementProposal(keys="a", sprint=False, source="steering", priority=60)],
                {"round_number": 3, "style": "aggressive", "evading": True},
            ),
            (
                10.05,
                make_sample("m1carbine", 140.0, seq=2, engine_ms=1050, now=10.05, eye=(0, 5, 50), yaw=0.0, pitch=0.0,
                            clip=10, stock=90, targets=(combat.ZombieTarget(2, (120, 65, 50)),)),
                [MovementProposal(keys="a", sprint=False, source="steering", priority=60)],
                {"round_number": 3, "style": "aggressive", "evading": True},
            ),
            (
                10.12,
                make_sample("m1carbine", 140.0, seq=3, engine_ms=1120, now=10.12, eye=(0, 5, 50), yaw=28.0, pitch=0.0,
                            clip=10, stock=90, targets=(combat.ZombieTarget(2, (120, 65, 50)),)),
                [MovementProposal(keys="a", sprint=False, source="steering", priority=60)],
                {"round_number": 3, "style": "aggressive", "evading": True},
            ),
            (
                10.35,
                make_sample("m1carbine", 140.0, seq=4, engine_ms=1350, now=10.35, eye=(0, 35, 50), yaw=28.0, pitch=0.0,
                            clip=0, stock=90, targets=(combat.ZombieTarget(2, (120, 65, 50)),)),
                [MovementProposal(keys="w", sprint=True, source="steering", priority=60)],
                {"round_number": 3, "style": "aggressive", "evading": True},
            ),
            (
                10.60,
                make_sample("m1carbine", 140.0, seq=5, engine_ms=1600, now=10.60, eye=(0, 35, 50), yaw=28.0, pitch=0.0,
                            clip=0, stock=90, targets=(combat.ZombieTarget(2, (120, 65, 50)),)),
                [MovementProposal(keys="w", sprint=True, source="steering", priority=60)],
                {"round_number": 3, "style": "aggressive", "evading": True, "reloading": True},
            ),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            trace_path = Path(tmp) / "trace.jsonl"
            for now, sample, mv_props, ctx in steps:
                # Verify sample serialization round-trip preserves every field.
                rt = deserialize_sample(serialize_sample(sample))
                self.assertEqual(rt, sample)

                aim_p, wp_p = proposer.propose(
                    sample,
                    now=now,
                    round_number=ctx["round_number"],
                    style=ctx["style"],
                    evading=ctx["evading"],
                )
                reloading = ctx.get("reloading", proposer.is_reloading(sample))
                threat = min(
                    (
                        ((t.position[0] - sample.eye[0]) ** 2
                         + (t.position[1] - sample.eye[1]) ** 2
                         + (t.position[2] - sample.eye[2]) ** 2) ** 0.5
                        for t in sample.targets
                    ),
                    default=float("inf"),
                )
                plan = arbiter.resolve(
                    sample,
                    now=now,
                    reloading=reloading,
                    movement_proposals=mv_props,
                    aim_proposals=[aim_p] if aim_p else [],
                    weapon_proposals=[wp_p] if wp_p.action != "wait" else [],
                    threat_distance=threat,
                )
                if plan.aim is not None:
                    arbiter.commit_look(sample, now, *plan.aim.look)
                proposer.commit_dispatched(plan, sample, now)

                rec = TickRecord.build(
                    at=now,
                    now=now,
                    sample=sample,
                    movement_proposals=mv_props,
                    aim_proposals=[aim_p] if aim_p else [],
                    weapon_proposals=[wp_p] if wp_p.action != "wait" else [],
                    interact_proposals=[],
                    plan=plan,
                    context={**ctx, "reloading": reloading, "threat_distance": threat},
                )
                replay_mod.record_tick(trace_path, rec)

            loaded = replay_mod.load_trace(trace_path)
            self.assertEqual(len(loaded), len(steps))

            replayed = replay_mod.replay_trace(loaded)
            self.assertEqual(len(replayed), len(steps))
            for entry in replayed:
                self.assertEqual(entry["violations"], [])
                self.assertTrue(entry["matches_recorded"])

            summary = replay_mod.summarize_trace(loaded)
            self.assertEqual(summary["ticks"], 5)
            self.assertEqual(summary["samples"], 5)
            self.assertEqual(summary["looks"], 1)
            self.assertEqual(summary["fires"], 1)
            self.assertEqual(summary["reloads"], 1)
            self.assertEqual(summary["dodges"], 5)
            self.assertEqual(summary["sprints"], 0)
            self.assertEqual(summary["sprint_during_reload_violations"], 0)
            self.assertEqual(summary["double_queued_look_violations"], 0)
            self.assertEqual(summary["stalled_ticks"], 1)
            self.assertEqual(summary["weapons_seen"], ["m1carbine"])
            self.assertEqual(summary["rounds_seen"], [3])
            self.assertEqual(summary["rejection_counts"].get("look_in_flight"), 1)
            self.assertEqual(summary["rejection_counts"].get("action_disables_sprint"), 1)
            self.assertEqual(summary["rejection_counts"].get("reload_blocks_sprint"), 1)
            self.assertEqual(summary["rejection_counts"].get("hold_heading_during_dry_reload"), 1)

    def test_summarize_trace_flags_legacy_oscillation_regression(self):
        # Legacy reflex.jsonl rows mimicking pre-arbiter max-speed yaw ping-pong in final 3s.
        legacy = [
            {"at": 10.00, "kind": "look", "yaw": 0.0, "pitch": 0.0, "eye": [0, 0, 50], "look": [256, 0], "weapon": "thompson"},
            {"at": 10.05, "kind": "look", "yaw": 0.0, "pitch": 0.0, "eye": [0, 0, 50], "look": [-256, 0], "weapon": "thompson"},
            {"at": 10.10, "kind": "look", "yaw": -28.0, "pitch": 0.0, "eye": [0, 0, 50], "look": [256, 0], "weapon": "thompson"},
        ]
        summary = replay_mod.summarize_trace(legacy)
        self.assertEqual(summary["max_speed_yaws_final_3s"], 3)
        self.assertEqual(summary["yaw_reversals_final_3s"], 2)
        self.assertGreaterEqual(summary["double_queued_look_violations"], 1)


    def test_live_pack_strafe_fire_settle_regression_has_zero_violations(self):
        """Regression pinned to a live Der Riese Round 3 close-pack strafe+fire sequence."""
        arbiter = ActionArbiter()
        proposer = CombatProposer()
        records = []
        # 4 ticks across 0.45s: target right of view -> look -> settle -> strafe + fire.
        frames = [
            (613.66, 250, 200, 86, 104.7, 5, 27, (258, 259, 80)),
            (613.75, 245, 199, 83, 104.7, 5, 27, (254, 258, 80)),  # still settling
            (613.90, 232, 206, 77, 84.2, 5, 27, (238, 262, 77)),   # landed & aligned -> fire
            (614.05, 223, 213, 72, 84.2, 4, 27, (240, 260, 72)),
        ]
        for idx, (now, ex, ey, ez, yaw, clip, stock, tpos) in enumerate(frames, start=1):
            sample = make_sample(
                "zombie_gewehr43", 58.0, seq=idx, engine_ms=int(now * 1000), now=now,
                eye=(ex, ey, ez), yaw=yaw, pitch=0.0, clip=clip, stock=stock,
                targets=(combat.ZombieTarget(1, tpos),),
            )
            mv = [MovementProposal(keys="a", source="steering", priority=45, reason="open_space")]
            aim_p, wp_p = proposer.propose(sample, now=now, round_number=3, style="aggressive", evading=True)
            plan = arbiter.resolve(
                sample, now=now, reloading=False, movement_proposals=mv,
                aim_proposals=[aim_p] if aim_p else [],
                weapon_proposals=[wp_p] if wp_p.action != "wait" else [],
                threat_distance=58.0,
            )
            if plan.aim is not None:
                arbiter.commit_look(sample, now, *plan.aim.look)
            proposer.commit_dispatched(plan, sample, now)
            records.append(TickRecord.build(
                at=now, now=now, sample=sample, movement_proposals=mv,
                aim_proposals=[aim_p] if aim_p else [],
                weapon_proposals=[wp_p] if wp_p.action != "wait" else [],
                interact_proposals=[], plan=plan,
                context={"round": 3, "style": "aggressive", "evading": True, "reloading": False, "threat_distance": 58.0},
            ).to_dict())

        replayed = replay_mod.replay_trace(records)
        self.assertTrue(all(r["violations"] == [] for r in replayed))
        summary = replay_mod.summarize_trace(records)
        self.assertEqual(summary["double_queued_look_violations"], 0)
        self.assertEqual(summary["sprint_during_reload_violations"], 0)
        self.assertEqual(summary["yaw_reversals_final_3s"], 0)
        self.assertEqual(summary["rounds_seen"], [3])
        self.assertGreaterEqual(summary["fires"], 1)


if __name__ == "__main__":
    unittest.main()
