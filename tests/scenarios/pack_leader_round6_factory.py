"""#267: a forced round-6 Hellhound Round on Der Riese stays stock: no Pack Leader (ADR-0013)."""

import time

import _pack_leader as pl

SCENARIO = pl.scenario(
    "pack_leader_round6_factory",
    "A forced round-6 Hellhound Round on Der Riese spawns hounds and no Pack Leader (#267)",
    timeout_s=480.0,
)


def run(ctx) -> None:
    with ctx.step("arrange"):
        since = pl.arrange_hellhound_round(ctx, 6)

    with ctx.step("act_clear_round_one"):
        pl.clear_round_one(ctx, 6, since)

    with ctx.step("assert_no_pack_leader"):
        skip = ctx.wait_event("BZ_EVENT", "VARIANT", since=since, timeout_s=10.0, event="skip")
        ctx.require("skipped_for_the_round", skip.fields.get("round") == "6" and skip.fields.get("reason") == "round", skip.raw)
        # Hounds arrive after the stock 7 s intro; watch the whole spawn window.
        deadline = time.monotonic() + 40
        dogs_seen = False
        while time.monotonic() < deadline:
            state = pl.variant(ctx)
            dogs_seen = dogs_seen or int(state.get("dogs", "0")) > 0
            ctx.require("no_pack_leader", state.get("count") == "0", str(state))
            time.sleep(1.0)
        ctx.require("stock_hounds_spawned", dogs_seen, "")
        ctx.require("no_spawn_event", pl.variant_events(ctx, since, "spawn") == [], "")
        pl.no_missing_assets(ctx)
