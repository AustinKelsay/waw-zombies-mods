"""#364: labelled captures of the Brute, Charger and Volatile on Der Riese, Enhanced Mode round 12.

Frames ``factory_brute.png``, ``factory_charger.png`` and ``factory_volatile.png``, each with the Elite and its HUD line
(see ``_elite_captures``).
"""

import _elite_captures as caps

SCENARIO = caps.scenario("factory")


def run(ctx) -> None:
    caps.run(ctx, "factory")
