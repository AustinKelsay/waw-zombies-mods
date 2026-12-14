"""Offline contracts for the Station progression live scenarios (#246).

The live scenarios start each Stage at its Points Floor (``get_points_floor``: 100 x start
round, clamped to 500-2,000), so they must check that floor first, then seed the route's
price with ``points`` (``_bzt_agent.gsc``). These tests pin the arithmetic without a game.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
for path in (REPO_ROOT / "scripts", REPO_ROOT / "tests" / "scenarios"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import _matrix  # noqa: E402
import _station_progression as route  # noqa: E402
import station_progression_asylum as asylum  # noqa: E402
import station_progression_prototype as prototype  # noqa: E402


def stage_floor(start_round: int) -> int:
    """Mirror of ``get_points_floor`` in mod/maps/_gauntlet_rules.gsc."""
    return min(2000, max(500, start_round * 100))


class FakeCtx:
    """Just enough of the live ctx for ``start_prep``: a HUD score that ``points`` sets."""

    def __init__(self, score: int) -> None:
        self.score = score
        self.sent: list[str] = []

    def wait_event(self, *_args, **_kwargs):
        return SimpleNamespace(fields={"duration": "45"}, raw="PREP_PHASE_START")

    def wait_build_parity(self, timeout_s: float = 0.0) -> None:
        pass

    def send(self, cmd: str) -> None:
        self.sent.append(cmd)
        if cmd.startswith("points "):
            self.score = int(cmd.split()[1])

    def probe(self, kind: str) -> dict[str, str]:
        return {"score": str(self.score)} if kind == "hud" else {}

    def require(self, label: str, ok: bool, detail: str = "") -> None:
        if not ok:
            raise AssertionError(f"{label}: {detail}")


class TestStationApproach(unittest.TestCase):
    def test_coasting_and_repeated_frames_do_not_confirm_an_early_stop(self) -> None:
        # Observed on the west hall approach. The 12 units after key-up can
        # take the player past the stock door prompt and up to its glass.
        ctx = mock.Mock()
        ctx.probe.side_effect = [
            {"origin": f"-774,{y},226", "pose_t_ms": str(t)}
            for t, y in ((100, 534), (100, 534), (150, 526), (200, 522), (250, 522), (300, 522))
        ]
        with mock.patch.object(route.time, "sleep"):
            self.assertEqual(route.stopped_origin(ctx), (-774, 522, 226))
        self.assertEqual(ctx.probe.call_count, 6)
        ctx.input.press.assert_not_called()

    def test_a_frozen_game_clock_fails_before_a_purchase(self) -> None:
        ctx = mock.Mock()
        ctx.fail.side_effect = AssertionError("never settled")
        ctx.probe.return_value = {"origin": "-774,534,226", "pose_t_ms": "100"}
        with mock.patch.object(route.time, "sleep"), mock.patch.object(
            route.time, "monotonic", side_effect=(0.0, 0.1, 0.4, 4.1)
        ):
            with self.assertRaisesRegex(AssertionError, "never settled"):
                route.stopped_origin(ctx)
        ctx.capture.assert_called_once_with("walk_did_not_stop")
        ctx.input.press.assert_not_called()


class TestStationProgressionFunds(unittest.TestCase):
    def test_stock_route_excludes_bargain_bin_without_overriding_prep_length(self) -> None:
        for scenario in (prototype.SCENARIO, asylum.SCENARIO):
            with self.subTest(route=scenario.id):
                dvars = dict(scenario.dvars)
                self.assertEqual(dvars.get("gauntlet_test_directive"), "none")
                self.assertNotIn("gauntlet_test_prep_duration", dvars)

    def test_short_prep_still_fails_before_seeding_route_funds(self) -> None:
        ctx = FakeCtx(score=600)
        prep = SimpleNamespace(fields={"duration": "30"}, raw="PREP_PHASE_START")
        with mock.patch.object(ctx, "wait_event", return_value=prep):
            with self.assertRaisesRegex(AssertionError, "stock_prep_duration"):
                route.start_prep(ctx, _matrix.NACHT, floor=600, funds=3000)
        self.assertEqual(ctx.sent, [])

    def test_floors_match_points_floor_formula(self) -> None:
        self.assertEqual(stage_floor(prototype.START_ROUND), prototype.ROUTE_FLOOR)
        self.assertEqual(stage_floor(asylum.START_ROUND), asylum.ROUTE_FLOOR)
        self.assertEqual((prototype.ROUTE_FLOOR, asylum.ROUTE_FLOOR), (600, 900))

    def test_seeded_funds_cover_the_route_price(self) -> None:
        prototype_cost = prototype.STAIR.cost
        asylum_cost = sum(t.cost for t in (asylum.NORTH_DOOR, asylum.NORTH_STAIRS, asylum.UPSTAIRS_DOOR,
                                           asylum.WEST_HALL_DOOR, asylum.POWER_ROOM_DOOR))
        self.assertEqual(asylum_cost, 4250)
        self.assertGreaterEqual(prototype.ROUTE_FUNDS, prototype_cost)
        self.assertGreaterEqual(asylum.ROUTE_FUNDS, asylum_cost)
        # The asylum scenario asserts the exact 250 remaining after its last blocker.
        self.assertEqual(asylum.ROUTE_FUNDS - asylum_cost, 250)

    def test_start_prep_checks_floor_before_seeding_funds(self) -> None:
        ctx = FakeCtx(score=600)
        with mock.patch.object(_matrix, "require_station_spawns"):
            route.start_prep(ctx, _matrix.NACHT, floor=600, funds=3000)
        self.assertEqual(ctx.sent[-1], "points 3000")
        self.assertEqual(ctx.score, 3000)

    def test_start_prep_fails_on_a_wrong_floor_before_any_points_seed(self) -> None:
        ctx = FakeCtx(score=600)
        with mock.patch.object(_matrix, "require_station_spawns"):
            with self.assertRaisesRegex(AssertionError, "points_floor"):
                route.start_prep(ctx, _matrix.VERRUCKT, floor=900, funds=4500)
        self.assertFalse(any(cmd.startswith("points ") for cmd in ctx.sent))


if __name__ == "__main__":
    unittest.main()
