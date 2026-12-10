"""Station-panel veto and open-panel guard for the guided Player Bot (#289 take 10).

Take 10 (build 0.12.0-f4812c3): one held Use at the spawn wall bought the Kar98k (500 -> 300),
but the SPECIALTY PERK STATION opened under the same Use edge. The open panel hid the HUD debit,
so the hold ran to its 2.5 s bound with no zombie evidence for the rest of the take.

The fixtures are the take-10 frame (``wall-after-press-1.png``) and two closed gameplay frames
from the repo. Expected values come from what the screen shows, not from the detector.
"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from waw_harness import capture  # noqa: E402
from waw_harness import playerbot_panel as panel  # noqa: E402
from waw_harness.playerbot import ports  # noqa: E402
from waw_harness.playerbot_wallbuy import buy_wall  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
OPEN_PANEL = FIXTURES / "playerbot_panel" / "take10_station_panel_open.png"
CLOSED_DEATH = FIXTURES / "playerbot_death" / "before_game_over.png"
CLOSED_DIAGNOSTIC = FIXTURES / "playerbot_recorder" / "diagnostic-v1" / "frames" / "000000.png"

# take10 shop.json certification, verbatim: the wall prompt was read, then Use was pressed.
TAKE10_LAST_EDGE = 1797813.388486127
TAKE10_FRAME_T = 1797813.8822336197
TAKE10_PRESS_T = 1797813.93779119


def load_frame(path, t=0.0, hud=()):
    image = capture.read_png(path)
    return SimpleNamespace(t_mono=t, width=image.width, height=image.height, channels=image.channels,
                           pixels=b"".join(image.rows), hud=hud)


class PanelDetectionTests(unittest.TestCase):
    def test_the_take10_station_panel_frame_reads_open(self):
        self.assertIs(panel.station_panel_open(load_frame(OPEN_PANEL)), True)

    def test_closed_gameplay_frames_read_closed(self):
        self.assertIs(panel.station_panel_open(load_frame(CLOSED_DEATH)), False)
        self.assertIs(panel.station_panel_open(load_frame(CLOSED_DIAGNOSTIC)), False)

    def test_a_frame_that_is_not_the_client_view_is_unknown_never_closed(self):
        crop = SimpleNamespace(width=680, height=32, channels=3, pixels=bytes(680 * 32 * 3))
        self.assertIsNone(panel.station_panel_open(crop))
        self.assertIsNone(panel.station_panel_open(None))


class UseVetoTests(unittest.TestCase):
    def test_a_station_prompt_vetoes_use(self):
        self.assertEqual(panel.use_veto(panel_open=False, station_prompt="arsenal"), "station_prompt")

    def test_an_open_panel_vetoes_use(self):
        self.assertEqual(panel.use_veto(panel_open=True, station_prompt=None), "panel_open")

    def test_no_station_prompt_and_no_panel_allows_use(self):
        self.assertIsNone(panel.use_veto(panel_open=False, station_prompt="none"))
        self.assertIsNone(panel.use_veto(panel_open=None, station_prompt=None))


TAKE13_WALL_PROMPT = FIXTURES / "playerbot_panel" / "take13_wall_prompt_bright_scene.png"
# take13 journal, verbatim: the certified frame read kar98k:gun and the veto said panel_open (the frame is the
# bright spawn wall with the buy prompt on screen; the Specialty Perk Station never opened in that take).
TAKE13_FRAME_T = 1806231.2891774178
TAKE13_LAST_EDGE = 1806230.871644947


class Take13WallPromptReplayTests(unittest.TestCase):
    """#289 take 13 (main 8b2db48): a certified kar98k:gun frame was vetoed as an open panel, so the buy never pressed.

    The pixel guess reads the bright spawn wall as the panel (two of three static regions pass the luminance floor),
    but the HUD prompt is drawn over gameplay and the open panel covers the HUD. A frame that still reads the wall
    prompt is therefore not a panel frame, and the guess must not veto it.
    """

    @classmethod
    def setUpClass(cls):
        from waw_harness.playerbot_hud import load_exemplars, read_prompt
        cls.read_prompt = staticmethod(read_prompt)
        cls.exemplars = load_exemplars()[1]

    def test_the_take13_frame_reads_the_kar98k_wall_prompt(self):
        frame = load_frame(TAKE13_WALL_PROMPT, t=TAKE13_FRAME_T)
        self.assertEqual(self.read_prompt(frame, self.exemplars), "kar98k:gun")

    def test_the_pixel_guess_reads_that_bright_frame_as_an_open_panel(self):
        """The documented false positive: the static regions pass on gameplay (the reason the veto needs the prompt)."""
        self.assertIs(panel.station_panel_open(load_frame(TAKE13_WALL_PROMPT)), True)

    def test_a_certified_wall_prompt_frame_is_not_vetoed_by_the_pixel_guess(self):
        frame = load_frame(TAKE13_WALL_PROMPT, t=TAKE13_FRAME_T)
        label = self.read_prompt(frame, self.exemplars)
        self.assertIsNone(panel.frame_veto(panel_open=panel.station_panel_open(frame), station_prompt=None,
                                           prompt_label=label, expected="kar98k:gun"))

    def test_the_take13_certified_frame_presses_once(self):
        frame = load_frame(TAKE13_WALL_PROMPT, t=TAKE13_FRAME_T)
        pressed = []
        result = buy_wall(
            "kar98k:gun",
            next_frame=lambda: frame,
            log=[(TAKE13_LAST_EDGE, "key_up", "w")],
            read_prompt=lambda f: self.read_prompt(f, self.exemplars),
            press=lambda f: pressed.append(f) or True,
            back_up=lambda: None,
            veto=lambda f: panel.frame_veto(panel_open=panel.station_panel_open(f), station_prompt=None,
                                            prompt_label=self.read_prompt(f, self.exemplars),
                                            expected="kar98k:gun"),
        )
        self.assertEqual(result.outcome, "pressed")
        self.assertEqual(len(pressed), 1)

    def test_the_take10_open_panel_still_vetoes_when_the_wall_prompt_is_gone(self):
        """Keeps the #289 take 10 guard: the open panel hides the prompt, so the pixel guess is trusted."""
        frame = load_frame(OPEN_PANEL)
        label = self.read_prompt(frame, self.exemplars)
        self.assertNotEqual(label, "kar98k:gun")
        self.assertEqual(panel.frame_veto(panel_open=panel.station_panel_open(frame), station_prompt=None,
                                          prompt_label=label, expected="kar98k:gun"), "panel_open")

    def test_a_station_prompt_still_vetoes_a_frame_that_reads_the_wall_prompt(self):
        self.assertEqual(panel.frame_veto(panel_open=False, station_prompt="arsenal",
                                          prompt_label="kar98k:gun", expected="kar98k:gun"), "station_prompt")


class PanelGuardTests(unittest.TestCase):
    def test_an_open_panel_is_escaped_once_then_logged_closed(self):
        guard = panel.PanelGuard()
        self.assertEqual(guard.observe(True, at=1.0), "escape")
        self.assertEqual(guard.observe(False, at=1.5), "clear")
        self.assertEqual(guard.evidence, [{"event": "panel_closed", "at": 1.5, "escapes": 1}])

    def test_a_panel_that_never_closes_is_escaped_at_most_three_times(self):
        guard = panel.PanelGuard()
        verdicts = [guard.observe(True, at=t) for t in range(5)]
        self.assertEqual(verdicts, ["escape", "escape", "escape", "exhausted", "exhausted"])
        self.assertEqual(guard.evidence, [])

    def test_an_unreadable_frame_is_never_read_as_closed(self):
        guard = panel.PanelGuard()
        self.assertEqual(guard.observe(None, at=1.0), "unknown")
        self.assertEqual(guard.evidence, [])

    def test_three_consecutive_missing_acks_ask_for_a_menu_check(self):
        guard = panel.PanelGuard()
        self.assertEqual([guard.note_ack(False) for _ in range(2)], [False, False])
        self.assertTrue(guard.note_ack(False))
        self.assertFalse(guard.note_ack(True))  # an ACK resets the run


class Take10PressReplayTests(unittest.TestCase):
    """The take-10 wall purchase, replayed through the shared pure logic and the real port."""

    def certified_log(self):
        return [(TAKE10_LAST_EDGE, "key_up", "w")]

    def test_a_station_prompt_on_the_certified_frame_vetoes_the_press(self):
        pressed = []
        frame = load_frame(CLOSED_DEATH, t=TAKE10_FRAME_T)
        result = buy_wall(
            "kar98k:gun",
            next_frame=lambda: frame,
            log=self.certified_log(),
            read_prompt=lambda f: "kar98k:gun",
            press=lambda f: pressed.append(f) or True,
            back_up=lambda: None,
            veto=lambda f: panel.use_veto(panel_open=False, station_prompt="arsenal"),
        )
        self.assertEqual(result.outcome, "vetoed")
        self.assertEqual(pressed, [])
        self.assertEqual(result.trace[0]["vetoed"], "station_prompt")

    def test_without_a_veto_the_take10_certified_frame_is_pressed_once(self):
        pressed = []
        frame = load_frame(CLOSED_DEATH, t=TAKE10_FRAME_T)
        result = buy_wall("kar98k:gun", next_frame=lambda: frame, log=self.certified_log(),
                          read_prompt=lambda f: "kar98k:gun",
                          press=lambda f: pressed.append(f) or False, back_up=lambda: None,
                          veto=lambda f: None)
        self.assertEqual(result.outcome, "pressed")
        self.assertEqual(len(pressed), 1)


class FakeInput:
    """The real hold_until contract: poll the predicate until truthy or the bound; the poll count is the clock."""

    def __init__(self):
        self.log = []
        self.polls = 0

    def focus(self, window):
        pass

    def release_all(self):
        pass

    def hold_until(self, key, predicate, max_s, poll_s=0.05):
        deadline_polls = round(max_s / poll_s)
        for _ in range(deadline_polls):
            self.polls += 1
            value = predicate()
            if value:
                return value
        return False


class FakeAudit:
    def __init__(self):
        self.records = []

    def record(self, kind, **fields):
        self.records.append((kind, fields))

    def reject(self, *args, **kwargs):
        raise AssertionError(f"unexpected reject {args} {kwargs}")


class HeldUseTests(unittest.TestCase):
    def port_with(self, fake_input):
        ctx = SimpleNamespace(input=fake_input, window=object())
        audit = FakeAudit()
        player, _, _ = ports(ctx, audit, combat=None)
        player.set_phase("navigation")
        return player, audit

    def test_a_panel_appearing_mid_hold_releases_use_on_that_poll(self):
        """Take 10: the wall debit stayed hidden under the open panel, so only the veto can end the hold early."""
        fake = FakeInput()
        player, audit = self.port_with(fake)
        frames = [load_frame(CLOSED_DEATH), load_frame(CLOSED_DEATH), load_frame(OPEN_PANEL)]
        seen = iter(frames * 10)

        def vetoed():
            frame = next(seen)
            return panel.use_veto(panel_open=panel.station_panel_open(frame), station_prompt=None)

        held = player.hold_use(2.5, lambda: False, vetoed=vetoed)
        self.assertIsNone(held)
        self.assertEqual(fake.polls, 3, "the hold ends on the first poll that reads the open panel")
        executed = [fields for kind, fields in audit.records if kind == "gameplay_executed"]
        self.assertEqual(executed[-1]["vetoed"], "panel_open")
        self.assertFalse(executed[-1]["confirmed"])

    def test_a_hold_with_no_veto_still_runs_to_its_bound_as_before(self):
        fake = FakeInput()
        player, _ = self.port_with(fake)
        self.assertIsNone(player.hold_use(2.5, lambda: False))
        self.assertEqual(fake.polls, 50)


if __name__ == "__main__":
    unittest.main()


class PanelGuardLiveWiringTests(unittest.TestCase):
    """take11 (2026-12-10): the guard pressed Escape on a detector false positive with no panel open, and without a
    fresh frame after the paused phase change, so the port rejected 'menu_back' and the take aborted."""

    def _guard_source(self):
        import pathlib
        source = (pathlib.Path(__file__).resolve().parent / "scenarios" / "playerbot_guided_integration.py").read_text()
        start = source.index("def close_open_panel():")
        return source[start:source.index("return verdict", start)]

    def test_escape_requires_a_native_station_open(self):
        guard = self._guard_source()
        self.assertIn('event_type="STATION_OPEN"', guard)
        self.assertLess(guard.index('event_type="STATION_OPEN"'), guard.index('GameplayAction("menu_back"'))

    def test_escape_follows_a_fresh_frame_after_the_phase_change(self):
        guard = self._guard_source()
        paused = guard.index('player.set_phase("paused")')
        escape = guard.index('GameplayAction("menu_back"')
        self.assertIn("player.frame()", guard[paused:escape])
