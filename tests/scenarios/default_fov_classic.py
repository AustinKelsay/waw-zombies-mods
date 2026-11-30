import _common as common
import _fov
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="default_fov_classic",
    title="Classic Mode: cg_fov stays at the stock 65 (#150)",
    map_name="nazi_zombie_asylum",
    tiers=("nightly",),
    dvars=common.CLASSIC_DVARS,
    launch_cmd="+map",
    fresh_boot=True,
)


def run(ctx) -> None:
    _fov.run_check(ctx, _fov.STOCK_FOV)
