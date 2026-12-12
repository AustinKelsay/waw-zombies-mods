"""Art recordings follow the simulation clock even when software rendering falls behind."""

from contextlib import contextmanager, nullcontext
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT / "scripts", ROOT / "tests" / "scenarios"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import art_capture as art  # noqa: E402
from waw_harness.capture import Image  # noqa: E402


class TestStationGlass(unittest.TestCase):
    def test_each_station_only_accepts_its_own_glass(self):
        colours = {"perks": (62, 180, 113), "class": (40, 93, 177),
                   "arsenal": (142, 80, 31), "pap": (133, 85, 172)}
        for width in (160, 214):
            for name, colour in colours.items():
                row = bytearray(width * 3)
                x = width // 2
                row[3 * x:3 * x + 3] = bytes(colour)
                rows = [bytes(width * 3)] * 120
                rows[48] = bytes(row)
                image = Image(width, 120, 3, rows)
                for station in colours:
                    self.assertEqual(art.station_light_pixels(image, station), int(name == station))

    def test_press_rollers_cannot_pass_for_a_lit_header(self):
        rows = [bytes(160 * 4)] * 120
        rows[57:75] = [bytes((215, 132, 252, 255)) * 160] * 18
        self.assertEqual(art.station_light_pixels(Image(160, 120, 4, rows), "pap"), 0)


class TestArtCaptureTiming(unittest.TestCase):
    def test_slow_game_waits_until_target(self):
        ctx = Mock()
        with patch.object(art, "game_ms", side_effect=(400, 1400, 1900, 2000)) as clock, \
                patch.object(art.time, "sleep") as pause:
            art.wait_until_ms(ctx, 2000)
        self.assertEqual(clock.call_count, 4)
        self.assertEqual([call.args[0] for call in pause.call_args_list], [1.0, 0.6, 0.1])
        ctx.fail.assert_not_called()

    def test_stalled_clock_fails_instead_of_hanging(self):
        ctx = Mock()
        with patch.object(art.time, "monotonic", side_effect=(20, 81)):
            art.wait_until_ms(ctx, 1600)
        ctx.fail.assert_called_once()

    def test_reload_keeps_recording_after_the_counter_refills(self):
        for name, expected in (("bz_cryo_cannon", 9150), ("bz_multi_crossbow", 5150)):
            with self.subTest(weapon=name):
                ctx = Mock()
                ctx.input.hold_button.return_value = nullcontext()
                with (
                    patch.object(art, "motion", return_value=nullcontext()) as recording,
                    patch.object(art, "held_clip", side_effect=(6, 5, 6)),
                    patch.object(art.time, "sleep"),
                    patch.object(art, "game_ms", side_effect=(1000, 2500)),
                    patch.object(art, "wait_until_ms") as wait,
                ):
                    art.capture_reload(ctx, name)
                self.assertTrue(recording.call_args.kwargs["stop_on_exit"])
                self.assertEqual([c.args[1] for c in wait.call_args_list], [2000, expected])
                self.assertTrue(all(c.args[1] for c in ctx.require.call_args_list))

    def test_portal_clip_includes_closing_cue_and_expiry(self):
        ctx = Mock()
        ctx.wait_event.return_value.fields = {"duration": "8"}
        ctx.step.return_value = nullcontext()
        ctx.input.hold_button.return_value = nullcontext()
        markers = []

        @contextmanager
        def record(ctx, name, limit, *, stop_on_exit):
            self.assertTrue(stop_on_exit)
            markers.append(name)
            yield
            markers.append("stop")

        ctx.capture.side_effect = markers.append
        with (
            patch.object(art, "motion", record),
            patch.object(art.common, "buy_from_wall"),
            patch.object(art.common, "stand_at"),
            patch.object(art, "equip"),
            patch.object(art, "game_ms", return_value=2500),
            patch.object(art.time, "sleep"),
            patch.object(art, "wait_until_ms", side_effect=lambda _, t: markers.append(t)),
        ):
            art.capture_portal(ctx)
        self.assertEqual(markers, ["vm_bz_portal_grenade", "portal_throw", 4100, "portal_settled",
                                   11000, "portal_closed", "stop"])
