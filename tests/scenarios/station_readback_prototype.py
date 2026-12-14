"""Calibrate Player Bot Station OCR against real 720p Nacht menus (#217, #289).

The moves and funds here are arranged. This diagnostic measures recognition, not the
unassisted journey through HELP. Only the saved frame goes to the OCR worker. The Use
event and the menu we expected are checked independently.
"""

from contextlib import closing

import _common as common
import _matrix
from waw_harness import capture, playerbot_ocr
from waw_harness.playerbot import VisibleFrame
from waw_harness.playerbot_ocr_worker import OcrWorker
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="station_readback_prototype",
    title="Read the four Nacht Station prompts, panels and dismissals from the rendered game",
    map_name="nazi_zombie_prototype",
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    explicit_only=True,
    tiers=(),
    timeout_s=360.0,
)

PROMPTS = {"perks": "station:perk", "class": "station:class", "arsenal": "station:arsenal", "pap": "station:pap"}


def verify_frame(ctx, worker, label, *, menu=None, prompt=None):
    snap = ctx.capture(label)
    image = capture.read_png(snap.path)
    frame = VisibleFrame(snap.t_mono, image.width, image.height, b"".join(image.rows), image.channels)
    panel = worker.wait_for("panel", frame)
    identity = worker.wait_for("station_panel", frame)
    shown = worker.wait_for("prompt", frame)
    reading = {"panel": panel, "menu": identity, "prompt": shown, "sha256": snap.sha256}
    common.record(ctx, label + "_ocr", reading)
    ctx.require(label + "_visibility", panel is (menu is not None), str(reading))
    ctx.require(label + "_identity", identity == menu, str(reading))
    ctx.require(label + "_prompt", shown == prompt, str(reading))


def run(ctx):
    spots = _matrix.NACHT.stations
    with closing(OcrWorker()) as worker:
        with ctx.step("arrange"):
            ctx.require("tesseract", playerbot_ocr.tesseract_binary() is not None, "Need Tesseract with English data")
            ctx.require("client_720p", ctx.window.client_size == playerbot_ocr.CLIENT_SIZE, str(ctx.window.client_size))
            common.arrange_solo(ctx, points=5000)
        for sid, spot in spots.items():
            with ctx.step(sid):
                common.stand_at(ctx, spot)
                common.settle(ctx)
                verify_frame(ctx, worker, sid + "_before", prompt=PROMPTS[sid])
                common.open_station(ctx, sid, spots=spots)
                verify_frame(ctx, worker, sid + "_panel", menu=spot.menu)
                common.close_station(ctx)
                common.settle(ctx)
                verify_frame(ctx, worker, sid + "_closed", prompt=PROMPTS[sid])
        ctx.require("no_reader_errors", not worker.errors, str(worker.errors))
        ctx.require("no_script_errors", not ctx.tail.fatal_errors(0))
