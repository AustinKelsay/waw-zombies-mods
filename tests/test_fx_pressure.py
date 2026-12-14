"""Offline contracts for the #282 FX pool pressure report."""

from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "fx_pressure.py"
sys.path.insert(0, str(SCRIPT.parent))
import fx_pressure  # noqa: E402

WARNING = "FX_ELEM_LIMIT(2048) exceeded - not spawning fx elem"


class FxPressureTests(unittest.TestCase):
    def test_color_prefix_and_warning_boundaries(self) -> None:
        report, bursts = fx_pressure.analyze(f"MY_{WARNING}\n^1{WARNING}\n")
        self.assertEqual(report.warning_lines, 1)
        self.assertEqual(bursts[0].first_line, 2)

    def test_actual_warning_lines_count_once_and_bursts_split_at_same_map_reload(self) -> None:
        report, bursts = fx_pressure.analyze(
            "Loading fastfile 'nazi_zombie_sumpf_load'\n"
            "GAUNTLET_EVENT|ROUND_START|round=17;name=PlayerName\n"
            f"{WARNING}\n{WARNING} {WARNING}\n"
            "Loading fastfile 'nazi_zombie_sumpf_load'\n"
            f"{WARNING}\n",
            burst_gap_lines=20,
        )
        self.assertEqual(report.warning_lines, 3)
        self.assertEqual(report.map_counts, {"nazi_zombie_sumpf": 3})
        self.assertEqual([b.warning_lines for b in bursts], [2, 1])
        self.assertEqual([b.epoch for b in bursts], [1, 2])
        self.assertEqual([b.opening_round for b in bursts], [17, None])
        self.assertEqual(bursts[0].markers, ("GAUNTLET_EVENT ROUND_START",))
        self.assertEqual(bursts[1].markers, ())

    def test_only_latest_start_before_first_warning_determines_opening_round(self) -> None:
        _, bursts = fx_pressure.analyze(
            "dvar set bz_event BZ_EVENT|ROUND_START|round=8;t=3000;epoch=private\n"
            f"{WARNING}\nBZ_EVENT|ROUND_START|round=9\n{WARNING}\n"
            "BZ_EVENT|ROUND_START|round=10not-a-number;name=private\n"
            "unrelated\n" + WARNING,
            burst_gap_lines=1,
        )
        self.assertEqual([b.opening_round for b in bursts], [8, None])
        self.assertIn("starts in round 8", fx_pressure._format_burst(1, bursts[0]))
        self.assertIn("round unknown", fx_pressure._format_burst(2, bursts[1]))
        self.assertNotIn("private", fx_pressure._format_burst(1, bursts[0]))

    def test_request_counts_skip_truncated_lines_and_older_builds(self) -> None:
        prefix = "dvar set bz_event BZ_EVENT|ELEM_ACID_PUDDLE|player=private;active=8;fx=secret"
        rows = [prefix + suffix + "\r\n" for suffix in (
            ";floor_flash=1;glow=1", ";floor_flash=0;glow=1", ";floor_flash=0;glow=0",
            "", ";floor_flash=1;glow=", ";floor_flash=10;glow=1",
        )]
        summary, bursts = fx_pressure.scan_lines(rows)
        self.assertEqual(bursts, ())
        self.assertEqual((summary.puddles, summary.measured_puddles), (6, 3))
        self.assertEqual((summary.floor_flashes, summary.glows), (1, 2))
        with patch("builtins.print") as printed:
            fx_pressure._print_scan("host", rows, burst_gap_lines=10, context_lines=10)
            fx_pressure._print_scan("guest", [prefix], burst_gap_lines=10, context_lines=10)
        report = "\n".join(call.args[0] for call in printed.call_args_list)
        self.assertIn("3/6 logged puddles: 1 floor flashes, 2 glows", report)
        self.assertIn("request counts unavailable", report)
        self.assertNotIn("private", report)
        self.assertNotIn("secret", report)

    def test_burst_context_includes_nearby_events_before_and_after(self) -> None:
        report, bursts = fx_pressure.analyze(
            "Loading fastfile 'nazi_zombie_factory_load'\n"
            "BZ_EVENT|BEFORE|player=PrivateName\n"
            f"{WARNING}\n"
            "GAUNTLET_EVENT|AFTER|player=OtherName\n",
            context_lines=4,
        )
        self.assertEqual(report.warning_lines, 1)
        self.assertEqual(bursts[0].markers, ("BZ_EVENT BEFORE", "GAUNTLET_EVENT AFTER"))
        rendered = fx_pressure._format_burst(1, bursts[0])
        self.assertNotIn("PrivateName", rendered)
        self.assertNotIn("OtherName", rendered)

    def test_shutdown_clears_map_and_event_context_and_splits_burst(self) -> None:
        report, bursts = fx_pressure.analyze(
            "Loading fastfile 'nazi_zombie_asylum_load'\n"
            "BZ_EVENT|BEFORE_SHUTDOWN|secret=abc\n"
            f"{WARNING}\n"
            "----- Server Shutdown -----\n"
            f"{WARNING}\n",
            burst_gap_lines=30,
        )
        self.assertEqual([b.map_name for b in bursts], ["nazi_zombie_asylum", "unknown-map"])
        self.assertEqual([b.warning_lines for b in bursts], [1, 1])
        self.assertEqual(bursts[1].markers, ())
        self.assertEqual(report.map_counts, {"nazi_zombie_asylum": 1, "unknown-map": 1})

    def test_context_and_marker_retention_are_bounded(self) -> None:
        text = "Loading fastfile 'nazi_zombie_factory_load'\n"
        text += "".join(f"BZ_EVENT|EVENT_{i}|ignored={i}\n" for i in range(30))
        text += WARNING + "\n"
        _, bursts = fx_pressure.analyze(text, context_lines=100)
        self.assertEqual(len(bursts[0].markers), fx_pressure.MAX_MARKERS_PER_BURST)
        self.assertTrue(all(len(marker) <= 64 for marker in bursts[0].markers))

    def test_markers_can_be_near_the_second_hit_inside_a_burst(self) -> None:
        _, bursts = fx_pressure.analyze(
            f"{WARNING}\nblank\nblank\nBZ_EVENT|ELEM_ACID_PUDDLE|private=contents\n{WARNING}\n",
            context_lines=1, burst_gap_lines=5,
        )
        self.assertEqual(len(bursts), 1)
        self.assertEqual(bursts[0].markers, ("BZ_EVENT ELEM_ACID_PUDDLE",))

    def test_nearest_distinct_markers_win_even_with_dense_telemetry(self) -> None:
        text = "".join(f"BZ_EVENT|EV_{i}|payload=x\n" for i in range(30))
        text += WARNING + "\nBZ_EVENT|EV_28|payload=duplicate\nBZ_EVENT|CLOSE|payload=y\n"
        _, bursts = fx_pressure.analyze(text)
        self.assertEqual(len(bursts[0].markers), 5)
        self.assertIn("BZ_EVENT EV_29", bursts[0].markers)
        self.assertIn("BZ_EVENT CLOSE", bursts[0].markers)
        self.assertNotIn("BZ_EVENT EV_0", bursts[0].markers)

    def test_zero_hits_still_reports_observed_maps(self) -> None:
        report, bursts = fx_pressure.analyze(
            "Loading fastfile 'nazi_zombie_prototype_load'\n"
            "------ Server Initialization ------\n"
        )
        self.assertEqual(report.warning_lines, 0)
        self.assertEqual(report.burst_count, 0)
        self.assertEqual(bursts, ())
        self.assertEqual(report.maps_seen, ("nazi_zombie_prototype",))

    def test_unknown_map_names_are_hidden(self) -> None:
        _, bursts = fx_pressure.analyze(
            "Loading fastfile 'private_user_map_load'\n" + WARNING + "\n"
        )
        self.assertEqual(bursts[0].map_name, "unknown-map")
        self.assertNotIn("private_user_map", fx_pressure._format_burst(1, bursts[0]))

    def test_scan_consumes_iterable_once_and_emits_bursts_incrementally(self) -> None:
        consumed: list[int] = []

        def source():
            for index, line in enumerate((WARNING, "gap\n", WARNING)):
                consumed.append(index)
                yield line

        emitted = []
        summary, stored = fx_pressure.scan_lines(source(), burst_gap_lines=0, on_burst=emitted.append)
        self.assertEqual(consumed, [0, 1, 2])
        self.assertEqual(summary.warning_lines, 2)
        self.assertEqual(summary.burst_count, 2)
        self.assertEqual(stored, ())
        self.assertEqual(len(emitted), 2)

    def test_cli_streams_plain_log_and_redacts_input_identifiers(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "host-console.log"
            path.write_text(
                "Loading fastfile 'nazi_zombie_sumpf_load'\n"
                "BZ_EVENT|ROUND_START|player=secretName\n" + WARNING + "\n",
                encoding="latin1",
            )
            with patch("sys.stdout") as stdout, patch("sys.stderr") as stderr:
                code = fx_pressure.main([str(path)])
                output = "".join(call.args[0] for call in stdout.write.call_args_list if call.args)
            self.assertEqual(code, 0)
            self.assertEqual(stderr.write.call_count, 0)
            self.assertIn("host:", output)
            self.assertIn("1 warning line(s)", output)
            self.assertNotIn(str(path), output)
            self.assertNotIn("secretName", output)

    def test_zip_reads_only_recognized_log_basenames_without_extraction(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "guest-evidence.zip"
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("logs/host-console.log", WARNING + "\n")
                archive.writestr("logs/console_mod_0.log", "Loading fastfile 'nazi_zombie_factory_load'\n")
                archive.writestr("logs/private.txt", "DO_NOT_READ_OR_PRINT")
            with patch("sys.stdout") as stdout, patch("sys.stderr") as stderr:
                code = fx_pressure.main([str(path)])
                output = "".join(call.args[0] for call in stdout.write.call_args_list if call.args)
            self.assertEqual(code, 0)
            self.assertEqual(stderr.write.call_count, 0)
            self.assertIn("host:", output)
            self.assertIn("guest/client:", output)
            self.assertNotIn("private.txt", output)
            self.assertNotIn("DO_NOT_READ_OR_PRINT", output)
            self.assertNotIn(str(path), output)

    def test_zip_size_limits_fail_closed_without_echoing_path(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "input.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("console.log", "a longer than one byte")
            with patch.object(fx_pressure, "MAX_ZIP_MEMBER_BYTES", 1), patch("sys.stderr") as stderr:
                code = fx_pressure.main([str(path)])
                output = "".join(call.args[0] for call in stderr.write.call_args_list if call.args)
            self.assertEqual(code, 2)
            self.assertNotIn(str(path), output)

    def test_repeated_guests_and_installations_keep_distinct_anonymous_labels(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            first = Path(temp_dir) / "client-console.log"
            first.write_text(WARNING + "\n")
            bundle = Path(temp_dir) / "guest-name.zip"
            with zipfile.ZipFile(bundle, "w") as archive:
                archive.writestr("private-name/mod.console.log", WARNING)
                archive.writestr("other-name/mod.console.log", "No warnings")
            with patch("sys.stdout") as stdout:
                self.assertEqual(fx_pressure.main([str(first), str(bundle)]), 0)
                output = "".join(call.args[0] for call in stdout.write.call_args_list if call.args)
            self.assertIn("log1 / guest/client:", output)
            self.assertIn("archive2-log1 / guest/client (mod):", output)
            self.assertIn("archive2-log2 / guest/client (mod):", output)
            self.assertNotIn("-name", output)

    def test_oversized_plain_and_zipped_lines_are_never_scored_as_clean(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "private-console.log"
            path.write_text("private contents" * 20 + WARNING)
            bundle = path.with_suffix(".zip")
            with zipfile.ZipFile(bundle, "w") as archive:
                archive.write(path, "logs/mod.console.log")
            for source in (path, bundle):
                with self.subTest(source=source.suffix), patch.object(fx_pressure, "MAX_LINE_BYTES", 128, create=True):
                    with patch("sys.stdout") as stdout, patch("sys.stderr") as stderr:
                        self.assertEqual(fx_pressure.main([str(source)]), 2)
                        output = "".join(call.args[0] for call in stdout.write.call_args_list if call.args)
                        errors = "".join(call.args[0] for call in stderr.write.call_args_list if call.args)
                    self.assertIn("line exceeds", errors)
                    self.assertNotIn("total:", output)
                    self.assertNotIn("private", output + errors)

    def test_reads_both_native_windows_bundle_logs_and_labels_them_separately(self) -> None:
        # Keep in step with waw_harness.win_client.collect_bundle.
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "private-session.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("logs/mod.console.log", WARNING + "\n" + WARNING)
                archive.writestr("logs/main.console.log", "No warnings\n")
                archive.writestr("logs/other.console.log", WARNING)
            with patch("sys.stdout") as stdout:
                code = fx_pressure.main([str(path)])
                output = "".join(call.args[0] for call in stdout.write.call_args_list if call.args)
            self.assertEqual(code, 0)
            self.assertIn("guest/client (mod)", output)
            self.assertIn("guest/client (main)", output)
            self.assertIn("2 warning line(s)", output)
            self.assertIn("0 warning line(s)", output)
            self.assertEqual(output.count("total:"), 2)
            self.assertNotIn("private-session", output)

    def test_zip_without_console_evidence_cannot_pass_as_zero_drops(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "no-log.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("manifest.json", "{}")
            with patch("sys.stderr") as stderr:
                self.assertEqual(fx_pressure.main([str(path)]), 2)
                self.assertNotIn("no-log", str(stderr.write.call_args_list))

    def test_line_windows_must_be_nonnegative(self) -> None:
        with self.assertRaises(ValueError):
            fx_pressure.analyze("", burst_gap_lines=-1)
        with self.assertRaises(ValueError):
            fx_pressure.analyze("", context_lines=fx_pressure.MAX_CONTEXT_LINES + 1)


if __name__ == "__main__":
    unittest.main()
