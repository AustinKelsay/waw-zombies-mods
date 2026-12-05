"""Opt-in native dvar write probe: ordinary script writes are expected to error.

Run separately from the gait diagnostic; a script error is never classified
as a passing gameplay scenario. Both GSC APIs are attempted in a single fixed-list batch.
"""
import _common as common
from hellhound_anim_probe import DVARS, console_cfg
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="hellhound_anim_dvars",
    title="Retail native animation dvar console, saved-script and ordinary-script writes",
    map_name="nazi_zombie_factory",
    tiers=(),
    dvars=(*common.ENHANCED_DVARS, ("developer", "1"), ("monkeytoy", "0"), ("net_port", "28969")),
    launch_cmd="+map",
    fresh_boot=True,
    timeout_s=90,
)


def run(ctx):
    with ctx.step("registered_dvars_and_console_writes"):
        common.arrange_solo(ctx, points=500, freeze=False)
        lines = ["dvarlist", "sv_cheats", "developer"]
        for name, default, alternative in DVARS:
            lines.extend([name, f"set {name} {alternative}", name, f"set {name} {default}", name])
        console_cfg(ctx, lines)
    with ctx.step("gsc_ordinary_dvar_writes_expected_native_error"):
        ctx.send("anim_diag write all")
