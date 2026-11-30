import _common as common
import _fov
from waw_harness.scenarios import Scenario

SCENARIO = Scenario(
    id="default_fov_gauntlet",
    title="Zombie Gauntlet: cg_fov is 90 after spawn (#150)",
    map_name="nazi_zombie_prototype",
    tiers=("nightly",),
    dvars=(("gauntlet_enabled", "1"),),
    launch_cmd="+map",
    fresh_boot=True,
)


def run(ctx) -> None:
    _fov.run_check(ctx, _fov.DEFAULT_FOV)
