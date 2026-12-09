"""Arriving on a Gauntlet Stage with a free gun slot: a carried gun is in hand.

Boots Nacht as a Stage in progress with Mule Kick, a Wunderwaffe and a Garand with launcher, so the issued
pistol keeps the third slot. The stock spawn draws that pistol after the restore; a carried gun must be drawn
again. Since the Mystery Box union (Base Zombies ADR-0012) Nacht has the Wunderwaffe itself, so it arrives as
``tesla_gun``, not as a Ray Gun stand-in, and no stand-in notice shows.
"""

import time

import _common as common
import _world_state as ws
from waw_harness.scenarios import Scenario

LEDGER = "tg:0,gl:0"
OWNER = "n_wavetest"  # the rig profile's player key

SCENARIO = Scenario(
    id="stock_weapon_gauntlet_arrival",
    title="Arriving with the pistol kept: a carried gun is in hand",
    map_name="nazi_zombie_prototype",
    tiers=("nightly",),
    dvars=ws.run_dvars(
        1, 1, ("prototype", "sumpf", "factory", "asylum"),
        ("gauntlet_test_prep_duration", "75"),
        ("con_gameMsgWindow0MsgTime", "5"),
        ("gauntlet_bz_perks", f"{OWNER}=mk|-|-"),
        ("gauntlet_bz_weapons", f"{OWNER}={LEDGER}"),
    ),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=300.0,
)


def run(ctx) -> None:
    with ctx.step("arrive"):
        event = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_RESTORED", since=0, timeout_s=90.0)
        ctx.require("ledger_kept", event.fields.get("weapons") == LEDGER, event.raw)
        for i in range(10):
            ctx.capture(f"arrival_{i}")
            time.sleep(1.0)
        probe = ctx.probe("weapons")
        common.record(ctx, "weapons", probe)
        names = probe["weapons"].split(",")
        ctx.require("pistol_kept", "zombie_colt" in names, str(names))
        ctx.require("carried_gun_in_hand", probe["current"] in ("tesla_gun", "m1garand_gl"), probe["current"])
