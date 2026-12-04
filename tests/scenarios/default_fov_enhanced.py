import _common as common
import _fov
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="default_fov_enhanced",
    title="Enhanced Mode: cg_fov is 90 after spawn (#150)",
    map_name="nazi_zombie_asylum",
    tiers=("pr", "nightly",),
    dvars=common.ENHANCED_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
    render_timeout_s=0.0,  # the FOV oracle reads the engine's dvar writes
)


def run(ctx) -> None:
    _fov.run_check(ctx, _fov.DEFAULT_FOV)
