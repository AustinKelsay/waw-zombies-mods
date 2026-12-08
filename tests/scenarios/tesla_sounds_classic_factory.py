"""Classic nazi_zombie_factory: the native Wunderwaffe still plays without a sound error (see _tesla_sounds.py, #281)."""

import _tesla_sounds as tesla

SCENARIO = tesla.scenario("classic", "factory")
run = tesla.runner("classic", "factory")
