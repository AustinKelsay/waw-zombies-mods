"""#371: one held Use at Nacht's spawn Kar98k buys it and does not also open the Perk Station.

The Specialty Perk Station (-188, 330) sits 90u from the stock Kar98k wall buy (-206, 242). The engine
sells the Kar98k from well outside its brush, so the two Use areas overlap. Arrange: invulnerable
host, AI pinned, 500 points. Find: stops in the Station's 64u cylinder, nearest the Kar98k first,
where ``probe hud`` shows the Perk Station prompt (before the fix a held Use there opened the menu).
Act: hold real F for 1.5 s, well past the 0.5 s spent-press window, until one hold buys the Kar98k.
That hold must charge 200 with no ``STATION_OPEN``. Then release, step in front of the Station, and
a new held F opens it.
"""

import math
import time

import _common as common
from waw_harness.scenarios import Scenario

KAR98K = (-206, 242)
PERKS = (-188, 330)
FLOOR_Z = 1
KAR98K_COST = 200
HOLD_S = 1.5
# The overlap lies east of the pilaster wall (x=-201) between the two triggers.
STOPS = [(x, y) for y in range(300, 229, -6) for x in range(-186, -129, 8)]
PERKS_FRONT = common.StationSpot("perks", "bz_station_perks", (-140, 330, FLOOR_Z), 180)

SCENARIO = Scenario(
    id="station_kar98k_spent_use",
    title="Nacht: one held F at the spawn Kar98k buys it without opening the Perk Station (#371)",
    map_name="nazi_zombie_prototype",
    tiers=("nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=300.0,
)


def _yaw_to(src, dst) -> float:
    return math.degrees(math.atan2(dst[1] - src[1], dst[0] - src[0])) % 360


def _delta(stop) -> float:
    """Signed angle from the Perk Station to the Kar98k, seen from ``stop``."""
    return (_yaw_to(stop, KAR98K) - _yaw_to(stop, PERKS) + 180) % 360 - 180


def _facing_yaws(x: int, y: int) -> list[int]:
    """From most toward the Kar98k to the bisector: the Station needs dot >= 0.40 (66 degrees)."""
    perks, delta = _yaw_to((x, y), PERKS), _delta((x, y))
    limit = max(-60.0, min(60.0, delta))
    return [round(perks + limit * f) % 360 for f in (1.0, 0.75, 0.5)]


def _weapons(ctx) -> list[str]:
    return ctx.probe("weapons")["weapons"].split(",")


def _find_overlap(ctx) -> list[dict]:
    """Stops in the Perk Station's 64u cylinder, nearest the Kar98k first, where its prompt shows.

    The engine fires the Kar98k's trigger_use from well outside its brush (``wall_use`` reads
    ``touching=0`` at the stops where it sells), so the held F below is the overlap test.
    """
    found = []
    stops = [(x, y) for x, y in STOPS if math.dist((x, y), PERKS) <= 60]
    # Where the two lie in nearly the same direction, one view faces both.
    for x, y in sorted(stops, key=lambda s: abs(_delta(s))):
        for yaw in _facing_yaws(x, y):
            ctx.send(f"teleport {x} {y} {FLOOR_Z} {yaw} 8")
            time.sleep(0.25)
            if ctx.probe("hud").get("prompt") == "perks":
                found.append({"x": x, "y": y, "yaw": yaw, "kar98k_xy": round(math.dist((x, y), KAR98K), 1)})
                break
        if len(found) >= 8:
            break
    return found


def run(ctx):
    with ctx.step("arrange"):
        common.arrange_solo(ctx, points=500)
        ctx.require("starts_without_kar98k", "kar98k" not in _weapons(ctx), str(_weapons(ctx)))

    with ctx.step("find_overlap"):
        spots = _find_overlap(ctx)
        common.record(ctx, "overlap_spots", spots)
        ctx.require("perk_station_prompt_near_kar98k", bool(spots), "no stop showed the Perk Station prompt")

    with ctx.step("held_use_at_kar98k"):
        trials = []
        bought = None
        for spot in spots:
            common.stand_at(ctx, (spot["x"], spot["y"], FLOOR_Z), spot["yaw"], 8)
            common.settle(ctx)
            time.sleep(0.3)
            before_hud, before_wall = ctx.probe("hud"), ctx.probe("wall_use")
            before_score = int(before_hud["score"])
            cursor = ctx.tail.cursor()
            ctx.refocus()
            ctx.input.hold_until("f", lambda: False, max_s=HOLD_S)
            ctx.capture_burst(f"after_hold_x{abs(spot['x'])}_y{spot['y']}", 3, 0.1)
            time.sleep(1.0)
            ctx.tail.poll()
            opened = ctx.tail.events_since(cursor, "BZ_EVENT", "STATION_OPEN")
            menu_was_up = bool(opened) and not ctx.tail.events_since(cursor, "BZ_EVENT", "STATION_CLOSE")
            if menu_was_up:
                # The F11 bridge cannot reach the agent through an open menu.
                common.close_station(ctx)
            hud, wall = ctx.probe("hud"), ctx.probe("wall_use")
            row = {
                **spot, "prompt_before": before_hud.get("prompt"), "touching": before_wall.get("touching"),
                "stock_trigger_fired": wall.get("last_stock_use") != before_wall.get("last_stock_use"),
                "score": f"{before_score}->{hud['score']}", "weapons": _weapons(ctx),
                "station_open_events": [e.raw for e in opened], "menu_was_up": menu_was_up,
            }
            trials.append(row)
            if "kar98k" in row["weapons"]:
                bought = row
                break
        common.record(ctx, "trials", trials)
        ctx.require("kar98k_bought_by_one_held_f", bought is not None, str(trials))
        paid, left = (int(v) for v in bought["score"].split("->"))
        ctx.check("kar98k_charged_200", paid - left == KAR98K_COST, bought["score"])
        ctx.check("no_station_open_event", not bought["station_open_events"], str(bought["station_open_events"]))
        ctx.check("no_station_menu_up", not bought["menu_was_up"], str(bought))

    with ctx.step("new_press_opens_the_station"):
        time.sleep(0.6)
        opened = common.open_station(ctx, "perks", spots={"perks": PERKS_FRONT})
        common.record(ctx, "station_open", opened.raw)
        ctx.capture("perk_station_open")
        common.close_station(ctx)
