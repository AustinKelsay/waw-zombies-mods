"""#361: the Elite director on Nacht der Untoten in Enhanced Mode (Base Zombies ADR-0015, #106).

No Elite in round 11; one Brute promoted mid-round 12 (5,052 solo), its spark pulse loaded on a map with no
Hellhound FX, its BRUTE line at lane y 132, on one of Nacht's three run cycles; its knife kill pays 200; two
Brutes in round 18 (8,932 each), at lane y 132 and 146 (see ``_elite_director_rounds``).
"""

import _elite_director as ed
import _elite_director_rounds as rounds

SCENARIO = ed.enhanced_scenario(
    "elite_director_prototype",
    "Elite director on Nacht der Untoten, Enhanced Mode: none in round 11, one Brute in round 12, two in round 18, "
    "pulse and HUD lines on a map without Hellhound FX (#361)",
    ed.NACHT,
    timeout_s=2400.0,
)


def run(ctx) -> None:
    rounds.run(ctx, ed.NACHT, gauntlet=False)
