"""#282: Acid Sprayer puddles held at the cap for a full round stay inside the client FX budget.

Every client has a pool of 2048 FX elements. Once it is full, the engine prints
``FX_ELEM_LIMIT(2048) exceeded - not spawning fx elem`` and drops *any* effect, not just Acid.
In the 2026-12-07 co-op playtest, the host hit the limit 57 times on Der Riese, each time
just after an Acid puddle (issue #282).

The scenario sprays the Acid Sprayer with a real held trigger at the floor in front of the
host, so the per-player puddle cap (8) stays full. It does this through one full round of
round-12 zombies that walk into the stream and the puddles. It fails on any
``FX_*_LIMIT`` line in the console from the first trigger pull to the next round's start.
It also measures how much brighter the floor stays after the stream stops. The stock
glow has a different colour on each map. The stream colour has its own check (#288).
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import _common as common
from art_capture import game_ms, motion, wait_until_ms
from waw_harness.client_log import fx_limit_lines
from waw_harness.capture import Image, read_png
from waw_harness.logtail import LogTail
from waw_harness.scenarios import Scenario, ScenarioFailure

WEAPON = "bz_acid_sprayer"
PUDDLE_CAP = 8  # per player (bz_elem_new_get_max_acid_puddles)
ROUND = 12  # the cleared round: 36 solo zombies at round-12 health, as in the playtest's rounds 8-15
ROUND_MAX_S = 300.0
WARMUP_MAX_S = 240.0  # round-1 zombies shamble; Verrueckt's reach the host in ~2-3 min
WALL_FACTOR = 3  # bound the real wait on a slow software renderer or stopped server clock
REFILL_S = 6.0  # the clip (100) lasts 10 s of held fire
SPRAY_PITCH = 60  # stream lands ~35u ahead, so the puddles (radius 128) cover the host's melee ring
VIEW_PITCH = 30  # the puddle-glow frames look a little further out, at the puddles from above
FRAME_EVERY_S = 30.0
FX_CLEAR_MS = 7000  # a puddle and its glow live 6 game seconds
GLOW_LUMA_RISE = 40.0
GLOW_MIN_GAIN = 0.004  # share of the glow region; the puddle flares cover ~0.01-0.03 of it
GLOW_AFTER_MS = (3000, 4000)  # both offsets are relative to release
# Lower middle of the view: the floor ahead of the host, above the HUD and left of the viewmodel.
GLOW_REGION = (0.20, 0.45, 0.45, 0.35)


@dataclass(frozen=True)
class Stand:
    origin: tuple[int, int, int]
    yaw: int


STANDS = {
    "factory": Stand(common.FACTORY_OPEN_FLOOR, 90),
    "prototype": Stand((40, 400, 1), 0),
    "asylum": Stand((1010, 300, 65), 0),
    "sumpf": Stand((10448, 740, -527), 0),
}


def scenario(map_key: str, tiers: tuple[str, ...] = ("nightly",)) -> Scenario:
    return Scenario(
        id=f"acid_puddle_fx_budget_{map_key}",
        title=f"Acid Sprayer puddles at the cap for a full round print no FX_ELEM_LIMIT ({map_key})",
        map_name=f"nazi_zombie_{map_key}",
        tiers=tiers,
        dvars=common.ENHANCED_DVARS,
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=WALL_FACTOR * (WARMUP_MAX_S + ROUND_MAX_S) + 120.0,
        # Shi No Numa's intro fade can start minutes after spawn; its frames come long after that.
        render_timeout_s=0.0 if map_key == "sumpf" else None,
    )


def _acid_green(pixel: tuple[int, ...]) -> bool:
    r, g, b = pixel[:3]
    return g >= 90 and g >= r + 30 and g >= b + 30


def green_fraction(image: Image, fractions: tuple[float, float, float, float] = GLOW_REGION, step: int = 2) -> float:
    """Share of sampled pixels that read as acid green (green well above red and blue)."""
    x0, y0 = round(fractions[0] * image.width), round(fractions[1] * image.height)
    x1, y1 = x0 + round(fractions[2] * image.width), y0 + round(fractions[3] * image.height)
    hits = total = 0
    for y in range(y0, min(y1, image.height), step):
        for x in range(x0, min(x1, image.width), step):
            total += 1
            if _acid_green(image.pixel(x, y)):
                hits += 1
    return hits / total if total else 0.0


def _luma(pixel: tuple[int, ...]) -> float:
    r, g, b = pixel[:3]
    return 0.299 * r + 0.587 * g + 0.114 * b


def glow_gain(baseline: Image, frame: Image, fractions: tuple[float, float, float, float] = GLOW_REGION, step: int = 2) -> float:
    """Share of sampled pixels at least GLOW_LUMA_RISE brighter than on the bare-floor baseline.

    Brightness, not hue: Der Riese's puddle flare is green, while the other maps' Power-up glow
    reads pale yellow-white on their warm floors.
    """
    return _rise_fraction((baseline,), (frame,), fractions, step)


def stable_glow_gain(baseline: Image, first: Image, second: Image, cleared: Image, *,
                     require_green: bool = False) -> float:
    """The same area must light up in both stills and go dark again.

    Moving light or camera shake can brighten enough pixels to pass an
    ordinary comparison with the starting floor even after the glow is gone.
    Der Riese uses a green trap light. Its bright pixels must also stay green.
    """
    return _rise_fraction((baseline, cleared), (first, second), GLOW_REGION, 2, require_green)


def _rise_fraction(clear: tuple[Image, ...], lit: tuple[Image, ...],
                   fractions: tuple[float, float, float, float], step: int, require_green: bool = False) -> float:
    width, height = clear[0].width, clear[0].height
    if any((im.width, im.height) != (width, height) for im in clear + lit):
        return 0.0
    x0, y0 = round(fractions[0] * width), round(fractions[1] * height)
    x1, y1 = x0 + round(fractions[2] * width), y0 + round(fractions[3] * height)
    hits = total = 0
    for y in range(y0, min(y1, height), step):
        for x in range(x0, min(x1, width), step):
            total += 1
            if require_green and not all(_acid_green(im.pixel(x, y)) for im in lit):
                continue
            floor = max(_luma(im.pixel(x, y)) for im in clear)
            if min(_luma(im.pixel(x, y)) for im in lit) - floor >= GLOW_LUMA_RISE:
                hits += 1
    return hits / total if total else 0.0


def _stand(ctx, stand: Stand, pitch: int) -> None:
    x, y, z = stand.origin
    ctx.send(f"teleport {x} {y} {z} {stand.yaw} {pitch}")


def _spray(ctx, stand: Stand, until, max_s: float, frame_prefix: str | None = None) -> bool:
    """Hold the real trigger until the next round or max_s game seconds.

    Read game time from the existing bridge replies. On the shared headless rig,
    240 real seconds can cover less than half the warmup round's time budget.
    """
    deadline = time.monotonic() + WALL_FACTOR * max_s
    start_ms = None
    next_refill = 0.0
    next_frame = time.monotonic() + FRAME_EVERY_S
    frames = 0
    ctx.refocus()
    with ctx.input.hold_button(1):
        while time.monotonic() < deadline:
            ctx.tail.poll()
            if until():
                return True
            now = time.monotonic()
            if now >= next_refill:
                _stand(ctx, stand, SPRAY_PITCH)
                tick = int(ctx.send("refill_ammo").ack.fields["t"])
                if start_ms is None:
                    start_ms = tick
                if tick - start_ms >= max_s * 1000:
                    ctx.tail.poll()
                    return bool(until())
                next_refill = now + REFILL_S
            if frame_prefix and now >= next_frame:
                ctx.capture(f"{frame_prefix}_{frames}")
                frames += 1
                next_frame = now + FRAME_EVERY_S
            time.sleep(0.25)
    return False


def round_pressure(tail: LogTail, since: int, *, shooter: str | None = None) -> tuple[dict, dict[str, bool]]:
    """Use the server's two round markers. A single poll can read past either boundary."""
    rounds = tail.events_since(since, "BZ_EVENT", "ROUND_START")
    if (len(rounds) < 2 or rounds[0].epoch != rounds[1].epoch
            or [e.fields.get("round") for e in rounds[:2]] != [str(ROUND), str(ROUND + 1)]):
        raise ScenarioFailure(f"Missing or interrupted round {ROUND}")
    start, end = rounds[0].offset, rounds[1].offset
    rows = [e.fields for e in tail.events_since(start, "BZ_EVENT", "ELEM_ACID_PUDDLE") if e.offset < end]
    count = len(rows)
    at_cap = sum(p.get("active") == str(PUDDLE_CAP) for p in rows)
    flashes = sum(p.get("floor_flash") == "1" for p in rows)
    shared = sum(p.get("floor_flash") == "0" for p in rows)
    glows = sum(p.get("glow") == "1" for p in rows)
    stats = {
        "puddles": count, "puddles_at_cap": at_cap, "puddle_fx": sorted({p.get("fx", "") for p in rows}),
        "floor_flash_requests": flashes, "floor_flashes_skipped": shared, "glow_requests": glows,
    }
    # Only one player fires, even on the LAN. Allow time to fill the cap and
    # a lull between groups, but never count an overrun as a successful hold.
    valid = {str(i) for i in range(1, PUDDLE_CAP + 1)}
    checks = {
        "puddles_held_at_cap": count >= 60 and 2 * at_cap >= count and all(p.get("active") in valid for p in rows),
        "every_puddle_has_a_glow": glows == count,
        "nearby_flashes_shared": flashes + shared == count and flashes > 0 and shared > 0,
    }
    if shooter is not None:
        checks["guest_only"] = bool(rows) and all(p.get("player") == shooter for p in rows)
    return stats, checks


def _glow_frames(ctx):
    """Leave the prior round's FX behind and time both stills off one game clock."""
    wait_until_ms(ctx, game_ms(ctx) + FX_CLEAR_MS)
    baseline = read_png(ctx.capture("glow_baseline").path)
    cursor = ctx.tail.cursor()
    ctx.refocus()
    shots = []
    offsets = []
    with motion(ctx, "puddle_glow", 60, stop_on_exit=True):
        with ctx.input.hold_button(1):
            wait_until_ms(ctx, game_ms(ctx) + 4000)
        release = game_ms(ctx)
        ctx.wait_event("BZ_EVENT", "ELEM_ACID_PUDDLE", since=cursor, timeout_s=3.0)
        for i, offset in enumerate(GLOW_AFTER_MS):
            wait_until_ms(ctx, release + offset)
            shots.append(ctx.capture(f"glow_{i}").path)
            offsets.append(game_ms(ctx) - release)
        wait_until_ms(ctx, release + FX_CLEAR_MS)
        cleared = ctx.capture("glow_cleared").path
    common.record(ctx, "glow_capture_ms", offsets)
    # A late capture can miss the last puddle (6 s lifetime, 450 ms between spawns).
    ctx.require("glow_window", offsets[-1] < 5500, str(offsets))
    # Decoding can take more than a second at native resolution.
    return baseline, [read_png(path) for path in shots], read_png(cleared)


def run_for(map_key: str):
    stand = STANDS[map_key]

    def run(ctx) -> None:
        with ctx.step("arrange"):
            common.arrange_solo(ctx, points=500, freeze=False)
            # set_round applies from the next round start, so wait for round 1's: the warmup is then
            # round 1's few zombies, not a full round at ROUND - 1.
            ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=45.0)
            ctx.send(f"set_round {ROUND - 1}")
            ctx.send(f"give_weapon {WEAPON}")
            time.sleep(2.5)  # raise animation
            _stand(ctx, stand, SPRAY_PITCH)
            ctx.require("holding_acid", ctx.probe("weapons").get("current") == WEAPON, WEAPON)

        with ctx.step("clear_warmup_round"):
            cursor = ctx.tail.cursor()
            started = _spray(
                ctx, stand, lambda: ctx.tail.first_since(cursor, "BZ_EVENT", "ROUND_START", round=str(ROUND)), WARMUP_MAX_S,
            )
            ctx.require(f"round_{ROUND}_started", started, f"no ROUND_START round={ROUND} within warmup budget")

        with ctx.step("hold_cap_full_round"):
            cleared = _spray(
                ctx, stand, lambda: ctx.tail.first_since(cursor, "BZ_EVENT", "ROUND_START", round=str(ROUND + 1)),
                ROUND_MAX_S, frame_prefix="round_spray",
            )
            ctx.tail.poll()
            # Include the warmup even though the cap counts are for round 12 alone.
            limits = fx_limit_lines(ctx.tail.slice(cursor))
            common.record(ctx, "fx_limit_lines", len(limits))
            ctx.require(f"round_{ROUND}_cleared", cleared, f"no ROUND_START round={ROUND + 1} within round budget")
            stats, checks = round_pressure(ctx.tail, cursor)
            for name, value in stats.items():
                common.record(ctx, name, value)
            for label, ok in checks.items():
                ctx.check(label, ok, str(stats))
            ctx.require("no_fx_elem_limit", not limits, f"{len(limits)} lines, first: {limits[:1]}")

        with ctx.step("puddle_glow_frames"):
            ctx.send("freeze_ai 1")  # the next round's zombies stay out of the frames
            _stand(ctx, stand, VIEW_PITCH)
            baseline, glows, cleared = _glow_frames(ctx)
            ctx.tail.poll()
            ctx.check("glow_fx_headroom", not fx_limit_lines(ctx.tail.slice(cursor)))
            # The last frame: by then the stream's billows and any orange flare (#131) have faded most.
            gain = glow_gain(baseline, glows[-1])
            stable = stable_glow_gain(baseline, glows[0], glows[1], cleared, require_green=map_key == "factory")
            green = {"baseline": round(green_fraction(baseline), 4), "puddles": round(max(green_fraction(g) for g in glows), 4)}
            common.record(ctx, "glow_gain", round(gain, 4))
            common.record(ctx, "stable_glow_gain", round(stable, 4))
            common.record(ctx, "glow_green_fraction", green)
            ctx.require("puddle_glow_visible", stable >= GLOW_MIN_GAIN,
                        f"stable glow {stable:.4f}, last gain {gain:.4f}, green share {green}")

    return run
