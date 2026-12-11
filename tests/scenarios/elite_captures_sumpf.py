"""#364: labelled captures of the Brute, Charger and Volatile on Shi No Numa, Enhanced Mode round 12.

Frames ``sumpf_brute.png``, ``sumpf_charger.png`` and ``sumpf_volatile.png``, each with the Elite and its HUD line
(see ``_elite_captures``).
Its boot skips the non-blank wait and waits up to 5 minutes for a lit view (the black intro fade).
"""

import _elite_captures as caps

SCENARIO = caps.scenario("sumpf")


def run(ctx) -> None:
    caps.run(ctx, "sumpf")
