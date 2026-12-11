"""Equipment and grenades cross three real Gauntlet Stage Transitions. RUN ON THE RIG.

Der Riese -> Nacht -> Shi No Numa -> Verruckt, one round per Stage, starting with a seeded ledger of
frags, Monkey Bombs and Bouncing Betties. Each map gives what it has through its own stock script (or, for
Monkey Bombs off Der Riese, maps\_bz_monkey's port, #398) and parks the rest: only Nacht's missing Betties.
``equipment_gauntlet_mine_*`` prove the mines a map hands back really go off.
"""

import _common as common
import _equipment as equipment
import _world_state as ws
from _equipment import BETTY, FRAG, MONKEY, OWNER
from waw_harness.scenarios import Scenario

PREP_S = 75
ORDER = ("factory", "prototype", "sumpf", "asylum")
# map -> (held, parked)
ARRIVALS = {
    "factory": ({BETTY, MONKEY}, set()),
    "prototype": ({MONKEY}, {"bt"}),
    "sumpf": ({BETTY, MONKEY}, set()),
    "asylum": ({BETTY, MONKEY}, set()),
}

SCENARIO = Scenario(
    id="equipment_gauntlet_carryover",
    title="Betties, Monkey Bombs and frags carry over three Stage Transitions",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=ws.run_dvars(
        1, 1, ORDER,
        ("gauntlet_test_target_round", str(ws.START_ROUND)),
        ("gauntlet_test_prep_duration", str(PREP_S)),
        ("gauntlet_test_autoclear", "1"),
        ("gauntlet_bz_gear", f"{OWNER}=fr:3,mk:2,bt:2"),
    ),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=1200.0,
    render_timeout_s=0.0,  # Shi No Numa may stay black for minutes; telemetry does not need the picture
)


def counts(raw: str) -> dict[str, int]:
    out = {}
    for token in raw.split(","):
        if token.count(":") == 1:
            code, count = token.split(":")
            out[code] = int(count)
    return out


def require_arrival(ctx, short: str, offset: int, saved: dict | None) -> dict[str, int]:
    event = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_RESTORED", since=offset, timeout_s=60.0, map=f"nazi_zombie_{short}")
    common.record(ctx, f"{short}_restored", event.fields)
    got = counts(event.fields.get("gear", ""))
    held, parked = ARRIVALS[short]
    if saved is not None:
        for code in ("bt", "mk"):
            ctx.require(f"{short}_{code}_count_kept", got.get(code) == saved.get(code), f"saved {saved}, restored {got}")
    ws.ready(ctx)
    names = set(ctx.probe("weapons")["weapons"].split(","))
    ctx.require(f"{short}_held", held <= names, str(names))
    ctx.require(f"{short}_parked_not_held", not ({BETTY, MONKEY} - held) & names, str(names))
    ctx.require(f"{short}_parked_kept", parked <= set(got), event.raw)
    ctx.require(f"{short}_frags", equipment.clips(ctx).get(FRAG, 0) >= got.get("fr", 0) > 0, f"{equipment.clips(ctx)} {got}")
    ctx.capture(f"{short}_arrived")
    return got


def run(ctx) -> None:
    offset = 0
    saved: dict | None = {"bt": 2, "mk": 2}
    for short in ORDER:
        with ctx.step(f"arrive_{short}"):
            timeout = 30.0 if short == ORDER[0] else PREP_S + 240.0
            stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=offset, timeout_s=timeout, map=f"nazi_zombie_{short}")
            if short != ORDER[0]:
                event = ctx.tail.events_since(0, "BZ_EVENT", "GAUNTLET_BZ_SAVED")[-1]
                saved = counts(event.fields.get("gear", ""))
                common.record(ctx, f"{short}_saved", event.fields)
            offset = stage.offset + 1
            require_arrival(ctx, short, stage.offset, saved)
            errors = ctx.tail.fatal_errors(stage.offset)
            ctx.require(f"{short}_no_script_errors", not errors, "; ".join(errors[:3]))
