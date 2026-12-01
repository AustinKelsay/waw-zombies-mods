"""Companions cross three real Gauntlet Stage Transitions, then a Team Wipe clears them. RUN ON THE RIG.

One Run over all four Stock Maps, one round per Stage: a squad hired and upgraded by real click on Nacht
must redeploy beside its owner on every following map with that map's weapons, its tiers and full health.
"""

import math

import _common as common
import _companion_tiers as tiers
import _companion_visuals as visuals
import _matrix
import _world_state as ws
from waw_harness.scenarios import Scenario

PREP_S = 75
SAVED = "3:1,0:2,1:3"  # <tier>:<hire id>
RESTORED = ("WONDER", "RIFLE", "SMG")
UPGRADES = (("upgrade_1", 3000), ("upgrade_1", 5000), ("upgrade_1", 10000), ("upgrade_3", 3000))
NEAR = 250
WIPE_ROUND = ws.START_ROUND + 3  # the fourth Stage's only round

SCENARIO = Scenario(
    id="companion_gauntlet_carryover",
    title="Hired Companions and tiers carry over three Stage Transitions; Team Wipe clears them",
    map_name="nazi_zombie_prototype",
    tiers=("nightly",),
    # Every bz_* gate stays unset (ADR-0006). 20 dvars here never reached +map: the engine drops launch
    # commands past its limit, so only what the scenario needs is set.
    dvars=ws.run_dvars(
        1, 1, _matrix.CYCLE_ORDER,
        ("gauntlet_test_target_round", str(ws.START_ROUND)),
        ("gauntlet_test_prep_duration", str(PREP_S)),
        ("gauntlet_test_autoclear", "1"),
        ("gauntlet_test_force_wipe", "1"),
        ("gauntlet_test_wipe_round", str(WIPE_ROUND)),
    ),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=1200.0,
)


def weapons(short: str) -> list[str]:
    held = {label: weapon for label, _price, weapon, _fired in tiers.TIERS[short]}
    return [held[label] for label in RESTORED]


def ledger(ctx) -> str:
    ctx.tail.poll()
    return (ctx.tail.dvar_snapshot().get("gauntlet_bz_companions") or "").strip('" ')


def buy(ctx, item: str, price: int) -> None:
    event = common.click_item(ctx, "arsenal", f"btn_companion_{item}", item, spots=_matrix.NACHT.wings["spawn"])
    ctx.require(f"bought_{item}", (event.fields.get("status"), event.fields.get("cost")) == ("ok", str(price)), event.raw)


def require_redeployed(ctx, short: str, stage) -> None:
    map_name = f"nazi_zombie_{short}"
    event = ctx.wait_event("BZ_EVENT", "COMPANION_CARRYOVER", since=stage.offset, timeout_s=60.0, map=map_name)
    common.record(ctx, f"{short}_carryover", event.fields)
    got = (event.fields.get("saved"), event.fields.get("restored"), event.fields.get("dropped"))
    ctx.require(f"{short}_carried_over", got == (SAVED, ",".join(RESTORED), "0"), event.raw)
    ws.ready(ctx)
    spawns = ctx.tail.events_since(stage.offset, "BZ_EVENT", "COMPANION_SPAWN")
    ctx.require(f"{short}_spawn_weapons", [e.fields.get("weapon") for e in spawns] == weapons(short), str([e.raw for e in spawns]))
    ctx.require(f"{short}_bodies", tuple(e.fields.get("model") for e in spawns) == visuals.MODELS[short], str([e.raw for e in spawns]))
    bought = ctx.tail.events_since(stage.offset, "BZ_EVENT", "STATION_PURCHASE")
    ctx.require(f"{short}_nobody_bought", not bought, str([e.raw for e in bought]))
    probe = ctx.probe("companions")
    common.record(ctx, f"{short}_squad", probe)
    squad = visuals.parse_companions(probe)
    px, py, _pz = (int(v) for v in ctx.probe("players")["origin"].split(","))
    ctx.require(f"{short}_squad_of_3", len(squad) == 3 and not any(c.down for c in squad), str(squad))
    ctx.require(f"{short}_beside_owner", all(math.hypot(c.origin[0] - px, c.origin[1] - py) < NEAR for c in squad), f"{px},{py} {squad}")
    health = [probe[f"c{i}"].split("/")[5] for i in range(3)]
    ctx.require(f"{short}_full_health", health == ["400"] * 3, str(health))
    ctx.capture(f"{short}_redeployed")
    errors = ctx.tail.fatal_errors(stage.offset)
    ctx.require(f"{short}_no_script_errors", not errors, "; ".join(errors[:3]))


def run(ctx) -> None:
    with ctx.step("nacht_gate_open"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=30.0, map=SCENARIO.map_name)
        ws.ready(ctx)
        _matrix.require_companions_gate(ctx, _matrix.NACHT, "1")
        ctx.send(f"points {ws.FUNDS}")

    with ctx.step("nacht_hire_and_upgrade"):
        common.open_station(ctx, "arsenal", spots=_matrix.NACHT.wings["spawn"])
        for _ in range(3):
            buy(ctx, "hire", visuals.HIRE_PRICE)
        for item, price in UPGRADES:
            buy(ctx, item, price)
        common.settle(ctx)
        ctx.capture("nacht_arsenal")
        common.close_station(ctx)
        # Nobody fights during the Prep Phase, so the whole bill is exact.
        ctx.require("exact_bill", ws.score(ctx) == ws.FUNDS - 3 * 5000 - 21000, str(ws.score(ctx)))
        ctx.capture("nacht_squad")

    for short in _matrix.CYCLE_ORDER[1:]:
        with ctx.step(f"carried_to_{short}"):
            stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=stage.offset + 1, timeout_s=PREP_S + 240.0, map=f"nazi_zombie_{short}")
            saved = ctx.tail.events_since(0, "BZ_EVENT", "GAUNTLET_BZ_SAVED")
            ctx.require(f"{short}_saved", bool(saved) and saved[-1].fields.get("companions") == SAVED, saved[-1].raw if saved else "none")
            require_redeployed(ctx, short, stage)

    with ctx.step("before_wipe"):
        # A zombie staged and killed in the Prep Phase breaks stock powerup_drop() (its counters start with the
        # first round), so fights are recorded, not staged. companion_tiers_* proves that every tier hurts.
        fires = ctx.tail.events_since(0, "BZ_EVENT", "COMPANION_FIRE")
        common.record(ctx, "redeployed_fires", [e.raw for e in fires])
        ctx.require("ledger_before_wipe", ledger(ctx).endswith("=" + SAVED), ledger(ctx))

    with ctx.step("team_wipe_clears"):
        wipe = ctx.wait_event("GAUNTLET_EVENT", "RUN_WIPE", since=stage.offset, timeout_s=PREP_S + 120.0)
        ctx.wait_event("GAUNTLET_EVENT", "RUN_RESET", since=wipe.offset, timeout_s=20.0)
        cleanup = ctx.wait_event("BZ_EVENT", "COMPANION_CLEANUP", since=stage.offset, timeout_s=20.0)
        ctx.require("squad_removed", cleanup.fields.get("removed") == "3", cleanup.raw)
        ctx.require("ledger_empty", ledger(ctx) == "", ledger(ctx))
        redeployed = ctx.tail.events_since(cleanup.offset, "BZ_EVENT", "COMPANION_SPAWN")
        ctx.require("nobody_redeployed", not redeployed, str([e.raw for e in redeployed]))
