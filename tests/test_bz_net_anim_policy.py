"""Native anim culling is host-controlled, not a script-writable dvar in WaW 1.7."""
from pathlib import Path
import sys
import unittest

from tests.gsc_runtime import FakeDvarStore
from tests.waw_sim import FakeEntity
from tests.waw_sim.domains.gauntlet import GauntletBzRuntime

REPO = Path(__file__).resolve().parents[1]
MOD = REPO / "mod"
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tests" / "scenarios"))
from hellhound_anim_probe import run_command_counts
HOOKS = "maps/_bz_hooks"
NATIVE = {
    "sv_useAnimCulling": "1", "sv_useAnimAcks": "1",
    "sv_netcull_animcmdsize_threshold": "2000", "sv_netcull_msgsize_threshold": "3000",
}


def runtime(*, enhanced=False, gauntlet=False, party=False, players=1, native=True):
    store = FakeDvarStore()
    for k, v in {"bz_enabled": str(int(enhanced)), "gauntlet_enabled": str(int(gauntlet)),
                 "systemlink": str(int(party)), "onlinegame": str(int(party))}.items():
        store.set(k, v)
    if native:
        for k, v in NATIVE.items():
            store.set(k, v)
    gsc = GauntletBzRuntime(MOD, store)
    gsc.level.set_field("script", "nazi_zombie_factory")
    gsc.players.extend(FakeEntity(f"p{i}", ent_num=i) for i in range(players))
    return gsc


def sample(gsc):
    gsc.call(HOOKS, "bz_net_anim_policy_sample")
    return [e for e in gsc.emitted_events if e.startswith("BZ_EVENT|NET_ANIM_POLICY|")]


class TestNetAnimPolicy(unittest.TestCase):
    def test_only_actual_multi_player_enhanced_or_gauntlet(self):
        for args in ({"party": True, "players": 2}, {"enhanced": True},
                     {"enhanced": True, "party": True}, {"enhanced": True, "players": 2},
                     {"gauntlet": True, "players": 2}):
            with self.subTest(args=args):
                r = runtime(**args)
                self.assertEqual(sample(r), [])
                self.assertEqual({k: r.dvars.get(k) for k in NATIVE}, NATIVE)
        for mode in ("enhanced", "gauntlet"):
            r = runtime(**{mode: True}, party=True, players=2)
            self.assertEqual(sample(r), ["BZ_EVENT|NET_ANIM_POLICY|policy=native_culling_on;players=2;"
                                        "systemlink=1;onlinegame=1;culling=1;acks=1;animcmd_bits=2000;"
                                        "message_bits=3000;map=nazi_zombie_factory"])
            self.assertEqual({k: r.dvars.get(k) for k in NATIVE}, NATIVE)

    def test_manual_console_toggle_and_roster_change_are_observed_not_written(self):
        r = runtime(enhanced=True, party=True, players=2)
        self.assertEqual(len(sample(r)), 1)
        self.assertEqual(len(sample(r)), 1)
        r.dvars.set("sv_useAnimCulling", "0")
        self.assertIn("policy=manual_culling_off", sample(r)[-1])
        self.assertEqual(r.dvars.get("sv_useAnimCulling"), "0")
        self.assertEqual(len(sample(r)), 2)
        r.players.pop()
        self.assertEqual(len(sample(r)), 2)
        r.players.append(FakeEntity("new", ent_num=1))
        r.dvars.set("sv_useAnimCulling", "1")
        self.assertIn("policy=native_culling_on", sample(r)[-1])
        self.assertEqual(len(sample(r)), 3)
        self.assertEqual({k: r.dvars.get(k) for k in NATIVE}, NATIVE)

    def test_missing_native_dvars_are_not_registered(self):
        r = runtime(gauntlet=True, party=True, players=2, native=False)
        self.assertIn("policy=unknown", sample(r)[0])
        for k in NATIVE:
            self.assertEqual(r.dvars.get(k), "")


class TestAnimationDumpParser(unittest.TestCase):
    def test_counts_run_commands_not_tree_frames_or_trot(self):
        log = "\n".join((
            "SetAnimRestart (tree=dog anim=zombie_dog_run root=none weight=1.0 time=0.2 rate=1.0 level time=1500)",
            "SetAnim (tree=dog anim=zombie_dog_run_lean_l root=none weight=0.0 time=0.2 rate=1.0 level time=1700)",
            "SetAnim (tree=dog anim=zombie_dog_run root=none weight=1.0 time=0.2 rate=1.0 level time=1700)",
            "SetFlaggedAnimKnob (tree=dog anim=zombie_dog_run_knob root=none weight=1.0 time=0.2 rate=1.0 level time=1900)",
            "ClearAnim (tree=dog anim=zombie_dog_run root=none weight=0.0 time=0.2 rate=1.0 level time=1900)",
            "SetFlaggedAnim (tree=dog anim=zombie_dog_trot root=none weight=1.0 time=0.2 rate=1.0 level time=1900)",
            " zombie_dog_run: (weight) 1.00 -> 1.00, (rate) 1.00, (time) 0.10 -> 0.20",
        ))
        self.assertEqual(run_command_counts(log), {"run_calls": 4, "restart_calls": 1,
                                                   "ordinary_calls": 3, "ticks": [1500, 1700, 1900]})


if __name__ == "__main__":
    unittest.main()
