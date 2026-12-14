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


def _sample(ctx, home, cue, start, duration):
    rows = []
    for offset in range(0, duration + 1, 150):
        wait_until_ms(ctx, start + offset)
        probe = ctx.probe("companions")
        poses = []
        for i in SLOTS:
            before = home[f"c{i}"].split("/")
            after = probe[f"c{i}"].split("/")
            ctx.require(f"{cue}_planted_{i}", before[:3] == after[:3] and probe[f"legs{i}"] == "pb_stand_alert",
                        str(probe))
            poses.append((*visuals.head_direction(probe, i), probe.get(f"look{i}")))
        rows.append(poses)
    common.record(ctx, cue + "_look", rows)
    # The untouched stock pose already turns up to 32 degrees, sometimes against our
    # turn. Check direction during the gesture and the return to the breathing loop.
    # The exact per-slot limits and animation envelopes are tested on the source clips.
    nods = []
    for i, poses in enumerate(zip(*rows)):
        active = [(yaw, pitch) for yaw, pitch, name in poses if name == cue]
        ctx.require(f"{cue}_played_{i}", len(active) >= 3, str(poses))
        turns, pitches = zip(*active)
        ctx.check(f"{cue}_toward_owner_{i}", min(turns) <= -6 and max(turns) - min(turns) >= 6, str(poses))
        ctx.check(f"{cue}_released_{i}", poses[-1][2] != cue and abs(poses[-1][0]) <= 36, str(poses))
        if max(pitches) - pitches[0] >= 5:
            nods.append(i)
    if cue == "order":
        ctx.check("nod_on_order", len(nods) >= 2, str(rows))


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
            _sample(ctx, home, "step", start, 2550)
            end = oracles.parse_vec(ctx.probe("players")["origin"])
            common.record(ctx, "owner_trail", trail + [end])
            ctx.check("short_walk", 48 <= math.dist(origin, end) < 80 and end[1] > origin[1], str(end))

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
            _sample(ctx, home, "order", game_ms(ctx), 1950)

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
