"""Wall buys on nazi_zombie_sumpf (ADR-0011); see _wallbuys.py."""
from _wallbuys import run_map, spec

SCENARIO = spec("nazi_zombie_sumpf")


def run(ctx):
    run_map(ctx, SCENARIO.map_name)
