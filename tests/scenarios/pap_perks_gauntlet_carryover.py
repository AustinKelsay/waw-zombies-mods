"""Double Pack-a-Punch Wonder Weapons and every mod perk tier cross two Stage Transitions. RUN ON THE RIG.

Verruckt -> Der Riese -> Nacht, one round per Stage. The carryover audit (stage carryover sweep after
v0.11.0) found no live check for a Double Pack-a-Punched gun, the Elemental Wonder Weapons at their
Pack-a-Punch tiers, or Perk Tier 2 and Apex Perks beyond Juggernog crossing a Stage Transition.

The host starts Verruckt with every Standard Perk at Tier 1 and Tier 2 and all five Apex Perks (seeded
ledger), plus an Acid Sprayer at Double Pack-a-Punch and a Cryo Cannon at Pack-a-Punch (seeded). On
Verruckt the host buys a Ray Gun's Pack-a-Punch and Double Pack-a-Punch at the Station with real
clicks. Then, on every arrival:

- the ledger saved at Stage Clear holds ``rg:2,ac:2,cr:1`` and the restore re-encodes the same;
- the guns held are that map's copy at the right tier (Der Riese: native ``ray_gun_upgraded``; Nacht:
  the scripted Ray Gun), with the ``_pap2`` / ``_pap1`` Elemental variants;
- every Tier 1, Tier 2 and Apex perk is owned again, Juggernog II max health is back;
- each carried gun's reserve (with what is held past the engine cap) equals the Double PaP x Double
  Ammo reserve set for it, and the
  Elemental guns' reserves match what they were before the Transition.
"""

import _common as common
import _matrix
import _world_state as ws
from waw_harness.scenarios import Scenario

PREP_S = 75
ORDER = ("asylum", "factory", "prototype", "sumpf")
OWNER = "n_wavetest"  # the rig profile's player key
STANDARD = ("juggernog", "speed_cola", "double_tap", "quick_revive", "staminup", "mule_kick", "ap", "lucky",
            "lightweight", "brawler")
APEX = ("double_ammo", "lightweight_heavy", "second_chance", "blast_shield", "grenadier")
PERKS_SEED = "jg,sc,dt,qr,su,mk,ap,lk,lw,br|jg,sc,dt,qr,su,mk,ap,lk,lw,br|da,lh,sc,bs,gr"
WEAPONS_SEED = "ac:2,cr:1"
CARRIED = ("rg:2", "ac:2", "cr:1")
# map -> primaries held after the restore
ARRIVALS = {
    "factory": ("ray_gun_upgraded", "bz_acid_sprayer_pap2", "bz_cryo_cannon_pap1"),
    "prototype": ("ray_gun", "bz_acid_sprayer_pap2", "bz_cryo_cannon_pap1"),
}
ELEMENTAL = ("bz_acid_sprayer_pap2", "bz_cryo_cannon_pap1")
JUGG_II_MAX_HEALTH = "220"

SCENARIO = Scenario(
    id="pap_perks_gauntlet_carryover",
    title="Double PaP Wonder Weapons, Perk Tier 2 and Apex Perks carry over two Stage Transitions",
    map_name="nazi_zombie_asylum",
    tiers=("nightly",),
    dvars=ws.run_dvars(
        1, 1, ORDER,
        ("gauntlet_test_target_round", str(ws.START_ROUND)),
        ("gauntlet_test_prep_duration", str(PREP_S)),
        ("gauntlet_test_autoclear", "1"),
        ("gauntlet_bz_perks", f"{OWNER}={PERKS_SEED}"),
        ("gauntlet_bz_weapons", f"{OWNER}={WEAPONS_SEED}"),
    ),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=1200.0,
)


def csv(value: str) -> set[str]:
    return {tok for tok in value.split(",") if tok and tok != "-"}


def reserves(probe: dict[str, str]) -> dict[str, tuple[int, int]]:
    """<weapon> -> (reserve held, reserve set), the held reserve counting what sits past the engine cap."""
    out = {}
    for tok in csv(probe.get("reserves", "")):
        name, stock, target, overflow = tok.rsplit(":", 3)
        out[name] = (int(stock) + int(overflow), int(target))
    return out


def loadout(ctx, label: str) -> tuple[dict[str, str], dict[str, str]]:
    perks = ctx.probe("perks_owned")
    weapons = ctx.probe("weapons")
    common.record(ctx, label, {"perks": perks, "weapons": weapons})
    return perks, weapons


def require_perks(ctx, label: str, perks: dict[str, str]) -> None:
    ctx.require(f"{label}_t1_all", csv(perks.get("t1", "")) == set(STANDARD), perks.get("t1", ""))
    ctx.require(f"{label}_t2_all", csv(perks.get("t2", "")) == set(STANDARD), perks.get("t2", ""))
    ctx.require(f"{label}_apex_all", csv(perks.get("apex", "")) == set(APEX), perks.get("apex", ""))
    ctx.require(f"{label}_jugg_ii_health", perks.get("maxhealth") == JUGG_II_MAX_HEALTH, str(perks))


def require_reserves(ctx, label: str, weapons: dict[str, str], guns) -> dict[str, tuple[int, int]]:
    got = reserves(weapons)
    for gun in guns:
        stock, target = got.get(gun, (-1, -1))
        ctx.require(f"{label}_{gun}_reserve_set", target > 0 and stock == target, f"{gun}: {got.get(gun)}")
    return got


def buy_pap(ctx, plan) -> None:
    common.open_station(ctx, "pap", spots=plan.stations)
    single = common.click_item(ctx, "pap", "btn_pap_single", "single_pap", spots=plan.stations)
    ctx.require("ray_gun_pap_bought", single.fields.get("status") == "ok", single.raw)
    common.settle(ctx, strict=False)
    double = common.click_item(ctx, "pap", "btn_pap_double", "double_pap", spots=plan.stations)
    ctx.require("ray_gun_double_pap_bought", double.fields.get("status") == "ok", double.raw)
    common.close_station(ctx)


def run(ctx) -> None:
    with ctx.step("verruckt_gear_up"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=30.0, map=SCENARIO.map_name)
        seeded = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_RESTORED", since=stage.offset, timeout_s=60.0,
                                map=SCENARIO.map_name)
        common.record(ctx, "asylum_seed_restored", seeded.fields)
        ws.ready(ctx)
        ctx.send(f"points {ws.FUNDS}")
        ctx.send("give_weapon ray_gun")
        common.settle(ctx, strict=False)
        buy_pap(ctx, _matrix.VERRUCKT)
        perks, weapons = loadout(ctx, "asylum")
        require_perks(ctx, "asylum", perks)
        names = csv(weapons.get("weapons", ""))
        ctx.require("asylum_guns", {"ray_gun", *ELEMENTAL} <= names, weapons.get("weapons", ""))
        before = require_reserves(ctx, "asylum", weapons, ("ray_gun", *ELEMENTAL))

    for short in ORDER[1:3]:
        with ctx.step(f"carried_to_{short}"):
            stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=stage.offset + 1, timeout_s=PREP_S + 240.0,
                                   map=f"nazi_zombie_{short}")
            saves = ctx.tail.events_since(0, "BZ_EVENT", "GAUNTLET_BZ_SAVED")
            saved = saves[-1].fields.get("weapons", "") if saves else ""
            ctx.require(f"{short}_saved", csv(saved) == set(CARRIED), saves[-1].raw if saves else "none")
            ctx.require(f"{short}_saved_perks", saves[-1].fields.get("perks") == PERKS_SEED, saves[-1].raw)
            restored = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_RESTORED", since=stage.offset, timeout_s=60.0,
                                      map=f"nazi_zombie_{short}")
            common.record(ctx, f"{short}_restored", restored.fields)
            ctx.require(f"{short}_ledger_kept", restored.fields.get("weapons") == saved, restored.raw)
            ctx.require(f"{short}_perk_counts", (restored.fields.get("t1"), restored.fields.get("t2"),
                                                 restored.fields.get("apex")) == ("10", "10", "5"), restored.raw)
            ctx.require(f"{short}_dpap_count", restored.fields.get("bz_dpap") == "2", restored.raw)
            ws.ready(ctx)
            perks, weapons = loadout(ctx, short)
            require_perks(ctx, short, perks)
            names = csv(weapons.get("weapons", ""))
            ctx.require(f"{short}_guns_held", set(ARRIVALS[short]) <= names, weapons.get("weapons", ""))
            got = require_reserves(ctx, short, weapons, ARRIVALS[short])
            for gun in ELEMENTAL:
                ctx.require(f"{short}_{gun}_reserve_kept", got[gun][1] == before[gun][1],
                            f"before {before[gun]}, after {got[gun]}")
            ctx.capture(f"{short}_arrived")
            errors = ctx.tail.fatal_errors(stage.offset)
            ctx.require(f"{short}_no_script_errors", not errors, "; ".join(errors[:3]))
