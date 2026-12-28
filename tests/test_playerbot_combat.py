"""Offline contracts for the test-only local game combat boundary."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_audit
from waw_harness import bridge, playerbot


class CombatBoundaryTests(unittest.TestCase):
    def test_only_named_consumer_can_request_combat_sample(self):
        audit = playerbot.AttemptAudit()
        self.assertEqual(audit.check_command("probe combat_sample", owner="combat"), "probe combat_sample")
        for command in ("probe combat_sample extra", "p0 probe combat_sample",
                        "p1 probe combat_sample", "face 90", "probe world"):
            with self.subTest(command=command), self.assertRaises(playerbot.IntegrityError):
                audit.check_command(command, owner="combat")
        with self.assertRaises(playerbot.IntegrityError):
            audit.check_command("probe combat_sample")
        self.assertEqual(audit.report()["eligibility"], "contaminated")
        self.assertEqual(bridge.validate_command("probe world"), "probe world")
        with self.assertRaises(bridge.BridgeError):
            bridge.validate_command("probe combat_sample")

    def test_release_leak_is_detected_even_in_stock_script(self):
        leak = 'x() { y = "combat_sample"; z = "COMBAT_SHOT"; w = "COMBAT_SCORE"; }'
        findings = build_audit.audit_forbidden_symbols({"maps/stock.gsc": leak}, owned=set())
        self.assertEqual({f["match"].lower() for f in findings},
                         {"combat_sample", "combat_shot", "combat_score"})
        new_leaks = build_audit.audit_forbidden_symbols(
            {"maps/stock.gsc": 'x() { y = "COMBAT_SHOT_TARGET"; z = "COMBAT_RELOAD_START"; v = "COMBAT_VITALS"; }'}, owned=set())
        self.assertEqual({f["match"].lower() for f in new_leaks},
                         {"combat_shot_target", "combat_reload_start", "combat_vitals"})

class SampleTests(unittest.TestCase):
    def test_only_correlated_visible_sample_is_accepted(self):
        from waw_harness.playerbot_combat import CombatSample
        from waw_harness.logtail import parse_event_line
        def event(payload, offset):
            return parse_event_line("BZT|" + payload, offset=offset, epoch=3)
        header = "PROBE|seq=7;kind=combat_sample;version=3;t=200;solo=1;alive=1;eye=1,2,3;yaw_cdeg=17900;pitch_cdeg=0;weapon=zombie_colt;clip=4;stock=20;count=1;combat_busy=0"
        target = "PROBE|seq=7;kind=combat_target;t=200;id=5;target=-100,0,3;visible=1"
        ack = event("ACK|seq=7;nonce=abc;cmd=probe;t=200;ok=1;kind=combat_sample", 13)
        reply = bridge.BridgeReply(7, bridge.COMBAT_COMMAND, "abc", ack,
                                   [event(target, 11), event(header, 12), ack], .1, 1)
        sample = CombatSample.from_reply(reply, started=10, ended=10.1, epoch=3, generation=0, cursor=10)
        self.assertEqual(sample.targets[0].entity, 5)
        for bad in (target.replace("visible=1", "visible=0"),
                    target.replace("t=200", "t=199"), target.replace("seq=7", "seq=8"),
                    target.replace("target=-100,0,3", "target=inf,0,3")):
            reply.events[0] = event(bad, 11)
            with self.assertRaises(ValueError):
                CombatSample.from_reply(reply, started=10, ended=10.1, epoch=3, generation=0, cursor=10)

class CombatPolicyTests(unittest.TestCase):
    def test_delay_loss_and_reacquisition(self):
        from dataclasses import replace
        from waw_harness.playerbot_combat import CombatSample, ZombieTarget, CombatPolicy, AimSettings
        axes = {"yaw": {"small_step_median": -.1, "max_count_supported": 64},
                "pitch": {"small_step_median": .1, "max_count_supported": 64}}
        policy = CombatPolicy(AimSettings(reaction_delay_ms=150, aim_error_sd_deg=0, seed=9), axes)
        sample = CombatSample(1, 3, 0, 100, 0, .1, (0, 0, 0), 179, 0, "zombie_colt", 3, 20,
                              (ZombieTarget(5, (-100, 0, 0)),))
        self.assertEqual(policy.decide(sample, now=.1, enabled=True).action, "wait")
        fresh = replace(sample, seq=2, started=.2, ended=.3, engine_ms=300)
        self.assertEqual(policy.decide(fresh, now=.3, enabled=True).action, "fire")
        empty = replace(fresh, seq=3, started=.31, ended=.4, engine_ms=400, targets=())
        self.assertEqual(policy.decide(empty, now=.4, enabled=True).action, "wait")
        renewed = replace(fresh, seq=4, started=.41, ended=.5, engine_ms=500)
        self.assertEqual(policy.decide(renewed, now=.5, enabled=True).action, "wait")
        self.assertEqual(policy.decide(renewed, now=1.1, enabled=True).action, "wait")

class DispatchTests(unittest.TestCase):
    def test_phase_gate_and_balanced_real_input_boundary(self):
        from types import SimpleNamespace
        from waw_harness.playerbot_combat import CombatDecision, dispatch_combat
        edges = []
        owner = SimpleNamespace(button_down=lambda k: edges.append(("down", k)),
                                button_up=lambda k: edges.append(("up", k)))
        allowed = iter([True, False])
        self.assertFalse(dispatch_combat(owner, CombatDecision("fire"), allowed=lambda: next(allowed),
                                         sleep=lambda _: None))
        self.assertEqual(edges, [("down", 1), ("up", 1)])
        self.assertFalse(dispatch_combat(owner, CombatDecision("fire"), allowed=lambda: False,
                                         sleep=lambda _: None))
        self.assertEqual(edges, [("down", 1), ("up", 1)])

    def test_independent_deadline_releases_game_button_while_driver_stalls(self):
        import subprocess
        import threading
        from unittest.mock import patch
        from waw_harness.input import XInput
        from waw_harness.playerbot_combat import CombatDecision, dispatch_combat

        released = threading.Event()
        stalled = threading.Event()
        resume = threading.Event()
        edges = []
        errors = []

        def command(args, **kwargs):
            edges.append(args[1:])
            if args[1] == "mouseup":
                released.set()
            return subprocess.CompletedProcess(args, 0, "", "")

        def stall(_):
            stalled.set()
            resume.wait(2)

        def drive():
            try:
                dispatch_combat(owner, CombatDecision("fire"), allowed=lambda: True, sleep=stall)
            except Exception as exc:
                errors.append(exc)

        with patch("waw_harness.input.subprocess.run", side_effect=command):
            with XInput(":fake", backend="xdotool") as owner:
                driver = threading.Thread(target=drive)
                driver.start()
                try:
                    self.assertTrue(stalled.wait(1))
                    self.assertTrue(released.wait(.5), "independent release deadline missed")
                finally:
                    resume.set()
                    driver.join(2)
                self.assertFalse(driver.is_alive())
                self.assertFalse(errors)
                self.assertEqual(owner.held_buttons, [])
                self.assertEqual(edges, [["mousedown", "1"], ["mouseup", "1"]])

    def test_inflight_game_acquisition_is_neutralized_and_not_accepted(self):
        import subprocess
        import threading
        from unittest.mock import patch
        from waw_harness.input import InputError, XInput
        from waw_harness.playerbot_combat import CombatDecision, dispatch_combat

        first_release = threading.Event()
        resume = threading.Event()
        edges = []
        errors = []

        def command(args, **kwargs):
            edges.append(args[1:])
            if args[1] == "mousedown":
                resume.wait(2)
            elif args[1] == "mouseup":
                first_release.set()
            return subprocess.CompletedProcess(args, 0, "", "")

        def drive():
            try:
                dispatch_combat(owner, CombatDecision("fire"), allowed=lambda: True)
            except Exception as exc:
                errors.append(exc)

        with patch("waw_harness.input.subprocess.run", side_effect=command):
            with XInput(":fake", backend="xdotool") as owner:
                driver = threading.Thread(target=drive)
                driver.start()
                try:
                    self.assertTrue(first_release.wait(.5))
                finally:
                    resume.set()
                    driver.join(2)
                self.assertFalse(driver.is_alive())
                self.assertEqual(len(errors), 1)
                self.assertIsInstance(errors[0], InputError)
                self.assertEqual(owner.held_buttons, [])
                self.assertEqual(edges, [["mousedown", "1"], ["mouseup", "1"], ["mouseup", "1"]])

    def test_all_actual_action_edges_and_ambiguous_backend_failures(self):
        import subprocess
        from unittest.mock import patch
        from waw_harness.input import InputError, XInput
        from waw_harness.playerbot_combat import CombatDecision, dispatch_combat

        for action, down, up, control in (("fire", "mousedown", "mouseup", "1"),
                                         ("reload", "keydown", "keyup", "r"),
                                         ("knife", "keydown", "keyup", "v")):
            for failure in ("none", "gate", "down", "up"):
                with self.subTest(action=action, failure=failure):
                    commands = []
                    def command(args, **_):
                        commands.append(args[1:])
                        op = args[1]
                        fails = ((failure == "down" and op == down)
                                 or (failure == "up" and op == up
                                     and commands.count([up, control]) == 1))
                        return subprocess.CompletedProcess(args, int(fails), "", "test fault" if fails else "")
                    gate = iter([True, failure != "gate"])
                    with patch("waw_harness.input.subprocess.run", side_effect=command):
                        with XInput(":fake", backend="xdotool") as owner:
                            if failure in ("down", "up"):
                                with self.assertRaises(InputError):
                                    dispatch_combat(owner, CombatDecision(action),
                                                    allowed=lambda: next(gate), sleep=lambda _: None)
                                owner.release_all()
                            else:
                                self.assertEqual(dispatch_combat(owner, CombatDecision(action),
                                                 allowed=lambda: next(gate), sleep=lambda _: None), failure == "none")
                            self.assertEqual(commands[:2], [[down, control], [up, control]])
                            self.assertEqual(commands[2:], [[up, control]] if failure == "up" else [])
                            self.assertFalse(owner.held)
                            self.assertFalse(owner.held_buttons)

    def test_keyboard_actions_release_on_independent_deadline(self):
        import subprocess
        import threading
        from unittest.mock import patch
        from waw_harness.input import XInput
        from waw_harness.playerbot_combat import CombatDecision, dispatch_combat

        for action, key in (("reload", "r"), ("knife", "v")):
            with self.subTest(action=action):
                released, resume = threading.Event(), threading.Event()
                commands, errors = [], []
                def command(args, **_):
                    commands.append(args[1:])
                    if args[1] == "keyup":
                        released.set()
                    return subprocess.CompletedProcess(args, 0, "", "")
                def drive(owner):
                    try:
                        dispatch_combat(owner, CombatDecision(action), allowed=lambda: True,
                                        sleep=lambda _: resume.wait(2))
                    except Exception as exc:
                        errors.append(exc)
                with patch("waw_harness.input.subprocess.run", side_effect=command):
                    with XInput(":fake", backend="xdotool") as owner:
                        thread = threading.Thread(target=drive, args=(owner,))
                        thread.start()
                        try:
                            self.assertTrue(released.wait(.5), "release depended on stalled driver")
                        finally:
                            resume.set()
                            thread.join(2)
                        self.assertFalse(thread.is_alive())
                        self.assertFalse(errors)
                        self.assertFalse(owner.held)
                self.assertEqual(commands, [["keydown", key], ["keyup", key]])

    def test_preferred_xlib_action_faults_neutralize_real_owner(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from waw_harness.input import InputError, XInput
        from waw_harness.playerbot_combat import CombatDecision, dispatch_combat

        for action, down, up, control in (("fire", 4, 5, 1), ("reload", 2, 3, 114),
                                         ("knife", 2, 3, 118)):
            for fault in (None, down, up):
                with self.subTest(action=action, fault=fault):
                    events = []
                    connection = SimpleNamespace(has_extension=lambda _: True, close=lambda: None,
                        set_error_handler=lambda fn: setattr(connection, "on_error", fn),
                        keysym_to_keycode=lambda key: key)
                    def sync():
                        if fault is not None and events[-1][0] == fault and sum(x[0] == fault for x in events) == 1:
                            connection.on_error(OSError("protocol fault"), None)
                    connection.sync = sync
                    xtest = SimpleNamespace(fake_input=lambda conn, event, detail: events.append((event, detail)))
                    xlib = SimpleNamespace(display=SimpleNamespace(Display=lambda _: connection),
                        X=SimpleNamespace(KeyPress=2, KeyRelease=3, ButtonPress=4, ButtonRelease=5),
                        XK=SimpleNamespace(string_to_keysym=ord))
                    with patch.dict(sys.modules, {"Xlib": xlib, "Xlib.ext": SimpleNamespace(xtest=xtest)}):
                        with XInput(":fake", backend="xlib") as owner:
                            if fault is None:
                                self.assertTrue(dispatch_combat(owner, CombatDecision(action),
                                                    allowed=lambda: True, sleep=lambda _: None))
                            else:
                                with self.assertRaises(InputError):
                                    dispatch_combat(owner, CombatDecision(action),
                                                    allowed=lambda: True, sleep=lambda _: None)
                                owner.release_all()
                            self.assertFalse(owner.held)
                            self.assertFalse(owner.held_buttons)
                            self.assertEqual(len(owner.attempt_log)-len(owner.log), int(fault is not None))
                    self.assertEqual(events[:2], [(down, control), (up, control)])
                    self.assertEqual(events[2:], [(up, control)] if fault == up else [])

    def test_policy_has_no_frame_or_route_input_and_signed_clamp(self):
        from dataclasses import replace
        from waw_harness.playerbot_combat import CombatSample, ZombieTarget, CombatPolicy, AimSettings
        axes = {"yaw": {"small_step_median": -.1, "max_count_supported": 64},
                "pitch": {"small_step_median": .1, "max_count_supported": 64}}
        settings = AimSettings(0, 0, 12)
        sample = CombatSample(1, 3, 0, 100, 0, .1, (0,0,0), -170, 0, "zombie_colt", 4, 20,
                              (ZombieTarget(5, (-200, 0, 100)),))
        a, b = CombatPolicy(settings, axes), CombatPolicy(settings, axes)
        # No frame argument exists; changing a route image cannot enter this seam.
        self.assertEqual(a.decide(sample, now=.1, enabled=True),
                         b.decide(sample, now=.1, enabled=True))
        c = CombatPolicy(settings, axes)
        look = c.decide(sample, now=.1, enabled=True)
        self.assertEqual(look.action, "look")
        self.assertGreater(look.look[0], 0)
        self.assertLess(look.look[1], 0)
        self.assertLessEqual(max(map(abs, look.look)), 64)
        swapped = replace(sample, targets=(ZombieTarget(6, (200, 0, 0)),))
        self.assertNotEqual(CombatPolicy(settings, axes).decide(swapped, now=.1, enabled=True), look)

    def test_reload_knife_empty_and_phase_gate(self):
        from dataclasses import replace
        from waw_harness.playerbot_combat import CombatSample, ZombieTarget, CombatPolicy, AimSettings
        axes = {"yaw": {"small_step_median": -.1, "max_count_supported": 64},
                "pitch": {"small_step_median": .1, "max_count_supported": 64}}
        sample = CombatSample(1, 1, 0, 100, 0, .1, (0,0,0), 0, 0, "zombie_colt", 0, 20,
                              (ZombieTarget(1, (200,0,0)),))
        def action(s, enabled=True):
            return CombatPolicy(AimSettings(0,0,1), axes).decide(s, now=.1, enabled=enabled).action
        self.assertEqual(action(sample), "reload")
        self.assertEqual(action(replace(sample, stock=0)), "wait")
        self.assertEqual(action(replace(sample, targets=(ZombieTarget(1,(30,0,0)),))), "knife")
        self.assertEqual(action(replace(sample, clip=4)), "fire")
        self.assertEqual(action(replace(sample, clip=4, weapon_busy=True)), "wait")
        self.assertEqual(action(replace(sample, weapon_busy=True)), "wait")
        self.assertEqual(action(replace(sample, clip=4), enabled=False), "wait")


    def test_observed_partial_clip_reloads_in_a_lull(self):
        from dataclasses import replace
        from waw_harness.playerbot_combat import CombatSample, CombatPolicy, AimSettings
        axes = {name: {"small_step_median": scale, "max_count_supported": 64}
                for name, scale in (("yaw", -.1), ("pitch", .1))}
        policy = CombatPolicy(AimSettings(0, 0), axes)
        initial = CombatSample(1, 1, 0, 100, 0, .1, (0, 0, 0), 0, 0,
                               "zombie_colt", 8, 20, ())
        self.assertEqual(policy.decide(initial, now=.1, enabled=True).action, "wait")
        depleted = replace(initial, seq=2, engine_ms=200, started=.2, ended=.3, clip=5)
        self.assertEqual(policy.decide(depleted, now=.3, enabled=True).action, "reload")
        busy = replace(depleted, seq=3, engine_ms=300, started=.4, ended=.5, weapon_busy=True)
        self.assertEqual(policy.decide(busy, now=.5, enabled=True).action, "wait")

    def test_seeded_private_replay_rejects_changed_decision(self):
        from dataclasses import asdict
        from waw_harness.playerbot_combat import CombatSample, ZombieTarget, CombatPolicy, AimSettings, replay_decisions
        axes = {"yaw": {"small_step_median": -.1, "max_count_supported": 64},
                "pitch": {"small_step_median": .1, "max_count_supported": 64}}
        settings = AimSettings(0, 2, 123)
        sample = CombatSample(1, 1, 0, 100, 0, .1, (0,0,0), 0, 0, "zombie_colt", 4, 20,
                              (ZombieTarget(1, (200, 0, 0)),))
        decision = CombatPolicy(settings, axes).decide(sample, now=.1, enabled=True)
        track = [{"sample": asdict(sample), "decision": asdict(decision), "decision_at": .1, "enabled": True}]
        replay_decisions(track, settings, axes)
        track[0]["decision"]["action"] = "reload"
        with self.assertRaises(ValueError):
            replay_decisions(track, settings, axes)


class ReloadEvidenceTests(unittest.TestCase):
    """v4: an empty clip must not sit behind a blind two second cooldown."""

    axes = {"yaw": {"small_step_median": -.1, "max_count_supported": 64},
            "pitch": {"small_step_median": .1, "max_count_supported": 64}}

    def policy(self, version):
        from waw_harness.playerbot_combat import CombatPolicy, AimSettings
        return CombatPolicy(AimSettings(0, 0, 1), self.axes, controller_version=version)

    def empty(self, **fields):
        from dataclasses import replace
        from waw_harness.playerbot_combat import CombatSample, ZombieTarget
        sample = CombatSample(1, 1, 0, 100, 0, .1, (0, 0, 0), 0, 0, "zombie_colt", 0, 20,
                              (ZombieTarget(1, (200, 0, 0)),))
        return replace(sample, **fields)

    def test_dropped_reload_tap_is_retried_inside_the_bounded_window(self):
        from waw_harness.playerbot_combat import RELOAD_RETRY_S
        policy = self.policy(4)
        self.assertEqual(policy.decide(self.empty(), now=.1, enabled=True).action, "reload")
        # The engine silently ignored the tap; the clip never moved.
        dropped = self.empty(seq=2, engine_ms=200, started=.2, ended=.3)
        self.assertEqual(policy.decide(dropped, now=.3, enabled=True).action, "wait")
        retry = self.empty(seq=3, engine_ms=700, started=RELOAD_RETRY_S, ended=RELOAD_RETRY_S + .1)
        self.assertEqual(policy.decide(retry, now=RELOAD_RETRY_S + .1, enabled=True).action, "reload")

    def test_landed_reload_re_arms_from_the_observed_clip(self):
        policy = self.policy(4)
        self.assertEqual(policy.decide(self.empty(), now=.1, enabled=True).action, "reload")
        restored = self.empty(seq=2, engine_ms=200, started=.2, ended=.3, clip=8, stock=12)
        self.assertEqual(policy.decide(restored, now=.3, enabled=True).action, "fire")

    def test_camera_keeps_tracking_while_a_reload_is_pending(self):
        from waw_harness.playerbot_combat import ZombieTarget
        policy = self.policy(4)
        self.assertEqual(policy.decide(self.empty(), now=.1, enabled=True).action, "reload")
        off = self.empty(seq=2, engine_ms=200, started=.2, ended=.3,
                         targets=(ZombieTarget(1, (200, 60, 0)),))
        self.assertEqual(policy.decide(off, now=.3, enabled=True).action, "look")

    def test_v3_archives_keep_their_original_blind_cooldown(self):
        policy = self.policy(3)
        self.assertEqual(policy.decide(self.empty(), now=.1, enabled=True).action, "reload")
        dropped = self.empty(seq=2, engine_ms=200, started=.2, ended=.3)
        self.assertEqual(policy.decide(dropped, now=.3, enabled=True).action, "wait")
        # v3 keeps waiting out the whole fixed cooldown before a second tap.
        late = self.empty(seq=3, engine_ms=2000, started=1.9, ended=2.0)
        self.assertEqual(policy.decide(late, now=2.0, enabled=True).action, "wait")
        later = self.empty(seq=4, engine_ms=2200, started=2.1, ended=2.2)
        self.assertEqual(policy.decide(later, now=2.2, enabled=True).action, "reload")

    def test_provenance_admits_only_the_supported_controller_pairs(self):
        from waw_harness.playerbot_combat import AimSettings
        self.assertEqual(AimSettings().provenance(None, controller_version=4, probe_version=3)["combat_controller_version"], 4)
        self.assertEqual(AimSettings().provenance(None, controller_version=5, probe_version=3)["combat_controller_version"], 5)
        self.assertEqual(AimSettings().provenance(None, controller_version=6, probe_version=3)["combat_controller_version"], 6)
        self.assertEqual(AimSettings().provenance(None, controller_version=7, probe_version=3)["combat_controller_version"], 7)
        self.assertEqual(AimSettings().provenance(None, controller_version=10, probe_version=3)["combat_controller_version"], 10)
        for controller, probe in ((10, 2), (4, 2), (5, 2), (6, 2), (7, 2), (8, 2), (9, 2), (4, 4)):
            with self.subTest(controller=controller), self.assertRaises(ValueError):
                AimSettings().provenance(None, controller_version=controller, probe_version=probe)

    def test_no_round_is_spent_where_the_aim_solution_cannot_land(self):
        from waw_harness.playerbot_combat import FIRE_MISS_UNITS, ZombieTarget
        policy = self.policy(4)
        # A 1.4 degree true offset is inside the fire gate, but at 900 units it
        # is a ~22 unit miss, far outside the bounded engagement solution.
        far = self.empty(seq=1, clip=8, targets=(ZombieTarget(1, (900, 22, 0)),))
        self.assertEqual(policy.decide(far, now=.1, enabled=True).action, "wait")
        # The same aim solution at 120 units is a ~3 unit miss.
        near = self.empty(seq=2, engine_ms=200, started=.2, ended=.3, clip=8,
                          targets=(ZombieTarget(1, (120, 3, 0)),))
        self.assertEqual(policy.decide(near, now=.3, enabled=True).action, "fire")
        # v3 archives keep spending the round at any distance.
        legacy = self.policy(3)
        self.assertEqual(legacy.decide(far, now=.1, enabled=True).action, "fire")
        self.assertEqual(FIRE_MISS_UNITS, 20.)


class WeaponFireGateTests(unittest.TestCase):
    """v8 (#289 round 3): the Kar98k fire gate is 5 units of lateral error; the pistol keeps 20."""

    axes = {"yaw": {"small_step_median": -.1, "max_count_supported": 64},
            "pitch": {"small_step_median": .1, "max_count_supported": 64}}

    def decide(self, version, weapon, lateral, distance=600):
        from dataclasses import replace
        from waw_harness.playerbot_combat import AimSettings, CombatPolicy, CombatSample, ZombieTarget
        policy = CombatPolicy(AimSettings(0, 0, 1), self.axes, controller_version=version)
        sample = CombatSample(1, 1, 0, 100, 0, .1, (0, 0, 0), 0, 0, weapon, 8, 40,
                              (ZombieTarget(1, (distance, lateral, 0)),))
        return policy.decide(sample, now=.1, enabled=True).action

    def test_kar98k_round_is_withheld_when_its_lateral_error_is_outside_the_measured_hit_window(self):
        # Round 3 of #289 take 2: 6 of 7 Kar98k shots with pre-shot lateral error under 5 units hit;
        # none of 9 shots between 5 and 10 units did. A 6 unit miss at 600 units is steered, not fired.
        self.assertEqual(self.decide(8, "kar98k", 6), "look")

    def test_kar98k_fires_inside_the_measured_hit_window(self):
        self.assertEqual(self.decide(8, "kar98k", 4), "fire")

    def test_pistol_keeps_the_twenty_unit_gate(self):
        self.assertEqual(self.decide(8, "zombie_colt", 6), "fire")
        self.assertEqual(self.decide(8, "zombie_colt", 25), "look")

    def test_archived_controller_versions_keep_the_single_gate(self):
        self.assertEqual(self.decide(7, "kar98k", 6), "fire")

    def test_rifle_gate_constant_and_guidance_version(self):
        from waw_harness.playerbot_combat import AimSettings, FIRE_MISS_UNITS, RIFLE_FIRE_MISS_UNITS, CONTROLLER_VERSION
        self.assertEqual((RIFLE_FIRE_MISS_UNITS, FIRE_MISS_UNITS), (5., 20.))
        self.assertEqual(CONTROLLER_VERSION, 13)
        self.assertEqual(AimSettings().provenance(None, controller_version=11, probe_version=3)["combat_controller_version"], 11)
        self.assertEqual(AimSettings().provenance(None, controller_version=10, probe_version=3)["combat_controller_version"], 10)
        self.assertEqual(AimSettings().provenance(None, controller_version=9, probe_version=3)["combat_controller_version"], 9)
        with self.assertRaises(ValueError):
            AimSettings().provenance(None, controller_version=8, probe_version=2)


class LookStepVersionTests(unittest.TestCase):
    """v12 (#289 take 7): the policy requests the whole aim error and the envelope owns the turn speed.

    v11 and older kept the 4 degree per-sample step, so their recorded decisions still replay exactly.
    """
    axes = {"yaw": {"small_step_median": .1, "max_count_supported": 64},
            "pitch": {"small_step_median": .1, "max_count_supported": 64}}

    def look_degrees(self, version):
        from waw_harness.playerbot_combat import AimSettings, CombatPolicy, CombatSample, ZombieTarget
        policy = CombatPolicy(AimSettings(reaction_delay_ms=0, aim_error_sd_deg=0), self.axes,
                              controller_version=version)
        # A zombie 300 units out at 30 degrees to the left of the view: a 30 degree yaw error.
        sample = CombatSample(1, 3, 0, 100, 0, .1, (0, 0, 60), 0, 0, "kar98k", 4, 20,
                              (ZombieTarget(5, (260, 150, 60)),))
        decision = policy.decide(sample, now=.1, enabled=True)
        self.assertEqual(decision.action, "look")
        return max(abs(count) for count in decision.look) * self.axes["yaw"]["small_step_median"]

    def test_v12_requests_the_whole_error_capped_only_by_the_calibrated_count_range(self):
        self.assertGreater(self.look_degrees(12), 4.0)  # clipped at 64 counts (6.4 deg), not at 4 deg

    def test_v11_keeps_its_four_degree_per_sample_step(self):
        self.assertLessEqual(self.look_degrees(11), 4.0 + 1e-9)
        self.assertGreater(self.look_degrees(11), 3.9)


class FarAcquisitionSettlesTests(unittest.TestCase):
    """v11 (#289 take 6): an acquisition whose aim noise exceeds the 1.5 degree look tolerance must still settle.

    v10 steered to the noisy aim point while the rifle's lateral gate refused that point at range, then steered back
    onto the true target, which the same tolerance refused again: a period-two cycle with no shot. The ideal camera
    below applies every look count exactly, so only the controller's own decisions decide the outcome.
    """

    axes = {"yaw": {"small_step_median": .11, "max_count_supported": 64},
            "pitch": {"small_step_median": .11, "max_count_supported": 64}}

    def shot_tick(self, distance, seed, controller_version=None, weapon="kar98k", ticks=80):
        """Tick of the first fire decision against a static target straight ahead, or None."""
        from waw_harness.playerbot_combat import AimSettings, CombatPolicy, CombatSample, ZombieTarget
        kwargs = {} if controller_version is None else {"controller_version": controller_version}
        policy = CombatPolicy(AimSettings(seed=seed), self.axes, **kwargs)
        eye, target = (0, 0, 60), (distance, 0, 60)
        yaw, pitch, now, engine = 150., 0., 100., 18000
        for seq in range(1, ticks + 1):
            now += .1
            engine += 100
            sample = CombatSample(seq, 1, 1, engine, now - .05, now - .03, eye, CombatPolicy.wrap(yaw), pitch,
                                  weapon, 5, 50, (ZombieTarget(1, target),), False, seq)
            decision = policy.decide(sample, now=now, enabled=True)
            if decision.action == "fire":
                return seq
            if decision.action == "look":
                yaw += decision.look[0] * self.axes["yaw"]["small_step_median"]
                pitch += decision.look[1] * self.axes["pitch"]["small_step_median"]
        return None

    def test_far_rifle_settles_for_every_acquisition_draw(self):
        self.assertEqual([seed for seed in range(40) if self.shot_tick(400, seed) is None], [])

    def test_mid_range_rifle_settles_for_every_acquisition_draw(self):
        self.assertEqual([seed for seed in range(40) if self.shot_tick(120, seed) is None], [])

    def test_archived_v10_keeps_its_recorded_decisions(self):
        # The take 6 evidence was made by v10; its decisions stay reproducible for replay, cycle and all.
        self.assertIsNone(self.shot_tick(400, 0, controller_version=10))

    def test_registration_admits_v13_with_the_rifle_probe_and_keeps_v12_and_v11_archived(self):
        from waw_harness.playerbot_combat import AimSettings, CONTROLLER_VERSION, GUIDANCE_VERSIONS
        self.assertEqual(CONTROLLER_VERSION, 13)
        self.assertIn((13, 3), GUIDANCE_VERSIONS)
        self.assertIn((12, 3), GUIDANCE_VERSIONS)
        self.assertIn((11, 3), GUIDANCE_VERSIONS)
        self.assertEqual(AimSettings().provenance(None, controller_version=13, probe_version=3)["combat_controller_version"], 13)


class ReleaseArtifactTests(unittest.TestCase):
    def test_compiled_probe_event_leak_is_detected(self):
        import tempfile
        import zlib
        import build_mod
        with tempfile.TemporaryDirectory() as tmp:
            ff = Path(tmp) / "mod.ff"
            ff.write_bytes(b"IWff" + b"\0" * 8 + zlib.compress(b"combat_sample\0COMBAT_SHOT\0COMBAT_SHOT_TARGET\0COMBAT_RELOAD_START\0bzt_combat_watch\0"))
            self.assertEqual(set(build_mod.fastfile_test_symbol_hits(ff)),
                             {"combat_sample", "COMBAT_SHOT", "COMBAT_SHOT_TARGET", "COMBAT_RELOAD_START", "bzt_combat_watch"})



class GuidedGameTickTests(unittest.TestCase):
    def test_uses_existing_calibrated_owner_and_preserves_private_dispatch(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from waw_harness.playerbot_combat import (
            AimSettings, CombatPolicy, CombatSample, ZombieTarget, GuidedGameCombat,
        )
        from waw_harness.playerbot_motion import MotionEnvelope
        from waw_harness.input import XInput
        import subprocess
        axes = {name: {"small_step_median": scale, "max_count_supported": 64}
                for name, scale in (("yaw", -.1), ("pitch", .1))}
        sample = CombatSample(1, 1, 0, 100, 9.8, 9.9, (0, 0, 0),
                              0, 0, "zombie_colt", 4, 20,
                              (ZombieTarget(1, (200, 0, 0)),))
        policy = CombatPolicy(AimSettings(0, 0), axes)
        with patch("waw_harness.input.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "", "")):
            with XInput(":fake", backend="xdotool") as owner:
                owner.motion = MotionEnvelope((-.1, .1))
                ctx = SimpleNamespace(input=owner)
                combat = GuidedGameCombat(ctx, policy, clock=lambda: 10)
                with patch("waw_harness.playerbot_combat.sample_game", return_value=sample):
                    self.assertIsNone(combat.tick(lambda: True))
                self.assertEqual([item[1:] for item in owner.log], [("button_down", "1"), ("button_up", "1")])
                self.assertEqual(combat.track[0]["decision"]["action"], "fire")
                self.assertEqual(combat.track[0]["input"], owner.log)
                self.assertTrue(combat.track[0]["dispatched"])
                self.assertFalse(owner.held_buttons)

    def test_notification_error_reports_console_tick_resolution(self):
        from waw_harness.playerbot_combat import summarize_combat

        for console, expected in [('      sv_fps "20"\r\n', 50),
                                  ('      sv_fps "40"\n', 25),
                                  ('', None),
                                  ('      sv_fps "0"\n', None),
                                  ('sv_fps "20"\nsv_fps "40"\n', None)]:
            with self.subTest(console=console):
                report = summarize_combat([], [], console_text=console)
                self.assertEqual(report["server_tick_period_ms"], expected)

    def test_game_outcomes_use_engine_events_not_requested_actions(self):
        from waw_harness.playerbot_combat import summarize_combat

        def tick(engine_ms, clip, stock, action, dispatched=True):
            return {"sample": {"epoch": 1, "engine_ms": engine_ms,
                               "weapon": "zombie_colt", "clip": clip, "stock": stock},
                    "decision": {"action": action, "reaction_ms": 350, "angular_error_deg": 2},
                    "dispatched": dispatched}
        track = [tick(100, 2, 10, "fire"), tick(200, 1, 10, "fire", False),
                 tick(300, 1, 10, "reload"), tick(400, 8, 3, "wait"),
                 tick(500, 8, 3, "knife")]
        events = [{"event_type": "COMBAT_SHOT", "epoch": 1, "t": "150", "weapon": "zombie_colt"},
                  {"event_type": "COMBAT_SHOT", "epoch": 1, "t": "250", "weapon": "zombie_colt"},
                  {"event_type": "COMBAT_SCORE", "epoch": 1, "t": "151", "event": "damage"},
                  {"event_type": "COMBAT_SCORE", "epoch": 1, "t": "152", "event": "death"}]
        result = summarize_combat(track, events)
        self.assertEqual(result["shots"], 2)
        self.assertEqual(result["hit_awards"], 1)
        self.assertEqual(result["kills"], 1)
        self.assertEqual(result["reload_attempts"], 1)
        self.assertEqual(result["reload_completions"], 1)
        self.assertEqual(result["knife_attempts"], 1)
        self.assertEqual(result["matched_shot_count"], 1)
        self.assertEqual(result["reaction_ms"], [])  # no observed dispatch timestamp
        self.assertEqual(result["acquisition_to_fire_decision_age_ms"], [350])
        self.assertEqual(result["angular_error_deg"], [])
        self.assertEqual(result["pre_shot_angular_error_deg"], [2])
        # A real engine shot can have the same 50ms server timestamp as
        # its following observation. Log ordering, not host clock inference,
        # distinguishes which action produced it.
        track[0]["sample"]["ack_offset"] = 11
        track[1]["sample"]["ack_offset"] = 20
        events[0].update(t="200", source_offset=15)
        result = summarize_combat(track, events)
        self.assertEqual(result["matched_shot_count"], 1)
        events[0]["source_offset"] = 25
        self.assertEqual(summarize_combat(track, events)["matched_shot_count"], 0)

    def test_native_shot_can_arrive_after_an_intervening_probe(self):
        from waw_harness.playerbot_combat import summarize_combat

        def tick(t, offset, action, dispatched=False):
            return {"sample": {"epoch": 1, "engine_ms": t, "ack_offset": offset,
                               "weapon": "zombie_colt", "clip": 5, "stock": 10},
                    "decision": {"action": action, "entity": 5, "reaction_ms": 250,
                                 "angular_error_deg": 1}, "dispatched": dispatched}
        track = [tick(100, 10, "fire", True), tick(150, 20, "wait"),
                 tick(200, 30, "wait"), tick(250, 40, "fire", True),
                 tick(350, 50, "wait")]
        events = [{"event_type": "COMBAT_SHOT", "epoch": 1, "weapon": "zombie_colt",
                   "t": "200", "source_offset": 25},
                  {"event_type": "COMBAT_SHOT", "epoch": 1, "weapon": "zombie_colt",
                   "t": "350", "source_offset": 45}]
        result = summarize_combat(track, events)
        self.assertEqual(result["matched_shot_count"], 2)
        self.assertEqual([b["probe_engine_ms"] for b in result["shot_brackets"]], [100, 250])

    def test_recovery_phase_reset_does_not_discard_prior_actual_shot(self):
        from waw_harness.playerbot_combat import summarize_combat
        before = {"sample": {"epoch": 1, "generation": 2, "engine_ms": 100, "ack_offset": 10,
                             "weapon": "zombie_colt", "clip": 4, "stock": 20},
                  "decision": {"action": "fire", "entity": 5, "reaction_ms": 250,
                               "angular_error_deg": 1}, "dispatched": True}
        after = {"sample": {**before["sample"], "engine_ms": 600, "ack_offset": 40},
                 "decision": {"action": "wait"}}
        events = [{"event_type": "COMBAT_SHOT", "epoch": 1, "weapon": "zombie_colt",
                   "t": "200", "source_offset": 20}]
        track = [before, {"reset": True}, after]
        self.assertEqual(summarize_combat(track, events)["matched_shot_count"], 1)
        events[0]["t"] = "300"  # still bounded, even during a long recovery
        self.assertEqual(summarize_combat(track, events)["matched_shot_count"], 0)

    def test_shot_error_uses_native_notification_pose_not_preceding_probe(self):
        from waw_harness.playerbot_combat import summarize_combat

        shot = {"sample": {"epoch": 1, "engine_ms": 100, "weapon": "zombie_colt",
                           "clip": 2, "stock": 10}, "decision_at": 10,
                "decision": {"action": "fire", "entity": 5, "reaction_ms": 250,
                             "angular_error_deg": 1}, "dispatched": True}
        after = {"sample": {**shot["sample"], "engine_ms": 200},
                 "decision": {"action": "wait"}, "dispatched": False}
        events = [{"event_type": "COMBAT_SHOT", "epoch": 1, "t": "150", "weapon": "zombie_colt",
                   "shot": "3", "eye_cu": "0,0,0", "yaw_cdeg": "9000", "pitch_cdeg": "0"},
                  {"event_type": "COMBAT_SHOT_TARGET", "epoch": 1, "t": "150", "shot": "3",
                   "id": "5", "target_cu": "10000,0,0"},
                  {"event_type": "COMBAT_SHOT_TARGET", "epoch": 1, "t": "150", "shot": "3",
                   "id": "6", "target_cu": "0,10000,0"}]
        result = summarize_combat([shot, after], events)
        self.assertEqual(result["angular_error_deg"], [90])
        self.assertEqual(result["pre_shot_angular_error_deg"], [1])
        self.assertEqual(result["angular_error_denominator"], 1)
        # A different entity's pose, stale time or absent shot observation
        # cannot silently become a precise measurement.
        events[1]["t"] = "151"
        result = summarize_combat([shot, after], events)
        self.assertEqual(result["angular_error_deg"], [])
        self.assertEqual(result["pre_shot_angular_error_deg"], [1])

    def test_sustained_acquisition_reports_first_response_separately_from_shot_age(self):
        from waw_harness.playerbot_combat import summarize_combat

        def tick(at, action, age, engine_ms, edges=()):
            return {"sample": {"epoch": 1, "generation": 1, "engine_ms": engine_ms,
                               "weapon": "zombie_colt", "clip": 4, "stock": 20,
                               "started": at-.05, "ended": at-.01},
                    "decision": {"action": action, "entity": 4, "reaction_ms": age,
                                 "angular_error_deg": 1},
                    "dispatched": bool(edges), "decision_at": at, "input": edges}
        track = [tick(1.3, "look", 300, 100, [(1.31, "move_relative", "4,0")]),
                 tick(2, "fire", 1000, 200, [(2.01, "button_down", "1")]),
                 tick(11, "fire", 10000, 300, [(11.01, "button_down", "1")]),
                 tick(11.2, "wait", None, 400)]
        events = [{"event_type": "COMBAT_SHOT", "epoch": 1, "t": str(t), "weapon": "zombie_colt"}
                  for t in (250, 350)]
        result = summarize_combat(track, events)
        self.assertAlmostEqual(result["median_first_response_ms"], 310)
        self.assertAlmostEqual(result["median_reaction_ms"], 310)
        self.assertEqual(result["acquisition_to_fire_decision_age_ms"], [1000, 10000])
        self.assertAlmostEqual(result["median_fire_sample_age_ms"], 10)
        self.assertAlmostEqual(result["median_fire_observation_age_upper_ms"], 50)
        self.assertEqual(result["reaction_denominator"], 1)
        self.assertEqual(result["matched_shot_count"], 2)

    def test_frame_permutations_do_not_change_game_combat_or_route_cue(self):
        import time
        import subprocess
        from dataclasses import replace
        from types import SimpleNamespace
        from unittest.mock import patch
        from waw_harness import playerbot
        from waw_harness.input import XInput
        from waw_harness.playerbot_combat import (
            AimSettings, CombatPolicy, CombatSample, ZombieTarget, GuidedGameCombat,
        )
        from waw_harness.playerbot_motion import MotionEnvelope, NavigationCue, NavigationPolicy

        axes = {name: {"small_step_median": scale, "max_count_supported": 64}
                for name, scale in (("yaw", -.1), ("pitch", .1))}
        now = time.monotonic()
        sample = CombatSample(1, 1, 0, 100, now-.1, now, (0, 0, 0),
                              0, 0, "zombie_colt", 4, 20,
                              (ZombieTarget(1, (200, 0, 0)),))

        def run(pixels, observation):
            now = time.monotonic()
            observation = replace(observation, started=now-.1, ended=now)
            with patch("waw_harness.input.subprocess.run",
                       return_value=subprocess.CompletedProcess([], 0, "", "")):
                with XInput(":fake", backend="xdotool") as owner:
                    owner.motion = MotionEnvelope((-.1, .1), clock=lambda: now)
                    ctx = SimpleNamespace(input=owner, window=object(),
                                          session=SimpleNamespace(owns_prefix=True))
                    owner.is_focused = lambda _: True
                    combat = GuidedGameCombat(ctx, CombatPolicy(AimSettings(0, 0), axes),
                                              clock=lambda: now)
                    frame = playerbot.VisibleFrame(now, 1, 1, pixels, 3)
                    port, _, revoke = playerbot.ports(ctx, playerbot.AttemptAudit(),
                                                       combat=combat, frame_source=lambda: frame)
                    port.set_phase("navigation")
                    port.frame()
                    with patch("waw_harness.playerbot_combat.sample_game", return_value=observation):
                        self.assertIsNone(port.combat_tick())
                    results = ([edge[1:] for edge in owner.log], combat.track[0]["decision"],
                               NavigationPolicy().choose(NavigationCue("room", now), now=now))
                    revoke()
                    return results

        baseline = run(b"abc", sample)
        self.assertEqual(run(b"xyz", sample), baseline)
        swapped = run(b"abc", replace(sample, targets=(ZombieTarget(2, (100, 200, 0)),)))
        self.assertNotEqual(swapped[:2], baseline[:2])
        self.assertEqual(swapped[2], baseline[2])


if __name__ == "__main__":
    unittest.main()
