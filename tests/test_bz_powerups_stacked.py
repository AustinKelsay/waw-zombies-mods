"""The last Pack Leader can put Bonus Points and Max Ammo at the same spot (ADR-0013)."""

from tests.test_bz_bonus_points import BonusPointsCase, POWERUPS


class TestStackedPowerups(BonusPointsCase):
    def test_same_tick_pickups_show_bonus_above_max_ammo_through_the_fade(self) -> None:
        rt = self.boot(players=2)
        rt.level.set_field("round_number", 10)
        rt.call(POWERUPS, "bz_powerups_on_grab", "bonus_points", (119, -260, 38), self.players[1])
        self.assertEqual(self.scores(), [1000, 1000])

        # Run the actual popup thread and capture the start and target of its slide.
        frames = []

        def capture(receiver, name, args):
            if name == "wait":
                (hud,) = rt.live_hud_elems
                frames.append((args[0], hud.get_field("y"), hud.get_field("aligny")))

        rt.async_driver = capture
        popups = [args for _, name, args in rt.thread_intents if name.endswith("bz_bonus_points_show_text")]
        self.assertEqual(len(popups), 1)
        rt.call(POWERUPS, "bz_bonus_points_show_text", *popups[0])
        # Stock full_ammo_on_hud uses setPoint("TOP") at 290 for 0.5 s, then
        # full_ammo_move_hud slides to 270 over 1.5 s. The labels share an edge.
        self.assertEqual(frames, [(0.5, 290, "bottom"), (1.5, 270, "bottom")])
        self.assertEqual(rt.live_hud_elems, [])
