"""The Wunderwaffe's HUD ammo counter draws on every map that has the gun (#286). RUN ON THE RIG.

The engine names its ammo-counter materials itself (``box_weapons.engine_materials``) and registers them at map
start; stock Nacht and Verruckt carry no ``ammo_counter_tesla``, so ``mod.ff`` does (``BOX_MATERIALS``).
``tesla_counter_<mode>_<map>`` boots one Stock Map (Gauntlet on Nacht and Verruckt, where the gun is a Mystery Box
import; Classic on Shi No Numa and Der Riese, its native maps, where ``mod.ff``'s copy must change nothing) and:

- fails on any ``Could not load material`` line naming a ``BOX_MATERIALS`` entry, from boot on (the registration
  runs before any gun is given);
- gives the Wunderwaffe through the test agent (``_tesla_sounds.arrange``), captures the client with a full clip,
  empties it with real left clicks and captures again, then reloads with a real R and captures a third time;
- counts the counter's lit pixels in its pip band on each frame: a full clip draws three lit tesla pips, an empty
  one none. Without the material (the red control, 2026-12-08) the engine draws three flat dark-teal placeholder
  boxes instead, with no lit pixel at a full clip.

Each frame and the band's diffs are kept in the evidence bundle.
"""

from __future__ import annotations

import re
import time

import _common as common
import _matrix
import _tesla_sounds as tesla
import box_weapons
from waw_harness.capture import Image, crop, read_png, write_png
from waw_harness.scenarios import Scenario

CLIENT_SIZE = (1280, 720)  # the leased rig's client (playerbot_hud measures its bands on the same size)
# The Wunderwaffe's three counter pips, left of the reserve digits. Measured on the rig's 1280x720 client
# (Gauntlet Nacht, 2026-12-08): the lit pixels of a full clip span x 1106-1160, y 711-715; the grenade count
# above them ends at y 701. (x, y, w, h) in client pixels.
PIP_BAND = (1100, 706, 68, 14)
PIP_MIN_LUMA = 150  # the pips are near-white; the viewmodel behind them is dark and brown
PIP_MAX_SATURATION = 60
FULL_MIN_PIXELS = 60  # measured 123 (full) and 134 (reloaded) on Nacht
EMPTY_MAX_PIXELS = 10  # measured 0
MATERIAL_ERROR_RE = re.compile(r'(?i)could not load material "([^"]+)"')
CLASSIC_MAPS = ("sumpf", "factory")
GAUNTLET_MAPS = ("prototype", "asylum")


def scenario(mode: str, short: str) -> Scenario:
    plan = _matrix.PLANS[short]
    return Scenario(
        id=f"tesla_counter_{mode}_{short}",
        title=f"{mode.capitalize()} {plan.map_name}: the Wunderwaffe ammo counter draws (#286)",
        map_name=plan.map_name,
        tiers=("nightly",),
        dvars=tesla.dvars(mode, short),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=600.0 if short == "sumpf" else 420.0,
        render_timeout_s=0.0 if short == "sumpf" else None,
    )


def material_errors(text: str) -> list[str]:
    """``Could not load material`` lines naming a material mod.ff ships for the union."""
    shipped = {name.lower() for name in box_weapons.BOX_MATERIALS}
    return [line.strip() for line in text.splitlines()
            if (m := MATERIAL_ERROR_RE.search(line)) and m.group(1).lower() in shipped]


def pip_pixels(image: Image, band: tuple[int, int, int, int] = PIP_BAND) -> int:
    """Lit, near-neutral pixels in the pip band: the drawn counter."""
    x0, y0, w, h = band
    count = 0
    for y in range(y0, y0 + h):
        for x in range(x0, x0 + w):
            r, g, b = image.pixel(x, y)[:3]
            if min(r, g, b) >= PIP_MIN_LUMA and max(r, g, b) - min(r, g, b) <= PIP_MAX_SATURATION:
                count += 1
    return count


def capture_client(ctx, label: str):
    time.sleep(1.2)  # the HUD and the viewmodel settle after the last shot, reload or raise
    frame = ctx.capture(label)
    image = read_png(frame.path)
    ctx.require(f"{label}_client_size", (image.width, image.height) == CLIENT_SIZE,
                f"{image.width}x{image.height}; COUNTER_BAND is measured on {CLIENT_SIZE[0]}x{CLIENT_SIZE[1]}")
    crop_path = ctx.evidence.frames_dir / f"{label}_counter_band.png"
    write_png(crop(image, (960, 640, 320, 80)), crop_path)
    return image


def runner(mode: str, short: str):
    def run(ctx) -> None:
        with ctx.step("arrange"):
            tesla.arrange(ctx, mode, short)

        with ctx.step("full_clip"):
            full = capture_client(ctx, "counter_full")

        with ctx.step("empty_clip"):
            clip = tesla.empty_clip(ctx)
            common.record(ctx, "clip_after_firing", clip)
            ctx.require("clip_emptied", clip == 0, f"clip {clip}")
            empty = capture_client(ctx, "counter_empty")

        with ctx.step("reload"):
            clip = tesla.reload_clip(ctx)
            common.record(ctx, "clip_after_reload", clip)
            ctx.require("reloaded", clip == tesla.CLIP, f"clip {clip}")
            reloaded = capture_client(ctx, "counter_reloaded")

        with ctx.step("assert_counter_draws"):
            pips = {"full": pip_pixels(full), "empty": pip_pixels(empty), "reloaded": pip_pixels(reloaded)}
            common.record(ctx, "pip_band_lit_pixels", pips)
            ctx.require("counter_draws_full_clip", pips["full"] >= FULL_MIN_PIXELS, str(pips))
            ctx.require("counter_clears_when_empty", pips["empty"] <= EMPTY_MAX_PIXELS, str(pips))
            ctx.require("counter_draws_after_reload", pips["reloaded"] >= FULL_MIN_PIXELS, str(pips))

        with ctx.step("assert_no_material_errors"):
            ctx.tail.poll()
            bad = material_errors(ctx.tail.text)
            common.record(ctx, "material_error_lines", bad[:20])
            ctx.require("no_box_material_errors", not bad, "; ".join(bad[:3]))
            errors = ctx.tail.fatal_errors(0)
            ctx.require("no_fatal_console_lines", not errors, "; ".join(errors[:3]))

    return run
