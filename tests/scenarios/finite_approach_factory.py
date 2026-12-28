"""Approach the perk kiosk before the last kill pays for Quick Revive."""
from dataclasses import replace

import finite_courtyard_perk as courtyard

SCENARIO = replace(
    courtyard.SCENARIO,
    id="finite_approach_factory",
    title="Approach while 40 points short, earn the difference and buy Quick Revive",
)


def run(ctx):
    courtyard.run_trip(ctx, pressure=True, approach=True)
