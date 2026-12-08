"""#269: the Pack Leader reads and pays, in a forced round-10 Hellhound Round on Der Riese (ADR-0013).

See ``_pack_leader_readable`` for the steps and checks.
"""

import _pack_leader as pl
import _pack_leader_readable as plr

SCENARIO = plr.scenario("factory", pl.DER_RIESE, "Der Riese", "#269")


def run(ctx) -> None:
    plr.run(ctx, pl.DER_RIESE)
