"""Launch a local release build on one Hyprland output using an isolated GE-Proton prefix."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
STEAM = Path.home() / ".local/share/Steam"
DEV = Path.home() / "Games/waw-zombies-dev"
SOLO = DEV / "native-solo"
PROTON = STEAM / "compatibilitytools.d/GE-Proton11-12-x86_64/proton"
HOME_PATH = Path("users/steamuser/AppData/Local/Activision/CoDWaW")
UNIT = "waw-native-solo"
FILES = ("mod.ff", "waw_gauntlet.iwd")


def monitor_mode(outputs: list[dict], name: str | None) -> tuple[str, str, str]:
    """Default to the fastest active display. Wine wants physical pixels."""
    available = [m for m in outputs if not m.get("disabled") and (not name or name == m["name"])]
    if not available:
        raise ValueError(f"No active output matches {name!r}")
    m = max(available, key=lambda item: item["refreshRate"])
    if not re.fullmatch(r"[A-Za-z0-9._-]+", m["name"]) or m["name"] in (".", ".."):
        raise ValueError("Unexpected monitor name")
    return m["name"], f'{m["width"]}x{m["height"]}', f'{round(m["refreshRate"])} Hz'


def checked_package(directory: Path) -> tuple[str, dict[str, bytes]]:
    manifest = json.loads((directory / "manifest.json").read_text())
    if (manifest["mod"] != "waw_gauntlet" or manifest["profile"] != "release"
            or manifest["audits"]["status"] != "pass" or set(manifest["artifacts"]) != set(FILES)):
        raise ValueError("Expected an audited release package")
    source = directory / "waw_gauntlet" if (directory / "waw_gauntlet").is_dir() else directory
    data = {}
    for name in FILES:
        info = manifest["artifacts"][name]
        blob = (source / name).read_bytes()
        if len(blob) != info["size"] or hashlib.sha256(blob).hexdigest() != info["sha256"]:
            raise ValueError(f"Artifact does not match the manifest: {name}")
        data[name] = blob
    return manifest["version"], data


def prepare(output: str, data: dict[str, bytes]) -> tuple[Path, Path]:
    """Only the local game and the per-output profile persist between runs."""
    client, prefix = SOLO / "client", SOLO / output
    stock = STEAM / "steamapps/common/Call of Duty World at War"
    seed = DEV / "solo-playtest"
    if not (seed / "pfx/drive_c" / HOME_PATH / "players/profiles/active.txt").is_file():
        raise ValueError(f"Missing initialized solo profile in {seed}")
    for target in (client, prefix):
        if target.resolve() != target:
            raise ValueError(f"Refusing a linked playtest directory: {target}")
        if target.exists():
            continue
        with tempfile.TemporaryDirectory(dir=SOLO) as tmp:
            staging = Path(tmp) / "copy"
            staging.mkdir()
            if target == client:
                # Leave Steam's mods, configuration and prefix out of the copy.
                sources = [stock / f for f in ("CoDWaW.exe", "localization.txt", "binkw32.dll",
                                              "version.inf", "main", "zone", "pb")]
            else:
                sources = [str(seed) + "/."]
            subprocess.run(["cp", "-a", "--reflink=auto", *sources, staging], check=True)
            staging.rename(target)
    mod = prefix / "pfx/drive_c" / HOME_PATH / "mods/waw_gauntlet"
    if mod.resolve() != mod:
        raise ValueError(f"Refusing a linked mod directory: {mod}")
    mod.mkdir(parents=True, exist_ok=True)
    for entry in mod.iterdir():
        if entry.suffix.lower() in (".ff", ".iwd") and entry.name not in FILES:
            raise ValueError(f"Unexpected mod asset in isolated profile: {entry}")
    for name, blob in data.items():
        with tempfile.NamedTemporaryFile(dir=mod, delete=False) as f:
            f.write(blob)
        Path(f.name).replace(mod / name)
    return client, prefix


def launch(args: argparse.Namespace) -> None:
    import fcntl  # Only needed on the Linux playtest host.

    monitors = json.loads(subprocess.check_output(["hyprctl", "monitors", "-j"]))
    output, mode, refresh = monitor_mode(monitors, args.monitor)
    version, data = checked_package(args.package)
    print(f"{version} on {output} at {mode}, {refresh}", flush=True)
    if not PROTON.is_file():
        raise ValueError(f"Missing {PROTON}")
    if args.check:
        return
    SOLO.mkdir(parents=True, exist_ok=True)
    with (SOLO / ".launch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        clients = json.loads(subprocess.check_output(["hyprctl", "clients", "-j"]))
        if (any(c["class"].lower() in ("codwaw.exe", "codwawmp.exe") for c in clients)
                or subprocess.run(["systemctl", "--user", "is-active", "--quiet", UNIT]).returncode == 0):
            raise ValueError("Close the current WaW session before launching another")
        client, prefix = prepare(output, data)
        env = {
            "DISPLAY": os.environ["DISPLAY"], "WAYLAND_DISPLAY": os.environ["WAYLAND_DISPLAY"],
            "XDG_RUNTIME_DIR": os.environ["XDG_RUNTIME_DIR"], "PROTON_ENABLE_WAYLAND": "1",
            "PROTON_WAYLAND_MONITOR": output, "STEAM_COMPAT_CLIENT_INSTALL_PATH": STEAM,
            "STEAM_COMPAT_DATA_PATH": prefix, "STEAM_COMPAT_INSTALL_PATH": client,
            "SteamAppId": "10090", "SteamGameId": "10090",
        }
        settings = {
            "fs_homepath": "C:\\" + str(HOME_PATH).replace("/", "\\"), "fs_game": "mods/waw_gauntlet",
            "logfile": "2", "com_introPlayed": "1", "r_mode": mode, "r_fullscreen": "1",
            "r_displayRefresh": refresh,
        }
        if args.nacht:
            settings.update(onlinegame="0", systemlink="0", splitscreen="0", arcademode="0",
                            zombiemode="1", gauntlet_enabled="1", gauntlet_roguelite="1", bz_enabled="1",
                            bz_perks_enabled="1", bz_classes_enabled="1", bz_pap_enabled="1",
                            bz_elements_enabled="1", bz_companions_enabled="1")
        subprocess.run(["hyprctl", "dispatch", f'hl.dsp.focus({{monitor="{output}"}})'], check=True)
        subprocess.run([
            "systemd-run", "--user", "--collect", f"--unit={UNIT}", f"--working-directory={client}",
            *(f"--setenv={key}={value}" for key, value in env.items()),
            PROTON, "waitforexitandrun", client / "CoDWaW.exe",
            *(arg for key, value in settings.items() for arg in ("+set", key, value)),
            *(["+map", "nazi_zombie_prototype"] if args.nacht else []),
        ], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--monitor", help="Output name such as HDMI-A-1 (default: fastest active monitor)")
    parser.add_argument("--package", type=Path, default=ROOT / "dist/release", help="Directory with release manifest")
    parser.add_argument("--nacht", action="store_true", help="Go straight to Nacht in solo Roguelite")
    parser.add_argument("--check", action="store_true", help="Validate files and display without starting the game")
    try:
        launch(parser.parse_args())
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Solo launch failed: {error}\n")
