"""Offline contracts for the #282 live scenario's pure helpers (``tests/scenarios/_acid_puddle_fx.py``)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parents[1]
for path in (REPO_ROOT / "scripts", REPO_ROOT / "tests" / "scenarios"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import _acid_puddle_fx as acid  # noqa: E402
from waw_harness.capture import Image  # noqa: E402
from waw_harness.logtail import LogTail  # noqa: E402
from waw_harness.scenarios import ScenarioFailure  # noqa: E402


def _image(width: int, height: int, paint) -> Image:
    rows = [bytes(c for x in range(width) for c in paint(x, y)) for y in range(height)]
    return Image(width=width, height=height, channels=3, rows=rows)


class TestFxLimitLines(unittest.TestCase):
    def test_coop_fx_report_keeps_line_numbers_and_limits_context(self) -> None:
        from waw_harness.client_log import fx_limit_report

        smash = "BZ_EVENT|SPECIAL_WAR_CLUB_SMASH|heavy=1;range_marks=5"
        warning = "FX_ELEM_LIMIT(2048) exceeded - not spawning fx elem"
        stage = "GAUNTLET_EVENT|STAGE_INIT|stage=2"
        log = "BZ_EVENT|ELEM_ACID_PUDDLE|active=1\r\n" + stage + "\r\n" + smash + "\r\n" + "noise\r\n" * 200
        self.assertEqual(fx_limit_report(log), {"count": 0, "samples": []})
        report = fx_limit_report(log + (warning + "\r\n") * 20)
        self.assertEqual(report["count"], 20)
        self.assertEqual(len(report["samples"]), 12)
        self.assertEqual(report["samples"][0], {
            "line": 204, "warning": warning,
            "events_before": [{"line": 2, "event": stage}, {"line": 3, "event": smash}],
        })

    def test_counts_every_engine_fx_limit_line_and_nothing_else(self) -> None:
        log = (
            "      dvar set bz_event BZ_EVENT|ELEM_ACID_PUDDLE|player=Host;active=8\r\n"
            "FX_ELEM_LIMIT(2048) exceeded - not spawning fx elem\r\n"
            "      dvar set cl_network_warning 0\n"
            "FX_SPOT_LIGHT_LIMIT(1) exceeded - not spawning spot light effect\n"
            "FX_ELEM_LIMIT(2048) exceeded - not spawning fx elem\n"
        )
        self.assertEqual(acid.fx_limit_lines(log), [
            "FX_ELEM_LIMIT(2048) exceeded - not spawning fx elem",
            "FX_SPOT_LIGHT_LIMIT(1) exceeded - not spawning spot light effect",
            "FX_ELEM_LIMIT(2048) exceeded - not spawning fx elem",
        ])
        self.assertEqual(acid.fx_limit_lines("BZ_EVENT|ROUND_START|round=13\n"), [])

    def test_accepts_spacing_variants_but_never_joins_warning_fragments(self) -> None:
        line = "fx_elem_limit ( 2048 )  exceeded - not spawning fx elem"
        log = f"^3WARNING: {line}\r\nFX_ELEM_LIMIT(2048)\nexceeded\nFX_ELEM_LIMIT(2048) exceededness\n"
        self.assertEqual(acid.fx_limit_lines(log), [line])

    def test_color_codes_count_as_a_warning_boundary_but_identifiers_do_not(self) -> None:
        from waw_harness.client_log import fx_limit_report

        warning = "FX_ELEM_LIMIT(2048) exceeded - not spawning fx elem"
        log = f"MY_{warning}\r\n^1{warning}\r\n"
        self.assertEqual(acid.fx_limit_lines(log), [warning])
        self.assertEqual(fx_limit_report(log)["samples"], [
            {"line": 2, "warning": "^1" + warning, "events_before": []},
        ])


class TestRoundPressure(unittest.TestCase):
    START = "BZ_EVENT|ROUND_START|round=12;t=12000\n"
    END = "BZ_EVENT|ROUND_START|round=13;t=81000\n"
    HIT = "BZ_EVENT|ELEM_ACID_PUDDLE|player=A;active=8;fx=green;floor_flash=1;glow=1\n"

    def test_sustained_guest_stream_passes_the_real_round_gate(self):
        from tests.test_bz_elem_new import BZ_ELEM_NEW_MOD, BZ_HOOKS_MOD, _setup_elem_new_env
        from tests.waw_sim.domains.new_elements import ElemNewFakeEntity

        _, gsc, _ = _setup_elem_new_env()
        guest = ElemNewFakeEntity("Guest", ent_num=1)
        gsc.players.append(guest)
        gsc.level.set_field("round_number", 12)
        gsc.bullet_trace_fn = lambda start, end: {"fraction": 1.0}
        # Five six-second holds, with half a second between refills.
        # A 150 ms watcher competes with 100 ms engine fire events.
        for burst in range(5):
            for ms in range(0, 6000, 50):
                gsc.sim_time_ms = 12000 + burst * 6500 + ms
                if ms % 150 == 0:
                    gsc.call(BZ_ELEM_NEW_MOD, "bz_elem_new_maybe_spawn_acid_stream_puddle", guest, acid.WEAPON)
                if ms % 100 == 0:
                    gsc.call(BZ_HOOKS_MOD, "bz_on_weapon_fired", guest, acid.WEAPON)
        tail = LogTail(None)
        tail.feed(self.START + "".join(e + "\n" for e in gsc.emitted_events) + self.END)
        stats, checks = acid.round_pressure(tail, 0, shooter="Guest")
        self.assertTrue(all(checks.values()), (checks, stats))
        self.assertEqual(stats["puddles"], 70)
        self.assertEqual(stats["puddles_at_cap"], 63)

    def test_batch_can_include_puddles_on_both_sides_of_each_round_marker(self):
        tail = LogTail(None)
        tail.feed(self.START + self.HIT + self.END)
        cursor = tail.cursor()
        tail.feed(self.HIT + self.START + self.HIT)
        tail.feed(self.HIT.replace("flash=1", "flash=0") * 59 + self.END + self.HIT)
        stats, checks = acid.round_pressure(tail, cursor, shooter="A")
        self.assertEqual(stats["puddles"], 60)
        self.assertEqual(stats["floor_flash_requests"], 1)
        self.assertEqual(stats["floor_flashes_skipped"], 59)
        self.assertEqual(stats["puddles_at_cap"], 60)
        self.assertTrue(all(checks.values()), checks)
        self.assertFalse(acid.round_pressure(tail, cursor, shooter="B")[1]["guest_only"])

    def test_missing_or_interrupted_round_never_scores(self):
        for log in (self.END, self.START, self.START + self.START + self.END):
            tail = LogTail(None)
            tail.feed(log)
            with self.assertRaises(ScenarioFailure):
                acid.round_pressure(tail, 0)

    def test_reject_bad_counter_incomplete_telemetry_and_missing_glow(self):
        for key, change in (("puddles_held_at_cap", ("active=8", "active=9")),
                            ("nearby_flashes_shared", ("flash=1", "flash=?")),
                            ("every_puddle_has_a_glow", ("glow=1", "glow=0"))):
            tail = LogTail(None)
            tail.feed(self.START + (self.HIT + self.HIT.replace("flash=1", "flash=0")) * 30
                      + self.HIT.replace(*change) + self.END)
            self.assertFalse(acid.round_pressure(tail, 0)[1][key])


class TestSprayClock(unittest.TestCase):
    def _run(self, rate, succeeds_at):
        elapsed = 0.0

        def advance(seconds):
            nonlocal elapsed
            elapsed += seconds

        ctx = MagicMock()
        ctx.send.side_effect = lambda command: SimpleNamespace(
            ack=SimpleNamespace(fields={"t": str(17000 + int(rate * elapsed * 1000))}))
        with patch.object(acid.time, "monotonic", lambda: elapsed), patch.object(acid.time, "sleep", advance):
            passed = acid._spray(ctx, acid.STANDS["prototype"], lambda: elapsed >= succeeds_at, 12)
        ctx.input.hold_button.return_value.__exit__.assert_called_once()
        return passed, elapsed

    def test_slow_renderer_does_not_spend_the_game_clock_on_wall_time(self):
        self.assertEqual(self._run(0.5, 17), (True, 17))
        self.assertEqual(self._run(1, 17), (False, 12))

    def test_stopped_game_clock_is_bounded_and_releases_input(self):
        self.assertEqual(self._run(0, 99), (False, 12 * acid.WALL_FACTOR))


class TestGlowFrames(unittest.TestCase):
    def test_slow_first_still_does_not_delay_second_check(self):
        ctx = MagicMock()
        clock = 12400
        snaps = []

        def wait(_, tick):
            nonlocal clock
            clock = max(clock, tick)

        def capture(label):
            nonlocal clock
            snaps.append((label, clock))
            if label == "glow_0":
                clock += 850
            return SimpleNamespace(path=label)

        ctx.capture.side_effect = capture
        with patch.object(acid, "game_ms", lambda _: clock), patch.object(acid, "wait_until_ms", wait), \
                patch.object(acid, "motion"), patch.object(acid, "read_png", lambda name: name):
            self.assertEqual(acid._glow_frames(ctx), ("glow_baseline", ["glow_0", "glow_1"], "glow_cleared"))
        self.assertEqual(snaps, [("glow_baseline", 19400), ("glow_0", 26400), ("glow_1", 27400),
                                 ("glow_cleared", 30400)])
        ctx.input.hold_button.return_value.__exit__.assert_called_once()
        ctx.require.assert_called_once_with("glow_window", True, "[3850, 4000]")


class TestGreenFraction(unittest.TestCase):
    def test_bare_grey_floor_reads_zero(self) -> None:
        self.assertEqual(acid.green_fraction(_image(40, 40, lambda x, y: (90, 95, 92))), 0.0)

    def test_a_green_glow_patch_reads_its_share_of_the_region(self) -> None:
        # Region (0,0)-(1,1); a 20x10 patch of glow green in a 40x40 frame is 200/1600 = 1/8 of it.
        glow = _image(40, 40, lambda x, y: (60, 220, 90) if x < 20 and y < 10 else (90, 95, 92))
        self.assertAlmostEqual(acid.green_fraction(glow, (0.0, 0.0, 1.0, 1.0), step=1), 0.125)

    def test_white_hot_and_yellow_light_is_not_acid_green(self) -> None:
        hot = _image(10, 10, lambda x, y: (250, 255, 240) if x % 2 else (230, 240, 60))
        self.assertEqual(acid.green_fraction(hot, (0.0, 0.0, 1.0, 1.0), step=1), 0.0)


class TestGlowGain(unittest.TestCase):
    def test_der_riese_requires_the_bright_pixels_to_stay_green_in_both_stills(self):
        floor = _image(40, 40, lambda x, y: (44, 43, 45))
        white = _image(40, 40, lambda x, y: (240, 240, 215))
        green = _image(40, 40, lambda x, y: (45, 220, 42))
        self.assertEqual(acid.stable_glow_gain(floor, white, white, floor), 1.0)
        for first, second in ((white, white), (green, white), (white, green)):
            self.assertEqual(acid.stable_glow_gain(floor, first, second, floor, require_green=True), 0.0)
        self.assertEqual(acid.stable_glow_gain(floor, green, green, floor, require_green=True), 1.0)

    def test_only_the_same_patch_brighter_than_both_clear_frames_counts(self):
        floor = _image(80, 80, lambda x, y: (44, 43, 45))
        left = _image(80, 80, lambda x, y: (190, 180, 80) if x < 28 else (44, 43, 45))
        right = _image(80, 80, lambda x, y: (190, 180, 80) if x >= 28 else (44, 43, 45))
        both = _image(80, 80, lambda x, y: (190, 180, 80))
        # A change of illumination is still visible after the puddle expires.
        self.assertGreater(acid.glow_gain(floor, right), acid.GLOW_MIN_GAIN)
        self.assertEqual(acid.stable_glow_gain(floor, right, right, right), 0)
        self.assertEqual(acid.stable_glow_gain(right, right, right, floor), 0)
        self.assertEqual(acid.stable_glow_gain(floor, left, right, floor), 0)
        # Only the left third turns off again. Mixed lighting must not hide the real glow.
        self.assertAlmostEqual(acid.stable_glow_gain(floor, both, both, right), 1 / 3)
        self.assertAlmostEqual(acid.stable_glow_gain(floor, left, both, floor), 1 / 3)

    def test_resized_or_missing_floor_cannot_confirm_a_glow(self):
        floor = _image(80, 80, lambda x, y: (0, 0, 0))
        glow = _image(80, 80, lambda x, y: (170, 230, 210))
        changed = _image(78, 80, lambda x, y: (0, 0, 0))
        self.assertEqual(acid.stable_glow_gain(floor, glow, glow, changed), 0)

    def test_counts_only_pixels_that_brighten_over_the_bare_floor(self) -> None:
        floor = _image(40, 40, lambda x, y: (80, 80, 80))
        # A 10x10 pale glow (+120 luma) and a 10x10 patch that darkens (a corpse moving in) in a 40x40 frame.
        frame = _image(40, 40, lambda x, y: (200, 210, 180) if x < 10 and y < 10 else (20, 20, 20) if x >= 30 and y >= 30 else (80, 80, 80))
        self.assertAlmostEqual(acid.glow_gain(floor, frame, (0.0, 0.0, 1.0, 1.0), step=1), 100 / 1600)
        self.assertEqual(acid.glow_gain(floor, floor, (0.0, 0.0, 1.0, 1.0), step=1), 0.0)

    def test_a_faint_shimmer_below_the_rise_is_not_a_glow(self) -> None:
        floor = _image(20, 20, lambda x, y: (80, 80, 80))
        shimmer = _image(20, 20, lambda x, y: (110, 115, 105))
        self.assertEqual(acid.glow_gain(floor, shimmer, (0.0, 0.0, 1.0, 1.0), step=1), 0.0)


if __name__ == "__main__":
    unittest.main()
