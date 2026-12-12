"""Nightly 4-map x mode matrix: shared Classic / Enhanced / Gauntlet playthroughs (TH-T6, #143).

Each ``matrix_<mode>_<map>.py`` is one boot of one stock map in one mode. The Station
approaches and stock door stands were checked live on plebdev-ultra.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import _common as common
from _common import StationSpot
from waw_harness import oracles
from waw_harness.scenarios import Scenario

FUNDS = 40000
STOCK_START_POINTS = "500"
CYCLE_ORDER = ("prototype", "asylum", "sumpf", "factory")
MENUS = {"perks": "bz_station_perks", "class": "bz_station_class", "arsenal": "bz_station_arsenal", "pap": "bz_station_pap"}


def spots(**stands: tuple[int, int, int, int]) -> dict[str, StationSpot]:
    return {sid: StationSpot(sid, MENUS[sid], stand[:3], stand[3]) for sid, stand in stands.items()}


@dataclass(frozen=True)
class MapPlan:
    map_name: str
    stations: dict[str, StationSpot]
    door: tuple[int, int]  # a stock buyable door (trigger x, y)
    door_stand: tuple[int, int, int, int]  # x y z yaw
    door_cost: int
    power: str  # probe world power before anyone flips it (-1: no electricity_on flag on this map)


NACHT = MapPlan(
    "nazi_zombie_prototype",
    spots(perks=(-140, 330, 1, 180), **{"class": (148, 546, 146, 90)}, arsenal=(860, 945, 2, 90), pap=(478, 691, 145, 270)),
    door=(178, 574), door_stand=(178, 540, 1, 90), door_cost=1000, power="-1",
)
VERRUCKT = MapPlan(
    "nazi_zombie_asylum",
    spots(perks=(1100, 418, 65, 90), **{"class": (927, -142, 65, 180)}, arsenal=(681, 560, 65, 270), pap=(-353, -342, 227, 270)),
    door=(1009, 492), door_stand=(1009, 445, 65, 90), door_cost=750, power="-1",
)
SHI_NO_NUMA = MapPlan(
    "nazi_zombie_sumpf",
    spots(
        perks=(9924, 706, -527, 90),
        **{"class": (10597, 884, -526, 0)},
        arsenal=(10804, 407, -659, 180),
        pap=(7893, -1444, -678, 315),
    ),
    door=(10448, 838), door_stand=(10448, 795, -527, 90), door_cost=1000, power="-1",
)
DER_RIESE = MapPlan(
    "nazi_zombie_factory", dict(common.FACTORY_STATIONS),
    door=(359, 304), door_stand=(300, 304, 1, 0), door_cost=750, power="0",
)
PLANS = {"prototype": NACHT, "asylum": VERRUCKT, "sumpf": SHI_NO_NUMA, "factory": DER_RIESE}


def gauntlet_dvars(short: str) -> tuple[tuple[str, str], ...]:
    """``gauntlet_enabled`` alone turns Enhanced Mode on (ADR-0006).

    For the matrix, non-Nacht maps boot as seeded Stages of a Run in progress
    to exercise high-round initialization as well as map parity.
    """
    stage = CYCLE_ORDER.index(short) + 1
    dvars = (("gauntlet_enabled", "1"),)
    if stage == 1:
        return dvars
    start_round = 1 + 5 * (stage - 1)
    return dvars + (
        ("gauntlet_active", "1"), ("gauntlet_run_id", f"matrix_{short}"), ("gauntlet_cycle", "1"),
        ("gauntlet_stage", str(stage)),
        ("gauntlet_cycle_order", ",".join(f"nazi_zombie_{m}" for m in CYCLE_ORDER)),
        ("gauntlet_start_round", str(start_round)), ("gauntlet_target_round", str(start_round + 4)),
        ("gauntlet_total_rounds", str(start_round - 1)), ("gauntlet_pending_transition", "1"),
        ("gauntlet_player_perks", ""),
    )


def mode_dvars(mode: str, short: str) -> tuple[tuple[str, str], ...]:
    """Classic boots with the Companions gate an Enhanced session left on; the Gauntlet with it closed, and opens it (#117)."""
    if mode == "enhanced":
        return common.ENHANCED_DVARS
    if mode == "gauntlet":
        return gauntlet_dvars(short) + (("bz_companions_enabled", "0"),)
    return common.CLASSIC_DVARS + (("bz_companions_enabled", "1"),)


def scenario(mode: str, short: str) -> Scenario:
    plan = PLANS[short]
    return Scenario(
        id=f"matrix_{mode}_{short}",
        title=f"{mode.capitalize()} Mode solo playthrough on {plan.map_name}",
        map_name=plan.map_name,
        tiers=("nightly",),
        dvars=mode_dvars(mode, short),
        launch_cmd="+map",
        fresh_boot=True,
        timeout_s=300.0,
        render_timeout_s=0.0 if short == "sumpf" else None,  # telemetry, probes, and menus do not need the faded-in world
    )


# --------------------------------------------------------------------------------------
# Shared steps
# --------------------------------------------------------------------------------------


def stock_world(ctx, plan: MapPlan) -> dict[str, str]:
    world = ctx.probe("world")
    common.record(ctx, "world", world)
    ctx.require("map", world.get("map") == plan.map_name, world.get("map", ""))
    ctx.require("stock_no_door_open", world.get("doors_open") == "0", world.get("door_list", ""))
    ctx.require("stock_power", world.get("power") == plan.power, world.get("power", ""))
    doors = oracles.parse_door_list(world.get("door_list", "-"))
    near = [d for d in doors if abs(d.x - plan.door[0]) <= 4 and abs(d.y - plan.door[1]) <= 4]
    ctx.require("door_known", bool(near) and near[0].cost == plan.door_cost, str(near))
    return world


def open_door(ctx, plan: MapPlan) -> None:
    """Real held F on a stock door: exact debit, reported open, still no other door opened."""
    before = int(ctx.probe("hud")["score"])
    doors_before = oracles.parse_door_list(ctx.probe("world").get("door_list", "-"))
    x, y, z, yaw = plan.door_stand
    ctx.send(f"teleport {x} {y} {z} {yaw} 0")
    time.sleep(0.6)
    common.settle(ctx)
    ctx.capture("door_before")
    ctx.refocus()
    ctx.input.press("f", 1.3)
    time.sleep(1.5)
    ctx.capture("door_after")
    doors = oracles.parse_door_list(ctx.probe("world").get("door_list", "-"))
    # Newer maps trigger_off a bought door (open=1); older ones delete its trigger.
    ctx.require("door_open", all(d.open for d in doors if _same_door(d, plan)), str(doors))
    after = int(ctx.probe("hud")["score"])
    ctx.require("door_exact_debit", after == before - plan.door_cost, f"{before} -> {after}")
    others = {(d.x, d.y): d.open for d in doors if not _same_door(d, plan)}
    expected = {(d.x, d.y): False for d in doors_before if not _same_door(d, plan)}
    ctx.require("only_that_door", others == expected, f"{others} != {expected}")


def _same_door(door: oracles.Blocker, plan: MapPlan) -> bool:
    # A double door has one trigger per side, a few units apart.
    return abs(door.x - plan.door[0]) <= 48 and abs(door.y - plan.door[1]) <= 48


def require_parity(ctx) -> None:
    ctx.wait_build_parity()
    ack = ctx.tail.first_since(ctx.tail.map_cursor(), "BZ_EVENT", "BUILD_PARITY_ACK")
    ctx.require("build_parity_match", ack.fields.get("match") == "1", ack.raw)


def require_companions_gate(ctx, plan: MapPlan, want: str) -> None:
    """Every ``BZ_INIT`` of this boot says whether Companions can be hired (#117)."""
    ctx.tail.poll()
    inits = ctx.tail.events_since(0, "BZ_EVENT", "BZ_INIT", map=plan.map_name)
    got = [e.fields.get("companions") for e in inits]
    ctx.require("companions_gate", bool(got) and set(got) == {want}, f"expected {want}, got {got}")


def require_station_spawns(ctx, plan: MapPlan) -> None:
    spawns = [e.fields.get("station") for e in ctx.tail.events_since(0, "BZ_EVENT", "STATION_SPAWN")]
    expected = sorted(plan.stations)
    ctx.require("stations_spawned", sorted(spawns) == expected, f"expected {expected}, got {sorted(spawns)}")


def visit_stations(ctx, plan: MapPlan) -> None:
    """Open each Station with real Use and exercise perk purchases by click."""
    score = int(ctx.probe("hud")["score"])
    roll = ctx.tail.first_since(ctx.tail.map_cursor(), "GAUNTLET_EVENT", "DIRECTIVE")
    bargain = roll is not None and "bargain_bin" in roll.fields["ids"].split(",")
    price = common.JUGGERNOG_COST * 3 // 4 if bargain else common.JUGGERNOG_COST
    for station in plan.stations:
        with ctx.step(f"station_{station}"):
            common.open_station(ctx, station, spots=plan.stations)
            ctx.capture(f"{station}_open")
            if station == "perks":
                event = common.click_item(ctx, station, "btn_perk_juggernog", "juggernog", spots=plan.stations)
                common.close_station(ctx)
                score = common.expect_purchase(ctx, event, status="ok", cost=price, score_before=score)
                if plan is VERRUCKT:
                    common.buy_from_station(ctx, station, "btn_t2_juggernog", "juggernog",
                                            cost=2 * price, score_before=score, spots=plan.stations)
            else:
                common.close_station(ctx)
            hud = ctx.probe("hud")
            ctx.require(f"{station}_closed", hud.get("station_open") == "0", str(hud))
    perks = ctx.probe("perks")
    ctx.require("juggernog_owned", "juggernog" in perks.get("t1", "").split(",") and "specialty_armorvest" in perks.get("stock", ""), str(perks))


# --------------------------------------------------------------------------------------
# Modes
# --------------------------------------------------------------------------------------


def require_box(ctx, plan: MapPlan, *, union: bool) -> None:
    """Classic keeps the map's stock Mystery Box list; Enhanced and Gauntlet run the union (Base Zombies ADR-0012)."""
    import box_weapons

    box = ctx.probe("box")
    common.record(ctx, "box", box)
    in_box = set(box.get("in_box", "").split(","))
    imports = {w for w, _code, _up in box_weapons.BOX_IMPORTS[plan.map_name]}
    ctx.require("box_union_flag", box.get("union") == ("1" if union else "0"), str(box))
    if union:
        ctx.require("box_has_every_import", imports <= in_box, f"missing {sorted(imports - in_box)}")
    else:
        ctx.require("classic_box_has_no_import", not (imports & in_box), f"imported {sorted(imports & in_box)}")
        ctx.require("classic_box_has_no_bz_gun", not [w for w in in_box if w.startswith("bz_")], str(sorted(in_box)))


def run_classic(ctx, plan: MapPlan) -> None:
    with ctx.step("arrange_stock_spawn"):
        ctx.send("ping")
        ctx.send("invuln 1")
        ctx.send("freeze_ai 1")
        hud = ctx.probe("hud")
        for key, want in (("score", STOCK_START_POINTS), ("prompt", "none"), ("prompt_hud", "0"), ("station_open", "0"), ("icons", "0")):
            ctx.require(f"classic_{key}", hud.get(key) == want, f"{key}={hud.get(key)}")
        stock_world(ctx, plan)
        require_box(ctx, plan, union=False)

    with ctx.step("act_hold_use_at_every_station_spot"):
        for station, spot in plan.stations.items():
            common.stand_at(ctx, spot)
            cursor = ctx.tail.cursor()
            ctx.refocus()
            ctx.input.press("f", 1.0)
            time.sleep(0.2)
            ctx.tail.poll()
            opened = ctx.tail.events_since(cursor, "BZ_EVENT")
            ctx.require(f"{station}_inert", not opened, "; ".join(e.raw for e in opened))
        ctx.capture("classic_station_spots")

    with ctx.step("act_stock_door"):
        ctx.send(f"points {FUNDS}")
        open_door(ctx, plan)

    with ctx.step("assert_zero_side_effects"):
        ctx.tail.poll()
        events = ctx.tail.events_since(0, "BZ_EVENT")
        ctx.require("zero_bz_events", not events, "; ".join(e.raw for e in events[:5]))
        perks = ctx.probe("perks")
        ctx.require("no_class_or_bz_perks", perks.get("class") == "none" and perks.get("t1") == "-", str(perks))
        leaked = sorted(k for k in ctx.tail.dvar_snapshot() if k.lower().startswith(("ui_bz_", "bz_station")))
        ctx.require("no_station_ui_dvars", not leaked, ", ".join(leaked))
        loaded = ctx.tail.events_since(0, "GAUNTLET_EVENT", "MOD_LOADED")
        ctx.require("mod_loaded_classic", bool(loaded) and loaded[-1].fields.get("gauntlet_enabled") == "0",
                    loaded[-1].raw if loaded else "no MOD_LOADED")


def run_enhanced(ctx, plan: MapPlan) -> None:
    with ctx.step("arrange_parity_and_world"):
        require_parity(ctx)
        require_companions_gate(ctx, plan, "1")
        common.arrange_solo(ctx, points=FUNDS)
        require_station_spawns(ctx, plan)
        stock_world(ctx, plan)
        require_box(ctx, plan, union=True)
    visit_stations(ctx, plan)
    with ctx.step("act_stock_door"):
        open_door(ctx, plan)
    with ctx.step("assert_not_gauntlet"):
        ctx.tail.poll()
        stages = ctx.tail.events_since(0, "GAUNTLET_EVENT", "STAGE_INIT")
        ctx.require("no_gauntlet_stage", not stages, stages[0].raw if stages else "")


def run_gauntlet(ctx, plan: MapPlan) -> None:
    with ctx.step("arrange_stage_and_parity"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=15.0, map=plan.map_name)
        common.record(ctx, "stage_init", stage.fields)
        want = str(CYCLE_ORDER.index(plan.map_name.removeprefix("nazi_zombie_")) + 1)
        ctx.require("stage_number", (stage.fields.get("cycle"), stage.fields.get("stage")) == ("1", want), stage.raw)
        roll = ctx.wait_event("GAUNTLET_EVENT", "DIRECTIVE", since=stage.offset, timeout_s=15.0)
        common.record(ctx, "directive", roll.raw)
        pool = roll.fields["pool"].split(",")
        expected = roll.fields["ids"] == "none" if want == "1" else roll.fields["ids"] in pool
        ctx.require("natural_stage_rule", roll.fields["forced"] == "0" and expected, roll.raw)
        require_parity(ctx)
        require_companions_gate(ctx, plan, "1")
        common.arrange_solo(ctx, points=FUNDS)
        require_station_spawns(ctx, plan)
        stock_world(ctx, plan)
        require_box(ctx, plan, union=True)
    with ctx.step("assert_gauntlet_hud"):
        ctx.capture("gauntlet_hud")
        loaded = ctx.tail.events_since(0, "GAUNTLET_EVENT", "MOD_LOADED")
        ctx.require("mod_loaded_gauntlet", bool(loaded) and loaded[-1].fields.get("gauntlet_enabled") == "1",
                    loaded[-1].raw if loaded else "no MOD_LOADED")
    visit_stations(ctx, plan)
    with ctx.step("act_stock_door"):
        open_door(ctx, plan)


RUN = {"classic": run_classic, "enhanced": run_enhanced, "gauntlet": run_gauntlet}


def runner(mode: str, short: str):
    def run(ctx) -> None:
        RUN[mode](ctx, PLANS[short])

    return run
