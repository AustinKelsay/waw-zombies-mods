"""#427. Real Box and Class Altar purchases on Nacht under Bargain Bin."""

import time

import _common as common
import _directive as dv
import _matrix

SCENARIO = dv.stage_scenario("bargain", "prototype", "bargain_bin", prep=0)


def run(ctx):
    with ctx.step("box"):
        prep = dv.check_stage(ctx, "bargain_bin")
        ctx.require("thirty_seconds", prep.fields["duration"] == "30", prep.raw)
        common.arrange_solo(ctx, points=dv.FUNDS)
        common.stand_at(ctx, (-118, 754, 1), 270)
        ctx.refocus()
        ctx.input.press("f", 0.3)
        time.sleep(0.6)
        hud = ctx.probe("hud")
        common.record(ctx, "box_spin", hud)
        ctx.require("box_cost", hud.get("solo_shop_cost") == "475" and
                    int(hud["score"]) == dv.FUNDS - 475, str(hud))
    with ctx.step("station"):
        common.buy_from_station(ctx, "class", "btn_class_broker", "broker", cost=5250,
                                spots=_matrix.NACHT.stations)
