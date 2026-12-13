"""#282. Overlapping streams and two independent viewpoints need separate evidence."""
from __future__ import annotations

import math
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT / "scripts", ROOT / "tests/scenarios"):
    sys.path.insert(0, str(folder))

from waw_harness import coop  # noqa: E402
from waw_harness.capture import Image  # noqa: E402
from waw_harness.logtail import LogTail  # noqa: E402
from waw_harness.scenarios import ScenarioFailure  # noqa: E402
import coop_puddle_overlap as overlap  # noqa: E402


class TestPuddleOverlap(unittest.TestCase):
    def setUp(self):
        self.names = {"host": "A", "guest": "B"}

    def events(self, players="ABABAB", flashes="100010"):
        return [dict(player=player, active=str(i + 1), floor_flash=flash, glow="1")
                for i, (player, flash) in enumerate(zip(players, flashes))]

    def test_first_flash_must_be_shared_only_at_the_same_spot(self):
        for shared in (False, True):
            data = self.events(flashes="100010" if shared else "110011")
            report = overlap.measure(data, self.names, shared)
            self.assertEqual(report["requests"], {"host": 3, "guest": 3})
            self.assertTrue(all(report["checks"].values()), report)
            self.assertFalse(overlap.measure(data, self.names, not shared)["checks"]["first_flashes"])

    def test_guest_can_be_first(self):
        report = overlap.measure(self.events(players="BABABA"), self.names, True)
        self.assertTrue(all(report["checks"].values()), report)

    def test_interleaving_requires_two_independent_players(self):
        for names in ("", "AAAAAA", "ABBBBB", "AAABBB", "CCABAB"):
            report = overlap.measure(self.events(players=names), self.names, True)
            self.assertFalse(all(report["checks"].values()), names)

    def test_missing_or_invalid_telemetry_and_excess_entities_fail(self):
        for key, value in (("floor_flash", "2"), ("active", "17"), ("active", "0"), ("active", "n/a"),
                           ("glow", "0"), ("glow", "")):
            data = self.events()
            data[-1][key] = value
            self.assertFalse(all(overlap.measure(data, self.names, True)["checks"].values()), key)
        stale = self.events()
        stale[0]["active"] = "5"
        self.assertFalse(all(overlap.measure(stale, self.names, True)["checks"].values()))

    def test_same_cameras_use_separate_and_overlapping_landing_zones(self):
        for short in ("factory", "sumpf"):
            for shared in (False, True):
                landings = []
                for role in ("host", "guest"):
                    x, y, z, yaw, pitch = overlap.view(short, role, shared)
                    along = 60 / math.tan(math.radians(pitch))
                    landings.append((x + math.cos(math.radians(yaw)) * along, y + math.sin(math.radians(yaw)) * along))
                separation = math.dist(*landings)
                if shared:
                    self.assertLess(separation, 10)
                else:
                    self.assertGreater(separation, 64)

    def test_local_mouse_hold_never_moves_the_view_and_releases_on_failure(self):
        endpoint = coop.LocalEndpoint(MagicMock(), MagicMock())
        endpoint.input = MagicMock()
        endpoint.window = object()
        with patch.object(coop.time, "sleep", side_effect=RuntimeError("interrupted")):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                endpoint.press("mouse1", 4.5)
        endpoint.input.hold_button.assert_called_once_with(1)
        endpoint.input.hold_button.return_value.__exit__.assert_called_once()
        endpoint.input.click.assert_not_called()
        with self.assertRaises(ValueError):
            endpoint.press("mouse1", 11)

    def test_both_consoles_must_cover_the_active_comparison(self):
        warning = "^1FX_ELEM_LIMIT(2048) exceeded - not spawning fx elem\n"
        for role in self.names:
            for fault in ("", "silent", "reset", "reload", "fatal", "limit"):
                with self.subTest(role=role, fault=fault):
                    pair = MagicMock()
                    pair.config = {"host_name": "A", "guest_name": "B", "setup": {}}
                    pair.endpoints = {r: SimpleNamespace(tail=LogTail(None)) for r in self.names}
                    pair.bundles = {r: SimpleNamespace(meta={}) for r in self.names}
                    pair.cursors.side_effect = lambda: {r: e.tail.cursor() for r, e in pair.endpoints.items()}
                    for endpoint in pair.endpoints.values():
                        endpoint.tail.feed(warning)  # unrelated warning in the lobby
                    boot = pair.cursors()

                    def start(*args):
                        for endpoint in pair.endpoints.values():
                            endpoint.tail.feed("map ready\n")
                        return boot

                    def compare(pair, short, shared, results, failures):
                        for r, endpoint in pair.endpoints.items():
                            if r == role and fault == "silent":
                                continue
                            if shared and r == role:
                                if fault == "reset":
                                    endpoint.tail.reset()
                                elif fault == "reload":
                                    endpoint.tail.feed("------ Server Initialization ------\n")
                                elif fault == "fatal":
                                    endpoint.tail.feed("Sys_Error: last frame\n")
                                elif fault == "limit":
                                    endpoint.tail.feed(warning)
                            endpoint.tail.feed("frame recorded\n" * 10)

                    with patch.object(overlap, "start_map", side_effect=start), patch.object(overlap, "arrange"), \
                            patch.object(overlap, "wait_parity"), patch.object(overlap, "wait_clock"), \
                            patch.object(overlap, "game_ms", return_value=0), patch.object(overlap, "compare", compare):
                        if fault:
                            with self.assertRaisesRegex(ScenarioFailure, role):
                                overlap.run(pair)
                        else:
                            overlap.run(pair)
                    host, guest = [bundle.meta["puddle_overlap"] for bundle in pair.bundles.values()]
                    self.assertEqual(host, guest)
                    self.assertEqual(host[f"factory_{role}_limits"], int(fault == "limit"))
                    self.assertEqual(all(host[f"factory_{role}_console"].values()), fault in ("", "limit"))

    def test_compare_requires_simultaneous_holds_and_a_timely_glow_on_each_screen(self):
        missed = ["factory_shared guest_visible"]
        for missing, guest_time, expected in ((None, 4300, []), (0, 4300, missed), (1, 4300, missed),
                                               ("stuck", 4300, missed), ("white", 4300, missed),
                                               (None, 5500, missed)):
            with self.subTest(missing=missing, guest_time=guest_time):
                pair = MagicMock()
                pair.config = {"host_name": "A", "guest_name": "B"}
                pair.endpoints = {"host": pair.host, "guest": MagicMock()}
                pair.host.tail.events_since.return_value = [SimpleNamespace(fields=row) for row in self.events()]
                pair.capture.side_effect = lambda label, role: (label, role)
                barrier = threading.Barrier(2, timeout=3)
                for endpoint in pair.endpoints.values():
                    endpoint.press.side_effect = lambda key, seconds: barrier.wait()

                def read(key):
                    label, role = key
                    on = "_glow_" in label and (role == "host" or not label.endswith(f"glow_{missing}"))
                    if missing == "stuck" and role == "guest" and label.endswith("_cleared"):
                        on = True
                    pixel = bytes((60, 200, 50) if on else (12, 12, 12))
                    if missing == "white" and role == "guest" and label.endswith("_glow_1"):
                        pixel = bytes((255, 254, 220))
                    return Image(width=64, height=48, channels=3, rows=[pixel * 64] * 48)

                results, failures = {}, []
                stamps = [0, 10000, 13050, 13100, 14100, 10000 + guest_time]
                with patch.object(overlap, "game_ms", side_effect=stamps), patch.object(overlap, "wait_clock"), \
                     patch.object(overlap, "arrange"), patch.object(overlap, "read_png", side_effect=read):
                    overlap.compare(pair, "factory", True, results, failures)
                self.assertEqual(failures, expected)
                for endpoint in pair.endpoints.values():
                    endpoint.press.assert_called_once_with("mouse1", 4.5)
                self.assertEqual(results["factory_shared"]["guest"]["capture_ms"], [3100, guest_time])
                self.assertEqual(results["factory_shared"]["guest"]["glow_gains"],
                                 [float(i != missing) for i in range(2)])
                self.assertEqual(results["factory_shared"]["guest"]["stable_glow_gain"], float(missing is None))
                self.assertEqual(pair.capture.call_count, 8)
