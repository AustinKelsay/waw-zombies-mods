"""#282: Acid Sprayer puddles held at the cap for a full round stay inside the client FX budget.

Every client has a pool of 2048 FX elements. Once it is full, the engine prints
``FX_ELEM_LIMIT(2048) exceeded - not spawning fx elem`` and drops *any* effect, not just Acid.
In the 2026-12-07 co-op playtest, the host hit the limit 57 times on Der Riese, each time
just after an Acid puddle (issue #282).

The scenario sprays the Acid Sprayer with a real held trigger at the floor in front of the
host, so the per-player puddle cap (8) stays full. It does this through one full round of
round-12 zombies that walk into the stream and the puddles. It fails on any
``FX_*_LIMIT`` line in the console from the first trigger pull to the next round's start.
It also records frames of the live puddles, so the glow stays visibly green on every map.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

import _common as common
from waw_harness.capture import Image, read_png
from waw_harness.scenarios import Scenario

WEAPON = "bz_acid_sprayer"
PUDDLE_CAP = 8  # per player (bz_elem_new_get_max_acid_puddles)
ROUND = 12  # the cleared round: 36 solo zombies at round-12 health, as in the playtest's rounds 8-15
ROUND_MAX_S = 300.0
WARMUP_MAX_S = 240.0  # round-1 zombies shamble; Verrueckt's reach the host in ~2-3 min
REFILL_S = 6.0  # the clip (100) lasts 10 s of held fire
SPRAY_PITCH = 60  # stream lands ~35u ahead, so the puddles (radius 128) cover the host's melee ring
VIEW_PITCH = 30  # the puddle-glow frames look a little further out, at the puddles from above
FRAME_EVERY_S = 30.0
FX_CLEAR_S = 7.0  # a puddle and its glow live 6 s
GLOW_LUMA_RISE = 40.0
GLOW_MIN_GAIN = 0.004  # share of the glow region; the puddle flares cover ~0.01-0.03 of it
GLOW_AFTER_S = (3.0, 1.0)  # first frame 3 s after release, the second 1 s later
FX_LIMIT_RE = re.compile(r"FX_\w+_LIMIT\(\d+\) exceeded[^\r\n]*")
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
        timeout_s=WARMUP_MAX_S + ROUND_MAX_S + 120.0,
        # Shi No Numa's intro fade can start minutes after spawn; its frames come long after that.
        render_timeout_s=0.0 if map_key == "sumpf" else None,
    )


def fx_limit_lines(text: str) -> list[str]:
    return FX_LIMIT_RE.findall(text)


def green_fraction(image: Image, fractions: tuple[float, float, float, float] = GLOW_REGION, step: int = 2) -> float:
    """Share of sampled pixels that read as acid green (green well above red and blue)."""
    x0, y0 = round(fractions[0] * image.width), round(fractions[1] * image.height)
    x1, y1 = x0 + round(fractions[2] * image.width), y0 + round(fractions[3] * image.height)
    hits = total = 0
    for y in range(y0, min(y1, image.height), step):
        for x in range(x0, min(x1, image.width), step):
            r, g, b = image.pixel(x, y)[:3]
            total += 1
            if g >= 90 and g >= r + 30 and g >= b + 30:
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
    x0, y0 = round(fractions[0] * frame.width), round(fractions[1] * frame.height)
    x1, y1 = x0 + round(fractions[2] * frame.width), y0 + round(fractions[3] * frame.height)
    hits = total = 0
    for y in range(y0, min(y1, frame.height, baseline.height), step):
        for x in range(x0, min(x1, frame.width, baseline.width), step):
            total += 1
            if _luma(frame.pixel(x, y)) - _luma(baseline.pixel(x, y)) >= GLOW_LUMA_RISE:
                hits += 1
    return hits / total if total else 0.0


def _stand(ctx, stand: Stand, pitch: int) -> None:
    x, y, z = stand.origin
    ctx.send(f"teleport {x} {y} {z} {stand.yaw} {pitch}")


def _spray(ctx, stand: Stand, until, max_s: float, frame_prefix: str | None = None) -> bool:
    """Hold the real trigger at SPRAY_PITCH until ``until()`` or ``max_s``; True when ``until()`` held.

    The bridge tops the clip up every REFILL_S and re-aims the host, whom the horde pushes around.
    """
    deadline = time.monotonic() + max_s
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
                ctx.send("refill_ammo")
                next_refill = now + REFILL_S
            if frame_prefix and now >= next_frame:
                ctx.capture(f"{frame_prefix}_{frames}")
                frames += 1
                next_frame = now + FRAME_EVERY_S
            time.sleep(0.25)
    return False


def _puddles(ctx, since: int) -> list[dict[str, str]]:
    return [e.fields for e in ctx.tail.events_since(since, "BZ_EVENT", "ELEM_ACID_PUDDLE")]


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
            ctx.require(f"round_{ROUND}_started", started, f"no ROUND_START round={ROUND} within {WARMUP_MAX_S:.0f}s")

        with ctx.step("hold_cap_full_round"):
            round_cursor = ctx.tail.cursor()
            cleared = _spray(
                ctx, stand, lambda: ctx.tail.first_since(round_cursor, "BZ_EVENT", "ROUND_START", round=str(ROUND + 1)),
                ROUND_MAX_S, frame_prefix="round_spray",
            )
            ctx.tail.poll()
            puddles = _puddles(ctx, round_cursor)
            at_cap = [p for p in puddles if int(p.get("active", "0")) >= PUDDLE_CAP]
            limits = fx_limit_lines(ctx.tail.slice(round_cursor))
            fx_paths = sorted({p.get("fx", "") for p in puddles})
            common.record(ctx, "puddles", len(puddles))
            common.record(ctx, "puddles_at_cap", len(at_cap))
            common.record(ctx, "puddle_fx", fx_paths)
            common.record(ctx, "fx_limit_lines", len(limits))
            ctx.require(f"round_{ROUND}_cleared", cleared, f"no ROUND_START round={ROUND + 1} within {ROUND_MAX_S:.0f}s")
            # The cap held for most of the round: the first 8 puddles fill it, and only the lull while
            # the next zombies walk in may leave it short.
            ctx.require("puddles_held_at_cap", len(puddles) >= 60 and len(at_cap) >= len(puddles) // 2,
                        f"{len(at_cap)}/{len(puddles)} puddles at active>={PUDDLE_CAP}")
            ctx.require("no_fx_elem_limit", not limits, f"{len(limits)} lines, first: {limits[:1]}")

        with ctx.step("puddle_glow_frames"):
            ctx.send("freeze_ai 1")  # the next round's zombies stay out of the frames
            _stand(ctx, stand, VIEW_PITCH)
            time.sleep(FX_CLEAR_S)  # the round's last puddles expire, so the baseline floor is bare
            baseline = read_png(ctx.capture("glow_baseline").path)
            cursor = ctx.tail.cursor()
            ctx.refocus()
            with ctx.input.hold_button(1):
                time.sleep(4.0)
            ctx.wait_event("BZ_EVENT", "ELEM_ACID_PUDDLE", since=cursor, timeout_s=3.0)
            glows = []
            for i in range(2):
                # Past the stream's own billows (which can flare orange after an idle, #131), while
                # the last puddles still have ~2.5 s to live.
                time.sleep(GLOW_AFTER_S[i])
                glows.append(read_png(ctx.capture(f"glow_{i}").path))
            # The last frame: by then the stream's billows and any orange flare (#131) have faded most.
            gain = glow_gain(baseline, glows[-1])
            green = {"baseline": round(green_fraction(baseline), 4), "puddles": round(max(green_fraction(g) for g in glows), 4)}
            common.record(ctx, "glow_gain", round(gain, 4))
            common.record(ctx, "glow_green_fraction", green)
            ctx.require("puddle_glow_visible", gain >= GLOW_MIN_GAIN, f"glow gain {gain:.4f}; green share {green}")

    return run
