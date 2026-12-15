"""#282. A clean local log alone cannot clear a full-round LAN test."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT / "scripts", ROOT / "tests/scenarios"):
    sys.path.insert(0, str(folder))

import coop_puddle_round as stress  # noqa: E402
from waw_harness.logtail import LogTail  # noqa: E402
from waw_harness.scenarios import ScenarioFailure  # noqa: E402


class TestFullRound(unittest.TestCase):
    def play(self, fault=""):
        pair = MagicMock()
        pair.config = {"guest_name": "B", "host_name": "A"}
        pair.deadline = float("inf")
        guest = MagicMock()
        pair.endpoints = {"host": pair.host, "guest": guest}
        pair.bundles = {role: SimpleNamespace(meta={}) for role in pair.endpoints}
        pair.cursors.side_effect = lambda: {r: e.tail.cursor() for r, e in pair.endpoints.items()}
        for endpoint in pair.endpoints.values():
            endpoint.tail = LogTail(None)
        tail = pair.host.tail
        tail.feed("BZ_EVENT|ROUND_START|round=1\n")
        pair.players.return_value = {"A": {"index": "1"}, "B": {"index": "0"}}
        tick = 0

        def send(cmd):
            return SimpleNamespace(ack=SimpleNamespace(fields={"t": str(tick), "weapon": stress.acid.WEAPON}))

        def shoot(key, seconds):
            nonlocal tick
            self.assertEqual(key, "mouse1")
            self.assertTrue(0 < seconds <= 10)
            tick += 1000000 if fault == "overdue" else 6000
            line = "BZ_EVENT|ELEM_ACID_PUDDLE|player=B;active=8;floor_flash={};glow=1\n"
            if fault != "no_log":
                guest.tail.feed("client active\n")
            if tick == 6000:
                if fault in pair.endpoints:
                    pair.endpoints[fault].tail.feed("^1FX_ELEM_LIMIT(2048) exceeded - not spawning fx elem\n")
                tail.feed(line.format(1) + "BZ_EVENT|ROUND_START|round=12\n" + line.format(1))
            elif tick == 12000:
                if fault == "reset":
                    guest.tail.reset()
                if fault == "reload":
                    guest.tail.feed("------ Server Initialization ------\n")
                tail.feed((line.format(0) + line.format(1)) * 29)
            elif tick == 18000:
                tail.feed(line.format(0) + "BZ_EVENT|ROUND_START|round=13\n" + line.format(1))
            elif tick > 1000000:
                self.fail("continued beyond the game-clock budget")

        guest.press.side_effect = shoot
        pair.send.side_effect = send
        with patch.object(stress, "start_map", return_value={"host": 0, "guest": 0}), \
                patch.object(stress, "wait_parity"), patch.object(stress.time, "sleep"):
            stress.run(pair)
        pair.host.press.assert_not_called()
        self.assertEqual(guest.press.call_count, 3)
        self.assertIn("p0 refill_ammo", [c.args[0] for c in pair.send.call_args_list])
        host, guest = [bundle.meta["puddle_round"] for bundle in pair.bundles.values()]
        self.assertEqual(host, guest)
        return host

    def test_guest_is_selected_by_name_and_only_the_complete_round_counts(self):
        report = self.play()
        self.assertEqual(report["puddles"], 60)
        self.assertEqual(report["puddles_at_cap"], 60)
        self.assertEqual(report["floor_flash_requests"], 30)
        self.assertEqual(report["limits"], {"guest": 0, "host": 0})

    def test_reject_warning_on_either_side_even_in_warmup(self):
        for side in ("host", "guest"):
            with self.subTest(side=side), self.assertRaisesRegex(ScenarioFailure, side):
                self.play(side)

    def test_absent_or_rotated_log_and_runaway_clock_never_pass(self):
        for fault in ("reset", "reload", "no_log", "overdue"):
            with self.subTest(fault=fault), self.assertRaises(ScenarioFailure):
                self.play(fault)
