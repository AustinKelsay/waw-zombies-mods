"""Frame evidence for #309: Tier I and Tier II held guns through all four Stock Maps.

Seed a Tier I PPSh and Tier II Ray Gun, then take real weapon-switch input and
capture short bursts of the viewmodel on each Stage. The PPSh on Nacht is the
imported map copy. The server ledger remains the independent state oracle.
"""
import time

import _common as common
import _world_state as ws
from waw_harness.scenarios import Scenario, wait_rendered

ORDER = ("prototype", "factory", "asylum", "sumpf")
OWNER = "n_wavetest"
CARRIED = "pp:1,rg:2"
WEAPONS = {
    "prototype": {"zombie_ppsh": 1, "ray_gun": 2},
    "factory": {"zombie_ppsh_upgraded": 1, "ray_gun_upgraded": 2},
    "asylum": {"ppsh": 1, "ray_gun": 2},
    "sumpf": {"zombie_ppsh": 1, "ray_gun": 2},
}
PREP_S = 75

SCENARIO = Scenario(
    id="pap_visible_carryover",
    title="Pack-a-Punch viewmodel mark and weapon-name suffix through four maps",
    map_name="nazi_zombie_prototype",
    tiers=("nightly",),
    dvars=ws.run_dvars(
        1, 1, ORDER,
        ("gauntlet_test_target_round", str(ws.START_ROUND)),
        ("gauntlet_test_prep_duration", str(PREP_S)),
        ("gauntlet_test_autoclear", "1"),
        ("gauntlet_bz_weapons", f"{OWNER}={CARRIED}"),
    ),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=1600.0,
)


def run(ctx):
    offset = 0
    for short in ORDER:
        with ctx.step(f"{short}_visual"):
            stage = ctx.wait_event(
                "GAUNTLET_EVENT", "STAGE_INIT", since=offset,
                timeout_s=PREP_S + 240.0, map=f"nazi_zombie_{short}",
            )
            offset = stage.offset + 1
            restored = ctx.wait_event(
                "BZ_EVENT", "GAUNTLET_BZ_RESTORED", since=stage.offset,
                timeout_s=60.0, map=f"nazi_zombie_{short}",
            )
            ctx.require("tiers_restored", set(restored.fields.get("weapons", "").split(",")) == set(CARRIED.split(",")),
                        restored.raw)
            ws.ready(ctx)
            wait_rendered(ctx.display, ctx.window, ctx.evidence.ensure() / ".render_probe.png",
                          timeout_s=180.0, min_variance=20.0)
            expected = WEAPONS[short]
            captured = set()
            for _ in range(4):
                probe = ctx.probe("weapons")
                current = probe["current"]
                if current in expected and current not in captured:
                    time.sleep(2.0)
                    ctx.capture_burst(f"{short}_pap{expected[current]}_{current}", 8, 0.20)
                    captured.add(current)
                if captured == set(expected):
                    break
                # The WaveTest profile binds MWHEELDOWN, not the 1 key.
                with ctx.input.hold_button(5):
                    time.sleep(0.05)
                time.sleep(2.0)
            ctx.require("both_tiers_captured", captured == set(expected), str(captured))
            common.record(ctx, "captured", sorted(captured))
            errors = ctx.tail.fatal_errors(stage.offset)
            ctx.require("no_script_or_asset_errors", not errors, "; ".join(errors[:3]))
