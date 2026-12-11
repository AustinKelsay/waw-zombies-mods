"""Offline contracts for one reload per dry clip (#289 controller v10).

Take 3 of 289-night-p2 (controller v9) pressed reload 25 times for 6 completions. In the four dry bursts
with a recorded restore, the first press started a reload that landed 2.9 s later, and the controller re-pressed
``r`` every 0.6 s until it did: 21 dry presses for 4 reloads, 17 of them wasted ticks. v10 holds the next press
while a reload is pending (until the clip is restored or ``RELOAD_PENDING_S`` passes without a restore).

Replays use the recorded sample stream in ``fixtures/playerbot_survival/take3_round3_reload_and_melee.json``.
Expected values are literals taken from the recorded windows, never recomputed with the policy's own arithmetic.
"""

import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from waw_harness.playerbot_combat import (AimSettings, CombatPolicy, CombatSample, GUIDANCE_VERSIONS,
                                          RELOAD_PENDING_S, ZombieTarget, CONTROLLER_VERSION)

FIXTURE = ROOT / "tests" / "fixtures" / "playerbot_survival" / "take3_round3_reload_and_melee.json"
NOISELESS = AimSettings(reaction_delay_ms=250, aim_error_sd_deg=0.0, seed=0)
EYE = (0, 0, 64)
AXES = {"yaw": {"small_step_median": -0.11, "max_count_supported": 512},
        "pitch": {"small_step_median": 0.109765625, "max_count_supported": 256}}


def sample_at(t, *, clip, stock=30, distance=80, yaw=0.0, busy=False, targets=True, entity=278):
    """A sample at host time ``t``; one zombie ``distance`` units away on bearing 0 (aimed along +x when yaw is 0)."""
    zombies = (ZombieTarget(entity, (EYE[0] + distance, EYE[1], EYE[2])),) if targets else ()
    return CombatSample(seq=int(t * 1000), epoch=1, generation=1, engine_ms=int(t * 1000),
                        started=t - .01, ended=t, eye=EYE, yaw=yaw, pitch=0.0, weapon="kar98k",
                        clip=clip, stock=stock, targets=zombies, weapon_busy=busy, ack_offset=None)


def acquired(policy_steps):
    """Prepend the same zombie 0.3 s earlier so the 250 ms reaction delay has passed on the first step under test."""
    first, _ = policy_steps[0]
    earlier = replace(first, seq=first.seq - 300, engine_ms=first.engine_ms - 300,
                      started=first.started - .3, ended=first.ended - .3)
    return [(earlier, earlier.ended)] + list(policy_steps)


def run(version, steps, *, lead=True):
    """``steps`` is a list of (sample, now). Returns the decision action for each step.

    With ``lead`` the zombie is first acquired 0.3 s earlier, and that lead step's action is not returned.
    Idle steps (no zombie) take ``lead=False``: an idle reload on the lead step would consume the press under test.
    """
    policy = CombatPolicy(NOISELESS, AXES, controller_version=version)
    walk = acquired(steps) if lead else list(steps)
    actions = [policy.decide(sample, now=now, enabled=True).action for sample, now in walk]
    return actions[1:] if lead else actions


def dry_steps(t0, times, **kwargs):
    """Clip stays 0 at every time in ``times`` with the same zombie in view and aimed at it."""
    return [(sample_at(t0 + dt, clip=0, **kwargs), t0 + dt) for dt in times]


class RegistrationTests(unittest.TestCase):
    def test_controller_v13_is_registered_with_the_rifle_probe(self):
        self.assertEqual(CONTROLLER_VERSION, 13)
        self.assertIn((13, 3), GUIDANCE_VERSIONS)
        self.assertIn((12, 3), GUIDANCE_VERSIONS, "archived v12 evidence must still validate")
        self.assertIn((11, 3), GUIDANCE_VERSIONS, "archived v11 evidence must still validate")
        self.assertIn((10, 3), GUIDANCE_VERSIONS, "archived v10 evidence (take 6) must still validate")
        self.assertIn((9, 3), GUIDANCE_VERSIONS, "archived v9 evidence must still validate")

    def test_pending_window_covers_the_measured_reload_time(self):
        # Recorded press-to-restore times for the four dry bursts: 2.87, 2.98, 2.86 and 3.93 s.
        self.assertGreater(RELOAD_PENDING_S, 3.93)


class OneReloadPerDryClipTests(unittest.TestCase):
    def test_v10_does_not_re_press_while_the_first_reload_runs(self):
        steps = dry_steps(10.0, (0.0, 0.6, 1.2, 2.4), yaw=30.0)
        actions = run(10, steps)
        self.assertEqual(actions[0], "reload")
        self.assertEqual(actions[1:], ["look", "look", "look"])

    def test_v9_re_presses_every_retry_window_while_the_reload_runs(self):
        # The recorded behaviour, pinned so the archived controller still replays as it ran.
        steps = dry_steps(10.0, (0.0, 0.6, 1.2), yaw=30.0)
        self.assertEqual(run(9, steps), ["reload", "reload", "reload"])

    def test_v10_retries_once_the_pending_window_passes_without_a_restore(self):
        steps = dry_steps(10.0, (0.0, 2.9, RELOAD_PENDING_S + 0.1), yaw=30.0)
        actions = run(10, steps)
        self.assertEqual(actions[0], "reload")
        self.assertNotEqual(actions[1], "reload")
        self.assertEqual(actions[2], "reload")

    def test_a_restored_clip_clears_the_pending_reload_for_the_next_dry_onset(self):
        steps = [(sample_at(10.0, clip=0, yaw=30.0), 10.0),
                 (sample_at(12.9, clip=3, yaw=0.0), 12.9),
                 (sample_at(15.0, clip=0, yaw=0.0), 15.0)]
        self.assertEqual(run(10, steps)[-1], "reload")

    def test_v10_idle_top_up_also_waits_for_the_pending_reload(self):
        steps = dry_steps(10.0, (0.0, 2.5, RELOAD_PENDING_S + 0.1), targets=False)
        actions = run(10, steps, lead=False)
        self.assertEqual(actions, ["reload", "wait", "reload"])

    def test_v10_still_reloads_a_dry_rifle_while_the_camera_is_turning(self):
        self.assertEqual(run(10, [(sample_at(2.0, clip=0, yaw=30.0), 2.0)]), ["reload"])


class RecordedDryBurstReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads(FIXTURE.read_text())
        cls.rows = cls.fixture["rows"]

    def window(self, name):
        out = []
        for row in self.rows:
            if row["window"] != name:
                continue
            s = row["sample"]
            sample = CombatSample(seq=s["seq"], epoch=s["epoch"], generation=s["generation"],
                                  engine_ms=s["engine_ms"], started=s["started"], ended=s["ended"],
                                  eye=tuple(s["eye"]), yaw=s["yaw"], pitch=s["pitch"], weapon=s["weapon"],
                                  clip=s["clip"], stock=s["stock"],
                                  targets=tuple(ZombieTarget(t["entity"], tuple(t["position"])) for t in s["targets"]),
                                  weapon_busy=s["weapon_busy"], ack_offset=s["ack_offset"])
            out.append((sample, row["decision_at"]))
        return out

    def replay(self, version, name):
        policy = CombatPolicy(NOISELESS, self.fixture["axes"], controller_version=version)
        # The recorded window starts mid-engagement, so the policy has its acquisition from the earlier samples.
        return [(sample, policy.decide(sample, now=now, enabled=True).action) for sample, now in self.window(name)]

    def test_burst_a_v9_presses_five_times_for_one_reload(self):
        actions = [a for _, a in self.replay(9, "dry_burst_a")]
        self.assertGreaterEqual(actions.count("reload"), 4, "the recorded v9 burst pressed r five times")

    def test_burst_a_v10_presses_once_at_the_dry_onset(self):
        decided = self.replay(10, "dry_burst_a")
        first_dry = min(s.engine_ms for s, _ in decided if s.clip == 0)
        reloads = [s.engine_ms for s, a in decided if a == "reload"]
        self.assertEqual(len(reloads), 1)
        self.assertLessEqual(reloads[0] - first_dry, 500)

    def test_burst_c_v10_presses_once_and_waits_out_the_3_9_second_restore(self):
        # Recorded: the first press at 443.9 s, presses every 0.6-0.7 s after it, restore at 447.83 s (3.93 s).
        # The restore lands inside the pending window, so v10 never re-presses.
        decided = self.replay(10, "dry_burst_c")
        first_dry = min(s.engine_ms for s, _ in decided if s.clip == 0)
        reloads = [s.engine_ms for s, a in decided if a == "reload"]
        self.assertEqual(len(reloads), 1)
        self.assertLessEqual(reloads[0] - first_dry, 500)

    def test_v10_never_fires_a_dry_rifle_in_the_recorded_dry_windows(self):
        for name in ("dry_burst_a", "dry_burst_c"):
            for sample, action in self.replay(10, name):
                if sample.clip == 0:
                    self.assertNotEqual(action, "fire", (name, sample.engine_ms))


if __name__ == "__main__":
    unittest.main()
