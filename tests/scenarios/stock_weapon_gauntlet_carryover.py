"""Stock guns and their Pack-a-Punch cross three real Gauntlet Stage Transitions. RUN ON THE RIG.

Shi No Numa -> Nacht -> Der Riese -> Verruckt, one round per Stage. The Wunderwaffe, a Garand with
launcher (an alt-mode weapon) and a PPSh with a real Station Pack-a-Punch, held with Mule Kick, must
arrive as each map's own copy of the same gun: since the Mystery Box union (Base Zombies ADR-0012)
the Wunderwaffe and the PPSh exist on Nacht and Verruckt too, so no stand-in is played, and Der Riese
gives the native *_upgraded guns.
"""

import _common as common
from _next_map import require_hud_announcement
import _matrix
import _world_state as ws
from waw_harness.scenarios import Scenario

PREP_S = 75
ORDER = ("sumpf", "prototype", "factory", "asylum")
# map -> (ledger it arrives with, primaries held after the restore)
ARRIVALS = {
    "prototype": ("tg:0,gl:0,pp:1", ("tesla_gun", "m1garand_gl", "zombie_ppsh")),
    "factory": ("tg:1,gl:0,pp:1", ("tesla_gun_upgraded", "m1garand_gl_zombie", "zombie_ppsh_upgraded")),
    "asylum": ("tg:1,gl:0,pp:1", ("tesla_gun", "m1garand_gl_zombie", "ppsh")),
}
OWNER = "n_wavetest"  # the rig profile's player key
PISTOLS = ("zombie_colt", "colt")

SCENARIO = Scenario(
    id="stock_weapon_gauntlet_carryover",
    title="Stock guns and Pack-a-Punch carry over three Stage Transitions as each map's own weapon",
    map_name="nazi_zombie_sumpf",
    tiers=("nightly",),
    dvars=ws.run_dvars(
        1, 1, ORDER,
        ("gauntlet_test_target_round", str(ws.START_ROUND)),
        ("gauntlet_test_prep_duration", str(PREP_S)),
        ("gauntlet_test_autoclear", "1"),
        ("gauntlet_bz_perks", f"{OWNER}=mk|-|-"),
    ),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=1200.0,
    render_timeout_s=0.0,  # Shi No Numa may stay black for minutes; telemetry and menus do not need the picture
)


def held(ctx, label: str) -> tuple[list[str], str]:
    probe = ctx.probe("weapons")
    common.record(ctx, f"{label}_weapons", probe)
    return probe["weapons"].split(","), probe["current"]


def buy_single_pap(ctx, plan) -> None:
    common.open_station(ctx, "pap", spots=plan.stations)
    event = common.click_item(ctx, "pap", "btn_pap_single", "single_pap", spots=plan.stations)
    ctx.require("pap_bought", event.fields.get("status") == "ok", event.raw)
    common.close_station(ctx)


def require_arrival(ctx, short: str, stage) -> None:
    expected, guns = ARRIVALS[short]
    events = ctx.tail.events_since(0, "BZ_EVENT", "GAUNTLET_BZ_SAVED")
    saved = events[-1].fields.get("weapons", "") if events else ""
    # The engine can enumerate the arranged guns in a different order. Check every family and
    # tier, then verify restore preserves the actual order from this run.
    ctx.require(f"{short}_saved", sorted(saved.split(",")) == sorted(expected.split(",")), events[-1].raw if events else "none")
    event = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_RESTORED", since=stage.offset, timeout_s=60.0, map=f"nazi_zombie_{short}")
    common.record(ctx, f"{short}_restored", event.fields)
    ctx.require(f"{short}_ledger_kept", event.fields.get("weapons") == saved, event.raw)
    ws.ready(ctx)
    names, current = held(ctx, short)
    ctx.require(f"{short}_guns_held", all(gun in names for gun in guns), str(names))
    ctx.require(f"{short}_pistol_gone", not any(p in names for p in PISTOLS), str(names))
    ctx.require(f"{short}_carried_gun_in_hand", current in guns, current)
    ctx.capture(f"{short}_arrived")
    errors = ctx.tail.fatal_errors(stage.offset)
    ctx.require(f"{short}_no_script_errors", not errors, "; ".join(errors[:3]))


def run(ctx) -> None:
    with ctx.step("sumpf_gear_up"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=30.0, map=SCENARIO.map_name)
        require_hud_announcement(ctx, stage, label="GAUNTLET", expected=f"nazi_zombie_{ORDER[1]}")
        ws.ready(ctx)
        ctx.send(f"points {ws.FUNDS}")
        ctx.send("give_weapon tesla_gun")
        common.settle(ctx, strict=False)
        ctx.send("give_weapon m1garand_gl_zombie")
        common.settle(ctx, strict=False)
        ctx.send("give_weapon zombie_ppsh")
        common.settle(ctx, strict=False)
        buy_single_pap(ctx, _matrix.SHI_NO_NUMA)
        names, _current = held(ctx, "sumpf")
        ctx.require("sumpf_guns", "tesla_gun" in names and "zombie_ppsh" in names, str(names))

    for short in ORDER[1:]:
        with ctx.step(f"carried_to_{short}"):
            stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=stage.offset + 1, timeout_s=PREP_S + 240.0, map=f"nazi_zombie_{short}")
            expected = ORDER[ORDER.index(short) + 1] if short != ORDER[-1] else None
            require_hud_announcement(ctx, stage, label="GAUNTLET", expected=f"nazi_zombie_{expected}" if expected else None)
            require_arrival(ctx, short, stage)
            if short == "prototype":
                # Pack-a-Punch the imported Wunderwaffe at Nacht's Station: Der Riese gives it back native-upgraded.
                ctx.send("give_weapon tesla_gun")  # already held: just switch to it
                common.settle(ctx, strict=False)
                names, current = held(ctx, "prototype_before_pap")
                ctx.require("prototype_wunderwaffe_in_hand", current == "tesla_gun", current)
                buy_single_pap(ctx, _matrix.NACHT)
