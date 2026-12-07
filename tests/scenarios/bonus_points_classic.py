"""Classic Mode keeps the stock Power-up pool: no Bonus Points, and the forced drop is refused (#266)."""

import _common as common
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="bonus_points_classic",
    title="Classic Mode on Der Riese has no Bonus Points in the drop pool",
    map_name="nazi_zombie_factory",
    tiers=("nightly",),
    dvars=common.CLASSIC_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=180.0,
)


def run(ctx) -> None:
    with ctx.step("probe_pool"):
        ctx.send("ping")  # Classic has no build-parity handshake (classic_mode_isolation)
        ctx.send("invuln 1")
        ctx.send("freeze_ai 1")
        probe = ctx.probe("powerups")
        names = set(p for p in probe.get("pool", "").split(",") if p)
        ctx.require("stock_pool", names == {"nuke", "insta_kill", "double_points", "full_ammo", "carpenter"}, str(probe))
        ctx.require("no_forced_drop_fn", probe.get("forced") == "0", str(probe))
        reply = ctx.bridge.send("drop_bonus_points 100")  # ctx.send raises on a refusal
        ctx.require("drop_refused", not reply.ok and reply.ack.fields.get("err") == "no_bonus_points", reply.ack.raw)
