"""Art capture for comparison with the North Star sheets: held weapons, world models and the companion pack.

Nacht. The test agent hands over each club for a first-person shot, lays each mod world model on a
plain spot in front of the camera, then three Companions are hired by real click and photographed
from behind and from the side so the Sheet 10 pack on j_spine4 is in view.
"""

import math
import time

import _common as common
import _matrix
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="art_capture",
    title="Art capture: held weapons, world models and the companion pack on Nacht",
    map_name="nazi_zombie_prototype",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=600.0,
)

WEAPON_SPOT = ((-40, 250, 1), 0)
SHOW_SPOT = (-40, 250, 1)  # camera; models sit SHOW_DIST ahead along +x at roughly eye height
SHOW_DIST = 30
PRIMARIES = ("bz_acid_sprayer", "bz_cryo_cannon", "bz_multi_crossbow", "bz_blade_boomerang")
WORLD_MODELS = (
    "world_bz_war_club",
    "world_bz_war_club_pap",
    "world_bz_acid_sprayer",
    "world_bz_cryo_cannon",
    "world_bz_multi_crossbow",
    "world_bz_blade_boomerang",
    "world_bz_portal_grenade",
    "world_bz_pap_cluster",
    "world_bz_pap_knife",
    "world_bz_pap_bowie",
    "world_bz_multi_crossbow_pap2",
)


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=50000)
        time.sleep(1.0)

    for weapon in PRIMARIES:
        with ctx.step(f"held_{weapon}"):
            common.stand_at(ctx, *WEAPON_SPOT)
            ctx.send(f"give_weapon {weapon}")
            time.sleep(2.5)
            ctx.refocus()
            ctx.capture(f"vm_{weapon}")

    for weapon in ("bz_war_club", "bz_war_club_pap"):
        with ctx.step(f"held_{weapon}"):
            common.stand_at(ctx, *WEAPON_SPOT)
            ctx.send(f"give_weapon {weapon}")
            time.sleep(2.0)
            ctx.refocus()
            ctx.capture(f"vm_{weapon}")
            ctx.input.press("v", 0.1)
            ctx.capture_burst(f"swing_{weapon}", 6, 0.08)
            time.sleep(1.5)

    with ctx.step("world_models"):
        x, y, z = SHOW_SPOT
        ctx.send("give_weapon bz_pap_knife")  # a small knife, so the held club does not cover the models
        ctx.send(f"teleport {x} {y} {z} 0 18")
        time.sleep(1.0)
        for name in WORLD_MODELS:
            ctx.send("show_model clear")
            ctx.send(f"show_model {name} {x + SHOW_DIST} {y + 9} {z + 48} 90")
            time.sleep(0.8)
            ctx.capture(f"wm_{name}")
            ctx.send(f"show_model clear")
            ctx.send(f"show_model {name} {x + SHOW_DIST} {y + 9} {z + 48} 135")
            time.sleep(0.6)
            ctx.capture(f"wm_{name}_angle")
        ctx.send("show_model clear")
        ctx.send(f"show_model bz_companion_rig {x + 40} {y} {z + 40} 180")
        time.sleep(0.6)
        ctx.capture("wm_bz_companion_rig_loose")
        ctx.send("show_model clear")

    plan = _matrix.PLANS["prototype"]
    spots = next(iter(plan.wings.values()))
    with ctx.step("hire"):
        common.open_station(ctx, "arsenal", spots=spots)
        for _ in range(3):
            common.click_item(ctx, "arsenal", "btn_companion_hire", "hire", spots=spots)
        common.close_station(ctx)
        time.sleep(2.0)

    with ctx.step("companion_backs"):
        # Companions turn toward whatever they move to or shoot, and they settle facing their owner. With the
        # AI frozen and the owner still, turn them away from the camera and look at their backs and sides.
        common.stand_at(ctx, spots["arsenal"])
        time.sleep(3.0)
        me = tuple(int(v) for v in ctx.probe("players")["origin"].split(","))
        rows = ctx.probe("companions")
        common.record(ctx, "companions", rows)
        pts = []
        for i in range(int(rows.get("count", "0"))):
            _ident, origin, _yaw, _model, _down, _health = rows[f"c{i}"].split("/")
            pts.append(tuple(int(v) for v in origin.split(",")))
        cx = sum(p[0] for p in pts) / max(len(pts), 1)
        cy = sum(p[1] for p in pts) / max(len(pts), 1)
        away = int(math.degrees(math.atan2(cy - me[1], cx - me[0]))) % 360
        ctx.send(f"face {away} 6")
        for label, turn in (("back", 0), ("left_side", 90), ("right_side", -90), ("back_quarter", 35), ("front", 180)):
            ctx.send(f"face_companions {(away + turn) % 360}")
            time.sleep(0.6)
            ctx.capture(f"companions_{label}")
