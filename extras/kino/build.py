"""Link A-Grand Kino to the matching local WaW Zombies playtest build."""
import argparse
import hashlib
import os
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
RELEASE = HERE.parent.parent / 'dist/release/waw_gauntlet'
CALLBACK = 'maps/createfx/kinodertoten_fx.gsc'


# Match the tested A-Grand update, including the unused createFX entry.
KINO_HASHES = {
    "kinodertoten.ff": "bea829c45d6994442ab8ba4755b09cc8e8ba47b12d1999cd1d87e579a7dd794a",
    "kinodertoten.iwd": "901f5b29b7d6f292948a44bf9b1a2d152c49eb9fa7b5114cc97e0b3e7bf00b5b",
    "kinodertoten_patch.ff": "940f1175b9e08e64797fe2cf45655881f909d384ee3a352000fcd1713c20f3d7",
    "localized_common.ff": "53cfc29698c22541bc14d779157c8def13157b3ae5372b77178d4a9c5ef47c39",
    "mod.arena": "8e2bf7ca2876e6af95349642067dc206a336f990739d2931fe52033da9326b13",
    "mod.ff": "b272b895bc8e9feb90a992ec526de4a5b70c3f2295254cea6aec52ac3d2f3f1c",
    "ugx_mod.iwd": "53951ac63709f26f02ab3f7487eb858c4066a12d03ad20632a6275db5771ce64",
    "ugxm_guns.iwd": "5a7199de9f25e8bd8b1710423dfc9e2b4d7ea1663227da89bab8da2d9a84436a",
}
RELEASE_HASHES = {
    "mod.ff": "9dfd420397929dc0c6d5ab2cc64ca77124583da47934afcf25dacfc9cf1f86d7",
    "waw_gauntlet.iwd": "c4d9662d3882c6caeb6b1fc2d794cf31c0f568cae13977c8b9e47ff06585e771"
}


def verify(folder, hashes):
    for name, expected in hashes.items():
        with (folder / name).open("rb") as infile:
            if hashlib.file_digest(infile, "sha256").hexdigest() != expected:
                raise ValueError(f"Unsupported build: {folder / name}")


def link(source, dest):
    if os.name == "nt":
        try:
            os.link(source, dest)
        except OSError as exc:
            if exc.winerror != 17:  # ERROR_NOT_SAME_DEVICE (kit extracted on another drive)
                raise
            shutil.copyfile(source, dest)
    else:
        dest.symlink_to(source)


FONT = "images/gamefonts_pc.iwi"
LAN_FONT = "zz_kino_lan.iwd"


def stock_font(game):
    # UGX supplies an incompatible atlas for the stock lobby. Read the
    # matching font from the player's own installation, never from the kit.
    with ZipFile(game / "main/localized_english_iw00.iwd") as archive:
        return archive.read(FONT)


def install(kino, release, mods, game=None):
    kino, release, mods = (p.resolve(strict=True) for p in (kino, release, mods))
    base = mods / "waw_gauntlet"
    # A player may already have this exact build installed. Add only the
    # nested profile in that case. Never patch or replace an older build.
    existing = base == release
    target = base / "kino" if existing else base
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    verify(kino, KINO_HASHES)
    verify(release, RELEASE_HASHES)
    with ZipFile(release / "waw_gauntlet.iwd") as package:
        package.getinfo(CALLBACK)
        if b'return "0.25.0";' not in package.read("maps/_bz_version.gsc"):
            raise ValueError("Expected the integrated 0.25.0 playtest")
    with TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / target.name
        staged.mkdir()
        profile = staged
        if not existing:
            for name in RELEASE_HASHES:
                link(release / name, staged / name)
            profile = staged / "kino"
            profile.mkdir()
        # The frontend reads mod.ff before loading the map. For LAN, mount
        # our menus first and load UGX's fastfile only on entry to Kino.
        for name in KINO_HASHES:
            dest = "localized_kinodertoten.ff" if game and name == "mod.ff" else name
            link(kino / name, profile / dest)
        link(release / "mod.ff", profile / ("mod.ff" if game else "localized_kinodertoten.ff"))
        if game:
            with ZipFile(profile / LAN_FONT, "x") as archive:
                archive.writestr(ZipInfo(FONT), stock_font(game))
        link(release / "waw_gauntlet.iwd", profile / "waw_gauntlet.iwd")
        staged.rename(target)
    return base


def library_paths(text):
    # Steam uses "path" in current libraries and numeric keys in older VDFs.
    return [Path(path.replace("\\\\", "\\")) for path in
            re.findall(r'(?im)^\s*"(?:path|[0-9]+)"\s*"([^"\r\n]+)"', text)]


def steam_roots():
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                yield Path(winreg.QueryValueEx(key, "SteamPath")[0])
        except OSError:
            pass
    for key in ("ProgramFiles(x86)", "ProgramFiles"):
        if os.environ.get(key):
            yield Path(os.environ[key]) / "Steam"


def find_game(roots=None):
    for root in steam_roots() if roots is None else roots:
        libraries = [root]
        try:
            libraries += library_paths((root / "steamapps/libraryfolders.vdf").read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError):
            pass
        for library in libraries:
            game = library / "steamapps/common/Call of Duty World at War"
            if (game / "CoDWaW.exe").is_file():
                return game
    return None


def setup(mods, kit, game):
    kino = mods / "kinodertoten_updated"
    base = mods / "waw_gauntlet"
    if not (kino / "kinodertoten.ff").is_file():
        raise FileNotFoundError(f"Install A-Grand's kinodertoten_updated (UGX 1.0.4) first. "
                                f"Place kinodertoten.ff directly inside {kino}, then run Setup Kino.cmd again.")
    release = base if base.exists() else kit / "waw_gauntlet"
    if not release.is_dir():
        raise FileNotFoundError(f"Use the kit with the 0.25.0 release or install it at {base}.")
    if (base / "kino").exists():
        verify(base, RELEASE_HASHES)
        verify_lan(base, game)
        return base
    return install(kino, release, mods, game)


def verify_lan(base, game):
    profile = base / "kino"
    if not (profile / LAN_FONT).is_file():
        raise ValueError(f"Older solo layout at {profile}. Close WaW, move that folder outside mods "
                         "and repeat setup with this kit.")
    verify(profile, {**KINO_HASHES, **RELEASE_HASHES, "localized_kinodertoten.ff": KINO_HASHES["mod.ff"]})
    with ZipFile(profile / LAN_FONT) as archive:
        if archive.namelist() != [FONT] or archive.read(FONT) != stock_font(game):
            raise ValueError("The LAN lobby font does not match the installed game.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kino", type=Path, required=True)
    parser.add_argument("--release", type=Path, default=RELEASE)
    parser.add_argument("--mods", type=Path, required=True)
    parser.add_argument("--game", type=Path, help="English WaW directory, required for the LAN layout")
    args = parser.parse_args()
    print("Installed:", install(args.kino, args.release, args.mods, args.game))


if __name__ == "__main__":
    main()
