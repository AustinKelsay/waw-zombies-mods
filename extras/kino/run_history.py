"""Local scorecards. Only game counters and map identifiers leave the parser."""
from datetime import datetime
from pathlib import Path
import json
import os
import re
import tempfile
import threading

if __package__:
    from .play import MAP_NAMES
else:
    from play import MAP_NAMES

_LOCK = threading.Lock()
_EVENT = re.compile(rb"      dvar set (?:bz_event BZ_EVENT|gauntlet_event GAUNTLET_EVENT)\|([A-Z_]+)\|(.*)")
_ROGUE = b"      dvar set gauntlet_roguelite "


def number(value):
    return int(value) if value and re.fullmatch("[0-9]{1,6}", value) else 0


def events(path):
    with path.open("rb") as stream:
        for line in stream:
            if line.startswith(_ROGUE):
                yield "mode", {"roguelite": "1" if line[len(_ROGUE):].strip() == b"1" else "0"}
            elif match := _EVENT.match(line):
                pairs = match[2].strip().decode("ascii", "ignore").split(";")
                yield match[1].decode(), dict(pair.split("=", 1) for pair in pairs if "=" in pair)


def parse(paths, *, continuations=None):
    """One launcher session may restart WaW between stock maps and Kino."""
    result = []
    card = None
    run = None
    stage = players = 0
    rogue = "0"
    current = None
    staged = False
    for path in paths:
        if path.is_symlink() or not path.is_file():
            continue
        try:
            date = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
            for event, f in events(path):
                if event == "mode":
                    rogue = f["roguelite"]
                elif event == "BZ_INIT":
                    current = f.get("map")
                    players = 0
                    staged = False
                elif event == "SESSION_MODE":
                    players = number(f.get("players"))
                elif event == "STAGE_INIT":
                    current = f.get("map")
                    next_stage = number(f.get("stage"))
                    if not run or run != f.get("run_id") or next_stage != stage + 1 or (card and card["wipe"]):
                        card = None
                    stage, run = next_stage, f.get("run_id")
                    staged = True
                    rogue = f.get("roguelite", rogue)
                elif current in MAP_NAMES and event == "ROUND_START":
                    rnd = number(f.get("round"))
                    if not rnd:
                        continue
                    epoch = f.get("epoch", "")
                    if not re.fullmatch(r"[0-9]{1,12}-[0-9]{1,12}", epoch):
                        continue
                    if not staged and (not card or card["id"] != epoch):
                        card = run = None
                    if card is None:
                        mode = ("Roguelite" if rogue == "1" else "Gauntlet") if staged else "Enhanced"
                        card = dict(id=epoch, date=date, mode=mode, players=0, round=0, clears=0,
                                    downs=0, bounties=0, elites=0, wipe=False, maps={})
                        result.append(card)
                    elif continuations is not None and epoch != card["id"]:
                        continuations.add(epoch)
                    card["players"] = max(card["players"], players, number(f.get("players")))
                    card["round"] = max(card["round"], rnd)
                    card["maps"][current] = max(card["maps"].get(current, 0), rnd)
                elif card and current in card["maps"] and not card["wipe"]:
                    if event == "STAGE_CLEAR":
                        card["clears"] += 1
                    elif event == "RUN_WIPE":
                        card["wipe"] = True
                        card["round"] = max(card["round"], number(f.get("final_round")))
                        card["maps"][current] = card["round"]
                    elif event == "PLAYER_DOWNED":
                        card["downs"] += 1
                    elif event == "BOUNTY_COMPLETE":
                        card["bounties"] += 1
                    elif event == "VARIANT" and f.get("id", "").startswith("elite_") and f.get("event") == "death":
                        card["elites"] += 1
        except OSError:
            continue  # WaW may rotate a log during a refresh.
    return result


def valid_card(row):
    return (isinstance(row, dict) and isinstance(row.get("id"), str)
            and isinstance(row.get("date"), str) and isinstance(row.get("maps"), dict)
            and all(name in MAP_NAMES and type(rnd) is int for name, rnd in row["maps"].items())
            and row.get("mode") in ("Enhanced", "Gauntlet", "Roguelite")
            and isinstance(row.get("wipe"), bool)
            and all(type(row.get(key)) is int for key in ("players", "round", "clears", "downs", "bounties", "elites")))


def read(root, steam_logs):
    """Keep completed summaries even after Steam replaces console.log."""
    with _LOCK:
        cache = root / "run-history.json"
        try:
            saved = json.loads(cache.read_text(encoding="utf-8")) if not cache.is_symlink() else []
            cards = {row["id"]: row for row in saved if valid_card(row)}
        except (OSError, ValueError, TypeError):
            saved, cards = [], {}
        groups = [[log] for log in steam_logs]
        sessions = root / "sessions"
        if sessions.is_dir() and not sessions.is_symlink():
            for folder in sessions.iterdir():
                if not folder.is_dir() or folder.is_symlink():
                    continue
                route = []
                for log in sorted(folder.glob("*.log")):
                    # play.run archives an unrelated old console.log before each package starts.
                    if log.name.endswith("-previous.log"):
                        groups.append([log])
                    else:
                        route.append(log)
                groups.append(route)
        continuations = set()
        for group in groups:
            for card in parse(group, continuations=continuations):
                old = cards.get(card["id"])
                # A second copy can end earlier in the same round, even before a wipe.
                if old is None or all(card[key] >= old[key] for key in
                                      ("round", "clears", "wipe", "downs", "elites", "bounties", "players")):
                    cards[card["id"]] = card
        # A refresh while Kino was running could have cached its live log alone.
        # Once archived, its counters belong to the first map's scorecard.
        for epoch in continuations:
            cards.pop(epoch, None)
        rows = sorted(cards.values(), key=lambda row: row["date"], reverse=True)
        if rows != saved:
            try:
                with tempfile.TemporaryDirectory(dir=root) as tmp:
                    staged = Path(tmp) / cache.name
                    staged.write_text(json.dumps(rows), encoding="utf-8")
                    os.replace(staged, cache)
            except OSError:
                pass  # History remains viewable from read-only installs.
        return rows
