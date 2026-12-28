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
ALLOWED_EXTERNAL_CALLS = {
    "maps/_zombiemode_score::set_player_score_hud",
    "maps/_bz_hooks::bz_get_revive_time",
    "maps/_bz_stations::bz_stations_fit_parts",  # Assemble static art captures with their fittings.
    "maps/_bzt_menu_lab::bzt_menu_lab_open",
    "maps/_bzt_menu_lab::bzt_menu_lab_dvars",
    # #127 Medic cadence check: grant a Class with no Station (set_class), and drain the held reserve (drain_reserve).
    "maps/_bz_classes::bz_class_apply",
    "maps/_bz_rules::bz_is_valid_class",
    "maps/_bz_rules::bz_normalize_id",
}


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
        kinds = set(re.findall(r'(?<![a-z_])kind == "([a-z_]+)"', code))
        trace_kinds = set(re.findall(r'trace_kind == "([a-z_]+)"', code))
        self.assertEqual(verbs, set(bridge.ARRANGE_VERBS) | {"probe"})
        self.assertEqual(kinds, set(bridge.PROBE_KINDS) | {bridge.COMBAT_COMMAND.split()[1]})
        self.assertEqual(trace_kinds, set(bridge.TRACE_KINDS))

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
                      "switchtoweapon", "forceteleport", "dodamage", "show", "clearenemy", "setgoalpos", "setmodel", "moveto"):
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

    def functions(rt, name, args, line):
        if name == "playsoundatposition":
            calls.append((name, tuple(args)))
            return True, None
        if name == "getaispeciesarray":
            from tests.waw_sim import GscArray

            live = getattr(rt, "test_dogs", [])
            return True, GscArray(live)
        if name == "spawn" and args and args[0] == "script_model":
            from tests.waw_sim import FakeEntity

            model = FakeEntity("script_model", ent_num=90)
            model.set_field("origin", args[1])
            return True, model
        return False, None

    return calls, BuiltinRegistry(functions=functions, methods=methods)


class TestAgentRuntime(unittest.TestCase):
    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.calls, registry = _engine_doubles()
        self.tags = {}

        def tag_methods(rt, receiver, method, args, line):
            return (True, self.tags[method]) if method in self.tags and args == ["j_spine4"] else (False, None)

        self.rt = GscRuntime(MOD_ROOT, self.dvars, legacy_noop_async=True, registries=(registry, BuiltinRegistry(methods=tag_methods)))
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

    def test_native_notification_centi_unit_vector_preserves_signed_fraction(self) -> None:
        from tests.waw_sim import GscArray
        self.assertEqual(self.rt.call(AGENT_MODULE, "bzt_agent_combat_vec_cu", GscArray([1.25, -2.5, 0.125])),
                         "125,-250,12")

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
        # #356: the max-health watchdog skips a pinned pool.
        self.assertEqual(self.player.get_field("bzt_health_pinned"), 250)
        self._send(4, "a4", "invuln 1")
        self.assertIn(("enableinvulnerability", ()), self.calls)
        self.assertIn("invuln=1", self._event())

    def test_refill_ammo_fills_the_held_weapon(self) -> None:
        # #282: a held trigger keeps the Acid Sprayer stream (and its puddles) going for a whole round.
        self._start()
        self.player.current_weapon = "none"
        self._send(1, "f1", bridge.validate_command("refill_ammo"))
        self.assertIn(";ok=0;err=no_weapon", self._event())
        self.player.current_weapon = "bz_acid_sprayer"
        self._send(2, "f2", "refill_ammo")
        self.assertIn(";ok=1;weapon=bz_acid_sprayer;clip=30", self._event())
        self.assertEqual(self.player.weapon_clips["bz_acid_sprayer"], 30)

    def test_zombie_health_sets_every_live_zombie(self) -> None:
        self._start()
        zombies = [FakePlayer(f"Z{i}") for i in range(3)]
        for z, health in zip(zombies, (150, 20, 0)):
            z.set_field("health", health)
        self.rt.test_dogs = zombies  # every GetAiSpeciesArray() double answers with these
        self._send(1, "h1", bridge.validate_command("zombie_health 5000000"))
        self.assertIn(";ok=1;zombies=2", self._event())
        self.assertEqual([z.get_field("health") for z in zombies], [5000000, 5000000, 0])
        self.assertEqual(zombies[1].get_field("maxhealth"), 5000000)
        self._send(2, "h2", "zombie_health")
        self.assertIn(";ok=0;err=usage_zombie_health_n", self._event())
        self._send(3, "h3", "zombie_health 0")
        self.assertIn(";ok=0;err=health_below_1", self._event())

    def test_pack_leader_verbs_arrange_the_round_and_leave_the_variant_alone(self) -> None:
        from tests.waw_sim import GscArray

        self._start()
        self.rt.level.set_field("next_dog_round", 6)
        self.rt.level.set_field("zombie_vars", GscArray())
        self._send(1, "d1", bridge.validate_command("dog_round 10"))
        self.assertEqual(self.rt.level.get_field("zombie_vars").get_item("dog_fire_trail_percent"), -1)
        self.assertIn(";ok=1;round=9;next_dog_round=10", self._event())
        self.assertEqual((self.rt.level.get_field("round_number"), self.rt.level.get_field("next_dog_round")), (9, 10))
        self._send(2, "d2", "dog_round 1")
        self.assertIn(";ok=0;err=round_below_2", self._event())

        dog, boss = FakePlayer("Dog"), FakePlayer("Boss")
        boss.set_field("bz_variant_id", "pack_leader")
        boss.set_field("animname", "boss_zombie")
        boss.set_field("health", 8360)
        boss.set_field("maxhealth", 8360)
        boss.set_field("angles", GscArray([0, 0, 0]))
        boss.set_field("origin", GscArray([0, 0, 0]))
        self.rt.test_dogs = [dog, boss]
        self._send(3, "d3", "zombie_health 1")
        self.assertIn(";ok=1;zombies=1", self._event())
        self.assertEqual((dog.get_field("health"), boss.get_field("health")), (1, 8360))

        self._send(4, "d4", bridge.validate_command("move_variant 10 20 30 1"))
        self.assertIn(";ok=1;origin=", self._event())
        self.assertTrue(self._event().endswith(";health=1"))
        self.assertEqual(boss.get_field("maxhealth"), 1)
        teleport = [args for name, args in self.calls if name == "forceteleport"][-1]
        self.assertEqual(list(teleport[0]), [10, 20, 30])
        # #269: health 0 keeps it, and a yaw turns it to face the capture.
        self._send(5, "d45", bridge.validate_command("move_variant 11 21 31 0 180"))
        self.assertTrue(self._event().endswith(";health=1"))
        teleport = [args for name, args in self.calls if name == "forceteleport"][-1]
        self.assertEqual((list(teleport[0]), list(teleport[1])), ([11, 21, 31], [0, 180, 0]))

        powerups = GscArray(["nuke", "insta_kill", "full_ammo"])
        self.rt.level.set_field("zombie_powerup_array", powerups)
        self.rt.level.set_field("zombie_vars", GscArray())
        self.rt.level.set_field("bz_powerup_drop_fn", self.rt.register_py_callback("drop", lambda *_: None))
        self._send(6, "d5", bridge.validate_command("drop_powerup insta_kill 1 2 3"))
        self.assertIn(";ok=1;name=insta_kill;origin=1,2,3", self._event())
        self.assertEqual(self.rt.level.get_field("zombie_powerup_index"), 1)
        self.assertEqual(self.rt.level.get_field("zombie_vars").get_item("zombie_drop_item"), 1)
        self._send(7, "d6", "drop_powerup bonus 1 2 3")
        self.assertIn(";ok=0;err=unknown_powerup", self._event())
        # #269: the round's drop count at the stock cap.
        self._send(8, "d7", bridge.validate_command("fill_powerup_cap"))
        self.assertIn(";ok=0;err=no_cap", self._event())
        self.rt.level.get_field("zombie_vars").set_item("zombie_powerup_drop_max_per_round", 4)
        self._send(9, "d8", "fill_powerup_cap")
        self.assertIn(";ok=1;round_drops=4", self._event())
        self.assertEqual(self.rt.level.get_field("powerup_drop_count"), 4)
        # #270: spawn_zombie_at never re-uses the Pack Leader as its "existing" zombie.
        self.rt.test_dogs = [boss]
        teleports = len([name for name, _ in self.calls if name == "forceteleport"])
        self._send(10, "d9", bridge.validate_command("spawn_zombie_at 5 6 7 firing_target 5000"))
        self.assertIn(";ok=0;err=no_zombie", self._event())
        self.assertEqual(len([name for name, _ in self.calls if name == "forceteleport"]), teleports)
        self.assertEqual(boss.get_field("health"), 1)

    def test_probe_player_reports_the_assassin_slip_through(self) -> None:
        # #270: Ghost Slip-Through state, sampled while a scenario runs the host into a body.
        from tests.waw_sim import GscArray

        def view(rt, receiver, method, args, line):
            if method in ("geteye", "getplayerangles"):
                return True, GscArray([0, 90, 0] if method == "getplayerangles" else [1, 2, 63])
            return False, None

        rt = GscRuntime(MOD_ROOT, self.dvars, legacy_noop_async=True, registries=(BuiltinRegistry(methods=view),))
        for key, value in (("origin", GscArray([1, 2, 3])), ("angles", GscArray([0, 90, 0]))):
            self.player.set_field(key, value)
        self.assertTrue(rt.call(AGENT_MODULE, "bzt_agent_probe_player", self.player).endswith(";ghost=0"))
        self.player.set_field("bz_assassin_ghosting", True)
        self.assertTrue(rt.call(AGENT_MODULE, "bzt_agent_probe_player", self.player).endswith(";ghost=1"))

    def test_force_elite_and_move_variant_by_id(self) -> None:
        from tests.waw_sim import UNDEFINED, GscArray

        self._start()
        self._send(1, "e1", bridge.validate_command("force_elite brute"))
        self.assertIn(";ok=0;err=no_elites", self._event())
        brute = FakePlayer("Brute")
        for key, value in (("bz_variant_id", "elite_brute"), ("health", 5052), ("maxhealth", 5052),
                           ("angles", GscArray([0, 0, 0])), ("origin", GscArray([4, 5, 6]))):
            brute.set_field(key, value)
        kinds = []

        def force(_self, kind):
            kinds.append(kind)
            return brute if kind == "brute" else UNDEFINED

        self.rt.level.set_field("bz_variants_force_elite_fn", self.rt.register_py_callback("force", force))
        self._send(2, "e2", bridge.validate_command("force_elite brute"))
        self.assertIn(";ok=1;id=elite_brute;health=5052;origin=4,5,6", self._event())
        self._send(3, "e3", "force_elite charger")
        self.assertIn(";ok=0;err=no_fresh_zombie;kind=charger", self._event())
        self.assertEqual(kinds, ["brute", "charger"])

        boss = FakePlayer("Boss")
        for key, value in (("bz_variant_id", "pack_leader"), ("health", 8360), ("maxhealth", 8360),
                           ("angles", GscArray([0, 0, 0])), ("origin", GscArray([0, 0, 0]))):
            boss.set_field(key, value)
        self.rt.test_dogs = [boss, brute]
        # A leading variant id picks that variant; without one the first live variant moves.
        self._send(4, "e4", bridge.validate_command("move_variant elite_brute 10 20 30 1"))
        self.assertIn(";ok=1;origin=", self._event())
        self.assertEqual((brute.get_field("health"), boss.get_field("health")), (1, 8360))
        self._send(5, "e5", bridge.validate_command("move_variant 10 20 30 7"))
        self.assertEqual((brute.get_field("health"), boss.get_field("health")), (1, 7))
        self._send(6, "e6", bridge.validate_command("move_variant elite_charger 10 20 30"))
        self.assertIn(";ok=0;err=no_variant", self._event())
        # A trailing hold keeps stock round_spawn_failsafe() off a pinned Elite; a later move without it clears it.
        self._send(7, "e7", bridge.validate_command("move_variant elite_brute 12 22 32 0 90 hold"))
        self.assertIn(";ok=1;origin=", self._event())
        self.assertTrue(brute.get_field("bzt_hold"))
        self.assertIsNot(brute.get_field("lastchunk_destroy_time"), UNDEFINED)
        teleport = [args for name, args in self.calls if name == "forceteleport"][-1]
        self.assertEqual((list(teleport[0]), list(teleport[1])), ([12, 22, 32], [0, 90, 0]))
        self._send(8, "e8", bridge.validate_command("move_variant elite_brute 12 22 32"))
        self.assertFalse(brute.get_field("bzt_hold"))
        # fill_powerup_cap n sets the round's drop count (0 gives the round its drops back).
        zv = GscArray()
        zv.set_item("zombie_powerup_drop_max_per_round", 4)
        self.rt.level.set_field("zombie_vars", zv)
        self._send(9, "e9", bridge.validate_command("fill_powerup_cap"))
        self.assertIn(";ok=1;round_drops=4", self._event())
        self._send(10, "e10", bridge.validate_command("fill_powerup_cap 1"))
        self.assertIn(";ok=1;round_drops=1", self._event())

    def test_pin_elite_and_unfreeze_keeps_a_variants_base_rate(self) -> None:
        from tests.waw_sim import UNDEFINED, GscArray

        self._start()
        # #362: pin_elite <kind> makes every scheduled Elite that kind; any restores the random draw.
        self._send(1, "p1", bridge.validate_command("pin_elite brute"))
        self.assertIn(";ok=1;pin=elite_brute", self._event())
        self.assertEqual(self.rt.level.get_field("bz_variants_elite_pin"), "elite_brute")
        self._send(2, "p2", bridge.validate_command("pin_elite any"))
        self.assertIn(";ok=1;pin=any", self._event())
        self.assertIs(self.rt.level.get_field("bz_variants_elite_pin"), UNDEFINED)
        self._send(3, "p3", "pin_elite")
        self.assertIn(";ok=0;err=usage_pin_elite_kind", self._event())
        # A Charger promoted while pinned: freeze_ai 0 gives it its own 1.25 base, a plain zombie its saved rate.
        charger, plain = FakePlayer("Charger"), FakePlayer("Plain")
        for z in (charger, plain):
            z.set_field("origin", GscArray([0, 0, 0]))
            z.set_field("moveplaybackrate", 1.0)
        self.rt.test_dogs = [charger, plain]
        self._send(4, "p4", bridge.validate_command("freeze_ai 1"))
        self._event()
        self.assertEqual((charger.get_field("moveplaybackrate"), plain.get_field("moveplaybackrate")), (0.01, 0.01))
        charger.set_field("bz_variant_id", "elite_charger")
        charger.set_field("bz_base_moveplaybackrate", 1.25)
        self._send(5, "p5", bridge.validate_command("freeze_ai 0"))
        self._event()
        self.assertEqual((charger.get_field("moveplaybackrate"), plain.get_field("moveplaybackrate")), (1.25, 1.0))

    def test_probe_variant_reports_the_pack_leader_and_round_state(self) -> None:
        from tests.waw_sim import GscArray

        self._start()
        boss = FakePlayer("Boss")
        for key, value in (("bz_variant_id", "pack_leader"), ("animname", "boss_zombie"), ("health", 8000),
                           ("maxhealth", 8360), ("zombie_move_speed", "run"), ("bz_variant_run_n", 3),
                           ("has_legs", True), ("ignoreall", False), ("origin", GscArray([1, 2, 3])),
                           ("moveplaybackrate", 0.5), ("bz_is_frozen", True), ("bz_cryo_frozen_until", 1500)):
            boss.set_field(key, value)
        self.rt.test_dogs = [boss]
        self.rt.level.set_field("round_number", 10)
        self.rt.level.set_field("zombie_total", 1)
        self.dvars.set("ai_meleeRange", "100")
        emitted = []
        original = self.dvars.set

        def spy(name, value):
            if name.lower() == "bzt_event":
                emitted.append(str(value))
            original(name, value)

        self.dvars.set = spy
        try:
            self._send(1, "v1", bridge.validate_command("probe variant"))
        finally:
            self.dvars.set = original
        probe = next(line for line in emitted if line.startswith("BZT|PROBE|"))
        self.assertIn("kind=variant;count=1;round=10;zombie_total=1;dog_round=0;dogs=1;dogs_ready=1;", probe)
        # #360: every live variant, the Elite HUD lines, the live stock zombies and the round's drop count.
        self.assertIn(";melee_range=100;drops=-;t=1000;hud=0;bar_w=-1;variants=pack_leader/8000/1,2,3;elite_hud=-;elite_line=-;zombies=0;"
                      "round_drops=-1;id=pack_leader;animname=boss_zombie;health=8000;maxhealth=8360;"
                      "move=run;run=run3;legs=1;hunting=1;stall_ms=-1;tick_ms=-1;origin=1,2,3;rate=0.5;base_rate=-;cryo=1", probe)

        # #269: the Pack Leader's HUD and its health bar's fill width.
        from tests.waw_sim import GscStruct
        hud = GscStruct()
        hud.set_field("w", 60)
        self.rt.level.set_field("bz_variants_hud", hud)
        emitted.clear()
        self.dvars.set = spy
        try:
            self._send(2, "v2", bridge.validate_command("probe variant"))
        finally:
            self.dvars.set = original
        probe = next(line for line in emitted if line.startswith("BZT|PROBE|"))
        self.assertIn(";t=1000;hud=1;bar_w=60;variants=pack_leader/8000/1,2,3;elite_hud=-;", probe)

    def test_chaser_requires_factory_and_never_reuses_a_live_actor(self) -> None:
        self._start()
        self.rt.level.set_field("script", "nazi_zombie_prototype")
        cmd = bridge.validate_command("spawn_zombie_at -40 -250 1 chaser 180")
        self._send(1, "other", cmd)
        self.assertIn(";ok=0;err=chaser_requires_factory", self._event())
        self.rt.level.set_field("script", "nazi_zombie_factory")
        self.rt.test_dogs = [FakePlayer("existing")]
        self._send(2, "factory", cmd)
        self.assertIn(";ok=0;err=no_zombie", self._event())

    def test_named_melee_target_can_be_reset_and_probed_independent_of_ai_order(self) -> None:
        from tests.waw_sim import FakeEntity, GscArray

        self._start()
        target = FakeEntity("target", ent_num=44, is_player=False)
        target.set_field("health", 150)
        target.set_field("origin", GscArray([-40, -250, 1]))
        target.set_field("bz_knockback_seq", 3)
        slots = GscArray()
        slots.set_item("target2", target)
        self.rt.level.set_field("bzt_arranged_zombies", slots)
        self._send(1, "target", bridge.validate_command("spawn_zombie_at -40 -250 1 target2 10000"))
        self.assertIn(";ok=1;src=existing", self._event())
        self.assertEqual(target.get_field("health"), 10000)
        self.assertEqual(target.get_field("maxhealth"), 10000)
        self.assertIn(";target2=-40,-250,1/10000/3", self.rt.call(AGENT_MODULE, "bzt_agent_probe_ai"))
        target.set_field("health", 0)
        self.assertIn(";target2=-;", self.rt.call(AGENT_MODULE, "bzt_agent_probe_ai"))

    def test_station_capture_assembles_and_removes_only_its_own_fittings(self) -> None:
        from tests.waw_sim import GscArray, GscStruct

        self._start()
        station = GscStruct()
        station.set_field("id", "perks")
        station.set_field("model_name", "bz_station_perks_kiosk")
        self.rt.level.set_field("bz_station_list", GscArray([station]))
        self._send(1, "s1", "show_model bz_station_perks_kiosk 10 20 1 90")
        self.assertIn(";count=10", self._event())
        self.assertEqual([args[0] for name, args in self.calls if name == "setmodel"],
                         ["bz_station_perks_kiosk", "bz_station_needle", "bz_station_doser", "bz_station_perks_pilot",
                          "bz_station_motes", "bz_station_motes", "bz_station_sleeves",
                          "bz_station_tap", "bz_station_stream", "bz_station_sill"])
        copies = self.rt.level.get_field("bzt_shown_models").to_list()
        self.assertAlmostEqual(copies[1].get_field("origin")[1], 27.77)
        self._send(2, "s2", "show_model clear")
        self.assertIn(";removed=10", self._event())
        self.assertTrue(all(obj.deleted for obj in copies))
        self.assertIs(self.rt.level.get_field("bz_station_list")[0], station)

    def test_show_model_places_only_mod_models_and_clears_them(self) -> None:
        self._start()
        self._send(1, "m1", bridge.validate_command("show_model world_bz_war_club_pap 10 20 1 90"))
        self.assertIn(";ok=1;model=world_bz_war_club_pap;count=1", self._event())
        self._send(2, "m2", "show_model bz_companion_rig 0 0 40 180 0 90")
        self.assertIn(";count=2", self._event())
        self.assertIn(("setmodel", ("bz_companion_rig",)), self.calls)
        angles = self.rt.level.get_field("bzt_shown_models")[1].get_field("angles")
        self.assertEqual([angles[0], angles[1], angles[2]], [0, 180, 90])
        self._send(3, "m3", "show_model char_usa_marine_player_body1_1 0 0 0 0")
        self.assertIn(";ok=0;err=model_not_mod", self._event())
        self._send(4, "m4", "show_model world_bz_war_club 0 0")
        self.assertIn(";ok=0;err=usage_show_model_name_x_y_z_yaw", self._event())
        self._send(5, "m5", "show_model clear")
        self.assertIn(";ok=1;removed=2", self._event())
        self.assertEqual(self.rt.level.get_field("bzt_shown_models").size, 0)

    def test_play_sound_plays_only_wunderwaffe_aliases(self) -> None:
        # #281: a solo scenario streams the npc fire aliases a co-op guest's shots would.
        self._start()
        self._send(1, "s1", bridge.validate_command("play_sound wpn_tesla_fire_npc_last"))
        self.assertIn(";ok=1;alias=wpn_tesla_fire_npc_last", self._event())
        played = [args for name, args in self.calls if name == "playsoundatposition"]
        self.assertEqual([args[0] for args in played], ["wpn_tesla_fire_npc_last"])
        self._send(2, "s2", "play_sound tesla_clip_in")
        self.assertIn(";ok=1;alias=tesla_clip_in", self._event())
        self._send(3, "s3", "play_sound zmb_vox_announcer")
        self.assertIn(";ok=0;err=sound_not_wunderwaffe", self._event())
        self._send(4, "s4", "play_sound")
        self.assertIn(";ok=0;err=usage_play_sound_alias", self._event())
        self.assertEqual(len([1 for name, _ in self.calls if name == "playsoundatposition"]), 2)

    def test_stage_companion_repositions_only_selected_hire(self) -> None:
        from tests.waw_sim import FakeEntity, GscArray

        self._start()
        first, second = FakeEntity("C1"), FakeEntity("C2")
        for index, comp in enumerate((first, second), 1):
            comp.set_field("origin", GscArray([1, 2, 3]))
            comp.set_field("bz_down", False)
            comp.set_field("bz_companion_id", index)
            comp.set_field("bz_health", 400)
        self.rt.level.set_field("bz_companions", GscArray([first, second]))
        self._send(1, "s1", bridge.validate_command("stage_companion 1 -10 20 1"))
        self.assertIn(";ok=1;id=2;origin=-10,20,1", self._event())
        self.assertTrue(second.get_field("bzt_staged"))
        self.assertEqual(second.get_field("bz_health"), 400)
        self.assertEqual([first.get_field("origin")[i] for i in range(3)], [1, 2, 3])
        self._send(2, "s2", "stage_companion 2 1 2 3")
        self.assertIn(";ok=0;err=no_companion", self._event())
        second.set_field("bz_down", True)
        self._send(3, "s3", "stage_companion 1 1 2 3")
        self.assertIn(";ok=0;err=no_standing_companion", self._event())

    def test_face_companions_turns_every_companion(self) -> None:
        from tests.waw_sim import FakeEntity, GscArray

        self._start()
        comps = [FakeEntity(f"C{i}") for i in range(2)]
        for c in comps:
            c.set_field("angles", GscArray([0, 0, 0]))
        self.rt.level.set_field("bz_companions", GscArray(comps))
        self._send(1, "f1", bridge.validate_command("face_companions 270"))
        self.assertIn(";ok=1;yaw=270;companions=2", self._event())
        self.assertEqual([c.get_field("angles")[1] for c in comps], [270, 270])
        self._send(2, "f2", "face_companions")
        self.assertIn(";ok=0;err=usage_face_companions_yaw", self._event())

    def test_companion_probe_and_spine_trace_are_read_only(self) -> None:
        from tests.waw_sim import FakeEntity, GscArray

        self._start()
        self._send(1, "c1", bridge.validate_command("probe companions"))
        self.assertIn(";ok=1;kind=companions", self._event())
        self.assertEqual(self.rt.call(AGENT_MODULE, "bzt_agent_probe_companions"), "count=0")
        comp = FakeEntity("comp", ent_num=70)
        for name, value in {"origin": GscArray([10, 20, 30]), "angles": GscArray([0, 90, 0]), "model": "char_ger_ansel_body_zomb",
                            "bz_companion_id": 3, "bz_down": True, "bz_health": 0}.items():
            comp.set_field(name, value)
        self.rt.level.set_field("bz_companions", GscArray([comp]))
        self.assertEqual(
            self.rt.call(AGENT_MODULE, "bzt_agent_probe_companions"),
            "count=1;c0=3/10,20,30/90/char_ger_ansel_body_zomb/1/0",
        )
        self._send(2, "c2", bridge.validate_command("trace spine 1"))
        self.assertIn(";ok=1;trace=spine;ticks=1", self._event())
        # On its own thread: a body without the tag must not end the poll loop.
        self.assertTrue(any(t[1].endswith("bzt_agent_trace_spine") for t in self.rt.thread_intents))
        self.tags.update({"gettagorigin": GscArray([8, 20, 82]), "gettagangles": GscArray([-80, 270, 5])})
        self.rt.call(AGENT_MODULE, "bzt_agent_trace_spine", 2)
        self.assertEqual(self._event(), "BZT|TRACE|seq=2;kind=spine;s0=char_ger_ansel_body_zomb/90/-2,0,52/-80,270,5")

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
        # #356: Nacht leaves the starting pistol out of level.zombie_weapons; it is always loaded.
        self._send(5, "b5", "give_weapon zombie_colt")
        self.assertIn(";ok=1;weapon=zombie_colt", self._event())

    def _dog(self, **fields):
        from tests.waw_sim import FakeEntity, GscArray

        dog = FakeEntity("dog", ent_num=40)
        dog.set_field("origin", GscArray([0, 0, 0]))
        dog.set_field("angles", GscArray([0, 90, 0]))
        dog.set_field("model", "zombie_wolf")
        dog.set_field("health", 100)
        for key, value in fields.items():
            dog.set_field(key, value)
        return dog

    def test_spawn_dog_at_hunts_the_player_or_runs_to_a_goal(self) -> None:
        self._start()
        self._send(1, "d1", bridge.validate_command("spawn_dog_at 10 20 1 270"))
        self.assertIn(";ok=0;err=no_dog_spawner", self._event())  # no Hellhounds on this map
        dog = self._dog()
        self.rt.test_dogs = [dog]
        self._send(2, "d2", "spawn_dog_at 10 20 1 270")
        self.assertIn(";ok=1;src=existing", self._event())
        self.assertIs(dog.get_field("favoriteenemy"), self.player)
        self.assertFalse(dog.get_field("ignoreall"))
        self._send(3, "d3", "spawn_dog_at 10 20 1 270 10 -400 1")
        self.assertTrue(dog.get_field("ignoreall"))
        goals = [args[0] for name, args in self.calls if name == "setgoalpos"]
        self.assertEqual([[g[0], g[1], g[2]] for g in goals], [[10, -400, 1]])
        self._send(5, "d5", "spawn_dog_at 10 20")
        self.assertIn(";ok=0;err=usage_spawn_dog_at_x_y_z_yaw", self._event())

    def test_glide_dog_model_is_an_unanimated_negative_control(self) -> None:
        self._start()
        self._send(1, "g1", bridge.validate_command("glide_dog_model 0 0 0 0 100 0 0 1300"))
        self.assertIn(";ok=0;err=no_dog", self._event())
        self.rt.test_dogs = [self._dog()]
        self._send(2, "g2", "glide_dog_model 0 0 0 0 100 0 0 1300")
        self.assertIn(";ok=1;model=zombie_wolf;ms=1300", self._event())
        self.assertEqual([args for name, args in self.calls if name == "setmodel"], [("zombie_wolf",)])
        moves = [args for name, args in self.calls if name == "moveto"]
        self.assertAlmostEqual(moves[0][1], 1.3, places=6)
        self.assertNotIn("setanim", " ".join(name for name, _ in self.calls))
        self._send(3, "g3", "glide_dog_model 0 0 0 0 0 0 0 0")
        self.assertIn(";ok=1;removed=1", self._event())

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
            "station_open=1;station=perks;menu=bz_station_perks;status=-;icons=0;icon_list=-;hud_elems=0;hud_peak=0",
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

        # #388: the STATUS line as drawn, so a live check can read Parked Equipment off it.
        from tests.waw_sim import GscStruct

        status = GscStruct()
        status.set_field("alpha", 0.92)
        self.player.set_field("bz_perks_hud", status)
        self.player.set_field("bz_perks_hud_text", "STATUS: 2 Monkey Bombs kept for the next map")
        emitted.clear()
        self._send(3, "p3", "probe hud")
        probe = [e for e in emitted if e.startswith("BZT|PROBE|")][0]
        self.assertIn(";status=STATUS: 2 Monkey Bombs kept for the next map;icons=", probe)
        from waw_harness.logtail import parse_fields

        self.assertEqual(parse_fields(probe.split("|", 2)[2])["status"], "STATUS: 2 Monkey Bombs kept for the next map")
        status.set_field("alpha", 0)
        emitted.clear()
        self._send(4, "p4", "probe hud")
        probe = [e for e in emitted if e.startswith("BZT|PROBE|")][0]
        self.assertIn(";status=-;icons=", probe)


class TestAgentTh4Probes(unittest.TestCase):
    """TH-T4 (#141) read-only additions: perk icon slots, solo charges, blockers/power, trace sampler."""

    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.weapon_seq: list[str] = []
        self.ground_seq: list[bool] = []
        self.z_seq: list[int] = []
        self.stance_seq: list[str] = []
        self.power_switch = None

        def methods(rt, receiver, method, args, line):
            if method == "getcurrentweapon":
                return True, (self.weapon_seq.pop(0) if self.weapon_seq else receiver.current_weapon)
            if method == "isonground":
                on = self.ground_seq.pop(0) if self.ground_seq else True
                if self.z_seq:  # advance to the next tick's origin
                    receiver.set_field("origin", GscArray([10, 20, self.z_seq.pop(0)]))
                return True, on
            if method == "getstance":
                return True, (self.stance_seq.pop(0) if self.stance_seq else "stand")
            return False, None

        def functions(rt, name, args, line):
            if name == "getent":
                return True, self.power_switch if self.power_switch is not None else UNDEFINED
            return False, None

        from tests.waw_sim import UNDEFINED, GscArray  # noqa: F401

        self.rt = GscRuntime(MOD_ROOT, self.dvars, legacy_noop_async=True,
                             registries=(BuiltinRegistry(methods=methods, functions=functions),))
        self.player = FakePlayer("WaveTest")
        self.rt.players.append(self.player)
        self.dvars.set("bzt_agent", "1")
        self.rt.call(AGENT_MODULE, "bzt_agent_start_enabled")

    def _send(self, seq: int, cmd: str) -> str:
        self.dvars.set("bzt_cmd", cmd)
        self.dvars.set("bzt_seq", str(seq))
        self.dvars.set("bzt_nonce", f"t{seq}")
        self.rt.call(AGENT_MODULE, "bzt_agent_poll_once")
        return self.dvars.get("bzt_event")

    def _probe(self, seq: int, kind: str) -> str:
        emitted = []
        original = self.dvars.set

        def spy(name, value):
            if name.lower() == "bzt_event":
                emitted.append(str(value))
            original(name, value)

        self.dvars.set = spy
        try:
            self._send(seq, f"probe {kind}")
        finally:
            self.dvars.set = original
        return [e for e in emitted if e.startswith("BZT|PROBE|")][0]

    def test_wall_probe_reports_lower_ground_only_along_clear_rays(self) -> None:
        from tests.waw_sim import GscArray

        def trace(start, end):
            if end[2] < start[2]:
                z = 96 if abs(start[0]) < 1 and abs(start[1]) < 1 else 0
                return {"position": GscArray([start[0], start[1], z])}
            # A wall blocks the east ray before it reaches the landing.
            return {"fraction": 0.2 if end[0] > 390 else 1.0}

        self.rt.bullet_trace_fn = trace
        self.player.set_field("origin", GscArray([0, 0, 96]))
        probe = self._probe(1, "walls")
        self.assertIn(";floor=96;walls=80,400,", probe)
        self.assertEqual(probe.split(";drops=")[1].split(","), ["0"] + ["96"] * 15)

    def test_hud_reports_earned_score_separately_from_spendable_points(self) -> None:
        from tests.waw_sim import GscArray

        stats = GscArray()
        stats.set_item("score", 700)
        self.player.set_field("stats", stats)
        self.player.set_field("score", 100)
        self.assertIn(";score=100;earned=700;", self._probe(1, "hud"))
        self.assertEqual(stats["score"], 700)

    def test_probe_hud_lists_perk_icon_slots_with_shader_and_position(self) -> None:
        from tests.waw_sim import GscArray, GscStruct

        hud = GscArray()
        t2 = GscStruct()
        t2.set_field("x", 0)
        t2.set_field("y", -70)
        t2.set_field("bz_shader", "bz_icon_perk_jugg_t2")
        stock = GscStruct()
        stock.set_field("x", 30)
        stock.set_field("y", -70)
        hud.set_item("specialty_armorvest", t2)
        hud.set_item("specialty_quickrevive", stock)
        self.player.set_field("perk_hud", hud)
        probe = self._probe(1, "hud")
        self.assertTrue(probe.endswith(
            ";icons=2;icon_list=specialty_armorvest:bz_icon_perk_jugg_t2:0:-70,specialty_quickrevive:stock:30:-70"
            ";hud_elems=0;hud_peak=0"
        ), probe)

    def test_issue_384_hud_census_counts_live_elements_each_client_is_sent(self) -> None:
        from tests.waw_sim import UNDEFINED, FakeHudElem, GscArray

        guest = FakePlayer("Guest", ent_num=1)
        self.rt.players.append(guest)
        mine, theirs, everyone, gone = (FakeHudElem(elem_id=i) for i in range(4))
        rows = ((mine, self.player, "bz_perks@10"), (mine, self.player, "bz_perks@10"),
                (theirs, guest, "bz_perks@10"), (everyone, self.rt.level, "zombiemode_powerups@69"),
                (UNDEFINED, self.player, "gauntlet_hud@136"))
        level = self.rt.level
        level.set_field("bzt_hud_elem", GscArray([r[0] for r in rows]))
        level.set_field("bzt_hud_owner", GscArray([r[1] for r in rows]))
        level.set_field("bzt_hud_site", GscArray([r[2] for r in rows]))
        level.set_field("bzt_hud_n", len(rows))
        self.assertEqual(self.rt.call(AGENT_MODULE, "bzt_agent_hud_count", self.player), 3)
        self.assertEqual(self.rt.call(AGENT_MODULE, "bzt_agent_hud_count", guest), 2)
        self.assertEqual(sorted(self.rt.call(AGENT_MODULE, "bzt_agent_hud_mix", self.player).split(",")),
                         ["bz_perks@10:2", "zombiemode_powerups@69:1"])
        self.rt.call(AGENT_MODULE, "bzt_agent_hud_compact")
        self.assertEqual(level.get_field("bzt_hud_n"), 4)
        census = self._probe(1, "hud_census")
        self.assertIn(";elems=3;peak=0;peak_ms=-1;peak_mix=-", census)
        # Stock _hud_message's always-allocated notify elements are counted from their fields.
        for field in ("notifyTitle", "notifyText", "notifyText2", "notifyIcon", "notifyText3"):
            self.player.set_field(field, FakeHudElem())
        self.assertEqual(self.rt.call(AGENT_MODULE, "bzt_agent_hud_count", self.player), 8)
        self.assertEqual(self.rt.call(AGENT_MODULE, "bzt_agent_hud_count", guest), 2)
        self.assertTrue(self.rt.call(AGENT_MODULE, "bzt_agent_hud_mix", self.player).startswith("hud_message:5,"))
        self.assertIn(";elems=8;mix=hud_message:5,", self._probe(2, "hud_now"))

    def test_issue_384_hud_fill_adds_and_removes_counted_all_client_elements(self) -> None:
        self.assertIn("ok=1", self._send(1, "hud_fill 3"))
        fill = [h for h in self.rt.live_hud_elems if h.get_field("sort") == 20]
        self.assertEqual(len(fill), 3)
        self.assertEqual(self.rt.call(AGENT_MODULE, "bzt_agent_hud_count", self.player), 3)
        self.assertIn("ok=1", self._send(2, "hud_fill 0"))
        self.assertTrue(all(h.destroyed for h in fill))
        self.assertIn("ok=0", self._send(3, "hud_fill 41"))

    def test_probe_perks_reports_solo_revive_charges(self) -> None:
        self.assertIn(";solo_charges=-1", self._probe(1, "perks"))
        self.player.set_field("bz_extra_solo_revives", 1)
        self.assertTrue(self._probe(2, "perks").endswith(";solo_charges=1"))

    def test_probe_class_reports_ability_state_and_loop_heartbeat_ages(self) -> None:
        from tests.waw_sim import GscArray

        self.assertIn("class=none;applied=none;downed_flag=0;titan_mult_pct=-;", self._probe(1, "class"))
        self.player.set_field("bz_class", "titan")
        self.player.set_field("bz_active_class_applied", "titan")
        mults = GscArray()
        mults.set_item("bz_class_titan", 2.0)
        self.player.set_field("bz_hp_mult_mods", mults)
        self.player.set_field("threatbias", 500)
        self.player.set_field("bz_aggro_weight", 2.0)
        self.player.set_field("bz_titan_dmg_mult", 2.0)
        beats = GscArray()
        beats.set_item("titan_stance", self.rt.sim_time_ms - 50)
        beats.set_item("titan_aggro", self.rt.sim_time_ms - 400)
        self.player.set_field("bz_class_beats", beats)
        probe = self._probe(2, "class")
        self.assertIn(
            "class=titan;applied=titan;downed_flag=0;titan_mult_pct=200;threatbias=500;aggro_pct=200;"
            "aggro_biased=0;titan_dmg_pct=200;titan_hud=0;ghosting=0;revive_time_ms=3000;", probe)
        self.assertTrue(probe.endswith(";beats=titan_stance:50,titan_aggro:400"), probe)

    def test_probe_world_reports_doors_debris_and_power(self) -> None:
        from tests.waw_sim import GscArray, GscStruct
        from tests.waw_sim.values import FakeEntity

        def ent(x, y, cost, **extra):
            e = FakeEntity("trig", ent_num=200 + x, is_player=False)
            e.set_field("origin", GscArray([x, y, 100]))
            e.set_field("zombie_cost", cost)
            for k, v in extra.items():
                e.set_field(k, v)
            return e

        bought = ent(-443, -98, 1000, trigger_off=True, realOrigin=GscArray([-443, -98, 123]))
        bought.set_field("origin", GscArray([-443, -98, -9877]))
        closed = ent(359, 304, 750)
        elec = ent(315, -234, 0, script_noteworthy="electric_door")
        self.rt.world_entities[("targetname", "zombie_door")] = [bought, closed, elec]
        self.rt.world_entities[("targetname", "zombie_debris")] = [ent(1050, -1007, 1250)]
        flags = GscArray()
        flags.set_item("electricity_on", False)
        self.rt.level.set_field("flag", flags)
        sw = GscStruct()
        sw.set_field("origin", GscArray([-1, 2, 3]))
        self.power_switch = sw
        probe = self._probe(1, "world")
        self.assertIn(
            ";doors=3;doors_open=1;door_list=-443/-98/door/1/1000,359/304/door/0/750,315/-234/elec/0/0"
            ";debris_left=1;debris_list=1050/-1007/1250;power=0;power_switch=-1,2,3",
            probe,
        )
        flags.set_item("electricity_on", True)
        self.assertIn(";power=1;", self._probe(2, "world"))

    def test_probe_world_without_blockers_or_power_flag(self) -> None:
        self.assertTrue(self._probe(1, "world").endswith(
            ";doors=0;doors_open=0;door_list=-;debris_left=0;debris_list=-;power=-1;power_switch=-"
            ";ddoors_left=0;ddoor_list=-;switch_used=-1"
        ))

    def test_probe_world_reports_shi_no_numa_double_doors_and_the_verruckt_switch(self) -> None:
        from tests.waw_sim import GscArray
        from tests.waw_sim.values import FakeEntity

        door = FakeEntity("trig", ent_num=300, is_player=False)
        door.set_field("origin", GscArray([9533, 260, -606]))
        door.set_field("zombie_cost", 1000)
        self.rt.world_entities[("targetname", "zombie_double_door")] = [door]
        flags = GscArray()
        flags.set_item("electric_switch_used", False)
        self.rt.level.set_field("flag", flags)
        self.assertTrue(self._probe(1, "world").endswith(
            ";ddoors_left=1;ddoor_list=9533/260/1000;switch_used=0"))
        flags.set_item("electric_switch_used", True)
        self.assertTrue(self._probe(2, "world").endswith(";switch_used=1"))

    def test_nacht_world_reports_independent_help_corridor_rays(self) -> None:
        from tests.waw_sim import GscArray

        self.rt.level.set_field("script", "nazi_zombie_prototype")
        self.player.set_field("origin", GscArray([178, 540, 1]))
        self.player.set_field("angles", GscArray([0, 90, 0]))
        self.player.set_field("score", 500)
        self.rt.bullet_trace_fn = lambda start, end: {
            "fraction": 0.45, "position": GscArray([start[0], 590, 45]),
        }
        self.assertIn(";help_trace=solid;solo_origin=178,540,1;solo_yaw=90;solo_score=500", self._probe(1, "world"))
        self.rt.bullet_trace_fn = lambda start, end: {"fraction": 1, "position": end}
        self.assertIn(";help_trace=clear", self._probe(2, "world"))
        self.rt.bullet_trace_fn = lambda start, end: {
            "fraction": 0.1, "position": GscArray([start[0], 550, 45]),
        }
        self.assertIn(";help_trace=unknown", self._probe(3, "world"))

    def test_trace_acks_at_once_and_threads_the_sampler(self) -> None:
        ack = self._send(1, "trace weapon 40")
        self.assertIn(";cmd=trace;", ack)
        self.assertIn(";ok=1;trace=weapon;ticks=40", ack)
        self.assertTrue(any(t[1].endswith("bzt_agent_trace_weapon") for t in self.rt.thread_intents))
        self.assertIn(";ok=0;err=trace_ticks_1_80", self._send(2, "trace origin 0"))
        self.assertIn(";ok=0;err=trace_ticks_1_80", self._send(3, "trace origin 81"))
        self.assertIn(";ok=0;err=unknown_trace", self._send(4, "trace stance 5"))
        self.assertIn(";ok=0;err=usage_trace_kind_ticks", self._send(5, "trace weapon"))
        self.assertIn(";ok=0;err=no_player", self._send(6, "p1 trace weapon 5"))  # targets p1, not the host
        self.rt.players.append(FakePlayer("Guest"))
        self.assertIn(";ok=1;trace=weapon", self._send(7, "p1 trace weapon 5"))

    def test_vend_trace_reads_the_real_facing_and_translated_origin(self) -> None:
        from tests.waw_sim import GscArray, GscStruct

        machines = []
        for spot, angle, z in (("back", 270, 48), ("turn", 180, 48), ("down", -270, 40.2)):
            rack = GscStruct()
            rack.set_field("origin", GscArray([0, 0, z]))
            rack.set_field("bz_home", GscArray([0, 0, 48]))
            rack.set_field("angles", GscArray([0, angle, 0]))
            machine = GscStruct()
            machine.set_field("spot_id", spot)
            machine.set_field("yaw", 90)
            machine.set_field("rack", rack)
            machines.append(machine)
        self.rt.level.set_field("gauntlet_rl_machines", GscArray(machines))
        self.assertIn(";ok=1;trace=vend;ticks=4", self._send(1, bridge.validate_command("trace vend 4")))
        self.rt.call(AGENT_MODULE, "bzt_agent_trace_vend", 1, 4)
        event = self.dvars.get("bzt_event")
        self.assertEqual(event, "BZT|TRACE|seq=1;kind=vend;ticks=4;back=200,200,0,0,0,0;"
                         "turn=141,141,4,0,0,0;down=0,0,0,78,4,78")

    def test_trace_weapon_run_length_encodes_the_timeline(self) -> None:
        self.weapon_seq = ["kar98k", "kar98k", "bz_war_club", "bz_war_club", "bz_war_club", "kar98k"]
        self.rt.call(AGENT_MODULE, "bzt_agent_trace_weapon", self.player, 7, 6)
        event = self.dvars.get("bzt_event")
        self.assertTrue(event.startswith("BZT|TRACE|seq=7;kind=weapon;ticks=6;t0="), event)
        self.assertTrue(event.endswith(";swaps=2;swing_ticks=0;runs=kar98k@0+2,bz_war_club@2+3,kar98k@5+1"), event)

    def test_melee_trace_distinguishes_native_and_scripted_swing_ticks(self) -> None:
        presses = iter((False, True, True, False))
        native = iter((False, True, False, False))

        def methods(rt, receiver, method, args, line):
            if method == "meleebuttonpressed":
                return True, next(presses)
            if method == "ismeleeing":
                return True, next(native)
            return False, None

        self.rt.registries = (BuiltinRegistry(methods=methods), *self.rt.registries)
        # The Melee Slot Boomerang's borrowed throw viewmodel (ADR-0011) counts as a scripted swing.
        self.player.set_field("bz_boomerang_throwing", True)
        self.rt.call(AGENT_MODULE, "bzt_agent_trace_melee", self.player, 8, 4)
        self.assertEqual(self.dvars.get("bzt_event"),
                         "BZT|TRACE|seq=8;kind=melee;ticks=4;pressed=2;native=1;boom=4;club=0")

    def test_titan_trace_samples_stance_multiplier_and_visible_hud(self) -> None:
        from tests.waw_sim import GscStruct

        timeline = iter((("stand", 1.0, 0), ("crouch", 1.0, 0),
                         ("crouch", 2.0, 1), ("stand", 1.0, 0)))
        hud = GscStruct()
        self.player.set_field("bz_perks_hud", hud)
        self.player.set_field("bz_perks_hud_text", "STATUS: 2X DMG")

        def methods(rt, receiver, method, args, line):
            if method == "getstance":
                stance, mult, alpha = next(timeline)
                receiver.set_field("bz_titan_dmg_mult", mult)
                hud.set_field("alpha", alpha)
                return True, stance
            return False, None

        self.rt.registries = (BuiltinRegistry(methods=methods), *self.rt.registries)
        self.rt.call(AGENT_MODULE, "bzt_agent_trace_titan", self.player, 9, 4)
        self.assertEqual(self.dvars.get("bzt_event"),
                         "BZT|TRACE|seq=9;kind=titan;ticks=4;samples=stand:100:0,crouch:100:0,crouch:200:1,stand:100:0")

    def test_trace_origin_reports_apex_and_airborne_window(self) -> None:
        from tests.waw_sim import GscArray

        self.player.set_field("origin", GscArray([10, 20, 1]))
        self.z_seq = [40, 117, 80, 2, 1]  # origin for ticks 1..5 (set during tick i's ground check)
        self.ground_seq = [True, False, False, False, True, True]
        self.rt.call(AGENT_MODULE, "bzt_agent_trace_origin", self.player, 9, 6)
        event = self.dvars.get("bzt_event")
        self.assertIn(";z0=1;zmax=117;zmax_tick=2;zmin=1;apex_xy=10,20;air_ticks=3;air_first=1;air_last=3", event)
        self.assertTrue(event.endswith(";air_speed=0;stand_up=-1;air_prof=0,0,0"), event)

    def test_trace_origin_reports_flat_speed_in_the_air(self) -> None:
        """#391: mean flat speed over the moves into the first flight's samples (15u a tick = 300 u/s)."""
        from tests.waw_sim import GscArray

        # x for ticks 1..7: three 15u air moves, a landing, then a slow airborne scrape that is not the jump.
        xs = iter([15, 30, 45, 60, 62, 64, 66])
        self.player.set_field("origin", GscArray([0, 20, 1]))

        def methods(rt, receiver, method, args, line):
            if method == "isonground":
                on = self.ground_seq.pop(0) if self.ground_seq else True
                receiver.set_field("origin", GscArray([next(xs, 66), 20, 1]))
                return True, on
            return False, None

        self.rt.registries = (BuiltinRegistry(methods=methods), *self.rt.registries)
        self.ground_seq = [True, False, False, False, True, False, False]
        self.rt.call(AGENT_MODULE, "bzt_agent_trace_origin", self.player, 9, 7)
        event = self.dvars.get("bzt_event")
        self.assertIn(";air_ticks=5;air_first=1;air_last=6;", event)
        self.assertTrue(event.endswith(";air_speed=300;stand_up=-1;air_prof=300,300,300"), event)

    def test_trace_origin_reports_the_first_stand_up_from_a_crouch(self) -> None:
        """#391: the tick the engine stood a crouched player up, to time a Slide Jump from it."""
        from tests.waw_sim import GscArray

        self.player.set_field("origin", GscArray([10, 20, 1]))
        self.stance_seq = ["crouch", "crouch", "stand", "crouch", "stand"]
        self.rt.call(AGENT_MODULE, "bzt_agent_trace_origin", self.player, 9, 5)
        self.assertTrue(self.dvars.get("bzt_event").endswith(";stand_up=2;air_prof="), self.dvars.get("bzt_event"))

    def _combat_fixture(self) -> None:
        from tests.waw_sim import FakeEntity, GscArray

        # 12 zombies: distant ones first in GetAiSpeciesArray, closer ones later, plus 1 dead & 1 occluded close zombie.
        # Distances from eye (0, 0, 60) to spine (x, 0, 60) are simply |x|.
        specs = [
            (10, 900, True, True),
            (11, 800, True, True),
            (12, 700, True, True),
            (13, 600, True, True),
            (14, 500, True, True),
            (15, 450, True, True),
            (16, 400, True, True),
            (17, 350, True, True),
            (18, 50, False, True),   # dead, very close -> must be skipped
            (19, 60, True, False),   # occluded, very close -> must be skipped
            (20, 120, True, True),   # close -> must be included (#2)
            (21, 80, True, True),    # closest -> must be included (#1)
            (22, 250, True, True),   # close -> must be included (#3)
            (23, 300, True, True),   # close -> must be included (#4)
        ]
        zombies = []
        occluded_x = set()
        for ent_num, dist_x, alive, visible in specs:
            z = FakeEntity(f"z{ent_num}", ent_num=ent_num, is_player=False)
            z.set_field("origin", GscArray([dist_x, 0, 12]))
            z.set_field("health", 150 if alive else 0)
            if not visible:
                occluded_x.add(dist_x)
            zombies.append(z)

        self.player.current_weapon = "zombie_colt"
        self.player.weapons.add("zombie_colt")

        def methods(rt, receiver, method, args, line):
            if method == "geteye":
                return True, GscArray([0, 0, 60])
            if method == "getplayerangles":
                return True, GscArray([0, 0, 0])
            if method == "gettagorigin" and args == ["j_spine4"]:
                org = receiver.get_field("origin")
                return True, GscArray([org[0], org[1], 60])
            if method in ("isswitchingweapons", "ismeleeing", "isfiring"):
                return True, False
            return False, None

        def functions(rt, name, args, line):
            if name == "getaispeciesarray":
                return True, GscArray(zombies)
            if name == "sighttracepassed":
                target = args[1]
                return True, int(target[0]) not in occluded_x
            return False, None

        self.rt.registries = (BuiltinRegistry(functions=functions, methods=methods), *self.rt.registries)

    def _capture_combat_events(self) -> list[str]:
        self._combat_fixture()
        emitted = []
        original = self.dvars.set

        def spy(name, value):
            if name.lower() == "bzt_event":
                emitted.append(str(value))
            original(name, value)

        self.dvars.set = spy
        self.addCleanup(setattr, self.dvars, "set", original)
        return emitted

    def test_combat_vitals_emit_only_changes_and_include_the_last_save(self) -> None:
        emitted = self._capture_combat_events()
        self.player.set_field("health", 100)
        self.player.set_field("bz_extra_solo_revives", 1)
        self._send(1, "probe combat_sample")
        self._send(2, "probe combat_sample")
        self.player.set_field("health", 25)
        self._send(3, "probe combat_sample")
        self.player.set_field("health", 100)
        self.player.set_field("bz_extra_solo_revives", 0)
        self.player.set_field("bz_last_qr_revive_ms", 1550)
        self._send(4, "probe combat_sample")

        vitals = [line.split(";health=")[1] for line in emitted if line.startswith("BZT|COMBAT_VITALS|")]
        self.assertEqual(vitals, ["100;solo_charges=1;last_qr_ms=-1", "25;solo_charges=1;last_qr_ms=-1",
                                  "100;solo_charges=0;last_qr_ms=1550"])

    def test_combat_sample_selects_nearest_8_visible_zombies_sorted_ascending(self) -> None:
        emitted = self._capture_combat_events()
        self._send(1, "probe combat_sample")
        targets = [line for line in emitted if ";kind=combat_target;" in line]
        samples = [line for line in emitted if ";kind=combat_sample;" in line]
        self.assertEqual(len(targets), 8)
        self.assertEqual(len(samples), 1)
        self.assertIn(";version=3;", samples[0])
        self.assertIn(";count=8;", samples[0])

        from waw_harness.logtail import parse_fields

        emitted_ids = [int(parse_fields(line.split("|", 2)[2])["id"]) for line in targets]
        # Nearest 8 alive visible zombies: 80(21), 120(20), 250(22), 300(23), 350(17), 400(16), 450(15), 500(14)
        self.assertEqual(emitted_ids, [21, 20, 22, 23, 17, 16, 15, 14])
        last_targets = self.player.get_field("bzt_combat_last_targets").to_list()
        self.assertEqual([z._ent_num for z in last_targets], [21, 20, 22, 23, 17, 16, 15, 14])

    def test_probe_interactables_emits_bounded_groups_and_chunks_large_lists(self) -> None:
        from tests.waw_sim import FakeEntity, GscArray, GscStruct
        from waw_harness.logtail import parse_fields

        # Stations and custom wallbuys share level.bz_station_list.
        st_perks = GscStruct()
        st_perks.set_field("id", "perks")
        st_perks.set_field("origin", GscArray([-188, 330, 24]))
        st_class = GscStruct()
        st_class.set_field("id", "class")
        st_class.set_field("origin", GscArray([148, 594, 153]))
        wb_bowie = GscStruct()
        wb_bowie.set_field("id", "wb_equip_bowie")
        wb_bowie.set_field("wall_item", "equip_bowie")
        wb_bowie.set_field("origin", GscArray([-171, -20, 8]))
        wb_cluster = GscStruct()
        wb_cluster.set_field("id", "wb_pap_cluster")
        wb_cluster.set_field("wall_item", "pap_cluster")
        wb_cluster.set_field("origin", GscArray([-209, 504, 6]))
        self.rt.level.set_field("bz_station_list", GscArray([st_perks, st_class, wb_bowie, wb_cluster]))

        # 10 stock walls -> must chunk into 2 PROBE lines (8 + 2).
        stock_walls = []
        for idx in range(10):
            w = FakeEntity(f"w{idx}", ent_num=500 + idx, is_player=False)
            w.set_field("zombie_weapon_upgrade", f"gun_{idx}")
            w.set_field("origin", GscArray([idx * 10, idx * 20, 60]))
            stock_walls.append(w)
        self.rt.world_entities[("targetname", "weapon_upgrade")] = stock_walls

        # Mystery box: 1 active, 1 hidden/moved-away below z=-5000 (must be skipped).
        box_active = FakeEntity("box0", ent_num=600, is_player=False)
        box_active.set_field("origin", GscArray([-118, 694, 38]))
        box_hidden = FakeEntity("box1", ent_num=601, is_player=False)
        box_hidden.set_field("origin", GscArray([500, 500, -10000]))
        self.rt.world_entities[("targetname", "treasure_chest_use")] = [box_active, box_hidden]

        # Barriers: open door with realOrigin, closed door, and debris.
        door_open = FakeEntity("d0", ent_num=700, is_player=False)
        door_open.set_field("origin", GscArray([178, 574, -9949]))
        door_open.set_field("realOrigin", GscArray([178, 574, 51]))
        door_open.set_field("trigger_off", True)
        door_open.set_field("zombie_cost", 1000)
        door_closed = FakeEntity("d1", ent_num=701, is_player=False)
        door_closed.set_field("origin", GscArray([359, 304, 72]))
        door_closed.set_field("zombie_cost", 750)
        debris = FakeEntity("deb0", ent_num=702, is_player=False)
        debris.set_field("origin", GscArray([167, 42, 51]))
        debris.set_field("zombie_cost", 1000)
        # Der Riese assigns a dummy 10,000-point cost to the power gates.
        electric = FakeEntity("power", ent_num=703, is_player=False)
        electric.set_field("origin", GscArray([315, -234, 115]))
        electric.set_field("zombie_cost", 10000)
        electric.set_field("script_noteworthy", "electric_door")
        self.rt.world_entities[("targetname", "zombie_door")] = [door_open, electric, door_closed]
        self.rt.world_entities[("targetname", "zombie_double_door")] = [electric]
        self.rt.world_entities[("targetname", "zombie_debris")] = [debris, electric]

        emitted = []
        original = self.dvars.set

        def spy(name, value):
            if name.lower() == "bzt_event":
                emitted.append(str(value))
            original(name, value)

        self.dvars.set = spy
        try:
            ack = self._send(1, bridge.validate_command("probe interactables"))
        finally:
            self.dvars.set = original

        self.assertIn(";ok=1;kind=interactables", ack)
        probes = [parse_fields(line.split("|", 2)[2]) for line in emitted if line.startswith("BZT|PROBE|")]
        by_group: dict[str, list[str]] = {}
        for rec in probes:
            self.assertEqual(rec["kind"], "interactables")
            by_group.setdefault(rec["group"], []).append(rec["list"])

        self.assertEqual(by_group["stations"], ["perks/-188,330,24|class/148,594,153"])
        self.assertEqual(by_group["wallbuys"], ["equip_bowie/-171,-20,8|pap_cluster/-209,504,6"])
        self.assertEqual(len(by_group["stock_walls"]), 2)
        self.assertEqual(len(by_group["stock_walls"][0].split("|")), 8)
        self.assertEqual(len(by_group["stock_walls"][1].split("|")), 2)
        self.assertEqual(by_group["stock_walls"][0].split("|")[0], "gun_0/0,0,60")
        self.assertEqual(by_group["stock_walls"][1].split("|")[-1], "gun_9/90,180,60")
        self.assertEqual(by_group["box"], ["-118,694,38"])
        self.assertEqual(
            by_group["barriers"],
            ["door/178/574/178,574,51/1/1000|door/359/304/359,304,72/0/750|debris/167/42/167,42,51/0/1000"],
        )

        # Empty groups emit list=- cleanly.
        self.rt.level.set_field("bz_station_list", GscArray([]))
        self.rt.world_entities.clear()
        emitted.clear()
        self.dvars.set = spy
        try:
            self._send(2, "probe interactables")
        finally:
            self.dvars.set = original
        empty_probes = [parse_fields(line.split("|", 2)[2]) for line in emitted if line.startswith("BZT|PROBE|")]
        self.assertEqual(
            [(rec["group"], rec["list"]) for rec in empty_probes],
            [("stations", "-"), ("wallbuys", "-"), ("stock_walls", "-"), ("box", "-"), ("barriers", "-")],
        )


def _check_labels(code: str) -> set[str]:
    """Label (last string literal) of every ``bz_selftest_check( st, ok, "label" )`` call."""
    labels = set()
    for match in re.finditer(r"\bbz_selftest_check\s*\(", code):
        depth, end = 1, match.end()
        while depth:
            depth += {"(": 1, ")": -1}.get(code[end], 0)
            end += 1
        label = re.search(r'"([a-z0-9_]+)"\s*$', code[match.end() : end - 1].strip())
        if label:
            labels.add(label.group(1))
    return labels


class TestSelftestFrozen(unittest.TestCase):
    """New live checks go to tests/scenarios/ (waw_harness), not into the in-engine self-test."""

    def test_selftest_matches_the_shrinking_baseline_exactly(self) -> None:
        """Adding fails, and so does removing without tightening the baseline in the same change."""
        baseline = json.loads(FREEZE.read_text(encoding="utf-8"))
        src = SELFTEST.read_text(encoding="latin1")
        code = build_audit.strip_comments(src)
        functions = set(parse_source(src).keys())
        new_functions = sorted(functions - set(baseline["functions"]))
        self.assertEqual(new_functions, [], "add new live coverage as a tests/scenarios/ scenario")
        self.assertEqual(sorted(functions), sorted(baseline["functions"]), "tighten tests/fixtures/bz_selftest_freeze.json")
        calls = len(re.findall(r"\bbz_selftest_check\s*\(", code))
        self.assertEqual(calls, baseline["max_check_calls"])
        self.assertLessEqual(len(src.splitlines()), baseline["max_lines"])
        self.assertEqual(sorted(_check_labels(code)), sorted(baseline["check_labels"]))

    def test_retired_phase_1_checks_stay_retired(self) -> None:
        """Station / Perk / Class / Down API checks moved to offline contracts and real-input scenarios."""
        labels = _check_labels(build_audit.strip_comments(SELFTEST.read_text(encoding="latin1")))
        for label in (
            "stations_spawned", "perk_staminup", "perk_mule_kick_3", "perk_mule_kick_t2_4", "perk_ap_t2",
            "perk_jugg_t2_220", "apex_double_ammo", "apex_lightweight_heavy", "apex_blast_shield",
            "apex_second_chance_trigger", "apex_second_chance_recharge", "class_medic",
            "class_daredevil_slam_burst", "down_reset_boundary",
            # ADR-0011 retired the PaP Bowie, PaP War Club and the Arsenal weapon rows.
            "pap_bowie", "pap_war_club_aoe_smash", "war_club_bowie_swap_and_pap", "arsenal_all_4_bz_primaries",
            "arsenal_acid_ammo_refill", "boomerang_single_item_zero_reserve", "box_weapons_4_registered",
        ):
            self.assertNotIn(label, labels)
        for label in ("class_titan_440hp", "class_assassin_ghost", "class_broker_1_5x_475",
                      "pap_double_native_console", "pap_cluster", "hud_station_cleanup"):
            self.assertIn(label, labels)  # engine-facing: no offline or real-input replacement yet


if __name__ == "__main__":
    unittest.main()
