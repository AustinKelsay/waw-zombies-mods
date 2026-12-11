"""#364: labelled captures of the Brute, Charger and Volatile on Nacht der Untoten, Enhanced Mode round 12.

Frames ``prototype_brute.png``, ``prototype_charger.png`` and ``prototype_volatile.png``, each with the Elite and its HUD line
(see ``_elite_captures``).
"""

import _elite_captures as caps

SCENARIO = caps.scenario("prototype")


def run(ctx) -> None:
    caps.run(ctx, "prototype")
