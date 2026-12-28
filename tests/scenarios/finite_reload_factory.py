"""Face four approaching zombies with one Gewehr round left and a full reserve."""

from dataclasses import replace

import finite_crowd_factory as crowd

SCENARIO = replace(
    crowd.SCENARIO,
    id="finite_reload_factory",
    title="Evade four attackers through an empty Gewehr reload on Der Riese",
)


def run(ctx):
    crowd.run_fight(ctx, last_round=True)
