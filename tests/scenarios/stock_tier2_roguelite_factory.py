"""Real stock Juggernog purchase and Tier 2 upgrade (#305)."""
import _stock_tier2 as stock

SCENARIO = stock.scenario("factory", "roguelite")


def run(ctx):
    stock.run(ctx, "factory")
