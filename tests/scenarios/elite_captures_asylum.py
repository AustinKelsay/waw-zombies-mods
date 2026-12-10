"""#364: labelled captures of the Brute, Charger and Volatile on Verruckt, Enhanced Mode round 12.

Frames ``asylum_brute.png``, ``asylum_charger.png`` and ``asylum_volatile.png``, each with the Elite and its HUD line
(see ``_elite_captures``).
"""

import _elite_captures as caps

SCENARIO = caps.scenario("asylum")


def run(ctx) -> None:
    caps.run(ctx, "asylum")
