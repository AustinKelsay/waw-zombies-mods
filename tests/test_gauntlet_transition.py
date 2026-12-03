"""#130: co-op Stage Transitions change the map in place by default (lobby on request), and the log proves which path ran.

Runs the real _gauntlet_transition / _gauntlet_mode / _gauntlet_wipe scripts offline.
Nothing here proves what the engine does after exitLevel(); that needs a second licensed peer.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from tests.gsc_runtime import FakeDvarStore, GscStruct, UNDEFINED, _waw_to_str, tokenize
from tests.waw_sim import FakeEntity
from tests.waw_sim.domains.gauntlet import GauntletBzRuntime
from tests.waw_sim.domains.wipe import WipeGscRuntime

MOD_ROOT = Path(__file__).resolve().parent.parent / "mod"
MODE = "maps\\_gauntlet_mode"
TRANSITION = "maps\\_gauntlet_transition"
RULES = "maps\\_gauntlet_rules"
STATE = "maps\\_gauntlet_state"
WIPE = "maps\\_gauntlet_wipe"


class TransitionRuntime(GauntletBzRuntime):
    """Records engine handoff calls in order and models stock coopGame()."""

    def __init__(self, systemlink: str = "0", onlinegame: str = "0") -> None:
        dvars = FakeDvarStore()
        dvars.set("gauntlet_enabled", "1")
        dvars.set("systemlink", systemlink)
        dvars.set("onlinegame", onlinegame)
        super().__init__(MOD_ROOT, dvars)
        self.engine_calls: list[tuple[str, str]] = []
        self.level.set_field("script", "nazi_zombie_prototype")

    def _call_builtin(self, name_lower: str, args, line: int):
        if name_lower in ("changelevel", "setuinextlevel", "exitlevel"):
            arg = str(bool(args[0])) if name_lower == "exitlevel" else _waw_to_str(args[0])
            self.engine_calls.append((name_lower, arg))
            return True, UNDEFINED
        return super()._call_builtin(name_lower, args, line)

    def call(self, module_path: str, func_name: str, *args):
        if self.normalize_module_key(module_path) == "maps/_utility" and func_name.lower() == "coopgame":
            # Stock raw/maps/_utility.gsc:9025 (splitscreen does not exist on PC).
            return self.dvars.get("systemlink") == "1" or self.dvars.get("onlinegame") == "1"
        return super().call(module_path, func_name, *args)

    def events(self, kind: str) -> list[str]:
        return [e for e in self.emitted_events if e.startswith(f"GAUNTLET_EVENT|{kind}|")]

    def transition_to(self, map_name: str = "nazi_zombie_sumpf") -> None:
        state = GscStruct()
        state.set_field("cycle", 1)
        state.set_field("stage", 2)
        info = GscStruct()
        info.set_field("map_name", map_name)
        self.call(MODE, "execute_stage_transition", state, info)


def _lobby_handoff(map_name: str) -> list[tuple[str, str]]:
    return [("setuinextlevel", map_name), ("exitlevel", "False"), ("setuinextlevel", map_name)]


class TestCoopLatch(unittest.TestCase):
    def test_coop_stage_stays_coop_when_session_dvars_drop_before_the_transition(self) -> None:
        for dvar in ("systemlink", "onlinegame"):
            with self.subTest(dvar=dvar):
                gsc = TransitionRuntime(**{dvar: "1"})
                gsc.call(TRANSITION, "latch_session_mode")
                gsc.dvars.set(dvar, "0")
                gsc.transition_to()
                self.assertEqual(gsc.engine_calls, [("changelevel", "nazi_zombie_sumpf")])
                self.assertEqual(
                    gsc.events("TRANSITION_PATH"),
                    ["GAUNTLET_EVENT|TRANSITION_PATH|path=stage_clear;branch=coop_changelevel;latched=1;live=0;"
                     "systemlink=0;onlinegame=0;players=0;next_map=nazi_zombie_sumpf"],
                )

    def test_a_coop_stage_clear_changes_the_map_in_place_by_default(self) -> None:
        gsc = TransitionRuntime(systemlink="1")
        gsc.call(TRANSITION, "latch_session_mode")
        gsc.transition_to("nazi_zombie_factory")
        self.assertEqual(gsc.engine_calls, [("changelevel", "nazi_zombie_factory")])
        self.assertIn("branch=coop_changelevel;latched=1;live=1;systemlink=1", gsc.events("TRANSITION_PATH")[0])
        self.assertIn("mode=coop", gsc.events("STAGE_TRANSITION")[0])

    def test_an_unknown_method_value_still_changes_the_map_in_place(self) -> None:
        gsc = TransitionRuntime(systemlink="1")
        gsc.dvars.set("gauntlet_coop_transition", "bogus")
        gsc.transition_to()
        self.assertEqual(gsc.engine_calls, [("changelevel", "nazi_zombie_sumpf")])

    def test_the_lobby_method_queues_the_map_in_stock_order_and_never_changes_level(self) -> None:
        gsc = TransitionRuntime(systemlink="1")
        gsc.dvars.set("gauntlet_coop_transition", "LOBBY")
        gsc.call(TRANSITION, "latch_session_mode")
        gsc.transition_to("nazi_zombie_factory")
        self.assertEqual(gsc.engine_calls, _lobby_handoff("nazi_zombie_factory"))
        self.assertIn("latched=1;live=1;systemlink=1;onlinegame=0", gsc.events("TRANSITION_PATH")[0])
        self.assertIn("mode=coop", gsc.events("STAGE_TRANSITION")[0])

    def test_coop_session_without_a_latch_still_uses_the_live_decision(self) -> None:
        gsc = TransitionRuntime(onlinegame="1")
        gsc.transition_to()
        self.assertEqual(gsc.engine_calls, [("changelevel", "nazi_zombie_sumpf")])
        self.assertIn("branch=coop_changelevel;latched=0;live=1", gsc.events("TRANSITION_PATH")[0])

    def test_solo_stage_still_changes_level_directly(self) -> None:
        gsc = TransitionRuntime()
        gsc.call(TRANSITION, "latch_session_mode")
        gsc.transition_to()
        self.assertEqual(gsc.engine_calls, [("changelevel", "nazi_zombie_sumpf")])
        self.assertEqual(
            gsc.events("TRANSITION_PATH"),
            ["GAUNTLET_EVENT|TRANSITION_PATH|path=stage_clear;branch=solo_changelevel;latched=0;live=0;"
             "systemlink=0;onlinegame=0;players=0;next_map=nazi_zombie_sumpf"],
        )
        self.assertIn("mode=solo", gsc.events("STAGE_TRANSITION")[0])

    def test_stage_start_latches_and_logs_the_session_mode(self) -> None:
        for systemlink, coop in (("1", "1"), ("0", "0")):
            with self.subTest(systemlink=systemlink):
                gsc = TransitionRuntime(systemlink=systemlink)
                gsc.level.set_field("script", "nazi_zombie_factory")  # fresh Run off Nacht: redirect
                gsc.call(MODE, "on_stage_init")
                self.assertEqual(
                    gsc.events("SESSION_MODE"),
                    [f"GAUNTLET_EVENT|SESSION_MODE|coop={coop};systemlink={systemlink};onlinegame=0;"
                     "players=0;map=nazi_zombie_factory"],
                )
                self.assertIn(f"latched={coop}", gsc.events("TRANSITION_PATH")[0])
                self.assertIn("path=fresh_run_redirect", gsc.events("TRANSITION_PATH")[0])

    def test_classic_mode_latches_nothing(self) -> None:
        gsc = TransitionRuntime(systemlink="1")
        gsc.dvars.set("gauntlet_enabled", "0")
        gsc.call(MODE, "on_stage_init")
        self.assertEqual(gsc.events("SESSION_MODE"), [])
        self.assertIs(gsc.level.get_field("gauntlet_coop_latched"), UNDEFINED)


class TestClientHandoff(unittest.TestCase):
    def _player(self, gsc, num: int) -> FakeEntity:
        player = FakeEntity(f"player_{num}", ent_num=num)
        gsc.players.append(player)
        return player

    def test_coop_pushes_the_queued_stage_readout_to_every_client_without_mode_gates(self) -> None:
        gsc = TransitionRuntime(systemlink="1")
        host, guest = self._player(gsc, 0), self._player(gsc, 1)
        gsc.call(TRANSITION, "latch_session_mode")
        # Registered and empty from Stage start, so the later value is a logged change on the client.
        self.assertEqual(guest.client_dvars["gauntlet_lobby_status"], "")
        info = gsc.call(RULES, "get_stage_info", 1, 2, UNDEFINED, 5, 9)
        gsc.call(STATE, "set_lobby_handoff_dvars", info)
        gsc.call(TRANSITION, "push_client_handoff")
        expected = {
            "gauntlet_next_map": "nazi_zombie_asylum",
            "gauntlet_next_display": "Verruckt",
            "gauntlet_lobby_status": "NEXT STAGE: C1 S2/4 - Verruckt (Starting R5)",
        }
        self.assertEqual(guest.client_dvars, expected)
        self.assertEqual(host.client_dvars, {})  # the host's client shares the server's dvars

    def test_solo_pushes_no_client_dvars(self) -> None:
        gsc = TransitionRuntime()
        player = self._player(gsc, 1)
        gsc.call(TRANSITION, "latch_session_mode")
        gsc.call(TRANSITION, "push_client_handoff")
        self.assertEqual(player.client_dvars, {})

    def test_stage_clear_pushes_before_the_banner_wait(self) -> None:
        # Reliable client commands need server frames; none run after exitLevel().
        source = (MOD_ROOT / "maps" / "_gauntlet_mode.gsc").read_text(encoding="latin1")
        body = source[source.index("handle_stage_clear( completed_round )"):]
        self.assertLess(body.index("set_lobby_handoff_dvars"), body.index("push_client_handoff"))
        self.assertLess(body.index("push_client_handoff"), body.index("show_stage_clear_banner("))


class TestTeamWipeHandoff(unittest.TestCase):
    def _wipe(self, coop_latched, coop_game):
        dvars = FakeDvarStore()
        dvars.set("gauntlet_enabled", "1")
        dvars.set("gauntlet_test_summary_delay", "0.5")
        gsc = WipeGscRuntime(MOD_ROOT, dvars, coop_game=coop_game)
        state = gsc.call(STATE, "init_fresh_run", "wipe_run")
        gsc.level.set_field("script", "nazi_zombie_asylum")
        gsc.level.set_field("round_number", 4)
        gsc.level.set_field("gauntlet_state", state)
        gsc.level.set_field("gauntlet_stage_info", gsc.call(RULES, "get_stage_info", 1, 2))
        gsc.level.set_field("gauntlet_coop_latched", coop_latched)
        self.assertTrue(gsc.call(WIPE, "handle_team_wipe"))
        path = [e for e in gsc.emitted_events if e.startswith("GAUNTLET_EVENT|TRANSITION_PATH|")]
        self.assertEqual(len(path), 1)
        return gsc, path[0]

    def test_latched_coop_wipe_queues_nacht_with_cleared_lobby_dvars(self) -> None:
        gsc, path = self._wipe(True, False)
        self.assertEqual(set(gsc.next_level_calls), {"nazi_zombie_prototype"})
        self.assertEqual(gsc.exit_level_calls, [False])
        self.assertIn("path=team_wipe;branch=coop_lobby;latched=1;live=0", path)
        for key in ("gauntlet_next_map", "gauntlet_next_display", "gauntlet_lobby_status"):
            self.assertEqual(gsc.dvars.get(key), "")
        self.assertEqual(gsc.dvars.get("gauntlet_pending_transition"), "0")

    def test_solo_wipe_still_exits_without_queueing_a_map(self) -> None:
        gsc, path = self._wipe(False, False)
        self.assertEqual(gsc.next_level_calls, [])
        self.assertEqual(gsc.exit_level_calls, [False])
        self.assertIn("path=team_wipe;branch=solo_exit;latched=0;live=0", path)


class TestTransitionSourceContract(unittest.TestCase):
    def test_module_is_packaged_and_vanilla_safe(self) -> None:
        path = MOD_ROOT / "maps" / "_gauntlet_transition.gsc"
        source = path.read_text(encoding="latin1")
        self.assertGreater(len(tokenize(source, filename=str(path))), 10)
        code = "\n".join(line.split("//", 1)[0] for line in source.splitlines())
        self.assertIsNone(re.search(r"\bforeach\b|\bendon\b|ui_mapname", code))
        csv = (MOD_ROOT / "mod.csv").read_text(encoding="ascii").splitlines()
        self.assertEqual(csv.count("rawfile,maps/_gauntlet_transition.gsc"), 1)

    def test_every_gauntlet_level_exit_goes_through_the_transition_module(self) -> None:
        for path in sorted((MOD_ROOT / "maps").glob("_gauntlet_*.gsc")):
            if path.name == "_gauntlet_transition.gsc":
                continue
            code = "\n".join(line.split("//", 1)[0] for line in path.read_text(encoding="latin1").splitlines())
            with self.subTest(path=path.name):
                self.assertIsNone(re.search(r"\b(SetUINextLevel|exitLevel)\s*\(", code))
                # coopGame() only inside is_coop_session(); every caller goes through the latch.
                expected = 1 if path.name == "_gauntlet_mode.gsc" else 0
                self.assertEqual(len(re.findall(r"\bcoopGame\s*\(", code)), expected)


if __name__ == "__main__":
    unittest.main()
