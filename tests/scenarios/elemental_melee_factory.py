"""Knife a pinned zombie with a Wunderwaffe drawn, then freeze and shatter it with the Cryo Cannon drawn."""

from __future__ import annotations

import time

import _class_persistence as melee
import _common as common
import _pack_leader as clock
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="elemental_melee_factory",
    title="A knife cannot arc Tesla lightning but can shatter a frozen zombie with Cryo drawn",
    map_name=melee.FACTORY,
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=240.0,
    render_timeout_s=0.0,
)


def _equip(ctx, weapon: str) -> None:
    ctx.send(f"give_weapon {weapon}")
    clock.wait_game_ms(ctx, 3200)  # the Wunderwaffe's first raise takes 2.5 game seconds
    current = ctx.probe("weapons").get("current")
    ctx.require(f"holding_{weapon}", current == weapon, str(current))


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=20000)
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=90.0)
        ctx.send("set_round 10")
        ctx.send("round_health 1045")
        _equip(ctx, "tesla_gun")

    with ctx.step("knife_with_tesla"):
        cursor = ctx.tail.cursor()
        hit = melee.knife(ctx, "tesla")
        ctx.require("knife_landed", hit["damage0"] > 0, str(hit))
        for event in ("ELEM_TESLA_STUN", "BOX_TESLA_CHAIN"):
            effects = ctx.tail.events_since(cursor, "BZ_EVENT", event)
            ctx.require(f"no_{event.lower()}", not effects, str(effects))

    with ctx.step("freeze_and_knife_with_cryo"):
        # Back away to fire, then return to knife range while the same target is still frozen.
        _equip(ctx, "bz_cryo_cannon")
        common.stand_at(ctx, common.FACTORY_OPEN_FLOOR, melee.FACE_YAW)
        ctx.refocus()
        cursor = ctx.tail.cursor()
        with ctx.input.hold_button(1):
            time.sleep(0.2)
        freeze = ctx.wait_event("BZ_EVENT", "ELEM_CRYO_FREEZE", since=cursor, timeout_s=10.0)
        ctx.require("frozen", int(freeze.fields["frozen"]) > 0, freeze.raw)
        common.stand_at(ctx, melee.STAND, melee.FACE_YAW)
        clock.wait_game_ms(ctx, 1000)
        ctx.refocus()
        cursor = ctx.tail.cursor()
        ctx.input.press("v", 0.12)
        hit = ctx.wait_event("BZ_EVENT", "ELEM_CRYO_SHATTER", since=cursor, timeout_s=10.0)
        common.record(ctx, "shatter", hit.fields)
        ctx.require("knife_shatter", hit.fields.get("mod") == "mod_melee", hit.raw)
        ctx.require("shatter_multiplier", float(hit.fields["mult"]) == 2.5, hit.raw)
