"""#361: the Elite director on Verruckt in Zombie Gauntlet (Base Zombies ADR-0015, #106).

Boots Verruckt as Cycle 1 Stage 2 of a Run in progress from round 11 (target round 30, so the Stage never clears
here). The Gauntlet keys Elites on the round number, as Enhanced Mode does: none in round 11, one Brute in round 12,
two in round 18. Each line sits 18 lower than in Enhanced Mode, under the Gauntlet badge: lane y 150 and 164 (see
``_elite_director_rounds``).
"""

import _elite_director as ed
import _elite_director_rounds as rounds

SCENARIO = ed.gauntlet_scenario(
    "elite_director_asylum",
    "Elite director on Verruckt, Zombie Gauntlet: none in round 11, one Brute in round 12, two in round 18, HUD lines "
    "under the Gauntlet badge (#361)",
    ed.VERRUCKT,
    cycle=1,
    stage=2,
    start_round=11,
    target_round=30,
    roguelite=False,
    timeout_s=2400.0,
)


def run(ctx) -> None:
    rounds.run(ctx, ed.VERRUCKT, gauntlet=True)
