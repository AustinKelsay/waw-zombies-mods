"""Force stale modifier state and verify Stage 5 survival has both shops and no draft."""
import _common as common
import _directive as dv

# WaW silently drops +map after 32 startup commands. The normal target
# is already set and a fresh boot has no saved player perks.
DVAR = dv.gauntlet_dvars("factory", cycle=2, stage=5, start_round=21, target_round=26, prep_s=90,
    extra=(("gauntlet_roguelite", "0"), ("gauntlet_test_directive", "bargain_bin"),
           ("gauntlet_test_bounty", "elite_hunter"), ("gauntlet_boons", "n_wavetest=1|1|0|0HEA")))
SCENARIO = dv.scenario(
    "gauntlet_survival_factory", "Plain Gauntlet ignores Roguelite rolls and offers",
    tuple((k, v) for k, v in DVAR if k not in ("gauntlet_player_perks", "gauntlet_test_target_round")),
    timeout_s=240,
)


def run(ctx):
    with ctx.step("survival prep"):
        ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=60, stage="5", roguelite="0")
        ctx.wait_event("GAUNTLET_EVENT", "DIRECTIVE", since=0, timeout_s=15, ids="none")
        ctx.wait_event("GAUNTLET_EVENT", "PREP_PHASE_START", since=0, timeout_s=60)
        common.arrange_solo(ctx, points=20000)
        common.buy_from_station(ctx, "perks", "btn_perk_juggernog", "juggernog", cost=2500, score_before=20000)
        common.buy_from_station(ctx, "arsenal", "btn_req_apex_insurance", "apex_insurance",
                                cost=5000, score_before=17500)
        ctx.tail.poll()
        for event in ("BOUNTY", "BOON", "DIRECTIVE_EFFECT"):
            ctx.require("no_" + event, not ctx.tail.events_since(0, "GAUNTLET_EVENT", event), event)
        ctx.capture("survival_prep")
