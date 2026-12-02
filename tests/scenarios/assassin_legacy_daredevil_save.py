"""A Gauntlet ledger written before the rename (class ``daredevil``) loads as Assassin (ADR-0009).

Boots as Stage 1 of a Gauntlet Run with ``gauntlet_bz_perm`` holding ``daredevil`` for the rig profile,
so the real restore path runs on arrival: ``GAUNTLET_BZ_RESTORED`` reports ``class=assassin`` and the
host really is an Assassin (``probe perks``). No Daredevil is left anywhere in the live state.
"""

import _common as common
import _equipment as equipment
import _world_state as ws
from waw_harness.scenarios import Scenario

ORDER = ("factory", "prototype", "sumpf", "asylum")

SCENARIO = Scenario(
    id="assassin_legacy_daredevil_save",
    title="An old Gauntlet save that says daredevil loads as Assassin",
    map_name="nazi_zombie_factory",
    tiers=("pr", "nightly"),
    dvars=ws.run_dvars(
        1, 1, ORDER,
        ("gauntlet_test_target_round", str(ws.START_ROUND)),
        ("gauntlet_bz_perm", f"{equipment.OWNER}=daredevil|-|knife"),
    ),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=240.0,
    render_timeout_s=0.0,
)


def run(ctx) -> None:
    with ctx.step("arrive"):
        stage = ctx.wait_event("GAUNTLET_EVENT", "STAGE_INIT", since=0, timeout_s=60.0, map="nazi_zombie_factory")
        restored = ctx.wait_event("BZ_EVENT", "GAUNTLET_BZ_RESTORED", since=stage.offset, timeout_s=60.0,
                                  map="nazi_zombie_factory")
        common.record(ctx, "restored", restored.fields)
        ws.ready(ctx)

    with ctx.step("assert_assassin"):
        ctx.require("restored_class_assassin", restored.fields.get("class") == "assassin", restored.raw)
        perks = ctx.probe("perks")
        ctx.require("host_class_assassin", perks.get("class") == "assassin", str(perks))
        ctx.capture("arrived_as_assassin")
