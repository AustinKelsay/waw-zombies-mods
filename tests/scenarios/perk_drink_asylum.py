"""#394 on nazi_zombie_asylum (Enhanced): Perk Station buy and stock Juggernog Tier 2 play the perk-bottle drink (see _perk_drink.py)."""

import _perk_drink as pd

SCENARIO = pd.scenario("asylum")


def run(ctx) -> None:
    pd.run(ctx, "asylum")
