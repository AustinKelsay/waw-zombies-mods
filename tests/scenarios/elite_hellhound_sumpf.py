"""#361: a forced round-12 Hellhound Round on Shi No Numa has a Pack Leader and no Elite (ADR-0013, ADR-0015).

Arrange: invulnerable host in the starting hut, AI pinned, Hellhound Round 12 forced after round 1 (``dog_round``,
as ``pack_leader_readable_sumpf``). Assert: the round is a stock Hellhound Round with one Pack Leader; the
director logs ``id=elite;event=skip;reason=dog_round`` for it and plans nothing; for 20 game seconds the only live
variant is the Pack Leader and no Elite HUD line is up.
"""

import dataclasses

import _common as common
import _pack_leader as pl

# Shi No Numa's black intro fade can outlast the non-blank wait on the rig (see the matrix notes).
SCENARIO = dataclasses.replace(pl.scenario(
    "elite_hellhound_sumpf",
    "Shi No Numa: a forced round-12 Hellhound Round brings its Pack Leader and no Elite (#361)",
    timeout_s=900.0,
    map_name="nazi_zombie_sumpf",
), render_timeout_s=0.0)


def run(ctx) -> None:
    layout = pl.SHI_NO_NUMA
    with ctx.step("arrange"):
        since = pl.arrange_hellhound_round(ctx, 12, layout)

    with ctx.step("act_clear_round_one"):
        pl.clear_round_one(ctx, 12, since, layout)

    with ctx.step("assert_pack_leader_and_no_elite"):
        spawn = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=60.0, event="spawn")
        common.record(ctx, "spawn", spawn.raw)
        ctx.require("pack_leader", spawn.fields.get("id") == "pack_leader" and spawn.fields.get("round") == "12", spawn.raw)
        skip = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=10.0, event="skip", id="elite")
        common.record(ctx, "elite_skip", skip.raw)
        ctx.require("elite_skips_the_hellhound_round", skip.fields.get("round") == "12" and skip.fields.get("reason") == "dog_round", skip.raw)
        state = pl.wait_game_ms(ctx, 20000)
        common.record(ctx, "state", state)
        ctx.require("dog_round_12", state.get("dog_round") == "1" and state.get("round") == "12", str(state))
        variants = [v.split("/")[0] for v in state.get("variants", "-").split("|") if v != "-"]
        ctx.require("only_the_pack_leader", variants == ["pack_leader"], str(state))
        ctx.require("no_elite_hud", state.get("elite_hud") == "-", str(state))
        ctx.require("no_elite_plan", pl.variant_events(ctx, since, "plan") == [], "")
        ctx.require("no_elite_promote", pl.variant_events(ctx, since, "promote") == [], "")
        ctx.capture("hellhound_round_no_elite")
        pl.no_missing_assets(ctx)
