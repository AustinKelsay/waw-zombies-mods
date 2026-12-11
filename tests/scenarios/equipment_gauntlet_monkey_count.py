"""#388: one Monkey Bomb thrown of three is saved as two, parked on Nacht, and handed back on Der Riese. RUN ON THE RIG.

Der Riese -> Nacht -> Der Riese (Cycle 1 Stages 3 and 4, then Cycle 2 Stage 1), one round per Stage. On
Der Riese the Monkey Bombs are given as the stock Mystery Box gives them (one engine ``GiveWeapon``, with
the weapon file's 3), so the ledger reads the clip the playtest's Box roll left. One goes with the real
throw key, and the Stage Clear save must record ``mk:2``. Nacht has no Monkey Bombs: the ledger keeps
``mk:2`` and the STATUS line under the Gauntlet badge says so, with the count and the map. Back on
Der Riese the player holds 2.
"""

import time

import _common as common
import _equipment as equipment
import _world_state as ws
from _equipment import MONKEY, OWNER, THROW_KEYS, THROW_SPOT
from waw_harness.scenarios import Scenario

PREP_S = 90
ORDER = ("asylum", "sumpf", "factory", "prototype")  # booted as Stage 3, Der Riese
NEXT_CYCLE = ("factory", "asylum", "sumpf", "prototype")
PARKED_LABEL = "2 Monkey Bombs kept for Der Riese"

SCENARIO = Scenario(
    id="equipment_gauntlet_monkey_count",
    title="#388: a Monkey Bomb thrown of three carries two, parked and labelled on Nacht, back on Der Riese",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=ws.run_dvars(
        1, 3, ORDER,
        ("gauntlet_test_next_cycle_order", ws.names(NEXT_CYCLE)),
        ("gauntlet_test_target_round", str(ws.START_ROUND)),
        ("gauntlet_test_prep_duration", str(PREP_S)),
        ("gauntlet_test_autoclear", "1"),
    ),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=1200.0,
)


def gear(event) -> dict[str, int]:
    out = {}
    for token in event.fields.get("gear", "").split(","):
        if token.count(":") == 1:
            code, count = token.split(":")
            out[code] = int(count)
    return out


def arrive(ctx, short: str, since: int):
    stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=since, timeout_s=PREP_S + 300.0, map=f"nazi_zombie_{short}")
    restored = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_RESTORED", since=stage.offset, timeout_s=60.0, map=f"nazi_zombie_{short}")
    common.record(ctx, f"{short}_restored", restored.fields)
    ws.ready(ctx)
    return stage, restored


def no_script_errors(ctx, label: str, since: int) -> None:
    errors = ctx.tail.fatal_errors(since)
    ctx.require(f"{label}_no_script_errors", not errors, "; ".join(errors[:3]))


def run(ctx) -> None:
    with ctx.step("roll_and_throw_on_der_riese"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=60.0, map="nazi_zombie_factory")
        ws.ready(ctx)
        x, y, z = THROW_SPOT["factory"]
        ctx.send(f"teleport {x} {y} {z} 90 70")
        ctx.send(f"give_weapon {MONKEY}")  # the Box's grant: GiveWeapon, so the clip is the weapon file's
        time.sleep(1.5)
        given = equipment.clips(ctx).get(MONKEY, 0)
        common.record(ctx, "given", {"clip": given})
        ctx.require("box_grant_reads_three", given == 3, str(equipment.clips(ctx)))
        ctx.refocus()
        ctx.input.press(THROW_KEYS[MONKEY], 0.3)
        after, deadline = given, time.monotonic() + 8.0
        while after == given and time.monotonic() < deadline:
            time.sleep(0.3)
            after = equipment.clips(ctx).get(MONKEY, 0)
        ctx.capture("factory_thrown")
        ctx.require("one_thrown", after == 2, f"{given} -> {after}")
        no_script_errors(ctx, "factory", stage.offset)

    with ctx.step("stage_clear_saves_two"):
        saved = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_SAVED", since=stage.offset, timeout_s=PREP_S + 180.0,
                               player=OWNER, map="nazi_zombie_factory")
        common.record(ctx, "factory_saved", saved.fields)
        ctx.require("saved_mk_2", gear(saved).get("mk") == 2, saved.raw)

    with ctx.step("parked_and_shown_on_nacht"):
        stage, restored = arrive(ctx, "prototype", saved.offset)
        ctx.require("nacht_keeps_mk_2", gear(restored).get("mk") == 2, restored.raw)
        names = set(ctx.probe("weapons")["weapons"].split(","))
        ctx.require("nacht_holds_no_monkey", MONKEY not in names, str(names))
        time.sleep(9.0)  # the spawn-in line comes 8 s after the spawn
        hud = ctx.probe("hud")
        common.record(ctx, "nacht_hud", hud)
        ctx.capture("nacht_parked_status")
        ctx.require("nacht_status_shows_parked_count", PARKED_LABEL in hud.get("status", ""), str(hud))
        no_script_errors(ctx, "prototype", stage.offset)

    with ctx.step("given_back_on_der_riese"):
        saved = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_SAVED", since=stage.offset, timeout_s=PREP_S + 180.0,
                               player=OWNER, map="nazi_zombie_prototype")
        ctx.require("nacht_saves_mk_2", gear(saved).get("mk") == 2, saved.raw)
        stage, restored = arrive(ctx, "factory", saved.offset)
        ctx.require("der_riese_restores_mk_2", gear(restored).get("mk") == 2, restored.raw)
        ctx.require("der_riese_holds_2", equipment.clips(ctx).get(MONKEY) == 2, str(equipment.clips(ctx)))
        hud = ctx.probe("hud")
        common.record(ctx, "der_riese_hud", hud)
        ctx.require("der_riese_status_has_no_parked_line", "Monkey" not in hud.get("status", ""), str(hud))
        ctx.capture("der_riese_given_back")
        no_script_errors(ctx, "factory_again", stage.offset)
