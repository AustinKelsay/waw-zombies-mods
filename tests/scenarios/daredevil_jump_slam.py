"""Daredevil real jump: vertical clearance over a zombie's head, and slam rules (#120, #121).

Arrange: invulnerable host, AI pinned, 20000 points.
Act 1: select Daredevil at the Class Station with real F + click.
Control: the same real jump before Daredevil (stock height).
Act 2 (flat jump): stand 64u from a frozen zombie and press the real jump key (Space =
``+gostand``) while the agent samples ``origin[2]`` every 0.05 s. This measures pure vertical
clearance (apex feet height above the zombie's head), not ADR-0008 horizontal contact
slip-through. The trace must hold the whole flight, the apex must reach the 4x target (156u),
and the ``DAREDEVIL_JUMP`` event must leave ``oracles.diagnose_jump`` nothing to report (apex 154u
or more; corrections are normal, the engine cuts upward speed to about 300 u/s). Those three
checks are ``known_issue`` #121: a plain run records them red and still PASSES, so it proves nothing
about jump height. The live run that closes #121 MUST be
``run_scenarios.py --scenario daredevil_jump_slam --strict-known-issue 121``, which fails on a low
apex, an uncleared head, or any finding. A flat jump must not slam or pound (always hard).
Act 3 (elevated drop): from 200u above the floor beside the zombie (an arranged ledge),
landing must slam with ``trigger=drop``: hits >= 1 and the zombie damaged, while zombies
beyond the slam radius keep their health.
Act 4 (ground pound): real Space, then real melee or crouch in mid-air. Each must dive, slam once
with ``trigger=pound``, and hit a frozen zombie ~139u away: out of the knife's reach (at 64u the
knife killed it before the slam), inside the smallest slam radius (198u). Prone is not an input:
the engine holds it back until landing.
"""

import time

import _common as common
import _daredevil as daredevil
from waw_harness import oracles
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="daredevil_jump_slam",
    title="Daredevil: Class Station pick by real click, real jump clearance over a zombie, slam rules",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    known_issues=("#121",),
    timeout_s=360.0,
)

FUNDS = 20000
STAND = (-40, -260, 1)
FACE_YAW = 90
ZOMBIE_AT = (-40, -196, 1)  # 64u ahead
POUND_ZOMBIE_AT = (-5, -125, 1)  # 139u off, clear floor war_club_swing uses too
DROP_HEIGHT = 200
DROP_OFFSET = 40  # land 40u short of the zombie (inside the >=180u slam radius)
SLAM_MIN_RADIUS = 180


def run(ctx) -> None:
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=FUNDS)

    with ctx.step("control_stock_jump"):
        # Same spot, same real Space, before Daredevil: the stock jump this class multiplies.
        common.stand_at(ctx, STAND, FACE_YAW)
        common.settle(ctx)
        trace = ctx.start_trace("origin", 24)
        ctx.refocus()
        ctx.input.press("space", 0.1)
        stock = ctx.wait_trace(trace)
        stock_height = int(stock["zmax"]) - int(stock["z0"])
        common.record(ctx, "stock_jump", {"height": stock_height, "trace": stock})
        ctx.require("stock_jump_left_ground", int(stock["air_ticks"]) > 0, str(stock))
        time.sleep(0.5)

    with ctx.step("act_select_daredevil"):
        common.buy_from_station(ctx, "class", "btn_class_daredevil", "daredevil", cost=common.CLASS_COST, score_before=FUNDS)
        perks = ctx.probe("perks")
        ctx.require("class_daredevil", perks.get("class") == "daredevil", perks.get("class", ""))

    with ctx.step("arrange_frozen_zombie"):
        ctx.send("spawn_zombie_at {} {} {}".format(*ZOMBIE_AT))
        common.stand_at(ctx, STAND, FACE_YAW)
        zombies = oracles.parse_ai(ctx.probe("ai"))
        target = min(zombies, key=lambda z: abs(z.x - ZOMBIE_AT[0]) + abs(z.y - ZOMBIE_AT[1]), default=None)
        ctx.require("zombie_calibrated", target is not None and abs(target.y - ZOMBIE_AT[1]) <= 8, str(zombies))
        common.record(ctx, "zombie", target.__dict__)
        common.settle(ctx)
        ctx.capture("before_flat_jump")

    with ctx.step("act_flat_jump"):
        jump = daredevil.flat_jump(ctx, "flat_jump")

    with ctx.step("assert_flat_jump"):
        daredevil.check_flat_jump(ctx, jump)
        clearance = oracles.jump_clearance(jump["trace"], target.z)
        common.record(ctx, "clearance", clearance)
        common.record(ctx, "jump_ratio", {"stock": stock_height, "daredevil": jump["apex"],
                                          "ratio": round(jump["apex"] / max(1, stock_height), 2),
                                          "target": daredevil.TARGET_RISE})
        ctx.require("jump_boosted_above_stock", jump["apex"] >= stock_height + 16,
                    f"daredevil={jump['apex']}u stock={stock_height}u")
        # #121: the old 3x boost measured 58-74u against 117u on paper. Soft until the strict live run.
        daredevil.check_jump_height(ctx, jump, clearance["clears_head"], stock_height)

    with ctx.step("act_elevated_drop"):
        before = oracles.parse_ai(ctx.probe("ai"))
        cursor = ctx.tail.cursor()
        trace = ctx.start_trace("origin", 30)
        ctx.send(f"teleport {ZOMBIE_AT[0]} {ZOMBIE_AT[1] - DROP_OFFSET} {ZOMBIE_AT[2] + DROP_HEIGHT} {FACE_YAW} 0")
        slam = ctx.wait_event("BZ_EVENT", "DAREDEVIL_SLAM", since=cursor, timeout_s=4.0)
        profile = ctx.wait_trace(trace)
        ctx.capture("after_slam")

    with ctx.step("assert_slam"):
        common.record(ctx, "slam", dict(slam.fields, trace=profile))
        ctx.require("slam_trigger_drop", slam.fields.get("trigger") == "drop", slam.raw)
        ctx.require("slam_height_from_drop", int(slam.fields.get("height", "0")) >= 64, slam.raw)
        ctx.require("slam_hits_target", int(slam.fields.get("hits", "0")) >= 1, slam.raw)
        radius = max(SLAM_MIN_RADIUS, int(slam.fields.get("radius", "0")))
        after = oracles.parse_ai(ctx.probe("ai"))
        landed = (ZOMBIE_AT[0], ZOMBIE_AT[1] - DROP_OFFSET)

        def near(z):
            return ((z.x - landed[0]) ** 2 + (z.y - landed[1]) ** 2) ** 0.5

        hit_target = [z for z in after if abs(z.x - target.x) <= 8 and abs(z.y - target.y) <= 8]
        ctx.require("target_damaged", not hit_target or hit_target[0].health < target.health,
                    f"before={target} after={hit_target}")
        far = [z for z in before if near(z) > radius + 32]
        pairs = []
        for z in far:  # frozen zombies are re-pinned within 4u: match within 8u
            match = [a for a in after if abs(a.x - z.x) <= 8 and abs(a.y - z.y) <= 8]
            pairs.append((z, match[0] if match else None))
        common.record(ctx, "out_of_range_control", {
            "radius": radius,
            "zombies": [{"before": z.__dict__, "after": a.__dict__ if a else None} for z, a in pairs],
        })
        # A vanished zombie is not "unharmed", and no control zombie at all proves nothing.
        ctx.check("out_of_range_zombies_unharmed", bool(pairs) and all(a is not None and a.health == z.health for z, a in pairs),
                  str([(z, a) for z, a in pairs]))

    daredevil.pound_each_input(ctx, STAND, FACE_YAW, POUND_ZOMBIE_AT)
