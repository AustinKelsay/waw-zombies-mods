"""Prove the 1,000-point spawn-stair route to both of Nacht's upstairs Stations."""

import _matrix
import _station_progression as route
import _world_state as world

START_ROUND = 6
ROUTE_FLOOR = 600  # Stage Points Floor at round 6: 100 x round (get_points_floor)
ROUTE_FUNDS = 3000  # seeded with `points` after the floor check; the stairs cost 1,000
SCENARIO = route.scenario("prototype", ("asylum", "prototype", "sumpf", "factory"), start_round=START_ROUND)
STAIR = world.Target("debris", (167, 42, 144), 1000)


def run(ctx):
    with ctx.step("buy_spawn_stairs"):
        prep = route.start_prep(ctx, _matrix.NACHT, floor=ROUTE_FLOOR, funds=ROUTE_FUNDS)
        route.walk(ctx, (-43, 356, 1), (-51, 228, 1), (-50, 100, 1), (17, -67, 1),
                   (56, -89, None), (141, -85, None), (168, -50, None), (168, 18, None))
        route.buy_blocker(ctx, STAIR, 90)
    with ctx.step("visit_class_altar"):
        route.walk(ctx, (168, 161, 145), (169, 285, 145), (99, 295, 145), (50, 315, 145),
                   (36, 442, 145), (55, 518, 145), (105, 540, 145))
        route.walk(ctx, _matrix.NACHT.stations["class"].stand, tolerance=9)
        route.visit(ctx, _matrix.NACHT.stations["class"])
    with ctx.step("visit_pack_a_punch"):
        route.walk(ctx, (105, 540, 145), (55, 518, 145), (58, 583, 145), (60, 643, 145), (143, 675, 145),
                   (148, 791, 145), (343, 792, 145), (349, 709, 145))
        pack_a_punch = _matrix.NACHT.stations["pap"]
        route.walk(ctx, pack_a_punch.stand, tolerance=9)
        opened = route.visit(ctx, pack_a_punch)
        ctx.require("paid_only_for_spawn_debris", world.score(ctx) == 2000, "1,000-point route")
        end = ctx.tail.first_since(prep.offset, "GAUNTLET_EVENT", "PREP_PHASE_END")
        ctx.require("opened_pack_a_punch_in_prep", end is None or opened.offset < end.offset, opened.raw)
