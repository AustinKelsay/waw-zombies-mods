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
        save_json(self.route / "pilot.json", {"model": model, "session_id": "synthetic-session", "interface": INTERFACE,
                                              "route_brief": ROUTE_BRIEF, "decisions": decisions})
        save_json(self.route / "inputs.json", inputs)
        save_json(self.route / "dispatch.json", dispatch)
        path = self.route / "observer/events.jsonl"
        with path.open("a") as stream:
            stream.write(json.dumps({"kind": "view", "t_ms": 0, "fields": {
                "source": "agent_reference", "pilot_model": model, "backend": INTERFACE},
                "source": INTERFACE})+"\n")
        self.reseal(lambda doc: (doc.update(provenance="agent_reference"), doc["files"].update({
            name: digest(self.route / name) for name in ("pilot.json", "inputs.json", "dispatch.json",
                                                        "observer/events.jsonl")})))
        labels = read_json(self.route / "annotations.json")
        for label in labels:
            label.update(source="agent_reference", author=model)
        save_json(self.route / "annotations.json", labels)
        annotate(self.route, 0, "negative", "Synthetic poor angle")
        annotate(self.route, 1, "station_prompt", "Synthetic station prompt")

    def test_agent_mode_matrix_and_export(self):
        from waw_harness.playerbot_recorder import checked_manifest, export, read_json
        self.make_agent_archive()
        for options in ({}, {"diagnostic": True}):
            with self.assertRaisesRegex(RecordingError, "Expected"):
                checked_manifest(self.route, **options)
            with self.assertRaisesRegex(RecordingError, "Expected"):
                export(self.route, self.root / "wrong", **options)
        result = checked_manifest(self.route, agent_reference=True)
        out = export(self.route, self.root / "agent-fixture", agent_reference=True)
        self.assertEqual(result["pilot_model"], "gpt-6.2-sol")
        self.assertEqual(read_json(out / "fixture.json")["pilot_model"], "gpt-6.2-sol")
        self.reseal(lambda doc: doc.update(provenance="human"))
        with self.assertRaisesRegex(RecordingError, "pilot"):
            checked_manifest(self.route)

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

    def test_agent_bounds_exclude_firearms_and_unbounded_melee(self):
        from waw_harness.playerbot_pilot import action_plan
        with self.assertRaises(RecordingError):
            action_plan({"kind": "hold", "key": "mouse1", "ms": 80})
        with self.assertRaises(RecordingError):
            action_plan({"kind": "melee", "taps": 13})
        self.assertEqual(action_plan({"kind": "melee", "taps": 2}),
                         [(0, "key_down", "v"), (80, "key_up", "v"),
                          (750, "key_down", "v"), (830, "key_up", "v")])


class ProfileTests(unittest.TestCase):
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
