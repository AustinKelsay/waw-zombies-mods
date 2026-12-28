"""Fight a live zombie, resume the perk trip, and verify the solo revive charge."""
from dataclasses import replace

import finite_courtyard_perk as courtyard

SCENARIO = replace(
    courtyard.SCENARIO,
    id="finite_courtyard_pressure",
    title="Kill a moving threat and resume the Quick Revive purchase on Der Riese",
)


def run(ctx):
    courtyard.run_trip(ctx, pressure=True)
