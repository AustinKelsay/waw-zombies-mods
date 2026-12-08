"""#268: the Pack Leader reads and pays on Shi No Numa too, in a forced round-10 Hellhound Round (ADR-0013).

Shi No Numa's stock _zombiemode_dogs loads the same Hellhound eye glow, fire trail and spawn lightning, so
the checks are ``pack_leader_readable_factory``'s (see ``_pack_leader_readable``), from the starting hut.
"""

import _pack_leader as pl
import _pack_leader_readable as plr

SCENARIO = plr.scenario("sumpf", pl.SHI_NO_NUMA, "Shi No Numa", "#268, #269")


def run(ctx) -> None:
    plr.run(ctx, pl.SHI_NO_NUMA)
