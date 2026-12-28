"""Offline boundaries for the opt-in solo visual player. No live provider calls."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import run_finite_survival as pilot
from waw_harness.input import GameWindow
from waw_harness.logtail import LogTail


class FiniteSurvivalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.engine = Mock(tail=LogTail(None))
        self.controls = Mock(log=[])
        self.controls.find_game_window.return_value = GameWindow(1, "CoDWaW", (0, 0), (1280, 720))
        self.player = pilot.Player(self.engine, self.controls, self.out, 5, 60)
        self.action = dict(seen="pillar on right", turn=-25, pitch=6, move="right", action="knife")

    def test_only_the_expected_menu_row_can_be_clicked(self):
        self.assertEqual(pilot.parse_choice('{"select":"solo"}', "solo"), {"select": "solo"})
        for raw in ('{"select":"gauntlet"}', '{"select":"quit"}', '{"select":"solo","x":50}', 'null'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                pilot.parse_choice(raw, "solo")

    def test_only_bounded_game_controls(self):
        self.assertEqual(pilot.parse_choice(json.dumps(self.action)), self.action)
        for invalid in (dict(turn=91), dict(pitch=-13), dict(pitch=True), dict(turn=1.1),
                        dict(action="console"), dict(move=[]), dict(key="Escape")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                pilot.parse_choice(json.dumps({**self.action, **invalid}))

    def test_pi_request_is_scoped_to_a_frame(self):
        with patch.object(pilot.subprocess, "run", return_value=Mock(stdout="{}")) as call:
            pilot.ask(self.out / "001.png", "play")
        cmd = call.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--model")+1], "finite/mistral-5-nano")
        self.assertEqual(cmd[-2:], ["@" + str(self.out / "001.png"), "play"])
        for flag in ("--no-context-files", "--no-tools", "--no-mcp", "--no-session", "--no-extensions"):
            self.assertIn(flag, cmd)

    def test_no_more_knife_presses_after_wipe(self):
        self.player.knife_until = float("inf")
        self.engine.tail.feed("dvar set gauntlet_event GAUNTLET_EVENT|RUN_WIPE|run_id=run_1\n")
        with self.assertRaises(pilot.Wipe):
            self.player.tick()
        self.controls.press.assert_not_called()

    def test_lost_focus_cancels_queued_input(self):
        self.controls.is_focused.return_value = False
        with self.assertRaisesRegex(RuntimeError, "focus"):
            self.player.act(self.action)
        self.controls.move_relative.assert_not_called()

    def test_time_and_call_caps_prevent_inference(self):
        self.player.seconds = 0
        pool = Mock()
        with self.assertRaisesRegex(RuntimeError, "time limit"):
            self.player.choose(pool)
        self.player.seconds = 60
        self.player.limit = 0
        with self.assertRaisesRegex(RuntimeError, "decision limit"):
            self.player.choose(pool)
        pool.submit.assert_not_called()

    @patch.object(pilot.time, "sleep")
    def test_wipe_needs_matching_run_and_gameplay(self, _sleep):
        self.player.play = Mock(side_effect=pilot.Wipe)
        self.player.snap = Mock()
        self.engine.tail.feed("dvar set gauntlet_event GAUNTLET_EVENT|RUN_WIPE|run_id=run_1\n")
        self.player.run_id = "run_1"
        self.assertFalse(self.player.run())
        self.player.history.append(dict(turn=0, pitch=0, action="idle", move="still"))
        self.assertFalse(self.player.run())
        self.player.history.append(self.action)
        self.player.run_id = "different"
        self.assertFalse(self.player.run())
        self.player.run_id = "run_1"
        self.assertTrue(self.player.run())
        self.controls.release_all.assert_called()

    def test_cancel_only_before_solo(self):
        self.assertEqual(pilot.parse_choice('{"select":"cancel"}', "solo"), {"select": "cancel"})
        with self.assertRaises(ValueError):
            pilot.parse_choice('{"select":"cancel"}', "nacht")

    def test_no_input_during_stage_transition(self):
        self.player.run_id = "run_1"
        self.engine.tail.feed("dvar set gauntlet_event GAUNTLET_EVENT|STAGE_CLEAR|next_stage=2\n")
        with self.assertRaises(pilot.StageClear):
            self.player.act(self.action)
        self.controls.move_relative.assert_not_called()

    def test_wrong_mode_fails_before_play(self):
        self.engine.tail.feed(
            "dvar set gauntlet_event GAUNTLET_EVENT|STAGE_INIT|roguelite=1;run_id=run_1\n"
            "dvar set bz_event BZ_EVENT|ROUND_START|round=1;players=1\n"
        )
        with self.assertRaisesRegex(RuntimeError, "mode"):
            self.player.wait_for_stage()
        self.controls.key_down.assert_not_called()

    def test_releases_on_early_stop_during_movement(self):
        self.player.tick = Mock(side_effect=pilot.Wipe)
        with self.assertRaises(pilot.Wipe):
            self.player.act({**self.action, "turn": 0, "pitch": 0})
        self.controls.key_down.assert_called_once_with("d")
        self.controls.release_all.assert_called_once()

    @patch.object(pilot.time, "sleep")
    def test_no_fallback_clicks_on_invalid_output(self, _sleep):
        self.player.snap = Mock(return_value=self.out / "frame.png")
        pool = Mock()
        pool.submit.return_value.result.return_value = '{"select":"nacht"}'
        with self.assertRaisesRegex(RuntimeError, "unsuccessful"):
            self.player.play(pool)
        self.assertEqual(pool.submit.call_count, 3)
        self.controls.click.assert_not_called()
        self.controls.press.assert_not_called()

    @patch.object(pilot.time, "sleep")
    @patch.object(pilot, "wait_rendered")
    def test_continuation_needs_new_stage_same_run(self, wait, _sleep):
        self.engine.tail.feed(
            "dvar set gauntlet_event GAUNTLET_EVENT|STAGE_INIT|roguelite=0;run_id=run_1;stage=1;"
            "map=nazi_zombie_prototype;start_round=1\n"
            "dvar set bz_event BZ_EVENT|ROUND_START|round=1;players=1\n"
        )
        self.player.wait_for_stage()
        self.assertEqual(self.player.run_id, "run_1")
        self.player.stage_cursor = self.engine.tail.cursor()
        self.engine.tail.feed(
            "dvar set gauntlet_event GAUNTLET_EVENT|STAGE_INIT|roguelite=0;run_id=run_2;stage=2\n"
            "dvar set bz_event BZ_EVENT|ROUND_START|round=7;players=1\n"
        )
        with self.assertRaisesRegex(RuntimeError, "run changed"):
            self.player.wait_for_stage()
        wait.assert_called_once()

    @patch.object(pilot, "resize")
    def test_assisted_wipe_discards_outstanding_request(self, resize):
        resize.return_value = self.out / "001.jpg"
        self.player.snap = Mock()
        self.player.reflex = Mock(order=None)
        self.player.reflex.tick.side_effect = pilot.Wipe
        pool = Mock()
        future = pool.submit.return_value
        future.done.return_value = False
        with self.assertRaises(pilot.Wipe):
            self.player.play_assisted(pool)
        future.cancel.assert_called_once()
        future.result.assert_not_called()
        self.player.reflex.set_order.assert_not_called()
        record = json.loads((self.out / "decisions.jsonl").read_text())
        self.assertEqual(record["discarded"], "interrupted")

    @patch.object(pilot, "resize")
    def test_assisted_order_survives_timeout_until_failure_cap(self, resize):
        resize.return_value = self.out / "frame.jpg"
        self.player.snap = Mock()
        self.player.reflex = Mock(order=None)
        pool = Mock()
        order = dict(goal="center", style="careful")
        pool.submit.return_value.result.side_effect = [
            json.dumps(order), pilot.subprocess.TimeoutExpired("pi", 25), "{}", "invalid"
        ]
        clock = [0]
        self.player.elapsed = lambda: clock[0]
        self.player.reflex.tick.side_effect = lambda: clock.__setitem__(0, clock[0] + 1)
        with self.assertRaisesRegex(RuntimeError, "unsuccessful strategy"):
            self.player.play_assisted(pool)
        self.player.reflex.set_order.assert_called_once_with(order)
        self.assertEqual(self.player.history, [order])
        self.assertEqual(self.player.calls, 4)
        self.assertEqual(clock[0], 18)

    @patch.object(pilot.subprocess, "run")
    def test_timed_out_answer_cannot_be_replayed(self, _resize):
        self.player.snap = Mock(return_value=self.out / "frame.png")
        pool = Mock()
        pool.submit.return_value.result.side_effect = pilot.subprocess.TimeoutExpired("pi", 25)
        with self.assertRaisesRegex(RuntimeError, "unsuccessful"):
            self.player.choose(pool)
        self.assertEqual(self.player.calls, 3)
        self.controls.key_down.assert_not_called()

    @patch.object(pilot, "wait_rendered")
    def test_second_map_needs_load_and_live_round_after_clear(self, wait):
        tail = self.engine.tail
        self.player.snap = Mock()
        tail.feed("Loading fastfile 'nazi_zombie_prototype_load'\n------ Server Initialization ------\n"
                  "GAUNTLET_EVENT|STAGE_INIT|roguelite=0;run_id=x;stage=1;map=nazi_zombie_prototype;start_round=1\n"
                  "BZ_EVENT|ROUND_START|round=1;players=1\n")
        self.player.wait_for_stage()
        tail.feed("GAUNTLET_EVENT|STAGE_CLEAR|stage=1;map=nazi_zombie_prototype;next_stage=2;next_map=nazi_zombie_sumpf\n")
        with self.assertRaises(pilot.StageClear):
            self.player.check()
        self.player.stage_cursor = self.player.clear.offset + 1
        tail.feed("Loading fastfile 'nazi_zombie_sumpf_load'\n------ Server Initialization ------\n"
                  "GAUNTLET_EVENT|STAGE_INIT|roguelite=0;run_id=x;stage=2;map=nazi_zombie_sumpf;start_round=6\n"
                  "BZ_EVENT|ROUND_START|round=6;players=1\n")
        self.player.wait_for_stage()
        self.assertEqual(self.player.stages[-1]["map"], "nazi_zombie_sumpf")
        self.player.snap.assert_called_once_with("arrival-2")
        self.assertEqual(wait.call_count, 2)

    def test_slow_menu_requires_identical_recheck_and_assisted_mode(self):
        menu = self.out / "menu.png"
        menu.write_bytes(b"initial")
        changed = self.out / "changed.png"
        changed.write_bytes(b"changed")
        pool = Mock()
        pool.submit.return_value.result.return_value = '{"select":"solo"}'
        self.player.check = Mock()
        self.player.reflex = Mock()
        self.player.elapsed = Mock(side_effect=[0, 20, 20, 21, 40, 40])
        self.player.snap = Mock(side_effect=[menu, changed, menu, menu])
        self.assertEqual(self.player.choose(pool, "solo"), {"select": "solo"})
        self.assertEqual(pool.submit.call_count, 2)
        records = [json.loads(line) for line in (self.out / "decisions.jsonl").read_text().splitlines()]
        self.assertEqual(records[0]["discarded"], "stale response")
        self.assertTrue(records[1]["unchanged_menu"])

    @patch.object(pilot.subprocess, "run")
    def test_opencode_isolated_image_only_and_rejects_tool_events(self, run):
        with patch.object(pilot.Path, "home", return_value=self.out):
            config = self.out / ".config/opencode/opencode.json"
            config.parent.mkdir(parents=True)
            config.write_text(json.dumps({"mcp": {"fixture": {}}, "provider": {"ignored": {}}}))
            response = json.dumps(dict(type="text", part=dict(text='{"select":"solo"}')))
            run.return_value.stdout = response
            frame = self.out / "001.png"
            self.assertEqual(pilot.ask_opencode(frame, "Play"), '{"select":"solo"}')
            cmd = run.call_args.args[0]
            self.assertEqual(cmd[cmd.index("--model") + 1], "tailnet-spark/mistral-5-nano")
            self.assertEqual(cmd[cmd.index("--file") + 1], str(frame))
            settings = json.loads(run.call_args.kwargs["env"]["OPENCODE_CONFIG_CONTENT"])
            self.assertEqual(settings["permission"], {"*": "deny"})
            self.assertEqual(settings["mcp"], {"fixture": {"enabled": False}})
            self.assertEqual(settings["share"], "disabled")
            self.assertNotIn("provider", settings)
            self.assertFalse(Path(run.call_args.kwargs["cwd"]).exists())
            for kind in ("tool_use", "error"):
                run.return_value.stdout = response + "\n" + json.dumps(dict(type=kind))
                with self.assertRaises(pilot.subprocess.SubprocessError):
                    pilot.ask_opencode(frame, "Play")

    def load_prep(self, next_map="nazi_zombie_asylum", *, roguelite=False):
        if roguelite:
            self.player.mode = "roguelite"
        tail = self.engine.tail
        self.player.snap = Mock()
        tail.feed("Loading fastfile 'nazi_zombie_prototype_load'\n------ Server Initialization ------\n"
                  f"GAUNTLET_EVENT|STAGE_INIT|roguelite={int(roguelite)};run_id=x;stage=1;map=nazi_zombie_prototype;start_round=1\n"
                  "BZ_EVENT|ROUND_START|round=1;players=1\n")
        self.player.wait_for_stage()
        tail.feed(f"GAUNTLET_EVENT|STAGE_CLEAR|stage=1;map=nazi_zombie_prototype;next_stage=2;next_map={next_map}\n")
        with self.assertRaises(pilot.StageClear):
            self.player.check()
        self.player.stage_cursor = self.player.clear.offset + 1
        tail.feed(f"Loading fastfile '{next_map}_load'\n------ Server Initialization ------\n"
                  f"GAUNTLET_EVENT|STAGE_INIT|roguelite={int(roguelite)};run_id=x;stage=2;map={next_map};start_round=6\n"
                  f"GAUNTLET_EVENT|PREP_PHASE_START|cycle=1;stage=2;map={next_map};duration=45\n")
        self.player.reflex = Mock(order={"goal": "thompson", "style": "careful"})
        self.player.reflex.tick.side_effect = pilot.Wipe

    @patch.object(pilot, "wait_rendered")
    @patch.object(pilot, "resize")
    @patch.object(pilot.time, "sleep")
    def test_prep_requests_new_order_but_does_not_act_before_live_round(self, sleep, resize, render):
        self.load_prep()
        resize.return_value = self.out / "041.jpg"
        pool = Mock()
        order = dict(goal="hold", style="aggressive")
        pool.submit.return_value.result.return_value = json.dumps(order)

        def start_round(_):
            pool.submit.assert_called_once()
            self.assertTrue(pool.submit.call_args.args[2].endswith("null"))
            self.assertEqual(len(self.player.stages), 1)
            self.player.reflex.tick.assert_not_called()
            self.player.reflex.set_order.assert_not_called()
            self.controls.press.assert_not_called()
            self.engine.tail.feed("BZ_EVENT|ROUND_START|round=6;players=1\n")

        sleep.side_effect = start_round
        opening = self.player.wait_for_stage(pool)
        self.assertEqual(len(self.player.stages), 2)
        self.player.reflex.set_order.assert_not_called()
        with self.assertRaises(pilot.Wipe):
            self.player.play_assisted(pool, opening)
        self.player.reflex.set_order.assert_called_once_with(order)
        pool.submit.assert_called_once()
        self.assertEqual(self.player.calls, 1)
        self.assertEqual(json.loads((self.out / "decisions.jsonl").read_text())["phase"], "prep")

    @patch.object(pilot, "wait_rendered")
    @patch.object(pilot, "resize")
    @patch.object(pilot.time, "sleep")
    def test_wrong_round_discards_prep_order(self, sleep, resize, render):
        self.load_prep()
        resize.return_value = self.out / "041.jpg"
        pool = Mock()
        sleep.side_effect = lambda _: self.engine.tail.feed("BZ_EVENT|ROUND_START|round=1;players=1\n")
        with self.assertRaisesRegex(RuntimeError, "unverified"):
            self.player.wait_for_stage(pool)
        pool.submit.return_value.cancel.assert_called_once()
        self.player.reflex.set_order.assert_not_called()
        self.assertEqual(len(self.player.stages), 1)

    @patch.object(pilot, "resize")
    def test_strategy_gets_current_ammo_but_never_previous_stage_loadout(self, resize):
        self.engine.tail.feed("Loading fastfile 'nazi_zombie_prototype_load'\n------ Server Initialization ------\n")
        self.player.snap = Mock()
        self.player.reflex = Mock(loadout=dict(weapon="thompson", loaded=4, reserve=91))
        resize.return_value = self.out / "011.jpg"
        pool = Mock()
        record, _ = self.player.request_strategy(pool, None)
        self.assertEqual(record["loadout"]["reserve"], 91)
        prompt = pool.submit.call_args.args[2]
        self.assertIn('"reserve": 91', prompt)
        self.assertIn('Play solo WaW Zombies on any map', prompt)
        self.assertEqual(pool.submit.call_args.args[-1], 18)
        self.player.request_strategy(pool, {"goal": "thompson", "style": "aggressive"})
        self.assertEqual(pool.submit.call_args.args[-1], 75)
        opening, _ = self.player.request_strategy(pool, None, prep=True)
        self.assertEqual(pool.submit.call_args.args[-1], 30)
        self.assertNotIn("loadout", opening)
        self.assertNotIn('"reserve": 91', pool.submit.call_args.args[2])

    @patch.object(pilot.session, "EngineSession")
    @patch.object(sys, "argv", ["run_finite_survival.py", "--fixed-order", ""])
    @patch.object(sys, "stderr")
    def test_empty_fixed_order_cannot_fall_back_to_model_play(self, stderr, session):
        with self.assertRaises(SystemExit) as error:
            pilot.main()
        self.assertEqual(error.exception.code, 2)
        session.assert_not_called()

    def test_fixed_order_enhanced_requires_the_requested_map(self):
        self.player.mode = "enhanced"
        self.player.start_map_key = "nacht"
        self.player.fixed_order = {"goal": "center", "style": "careful"}
        self.engine.tail.feed("Loading fastfile 'nazi_zombie_factory_load'\n------ Server Initialization ------\n"
                              "BZ_EVENT|ROUND_START|round=1;players=1\n")
        with self.assertRaisesRegex(RuntimeError, "starting map"):
            self.player.wait_for_stage()

    def test_fixed_order_skips_model_menu_requests_and_verifies_stage(self):
        self.player.fixed_order = {"goal": "center", "style": "careful"}
        self.player.reflex = Mock()
        self.player.reflex.tick.side_effect = pilot.Wipe
        self.player.wait_for_stage = Mock(return_value=None)
        self.player.choose = Mock(side_effect=AssertionError("model requested"))
        with self.assertRaises(pilot.Wipe):
            self.player.play(Mock())
        self.player.wait_for_stage.assert_called_once()
        self.controls.click.assert_not_called()

    def test_final_engagement_uses_game_time_and_stays_on_the_last_map(self):
        def tick(epoch, ms, distances, action):
            return dict(
                sample=dict(epoch=epoch, engine_ms=ms, weapon="m1carbine", clip=3, stock=60,
                            eye=[0, 0, 60], targets=[dict(position=[d, 0, 60]) for d in distances]),
                context=dict(balance=1580, reloading=False),
                dispatched=dict(weapon_action=action),
            )

        rows = [tick(1, 500, [1], "knife"), tick(2, 499, [2], "knife"),
                tick(2, 500, [80, 130, 131], "fire"), tick(2, 3500, [], "wait")]
        last = pilot.finite_replay.final_engagement(rows)
        self.assertEqual(last["observed_ms"], 3000)
        self.assertEqual(last["nearest_visible_units"], 80)
        self.assertEqual(last["peak_visible_within_130"], 2)
        self.assertEqual(last["weapon_actions"], {"fire": 1})
        self.assertEqual(last["balance"], 1580)
        self.assertIsNone(pilot.finite_replay.final_engagement([{"kind": "look"}]))
        self.assertIsNone(pilot.finite_replay.final_engagement(rows[-1:])["nearest_visible_units"])

    def test_dispatched_fire_is_separate_from_engine_shots_on_the_same_map(self):
        tail = self.engine.tail
        tail.feed("BZT|COMBAT_SHOT|t=500\n"
                  "Loading fastfile 'nazi_zombie_factory_load'\n------ Server Initialization ------\n"
                  "BZT|COMBAT_SHOT|t=499\nBZT|COMBAT_SHOT|t=3501\n")
        rows = [dict(sample=dict(engine_ms=t, epoch=tail.epoch, generation=tail.generation),
                     dispatched=dict(weapon_action="fire")) for t in (500, 3500)]
        summary = pilot.finite_replay.final_engagement(rows, tail=tail)
        self.assertEqual(summary["weapon_actions"], {"fire": 2})
        self.assertEqual(summary["engine_shots"], 0)
        tail.feed("BZT|COMBAT_SHOT|t=3500\n")
        self.assertEqual(pilot.finite_replay.final_engagement(rows, tail=tail)["engine_shots"], 1)
        other_epoch = [dict(row, sample=dict(row["sample"], epoch=tail.epoch + 1)) for row in rows]
        self.assertIsNone(pilot.finite_replay.final_engagement(other_epoch, tail=tail)["engine_shots"])
        other_map = [dict(row, context={"map": "nazi_zombie_sumpf"}) for row in rows]
        self.assertIsNone(pilot.finite_replay.final_engagement(other_map, tail=tail)["engine_shots"])
        tail.generation += 1
        self.assertIsNone(pilot.finite_replay.final_engagement(rows, tail=tail)["engine_shots"])

    def test_final_vitals_carry_over_until_changed_on_this_map_only(self):
        tail = self.engine.tail
        tail.feed("BZT|COMBAT_VITALS|t=10;health=20;solo_charges=1;last_qr_ms=-1\n"
                  "Loading fastfile 'nazi_zombie_factory_load'\n------ Server Initialization ------\n")
        rows = [dict(sample=dict(engine_ms=5500, epoch=tail.epoch, generation=tail.generation),
                     context=dict(map="nazi_zombie_factory"))]
        end = pilot.finite_replay.final_engagement
        self.assertIsNone(end(rows, tail=tail)["health"])
        tail.feed("BZT|COMBAT_VITALS|t=500;health=100;solo_charges=1;last_qr_ms=-1\n")
        self.assertEqual(end(rows, tail=tail)["solo_charges"], 1)
        self.assertIsNone(end(rows, tail=tail)["last_qr_ms"])
        tail.feed("BZT|COMBAT_VITALS|t=5350;health=100;solo_charges=0;last_qr_ms=5300\n"
                  "BZT|COMBAT_VITALS|t=5550;health=25;solo_charges=0;last_qr_ms=5300\n")
        last = end(rows, tail=tail)
        self.assertEqual((last["health"], last["solo_charges"], last["last_qr_ms"]), (100, 0, 5300))
        tail.reset()
        self.assertIsNone(end(rows, tail=tail)["solo_charges"])

    def test_empty_clip_windows_track_escape_and_confirm_reserve_transfer(self):
        def tick(ms, x, clip, stock, *, weapon="gewehr43", epoch=1):
            return dict(sample=dict(engine_ms=ms, epoch=epoch, generation=1, weapon=weapon,
                                    eye=[x, 0, 50], clip=clip, stock=stock,
                                    targets=[dict(position=[125, 0, 50]), dict(position=[160, 0, 50])]),
                        context=dict(map="nazi_zombie_factory", stalled=ms == 150))

        rows = [tick(100, 0, 0, 20), tick(150, 40, 0, 20), tick(200, 75, 10, 10),
                tick(300, 0, 0, 10), tick(400, 0, 5, 20, weapon="colt"),
                tick(500, 0, 0, 10), tick(550, 50, 10, 10), tick(600, 0, 0, 0),
                tick(700, 0, 0, 10), tick(800, 90, 10, 0, epoch=2), tick(900, 0, 0, 10, epoch=2)]
        windows = pilot.finite_replay.empty_clip_windows(rows)
        self.assertEqual([w["start_ms"] for w in windows], [100, 300, 500, 700, 900])
        self.assertEqual([w["refill_ms"] for w in windows], [200, None, None, None, None])
        self.assertEqual(windows[0]["displacement"], 75)
        self.assertEqual(windows[0]["peak_visible_within_130"], 2)
        self.assertEqual(windows[0]["stalls"], 1)
        self.assertEqual(windows[-1]["observed_ms"], 0)
        self.assertEqual(pilot.finite_replay.empty_clip_windows([{"kind": "look"}]), [])

    def test_fixed_order_runs_without_llm_calls(self):
        self.player.fixed_order = {"goal": "thompson", "style": "aggressive", "first": "save_gun"}
        self.player.reflex = Mock(order=None)
        self.player.reflex.tick.side_effect = pilot.Wipe
        pool = Mock()
        with self.assertRaises(pilot.Wipe):
            self.player.play_assisted(pool)
        pool.submit.assert_not_called()
        self.player.reflex.set_order.assert_called_once_with(self.player.fixed_order)
        record = json.loads((self.out / "decisions.jsonl").read_text())
        self.assertTrue(record["fixed"])
        self.assertEqual(record["choice"], self.player.fixed_order)

    @patch.object(pilot, "wait_rendered")
    @patch.object(pilot.time, "sleep")
    def test_enhanced_end_game_requires_matching_live_solo_map_and_input(self, sleep, render):
        self.player.mode = "enhanced"
        self.player.snap = Mock()
        tail = self.engine.tail
        tail.feed("Loading fastfile 'nazi_zombie_factory_load'\n------ Server Initialization ------\n"
                  "BZ_EVENT|ROUND_START|round=1;players=1\n")
        self.player.wait_for_stage()
        self.player.history.append(self.action)
        self.player.play = lambda pool: self.player.check()
        tail.feed("BZ_EVENT|END_GAME|map=nazi_zombie_factory\n")
        self.assertTrue(self.player.run())
        report = json.loads((self.out / "report.json").read_text())
        self.assertEqual(report["wipe"]["map"], "nazi_zombie_factory")
        self.assertEqual(report["outcome"], "wipe")
        self.controls.release_all.assert_called()

    @patch.object(pilot, "wait_rendered")
    @patch.object(pilot.time, "sleep")
    def test_enhanced_ignores_end_from_another_epoch_of_the_same_map(self, sleep, render):
        self.player.mode = "enhanced"
        self.player.snap = Mock()
        tail = self.engine.tail
        start = "Loading fastfile 'nazi_zombie_factory_load'\n------ Server Initialization ------\n"
        tail.feed(start + "BZ_EVENT|ROUND_START|round=1;players=1\n")
        self.player.wait_for_stage()
        self.player.history.append(self.action)
        self.player.play = lambda pool: self.player.check()
        tail.feed(start + "BZ_EVENT|END_GAME|map=nazi_zombie_factory\n")
        self.assertFalse(self.player.run())
        report = json.loads((self.out / "report.json").read_text())
        self.assertEqual(report["reason"], "unmatched wipe or no gameplay")

    @patch.object(pilot, "wait_rendered")
    def test_enhanced_rejects_gauntlet_start(self, render):
        self.player.mode = "enhanced"
        self.engine.tail.feed("GAUNTLET_EVENT|STAGE_INIT|stage=1;run_id=x;roguelite=0\n"
                              "BZ_EVENT|ROUND_START|round=1;players=1\n")
        with self.assertRaisesRegex(RuntimeError, "mode"):
            self.player.wait_for_stage()

    @patch.object(pilot, "wait_rendered")
    @patch.object(pilot.time, "sleep")
    def test_fixed_order_does_not_request_a_prep_strategy(self, sleep, render):
        self.load_prep()
        self.player.fixed_order = {"goal": "hold", "style": "aggressive"}
        sleep.side_effect = lambda _: self.engine.tail.feed("BZ_EVENT|ROUND_START|round=6;players=1\n")
        pool = Mock()
        self.assertIsNone(self.player.wait_for_stage(pool))
        pool.submit.assert_not_called()

    @patch.object(pilot, "wait_rendered")
    @patch.object(pilot.time, "sleep")
    def test_roguelite_uses_offer_from_current_prep_once(self, sleep, render):
        self.load_prep(roguelite=True)
        tail = self.engine.tail
        tail.feed("GAUNTLET_EVENT|BOON|player=n_wavetest;event=offer;stage=1;pending=1;owned=0;offer=0HEA\n")
        sleep.side_effect = lambda _: tail.feed("BZ_EVENT|ROUND_START|round=6;players=1\n")
        self.player.wait_for_stage()
        self.player.reflex.station_shopper.pick_boon.assert_called_once_with(1)

    @patch.object(pilot, "wait_rendered")
    def test_one_map_route_restarts_on_the_next_stage(self, render):
        self.load_prep(next_map="nazi_zombie_prototype")
        self.engine.tail.feed("BZ_EVENT|ROUND_START|round=6;players=1\n")
        self.player.wait_for_stage()
        self.assertEqual([s["stage"] for s in self.player.stages], ["1", "2"])
        self.assertEqual(self.player.stages[1]["map"], "nazi_zombie_prototype")
