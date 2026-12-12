"""#384 / #407: the host's steady per-client HUD peak with the heaviest Roguelite HUD and one live Elite.

A full 15-icon perk row, a squad of three Companions, the Gauntlet badge, a Brute Elite and an active
Insta-Kill on Gauntlet Roguelite Der Riese (Cycle 1 Stage 4). The steady peak after the Prep Phase must be at
most 29 (two spare under WaW's 31); the Stage-start peak must also fit the cap. See ``_hud_census_roguelite``.
"""

import _hud_census_roguelite as census

SCENARIO = census.scenario(
    "hud_census_peak_roguelite_factory",
    "Gauntlet Roguelite on Der Riese: full perk row, squad, Elite and Power-up stay under the 31-element HUD cap",
)


def run(ctx) -> None:
    census.run(ctx, ("brute",))
