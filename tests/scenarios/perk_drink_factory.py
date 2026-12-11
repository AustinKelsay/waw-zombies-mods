"""#394 on nazi_zombie_factory (Enhanced): Perk Station buy and stock Juggernog Tier 2 play the perk-bottle drink (see _perk_drink.py)."""

import _perk_drink as pd

SCENARIO = pd.scenario("factory")


def run(ctx) -> None:
    pd.run(ctx, "factory")
