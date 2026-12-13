"""Prove the 4,250-point north route to Verrückt's power-room Pack-a-Punch."""

import _common as common
import _matrix
import _station_progression as route
import _world_state as world

START_ROUND = 9
ROUTE_FLOOR = 900  # Stage Points Floor at round 9: 100 x round (get_points_floor)
ROUTE_FUNDS = 4500  # seeded with `points` after the floor check; the five blockers cost 4,250
SCENARIO = route.scenario("asylum", ("prototype", "asylum", "sumpf", "factory"), start_round=START_ROUND)
NORTH_SPAWN = (1097, 302, 65)
NORTH_DOOR = world.Target("door", (1009, 492, 104), 750)
NORTH_STAIRS = world.Target("debris", (8, 636, 167), 1000)
UPSTAIRS_DOOR = world.Target("door", (-287, 641, 269), 750)
WEST_HALL_DOOR = world.Target("door", (-772, 487, 271), 1000)
POWER_ROOM_DOOR = world.Target("door", (-345, -30, 266), 750)


def run(ctx):
    with ctx.step("buy_north_exit_and_stairs"):
        route.start_prep(ctx, _matrix.VERRUCKT, floor=ROUTE_FLOOR, funds=ROUTE_FUNDS)
        if route.origin(ctx)[1] < 80:
            # Solo can spawn in either wing. Start the route at the stock north spawn.
            common.stand_at(ctx, NORTH_SPAWN)
        route.walk(ctx, (1018, 443, 64), tolerance=6)
        route.buy_blocker(ctx, NORTH_DOOR, 90)
        route.walk(ctx, (1009, 557, 64), (680, 557, 64), (530, 560, 64),
                   (390, 548, 64), (216, 554, 64), (122, 617, 64), (45, 637, None))
        route.buy_blocker(ctx, NORTH_STAIRS, 180)

    with ctx.step("buy_north_upper_doors"):
        route.walk(ctx, (-69, 637, None), (-70, 735, None), (180, 743, 226), (184, 849, 226),
                   (-184, 850, 226), (-235, 800, 226), (-232, 726, 226))
        # A long last step south can land on a neighbouring 1,000-point buy.
        route.walk(ctx, (-245, 641, 226), tolerance=8, settle=True)
        route.buy_blocker(ctx, UPSTAIRS_DOOR, 180)
        route.walk(ctx, (-321, 639, 226), (-745, 639, 226))
        # Pressing up against the window loses the stock 1,000-point prompt.
        # Stop a step back, within the same Use band on either side of centre.
        route.walk(ctx, (-772, 535, 226), tolerance=9, settle=True)
        route.buy_blocker(ctx, WEST_HALL_DOOR, 270)

    with ctx.step("buy_power_room_and_visit_pack_a_punch"):
        route.walk(ctx, (-774, 402, 226), (-741, 316, 226), (-742, 151, 226), (-704, 125, 226),
                   (-575, 125, 226), (-518, 100, 226), (-516, 41, 226), (-402, 39, 226))
        route.walk(ctx, (-345, 12, 226), tolerance=8, settle=True)
        route.buy_blocker(ctx, POWER_ROOM_DOOR, 270)
        route.walk(ctx, (-345, -80, 226), (-382, -159, 226), (-385, -329, 226))
        pack_a_punch = _matrix.VERRUCKT.stations["pap"]
        route.walk(ctx, pack_a_punch.stand, tolerance=9)
        route.visit(ctx, pack_a_punch)
        ctx.require("north_route_exact_cost", world.score(ctx) == 250, "4,250-point route")
