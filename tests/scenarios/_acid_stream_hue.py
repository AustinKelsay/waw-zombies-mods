"""#288: the Acid Sprayer's stream must never show the stock orange flamethrower fire.

Cause (#288; read from CoDWaW.exe's code in memory, since the on-disk .text is Steam-encrypted):
the engine traces each gas-weapon flame chunk against the world. On a hit it starts its own world
fire, with FX it registers itself at map load. A near-vertical hit (|normal.z| < 0.3) plays
``misc/fx_fire_fthrow_vert_short``, at most once every 500 ms. Any other hit goes to the Fire
Manager, which burns grid cells on the saved ``fire_stage*_burn_time`` dvars and owns the
``misc/fx_fire_manager*`` effects. All of these are stock orange fire. Neither path reads the weapon's FX fields or the flametable's
materials, so the Acid Sprayer's green ``FLAMETABLEFILE`` (ADR-0004) can't recolour them.

Where the stream lands matters. Even 60 degrees down, the #287 round-spray aim, can flare on
Der Riese. The #287 glow aim (30 degrees) reliably catches the problem on the first spray and
after idle. See docs/fx-pressure.md for the control runs with scripted Acid effects disabled.

Each map's run sprays from idle at four headings, aimed 30 degrees down. The first spray is the
first trigger pull after the weapon is raised; each later heading follows an idle of about 7 s.
Every frame is compared per pixel with a bare baseline taken at the same heading just before the
trigger pull. The check fails when stock-fire orange covers a visible share of the view that wasn't
orange before.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import _common as common
from waw_harness import oracles
from waw_harness.capture import Image, read_png
from waw_harness.scenarios import Scenario

ISSUE = "#288"
WEAPON = "bz_acid_sprayer"
PITCH = 30  # the #287 glow-frame aim
YAW_OFFSETS = (0, 90, 180, 270)
IDLE_S = 7.0  # the reported "fresh spray after about 7 s idle"
HOLD_S = 3.0
HOLD_FRAMES_AT = (1.2, 2.2)  # seconds into the hold
AFTER_FRAMES_AT = (0.8, 1.8)  # seconds after release; the stock flare lasts ~2-3 s
# Centre of the view: the stream and what it hits, clear of the HUD's orange weapon icon and red points.
STREAM_REGION = (0.15, 0.10, 0.70, 0.72)
MIN_LUMA = 12.0  # a lit view, past the stock intro fade
LIT_TIMEOUT_S = 180.0  # Shi No Numa's fade can start over 2 min after spawn on the rig
NEW_ORANGE_MAX = 0.02  # share of the region; the stock flare covers ~0.03-0.22 of it, a clean spray ~0.00-0.01


@dataclass(frozen=True)
class Stand:
    origin: tuple[int, int, int]
    yaw: int


# The #282 puddle stands: open, flat floor around the host.
STANDS = {
    "factory": Stand(common.FACTORY_OPEN_FLOOR, 90),
    "prototype": Stand((40, 400, 1), 0),
    "asylum": Stand((1010, 300, 65), 0),
    "sumpf": Stand((10448, 740, -527), 0),
}


def scenario(map_key: str, tiers: tuple[str, ...] = ("nightly",)) -> Scenario:
    return Scenario(
        id=f"acid_stream_hue_{map_key}",
        title=f"Acid Sprayer stream from idle shows no stock orange fire ({map_key})",
        map_name=f"nazi_zombie_{map_key}",
        tiers=tiers,
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=240.0,
        known_issues=(ISSUE,),
        render_timeout_s=0.0 if map_key == "sumpf" else None,
    )


def is_stock_fire_orange(pixel: tuple[int, ...]) -> bool:
    """Warm fire: bright red, green well below it and blue far below green.

    Acid green, white-hot cores and grey or blue-grey walls all fail at least one test.
    """
    if len(pixel) < 3:  # a grey (all-black) frame decodes to one channel
        return False
    r, g, b = pixel[:3]
    return r >= 150 and r >= g + 25 and g >= b + 30


def is_acid_green(pixel: tuple[int, ...]) -> bool:
    if len(pixel) < 3:
        return False
    r, g, b = pixel[:3]
    return g >= 90 and g >= r + 30 and g >= b + 30


def new_orange_fraction(
    baseline: Image, frame: Image, fractions: tuple[float, float, float, float] = STREAM_REGION, step: int = 3
) -> float:
    return new_colour_fraction(baseline, frame, is_stock_fire_orange, fractions, step)


def new_colour_fraction(baseline, frame, matches, fractions=STREAM_REGION, step=3):
    """Share of sampled pixels that match the colour in ``frame`` but not in ``baseline``.

    Per pixel against a same-heading baseline, so warm lamps, rust and wood already in view never count.
    """
    x0, y0 = round(fractions[0] * frame.width), round(fractions[1] * frame.height)
    x1, y1 = x0 + round(fractions[2] * frame.width), y0 + round(fractions[3] * frame.height)
    hits = total = 0
    for y in range(y0, min(y1, frame.height, baseline.height), step):
        for x in range(x0, min(x1, frame.width, baseline.width), step):
            total += 1
            if matches(frame.pixel(x, y)) and not matches(baseline.pixel(x, y)):
                hits += 1
    return hits / total if total else 0.0


def _wait_lit(ctx) -> float:
    w, h = ctx.window.client_size
    ox, oy = ctx.window.client_origin
    region = (ox + w // 4, oy + h // 4, w // 2, h // 2)
    deadline = time.monotonic() + LIT_TIMEOUT_S
    lit = 0.0
    while time.monotonic() < deadline:
        lit = oracles.mean_luma(common.capture_region_image(ctx, "view_check", region))
        if lit >= MIN_LUMA:
            break
        time.sleep(2.0)
    return lit


def _spray(ctx, label: str) -> list[tuple[str, Image]]:
    """Hold the real trigger for HOLD_S, grabbing frames during the hold and after the release."""
    frames: list[tuple[str, Image]] = []
    ctx.refocus()
    start = time.monotonic()
    with ctx.input.hold_button(1):
        for at in HOLD_FRAMES_AT:
            time.sleep(max(0.0, start + at - time.monotonic()))
            name = f"{label}_hold_{at:.1f}s"
            frames.append((name, read_png(ctx.capture(name).path)))
        time.sleep(max(0.0, start + HOLD_S - time.monotonic()))
    released = time.monotonic()
    for at in AFTER_FRAMES_AT:
        time.sleep(max(0.0, released + at - time.monotonic()))
        name = f"{label}_after_{at:.1f}s"
        frames.append((name, read_png(ctx.capture(name).path)))
    return frames


def run_for(map_key: str):
    stand = STANDS[map_key]
    x, y, z = stand.origin

    def run(ctx) -> None:
        with ctx.step("arrange"):
            # Shi No Numa's intro fade can stall while the AI is frozen, so freeze only once the view is lit.
            common.arrange_solo(ctx, points=500, freeze=False)
            ctx.send(f"give_weapon {WEAPON}")
            time.sleep(2.5)  # raise animation
            ctx.require("holding_acid", ctx.probe("weapons").get("current") == WEAPON, WEAPON)

        with ctx.step("wait_for_picture"):
            # A fresh boot can open on black (Shi No Numa's intro fade); let the stock round intro pass too.
            ctx.wait_event("BZ_EVENT", "ROUND_START", since=0, timeout_s=90.0)
            lit = _wait_lit(ctx)
            ctx.require("view_lit", lit >= MIN_LUMA, f"mean luma {lit:.1f}")
            ctx.send("freeze_ai 1")  # no zombies, corpses or burning bodies in the frames

        worst = (0.0, "")
        sprays = {}
        for i, offset in enumerate(YAW_OFFSETS):
            label = f"yaw{(stand.yaw + offset) % 360}"
            with ctx.step(f"spray_{label}"):
                if i:
                    time.sleep(IDLE_S)  # the earlier spray's flare has long faded by now
                ctx.send(f"teleport {x} {y} {z} {stand.yaw + offset} {PITCH}")
                ctx.send("refill_ammo")
                time.sleep(1.0)  # the frame pipeline trails the teleport
                baseline = read_png(ctx.capture(f"{label}_baseline").path)
                cursor = ctx.tail.cursor()
                frames = _spray(ctx, label)
                # The production weapon_fired watcher logs a puddle on the first shot, so the trigger fired.
                ctx.wait_event("BZ_EVENT", "ELEM_ACID_PUDDLE", since=cursor, timeout_s=3.0)
                shares = {name: round(new_orange_fraction(baseline, image), 4) for name, image in frames}
                common.record(ctx, "new_orange", shares)
                green = {name: round(new_colour_fraction(baseline, image, is_acid_green), 4)
                         for name, image in frames if "_hold_" in name}
                common.record(ctx, "new_green", green)
                ctx.require("green_stream_" + label, max(green.values()) > 0.002, str(green))
                sprays[label] = max(shares.values())
                name, share = max(shares.items(), key=lambda kv: kv[1])
                if share > worst[0]:
                    worst = (share, name)

        with ctx.step("assert"):
            common.record(ctx, "worst_new_orange_by_heading", sprays)
            ctx.known_issue(
                "acid_stream_never_stock_orange",
                worst[0] < NEW_ORANGE_MAX,
                ISSUE,
                f"worst new-orange share {worst[0]:.4f} at {worst[1] or '-'} (limit {NEW_ORANGE_MAX}); by heading {sprays}",
            )

    return run
