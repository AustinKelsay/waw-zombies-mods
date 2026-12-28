"""#268: the Pack Leader reads and pays on Shi No Numa too, in a forced round-10 Hellhound Round (ADR-0013).

Shi No Numa's stock _zombiemode_dogs loads the same Hellhound eye glow, fire trail and spawn lightning, so
the checks are ``pack_leader_readable_factory``'s (see ``_pack_leader_readable``), from the starting hut.
"""

from dataclasses import replace

import _common as common
import _pack_leader as pl
import _pack_leader_readable as plr
from waw_harness.scenarios import wait_rendered

SCENARIO = replace(plr.scenario("sumpf", pl.SHI_NO_NUMA, "Shi No Numa", "#268, #269"),
                   render_timeout_s=0.0)


def wait_for_hut(ctx) -> None:
    # The stock intro can stay black past round start. Protect the player before
    # waiting for a visible world, and keep the AI running until the fade ends.
    with ctx.step("wait_for_hut"):
        ctx.wait_build_parity()
        ctx.send("invuln 1")
        variance = wait_rendered(ctx.display, ctx.window, ctx.evidence.ensure() / ".hut.png", 300.0, 20.0)
        common.record(ctx, "render_variance", round(variance, 1))


def run(ctx) -> None:
    wait_for_hut(ctx)
    plr.run(ctx, pl.SHI_NO_NUMA)
