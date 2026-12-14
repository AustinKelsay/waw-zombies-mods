"""#384 shared steps: the bottom-left perk row's fixed order, and the per-client HUD census.

The row order is stock 4 by machine order, then the other Standard Perks in catalog order, then the
Apex Perks; icons sit 30u apart from x = 0 (``bz_perks_layout_perk_row``). ``probe perk_row`` gives the
icon list (key:shader:x:y) plus the test build's HUD census (``hud_elems`` now, ``hud_peak`` since the
last ``hud_peak_reset``); ``probe hud_census`` adds the per-site mix at the peak.
"""

from __future__ import annotations

import time

import _common as common
from waw_harness.capture import Image

STOCK = (("juggernog", "specialty_armorvest"), ("speed_cola", "specialty_fastreload"),
         ("double_tap", "specialty_rof"), ("quick_revive", "specialty_quickrevive"))
STANDARD = ("staminup", "mule_kick", "ap", "lightweight", "brawler")
APEX = ("double_ammo", "lightweight_heavy", "second_chance", "blast_shield", "grenadier", "lucky")
ORDER = (*(key for _, key in STOCK), *(f"bz_perk_{p}" for p in STANDARD), *(f"bz_apex_{a}" for a in APEX))
FULL_ROW = 15
HUD_CAP = 31  # WaW 1.7 sends a client at most 31 HUD elements
HUD_BUDGET = 29  # #384: two spare under the cap
SLOT_DRAWN = 0.3


def wait_for_location_title(ctx, duration_ms: int) -> None:
    """Let the map title finish in game time, even on a slow software display."""
    start = now = int(ctx.send("ping").ack.fields["t"])
    target = start + duration_ms
    deadline = time.monotonic() + 60
    while now < target:
        time.sleep(min(2.0, (target - now) / 1000))
        previous, now = now, int(ctx.send("ping").ack.fields["t"])
        if now < previous or time.monotonic() >= deadline:
            ctx.fail(f"Game clock stalled or reset while waiting for the location title ({start} -> {now})")


def key_for(item: str) -> str:
    for perk, key in STOCK:
        if perk == item:
            return key
    return f"bz_perk_{item}" if item in STANDARD else f"bz_apex_{item}"


def expected_row(owned) -> list[tuple[str, int, int]]:
    return [(key, 30 * slot, -70) for slot, key in enumerate(k for k in ORDER if k in set(owned))]


def row(ctx) -> tuple[list, dict[str, str]]:
    probe = ctx.probe("perk_row")
    return common.oracles.parse_icon_list(probe.get("icon_list", "-")), probe


def require_row(ctx, label: str, owned) -> dict[str, str]:
    """Every owned icon present once, at its fixed-order slot, and nothing else in the row."""
    icons, probe = row(ctx)
    got = sorted(((i.key, i.x, i.y) for i in icons), key=lambda t: (t[1], t[0]))
    want = expected_row(owned)
    common.record(ctx, f"row_{label}", probe)
    ctx.require(f"{label}_row_fixed_order", got == want, f"got {got}; want {want}")
    problems = common.oracles.icon_layout_problems(icons)
    ctx.require(f"{label}_row_no_overlap", not problems, "; ".join(problems))
    return probe


def census(ctx, label: str) -> dict[str, str]:
    probe = ctx.probe("hud_census")
    common.record(ctx, f"hud_census_{label}", probe)
    return probe


def row_image(ctx, label: str, look) -> Image:
    """Capture all slots in the same frame against a repeatable background."""
    ctx.send("teleport {} {} {} {} {}".format(*look))
    time.sleep(1.0)
    common.settle(ctx)
    return common.capture_region_image(ctx, f"row_{label}", common.perk_lane(ctx, FULL_ROW))


def slot_checks(ctx, before: Image, after: Image) -> list[common.oracles.RegionCheck]:
    # Keep context in the saved row, but score only the 24x24 virtual icon squares.
    # At 800x600 a 3px border would add 44% more background to each 30px square.
    lane = common.perk_lane(ctx, FULL_ROW)
    checks = []
    for slot in range(FULL_ROW):
        rect = common.oracles.perk_icon_slot_region(ctx.window.client_origin, ctx.window.client_size, slot, pad=0)
        local = common.oracles.to_local(rect, lane)
        checks.append(common.oracles.hud_region_check(before, after, local, min_changed=SLOT_DRAWN))
    return checks


def require_slots_stable(ctx, empty: Image, control: Image) -> None:
    for slot, noise in enumerate(slot_checks(ctx, empty, control)):
        ctx.require(f"control_slot{slot}_is_stable", not noise.drawn, str(noise.as_dict()))


def require_slots_drawn(ctx, label: str, empty: Image, full: Image) -> None:
    for slot, drawn in enumerate(slot_checks(ctx, empty, full)):
        ctx.require(f"{label}_pixels_slot{slot}", drawn.drawn, str(drawn.as_dict()))


# #384 cap check (``hud_fill``): FILL all-client archived number elements in a 10-wide grid at the screen
# centre, x = -180 + 40 * col, y = -150 + 30 * row virtual units from the centre.
FILL = 30
LOOK_UP_FACTORY = (*common.FACTORY_OPEN_FLOOR, 90, -75)


def fill_cell_regions(ctx) -> list[tuple[int, int, int, int]]:
    (ox, oy), (w, h) = ctx.window.client_origin, ctx.window.client_size
    scale = h / 480
    out = []
    for i in range(FILL):
        cx = ox + w / 2 + scale * (-180 + 40 * (i % 10))
        cy = oy + h / 2 + scale * (-150 + 30 * (i // 10))
        out.append((int(cx - 14 * scale), int(cy - 10 * scale), int(28 * scale), int(20 * scale)))
    return out


def fill_cell_images(ctx, label: str, look) -> list:
    ctx.send("teleport {} {} {} {} {}".format(*look))
    time.sleep(1.0)
    common.settle(ctx)
    return [common.capture_region_image(ctx, f"cell{i}_{label}", region)
            for i, region in enumerate(fill_cell_regions(ctx))]


def cells_drawn(before: list, after: list) -> list[int]:
    return [i for i, (a, b) in enumerate(zip(before, after))
            if common.oracles.hud_region_check(a, b, min_changed=0.08).drawn]


def measure_free_slots(ctx, label: str, look=LOOK_UP_FACTORY) -> dict:
    """Census before, ``hud_fill FILL``, cells drawn on screen, then the fill removed. With one 31-element cap,
    the client is already sent ``31 - cells_drawn`` elements; ``uncounted`` is how many of them the census misses."""
    before = fill_cell_images(ctx, f"{label}_before_fill", look)
    # A teleport and 30 screenshots can take several seconds. Sample immediately
    # before the fill so a title that expired during capture cannot inflate the count.
    census = ctx.probe("hud_census")
    filled = ctx.send(f"hud_fill {FILL}")
    ctx.require(f"{label}_filled", f"filled={FILL}" in filled.ack.raw, filled.ack.raw)
    after = fill_cell_images(ctx, f"{label}_after_fill", look)
    ctx.capture(f"{label}_filled")
    drawn = cells_drawn(before, after)
    ctx.send("hud_fill 0")
    elems = int(census["elems"])
    result = {"census_elems": elems, "cells_drawn": len(drawn), "cells": drawn,
              "sent_before_fill": HUD_CAP - len(drawn) if len(drawn) < FILL else None,
              "uncounted": (HUD_CAP - len(drawn) - elems) if len(drawn) < FILL else None, "census": census}
    common.record(ctx, f"free_slots_{label}", result)
    return result
