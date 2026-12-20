"""Exercise both players' real Esc keys and time the final resume on a LAN pair."""
import time

from waw_harness.coop import start_map, wait_parity
from waw_harness.scenarios import Scenario, ScenarioFailure

MAP = "nazi_zombie_factory"
SCENARIO = Scenario(
    id="coop_mutual_pause", title="Both Esc menus hold combat until both close",
    map_name=MAP, tiers=("nightly",), requires_peer=True, timeout_s=300,
)


def run(pair):
    with pair.match((), variant="mutual_pause"):
        pair.setup_lobby("enhanced", MAP)
        boot = start_map(pair, MAP)
        wait_parity(pair, boot["host"])
        for role, state, count in (("host", "request", 1), ("guest", "paused", 2),
                                   ("guest", "waiting", 1), ("host", "countdown", 0)):
            since = pair.cursors()["host"]
            start = time.monotonic()
            pair.endpoints[role].press("Escape")
            pair.wait_host(since, "BZ_EVENT", "COOP_PAUSE", timeout=1, state=state, paused=count, humans=2)
            if count:
                pair.frames(state)
        pair.wait_host(since, "BZ_EVENT", "COOP_PAUSE", timeout=3, state="resumed", paused=0, humans=2)
        elapsed = time.monotonic() - start
        if not 1.4 <= elapsed <= 2.5:
            raise ScenarioFailure(f"Resume took {elapsed:.2f}s after the final Esc")
        pair.frames("resumed")
