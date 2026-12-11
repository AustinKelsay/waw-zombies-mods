"""#407: the host's steady per-client HUD peak with the heaviest Roguelite HUD and three live Elites.

The late-Cycle case: the same full kit as ``hud_census_peak_roguelite_factory`` on Cycle 1 Stage 4, with a
Brute, a Charger and a Volatile up at once (from round 24 the director plans three solo). Before #407 each
Elite had its own HUD line, so three Elites took the client past the cap; now they share one line, and the
steady peak must be at most 29. See ``_hud_census_roguelite``.
"""

import _hud_census_roguelite as census

SCENARIO = census.scenario(
    "hud_census_three_elites_roguelite_factory",
    "Gauntlet Roguelite on Der Riese: full perk row, squad, three Elites and a Power-up stay under the 31-element HUD cap",
)


def run(ctx) -> None:
    census.run(ctx, ("brute", "charger", "volatile"))
