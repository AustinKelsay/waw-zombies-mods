"""Offline contracts for the #195 capture guards in ``tests/scenarios/_companion_pack_gates.py``."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
for path in (REPO_ROOT / "scripts", REPO_ROOT / "tests" / "scenarios"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import _companion_pack_gates as gates  # noqa: E402
from waw_harness.scenarios import ScenarioFailure  # noqa: E402


def _row(yaw: int) -> str:
    return f"1/10,20,30/{yaw}/body/0/100"


class FakeCtx:
    def __init__(self, poses: list[dict[str, str]], *, settles: bool = True) -> None:
        self.poses = poses
        self.sent: list[str] = []
        self.settles = settles
        self.events: list[str] = []

    def send(self, cmd: str) -> None:
        self.sent.append(cmd)

    def probe(self, kind: str) -> dict[str, str]:
        assert kind == "companions"
        return self.poses.pop(0) if len(self.poses) > 1 else self.poses[0]

    def client_region(self):
        return (0, 0, 1280, 720)

    def wait_region_stable(self, region, *, timeout_s: float):
        self.events.append("settle")
        if not self.settles:
            raise ScenarioFailure("never settled")

    def capture(self, label: str):
        self.events.append(label)
        return label


@mock.patch.object(gates.time, "sleep", lambda _s: None)
class TestPackStage(unittest.TestCase):
    def test_sumpf_hires_at_the_full_price_during_extended_prep(self):
        dvars = dict(gates.scenario("sumpf").dvars)
        self.assertEqual(dvars["gauntlet_test_directive"], "none")
        self.assertEqual(dvars["gauntlet_test_prep_duration"], "420")
        for name in ("prototype", "asylum", "factory"):
            self.assertNotIn("gauntlet_test_directive", dict(gates.scenario(name).dvars))


class TestFaceSquad(unittest.TestCase):
    def test_returns_once_every_listed_slot_faces_away(self) -> None:
        facing_camera = {"c0": _row(90), "c1": _row(270), "c2": _row(270)}
        turned = {"c0": _row(-90), "c1": _row(270), "c2": _row(270)}
        ctx = FakeCtx([facing_camera, turned])
        self.assertIs(gates.face_squad(ctx, 270, range(3)), turned)
        self.assertEqual(ctx.sent, ["face_companions 270"] * 2)

    def test_gives_up_after_the_bound_with_the_last_pose(self) -> None:
        stuck = {"c0": _row(90)}
        ctx = FakeCtx([stuck])
        self.assertIs(gates.face_squad(ctx, 270, (0,)), stuck)
        self.assertEqual(len(ctx.sent), gates.POSE_ATTEMPTS)


@mock.patch.object(gates.common, "record", lambda *a, **k: None)
class TestSettledCapture(unittest.TestCase):
    def test_waits_for_a_stable_frame_first(self) -> None:
        ctx = FakeCtx([{}])
        self.assertEqual(gates.settled_capture(ctx, "aim_pack"), "aim_pack")
        self.assertEqual(ctx.events, ["settle", "aim_pack"])

    def test_still_captures_when_the_frame_never_settles(self) -> None:
        ctx = FakeCtx([{}], settles=False)
        self.assertEqual(gates.settled_capture(ctx, "fog"), "fog")


class TestIffBar(unittest.TestCase):
    """The retry must not lower the acceptance bar: the same four conditions decide every attempt."""

    ok = {"amber_px": 18, "contrast": 3.09, "distance": 503.0, "yaw": 180}

    def test_bar_is_unchanged(self) -> None:
        self.assertTrue(gates.iff_detectable([self.ok] * 3, 180))
        for bad in ({"amber_px": 3}, {"contrast": None}, {"contrast": 1.49}, {"distance": 513.0}, {"yaw": 0}):
            with self.subTest(bad):
                self.assertFalse(gates.iff_detectable([self.ok, dict(self.ok, **bad), self.ok], 180))
        self.assertEqual((gates.DETECTABLE_CONTRAST, gates.CAPTURE_ATTEMPTS), (1.5, 2))


if __name__ == "__main__":
    unittest.main()
