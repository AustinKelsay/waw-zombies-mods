"""Shared Grenadier steps (PT2-T5, #133)."""

import time

import _common as common

GRENADIER_COST = 10000
FUNDS = 20000
ICON = ("bz_apex_grenadier", "bz_icon_apex_grenadier")
FRAG = "stielhandgranate"
FRAG_KEY = "g"  # default WaW PC bind for +frag
FUSE_S = 4.5  # 3.5 s fuse plus the throw
AT_FEET_PITCH = 80


def buy(ctx) -> None:
    common.buy_from_station(ctx, "perks", "btn_apex_grenadier", "grenadier", cost=GRENADIER_COST, score_before=FUNDS)
    perks = ctx.probe("perks")
    ctx.require("grenadier_owned", "grenadier" in perks.get("apex", "").split(","), perks.get("apex", ""))
    icons = common.icons(ctx)
    ctx.require("icon", [(i.key, i.shader) for i in icons] == [ICON], str(icons))


def _pairs(raw: str) -> dict[str, int]:
    return {} if raw in ("", "-") else {k: int(v) for k, v in (item.rsplit(":", 1) for item in raw.split(","))}


def frags(ctx) -> tuple[int, int]:
    """(engine clip, script-held reserve)."""
    weapons = ctx.probe("weapons")
    return _pairs(weapons.get("clips", "-")).get(FRAG, 0), _pairs(weapons.get("grenade_reserve", "-")).get("frag", 0)


def throw_at_feet(ctx, spot, *, wait_blast: bool = True) -> None:
    """One real frag, looking down so it goes off next to the (invulnerable) player."""
    x, y, z = spot
    ctx.send(f"teleport {x} {y} {z} 0 {AT_FEET_PITCH}")
    before = sum(frags(ctx))
    ctx.refocus()
    ctx.input.press(FRAG_KEY, 0.15)
    time.sleep(1.2)
    after = sum(frags(ctx))
    ctx.require("real_throw_used_one_frag", after == before - 1, f"{before} -> {after} (key {FRAG_KEY!r} must be +frag)")
    if wait_blast:
        time.sleep(FUSE_S)
