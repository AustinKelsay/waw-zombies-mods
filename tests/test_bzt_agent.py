"""Offline contracts for the test-only _bzt_agent.gsc and the frozen _bz_selftest.gsc (TH-T3, #140)."""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_audit  # noqa: E402
from waw_harness import bridge  # noqa: E402

from tests.waw_sim import (  # noqa: E402
    BuiltinRegistry,
    FakeDvarStore,
    FakePlayer,
    GscRuntime,
    parse_source,
)
from tests.waw_sim.lints import call_name, walk  # noqa: E402

MOD_ROOT = REPO_ROOT / "mod"
AGENT = MOD_ROOT / "maps" / "_bzt_agent.gsc"
SELFTEST = MOD_ROOT / "maps" / "_bz_selftest.gsc"
FREEZE = REPO_ROOT / "tests" / "fixtures" / "bz_selftest_freeze.json"
AGENT_MODULE = "maps/_bzt_agent"

# Production entry points that real input must exercise; Arrange never shortcuts them.
FORBIDDEN_CALL_RE = re.compile(
    r"^(?:bz_on_\w+|bz_try_buy_\w+|bz_stations_open_for_player|bz_stations_on_\w+|"
    r"bz_state_on_player_downed|bz_state_try_consume_\w+|bz_perks_try_consume_\w+|"
    r"bz_\w*purchase\w*|bz_\w*revive\w*|bz_\w*downed\w*|playerlaststand|player_fake_death|"
    r"end_game|revive\w*|laststand\w*|addtestclient|float|playfx|loadfx|spawnfx|playfxontag)$",
    re.IGNORECASE,
)
# The only other-module functions the agent may call.
ALLOWED_EXTERNAL_CALLS = {"maps/_zombiemode_score::set_player_score_hud", "maps/_bz_hooks::bz_get_revive_time"}


def _agent_functions():
    return parse_source(AGENT.read_text(encoding="latin1"), str(AGENT))


def _all_calls(functions):
    for fn in functions.values():
        for node in walk(fn.body):
            name = call_name(node)
            if name is not None:
                yield fn.name, node, name


class TestAgentLint(unittest.TestCase):
    def test_agent_is_ascii_and_release_excluded(self) -> None:
        self.assertTrue(AGENT.read_bytes().isascii())
        self.assertTrue(build_audit.is_release_excluded("maps/_bzt_agent.gsc"))
        release_seam = (MOD_ROOT / "profiles" / "release" / "maps" / "_bz_test_seam.gsc").read_text(encoding="ascii")
        self.assertNotIn("_bzt_", release_seam)

    def test_agent_never_calls_production_purchase_or_down_entry_points(self) -> None:
        offenders = []
        for fn_name, node, name in _all_calls(_agent_functions()):
            short = name.rsplit("::", 1)[-1]
            if FORBIDDEN_CALL_RE.match(short) and short != "bz_get_revive_time":
                offenders.append(f"{fn_name}: {name} (line {getattr(node, 'line', '?')})")
        self.assertEqual(offenders, [])

    def test_agent_external_calls_are_allowlisted_and_it_never_notifies(self) -> None:
        code = build_audit.strip_comments(AGENT.read_text(encoding="latin1"))
        external = {
            f"{m.group(1).replace(chr(92), '/').lower()}::{m.group(2).lower()}"
            for m in re.finditer(r"\b(maps\\\w+)::(\w+)", code)
        }
        self.assertLessEqual(external, ALLOWED_EXTERNAL_CALLS)
        notifies = [name for _, _, name in _all_calls(_agent_functions()) if name.lower() == "notify"]
        self.assertEqual(notifies, [], "the agent must not fake engine/menu/trigger notifies")

    def test_agent_avoids_known_waw_traps(self) -> None:
        code = build_audit.strip_comments(AGENT.read_text(encoding="latin1"))
        bare = build_audit.strip_strings(code)
        traps = {
            "Float() does not exist in WaW 1.7": r"(?i)\bfloat\s*\(",
            "foreach is not WaW 1.7 syntax": r"(?i)\bforeach\b",
            "never write level.zombie_total (S1: hung round 2)": r"(?i)zombie_total\s*=[^=]",
            "AddTestClient is MP-only (compile error in SP)": r"(?i)\baddtestclient\b",
        }
        for label, pattern in traps.items():
            self.assertIsNone(re.search(pattern, bare), label)
        self.assertIsNone(re.search(r'(?i)"[^"\n]*_test_[^"\n]*"', code), "no test-knob dvars in the agent")

    def test_vocabulary_matches_the_bridge(self) -> None:
        code = build_audit.strip_comments(AGENT.read_text(encoding="latin1"))
        verbs = set(re.findall(r'verb == "([a-z_]+)"', code))
        kinds = set(re.findall(r'kind == "([a-z_]+)"', code))
        self.assertEqual(verbs, set(bridge.ARRANGE_VERBS) | {"probe"})
        self.assertEqual(kinds, set(bridge.PROBE_KINDS))

    def test_seam_starts_the_agent_only_in_the_test_profile(self) -> None:
        test_seam = (MOD_ROOT / "maps" / "_bz_test_seam.gsc").read_text(encoding="ascii")
        self.assertIn("maps\\_bzt_agent::bzt_agent_start_enabled();", test_seam)
        csv = build_audit.parse_mod_csv((MOD_ROOT / "mod.csv").read_text(encoding="latin1"))
        self.assertIn(("rawfile", "maps/_bzt_agent.gsc"), csv)
        released = build_audit.parse_mod_csv(build_audit.filter_release_mod_csv((MOD_ROOT / "mod.csv").read_text(encoding="latin1")))
        self.assertNotIn(("rawfile", "maps/_bzt_agent.gsc"), released)


def _engine_doubles():
    calls: list[tuple[str, tuple]] = []

    def methods(rt, receiver, method, args, line):
        if method in ("setplayerangles", "enableinvulnerability", "disableinvulnerability", "giveweapon",
                      "switchtoweapon", "forceteleport", "dodamage"):
            calls.append((method, tuple(args)))
            if method == "setplayerangles":
                receiver.set_field("angles", args[0])
            return True, None
        if method.endswith("set_player_score_hud"):
            calls.append(("set_player_score_hud", ()))
            return True, None
        if method == "getcurrentweapon":
            return True, receiver.current_weapon
        if method == "getweaponslist":
            from tests.waw_sim import GscArray

            return True, GscArray(sorted(receiver.weapons))
        if method == "hasperk":
            return True, receiver.has_perk(str(args[0]))
        return False, None

    return calls, BuiltinRegistry(methods=methods)


class TestAgentRuntime(unittest.TestCase):
    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.calls, registry = _engine_doubles()
        self.rt = GscRuntime(MOD_ROOT, self.dvars, legacy_noop_async=True, registries=(registry,))
        self.player = FakePlayer("WaveTest")
        self.rt.players.append(self.player)

    def _start(self, **dvars: str) -> None:
        self.dvars.set("bzt_agent", "1")
        for key, value in dvars.items():
            self.dvars.set(key, value)
        self.rt.call(AGENT_MODULE, "bzt_agent_start_enabled")

    def _send(self, seq: int, nonce: str, cmd: str) -> bool:
        self.dvars.set("bzt_cmd", cmd)
        self.dvars.set("bzt_seq", str(seq))
        self.dvars.set("bzt_nonce", nonce)
        return bool(self.rt.call(AGENT_MODULE, "bzt_agent_poll_once"))

    def _event(self) -> str:
        return self.dvars.get("bzt_event")

    def test_start_is_gated_and_threads_the_poller_once(self) -> None:
        self.rt.call(AGENT_MODULE, "bzt_agent_start_enabled")
        self.assertEqual(self.rt.thread_intents, [])
        self._start()
        self.rt.call(AGENT_MODULE, "bzt_agent_start_enabled")
        pollers = [t for t in self.rt.thread_intents if t[1].endswith("bzt_agent_poll_loop")]
        self.assertEqual(len(pollers), 1)

    def test_ack_then_ignore_unchanged_nonce_then_dup_on_stale_seq(self) -> None:
        self._start(bzt_nonce="boot", bzt_seq="0")
        self.assertTrue(self._send(1, "r1n1", "ping"))
        self.assertTrue(self._event().startswith("BZT|ACK|seq=1;cmd=ping;nonce=r1n1;t="))
        self.assertIn(";ok=1;pong=1", self._event())
        # Same file exec'd again (F11 retry): nonce unchanged -> nothing happens.
        self.assertFalse(self._send(1, "r1n1", "ping"))
        self.assertTrue(self._event().startswith("BZT|ACK|seq=1;"))
        # Fresh nonce, stale seq -> DUP, no ACK.
        self.assertFalse(self._send(1, "r1d1", "points 99999"))
        self.assertEqual(self._event(), "BZT|DUP|seq=1;last=1;nonce=r1d1")
        self.assertEqual(self.player.get_field("score"), 500)

    def test_leftover_command_from_the_previous_map_is_not_replayed(self) -> None:
        self._start(bzt_nonce="r1n7", bzt_seq="7", bzt_cmd="points 1")
        self.assertFalse(self.rt.call(AGENT_MODULE, "bzt_agent_poll_once"))
        self.assertFalse(self._send(7, "r2n7", "points 2"))  # seq not above the carried-over 7
        self.assertTrue(self._send(8, "r2n8", "points 2"))
        self.assertEqual(self.player.get_field("score"), 2)

    def test_arrange_points_teleport_health_invuln(self) -> None:
        self._start()
        self._send(1, "a1", "points 60000")
        self.assertEqual(self.player.get_field("score"), 60000)
        self.assertIn(("set_player_score_hud", ()), self.calls)
        self.assertIn(";score=60000", self._event())
        self._send(2, "a2", "teleport -245 -140 1 180 5")
        origin = self.player.get_field("origin")
        self.assertEqual([origin[0], origin[1], origin[2]], [-245, -140, 1])
        angles = self.player.get_field("angles")
        self.assertEqual([angles[0], angles[1], angles[2]], [5, 180, 0])
        self.assertIn("origin=-245,-140,1;yaw=180;pitch=5", self._event())
        self._send(3, "a3", "health 250")
        self.assertEqual((self.player.get_field("health"), self.player.get_field("maxhealth")), (250, 250))
        self._send(4, "a4", "invuln 1")
        self.assertIn(("enableinvulnerability", ()), self.calls)
        self.assertIn("invuln=1", self._event())

    def test_indexed_arrange_targets_guest_without_changing_the_host(self) -> None:
        guest = FakePlayer("LANGuest")
        self.rt.players.append(guest)
        self.player.set_field("score", 100)
        self._start()
        self._send(1, "guest1", bridge.validate_command("p1 points 60000"))
        self.assertIn(";ok=1;score=60000", self._event())
        self.assertEqual(guest.get_field("score"), 60000)
        self.assertEqual(self.player.get_field("score"), 100)

    def test_bad_input_is_rejected_with_ok_0(self) -> None:
        self._start()
        self._send(1, "b1", "fly 1 2 3")
        self.assertIn(";ok=0;err=unknown_verb", self._event())
        self._send(2, "b2", "teleport 1 2")
        self.assertIn(";ok=0;err=usage_teleport_x_y_z_yaw_pitch", self._event())
        self._send(3, "b3", "give_weapon ray_gun_hacked")
        self.assertIn(";ok=0;err=weapon_not_precached", self._event())
        self._send(4, "b4", "damage_from_zombie 50")
        self.assertIn(";ok=0;err=no_zombie", self._event())

    def test_probe_hud_and_perks_are_read_only(self) -> None:
        self._start()
        self.player.set_field("score", 1234)
        self.player.set_field("bz_station_open", True)
        self.player.set_field("bz_active_station_id", "perks")
        self.player.set_field("bz_active_station_menu", "bz_station_perks")
        self.rt.level.set_field("round_number", 3)
        before = dict(self.player._fields) if hasattr(self.player, "_fields") else None
        emitted = []
        original_set = self.dvars.set

        def spy(name, value):
            if name.lower() == "bzt_event":
                emitted.append(str(value))
            original_set(name, value)

        self.dvars.set = spy
        self._send(1, "p1", "probe hud")
        probe = [e for e in emitted if e.startswith("BZT|PROBE|")]
        self.assertEqual(len(probe), 1)
        self.assertEqual(
            probe[0],
            "BZT|PROBE|seq=1;kind=hud;score=1234;round=3;prompt=none;prompt_hud=0;"
            "station_open=1;station=perks;menu=bz_station_perks",
        )
        self.assertTrue(emitted[-1].startswith("BZT|ACK|seq=1;cmd=probe;"))
        if before is not None:
            self.assertEqual(dict(self.player._fields), before)
        from tests.waw_sim import GscArray

        perks = GscArray()
        perks.set_item("juggernog", True)
        perks.set_item("speed_cola", False)
        self.player.set_field("bz_perks", perks)
        self.player.give_perk("specialty_armorvest")
        emitted.clear()
        self._send(2, "p2", "probe perks")
        probe = [e for e in emitted if e.startswith("BZT|PROBE|")][0]
        self.assertIn(";t1=juggernog;t2=-;apex=-;stock=specialty_armorvest;", probe)


class TestSelftestFrozen(unittest.TestCase):
    """New live checks go to tests/scenarios/ (waw_harness), not into the in-engine self-test."""

    def test_selftest_gains_no_functions_or_checks(self) -> None:
        baseline = json.loads(FREEZE.read_text(encoding="utf-8"))
        src = SELFTEST.read_text(encoding="latin1")
        code = build_audit.strip_comments(src)
        functions = set(parse_source(src).keys())
        new_functions = sorted(functions - set(baseline["functions"]))
        self.assertEqual(new_functions, [], "add new live coverage as a tests/scenarios/ scenario")
        calls = len(re.findall(r"\bbz_selftest_check\s*\(", code))
        self.assertLessEqual(calls, baseline["max_check_calls"])
        labels = set(re.findall(r'bz_selftest_check\s*\([^;]*?"([a-z0-9_]+)"\s*\)', code, re.S))
        self.assertEqual(sorted(labels - set(baseline["check_labels"])), [])


if __name__ == "__main__":
    unittest.main()
