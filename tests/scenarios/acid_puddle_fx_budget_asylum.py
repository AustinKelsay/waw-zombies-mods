"""#282: Acid Sprayer puddles at the cap for a full round, with no FX_ELEM_LIMIT, on asylum."""

from _acid_puddle_fx import run_for, scenario

SCENARIO = scenario("asylum")
run = run_for("asylum")
