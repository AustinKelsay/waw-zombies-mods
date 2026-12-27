"""Offline contracts for ADR-0010: every Class keeps all of its abilities through every
death-like event (down, teammate revive, Solo Quick Revive save, bleed-out and respawn, Gauntlet
Stage Transition, mid-run join, disconnect and rejoin).

Runs the real `.gsc` files through the synchronous WaW simulator. Threads are recorded, not run,
so loop heartbeats are stamped by hand where a contract needs a live (or dead) loop.
"""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
MOD_ROOT = REPO_ROOT / "mod"
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from tests.gsc_runtime import FakeDvarStore, GscArray, UNDEFINED, _waw_to_str, tokenize  # noqa: E402
from tests.test_bz_hooks_and_build import BZ_HOOKS_MOD, BzGscParser  # noqa: E402
from tests.waw_sim.domains.classes import BzClassesRuntime, ClassFakeEntity  # noqa: E402

CLASSES = "maps\\_bz_classes"
STATE = "maps\\_bz_state"

# Worked examples (independent literals): the loops each Class runs, and the 3 s heartbeat limit.
CLASS_LOOPS = {
    "medic": ("bz_medic_ammo_regen_loop", "bz_medic_revive_watch"),
    "titan": ("bz_titan_stance_loop", "bz_titan_aggro_loop"),
    "assassin": ("bz_assassin_ghost_loop", "bz_assassin_backstab_loop"),
    "broker": (),
}
BEAT_NAMES = {
    "medic": ("medic_regen", "medic_revive"),
    "titan": ("titan_stance", "titan_aggro"),
    "assassin": ("assassin_ghost", "assassin_backstab"),
    "broker": (),
}
STALE_MS = 3000


class ClassPersistenceCase(unittest.TestCase):
    def setUp(self) -> None:
        self.dvars = FakeDvarStore()
        self.gsc = BzClassesRuntime(MOD_ROOT, self.dvars)
        self.p1 = ClassFakeEntity("PlayerOne", ent_num=0, origin=(0, 0, 64))
        self.p2 = ClassFakeEntity("PlayerTwo", ent_num=1, origin=(120, 0, 64))
        for p in (self.p1, self.p2):
            p.set_field("score", 100000)
            p.set_field("sessionstate", "playing")
            p.give_weapon("thompson", make_current=True)
            p.ammo_stock["thompson"] = 40
        self.gsc.players.extend([self.p1, self.p2])
        self.gsc.sim_time_ms = 10000

    def enable(self, *, perks: bool = True, gauntlet: bool = False) -> None:
        self.dvars.set("gauntlet_enabled", "1" if gauntlet else "0")
        self.dvars.set("bz_enabled", "1")
        self.dvars.set("bz_perks_enabled", "1" if perks else "0")
        self.dvars.set("bz_classes_enabled", "1")
        self.dvars.set("bz_pap_enabled", "1")
        self.gsc.call(CLASSES, "bz_classes_register")
        self.gsc.call(BZ_HOOKS_MOD, "bz_pre_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")

    def buy(self, player, class_id: str) -> None:
        self.assertTrue(self.gsc.call(BZ_HOOKS_MOD, "bz_on_menu_response", player, "bz_station_class", f"buy_class:{class_id}"))

    def started(self, player) -> list[str]:
        """Class loop threads started on the player, in order (other modules' threads left out)."""
        loops = {name for names in CLASS_LOOPS.values() for name in names} | {"bz_class_watchdog_loop"}
        names = [name.split("::")[-1] for receiver, name, _ in self.gsc.thread_intents if receiver is player]
        return [name for name in names if name in loops]

    def class_changes(self, player) -> int:
        return sum(1 for receiver, args in self.gsc.notify_intents
                   if receiver is player and args and _waw_to_str(args[0]) == "bz_class_changed")

    def beat_all(self, player, class_id: str, at_ms: int) -> None:
        beats = player.get_field("bz_class_beats")
        for name in BEAT_NAMES[class_id]:
            beats.set_item(name, at_ms)

    def events(self, kind: str) -> list[str]:
        return [e for e in self.gsc.emitted_events if e.startswith(f"BZ_EVENT|{kind}|")]

    def down(self, player) -> None:
        """Stock PlayerLastStand: health 1 (maxhealth follows), revive trigger up, then player_downed."""
        player.clear_perks()
        player.set_field("health", 1)
        player.set_field("maxhealth", 1)
        player.set_field("revivetrigger", self.p2 if player is self.p1 else self.p1)
        player.set_field("ignoreme", True)
        self.gsc.call(STATE, "bz_state_on_player_downed", player, 1)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_downed", player)


class TestReviveSettlesAfterTheEngineReset(ClassPersistenceCase):
    def test_patched_revive_success_reasserts_titan_after_reviveplayer_without_restarting_loops(self) -> None:
        """Stock notifies player_revived BEFORE reviveplayer(); whatever that reset clears comes back after it."""
        from scripts import build_mod

        self.enable()
        self.buy(self.p1, "titan")
        self.down(self.p1)

        stock = (
            "revive_trigger_think()\n{\n\twhile ( 1 )\n\t{\n\t\tself.revivetrigger setHintString( \"\" );\n\t}\n}\n"
            "revive_do_revive( playerBeingRevived, reviverGun )\n{\n\treviveTime = 3;\n\trevived = false;\n"
            "\tif ( !revived )\n\t{\n\t\tplayerBeingRevived stoprevive( self );\n\t}\n\treturn revived;\n}\n"
            "PlayerLastStand()\n{\n\tif ( player_all_players_in_laststand() )\n\t{\n\t}\n}\n"
            "revive_success( reviver )\n{\n\tself notify( \"player_revived\", reviver );\n"
            "\tself reviveplayer();\n\tself.revivetrigger = undefined;\n"
            "\tself laststand_giveback_player_weapons();\n\tself.ignoreme = false;\n}\n"
            "laststand_giveback_player_weapons() { return; }\n"
        )
        patched = build_mod.inject_laststand_hooks(stock.encode("latin1")).decode("latin1")
        self.gsc._modules["maps/_laststand"] = BzGscParser(
            tokenize(patched, filename="maps/_laststand"), filename="maps/_laststand"
        ).parse_module()

        engine = self.gsc._exec_method
        order: list[str] = []

        def exec_method(receiver, method, args, line):
            if method == "notify" and args and _waw_to_str(args[0]) == "player_revived":
                order.append("revive_hook")
                self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_revived", receiver, args[1])
                return UNDEFINED
            if method == "reviveplayer":
                # Model the engine reset the early hook cannot see: health, maxhealth and the
                # threat bias go back to stock. It cannot touch the script-side multiplier table.
                order.append("reviveplayer")
                receiver.set_field("health", 100)
                receiver.set_field("maxhealth", 100)
                receiver.set_field("threatbias", 0)
                return UNDEFINED
            return engine(receiver, method, args, line)

        self.gsc._exec_method = exec_method
        changes_before = self.class_changes(self.p1)
        self.gsc.call_on(self.p1, "maps/_laststand", "revive_success", self.p2)
        changes_after_hook = self.class_changes(self.p1)

        self.assertEqual(order, ["revive_hook", "reviveplayer"])
        self.assertEqual(changes_after_hook - changes_before, 1, "the revive hook re-applies the Class once")
        self.assertEqual(self.p1.get_field("threatbias"), 500)
        self.assertEqual(self.p1.get_field("bz_hp_mult_mods").get_item("bz_class_titan"), 2.0)
        self.assertEqual(self.p1.get_field("maxhealth"), 200)
        self.assertFalse(self.p1.get_field("bz_is_downed"))
        # The patched stock max_health write already recomposed 2x before the settle ran, so the
        # settle had only the threat bias left to pin (silently): no CLASS_REASSERTED line.
        self.assertEqual(self.events("CLASS_REASSERTED"), [])

    def test_reassert_repairs_a_live_maxhealth_drop_the_multiplier_table_cannot_see(self) -> None:
        """A raw engine health write drops maxhealth while bz_hp_mult_mods still says 2x."""
        self.enable()
        self.buy(self.p1, "titan")
        self.beat_all(self.p1, "titan", self.gsc.sim_time_ms)
        self.p1.set_field("health", 100)
        self.p1.set_field("maxhealth", 100)
        self.assertEqual(self.p1.get_field("bz_hp_mult_mods").get_item("bz_class_titan"), 2.0)
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_reassert", self.p1), "titan_health")
        self.assertEqual(self.p1.get_field("maxhealth"), 200)
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_reassert", self.p1), "")

    def test_revive_settle_on_a_healthy_class_changes_nothing(self) -> None:
        self.enable()
        for cls in ("medic", "titan", "assassin", "broker"):
            with self.subTest(cls=cls):
                self.buy(self.p1, cls)
                self.beat_all(self.p1, cls, self.gsc.sim_time_ms)
                threads_before = len(self.gsc.thread_intents)
                changes_before = self.class_changes(self.p1)
                self.assertEqual(self.gsc.call(CLASSES, "bz_classes_on_revive_settled", self.p1), "")
                self.assertEqual(len(self.gsc.thread_intents), threads_before, "no loop restarted")
                self.assertEqual(self.class_changes(self.p1), changes_before)

    def test_laststand_revived_event_runs_the_settle_after_the_perk_strip(self) -> None:
        self.enable()
        self.buy(self.p1, "titan")
        self.p1.set_field("threatbias", 0)
        fn = self.gsc.level.get_field("bz_laststand_fn")
        self.assertIsNot(fn, UNDEFINED)
        self.gsc.call(BZ_HOOKS_MOD, "bz_laststand_event", "revived", self.p1, self.p2)
        self.assertEqual(self.p1.get_field("threatbias"), 500)

    def test_stock_threat_bias_rewrite_is_pinned_back_without_a_log_line(self) -> None:
        """Stock _gameskill sets every player's threatbias every 5 s (150 at the zombie difficulty)."""
        self.enable()
        self.buy(self.p1, "titan")
        self.beat_all(self.p1, "titan", self.gsc.sim_time_ms)
        self.p1.set_field("threatbias", 150)
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_watchdog_tick", self.p1), "")
        self.assertEqual(self.p1.get_field("threatbias"), 500)
        self.assertEqual(self.events("CLASS_REASSERTED"), [])

    def test_solo_quick_revive_save_settles_the_class_after_reviveplayer(self) -> None:
        """The patched Solo save calls revive_completed( self, self ) after reviveplayer() and returns."""
        self.enable()
        self.buy(self.p1, "titan")
        self.beat_all(self.p1, "titan", self.gsc.sim_time_ms)
        # reviveplayer() reset: health and maxhealth back to stock, threat bias cleared.
        self.p1.set_field("threatbias", 0)
        self.p1.set_field("health", 100)
        self.p1.set_field("maxhealth", 100)
        self.gsc.call(BZ_HOOKS_MOD, "bz_laststand_event", "revive_completed", self.p1, self.p1)
        self.assertEqual(self.p1.get_field("threatbias"), 500)
        self.assertEqual(self.p1.get_field("bz_hp_mult_mods").get_item("bz_class_titan"), 2.0)
        self.assertEqual(self.p1.get_field("maxhealth"), 200)
        self.assertEqual(self.events("CLASS_REASSERTED"),
                         ["BZ_EVENT|CLASS_REASSERTED|player=PlayerOne;class=titan;reason=titan_health"])

    def test_teammate_revive_completed_leaves_the_settle_to_the_revived_event(self) -> None:
        """revive_success() calls revive_completed( reviver, self ) before the revive trigger goes."""
        self.enable()
        self.buy(self.p1, "titan")
        self.beat_all(self.p1, "titan", self.gsc.sim_time_ms)
        self.p1.set_field("health", 100)
        self.p1.set_field("maxhealth", 100)
        self.gsc.call(BZ_HOOKS_MOD, "bz_laststand_event", "revive_completed", self.p2, self.p1)
        self.assertEqual(self.events("CLASS_REASSERTED"), [])
        self.gsc.call(BZ_HOOKS_MOD, "bz_laststand_event", "revived", self.p1, self.p2)
        self.assertEqual(len(self.events("CLASS_REASSERTED")), 1)

    def test_patched_solo_branch_reports_revive_completed_after_reviveplayer(self) -> None:
        from scripts import build_mod

        stock = (
            "revive_trigger_think()\n{\n\twhile ( 1 )\n\t{\n\t\tself.revivetrigger setHintString( \"\" );\n\t}\n}\n"
            "revive_do_revive( playerBeingRevived, reviverGun )\n{\n\treviveTime = 3;\n\trevived = false;\n"
            "\tif ( !revived )\n\t{\n\t\tplayerBeingRevived stoprevive( self );\n\t}\n\treturn revived;\n}\n"
            "PlayerLastStand()\n{\n\tif ( player_all_players_in_laststand() )\n\t{\n\t}\n}\n"
            "revive_success( reviver )\n{\n\tself notify( \"player_revived\", reviver );\n"
            "\tself reviveplayer();\n\tself laststand_giveback_player_weapons();\n}\n"
        )
        patched = build_mod.inject_laststand_hooks(stock.encode("latin1")).decode("latin1")
        solo = patched[patched.index("PlayerLastStand()"):patched.index("revive_success(")]
        self.assertLess(solo.index("self reviveplayer();"),
                        solo.index('[[ level.bz_laststand_fn ]]( "revive_completed", self, self );'))

    def test_revive_settle_is_a_noop_without_the_classes_gate(self) -> None:
        self.enable()
        self.buy(self.p1, "titan")
        self.dvars.set("bz_classes_enabled", "0")
        self.p1.set_field("threatbias", 0)
        self.assertEqual(self.gsc.call(CLASSES, "bz_classes_on_revive_settled", self.p1), "")
        self.assertEqual(self.p1.get_field("threatbias"), 0)


class TestReassertIsIdempotent(ClassPersistenceCase):
    def test_reasserting_titan_never_stacks_health_or_restarts_timers(self) -> None:
        self.enable()
        self.p1.give_perk("specialty_armorvest")
        self.buy(self.p1, "titan")
        self.assertEqual(self.p1.get_field("maxhealth"), 320)  # Juggernog 160 x Titan 2
        self.beat_all(self.p1, "titan", self.gsc.sim_time_ms)
        threads_before = len(self.gsc.thread_intents)
        for _ in range(3):
            self.assertEqual(self.gsc.call(CLASSES, "bz_class_reassert", self.p1), "")
        self.assertEqual(self.p1.get_field("maxhealth"), 320)
        self.assertEqual(len(self.gsc.thread_intents), threads_before)

        # Lose only the multiplier: it comes back once, as 2x (320), never 4x (640).
        self.p1.get_field("bz_hp_mult_mods").set_item("bz_class_titan", UNDEFINED)
        self.gsc.call(BZ_HOOKS_MOD, "bz_recompute_player_max_health", self.p1)
        self.assertEqual(self.p1.get_field("maxhealth"), 160)
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_reassert", self.p1), "titan_health")
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_reassert", self.p1), "")
        self.assertEqual(self.p1.get_field("maxhealth"), 320)
        self.assertEqual(len(self.gsc.thread_intents), threads_before, "a health repair restarts no loop")

    def test_a_re_apply_restarts_each_loop_exactly_once(self) -> None:
        self.enable()
        for cls, loops in CLASS_LOOPS.items():
            with self.subTest(cls=cls):
                self.buy(self.p1, cls)
                before = len(self.started(self.p1))
                changes = self.class_changes(self.p1)
                self.gsc.call(CLASSES, "bz_class_apply", self.p1, cls)
                new = self.started(self.p1)[before:]
                self.assertEqual(sorted(new), sorted(loops))
                # The old copies end on this notify before the new ones start.
                self.assertEqual(self.class_changes(self.p1), changes + 1)

    def test_no_class_means_nothing_to_reassert(self) -> None:
        self.enable()
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_reassert", self.p1), "")
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_watchdog_tick", self.p1), "")
        self.assertEqual(self.events("CLASS_REASSERTED"), [])


class TestLoopHeartbeats(ClassPersistenceCase):
    def test_apply_grace_then_a_silent_loop_is_restarted(self) -> None:
        self.enable()
        for cls in ("medic", "titan", "assassin"):
            with self.subTest(cls=cls):
                self.gsc.sim_time_ms += 10000
                self.buy(self.p1, cls)
                applied = self.gsc.sim_time_ms
                # No beat yet (threads are not run here): the 3 s grace after apply covers it.
                self.gsc.sim_time_ms = applied + STALE_MS
                self.assertEqual(self.gsc.call(CLASSES, "bz_class_reassert", self.p1), "")

                # Both loops beat; the second then goes silent (a runtime error ended its thread).
                first, second = BEAT_NAMES[cls]
                beats = self.p1.get_field("bz_class_beats")
                beats.set_item(first, applied + STALE_MS + 2900)
                beats.set_item(second, applied + 500)
                self.gsc.sim_time_ms = applied + STALE_MS + 3000
                before = len(self.started(self.p1))
                self.assertEqual(self.gsc.call(CLASSES, "bz_class_reassert", self.p1), f"loop_{second}")
                self.assertEqual(sorted(self.started(self.p1)[before:]), sorted(CLASS_LOOPS[cls]))
                self.assertIn(f"BZ_EVENT|CLASS_REASSERTED|player=PlayerOne;class={cls};reason=loop_{second}",
                              self.gsc.emitted_events)
                # Re-applied: fresh grace, no immediate second restart.
                self.assertEqual(self.gsc.call(CLASSES, "bz_class_reassert", self.p1), "")

    def test_a_loop_that_keeps_dying_is_restarted_at_most_three_times_a_minute(self) -> None:
        """A loop that errors on every pass must not reset the Titan timer every 3.5 s forever."""
        self.enable()
        self.buy(self.p1, "titan")
        restarts = 0
        for _ in range(6):
            # Only the stance loop beats; the aggro loop dies right after each restart.
            self.gsc.sim_time_ms += 3500
            self.p1.get_field("bz_class_beats").set_item("titan_stance", self.gsc.sim_time_ms)
            if self.gsc.call(CLASSES, "bz_class_reassert", self.p1) == "loop_titan_aggro":
                restarts += 1
        self.assertEqual(restarts, 3)
        self.assertEqual(self.events("CLASS_LOOP_GIVEUP"),
                         ["BZ_EVENT|CLASS_LOOP_GIVEUP|player=PlayerOne;class=titan;loop=titan_aggro;restarts=3"])

        # A minute after the first restart the budget is back.
        self.gsc.sim_time_ms += 60000
        self.p1.get_field("bz_class_beats").set_item("titan_stance", self.gsc.sim_time_ms)
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_reassert", self.p1), "loop_titan_aggro")

    def test_a_given_up_loop_does_not_hide_another_dead_loop(self) -> None:
        self.enable()
        self.buy(self.p1, "titan")
        for _ in range(4):
            self.gsc.sim_time_ms += 3500
            self.p1.get_field("bz_class_beats").set_item("titan_stance", self.gsc.sim_time_ms)
            self.gsc.call(CLASSES, "bz_class_reassert", self.p1)
        # Now the stance loop dies too: it still gets its own restarts.
        self.gsc.sim_time_ms += 3500
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_reassert", self.p1), "loop_titan_stance")

    def test_broker_has_no_loop_to_watch(self) -> None:
        self.enable()
        self.buy(self.p1, "broker")
        self.gsc.sim_time_ms += 60000
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_reassert", self.p1), "")

    def run_medic_loop_for(self, duration_ms: int) -> list[int]:
        """Run one copy of the real loop up to a simulated class change or test boundary."""
        stop_at = self.gsc.sim_time_ms + duration_ms

        class Stop(Exception):
            pass

        beats: list[int] = []

        def drive(receiver, name, args):
            if name != "wait":
                return
            beats.append(int(self.p1.get_field("bz_class_beats")["medic_regen"]))
            if self.gsc.sim_time_ms >= stop_at:
                raise Stop
            self.gsc.sim_time_ms += round(float(args[0]) * 1000)

        self.gsc.async_driver = drive
        try:
            with self.assertRaises(Stop):
                self.gsc.call_on(self.p1, CLASSES, "bz_medic_ammo_regen_loop")
        finally:
            self.gsc.async_driver = None
        self.assertEqual(self.gsc.sim_time_ms, stop_at)
        return beats

    def test_medic_regen_still_ticks_once_per_23_seconds_in_half_second_slices(self) -> None:
        self.enable()
        self.buy(self.p1, "medic")
        beats = self.run_medic_loop_for(47000)
        self.assertEqual(len(self.events("MEDIC_AMMO_REGEN")), 2, "47 s of loop: ticks at 23 s and 46 s")
        self.assertEqual(self.p1.ammo_stock["thompson"], 80)
        gaps = {b - a for a, b in zip(beats, beats[1:])}
        self.assertEqual(gaps, {500}, "a heartbeat every half second")

    def test_repairing_stale_revive_watch_preserves_medic_and_ally_regen(self) -> None:
        self.enable()
        self.buy(self.p1, "medic")
        self.run_medic_loop_for(22000)
        # Only the regen loop has been beating. The watchdog replaces both threads.
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_watchdog_tick", self.p1), "loop_medic_revive")
        self.run_medic_loop_for(24000)
        self.assertEqual([e.split(";t=")[1] for e in self.events("MEDIC_AMMO_REGEN")], ["33000", "56000"])
        self.assertEqual(self.p1.ammo_stock["thompson"], 80)
        self.assertEqual(self.p2.ammo_stock["thompson"], 50)

    def test_medic_revive_preserves_progress_but_skips_a_tick_while_downed(self) -> None:
        self.enable()
        self.buy(self.p1, "medic")
        self.down(self.p1)
        self.run_medic_loop_for(25000)
        self.assertEqual(self.events("MEDIC_AMMO_REGEN"), [])
        self.p1.set_field("revivetrigger", UNDEFINED)
        self.p1.set_field("health", 100)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_revived", self.p1, self.p2)
        self.run_medic_loop_for(21000)
        self.assertEqual([e.split(";t=")[1] for e in self.events("MEDIC_AMMO_REGEN")], ["56000"])
        self.assertEqual(self.p1.ammo_stock["thompson"], 60)
        self.assertEqual(self.p2.ammo_stock["thompson"], 45)

    def test_swapping_away_and_buying_medic_again_starts_a_fresh_interval(self) -> None:
        self.enable()
        self.buy(self.p1, "medic")
        self.run_medic_loop_for(22000)
        self.buy(self.p1, "broker")
        self.buy(self.p1, "medic")
        self.run_medic_loop_for(23000)
        self.assertEqual([e.split(";t=")[1] for e in self.events("MEDIC_AMMO_REGEN")], ["55000"])


class TestWatchdog(ClassPersistenceCase):
    def test_watchdog_leaves_downed_spectating_and_intermission_players_alone(self) -> None:
        self.enable()
        self.buy(self.p1, "titan")
        self.down(self.p1)
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_watchdog_tick", self.p1), "")
        self.assertTrue(self.p1.get_field("bz_is_downed"))

        self.p1.set_field("revivetrigger", UNDEFINED)
        self.p1.set_field("sessionstate", "spectator")
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_watchdog_tick", self.p1), "")
        self.p1.set_field("sessionstate", "playing")
        self.gsc.level.set_field("intermission", True)
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_watchdog_tick", self.p1), "")

    def test_watchdog_clears_a_stale_downed_flag_and_the_titan_passives_come_back(self) -> None:
        self.enable()
        self.buy(self.p1, "titan")
        self.beat_all(self.p1, "titan", self.gsc.sim_time_ms)
        self.down(self.p1)
        # Up again by a path that fired neither player_revived nor spawned_player.
        self.p1.set_field("revivetrigger", UNDEFINED)
        self.p1.set_field("health", 200)
        self.p1.set_field("maxhealth", 200)
        self.p1.stance = "crouch"
        self.assertFalse(self.gsc.call(CLASSES, "bz_titan_update_stance_state", self.p1))

        self.assertEqual(self.gsc.call(CLASSES, "bz_class_watchdog_tick", self.p1), "stale_downed")
        self.assertFalse(self.p1.get_field("bz_is_downed"))
        self.assertTrue(self.gsc.call(CLASSES, "bz_titan_update_stance_state", self.p1))
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_watchdog_tick", self.p1), "")

    def test_watchdog_applies_a_class_that_was_set_but_never_applied(self) -> None:
        self.enable()
        self.p1.set_field("bz_class", "assassin")
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_watchdog_tick", self.p1), "not_applied")
        self.assertEqual(self.p1.get_field("bz_active_class_applied"), "assassin")
        self.assertEqual(sorted(self.started(self.p1)), sorted(CLASS_LOOPS["assassin"]) + ["bz_class_watchdog_loop"])
        self.assertIsNot(self.p1.get_field("bz_class_icon_hud"), UNDEFINED)

    def test_connect_starts_one_watchdog_per_player(self) -> None:
        self.enable()
        self.gsc.call(CLASSES, "bz_classes_on_player_connect", self.p1)
        self.gsc.call(CLASSES, "bz_classes_on_player_connect", self.p1)
        self.assertEqual(self.started(self.p1).count("bz_class_watchdog_loop"), 1)

    def test_classic_mode_runs_no_watchdog_and_writes_no_ledger(self) -> None:
        self.dvars.set("bz_enabled", "0")
        self.dvars.set("bz_classes_enabled", "1")
        self.gsc.call(CLASSES, "bz_classes_register")
        self.gsc.call(BZ_HOOKS_MOD, "bz_init")
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_connect", self.p1)
        self.assertEqual(self.started(self.p1), [])
        self.assertIs(self.gsc.level.get_field("bz_laststand_fn"), UNDEFINED)
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_watchdog_tick", self.p1), "")
        self.assertFalse(self.gsc.call(CLASSES, "bz_class_ledger_record", self.p1, "titan"))
        self.assertEqual(self.gsc.emitted_events, [])


class TestDeathLikeEvents(ClassPersistenceCase):
    def test_class_survives_down_bleed_out_and_respawn_with_abilities_re_applied(self) -> None:
        self.enable()
        for cls in ("medic", "titan", "assassin", "broker"):
            with self.subTest(cls=cls):
                self.p1.set_field("revivetrigger", UNDEFINED)
                self.p1.set_field("sessionstate", "playing")
                self.p1.set_field("health", 100)
                self.buy(self.p1, cls)
                self.down(self.p1)
                self.assertEqual(self.gsc.call(STATE, "bz_state_get_class", self.p1), cls)

                # Stock bleed-out (spawnSpectator) calls no Base Zombies hook; the Class must still be there.
                self.p1.set_field("revivetrigger", UNDEFINED)
                self.p1.set_field("sessionstate", "spectator")
                self.p1.set_field("maxhealth", 1)
                self.assertEqual(self.gsc.call(STATE, "bz_state_get_class", self.p1), cls)

                # Next round: spectator_respawn() -> RevivePlayer() -> notify spawned_player.
                self.p1.set_field("sessionstate", "playing")
                self.p1.set_field("health", 100)
                self.p1.set_field("maxhealth", 100)
                before = len(self.started(self.p1))
                self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_spawned", self.p1)
                self.assertEqual(self.p1.get_field("bz_active_class_applied"), cls)
                self.assertFalse(self.p1.get_field("bz_is_downed"))
                self.assertEqual(sorted(self.started(self.p1)[before:]), sorted(CLASS_LOOPS[cls]))
                self.assertEqual(self.p1.get_field("maxhealth"), 200 if cls == "titan" else 100)
                if cls == "titan":
                    self.assertEqual(self.p1.get_field("threatbias"), 500)
                else:
                    self.assertIn(self.p1.get_field("threatbias"), (UNDEFINED, 0))
                self.assertEqual(self.gsc.call(BZ_HOOKS_MOD, "bz_get_revive_time", self.p1, 3.0),
                                 1.5 if cls == "medic" else 3.0)

    def test_down_turns_off_the_titan_2x_readout(self) -> None:
        self.enable(perks=False)
        self.buy(self.p1, "titan")
        self.p1.stance = "crouch"
        self.assertTrue(self.gsc.call(CLASSES, "bz_titan_update_stance_state", self.p1))
        hud = self.p1.get_field("bz_class_hud")
        self.assertEqual(hud.get_field("alpha"), 0.92)
        self.down(self.p1)
        self.assertEqual(hud.get_field("alpha"), 0)
        self.assertFalse(self.gsc.call(CLASSES, "bz_titan_update_stance_state", self.p1))
        self.assertEqual(self.p1.get_field("bz_titan_dmg_mult"), 1.0)
        self.p1.set_field("revivetrigger", UNDEFINED)
        self.p1.set_field("health", 200)
        self.gsc.call(CLASSES, "bz_classes_on_revive_settled", self.p1)
        self.assertTrue(self.gsc.call(CLASSES, "bz_titan_update_stance_state", self.p1))
        self.assertEqual(hud.get_field("alpha"), 0.92)

    def test_stage_transition_restore_applies_the_carried_class(self) -> None:
        """Gauntlet arrival: the bridge sets the Class from the Run ledger and applies it once."""
        self.enable(gauntlet=True)
        self.dvars.set("gauntlet_bz_perm", "g_1001=titan|-|knife")
        self.p1.set_field("guid", "1001")
        self.gsc.call("maps\\_bz_gauntlet_bridge", "restore_player_bz_state", self.p1, "nazi_zombie_asylum")
        self.assertEqual(self.p1.get_field("bz_active_class_applied"), "titan")
        self.assertEqual(self.p1.get_field("maxhealth"), 200)
        self.beat_all(self.p1, "titan", self.gsc.sim_time_ms)
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_watchdog_tick", self.p1), "")


class TestEnhancedRejoinLedger(ClassPersistenceCase):
    def rejoin(self, name: str) -> ClassFakeEntity:
        """The dropped player's entity is gone; the rejoining one is new (no fields) with the same name."""
        self.gsc.call(CLASSES, "bz_class_on_disconnect", self.p1)
        self.gsc.players.remove(self.p1)
        back = ClassFakeEntity(name, ent_num=0, origin=(0, 0, 64))
        back.set_field("score", 500)
        back.set_field("sessionstate", "playing")
        back.set_field("playername", name)
        self.gsc.players.append(back)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_connect", back)
        return back

    def test_a_player_who_drops_and_rejoins_the_same_game_keeps_the_class_without_paying(self) -> None:
        self.enable()
        self.p1.set_field("playername", "PlayerOne")
        self.buy(self.p1, "broker")
        self.buy(self.p1, "titan")  # a swap updates the ledger
        back = self.rejoin("PlayerOne")
        self.assertEqual(self.gsc.call(STATE, "bz_state_get_class", back), "titan")
        self.assertIn("BZ_EVENT|CLASS_RESTORED|player=PlayerOne;class=titan;source=rejoin", self.gsc.emitted_events)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_spawned", back)
        self.assertEqual(back.get_field("bz_active_class_applied"), "titan")
        self.assertEqual(back.get_field("maxhealth"), 200)
        self.assertEqual(back.get_field("score"), 500)

    def test_someone_else_joining_mid_game_gets_no_class(self) -> None:
        self.enable()
        self.p1.set_field("playername", "PlayerOne")
        self.buy(self.p1, "titan")
        stranger = ClassFakeEntity("Latecomer", ent_num=2)
        stranger.set_field("playername", "Latecomer")
        self.gsc.players.append(stranger)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_connect", stranger)
        self.assertEqual(self.gsc.call(STATE, "bz_state_get_class", stranger), "")
        self.assertEqual(self.events("CLASS_RESTORED"), [])

    def test_a_namesake_joining_while_the_owner_is_still_in_gets_no_class(self) -> None:
        """No GUID (System Link): a second client named like the host must not inherit his Class."""
        self.enable()
        self.p1.set_field("playername", "Player")
        self.buy(self.p1, "titan")
        namesake = ClassFakeEntity("Player", ent_num=2)
        namesake.set_field("playername", "Player")
        self.gsc.players.append(namesake)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_connect", namesake)
        self.assertEqual(self.gsc.call(STATE, "bz_state_get_class", namesake), "")
        self.assertEqual(self.events("CLASS_RESTORED"), [])

    def test_a_shared_bad_guid_is_not_an_identity(self) -> None:
        """Clients that all report guid -1 fall back to their names, so nobody inherits by guid."""
        self.enable()
        self.p1.set_field("playername", "PlayerOne")
        self.p1.set_field("guid", "-1")
        self.buy(self.p1, "titan")
        self.gsc.call(CLASSES, "bz_class_on_disconnect", self.p1)
        self.gsc.players.remove(self.p1)
        other = ClassFakeEntity("Latecomer", ent_num=2)
        other.set_field("playername", "Latecomer")
        other.set_field("guid", "-1")
        self.gsc.players.append(other)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_connect", other)
        self.assertEqual(self.gsc.call(STATE, "bz_state_get_class", other), "")
        self.assertEqual(self.gsc.call(CLASSES, "bz_class_ledger_key", other), "n_latecomer")

    def test_the_rejoin_grant_is_used_once(self) -> None:
        self.enable()
        self.p1.set_field("playername", "PlayerOne")
        self.buy(self.p1, "titan")
        back = self.rejoin("PlayerOne")
        self.assertEqual(self.gsc.call(STATE, "bz_state_get_class", back), "titan")
        # A second entity under the same name, while the first rejoiner is still in, gets nothing.
        twin = ClassFakeEntity("PlayerOne", ent_num=3)
        twin.set_field("playername", "PlayerOne")
        self.gsc.players.append(twin)
        self.gsc.call(BZ_HOOKS_MOD, "bz_on_player_connect", twin)
        self.assertEqual(self.gsc.call(STATE, "bz_state_get_class", twin), "")
        self.assertEqual(len(self.events("CLASS_RESTORED")), 1)

    def test_gauntlet_leaves_rejoin_to_its_run_ledger(self) -> None:
        self.enable(gauntlet=True)
        self.p1.set_field("playername", "PlayerOne")
        self.buy(self.p1, "titan")
        self.assertIs(self.gsc.level.get_field("bz_class_ledger"), UNDEFINED)
        back = self.rejoin("PlayerOne")
        self.assertEqual(self.gsc.call(STATE, "bz_state_get_class", back), "")


if __name__ == "__main__":
    unittest.main()
