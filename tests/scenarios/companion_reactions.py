"""Watch all three hires notice a step, take a real order and show their packs."""

import math

import _common as common
import _companion_orders as orders
import _companion_pack_gates as packs
import _companion_visuals as visuals
import _matrix
from art_capture import game_ms, motion, wait_until_ms
from waw_harness import oracles
from waw_harness.scenarios import Scenario


SCENARIO = Scenario(
    id="companion_reactions",
    title="An idle squad reacts to a nearby step and a Use order on Nacht",
    map_name=_matrix.NACHT.map_name,
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=300.0,
)
SLOTS = range(visuals.SQUAD)


def _sample(ctx, home, label, start, duration):
    rows = []
    for offset in range(0, duration + 1, 200):
        wait_until_ms(ctx, start + offset)
        probe = ctx.probe("companions")
        turns = []
        for i in SLOTS:
            before = home[f"c{i}"].split("/")
            after = probe[f"c{i}"].split("/")
            ctx.require(f"{label}_planted_{i}", before[:2] == after[:2] and probe[f"legs{i}"] == "pb_stand_alert",
                        str(probe))
            turns.append((int(after[2]) - int(before[2]) + 180) % 360 - 180)
        rows.append(turns)
    common.record(ctx, label + "_degrees", rows)
    return list(zip(*rows))


def run(ctx):
    with ctx.step("hire"):
        common.arrange_solo(ctx, points=visuals.FUNDS, freeze=False)
        ctx.wait_event("BZ_EVENT", "ROUND_START", since=ctx.tail.map_cursor(), timeout_s=120)
        ctx.send("freeze_ai 1")
        spots = _matrix.NACHT.stations
        packs.open_squad(ctx, spots)
        for _ in SLOTS:
            hire = common.click_item(ctx, "arsenal", "btn_companion_hire", "hire", spots=spots)
            ctx.require("hired", hire.fields.get("status") == "ok", hire.raw)
        common.close_station(ctx)
        common.stand_at(ctx, (-40, 250, 1), yaw=0)
        wait_until_ms(ctx, game_ms(ctx) + 900)
        # Face the squad across the trail. Staging a pose here would disable
        # the real follow/idle decision, so only set the starting heading.
        ctx.send("face_companions 120")
        wait_until_ms(ctx, game_ms(ctx) + 450)
        home = ctx.probe("companions")
        common.record(ctx, "rest_pose", home)
        ctx.require("squad_ready", int(home["count"]) == visuals.SQUAD, str(home))

    with ctx.step("owner_step"):
        # Backpedal diagonally along +Y. Allow for one probe interval and
        # roughly 35 units of coasting before the 80-unit follow threshold.
        ctx.send("face 225 10")
        ctx.refocus()
        with motion(ctx, "glance", 45, stop_on_exit=True):
            origin = oracles.parse_vec(ctx.probe("players")["origin"])
            trail = [origin]
            with ctx.input.hold("s"), ctx.input.hold("d"):
                for _ in range(24):
                    trail.append(oracles.parse_vec(ctx.probe("players")["origin"]))
                    if math.dist(origin, trail[-1]) >= 28:
                        break
            start = game_ms(ctx)
            turns = _sample(ctx, home, "glance", start, 2300)
            end = oracles.parse_vec(ctx.probe("players")["origin"])
            common.record(ctx, "owner_trail", trail + [end])
            ctx.check("short_walk", 48 <= math.dist(origin, end) < 80 and end[1] > origin[1], str(end))
        for i, angles in enumerate(turns):
            limit = 20 + i * 5
            ctx.check(f"notice_{i}", limit - 4 <= -min(angles) <= limit + 1 and abs(angles[-1]) < 2, str(angles))

    with ctx.step("give_order"):
        player = ctx.probe("players")
        eye = oracles.parse_vec(player["eye"])
        x, y, z = visuals.parse_companions(home)[0].origin
        yaw = round(math.degrees(math.atan2(y - eye[1], x - eye[0])))
        pitch = round(math.degrees(math.atan2(eye[2] - z - 52, math.hypot(x - eye[0], y - eye[1]))))
        ctx.send(f"face {yaw} {pitch}")
        ctx.refocus()
        with motion(ctx, "order", 45, stop_on_exit=True):
            orders._cycle(ctx, "spare_crawlers", player["player"])
            turns = _sample(ctx, home, "order", game_ms(ctx), 1800)
        for i, angles in enumerate(turns):
            ctx.check(f"acknowledge_{i}", 25 <= -min(angles) <= 31 and abs(angles[-1]) < 2, str(angles))

    with ctx.step("packs"):
        # Only the close-up is posed. Keep these stills separate from the
        # unstaged reactions and the longer-distance fog and collision gates.
        # Centre the line in the open bay. The left pack otherwise lands
        # against a concrete support and the loop is difficult to read.
        stand = (5, 232, 1)
        packs.camera_at(ctx, stand, 90, 9)
        for i in SLOTS:
            packs.stage(ctx, i, packs.offset(stand, 90, 96, (1 - i) * 42))
        packs.face_squad(ctx, 90, SLOTS)
        wait_until_ms(ctx, game_ms(ctx) + 600)
        ctx.capture("squad_packs")
        for i, name in enumerate(("radio", "cells", "reel")):
            close = packs.offset(stand, 90, 43, (1 - i) * 42)
            packs.camera_at(ctx, close, 90, 17)
            ctx.capture("pack_" + name)
