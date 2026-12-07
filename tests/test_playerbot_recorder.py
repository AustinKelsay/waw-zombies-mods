"""Recorder contracts at the window-input and portable route boundaries."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from waw_harness.playerbot_recorder import InputJournal, RecordingError, client_point


class RecorderTests(unittest.TestCase):
    def test_window_coordinates_map_to_the_leased_client_not_the_desktop(self):
        self.assertEqual(client_point((640, 360), (1280, 720), (800, 450), (3, 58)),
                         (1027, 634))
        with self.assertRaises(RecordingError):
            client_point((800, 450), (1280, 720), (800, 450), (3, 58))

    def test_pilot_menu_transition_during_pointer_move_neutralizes_click(self):
        import tempfile
        import time
        from types import SimpleNamespace
        from unittest.mock import Mock
        from waw_harness import capture, logtail
        from waw_harness.playerbot_pilot import PilotView
        from waw_harness.playerbot_record_session import dispatch
        from waw_harness.playerbot_recorder import digest
        from waw_harness.playerbot_view import ViewEvent

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = root / "menu.png"
            capture.write_png(capture.Image(1, 1, 3, [b"abc"]), image)
            frames = [{"index": 0, "path": image.name, "sha256": digest(image),
                       "end_ms": 0}]
            view = PilotView(root, SimpleNamespace(frames=frames), "model", (1, 1), guided=True)
            view.started = time.monotonic()
            view.active = {"action": {"kind": "click", "x": 0, "y": 0},
                           "frame": 0, "sha256": digest(image)}
            owner = Mock()
            owner.is_focused.return_value = True
            owner.client_pixels.return_value = b"cba\x00"
            tail = logtail.LogTail(None)
            tail.feed("dvar set bzt_menu main_solo\n")
            ctx = SimpleNamespace(input=owner, tail=tail,
                                  session=SimpleNamespace(owns_prefix=True),
                                  window=SimpleNamespace(client_size=(1, 1), client_origin=(2, 3)))
            event = ViewEvent("button_down", 1, 0, (0, 0))
            # Unchanged rendered menu allows the intended edge.
            self.assertEqual(dispatch(ctx, view, event), [2, 3])
            owner.button_down.assert_called_once_with(1)
            owner.reset_mock()
            tail.feed("dvar set bzt_menu main_solo\n")

            def close_menu(*_):
                owner.client_pixels.return_value = b"xyz\x00"

            owner.move.side_effect = close_menu
            with self.assertRaisesRegex(RecordingError, "menu"):
                dispatch(ctx, view, event)
            owner.move.assert_called_once_with(2, 3)
            owner.button_down.assert_not_called()
            owner.release_all.assert_called_once()

            # A prior navigation edge may have closed the menu before the
            # console reports the transition. The old beacon is not reusable
            # authority, even if the pilot selects an unchanged loading frame.
            owner.reset_mock()
            tail.feed("dvar set bzt_menu main_solo\n")
            owner.move.side_effect = None
            dispatch(ctx, view, ViewEvent("key_down", "Return", 0))
            owner.client_pixels.return_value = b"cba\x00"
            with self.assertRaisesRegex(RecordingError, "menu"):
                dispatch(ctx, view, event)
            owner.button_down.assert_not_called()
            owner.release_all.assert_called_once()

            # A new map load is also disqualifying while a delayed render
            # still shows the old menu.
            owner.reset_mock()
            tail.feed("dvar set bzt_menu main_solo\n")
            owner.client_pixels.return_value = b"cba\x00"
            owner.move.side_effect = lambda *_: tail.feed("Loading fastfile 'nazi_zombie_prototype_load'\n")
            with self.assertRaisesRegex(RecordingError, "menu"):
                dispatch(ctx, view, event)
            owner.button_down.assert_not_called()
            owner.release_all.assert_called_once()

    def test_physical_press_and_release_are_preserved_before_dispatch(self):
        journal = InputJournal(100.0)
        journal.observe(100.1, "key_down", "f")
        journal.observe(100.45, "move_relative", [40, -8])
        journal.observe(100.8, "key_up", "f")
        self.assertEqual([e["operation"] for e in journal.records],
                         ["key_down", "move_relative", "key_up"])
        self.assertEqual([e["t_ms"] for e in journal.records], [100.0, 450.0, 800.0])
        self.assertEqual(journal.records[1]["control"], [40, -8])
        journal.validate()

    def test_missing_release_cannot_validate(self):
        journal = InputJournal(100)
        journal.observe(100.1, "button_down", 1)
        journal.observe(100.2, "move_relative", [10, 0])
        with self.assertRaisesRegex(RecordingError, "release"):
            journal.validate()


class ArchiveTests(unittest.TestCase):
    """Use synthetic measured evidence and game frames, never the desktop."""
    def setUp(self):
        import tempfile
        import test_playerbot_calibration as measured
        from waw_harness import capture
        from waw_harness.playerbot_recorder import save_calibration, seal_recording, annotate, digest
        from waw_harness.playerbot_evidence import PlayerBotEvidence

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.route = self.root / "route"
        self.route.mkdir()
        fixture = measured.CalibrationRecordTests()
        fixture.root = self.root / "measured"
        fixture.root.mkdir()
        fixture.settings = {
            "build_id": "test-build", "capture_backend": "import", "input_backend": "xlib",
            "client_size": [4, 4], "dvars": {"cg_fov": "90", "sensitivity": "5", "m_yaw": "0.022",
                                              "m_pitch": "0.022", "m_filter": "0", "m_invert": "0"},
        }
        calibration = save_calibration(self.route, fixture.save_success("matched"), fixture.settings)
        writer = PlayerBotEvidence(self.route / "observer", attempt_id="synthetic", started_mono=100,
                                   build_id="test-build", build_digest="test-build",
                                   settings=fixture.settings, route_version="1", controller_version="view",
                                   calibration_id=digest(self.route / calibration))
        frames = []
        for index, (t, color) in enumerate(((100.1, (10, 20, 30)), (100.6, (30, 20, 10)))):
            png = capture.encode_png(capture.solid(4, 4, color))
            path = self.route / f"synthetic-{index}.png"
            path.write_bytes(png)
            frame = capture.Frame(str(index), path, digest(path), t-.01, t+.01, "2026-12-07", "synthetic")
            relative = writer.record_frame(frame, png, proof=True, fields={"healthy": True})
            frames.append({"index": index, "t_ms": round((t-100)*1000),
                           "start_ms": round((t-.01-100)*1000), "end_ms": round((t+.01-100)*1000),
                           "sha256": frame.sha256, "path": "observer/" + relative})
            path.unlink()
        writer.record_event(100.05, "start", {"phase": "spawn", "map": "nazi_zombie_prototype",
                                            "mode": "enhanced", "fresh": True}, "synthetic")
        writer.record_event(100.2, "raw_probe", {"synthetic": True}, "synthetic")
        writer.record_event(100.9, "audit", {"phase": "end", "status": "normal"}, "synthetic")
        writer.finalize(status="PASS", errors=[], blocked_reason="", ended_mono=101)
        journal = InputJournal(100)
        journal.observe(100.2, "key_down", "f")
        journal.observe(100.4, "move_relative", [64, 0])
        journal.observe(100.7, "key_up", "f")
        for e in journal.records:
            e.update(dispatch_ms=e["t_ms"]+2, mode="relative")
        dispatch = [{"t_ms": 201, "operation": "key_down", "control": "f"},
                    {"t_ms": 401, "operation": "move_relative", "control": "64,0"},
                    {"t_ms": 701, "operation": "key_up", "control": "f"}]
        seal_recording(self.route, provenance="human", settings=fixture.settings, calibration=calibration,
                       frames=frames, inputs=journal.records, duration_ms=1000, errors=[],
                       observer="observer/events.jsonl", audit={"eligibility": "eligible"}, dispatch=dispatch)
        from waw_harness.playerbot_recorder import HUMAN_LANDMARKS
        for kind in sorted(HUMAN_LANDMARKS):
            annotate(self.route, 0, kind, f"Synthetic {kind} annotation",
                     value=500 if kind == "score" else None)
        annotate(self.route, 1, "score", "Synthetic score transition", value=510)

    def reseal(self, mutate):
        from waw_harness.playerbot_recorder import read_json, save_json, manifest_digest
        document = read_json(self.route / "route.json")
        document.pop("digest")
        mutate(document)
        save_json(self.route / "route.json", {**document, "digest": manifest_digest(document)})

    def test_validate_then_export_bounded_visible_subset(self):
        from waw_harness.playerbot_recorder import checked_manifest, export, read_json
        validated = checked_manifest(self.route)
        out = export(self.route, self.root / "fixture")
        fixture = read_json(out / "fixture.json")
        self.assertEqual(fixture["source_digest"], validated["digest"])
        self.assertEqual(len(fixture["frames"]), 2)
        self.assertEqual(fixture["provenance"], "human")
        self.assertFalse((out / "observer").exists())
        self.assertEqual(read_json(out / "inputs.json"), read_json(self.route / "inputs.json"))

    def test_mismatched_calibration_fails_even_with_valid_manifest_digest(self):
        from waw_harness.playerbot_recorder import checked_manifest
        self.reseal(lambda doc: doc["settings"]["dvars"].update(sensitivity="99"))
        with self.assertRaisesRegex(RecordingError, "Recalibration required"):
            checked_manifest(self.route)

    def test_missing_input_stream_cannot_validate_as_human(self):
        from waw_harness.playerbot_recorder import checked_manifest
        (self.route / "inputs.json").unlink()
        with self.assertRaisesRegex(RecordingError, "inputs.json"):
            checked_manifest(self.route)

    def test_scripted_provenance_never_validates_as_human(self):
        from waw_harness.playerbot_recorder import checked_manifest
        self.reseal(lambda doc: doc.update(provenance="scripted_diagnostic"))
        with self.assertRaisesRegex(RecordingError, "Expected human"):
            checked_manifest(self.route)

    def test_dispatch_disagreement_fails_even_when_resealed(self):
        from waw_harness.playerbot_recorder import checked_manifest, digest, read_json, save_json
        path = self.route / "dispatch.json"
        dispatch = read_json(path)
        dispatch[1]["control"] = "63,0"
        save_json(path, dispatch)
        self.reseal(lambda doc: doc["files"].update({"dispatch.json": digest(path)}))
        with self.assertRaisesRegex(RecordingError, "disagrees"):
            checked_manifest(self.route)

    def test_annotations_are_bound_to_the_exact_png(self):
        from waw_harness.playerbot_recorder import checked_manifest, read_json, save_json
        path = self.route / "annotations.json"
        labels = read_json(path)
        labels[0]["sha256"] = "stale"
        save_json(path, labels)
        with self.assertRaisesRegex(RecordingError, "annotation"):
            checked_manifest(self.route)


    def test_agent_tag_without_driver_evidence_is_rejected(self):
        from waw_harness.playerbot_recorder import checked_manifest
        self.reseal(lambda doc: doc.update(provenance="agent_reference"))
        with self.assertRaisesRegex(RecordingError, "Expected human"):
            checked_manifest(self.route)
        with self.assertRaisesRegex(RecordingError, "pilot"):
            checked_manifest(self.route, agent_reference=True)

    def make_agent_archive(self):
        import json
        from unittest.mock import patch
        from waw_harness.playerbot import REQUIRED_EFFECTIVE
        from waw_harness.playerbot_observer import COVERAGE
        from waw_harness.playerbot_pilot import INTERFACE, ROUTE_BRIEF
        from waw_harness.playerbot_recorder import annotate, digest, read_json, save_json
        frames = read_json(self.route / "frames.json")
        inputs = [
            {"seq": i, "t_ms": t, "dispatch_ms": t, "operation": op, "control": control,
             "mode": "relative", "source": "agent_reference"}
            for i, (t, op, control) in enumerate([(200, "key_down", "f"), (280, "key_up", "f"),
                                                 (400, "move_relative", [64, 0])])]
        dispatch = [{"t_ms": r["t_ms"], "operation": r["operation"], "control": "64,0"
                     if r["operation"] == "move_relative" else r["control"]} for r in inputs]
        decisions = [
            {"frame": frame, "sha256": frames[frame]["sha256"], "requested_ms": t,
             "status": "dispatched", "action": action, "first_seq": first, "last_seq": last}
            for frame, t, action, first, last in [
                (0, 200, {"kind": "hold", "key": "f", "ms": 80}, 0, 1),
                (0, 400, {"kind": "look", "dx": 64, "dy": 0}, 2, 2),
                (1, 800, {"kind": "stop"}, None, None)]]
        model = "gpt-6.2-sol"
        save_json(self.route / "pilot.json", {"model": model, "session_id": "synthetic-session",
                                              "identity": {"model": model, "session_id": "synthetic-session", "provider": "openai"},
                                              "interface": INTERFACE,
                                              "route_brief": ROUTE_BRIEF, "decisions": decisions})
        save_json(self.route / "inputs.json", inputs)
        save_json(self.route / "dispatch.json", dispatch)
        path = self.route / "observer/events.jsonl"
        events = [json.loads(line) for line in path.read_text().splitlines()]
        audit_records = [
            {"kind": "launch_executed", "argv": ["synthetic"]},
            {"kind": "effective_dvars", "values": REQUIRED_EFFECTIVE, "generation": 1,
             "frontend_ready": True},
            {"kind": "config", "source": "synthetic", "text": 'bind W "+forward"'},
            {"kind": "bridge_binds", "text": 'bind F11 "exec bzt_next.cfg"'}]
        for event in events:
            if event["kind"] == "audit":
                event["fields"].update(coverage=COVERAGE, records=audit_records)
            if event["kind"] == "raw_probe":
                raw = ("BZT|PROBE|seq=1;kind=world;map=nazi_zombie_prototype;players=1;"
                       "door_list=178/574/door/0/1000,176/607/door/0/1000;doors=2;doors_open=0;"
                       "debris_list=-;debris_left=0;ddoor_list=-;ddoors_left=0;help_trace=solid;"
                       "solo_origin=150,510,1;solo_yaw=90;solo_score=500;solo_alive=1;solo_player=Solo")
                event["fields"] = {"samples": [{"started": 100.15, "ended": 100.2, "raw": raw}]}
        events.extend([
            {"kind": "audit", "t_ms": 0, "fields": {"phase": "begin", "status": "normal",
                                                      "coverage": COVERAGE}, "source": "synthetic"},
            {"kind": "view", "t_ms": 0, "fields": {"source": "agent_reference", "pilot_model": model,
                                                       "backend": INTERFACE}, "source": INTERFACE},
            {"kind": "rig", "t_ms": 900, "fields": {"state": "complete"}, "source": "synthetic"}])
        path.write_text("".join(json.dumps(e)+"\n" for e in sorted(events, key=lambda e: e["t_ms"])))
        self.reseal(lambda doc: (doc.update(provenance="agent_reference",
                                             audit={"eligibility": "eligible", "records": audit_records}),
                                  doc["files"].update({
            name: digest(self.route / name) for name in ("pilot.json", "inputs.json", "dispatch.json",
                                                        "observer/events.jsonl")})))
        labels = read_json(self.route / "annotations.json")
        for label in labels:
            label.update(source="agent_reference", author=model, annotator_session="synthetic-session")
            if label["kind"] == "panel":
                label.update(frame=1, sha256=frames[1]["sha256"], t_ms=frames[1]["t_ms"])
        save_json(self.route / "annotations.json", labels)
        with patch.dict("os.environ", {"CODEX_THREAD_ID": "synthetic-session"}):
            annotate(self.route, 0, "negative", "Synthetic poor angle")
            annotate(self.route, 0, "station_prompt", "Synthetic station prompt")

    def test_agent_mode_matrix_and_export(self):
        from waw_harness.playerbot_recorder import checked_manifest, export, read_json
        self.make_agent_archive()
        for options in ({}, {"diagnostic": True}):
            with self.assertRaisesRegex(RecordingError, "Expected"):
                checked_manifest(self.route, **options)
            with self.assertRaisesRegex(RecordingError, "Expected"):
                export(self.route, self.root / "wrong", **options)
        result = checked_manifest(self.route, agent_reference=True, require_landmarks=False)
        self.assertEqual(result["pilot_model"], "gpt-6.2-sol")
        # This deliberately incomplete route has correct driver provenance but
        # must not be exported as a completed reference.
        with self.assertRaisesRegex(RecordingError, "Visible score"):
            export(self.route, self.root / "agent-fixture", agent_reference=True)
        self.assertFalse((self.root / "agent-fixture").exists())
        self.reseal(lambda doc: doc.update(provenance="human"))
        with self.assertRaisesRegex(RecordingError, "pilot"):
            checked_manifest(self.route)

    def test_guided_archives_retain_historical_versions(self):
        from waw_harness.playerbot_recorder import checked_manifest, digest, save_json

        self.make_agent_archive()
        path = self.route / "combat-private.json"
        save_json(path, {"samples": []})
        for controller, probe in ((1, 1), (2, 2), (3, 2), (3, 3)):
            with self.subTest(controller=controller):
                def guide(doc):
                    doc["files"]["combat-private.json"] = digest(path)
                    doc["guidance"] = {
                        "aim_source": "engine_guided", "reaction_delay_ms": 250,
                        "aim_error_sd_deg": 1.25, "error_distribution": "independent_normal_per_acquisition",
                        "seed": 0, "combat_controller_version": controller, "combat_probe_version": probe,
                        "calibration_digest": doc["files"][doc["calibration"]],
                    }
                self.reseal(guide)
                result = checked_manifest(self.route, agent_reference=True, require_landmarks=False)
                self.assertEqual(result["guidance"]["combat_controller_version"], controller)

    def test_guided_dispatches_are_sealed_with_route_owner_separate(self):
        from dataclasses import asdict
        from waw_harness.playerbot_combat import AimSettings, CombatPolicy, CombatSample, ZombieTarget
        from waw_harness.playerbot_recorder import checked_manifest, digest, read_json, save_json

        self.make_agent_archive()
        inputs = read_json(self.route / "inputs.json")
        dispatch = read_json(self.route / "dispatch.json")
        for index, (at, operation) in enumerate(((700, "button_down"), (760, "button_up")), 3):
            inputs.append({"seq": index, "t_ms": at, "dispatch_ms": at, "operation": operation,
                           "control": 1, "mode": "relative", "source": "engine_guided"})
            dispatch.append({"t_ms": at, "operation": operation, "control": "1"})
        save_json(self.route / "inputs.json", inputs)
        save_json(self.route / "dispatch.json", dispatch)
        pilot = read_json(self.route / "pilot.json")
        stop = pilot["decisions"][-1]
        pilot["decisions"].insert(-1, {**stop, "requested_ms": 650,
                                      "action": {"kind": "combat", "ms": 500}})
        save_json(self.route / "pilot.json", pilot)
        calibration = self.route / read_json(self.route / "route.json")["calibration"]
        axes = read_json(calibration)["measurements"]["axes"]
        settings = AimSettings(0, 0)
        observation = CombatSample(1, 1, 1, 100, .65, .7, (0, 0, 0), 0, 0,
                                   "zombie_colt", 8, 20, (ZombieTarget(1, (200, 0, 0)),))
        decision = CombatPolicy(settings, axes).decide(observation, now=.7, enabled=True)
        self.assertEqual(decision.action, "fire")
        entry = {"sample": asdict(observation), "decision": asdict(decision), "decision_at": .7,
                 "enabled": True, "owner": "engine_guided", "input_first_seq": 3,
                 "input_end_seq": 5, "dispatched": True}
        save_json(self.route / "combat-private.json", {"samples": [entry]})
        def change(doc):
            doc["guidance"] = settings.provenance(digest(calibration))
            doc["files"].update({name: digest(self.route / name) for name in
                                 ("inputs.json", "dispatch.json", "pilot.json", "combat-private.json")})
        self.reseal(change)
        self.assertEqual(checked_manifest(self.route, agent_reference=True, require_landmarks=False)
                         ["guidance"]["aim_source"], "engine_guided")

    def test_agent_requests_must_match_every_game_input(self):
        from waw_harness.playerbot_recorder import checked_manifest, digest, read_json, save_json
        self.make_agent_archive()
        path = self.route / "pilot.json"
        data = read_json(path)
        data["decisions"][1]["action"]["dx"] = 63
        save_json(path, data)
        self.reseal(lambda doc: doc["files"].update({"pilot.json": digest(path)}))
        with self.assertRaisesRegex(RecordingError, "disagrees"):
            checked_manifest(self.route, agent_reference=True)

    def test_review_replays_real_probe_and_does_not_invent_selection(self):
        from waw_harness.playerbot_recorder import checked_manifest, digest
        from waw_harness.playerbot_review import assemble_review
        from waw_harness.playerbot_grader import grade_attempt
        import json
        self.make_agent_archive()
        raw = self.route / "observer/attempt.json"
        before = digest(raw)
        result = checked_manifest(self.route, agent_reference=True, require_landmarks=False)
        reviewed = assemble_review(self.route, result)
        events = [json.loads(line) for line in (reviewed.parent / "events.jsonl").read_text().splitlines()]
        self.assertEqual([e["fields"]["balance"] for e in events if e["kind"] == "score"], [500])
        self.assertFalse(any(e["kind"] == "input" and e["fields"]["action"] == "select_map" for e in events))
        self.assertEqual(digest(raw), before)
        self.assertNotEqual(grade_attempt(reviewed).outcome, "pass")
        reviewed_digest = digest(reviewed)
        self.assertEqual(digest(assemble_review(self.route, result)), reviewed_digest)

    def test_agent_rejects_incomplete_audit(self):
        from waw_harness.playerbot_recorder import checked_manifest
        self.make_agent_archive()
        self.reseal(lambda doc: doc.update(audit={"eligibility": "eligible"}))
        with self.assertRaisesRegex(RecordingError, "audit"):
            checked_manifest(self.route, agent_reference=True)

    def test_diagnostic_mode_accepts_only_diagnostic(self):
        from waw_harness.playerbot_recorder import annotate, checked_manifest, export
        self.reseal(lambda doc: doc.update(provenance="scripted_diagnostic"))
        annotate(self.route, 1, "diagnostic", "Scripted diagnostic")
        checked_manifest(self.route, diagnostic=True)
        export(self.route, self.root / "diagnostic", diagnostic=True)
        for options in ({}, {"agent_reference": True}):
            with self.assertRaisesRegex(RecordingError, "Expected"):
                checked_manifest(self.route, **options)

    def test_shopping_annotations_and_pilot_actions_share_audited_keys(self):
        from waw_harness.playerbot_pilot import action_plan
        from waw_harness.playerbot_recorder import annotate, annotations_for, read_json
        observed = {"shop_prompt": "carbine:gun", "visible_score": 600,
                    "equipped": "colt", "clip": 0, "reserve": 0}
        self.assertEqual(action_plan({"kind": "shop_use", "view": observed}),
                         [(0, "key_down", "f"), (80, "key_up", "f")])
        self.assertEqual(action_plan({"kind": "switch"}),
                         [(0, "key_down", "1"), (80, "key_up", "1")])
        self.assertEqual(action_plan({"kind": "reload"}),
                         [(0, "key_down", "r"), (80, "key_up", "r")])
        self.assertEqual(action_plan({"kind": "shop_note", "view": observed, "reason": "skip"}), [])
        with self.assertRaises(RecordingError):
            action_plan({"kind": "shop_use", "view": dict(observed, visible_score=599)})
        with self.assertRaises(RecordingError):
            action_plan({"kind": "shop_use", "view": dict(observed, origin=[1, 2, 3])})
        annotate(self.route, 1, "shop", "Exact visible prompt", view=observed)
        annotations = annotations_for(self.route, read_json(self.route / "frames.json"))
        self.assertEqual(annotations[-1]["observer_fields"], observed)

    def test_agent_bounds_exclude_firearms_and_unbounded_melee(self):
        from waw_harness.playerbot_pilot import action_plan
        with self.assertRaises(RecordingError):
            action_plan({"kind": "hold", "key": "mouse1", "ms": 80})
        with self.assertRaises(RecordingError):
            action_plan({"kind": "melee", "taps": 13})
        self.assertEqual(action_plan({"kind": "melee", "taps": 2}),
                         [(0, "key_down", "v"), (80, "key_up", "v"),
                          (750, "key_down", "v"), (830, "key_up", "v")])


class PilotEndpointTests(unittest.TestCase):
    def test_session_metadata_and_single_use_frame_token(self):
        import json
        import tempfile
        from types import SimpleNamespace
        from unittest.mock import patch
        from waw_harness.playerbot_pilot import PilotView
        from waw_harness.playerbot_recorder import digest
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            session = "00000000-1111-2222-3333-444444444444"
            sessions = root / "sessions"
            sessions.mkdir()
            (sessions / f"rollout-{session}.jsonl").write_text(
                json.dumps({"type": "session_meta", "payload": {"id": session, "model_provider": "openai"}})+"\n"
                +json.dumps({"type": "turn_context", "payload": {"model": "gpt-6.2-sol"}})+"\n")
            image = root / "frame.png"
            image.write_bytes(b"synthetic client image")
            frames = [{"index": 0, "path": image.name, "t_ms": 80, "end_ms": 100,
                       "sha256": digest(image)}]
            now = [100.2]
            with patch.dict("os.environ", {"CODEX_HOME": str(root)}), \
                 patch("waw_harness.playerbot_pilot.time.monotonic", side_effect=lambda: now[0]):
                view = PilotView(root, SimpleNamespace(frames=frames), "gpt-6.2-sol", (1280, 720))
                view.started = 100
                request = {"model": "gpt-6.2-sol", "session_id": session}
                frame = view.request({**request, "command": "frame"})
                self.assertEqual(frame["index"], 0)
                self.assertEqual(view.metadata()["identity"]["model"], "gpt-6.2-sol")
                action = {**request, "command": "action", "token": frame["token"],
                          "action": {"kind": "hold", "key": "Return", "ms": 80}}
                self.assertTrue(view.request(action)["accepted"])
                self.assertEqual(view.poll()[0].operation, "key_down")
                view.confirm(0)
                now[0] += .081
                self.assertEqual(view.poll()[0].operation, "key_up")
                view.confirm(1)
                with self.assertRaisesRegex(RecordingError, "Stale"):
                    view.request(action)
                self.assertEqual(view.metadata()["decisions"][0]["status"], "dispatched")
                self.assertEqual(view.metadata()["decisions"][1]["status"], "rejected")

    def test_actual_model_mismatch_fails_before_frame_delivery(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from waw_harness.playerbot_pilot import PilotView
        view = PilotView(Path("."), SimpleNamespace(frames=[]), "gpt-6.2-sol", (1280, 720))
        with patch("waw_harness.playerbot_pilot.session_identity", return_value={"model": "different"}):
            with self.assertRaisesRegex(RecordingError, "Actual session model"):
                view.request({"model": "gpt-6.2-sol", "session_id": "session", "command": "frame"})


class ProfileTests(unittest.TestCase):
    def test_fresh_frontend_uses_single_sample_offline_profile_and_restores_both_files(self):
        import tempfile
        from types import SimpleNamespace
        from unittest.mock import patch
        from record_playerbot import clean_playtest_profile

        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp) / "playtest"
            profiles = prefix / "appdata" / "players" / "profiles"
            named = profiles / "WaveTest" / "config.cfg"
            offline = profiles / "$$$" / "config.cfg"
            named.parent.mkdir(parents=True)
            offline.parent.mkdir()
            active = profiles / "active.txt"
            named_original = b'seta sensitivity "5"\r\nseta r_aaSamples "4"\r\nseta R_AASAMPLES "2"\r\n'
            offline_original = b'seta sensitivity "3"\r\nseta r_aaSamples "4"\r\n'
            named.write_bytes(named_original)
            offline.write_bytes(offline_original)
            active.write_bytes(b"WaveTest\r\n")
            recovery = Path(tmp) / "recovery"
            stopped = []
            engine = SimpleNamespace(prefix=prefix, appdata=prefix / "appdata", owns_prefix=True,
                                     stop_game=lambda: stopped.append(active.read_text().strip()))
            with patch("record_playerbot.session.DEFAULT_PLAYTEST_PREFIX", prefix):
                with self.assertRaisesRegex(RuntimeError, "simulated recording failure"):
                    with clean_playtest_profile(engine, recovery):
                        self.assertEqual(active.read_text().strip(), "$$$")
                        self.assertEqual(named.read_bytes(), named_original)
                        staged = offline.read_text()
                        self.assertIn('seta sensitivity "5"', staged)
                        aa = [line for line in staged.splitlines() if "r_aasamples" in line.lower()]
                        self.assertEqual(aa, ['seta r_aaSamples "1"'])
                        self.assertEqual((recovery / "config.cfg.original").read_bytes(), offline_original)
                        self.assertEqual((recovery / "active.txt.original").read_bytes(), b"WaveTest\r\n")
                        self.assertEqual((recovery / "restore-path.txt").read_text().strip(), str(offline))
                        offline.write_text("engine wrote config")
                        raise RuntimeError("simulated recording failure")
            self.assertEqual(stopped, ["$$$"])
            self.assertEqual(active.read_bytes(), b"WaveTest\r\n")
            self.assertEqual(offline.read_bytes(), offline_original)
            self.assertEqual(named.read_bytes(), named_original)

    def test_temporary_game_profile_keeps_calibrated_sensitivity_but_no_arrange_bindings(self):
        from record_playerbot import clean_config
        from waw_harness.playerbot import AttemptAudit
        original = 'bind W "setviewpos 1 2 3"\nbind F11 "evil"\nseta sensitivity "5"\nseta sv_cheats "1"\n'
        clean = clean_config(original)
        self.assertNotIn("setviewpos", clean)
        self.assertNotIn("evil", clean)
        self.assertNotIn("sv_cheats", clean)
        self.assertIn('seta sensitivity "5"', clean)
        self.assertEqual(AttemptAudit().inspect_config_text(clean, "synthetic")["w"], "+forward")


    def test_only_exact_stock_console_serialization_is_allowed_at_game_shutdown(self):
        from waw_harness.playerbot import AttemptAudit, IntegrityError, STOCK_CONSOLE_SERIALIZATION
        self.assertEqual(AttemptAudit().inspect_config_text(STOCK_CONSOLE_SERIALIZATION, "fixture", final=True), {})
        with self.assertRaises(IntegrityError):
            AttemptAudit().inspect_config_text(STOCK_CONSOLE_SERIALIZATION, "fixture", final=False)
        with self.assertRaises(IntegrityError):
            AttemptAudit().inspect_config_text("con_hidechannel *; con_showchannel ui", "fixture", final=True)


class WindowDecoderTests(unittest.TestCase):
    def test_only_the_recording_window_delivers_game_keys(self):
        from waw_harness.playerbot_view import Event, KEY_DOWN, decode_event
        event = Event()
        event.key.type = KEY_DOWN
        event.key.window = 7
        event.key.keysym.sym = ord("f")
        event.key.timestamp = 42
        self.assertIsNone(decode_event(event, 9, scripted=False, relative=True, ticks=51))
        decoded = decode_event(event, 7, scripted=False, relative=True, ticks=51)
        self.assertEqual((decoded.operation, decoded.control, decoded.queue_age_ms), ("key_down", "f", 9))
        event.key.repeat = 1
        self.assertIsNone(decode_event(event, 7, scripted=False, relative=True, ticks=51))

    def test_relative_counts_not_absolute_coordinates_and_timestamp_wrap(self):
        from waw_harness.playerbot_view import Event, MOTION, decode_event
        event = Event()
        event.motion.type = MOTION
        event.motion.window = 7
        event.motion.x, event.motion.y = (400, 500)
        event.motion.dx, event.motion.dy = (-12, 8)
        event.motion.timestamp = (1 << 32)-2
        decoded = decode_event(event, 7, scripted=False, relative=True, ticks=3)
        self.assertEqual((decoded.control, decoded.queue_age_ms), ([-12, 8], 5))
        menu = decode_event(event, 7, scripted=False, relative=False, ticks=3)
        self.assertEqual(menu.control, [400, 500])

    def test_scripted_local_mode_and_stop_are_not_game_inputs(self):
        from waw_harness.playerbot_view import Event, KEY_DOWN, MODE_KEY, STOP_KEY, decode_event
        event = Event()
        event.key.type = KEY_DOWN
        event.key.window = 7
        event.key.keysym.sym = MODE_KEY
        self.assertEqual(decode_event(event, 7, scripted=True, relative=False, ticks=0).operation, "toggle")
        event.key.keysym.sym = STOP_KEY
        self.assertEqual(decode_event(event, 7, scripted=True, relative=True, ticks=0).operation, "stop")
        event.key.keysym.scancode = 67
        self.assertIsNone(decode_event(event, 7, scripted=True, relative=True, ticks=0))


class CheckedInFixtureTests(unittest.TestCase):
    def test_versioned_diagnostic_subset_is_portable_and_never_human(self):
        from waw_harness.playerbot_recorder import read_json, digest, manifest_digest, verify_inputs
        directory = Path(__file__).resolve().parent / "fixtures/playerbot_recorder/diagnostic-v1"
        fixture = read_json(directory / "fixture.json")
        fixture_digest = fixture.pop("digest")
        self.assertEqual(manifest_digest(fixture), fixture_digest)
        self.assertEqual(fixture["provenance"], "scripted_diagnostic")
        self.assertEqual(digest(directory / "inputs.json"), fixture["input_sha256"])
        verify_inputs(read_json(directory / "inputs.json"))
        self.assertEqual(len(fixture["frames"]), 4)
        for frame in fixture["frames"]:
            self.assertEqual(digest(directory / frame["path"]), frame["sha256"])
        self.assertTrue(any(label["kind"] == "negative" for label in fixture["annotations"]))
