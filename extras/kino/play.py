"""Launch the five-map build. Never load UGX's global overrides on a stock map."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory, mkdtemp

KINO = "kinodertoten"
MAPS = (KINO, "nazi_zombie_factory", "nazi_zombie_prototype", "nazi_zombie_asylum", "nazi_zombie_sumpf")
FIELDS = ("active run_id cycle stage current_map announced_map start_round target_round total_rounds "
          "pending_transition player_points player_perks bz_perm bz_perks bz_weapons bz_gear "
          "bz_companions disconnected_players spectators world_state roguelite_last directive_last "
          "boons bounty_last roguelite").split()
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


def follow(log, kino):
    """Only consume an explicit, complete handoff. Never execute commands from the log."""
    fields = None
    gates = {}
    for line in log.splitlines():
        if fields is not None and line and not line.startswith(("      ", "DB ", "-----")):
            raise ValueError("Interrupted Kino snapshot")
        if not line.startswith("      dvar set "):
            continue
        key, _, value = line[15:].partition(" ")
        if key in ("gauntlet_enabled", "gauntlet_roguelite"):
            gates[key] = value == "1"
        if key == "bz_kino_request" and value in ("solo", "coop") and not kino:
            mode = "roguelite" if gates.get("gauntlet_roguelite") else (
                "gauntlet" if gates.get("gauntlet_enabled") else "enhanced")
            return Start(KINO, mode, lobby=value == "coop")
        if key != "gauntlet_event" or not value.startswith("GAUNTLET_EVENT|KINO_"):
            continue
        _, event, data = value.split("|", 2)
        if event == "KINO_SAVE" and data == "begin":
            fields = {}
        elif event == "KINO_FIELD" and fields is not None:
            field, sep, raw = data.partition("=")
            if not sep or field not in FIELDS or field in fields or not re.fullmatch(
                    r"[a-zA-Z0-9_.,:;=| /+@~-]{0,960}", raw) or "//" in raw:
                raise ValueError("Invalid run field: " + field)
            fields[field] = raw
        elif event == "KINO_SWITCH":
            if (not fields or set(fields) != set(FIELDS) or data not in MAPS or (data == KINO) == kino
                    or fields["current_map"] != data or fields["active"] != "1"
                    or fields["pending_transition"] != "1" or fields["roguelite"] not in ("0", "1")
                    or not re.fullmatch(r"run_[0-9]+", fields["run_id"])
                    or not all(fields[n].isdigit() and int(fields[n]) >= 1
                               for n in ("stage", "cycle", "start_round", "target_round", "total_rounds"))):
                raise ValueError("Incomplete or inconsistent Kino handoff")
            cfg = "".join(f'set gauntlet_{field} "{fields[field]}"\n' for field in FIELDS)
            return Start(data, "roguelite" if fields["roguelite"] == "1" else "gauntlet", cfg)
    return None


def arguments(start, config_name):
    mod = MOD + ("/kino" if start.map == KINO else "")
    settings = dict(fs_game="mods/" + mod, logfile=2, developer=0, com_introPlayed=1, com_startupIntroPlayed=1,
                    bz_kino_installed=1, bz_kino_managed=1, bz_kino_request="idle",
                    gauntlet_fresh_run=0, gauntlet_enabled=int(start.mode in ("gauntlet", "roguelite")),
                    gauntlet_roguelite=int(start.mode == "roguelite"))
    for gate in ("bz", "bz_perks", "bz_classes", "bz_elements", "bz_pap", "bz_companions"):
        settings[gate + "_enabled"] = int(start.mode != "menu")
    args = [arg for key, value in settings.items() for arg in ("+set", key, str(value))]
    if start.config:
        args.extend(["+exec", config_name])
    if start.map and not start.lobby:
        args.extend(["+map", start.map])
    return args


@contextmanager
def preserve_offline_profile(appdata, private_prefix):
    # WaW writes the temporary $$$ profile when the offline player dismisses
    # Create Online Profile. It cannot be loaded on a fresh map boot.
    active = appdata / "players/profiles/active.txt"
    saved = active.read_bytes() if private_prefix and active.is_file() else b""
    try:
        yield
    finally:
        if saved and active.is_file() and active.read_bytes().strip() == b"$$$":
            active.write_bytes(saved)


def launch(command, game, logfile, private_prefix, show=None):
    # Under Proton, WaW can spin after quitting and unloading its last
    # fastfile. Only stop our isolated prefix, after a confirmed shutdown.
    if private_prefix is None:
        return subprocess.run(command, cwd=game).returncode
    server = Path(command[0]).parent / "files/bin/wineserver"
    env = dict(os.environ, WINEPREFIX=str(private_prefix / "pfx"))
    with subprocess.Popen(command, cwd=game) as process:
        while True:
            try:
                return process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                if not logfile.is_file():
                    continue
            with logfile.open("rb") as stream:
                stream.seek(max(0, logfile.stat().st_size - 32768))
                tail = stream.read()
            if b"quitting..." not in tail or b"Unloaded fastfile code_post_gfx" not in tail:
                continue
            # Paint the destination while Proton releases the old files.
            if show:
                destination = follow(logfile.read_text(encoding="latin1"), logfile.parent.name == "kino")
                if destination:
                    show(destination)
            try:
                return process.wait(timeout=0.6)
            except subprocess.TimeoutExpired:
                for flag in ("-k", "-w"):
                    subprocess.run([server, flag], env=env, timeout=12, check=False)
                process.wait(timeout=10)
                appdata = private_prefix / "pfx/drive_c/users/steamuser/AppData/Local/Activision/CoDWaW"
                (appdata / "__CoDWaW").unlink(missing_ok=True)
                return 0


def run(start, appdata, command, game, logs, private_prefix=None, show=None):
    logs.mkdir(exist_ok=True, parents=True)
    session = Path(mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=logs))
    print("Session logs:", session, flush=True)
    base = appdata / "mods" / MOD
    # Check both halves before offering Kino in the picker. A missing
    # dependency must not interrupt a solo run after the switch was saved.
    for name in ("mod.ff", "waw_gauntlet.iwd", "kino/mod.ff", "kino/waw_gauntlet.iwd",
                 "kino/kinodertoten.ff", "kino/kinodertoten_patch.ff", "kino/kinodertoten.iwd",
                 "kino/ugx_mod.iwd", "kino/ugxm_guns.iwd", "kino/mod.arena",
                 "kino/localized_common.ff", "kino/localized_kinodertoten.ff"):
        if not (base / name).is_file():
            raise FileNotFoundError(base / name)
    index = 0
    while start:
        if show:
            show(start)
        kino = start.map == KINO
        mod = base / "kino" if kino else base
        logfile = mod / "console.log"
        if not (mod / "mod.ff").is_file() or not (mod / "waw_gauntlet.iwd").is_file():
            raise FileNotFoundError(f"Incomplete installation in {mod}")
        if logfile.is_symlink():
            raise ValueError("Unexpected console log link")
        if logfile.exists():
            shutil.move(logfile, session / f"{index:03}-previous.log")
        print("Starting", start.map or "main menu", start.mode, flush=True)
        with TemporaryDirectory(dir=mod) as tmp:
            cfg = Path(tmp) / "resume.cfg"
            if start.config:
                cfg.write_text(start.config, encoding="ascii")
            args = arguments(start, cfg.relative_to(mod).as_posix())
            # A crash can leave this behind between sessions or during a map switch.
            # Only clear it under the dedicated Proton prefix lock.
            if private_prefix is not None:
                (appdata / "__CoDWaW").unlink(missing_ok=True)
            with preserve_offline_profile(appdata, private_prefix):
                code = launch([*command, *args], game, logfile, private_prefix, show)
        if not logfile.is_file():
            return code or 1
        index += 1
        log = logfile.read_bytes()
        shutil.move(logfile, session / f"{index:03}-{start.map or 'menu'}.log")
        if code:
            return code
        start = follow(log.decode("latin1"), kino)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--game", type=Path)
    parser.add_argument("--mode", choices=("menu", "enhanced", "gauntlet", "roguelite"), default="menu")
    parser.add_argument("--map", choices=MAPS)
    parser.add_argument("--resolution", type=resolution, metavar="WxH", help="Override the monitor resolution")
    parser.add_argument("--coop", action="store_true", help="Open the Kino party menu")
    args = parser.parse_args()
    root = args.root.resolve()
    game = (args.game or root / "game").resolve()
    if not (game / "CoDWaW.exe").is_file():
        parser.error("Missing CoDWaW.exe. Supply its folder with --game.")
    if os.name == "nt":
        appdata = Path(os.environ["LOCALAPPDATA"]) / "Activision/CoDWaW"
        command = [str(game / "CoDWaW.exe")]
        if args.resolution:
            command.extend(["+set", "r_mode", args.resolution])
    else:
        size = args.resolution or detect_resolution()
        print("WaW resolution", size, flush=True)
        steam = Path.home() / ".local/share/Steam"
        prefix = root / "test"
        appdata = prefix / "pfx/drive_c/users/steamuser/AppData/Local/Activision/CoDWaW"
        os.environ.update(STEAM_COMPAT_CLIENT_INSTALL_PATH=str(steam), STEAM_COMPAT_DATA_PATH=str(prefix),
                          STEAM_COMPAT_INSTALL_PATH=str(game), SteamAppId="10090", SteamGameId="10090",
                          PROTON_USE_WINED3D="1", VK_LOADER_DRIVERS_DISABLE="*")
        os.environ.setdefault("WINE_D3D_CONFIG", "VideoMemorySize=512")
        command = [str(steam / "steamapps/common/Proton - Experimental/proton"), "waitforexitandrun",
                   str(game / "CoDWaW.exe"), "+set", "fs_homepath", HOME, "+set", "r_fullscreen", "0",
                   "+set", "r_mode", size, "+set", "vid_xpos", "0", "+set", "vid_ypos", "0",
                   "+set", "r_aaSamples", "1", "+set", "r_picmip_manual", "1", "+set", "r_picmip", "0",
                   "+set", "r_picmip_bump", "1", "+set", "r_picmip_spec", "1"]
    name = KINO if args.coop else args.map or ""
    mode = args.mode if args.mode != "menu" or not name else "enhanced"
    start = Start(name, mode, lobby=args.coop)
    if os.name == "nt":
        return run(start, appdata, command, game, root / "sessions")
    import fcntl
    if prefix.is_symlink() or (prefix / "pfx").is_symlink() or not (root / ".kino-private").is_file():
        parser.error("Use a dedicated Kino playtest profile.")
    with (root / ".kino.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        from window import game_window
        with game_window(size) as show:
            if show:
                command[command.index("r_fullscreen") + 1] = "1"
            return run(start, appdata, command, game, root / "sessions", prefix, show)


if __name__ == "__main__":
    raise SystemExit(main())
