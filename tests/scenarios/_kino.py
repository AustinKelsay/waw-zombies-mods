"""Check the optional Kino playtest logs without requiring that map in stock CI."""
import argparse
from pathlib import Path
import re


def events(log, name):
    for raw in re.findall(r"(?:BZ|GAUNTLET)_EVENT\|" + name + r"\|([^\r\n]+)", log):
        yield dict(field.split("=", 1) for field in raw.split(";") if "=" in field)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def inspect(log, map_name="kinodertoten"):
    require(not re.search(r"script compile error|Exceeded limit of|file 'maps/(?:_bz_|_gauntlet_|createfx/kinodertoten)", log),
            "Engine limit, compile error or add-on runtime error")
    require(any(all(row.get(key) == "1" for key in ("perks", "classes", "elements", "pap", "companions"))
                and row.get("map") == map_name for row in events(log, "BZ_INIT")), "Missing features on " + map_name)
    require(any(row.get("match") == "1" for row in events(log, "BUILD_PARITY_ACK")), "Build mismatch or no ACK")
    require(any(events(log, "ROUND_START")), "No playable round")


def check_blackout_bounty(log):
    """Solo Stage 2 with Blackout and Untouchable, through the second round."""
    inspect(log)
    require("script runtime error" not in log.lower(), "Kino runtime error")
    stage, = events(log, "STAGE_INIT")
    require(stage["map"] == "kinodertoten" and stage["stage"] == "2", "Expected Kino Stage 2")
    first = int(stage["start_round"])
    rounds = [int(row["round"]) for row in events(log, "ROUND_START")]
    require(rounds[:2] == [first, first + 1], "Missing second round")
    roll, = events(log, "DIRECTIVE")
    require(roll["map"] == stage["map"] and roll["ids"] == "blackout", "Expected a solo Blackout roll")
    require(set(roll["pool"].split(",")) == {"marked", "blackout", "blitz", "bargain_bin", "headhunter"},
            "Incomplete Kino Directive pool")
    effects = [row for row in events(log, "DIRECTIVE_EFFECT") if row.get("id") == "blackout"]
    require(any(row["event"] == "apply" for row in effects), "Missing Blackout")
    drops = [row for row in effects if row["event"] == "full_ammo"]
    require(sum(row.get("ordinal") == "2" and row.get("cap") == "5" for row in drops) == 1 and
            all(row.get("ordinal") != "1" for row in drops), "Expected one Blackout drop in round two at cap five")
    paid, = events(log, "BOUNTY_PAID")
    complete, = events(log, "BOUNTY_COMPLETE")
    require(complete["id"] == "untouchable" and complete["players"] == "1" and complete["ammo"] == "1" and
            complete["amount"] == paid["amount"] == "1500", "Missing Bounty reward")


def check_stage_rules(log, index, roguelite, deferred):
    """No Boon input on this route. Skipping the Kino offer must preserve its cards."""
    directives = list(events(log, "DIRECTIVE"))
    require(len(directives) == 1, "Missing or duplicate Directive roll")
    directive = directives[0]
    perks = [row for row in events(log, "STATION_SPAWN") if row.get("station") == "perks"]
    require(len(perks) == int(not roguelite), "Wrong Perk Station layout")
    bounties = list(events(log, "BOUNTY"))
    boons = list(events(log, "BOON"))
    offers = [b for b in boons if b.get("event") == "offer"]
    if not roguelite:
        require(directive.get("pool") == directive.get("ids") == "none" and
                not any(events(log, "DIRECTIVE_EFFECT")), "Directive leaked into survival")
        require(not bounties and not boons, "Bounty or Boon leaked into survival")
        return None
    if index == 0:
        require(directive.get("ids") == "none" and not bounties and not offers, "Unexpected opening challenge")
    else:
        require(directive.get("ids") not in (None, "", "none"), "Missing Roguelite Directive")
        require(sum(b.get("event") == "roll" for b in bounties) == 1, "Missing or duplicate Bounty")
        require(len(offers) == 1 and offers[0].get("pending") == str(index), "Lost Boon credit")
        cards = offers[0].get("offer", "")
        require(re.fullmatch("0[DSAHET]{3}", cards) and len(set(cards)) == 4, "Invalid Boon offer")
        require(not deferred or cards == deferred, "Deferred Boon choices changed")
        deferred = cards
    if index < 2:
        earned = [b for b in boons if b.get("event") == "earned"]
        require(len(earned) == 1 and earned[0].get("pending") == str(index + 1), "Wrong Boon credit on clear")
    return deferred


def check_route(logs, roguelite=False):
    """Check each leg of the shortened Der Riese → Kino → Nacht test."""
    route = ("nazi_zombie_factory", "kinodertoten", "nazi_zombie_prototype")
    require(len(logs) == len(route), "Supply three ordered stage logs")
    run_ids, builds = set(), set()
    saved = None
    deferred = None
    last_perks = []
    for index, (log, name) in enumerate(zip(logs, route)):
        inspect(log, name)
        for ack in events(log, "BUILD_PARITY_ACK"):
            require(ack.get("match") == "1" and ack["client_build"] == ack["host_build"], "Mismatched build")
            builds.add(ack["host_build"])
        stages = list(events(log, "STAGE_INIT"))
        require(len(stages) == 1, "Expected one stage per log")
        stage = stages[0]
        run_ids.add(stage["run_id"])
        require(stage["map"] == name and int(stage["stage"]) == index + 1, "Wrong stage or map")
        require(int(stage["start_round"]) == index + 1, "Round count changed")
        require(stage.get("roguelite") == str(int(roguelite)), "Mode changed across a restart")
        require("script runtime error" not in log.lower(), "Runtime error on " + name)
        require(any(row.get("round") == str(index + 1) for row in events(log, "ROUND_START")),
                "Missing playable round on " + name)
        deferred = check_stage_rules(log, index, roguelite, deferred)
        applied = next(events(log, "POINTS_APPLIED"), None)
        require(applied and applied["map"] == name, "Missing points")
        if saved:
            require(applied["player"] == saved["player"] and applied["carried"] == saved["points"],
                    "Lost points across a transition")
        if index + 1 < len(route):
            require(stage["next_map"] == route[index + 1], "Unexpected destination")
            require("GAUNTLET_EVENT|KINO_SWITCH|" + stage["next_map"] in log, "No handoff")
            saved = next(events(log, "POINTS_SAVED"), None)
            require(saved and saved["map"] == name, "Missing saved points")
        rolls = list(events(log, "ROGUELITE_PERKS"))
        require(len(rolls) == int(roguelite), "Wrong mode or missing perk roll")
        for roll in rolls:
            for field in ("perks", "spots"):
                values = roll[field].split(",")
                require(len(set(values)) == len(values) == 3 and all(values), "Invalid perk roll")
            perks = roll["perks"].split(",")
            require(set(last_perks).isdisjoint(perks), "Repeat perk")
            last_perks = perks
    require(len(run_ids) == 1 and len(builds) == 1, "Run or build changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path, nargs="+")
    parser.add_argument("--route", choices=("gauntlet", "roguelite"), help="Check the shortened three-stage run")
    parser.add_argument("--blackout-bounty", action="store_true", help="Verify solo Stage 2 rewards on Kino")
    parser.add_argument("--shops", action="store_true", help="Require all four UI purchases across logs")
    args = parser.parse_args()
    if args.route:
        check_route([p.read_text(encoding="latin1") for p in args.logs], args.route == "roguelite")
        print(args.route, "passed the solo route check")
        return
    purchases = set()
    for path in args.logs:
        log = path.read_text(encoding="latin1")
        if args.blackout_bounty:
            check_blackout_bounty(log)
        else:
            inspect(log)
        for purchase in events(log, "STATION_PURCHASE"):
            if purchase.get("source") == "ui" and purchase.get("status") == "ok":
                purchases.add(purchase["item"])
        print(f"{path.name} passed local checks")
    if args.shops:
        require({"medic", "hire", "speed_cola", "single_pap"} <= purchases, "Missing station purchase")
    print("Two-player co-op requires separate verification.")


if __name__ == "__main__":
    main()
