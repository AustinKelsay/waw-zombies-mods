"""Launch the five-map build. Never load UGX's global overrides on a stock map."""
import argparse
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
import getpass
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import threading
from tempfile import TemporaryDirectory, mkdtemp
from zipfile import BadZipFile

if __package__:
    from . import build, coop
else:
    import build
    import coop

KINO, MAPS = coop.KINO, coop.MAPS
MAP_NAMES = {KINO: "Kino der Toten", "nazi_zombie_factory": "Der Riese",
             "nazi_zombie_prototype": "Nacht der Untoten", "nazi_zombie_asylum": "Verruckt",
             "nazi_zombie_sumpf": "Shi No Numa"}
EXCLUSIONS = ("excl_prototype", "excl_asylum", "excl_sumpf", "excl_factory", "excl_kino")
FIELDS = ("active run_id cycle stage current_map announced_map start_round target_round total_rounds "
          "pending_transition player_points player_perks bz_perm bz_perks bz_weapons bz_gear "
          "bz_companions disconnected_players spectators world_state roguelite_last directive_last "
          "boons bounty_last roguelite").split() + list(EXCLUSIONS)
MOD = "waw_gauntlet"
HOME = r"C:\users\steamuser\AppData\Local\Activision\CoDWaW"


def resolution(value):
    if not re.fullmatch(r"[1-9][0-9]{2,3}[xX][1-9][0-9]{2,3}", value):
        raise argparse.ArgumentTypeError("Expected a resolution such as 2560x1440")
    return value.lower()


def detect_resolution():
    """Read physical pixels before game_window replaces the desktop display."""
    for cmd in (["hyprctl", "monitors", "-j"], ["wlr-randr", "--json"], ["xrandr", "--query"]):
        try:
            output = subprocess.check_output(cmd, stderr=subprocess.DEVNULL, text=True, timeout=2)
            if cmd[0] == "xrandr":
                screens = re.findall(r" connected (primary )?([0-9]+x[0-9]+)[+-]", output)
                if screens:
                    return resolution(max(screens, key=lambda pair: bool(pair[0]))[1])
                continue
            monitors = json.loads(output)
            if cmd[0] == "hyprctl":
                mode = next(m for m in monitors if m.get("focused"))
            else:
                mode = next(m for screen in monitors for m in screen["modes"] if m.get("current"))
            return resolution(f'{mode["width"]}x{mode["height"]}')
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError,
                KeyError, StopIteration, argparse.ArgumentTypeError):
            continue
    return "1280x720"


@dataclass(frozen=True)
class Start:
    map: str = ""
    mode: str = "menu"
    config: str = ""
    lobby: bool = False
    status: str = ""
    excluded: tuple[str, ...] = ()


def follow(log, kino):
    """Only consume an explicit, complete handoff. Never execute commands from the log."""
    fields = None
    gates = {}
    part = None
    for line in log.splitlines():
        if fields is not None and line and not line.startswith(("      ", "DB ", "-----")):
            raise ValueError("Interrupted Kino snapshot")
        if not line.startswith("      dvar set "):
            continue
        key, _, value = line[15:].partition(" ")
        if key in ("gauntlet_enabled", "gauntlet_roguelite", "bz_enabled"):
            gates[key] = value == "1"
        if key.removeprefix("gauntlet_") in EXCLUSIONS:
            gates[key] = value == "1"
        if key == "bz_kino_request" and value not in ("", "idle"):
            kind, sep, target = value.partition(":")
            if kind not in ("solo", "coop") or (sep and target not in MAPS[1:]):
                raise ValueError("Invalid menu destination")
            target = target or KINO
            if (target == KINO) == kino:
                continue
            mode = "roguelite" if gates.get("gauntlet_roguelite") else (
                "gauntlet" if gates.get("gauntlet_enabled") else "enhanced")
            if kino and gates.get("bz_enabled") is False:
                mode = "classic"
            excluded = tuple(k for k in EXCLUSIONS if gates.get("gauntlet_" + k))
            return Start(target, mode, lobby=kind == "coop", excluded=excluded)
        if key != "gauntlet_event" or not value.startswith("GAUNTLET_EVENT|KINO_"):
            continue
        _, event, data = value.split("|", 2)
        if event == "KINO_SAVE" and data == "begin":
            fields = {}
            part = None
        elif event in ("KINO_PART", "KINO_FIELD") and fields is not None:
            field, sep, raw = data.partition("=")
            if part:
                if event != "KINO_FIELD" or part[0] != field or not raw:
                    raise ValueError("Interrupted Kino ledger")
                raw = part[1] + raw
                part = None
            # Quotes, backslashes, comments and control characters can escape
            # a WaW config line. Semicolons delimit players inside the quotes.
            if (not sep or field not in FIELDS or field in fields or "//" in raw or "/*" in raw
                    or len(raw) > (1000 if field == "world_state" else 960)
                    or not re.fullmatch(r"[a-zA-Z0-9_.,:;=| /+@~^!#&'()\[\]-]*", raw)):
                raise ValueError("Invalid run field: " + field)
            if event == "KINO_PART":
                if len(raw) != 900:
                    raise ValueError("Truncated Kino ledger")
                part = field, raw
                continue
            if field in EXCLUSIONS:
                if raw not in ("", "0", "1"):
                    raise ValueError("Invalid exclusion")
                raw = raw or "0"
            fields[field] = raw
        elif event == "KINO_SWITCH":
            if (part or not fields or set(fields) != set(FIELDS) or data not in MAPS or (data == KINO) == kino
                    or fields["current_map"] != data or fields["active"] != "1"
                    or fields["pending_transition"] != "1" or fields["roguelite"] not in ("0", "1")
                    or not re.fullmatch(r"run_[0-9]+", fields["run_id"])
                    or not all(fields[n].isdigit() and int(fields[n]) >= 1
                               for n in ("stage", "cycle", "start_round", "target_round", "total_rounds"))):
                raise ValueError("Incomplete or inconsistent Kino handoff")
            cfg = "".join(f'set gauntlet_{field} "{fields[field]}"\n' for field in FIELDS)
            display = MAP_NAMES[data]
            status = (f"NEXT STAGE: C{fields['cycle']} S{fields['stage']} - {display} "
                      f"(Starting R{fields['start_round']})")
            cfg += f'set gauntlet_next_display "{display}"\nset gauntlet_lobby_status "{status}"\n'
            return Start(data, "roguelite" if fields["roguelite"] == "1" else "gauntlet", cfg)
    return None


def mode_settings(start):
    settings = dict(bz_kino_installed=1, bz_kino_managed=1, bz_kino_request="idle",
                    gauntlet_fresh_run=0, gauntlet_enabled=int(start.mode in ("gauntlet", "roguelite")),
                    gauntlet_roguelite=int(start.mode == "roguelite"))
    for gate in ("bz", "bz_perks", "bz_classes", "bz_elements", "bz_pap", "bz_companions"):
        settings[gate + "_enabled"] = int(start.mode not in ("menu", "classic"))
    return settings


def arguments(start, config_name, coordinator=None):
    mod = MOD + ("/kino" if start.map == KINO else "")
    settings = dict(fs_game="mods/" + mod, logfile=2, developer=0, com_introPlayed=1, com_startupIntroPlayed=1)
    settings["bz_kino_mounted"] = int(start.map == KINO)
    host_lobby = start.lobby and not coordinator
    if coordinator or host_lobby:
        # WaW folds excess +commands into the last dvar. Keep socket and
        # frontend setup here, and put the host's remaining dvars in resume.cfg.
        settings.update(bz_kino_installed=1, bz_kino_launch="idle", bz_kino_boot="guest")
        if host_lobby:
            settings.update(bz_kino_boot="host")
        elif isinstance(coordinator, coop.Host):
            settings.update(bz_kino_boot="host", net_port=coordinator.state.game_port)
    else:
        settings.update(mode_settings(start))
    args = [arg for key, value in settings.items() for arg in ("+set", key, str(value))]
    if coordinator or start.config or start.excluded or host_lobby:
        args.extend(["+exec", config_name])
    if not coordinator and start.map and not start.lobby:
        if start.mode != "classic":
            args.extend(["+set", "ui_autoContinue", "1"])
        args.extend(["+map", start.map])
    return args


def has_named_profile(appdata):
    active = appdata / "players/profiles/active.txt"
    if not active.is_file():
        return False
    name = active.read_bytes().strip()
    return bool(name) and name != b"$$$"


@contextmanager
def preserve_offline_profile(appdata, private_prefix):
    # WaW writes the temporary $$$ profile when the offline player dismisses
    # Create Online Profile. It cannot be loaded on a fresh map boot.
    active = appdata / "players/profiles/active.txt"
    saved = active.read_bytes() if private_prefix and has_named_profile(appdata) else b""
    try:
        yield
    finally:
        if saved and active.is_file() and active.read_bytes().strip() == b"$$$":
            active.write_bytes(saved)


def run_config(start):
    return "".join(f"set gauntlet_{key} 1\n" for key in EXCLUSIONS if key in start.excluded) + start.config


def lan_config(start, coordinated=True):
    settings = mode_settings(start)
    settings.update(bz_kino_coop_coord=int(coordinated), gauntlet_start_map=start.map)
    settings.update(ui_mapname=start.map, ui_gametype="zom", ui_netGametypeName="zom",
                    g_gametype="zom", zombiemode=1, arcademode=0,
                    waw_game_mode=("classic", "enhanced", "gauntlet", "roguelite").index(start.mode))
    if start.mode in ("classic", "enhanced"):
        settings["bz_lobby_map"] = start.map
    if start.config:
        settings["gauntlet_next_map"] = start.map
    return "".join(f"set {key} {value}\n" for key, value in settings.items()) + run_config(start)


def _proton_command(steam):
    # Steam's container supplies the 32-bit PulseAudio libraries for winepulse.drv.
    common = steam / "steamapps/common"
    proton = [str(common / "Proton - Experimental/proton"), "waitforexitandrun"]
    for name in ("SteamLinuxRuntime_4", "SteamLinuxRuntime_sniper"):
        run = common / name / "run"
        if run.is_file() and os.access(run, os.X_OK):
            return [str(run), "--", *proton]
    return proton


def _proton_bin(command):
    for item in command:
        if Path(item).name == "proton":
            return item
    return command[0]


def stop_game(process, command, private_prefix, *, env=None):
    """Request WM_CLOSE first. Limit escalation to this child or the locked private prefix."""
    if process.poll() is not None:
        return
    if private_prefix is None:
        task = [str(Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"), "/PID", str(process.pid)]
    else:
        task = [_proton_bin(command), "runinprefix", "taskkill", "/IM", "CoDWaW.exe"]
    try:
        subprocess.run(task, timeout=5, check=False, env=env)
        process.wait(timeout=8)
    except (subprocess.TimeoutExpired, OSError):
        if private_prefix is None:
            process.kill()
    if private_prefix:
        stop_prefix(command, private_prefix)
    process.wait(timeout=10)


def stop_prefix(command, private_prefix):
    server = Path(_proton_bin(command)).parent / "files/bin/wineserver"
    env = dict(os.environ, WINEPREFIX=str(private_prefix / "pfx"))
    for flag in ("-k", "-w"):
        subprocess.run([server, flag], env=env, timeout=12, check=False)


def _announce(show, start, *, arm=True):
    if not show:
        return
    if getattr(show, "_supports_arm", False):
        show(start, arm=arm)
    else:
        show(start)


def host_address(bind):
    addresses = coop.detect_host_endpoints()
    if bind is not None:
        return bind, addresses.get(bind, coop.network(bind))
    if not addresses:
        raise ValueError("No Tailscale or LAN IPv4. Sign into Tailscale or connect to home Wi-Fi, "
                         "then retry or specify --bind with your private IPv4.")
    address, label = next(iter(addresses.items()))
    if label == "private LAN":
        print("Tailscale not detected. Using LAN for friends at home. For remote play, "
              "sign into Tailscale on both PCs and restart Host.")
    return address, label


def copy_invite(text):
    if os.name == "nt":
        commands = [[str(Path(os.environ["SystemRoot"]) / "System32/clip.exe")]]
    else:
        commands = [["wl-copy"], ["xclip", "-selection", "clipboard"]]
    for cmd in commands:
        try:
            subprocess.run(cmd, input=text.encode("ascii"), timeout=2, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except (OSError, subprocess.SubprocessError):
            continue
    return False


def share_invite(host):
    token = host.issue_invite()
    copied = copy_invite(token)
    if sys.stdout.isatty():
        print("Invite (private, one friend, five minutes):", token, flush=True)
    elif not copied:
        raise RuntimeError("Cannot show the invite in redirected output. Run Host in a terminal.")
    if copied and not sys.stdout.isatty() and os.name != "nt":
        try:
            subprocess.run(["notify-send", "WaW Zombies", "Private co-op invite copied to clipboard"],
                           timeout=2, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass
    if copied:
        print("Invite copied. Paste it privately to your friend.", flush=True)
    return copied


def host_controls(host):
    # Poll the console from the launch loop. Never read from a pipe or block on input.
    if not sys.stdin.isatty():
        return
    if os.name == "nt":
        import msvcrt
        if not msvcrt.kbhit():
            return
        key = msvcrt.getwch()
    else:
        import select
        if not select.select([sys.stdin], [], [], 0)[0]:
            return
        key = sys.stdin.readline().strip()
    if key.lower() == "i":
        share_invite(host)
    elif key.lower() == "x":
        host.invalidate()
        print("Unused invite canceled.", flush=True)
    elif key.lower() == "r":
        host.revoke_all()
        print("All coordinator access revoked. Restart Host to change the lobby password.", flush=True)


def join():
    text = getpass.getpass("Paste invite and press Enter: ") if sys.stdin.isatty() else sys.stdin.readline(128)
    text = text.strip()
    address, number = coop.parse_invite(text).address
    print(f"Joining {address}:{number} via {coop.network(address)}...", flush=True)
    return coop.Guest(text)


SENSITIVE = re.compile(rb'(?i)\b(?:g_password|password|token)\b|WAW1-')
ASSIGNMENT = re.compile(
    rb'(?i)\b(?:g_password|password|token)\b"?(?:\s*(?:is\s*:|[:=])\s*|\s+)(?:"([^"]+)"|([^\s";]+))')


# Keep the local scorecard reader with the session logs. The v0.29 Windows
# updater accepts only the launcher files in the original kit.
_HISTORY_LOCK = threading.Lock()
_HISTORY_EVENT = re.compile(rb"      dvar set (?:bz_event BZ_EVENT|gauntlet_event GAUNTLET_EVENT)\|([A-Z_]+)\|(.*)")
_HISTORY_ROGUE = b"      dvar set gauntlet_roguelite "


def _history_number(value):
    return int(value) if value and re.fullmatch("[0-9]{1,6}", value) else 0


def _history_events(path):
    with path.open("rb") as stream:
        for line in stream:
            if line.startswith(_HISTORY_ROGUE):
                yield "mode", {"roguelite": "1" if line[len(_HISTORY_ROGUE):].strip() == b"1" else "0"}
            elif match := _HISTORY_EVENT.match(line):
                pairs = match[2].strip().decode("ascii", "ignore").split(";")
                yield match[1].decode(), dict(pair.split("=", 1) for pair in pairs if "=" in pair)


def _parse_history(paths, *, continuations=None):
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
            for event, f in _history_events(path):
                if event == "mode":
                    rogue = f["roguelite"]
                elif event == "BZ_INIT":
                    current = f.get("map")
                    players = 0
                    staged = False
                elif event == "SESSION_MODE":
                    players = _history_number(f.get("players"))
                elif event == "STAGE_INIT":
                    current = f.get("map")
                    next_stage = _history_number(f.get("stage"))
                    if not run or run != f.get("run_id") or next_stage != stage + 1 or (card and card["wipe"]):
                        card = None
                    stage, run = next_stage, f.get("run_id")
                    staged = True
                    rogue = f.get("roguelite", rogue)
                elif current in MAP_NAMES and event == "ROUND_START":
                    rnd = _history_number(f.get("round"))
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
                    card["players"] = max(card["players"], players, _history_number(f.get("players")))
                    card["round"] = max(card["round"], rnd)
                    card["maps"][current] = max(card["maps"].get(current, 0), rnd)
                elif card and current in card["maps"] and not card["wipe"]:
                    if event == "STAGE_CLEAR":
                        card["clears"] += 1
                    elif event == "RUN_WIPE":
                        card["wipe"] = True
                        card["round"] = max(card["round"], _history_number(f.get("final_round")))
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


def _valid_card(row):
    return (isinstance(row, dict) and isinstance(row.get("id"), str)
            and isinstance(row.get("date"), str) and isinstance(row.get("maps"), dict)
            and all(name in MAP_NAMES and type(rnd) is int for name, rnd in row["maps"].items())
            and row.get("mode") in ("Enhanced", "Gauntlet", "Roguelite")
            and isinstance(row.get("wipe"), bool)
            and all(type(row.get(key)) is int for key in ("players", "round", "clears", "downs", "bounties", "elites")))


def read_history(root, steam_logs):
    """Keep completed summaries even after Steam replaces console.log."""
    with _HISTORY_LOCK:
        cache = root / "run-history.json"
        try:
            saved = json.loads(cache.read_text(encoding="utf-8")) if not cache.is_symlink() else []
            cards = {row["id"]: row for row in saved if _valid_card(row)}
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
            for card in _parse_history(group, continuations=continuations):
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
                with TemporaryDirectory(dir=root) as tmp:
                    staged = Path(tmp) / cache.name
                    staged.write_text(json.dumps(rows), encoding="utf-8")
                    os.replace(staged, cache)
            except OSError:
                pass  # History remains viewable from read-only installs.
        return rows


def archive(logfile, destination, coordinator):
    # WaW can echo dvars again on profile changes. Never move a raw log into sessions.
    secrets = {coordinator.password.encode("ascii")} if coordinator else set()
    if isinstance(coordinator, coop.Guest):
        secrets.update((coordinator.key, coordinator.key.hex().encode()))
    with logfile.open("rb") as source:
        # A previous session's unlabeled echoes can precede the first assignment.
        for line in source:
            for match in ASSIGNMENT.finditer(line):
                # WaW may append a color reset inside the dvar's quotes.
                value = (match[1] or match[2]).removesuffix(b"^7")
                if value:
                    secrets.add(value)
        source.seek(0)
        with destination.open("xb") as output:
            for line in source:
                if not SENSITIVE.search(line) and not any(secret in line for secret in secrets):
                    output.write(line)
    logfile.unlink()


def launch(command, game, logfile, private_prefix, show=None, coordinator=None, resume_cfg=None, control=None):
    guest = isinstance(coordinator, coop.Guest)
    epoch = coordinator.state.epoch if guest else None
    loading = bool(show)
    # The engine announces CLIENT SPAWN before shaders and the level finish
    # initializing. Enhanced maps signal player readiness from the scripts.
    if "bz_kino_boot" in command:
        role = command[command.index("bz_kino_boot") + 1]
        reveal_marker = b"Scanning for servers on the local network" if role == "guest" else b"dvar set party_iamhost 1"
    elif "+map" not in command:
        reveal_marker = b"dvar set ui_playerProfileAlreadyChosen 1"
    elif "bz_enabled" in command and command[command.index("bz_enabled") + 1] == "1":
        reveal_marker = b"BZ_EVENT|PLAYER_SPAWN|"
    else:
        reveal_marker = b"*** CLIENT SPAWN 0"
    pending_resume = resume_cfg
    offset = 0
    display_env = {"env": show.game_env} if hasattr(show, "game_env") else {}
    with subprocess.Popen(command, cwd=game, **display_env) as process:
        try:
            while True:
                if control and control.stop.is_set():
                    stop_game(process, command, private_prefix, **display_env)
                    return 0
                try:
                    timeout = 0.1 if private_prefix or pending_resume else 1
                    return process.wait(timeout=coordinator.delay if guest else timeout)
                except subprocess.TimeoutExpired:
                    pass
                if guest:
                    try:
                        state = coordinator.poll()
                    except (OSError, ValueError, coop.HTTPException):
                        continue
                    if state and state.epoch > epoch:
                        if control:
                            control.progress("Switching maps…")
                        print(f"Following host to {MAP_NAMES[state.map]}. Waiting for the lobby...", flush=True)
                        _announce(show, Start(state.map, state.mode, lobby=True, status="waiting"), arm=False)
                        stop_game(process, command, private_prefix, **display_env)
                        return 0
                    if not loading and not pending_resume:
                        continue
                if isinstance(coordinator, coop.Host) and not control:
                    host_controls(coordinator)
                if not logfile.is_file():
                    continue
                if isinstance(coordinator, coop.Host):
                    coordinator.observe_file(logfile)
                if private_prefix is None and pending_resume is None:
                    continue
                with logfile.open("rb") as stream:
                    # Spawn can precede a burst of more than 64 KiB in one frame.
                    # Keep a small overlap for markers split across writes.
                    stream.seek(max(0, offset - 64) if (loading or pending_resume) else max(0, logfile.stat().st_size - 32768))
                    tail = stream.read()
                    offset = stream.tell()
                if pending_resume and ((coordinator and reveal_marker in tail)
                                       or b"*** CLIENT SPAWN 0" in tail or b"GAUNTLET_EVENT|STAGE_INIT|" in tail):
                    # Profile reloads on main-menu return re-execute command-line +exec files.
                    # Once initialized, neither credentials nor a Run should be replayed.
                    try:
                        pending_resume.write_text("", encoding="ascii")
                    except OSError:
                        offset = 0  # Retry if WaW still has the config open.
                    else:
                        pending_resume = None
                if loading and (reveal_marker in tail or b"script compile error" in tail):
                    _announce(show, None, arm=False)
                    loading = False
                if private_prefix is None or guest:
                    continue
                if b"quitting..." not in tail or b"Unloaded fastfile code_post_gfx" not in tail:
                    continue
                if show:
                    destination = follow(logfile.read_text(encoding="latin1"), logfile.parent.name == "kino")
                    if destination:
                        if isinstance(coordinator, coop.Host):
                            destination = coordinated_start(destination, coordinator)
                        _announce(show, destination, arm=False)
                try:
                    # Give a clean Proton exit time to finish. wait() wakes on exit.
                    return process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    stop_prefix(command, private_prefix)
                    process.wait(timeout=10)
                    return 0
        finally:
            if not guest and process.poll() is None:
                stop_game(process, command, private_prefix, **display_env)


def coordinated_start(start, coordinator, control=None):
    if isinstance(coordinator, coop.Guest):
        state = coordinator.wait_ready(stop=control.stop) if control else coordinator.wait_ready()
        print(f"{state.mode} on {MAP_NAMES[state.map]}. Join {coordinator.address[0]}:{state.game_port} "
              "in Find Game > LAN.", flush=True)
        return Start(state.map, state.mode, lobby=True, status="guest")
    # Only automatic KINO_SWITCH handoffs carry a Run snapshot. Menu requests
    # explicitly choose Solo or a lobby, even when the old process was a host.
    if isinstance(coordinator, coop.Host) and start.config:
        return replace(start, lobby=True)
    return start


RESUME_PREFIX = "kino-resume-"


def plain_directory(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    # Exclude both symlinks and Windows junctions (including on Python 3.11).
    return stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def clean_resumes(base):
    """Called with the launcher session lock held, before starting either package."""
    for mod in (base, base / "kino"):
        if not plain_directory(mod):
            return
        for tmp in mod.iterdir():
            legacy = re.fullmatch(r"tmp[a-z0-9_]{8}", tmp.name)
            if not legacy and not re.fullmatch(RESUME_PREFIX + r"[a-z0-9_]{8}", tmp.name):
                continue
            if not plain_directory(tmp):
                continue
            cfg = tmp / "resume.cfg"
            files = list(tmp.iterdir())
            if not files and not legacy:
                tmp.rmdir()
                continue
            if files != [cfg] or cfg.is_symlink() or not cfg.is_file():
                continue
            if legacy:
                # Older launchers used Python's generic temporary directory names.
                with cfg.open("rb") as stream:
                    if not stream.readline(64).startswith((b"set bz_kino_installed 1", b"set logfile 0",
                                                          b"set gauntlet_active ", b"set gauntlet_excl_")):
                        continue
            cfg.unlink()
            tmp.rmdir()


def run(start, appdata, command, game, logs, private_prefix=None, show=None, coordinator=None, kit=None, control=None):
    logs.mkdir(exist_ok=True, parents=True)
    session = Path(mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=logs))
    print("Session logs:", session, flush=True)
    base = appdata / "mods" / MOD
    if isinstance(coordinator, coop.Guest):
        _announce(show, Start(lobby=True, status="waiting"), arm=False)
    # Verify both packages before offering a map, including Solo launches.
    build.verify_lan(base, game, kit)
    index = 0
    guest = isinstance(coordinator, coop.Guest)
    while start:
        if control and control.stop.is_set():
            return 0
        if control and index:
            control.progress("Switching maps…")
        start = coordinated_start(start, coordinator, control)
        if control:
            if control.stop.is_set():
                return 0
            control.progress("Playing · " + MAP_NAMES.get(start.map, "Main menu"))
        epoch = coordinator.state.epoch if guest else None
        if show:
            _announce(show, start, arm=True)
        kino = start.map == KINO
        mod = base / "kino" if kino else base
        logfile = mod / "console.log"
        if not (mod / "mod.ff").is_file() or not (mod / "waw_gauntlet.iwd").is_file():
            raise FileNotFoundError(f"Incomplete installation in {mod}")
        if logfile.is_symlink():
            raise ValueError("Unexpected console log link")
        if logfile.exists():
            archive(logfile, session / f"{index:03}-previous.log", coordinator)
        print("Starting", start.map or "main menu", start.mode, flush=True)
        with TemporaryDirectory(dir=mod, prefix=RESUME_PREFIX) as tmp:
            cfg = Path(tmp) / "resume.cfg"
            config = lan_config(start) if isinstance(coordinator, coop.Host) else run_config(start)
            if start.lobby and not coordinator:
                config = lan_config(start, coordinated=False)
            if coordinator:
                config += f'set bz_kino_hide_password 1\nset logfile 0\nset g_password "{coordinator.password}"\n'
                if guest:
                    config += f'set password "{coordinator.password}"\n'
                config += "set logfile 2\n"
            if config:
                cfg.write_text(config, encoding="ascii")
            args = arguments(start, cfg.relative_to(mod).as_posix(), coordinator)
            # A crash can leave this behind between sessions or during a map switch.
            # Only clear it under the dedicated Proton prefix lock.
            if private_prefix is not None:
                (appdata / "__CoDWaW").unlink(missing_ok=True)
                # WineD3D can omit skinned surfaces on any map with attached zombie models.
                args[:0] = ["+set", "r_skinCache", "0"]
            if (private_prefix or start.lobby) and has_named_profile(appdata):
                args[:0] = ["+set", "bz_kino_offline", "1"]
            with preserve_offline_profile(appdata, private_prefix):
                options = {"control": control} if control else {}
                if coordinator:
                    options["coordinator"] = coordinator
                if config and (coordinator or not start.lobby):
                    options["resume_cfg"] = cfg
                index += 1
                saved = session / f"{index:03}-{start.map or 'menu'}.log"
                try:
                    code = launch([*command, *args], game, logfile, private_prefix, show, **options)
                finally:
                    # WaW may exit between log polls. Stop advertising the old
                    # lobby before archiving a potentially large console log.
                    if isinstance(coordinator, coop.Host):
                        coordinator.game_stopped()
                    if logfile.is_file() and not logfile.is_symlink():
                        archive(logfile, saved, coordinator)
        if control and control.stop.is_set():
            return 0
        if guest and coordinator.state.epoch > epoch:
            continue
        if not saved.is_file():
            return code or 1
        if code or guest:
            return code
        start = follow(saved.read_text(encoding="latin1"), kino)
        if start and coordinator:
            start = coordinated_start(start, coordinator)
            if start.lobby:
                coordinator.advance(start)
            else:
                coordinator.close()
                coordinator = None
                if control:
                    control.connected(None)
                print("Private co-op ended. Starting Solo.", flush=True)
    return 0


@contextmanager
def windows_session(appdata):
    import msvcrt
    appdata.mkdir(parents=True, exist_ok=True)
    with (appdata / ".kino.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("Another WaW Zombies launcher is already running.") from exc
        try:
            clean_resumes(appdata / "mods" / MOD)
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def main():
    with ExitStack() as stack:
        return start_session(stack)


def start_session(stack, argv=None, *, control=None, excluded=(), invite=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--game", type=Path)
    parser.add_argument("--mode", choices=("menu", "enhanced", "gauntlet", "roguelite"), default="menu")
    parser.add_argument("--map", choices=MAPS)
    parser.add_argument("--resolution", type=resolution, metavar="WxH", help="Override the monitor resolution")
    role = parser.add_mutually_exclusive_group()
    role.add_argument("--coop", action="store_true", help="Open a LAN host lobby without private invites")
    role.add_argument("--coop-host", action="store_true", help="Host a coordinated LAN Gauntlet on Kino by default")
    role.add_argument("--coop-join", action="store_true", help="Paste a private co-op invite")
    role.add_argument("--setup", action="store_true", help="Check the Windows game and link the playtest")
    parser.add_argument("--coord-port", type=coop.port, default=28961)
    parser.add_argument("--game-port", type=coop.port, default=28960)
    parser.add_argument("--bind", help="Local Tailscale or private LAN IPv4")
    if argv is None:
        argv = sys.argv[1:]
    if any(arg.split("=")[0] == "--token" for arg in argv):
        parser.error("--token retired. Run --coop-join and paste a fresh invite at the prompt.")
    if any("WAW1-" in arg for arg in argv):
        parser.error("Keep invites off the command line. Paste a new invite at the --coop-join prompt.")
    args = parser.parse_args(argv)
    if args.coop_host and args.mode == "enhanced":
        parser.error("Coordinated runs require --mode gauntlet or --mode roguelite.")
    root = args.root.resolve()
    game = args.game or (build.find_game() if os.name == "nt" else root / "game")
    if not game:
        parser.error("Steam WaW was not found. Drag CoDWaW.exe onto the launcher.")
    game = game.resolve()
    if game.name.lower() == "codwaw.exe":
        game = game.parent
    if not (game / "CoDWaW.exe").is_file():
        parser.error("Missing CoDWaW.exe. Supply its folder with --game.")
    if os.name == "nt":
        prefix = None
        appdata = Path(os.environ["LOCALAPPDATA"]) / "Activision/CoDWaW"
        stack.enter_context(windows_session(appdata))
        if args.setup or not (appdata / "mods" / MOD / "kino").is_dir():
            print("Installed:", build.setup(appdata / "mods", root, game))
        if args.setup:
            print("Found WaW:", game)
            return 0
        command = [str(game / "CoDWaW.exe")]
        if args.resolution:
            command.extend(["+set", "r_mode", args.resolution])
    else:
        if args.setup:
            parser.error("Use build.py to install in a private Proton profile.")
        size = args.resolution or detect_resolution()
        print("WaW resolution", size, flush=True)
        steam = Path.home() / ".local/share/Steam"
        prefix = root / "test"
        appdata = prefix / "pfx/drive_c/users/steamuser/AppData/Local/Activision/CoDWaW"
        os.environ.update(STEAM_COMPAT_CLIENT_INSTALL_PATH=str(steam), STEAM_COMPAT_DATA_PATH=str(prefix),
                          STEAM_COMPAT_INSTALL_PATH=str(game), SteamAppId="10090", SteamGameId="10090",
                          PROTON_USE_WINED3D="1", VK_LOADER_DRIVERS_DISABLE="*")
        os.environ.setdefault("WINE_D3D_CONFIG", "VideoMemorySize=512")
        # Stay under WaW’s 32-command parser limit even with +exec and +map.
        command = [*_proton_command(steam),
                   str(game / "CoDWaW.exe"), "+set", "fs_homepath", HOME, "+set", "r_fullscreen", "0",
                   "+set", "r_mode", size,
                   "+set", "r_aaSamples", "1", "+set", "r_picmip_manual", "1", "+set", "r_picmip", "0",
                   "+set", "r_picmip_bump", "1", "+set", "r_picmip_spec", "1"]
    name = args.map or (KINO if args.coop_host or args.coop else "")
    mode = args.mode
    if mode == "menu" and name:
        mode = "gauntlet" if args.coop_host else "enhanced"
    start = Start(name, mode, lobby=args.coop or args.coop_host, excluded=excluded)
    show = coordinator = None
    if os.name != "nt":
        import fcntl
        if __package__:
            from .window import game_window
        else:
            from window import game_window
        if prefix.is_symlink() or (prefix / "pfx").is_symlink() or not (root / ".kino-private").is_file():
            parser.error("Use a dedicated Kino playtest profile.")
        lock = stack.enter_context((root / ".kino.lock").open("a"))
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        clean_resumes(appdata / "mods" / MOD)
    if args.coop_host or args.coop_join:
        print("Choose Cancel, then No if WaW asks to create an online profile.", flush=True)
    if args.coop_host:
        address, label = host_address(args.bind)
        if label == "shared address space":
            if control:
                raise ValueError("Confirm Tailscale or use a private LAN")
            print("Tailscale unconfirmed. Verify this adapter before sharing an invite.")
        coordinator = coop.Host(start, args.game_port)
        stack.enter_context(coordinator.serve(address, args.coord_port))
        print(f"Hosting on {label} {address}. Allow friends on TCP {args.coord_port} "
              f"and UDP {args.game_port} through the private firewall.")
        if control:
            coordinator.issue_invite()
            control.connected(coordinator, label)
        elif sys.stdin.isatty():
            print("In this window, type I then Enter for another invite, X to cancel the unused invite, "
                  "or R to revoke all guests.")
        if not control and share_invite(coordinator):
            start = replace(start, status="copied")
    elif args.coop_join:
        coordinator = coop.Guest(invite) if control else join()
        stack.callback(coordinator.close)
        if control:
            control.connected(coordinator)
        print("Authenticated. Waiting for the host lobby...", flush=True)
    if prefix:
        show = stack.enter_context(game_window(size))
        if show:
            command[command.index("r_fullscreen") + 1] = "1"
    return run(start, appdata, command, game, root / "sessions", prefix, show, coordinator, root, control)


def cli():
    try:
        raise SystemExit(main())
    except (BadZipFile, EOFError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"Could not start or continue WaW: {exc}")


if __name__ == "__main__":
    cli()
