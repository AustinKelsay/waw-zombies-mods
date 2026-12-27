"""Step the real Unstuck loop on the 96-unit route from unstuck_factory."""
import unittest
from pathlib import Path

from tests.gsc_runtime import UNDEFINED, GscArray
from tests.waw_sim.domains.classes import BzClassesRuntime, ClassFakeEntity


class TestUnstuck(unittest.TestCase):
    def run_hold(self, interrupt=None):
        gsc = BzClassesRuntime(Path(__file__).resolve().parents[1] / "mod")
        gsc.dvars.set("bz_enabled", "1")
        player = ClassFakeEntity()
        gsc.players.append(player)
        player.set_field("angles", GscArray([-80, 0, 0]))
        gsc.bullet_trace_fn = lambda start, end: {"fraction": 0.5, "normal": GscArray([0, 0, 1])}
        gsc.sim_time_ms = 0

        class Finished(Exception):
            pass

        def step(receiver, name, args):
            if name == "endon":
                return
            self.assertEqual((name, args), ("wait", [0.15]))
            gsc.sim_time_ms += 150
            if gsc.sim_time_ms == 300:
                player.set_origin(96, 0, 64)
                player.use_pressed = True
            if interrupt and gsc.sim_time_ms == 1800:
                player.set_field(interrupt, True)
            if interrupt and gsc.sim_time_ms == 2100:
                player.set_field(interrupt, UNDEFINED)
            if player.velocity_calls or gsc.sim_time_ms > 5100:
                raise Finished()

        gsc.async_driver = step
        with self.assertRaises(Finished):
            gsc.call_on(player, "maps/_bz_hooks", "bz_recovery_loop")
        self.assertEqual(player.velocity_calls, [(0.0, 0.0, 0.0)])
        self.assertEqual(player.origin[0], 0)
        self.assertIn("|UNSTUCK|", gsc.emitted_events[-1])
        self.assertIn("distance=96", gsc.emitted_events[-1])
        return gsc.sim_time_ms - 150

    def test_uninterrupted_hold_takes_three_seconds(self):
        self.assertEqual(self.run_hold(), 3300)

    def test_use_during_revive_or_menu_does_not_count_toward_recovery(self):
        for field in ("reviveProgressBar", "coop_menu", "gauntlet_boon_open", "bz_station_open"):
            with self.subTest(field=field):
                self.assertEqual(self.run_hold(field), 5100)
