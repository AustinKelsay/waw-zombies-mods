"""Damage cancels and plain hits on sumpf; see _damage_cancel."""

import _damage_cancel

SCENARIO = _damage_cancel.scenario("sumpf")


def run(ctx) -> None:
    _damage_cancel.run(ctx, "sumpf")
