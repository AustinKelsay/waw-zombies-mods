"""Nacht at 720p. Read a shortfall, buy once and return to the same owned row.

The test agent arranges a position, a turn and two balances. Only client pixels
drive F, pointer, click and Escape. Inspect the event log separately afterwards.
This measures shopping, not unaided travel to the Station (#217).
"""

from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import time

import _common as common
import _matrix
from waw_harness import capture, playerbot_ocr as ocr, playerbot_receipt as shop
from waw_harness.playerbot import FRESH_FRAME_S, VisibleFrame
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="station_receipt_prototype",
    title="Read a one-point shortfall, pay once and verify Lightweight on return",
    map_name="nazi_zombie_prototype",
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    explicit_only=True,
    tiers=(),
    timeout_s=360.0,
)
SHORT = shop.Offer(2499, "need", 2500)
FUNDED = shop.Offer(5800, "buy", 2500)
PAID = shop.Offer(3300, "owned", None)


def live(ctx, label=None):
    """Grab a fresh 24-bit Xlib client, BGRx to RGB, without a PNG round trip."""
    start = time.monotonic()
    data = ctx.input.client_pixels(ctx.window)
    rgb = bytearray(3 * (len(data) // 4))
    rgb[0::3], rgb[1::3], rgb[2::3] = data[2::4], data[1::4], data[0::4]
    frame = VisibleFrame(start, *ctx.window.client_size, bytes(rgb), 3)
    if label is not None:
        end = time.monotonic()
        wall = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        image = ocr.Picture(frame.width, frame.height, frame.channels, frame.pixels)
        png = capture.encode_png(capture.Image(frame.width, frame.height, frame.channels, image.rows()))
        path = ctx.evidence.frame_path(label)
        path.write_bytes(png)
        ctx.evidence.add_frame(capture.Frame(label, path, hashlib.sha256(png).hexdigest(),
                                             start, end, wall, "xlib", ctx.client_region()))
        ctx.evidence.steps[-1].data.setdefault("frames", []).append(label)
    return frame


def check_focus(ctx, frame, label):
    ctx.require(label + "_focus", ctx.session.owns_prefix and ctx.input.is_focused(ctx.window))
    age = time.monotonic() - frame.t_mono
    ctx.require(label + "_fresh", 0 <= age < FRESH_FRAME_S, f"{age:.3f}s")


def dismiss(ctx):
    # A receipt can fade and the row can lose its hover after a click.
    # Escape needs the title and Close button on a fresh frame, not a frozen row.
    for _ in range(3):
        frame = live(ctx)
        identity = ocr.read_station_panel(frame)
        ctx.require("still_open", identity == "bz_station_perks", str(identity))
        if time.monotonic() - frame.t_mono < FRESH_FRAME_S:
            check_focus(ctx, frame, "escape")
            ctx.input.press("Escape")
            return
    ctx.fail("Could not read the Station header and Close button within the input window")


def wait_hud(ctx, label, points):
    """WaW counts the HUD score up or down for several seconds."""
    seen = []
    for i in range(10):
        f = live(ctx, f"{label}_{i}")
        seen.append((ocr.read_prompt(f), ocr.read_score(f)))
        common.record(ctx, label, seen)
        if seen[-1] == ("station:perk", points):
            return
        time.sleep(.25)
    ctx.fail(f"{label} expected Perk Station and {points}, saw {seen}")


def open_menu(ctx, offer):
    wait_hud(ctx, "hud_" + offer.state, 2500 if offer == SHORT else offer.balance)
    for _ in range(5):
        frame = live(ctx)
        band = ocr.crop(frame, ocr.BANDS["prompt"])
        prompt = ocr.read_prompt_band(band) if band is not None else None
        if prompt == "station:perk" and time.monotonic() - frame.t_mono < FRESH_FRAME_S:
            break
        time.sleep(.1)
    else:
        ctx.fail(f"Missing fresh Perk Station prompt before Use, last read {prompt}")
    check_focus(ctx, frame, "use")
    ctx.input.press("f", .55)
    time.sleep(.5)
    return verify_offer(ctx, "open_" + offer.state, offer)


def verify_offer(ctx, label, expected):
    frame = live(ctx, label)
    offer = shop.read_offer(frame)
    common.record(ctx, label, asdict(offer) if offer else None)
    ctx.require(label + "_offer", offer == expected, f"expected {expected}, read {offer}")
    return frame


def try_offer(ctx, before, offer):
    x0, y0 = ctx.window.client_origin
    x, y = shop.TARGET
    # The engine can consume the first pointer motion while opening the menu.
    ctx.input.move(x0 + x + 16, y0 + y + 5)
    time.sleep(.10)
    ctx.input.move(x0 + x, y0 + y)
    time.sleep(.32)
    hovered = verify_offer(ctx, "hover_" + offer.state, offer)
    current = live(ctx, "click_" + offer.state)
    ctx.require("same_row_under_pointer", shop.can_click(before, hovered, current, offer),
                f"Check hover_{offer.state} and click_{offer.state}")
    check_focus(ctx, current, "click")
    with ctx.input.hold_button(1):
        time.sleep(.07)
    # A slow response only permits another read, never another click.
    time.sleep(.72)
    expected = SHORT if offer == SHORT else PAID
    for i in range(3):
        label = f"reply_{offer.state}_{i}"
        frame = live(ctx, label)
        result = shop.read_offer(frame)
        message = shop.read_message(frame)
        common.record(ctx, label, {"row": asdict(result) if result else None, "message": message})
        if result == expected and (offer != SHORT or message == "1 point short. The HUD rounds up."):
            return frame
    ctx.fail(f"Missing receipt for {offer}: {result}, {message!r}")


def check_transactions(ctx, start):
    ctx.tail.poll()
    events = [e for e in ctx.tail.events_since(start, "BZ_EVENT")
              if e.event_type in ("STATION_OPEN", "STATION_CLOSE", "STATION_PURCHASE")]
    seq = ["STATION_OPEN", "STATION_PURCHASE", "STATION_CLOSE"] * 2 + ["STATION_OPEN", "STATION_CLOSE"]
    common.record(ctx, "transaction_log", [e.raw for e in events])
    ctx.require("one_click_each_then_inspect", [e.event_type for e in events] == seq, str(events))
    ctx.require("only_perk_station", all(e.fields.get("menu") == "bz_station_perks" for e in events))
    opens = [(e.fields.get("score"), e.fields.get("source")) for e in events if e.event_type == "STATION_OPEN"]
    ctx.require("opening_balances", opens == [("2499", "ui"), ("5800", "ui"), ("3300", "ui")], str(opens))
    keys = ("item", "status", "cost", "score", "source")
    paid = [tuple(e.fields.get(k) for k in keys) for e in events if e.event_type == "STATION_PURCHASE"]
    ctx.require("one_debit", paid == [("lightweight", "insufficient_points", "2500", "2499", "ui"),
                                      ("lightweight", "ok", "2500", "3300", "ui")], str(paid))


def run(ctx):
    with ctx.step("arrange"):
        ctx.require("tesseract", ocr.tesseract_binary() is not None, "Need Tesseract with English data")
        ctx.require("client_720p", ctx.window.client_size == ocr.CLIENT_SIZE and ctx.input.backend == "xlib")
        common.arrange_solo(ctx, points=SHORT.balance)
        common.stand_at(ctx, _matrix.NACHT.stations["perks"].stand, yaw=90)
        ctx.refocus()
        time.sleep(.75)
        start = ctx.tail.cursor()
        ctx.require("no_prompt_facing_away", ocr.read_prompt(live(ctx, "looking_away")) == "none")
        ctx.send("face 180 0")
    for offer in (SHORT, FUNDED, PAID):
        with ctx.step(offer.state):
            if offer == FUNDED:
                ctx.send(f"points {FUNDED.balance}")
            frame = open_menu(ctx, offer)
            if offer != PAID:
                try_offer(ctx, frame, offer)
            dismiss(ctx)
            time.sleep(.7)
            wait_hud(ctx, "closed_" + offer.state, 2500 if offer == SHORT else 3300)
    with ctx.step("grade"):
        check_transactions(ctx, start)
        ctx.require("no_script_errors", not ctx.tail.fatal_errors(0))
