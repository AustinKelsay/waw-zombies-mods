"""WaW 1.7 concurrency checks on tracked maps and stock lifecycle injections."""

from pathlib import Path
import unittest

from tests.test_bz_hooks_and_build import SYNTHETIC_ZOMBIEMODE_FULL

from build_mod import inject_map_hooks, inject_zombiemode_hooks
from tests.waw_sim import GscSyntaxError, parse_source
from tests.waw_sim.lints import call_name, event_name, lint_concurrency, walk
from tests.waw_sim.parser import MethodCallExpr

MOD_MAPS = Path(__file__).resolve().parent.parent / "mod" / "maps"

# These notifications intentionally cancel other threads. Each site's caller
# continues without holding the matching endon. Keep exceptions site-specific.
OTHER_THREAD_NOTIFIES = {
    ("maps/_bz_stations", "bz_stations_drift", "bz_vent"),  # Cancel the prior drift before registering this one's endon.
    ("maps/_bz_stations", "bz_stations_supply", "bz_mains"),  # Stop an ambient stroke before seating the powered indicator.
    ("maps/_bz_stations", "bz_stations_offer", "bz_signal"),  # Replace the idle lamp driver on approach.
    ("maps/_bz_stations", "bz_stations_signal", "bz_signal"),  # Cancel an idle or response child before starting its replacement.
    ("maps/_bz_classes", "bz_class_apply", "bz_class_changed"),  # Replace prior class watchers.
    ("maps/_bz_hooks", "bz_apply_player_fov", "bz_apply_player_fov"),  # Replace an earlier FOV thread; own endon is registered after the notify.
    ("maps/_bz_companions", "bz_companions_remove_at", "bz_companion_removed"),  # Cancel the companion's think thread before deletion.
    ("maps/_bz_elem_stock", "bz_flame_start_burn_dot", "bz_flame_dot_restart"),  # Replace the zombie's previous DOT thread.
    ("maps/_gauntlet_mode", "run_prep_phase", "gauntlet_prep_phase_done"),  # Cancel the child HUD cleanup watcher.
    ("maps/_gauntlet_mode", "on_round_completed", "gauntlet_stage_clear"),  # Stock round_think signals Gauntlet child watchers.
}


class TestWawConcurrencyLints(unittest.TestCase):
    def test_tracked_maps_and_injected_lifecycle_pass(self) -> None:
        modules = {
            f"maps/{path.stem}": parse_source(path.read_text(encoding="latin1"), str(path))
            for path in sorted(MOD_MAPS.glob("*.gsc"))
        }
        map_name = "nazi_zombie_factory"
        stock_map = b"main()\n{\n\tmaps\\_zombiemode::main();\n}\n"
        patched_map = inject_map_hooks(stock_map, map_name)
        patched_mode = inject_zombiemode_hooks(SYNTHETIC_ZOMBIEMODE_FULL, map_name)
        modules[f"maps/{map_name}"] = parse_source(patched_map.decode("latin1"))
        modules["maps/_zombiemode_lifecycle_fixture"] = parse_source(patched_mode.decode("latin1"))

        violations = []
        allowed = set()
        for finding in lint_concurrency(modules):
            site = (finding.module, finding.function, finding.event)
            if finding.rule == "nonterminal-notify" and site in OTHER_THREAD_NOTIFIES and site not in allowed:
                allowed.add(site)
            else:
                violations.append(str(finding))
        self.assertEqual(violations, [])
        self.assertEqual(allowed, OTHER_THREAD_NOTIFIES, "Remove obsolete notify exceptions")

    def test_only_child_threads_can_receive_station_power_and_lamp_cancellations(self) -> None:
        # A synchronous call would bind endon to the caller too. Check the
        # receivers as well as the specific notify sites allowed above.
        functions = parse_source((MOD_MAPS / "_bz_stations.gsc").read_text(encoding="latin1"))
        receivers = {
            "bz_mains": {"bz_stations_contact", "bz_stations_pressure_band"},
            "bz_signal": {"bz_stations_idle_pilot", "bz_stations_welcome", "bz_stations_response"},
        }
        children = set().union(*receivers.values())
        guards = {event: set() for event in receivers}
        started = set()
        for name, function in functions.items():
            for node in walk(function.body):
                target = call_name(node)
                if target == "endon" and event_name(node) in guards:
                    guards[event_name(node)].add(name)
                self.assertNotIn(target, children, f"{name} calls {target} synchronously")
                if isinstance(node, MethodCallExpr) and node.threaded and node.method_name in children:
                    started.add(node.method_name)
        self.assertEqual(guards, receivers)
        self.assertEqual(started, children)

    def test_foreach_is_rejected_as_syntax_but_allowed_in_comments_and_strings(self) -> None:
        parse_source('run() { /* foreach */ PrintLn("foreach"); }')
        with self.assertRaisesRegex(GscSyntaxError, "(?i)foreach"):
            parse_source("run() { FoReAcH (item in array) {} }")

    def test_transitive_lifecycle_calls_and_thread_boundaries(self) -> None:
        modules = {
            "maps/stock": parse_source(r"""
                main() { maps\hooks::outer(); }
                round_start() { level thread maps\hooks::child(); }
                round_think() { level thread maps\hooks::child(maps\hooks::thread_arg()); }
            """),
            "maps/hooks": parse_source("""
                outer() { self helper(); level thread [[::child]](); }
                helper() { outer(); self endon("disconnect"); }
                child() { self endon("disconnect"); }
                thread_arg() { level endon("end_game"); return 0; }
            """),
        }
        self.assertEqual(
            [(f.rule, f.function) for f in lint_concurrency(modules)],
            [("lifecycle-endon", "helper"), ("lifecycle-endon", "thread_arg")],
        )

    def test_notify_requires_tail_position_on_the_taken_branch(self) -> None:
        source = """
            listener() { level endon("done"); }
            skipped(flag) { if (flag) { level notify("done"); } cleanup(); }
            dirty() { level notify("done"); return cleanup(); }
            repeats() { for (;;) { level notify("done"); } }
            guarded(flag) { if (flag) { level notify("done"); return false; } cleanup(); }
            tail(flag) { if (flag) level notify("done"); else cleanup(); return true; }
            unregistered() { level notify("other"); cleanup(); }
        """
        self.assertEqual(
            [(f.rule, f.function, f.event) for f in lint_concurrency({"maps/demo": parse_source(source)})],
            [("nonterminal-notify", name, "done") for name in ("skipped", "dirty", "repeats")],
        )

    def test_wait_loop_requires_guards_on_every_reaching_path(self) -> None:
        source = """
            player_ok() {
                SELF endon("disconnect");
                level endon("end_game");
                for (;;) { self waittill("weapon_change"); }
            }
            level_ok(active) {
                if (!active) return;
                level endon("end_game");
                while (true) { level waittill("connecting", player); }
            }
            wrong_receiver() {
                other endon("disconnect");
                level endon("end_game");
                while (1) { self waittillmatch("command", "special"); }
            }
            one_branch(flag) {
                if (flag) level endon("end_game");
                for (;;) { level waittill("connecting", player); }
            }
            late_guard() {
                self endon("disconnect");
                for (;true;) { self waittill("weapon_change"); level endon("end_game"); }
            }
            finite() { for (i = 0; i < 3; i++) level waittill("sample"); }
        """
        self.assertEqual(
            [(f.rule, f.function, f.detail) for f in lint_concurrency({"maps/demo": parse_source(source)})],
            [
                ("unguarded-wait-loop", "wrong_receiver", 'missing self endon("disconnect") before wait'),
                ("unguarded-wait-loop", "one_branch", 'missing level endon("end_game") before wait'),
                ("unguarded-wait-loop", "late_guard", 'missing level endon("end_game") before wait'),
            ],
        )
