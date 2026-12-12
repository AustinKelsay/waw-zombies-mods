"""#429. Check the fog and the first free Max Ammo on sumpf."""

from dataclasses import replace

import _directive as dv

# Keep the fog check available by exact name until this map passes visual review.
SCENARIO = replace(dv.blackout("sumpf", rogue=False), explicit_only=True, tiers=())
run = dv.check_blackout
