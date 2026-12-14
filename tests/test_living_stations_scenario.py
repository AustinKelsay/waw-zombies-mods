"""Play a slow screenshot back against the payment and press probes."""

import math
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT / "scripts", ROOT / "tests" / "scenarios"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import _room_motion as pixels  # noqa: E402
import _perk_drink as bottles  # noqa: E402
import _roguelite as rogue  # noqa: E402
import living_stations  # noqa: E402
import parity_waits_for_station as parity  # noqa: E402
import press_cycle  # noqa: E402
import smoke_station_open as smoke  # noqa: E402
from waw_harness.logtail import LogTail  # noqa: E402


class TestStationParity(unittest.TestCase):
    def context(self):
        ctx = Mock()
        ctx.tail = LogTail(None)
        ctx.evidence.steps = []

        def wait(family, name, *, since, timeout_s, **fields):
            result = ctx.tail.first_since(since, family, name, **fields)
            self.assertIsNotNone(result, name)
            return result

        ctx.wait_event.side_effect = wait
        ctx.require.side_effect = lambda label, ok, detail="": self.assertTrue(ok, label)
        return ctx

    def test_parity_delay_uses_the_round_clock_without_f11_in_the_open_menu(self):
        for t, early_ack, failure in ((7950, False, None), (3000, False, "past_parity_delay"),
                                      (7950, True, "no_handshake_while_station_open")):
            with self.subTest(t=t, early_ack=early_ack):
                ctx = self.context()
                ctx.tail.feed("BZ_EVENT|STATION_OPEN|station=perks;menu=bz_station_perks\n")
                opened = ctx.tail.first_since(0, "BZ_EVENT", "STATION_OPEN")
                if early_ack:
                    ctx.tail.feed("BZ_EVENT|BUILD_PARITY_ACK|match=1\n")
                ctx.tail.feed(f"BZ_EVENT|ROUND_START|round=1;t={t}\n")
                if failure:
                    with self.assertRaisesRegex(AssertionError, failure):
                        parity.wait_past_handshake(ctx, opened, 1350)
                else:
                    parity.wait_past_handshake(ctx, opened, 1350)
                ctx.send.assert_not_called()
                ctx.input.press.assert_not_called()

    def test_parity_can_finish_inside_the_drink_only_after_the_menu_closes(self):
        opened = "STATION_OPEN|station=perks;menu=bz_station_perks"
        bought = "STATION_PURCHASE|item=juggernog;status=ok;menu=bz_station_perks"
        closed = "STATION_CLOSE|menu=bz_station_perks;reason=drink"
        ack = "BUILD_PARITY_ACK|match=1"
        drink = "PERK_DRINK|perk=juggernog;result=applied"

        def replay(events, exercised=True):
            ctx = self.context()
            for event in events:
                family = "GAUNTLET_EVENT" if event == drink else "BZ_EVENT"
                ctx.tail.feed(f"{family}|{event}\n")

            parity.check_handshake(ctx, ctx.tail.first_since(0, "BZ_EVENT", "STATION_OPEN"),
                                   ctx.tail.first_since(0, "BZ_EVENT", "STATION_PURCHASE"), exercised)

        replay([opened, bought, closed, ack, drink])
        replay([opened, bought, closed, drink, ack])
        replay([ack, opened, bought, closed, drink], exercised=False)
        for bad in (
            [opened, bought, ack, closed, drink],
            [opened, ack, bought, closed, ack, drink],
            [opened, bought, closed, drink],
            [opened, bought, closed, ack.replace("=1", "=0"), drink],
            [opened, bought, closed.replace("perks", "pap"), ack, drink],
            [opened, bought, closed.replace("drink", "escape"), ack, drink],
            [opened, bought, closed.replace("perks", "pap"), closed, ack, drink],
        ):
            with self.subTest(events=bad), self.assertRaises(AssertionError):
                replay(bad)

    def test_smoke_follows_a_close_already_delivered_with_the_purchase_without_pausing(self):
        ctx = self.context()
        ctx.tail.feed("BZ_EVENT|STATION_CLOSE|menu=bz_station_perks;reason=drink\n")
        ctx.tail.feed("BZ_EVENT|STATION_PURCHASE|item=juggernog;menu=bz_station_perks;status=ok\n")
        bought = ctx.tail.first_since(0, "BZ_EVENT", "STATION_PURCHASE")

        with patch.object(smoke.time, "sleep"):
            with self.assertRaisesRegex(AssertionError, "STATION_CLOSE"):
                smoke.follow_purchase(ctx, bought)
            ctx.tail.feed("BZ_EVENT|STATION_CLOSE|menu=bz_station_perks;reason=drink\n")
            with self.assertRaisesRegex(AssertionError, "PERK_DRINK"):
                smoke.follow_purchase(ctx, bought)
            ctx.tail.feed("GAUNTLET_EVENT|PERK_DRINK|perk=juggernog;result=applied\n")
            smoke.follow_purchase(ctx, bought)
        ctx.input.press.assert_not_called()


class TestStationSampling(unittest.TestCase):
    def test_roguelite_watches_the_intro_during_prep_before_the_hut_fills(self):
        ctx = Mock()
        ctx.evidence.steps = []
        ctx.tail.map_cursor.return_value = 48
        order = []
        ctx.wait_event.side_effect = lambda family, name, **kw: order.append(name)
        ctx.send.side_effect = order.append
        with (patch.object(rogue.common, "arrange_solo") as arrange,
              patch.object(living_stations, "game_ms", side_effect=[3300, 14650]),
              patch.object(living_stations.views, "wait_lit", side_effect=lambda *_: order.append("lit") or 27)):
            rogue.arrange_room(ctx)
        arrange.assert_called_once_with(ctx, points=rogue.FUNDS, freeze=False)
        self.assertEqual(order, ["lit", "ROUND_START", "freeze_ai 1"])
        ctx.require.assert_called_once_with("visible_playfield", True, str({"start_ms": 3300, "end_ms": 14650, "luma": 27}))
        self.assertEqual(ctx.wait_event.call_args.kwargs["since"], 48)

    def test_roguelite_lamp_camera_stays_in_the_aisle_beside_quick_revive(self):
        # Shifting all four cameras with their brackets put the Verrückt
        # lens inside the stock machine at x=1158. Its front hid the tube.
        self.assertEqual(living_stations.room_stand("asylum", True), (1144, 386, 65))
        for short, (_, fixed, _, _) in living_stations.ROOM_VIEWS.items():
            self.assertEqual(living_stations.room_stand(short, False), fixed)
            if short != "asylum":
                offset = tuple(b - a for a, b in zip(living_stations.ROOM_BRACKETS[short],
                                                     living_stations.VENDING_BRACKETS[short]))
                self.assertEqual(living_stations.room_stand(short, True), tuple(a + b for a, b in zip(fixed, offset)))

    def test_switch_requires_a_parked_indicator_after_the_last_accent(self):
        ctx = Mock()
        ctx.evidence.steps = []
        ctx.require.side_effect = lambda label, ok, detail: self.assertTrue(ok, label)
        ready = dict(time="13600", beat="10000", mains="1", indicator="bz_room_contact", lift="21")
        ctx.probe.side_effect = [dict(ready, time="10350"), dict(ready, lift="0"), ready]
        living_stations.require_room_supply(ctx, "asylum", True)
        self.assertEqual(ctx.probe.call_count, 3)
        ctx.probe.side_effect = None
        ctx.probe.return_value = dict(ready, mains="0")
        with patch.object(living_stations.time, "monotonic", side_effect=[0, 31]):
            with self.assertRaisesRegex(AssertionError, "mains_on"):
                living_stations.require_room_supply(ctx, "asylum", True)

    def test_wall_indicators_have_distinct_powered_and_unpowered_rest_positions(self):
        for short, peak, parked in (("asylum", 2.1, 2.1), ("factory", 3, 1.1)):
            for powered in (True, False):
                values = [(900, peak), (1600, 0), (3400, parked if powered else 0)]
                self.assertTrue(all(living_stations.indicator_checks(short, values, powered).values()))
                self.assertFalse(all(living_stations.indicator_checks(short, values, not powered).values()))
                self.assertFalse(all(living_stations.indicator_checks(short, values[::2], powered).values()))
        water = [(550, 2.8), (1500, 2.4), (2600, 2.6), (3400, 0)]
        self.assertTrue(all(living_stations.indicator_checks("sumpf", water, False).values()))
        for i in range(4):
            self.assertFalse(all(living_stations.indicator_checks("sumpf", water[:i] + water[i + 1:], False).values()))

    def test_rack_traces_require_real_turns_and_one_complete_delivery(self):
        self.assertTrue(rogue.rack_pose_ok("200,0,12,0,0,0", "open"))
        self.assertTrue(rogue.rack_pose_ok("200,200,0,0,0,0", "off"))
        self.assertTrue(rogue.rack_pose_ok("0,0,0,78,13,0", "vend"))
        self.assertTrue(rogue.rack_pose_ok("0,0,0,0,0,0", "ready"))
        for row, action in (("200,0,0,0,0,0", "open"), ("200,200,0,78,10,0", "off"),
                            ("0,0,0,78,0,0", "vend"), ("0,0,0,78,12,76", "vend"),
                            ("0,0,0,78,37,0", "vend"), ("0,0,0,75,15,0", "ready"),
                            ("0,0,0,0,0,0", "vend"), ("", "ready")):
            self.assertFalse(rogue.rack_pose_ok(row, action), (row, action))

    def test_press_needs_two_opposing_rollers_that_brake_at_home(self):
        turns = [(60, 300), (135, -135), (280, 80), (361, -360), (720, 0)]
        self.assertTrue(all(press_cycle.roller_checks(turns).values()))
        for fault in ([(0, 0)] * 5, [(a, a) for a, _ in turns],
                      [(a, 0) for a, _ in turns], turns[:-2]):
            self.assertFalse(all(press_cycle.roller_checks(fault).values()), fault)

    def test_flywheel_must_track_the_rollers_through_wrap_and_stop(self):
        turns = [(60, 300), (141, -141), (280, 80), (359, 1), (720, 0)]
        wheel = [270, -211, 300, -538, 0]
        self.assertTrue(all(press_cycle.drive_checks(turns, wheel).values()))
        for bad in [[0] * 5, [a for a, _ in turns], [*wheel[:-1], 180], wheel[::-1]]:
            self.assertFalse(all(press_cycle.drive_checks(turns, bad).values()))

    def test_fittings_must_move_in_phase_and_actually_return(self):
        for sid, rows, fault in (
            ("perks", [dict(tap=360, flow="0", pour=0), dict(tap=22, flow="1", pour=34),
                       dict(tap=0, flow="0", pour=0)], dict(flow="1")),
            ("class", [dict(reader=0, class_travel=0), dict(reader=94, class_travel=8.6),
                       dict(reader=188, class_travel=17.2), dict(reader=0, class_travel=0)], dict(reader=30)),
            ("arsenal", [dict(till=0, screen=0), dict(till=37, screen=224),
                         dict(till=0, screen=0)], dict(till=3)),
        ):
            self.assertTrue(all(living_stations.fitting_checks(sid, rows).values()), sid)
            for bad in ([rows[0]] * 4, rows[:-1], [rows[0] | fault, *rows[1:]] if sid != "arsenal"
                        else [rows[0], rows[1] | dict(screen=0), rows[2]]):
                self.assertFalse(all(living_stations.fitting_checks(sid, bad).values()), (sid, bad))

    def test_returning_dust_must_restore_orientation_even_if_its_position_is_right(self):
        # Both pivots are already drifting again when the last probe runs.
        sample = dict(dust=math.hypot(3.8, 3.5) / 2, dust_roll=23,
                      far_dust=math.hypot(3.8, 2.45) / 4, far_dust_roll=131)
        errors = living_stations.dust_roll_errors(sample)
        self.assertLess(max(errors.values()), 0.01)
        sample.update(dust_roll=23 + 46, far_dust_roll=131 - 64)
        errors = living_stations.dust_roll_errors(sample)
        self.assertAlmostEqual(errors["dust"], 46)
        self.assertAlmostEqual(errors["far_dust"], 64)

    def test_bottle_must_clear_before_the_mechanism_moves(self):
        # (game ms, bottle, lamp, sleeves, brass slide, prompt opacity)
        raised = [(1000, True, -22, 0, 0, 100), (1800, True, 90, 0, 0, 35)]
        lowered = [(4000, False, 90, 0, 0, 35), (4600, False, 90, 12, 20.8, 35),
                   (6900, False, 15, 0, 0, 100)]
        self.assertTrue(all(bottles.stroke_checks(raised + lowered).values()))
        # Earlier builds cycled during the drink and were already back at rest.
        early = [*raised, (1900, True, 90, 12, 20.8, 35), lowered[-1]]
        checks = bottles.stroke_checks(early)
        self.assertFalse(checks["still_while_drinking"])
        self.assertFalse(checks["raised_after_drink"])
        self.assertFalse(all(bottles.stroke_checks(lowered).values()))
        self.assertFalse(all(bottles.stroke_checks(raised).values()))
        self.assertFalse(all(bottles.stroke_checks(raised + lowered[:-1]).values()))

    def test_slow_open_still_does_not_hide_the_class_slide_peak(self):
        # A live PNG grab spanned 43400..44700. The slide returned almost
        # to rest in that interval. A station_motion reply includes its clock.
        ctx = Mock()
        now = 43400
        before_grab = []

        def probe(kind):
            nonlocal now
            self.assertEqual(kind, "station_motion")
            fields = {"time": str(now), "class_travel": "17.2" if 43900 <= now <= 44100 else "0"}
            now += 100
            return fields

        def capture(label):
            nonlocal now
            self.assertEqual(label, "class_open")
            before_grab.append(now)
            now += 1300

        ctx.probe.side_effect = probe
        ctx.capture.side_effect = capture
        rows = living_stations.sample_cycle(ctx, "class", 2800)
        self.assertEqual(max(float(row["class_travel"]) for row in rows), 17.2)
        self.assertEqual(len(before_grab), 1)
        self.assertGreaterEqual(before_grab[0], 44100)
        self.assertGreaterEqual(int(rows[-1]["time"]), 46200)
        self.assertEqual(rows[-1]["class_travel"], "0")

    def test_stalled_clock_fails_instead_of_sampling_forever(self):
        ctx = Mock()
        ctx.probe.return_value = {"time": "4100"}
        ctx.fail.side_effect = AssertionError
        with patch.object(living_stations.time, "monotonic", side_effect=[0, 1, 62]):
            with self.assertRaises(AssertionError):
                living_stations.sample_cycle(ctx, "press", 3250)
        ctx.capture.assert_not_called()


class TestVisibleRoomMotion(unittest.TestCase):
    dark = bytes(pixels.SIDE ** 2)

    @staticmethod
    def frame(*rects):
        view = bytearray(pixels.SIDE ** 2)
        for left, top, right, bottom in rects:
            for y in range(top, bottom):
                start = y * pixels.SIDE + left
                view[start:start + right - left] = bytes([170]) * (right - left)
        return bytes(view)

    def checks(self, short, *frames):
        return pixels.visible(short, pixels.measure(short, list(frames)))

    def test_moving_wheel_cannot_cover_for_hidden_cap_and_gauge(self):
        wheel = self.frame((40, 62, 70, 100))
        checks = self.checks("factory", self.dark, wheel)
        self.assertTrue(checks["wheel_visible"])
        self.assertFalse(checks["cap_visible"])
        self.assertFalse(checks["hand_visible"])
        self.assertFalse(checks["band_visible"])
        extra = self.frame((29, 26, 36, 33), (113, 26, 122, 37), (68, 137, 90, 144))
        self.assertTrue(all(self.checks("factory", self.dark, wheel, extra).values()))

    def test_relay_has_to_recover_and_a_full_screen_flash_is_rejected(self):
        lamp = self.frame((51, 69, 104, 80))
        self.assertFalse(self.checks("asylum", lamp, self.dark)["tube_relights"])
        self.assertFalse(self.checks("asylum", lamp, self.dark, lamp)["contacts_visible"])
        contact = self.frame((68, 48, 90, 53))
        self.assertTrue(all(self.checks("asylum", lamp, contact, lamp).values()))
        flash = bytes([240]) * len(self.dark)
        self.assertFalse(self.checks("asylum", flash, self.dark, flash)["wall_steady"])

    def test_ward_wall_checks_both_sides_of_the_tube_inside_the_corner_trim(self):
        lamp = self.frame((51, 69, 104, 80))
        # In the aisle the bright edge of the return wall starts at x=146.
        trim = self.frame((146, 20, 160, 108), (68, 48, 90, 53))
        self.assertTrue(all(self.checks("asylum", lamp, trim, lamp).values()))
        for x in (16, 123):
            flash = self.frame((x, 62, x + 16, 100))
            self.assertFalse(self.checks("asylum", lamp, flash, lamp)["wall_steady"])

    def test_drop_has_to_reach_the_lower_half_of_the_collector(self):
        high = self.frame((86, 52, 90, 57))
        low = self.frame((86, 94, 90, 99))
        self.assertFalse(self.checks("sumpf", high, self.dark)["funnel_visible"])
        self.assertTrue(self.checks("sumpf", high, low)["funnel_visible"])
        self.assertFalse(self.checks("sumpf", high, low)["splash_left_visible"])
        left = self.frame((79, 99, 83, 103))
        self.assertFalse(self.checks("sumpf", high, low, left)["splash_right_visible"])
        splash = self.frame((79, 94, 83, 98), (94, 94, 98, 98))
        self.assertFalse(self.checks("sumpf", high, splash)["funnel_visible"])
        self.assertTrue(all(self.checks("sumpf", high, low, left, splash).values()))

    def test_a_drop_can_only_reappear_at_the_spout_after_the_funnel_clears(self):
        high = self.frame((86, 52, 90, 57))
        middle = self.frame((86, 68, 90, 73))
        low = self.frame((86, 94, 90, 99))
        splash = self.frame((79, 99, 83, 103), (94, 99, 98, 103))
        good = self.checks("sumpf", high, middle, middle, low, splash, high, low)
        self.assertTrue(all(good.values()))
        rewind = self.checks("sumpf", high, middle, low, middle, self.dark)
        self.assertFalse(rewind["drops_only_fall"])
        slow = [self.frame((86, y, 90, y + 5)) for y in range(54, 96, 2)]
        self.assertTrue(all(self.checks("sumpf", *slow, splash).values()))
        self.assertFalse(self.checks("sumpf", *slow, *reversed(slow))["drops_only_fall"])
        self.assertFalse(self.checks("sumpf", low, high)["drops_fall"])
        self.assertFalse(self.checks("sumpf", high, self.dark, low)["drops_fall"])

    def test_fan_requires_motion_in_all_four_quadrants(self):
        top = self.frame((60, 56, 92, 74))
        bottom = self.frame((60, 83, 92, 99))
        self.assertFalse(all(self.checks("prototype", self.dark, top).values()))
        self.assertFalse(self.checks("prototype", top, bottom)["damper_visible"])
        vane = self.frame((65, 115, 92, 122))
        self.assertTrue(all(self.checks("prototype", top, bottom, vane).values()))
        self.assertFalse(all(self.checks("prototype", top, top).values()))

    def test_decoder_rejects_partial_and_one_frame_recordings(self):
        for raw in (b"", self.dark, self.dark * 2 + b"x"):
            with patch.object(pixels.subprocess, "run", return_value=Mock(stdout=raw)):
                with self.assertRaises(ValueError):
                    pixels.read_clip(Path("fixture.mp4"))
