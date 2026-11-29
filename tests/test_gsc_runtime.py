"""Tests for the WaW 1.7 GSC subset evaluator itself and WaW 1.7 syntax guards."""

from __future__ import annotations

from pathlib import Path
import unittest

from tests.waw_sim import AsyncNotSimulated, BuiltinRegistry, FakeEntity, GscRuntime, GscSyntaxError, tokenize

MOD_ROOT = Path(__file__).resolve().parent.parent / "mod"


class TestGscRuntimeCompliance(unittest.TestCase):
    def test_rejects_non_waw17_foreach_syntax(self) -> None:
        with self.assertRaises(GscSyntaxError):
            tokenize("foo( arr ) { foreach ( x in arr ) { } }")

    def test_strict_async_and_explicit_legacy_noops(self) -> None:
        source = """
            timed() { wait(0.1); return 1; }
            stock_wait() { wait 0.1; return 1; }
            frame() { waitframe; return 1; }
            event() { level waittill("ready"); return 1; }
            match() { self waittillmatch("command", "special"); return 1; }
            end() { self endon("disconnect"); return 1; }
        """
        strict = GscRuntime(MOD_ROOT)
        legacy = GscRuntime(MOD_ROOT, legacy_noop_async=True)
        for runtime in (strict, legacy):
            runtime.load_source_module("sync", source)
        for name, primitive in (
            ("timed", "wait"), ("stock_wait", "wait"), ("frame", "waitframe"),
            ("event", "waittill"), ("match", "waittillmatch"), ("end", "endon"),
        ):
            with self.subTest(name=name):
                with self.assertRaisesRegex(AsyncNotSimulated, rf"\b{primitive}\b"):
                    strict.call("sync", name)
                self.assertEqual(legacy.call("sync", name), 1)

    def test_thread_and_notify_record_receiver_and_arguments(self) -> None:
        runtime = GscRuntime(MOD_ROOT)
        runtime.load_source_module("sync", """
            run(who) {
                thread child("implicit");
                who thread child("explicit", 2);
                who thread [[::child]]("indirect");
                who notify("done", 3, "payload");
                return 42;
            }
            child(tag) { self endon("disconnect"); }
        """)
        player = FakeEntity()
        self.assertEqual(runtime.call("sync", "run", player), 42)
        implicit, explicit, indirect = runtime.thread_intents
        self.assertEqual(implicit, (runtime.level, "sync::child", ["implicit"]))
        self.assertEqual(explicit, (player, "child", ["explicit", 2]))
        self.assertIs(indirect[0], player)
        self.assertIn("child", indirect[1])
        self.assertEqual(indirect[2], ["indirect"])
        self.assertEqual(runtime.notify_intents, [(player, ("done", 3, "payload"))])

    def test_builtin_registries_compose_and_fall_back_to_engine_builtins(self) -> None:
        def points(runtime, name, args, line):
            return (True, 25) if name == "points" else (False, None)

        def rank(runtime, receiver, name, args, line):
            return (True, 5) if name == "rank" else (False, None)

        runtime = GscRuntime(MOD_ROOT, registries=(BuiltinRegistry(functions=points), BuiltinRegistry(methods=rank)))
        runtime.load_source_module("sync", 'run() { return Points() + self Rank() + Int("10"); }')
        self.assertEqual(runtime.call("sync", "run"), 40)

    def test_gauntlet_rules_and_state_parse_as_valid_waw17_gsc(self) -> None:
        runtime = GscRuntime(MOD_ROOT)
        rules_funcs = runtime.load_module("maps\\_gauntlet_rules")
        state_funcs = runtime.load_module("maps\\_gauntlet_state")

        self.assertIn("get_next_stage_state", rules_funcs)
        self.assertIn("calculate_zombie_health", rules_funcs)
        self.assertIn("init_fresh_run", state_funcs)
        self.assertIn("resolve_player_starting_points", state_funcs)
        self.assertIn("clear_run_state", state_funcs)


if __name__ == "__main__":
    unittest.main()
