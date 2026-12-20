"""Link A-Grand Kino to the matching local WaW Zombies playtest build."""
import argparse
import hashlib
import json
import os
import re
import shutil
from pathlib import Path, PureWindowsPath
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
RELEASE_FILES = ("mod.ff", "waw_gauntlet.iwd")
IDENTITY = "release-hashes.json"
VERSION = "0.26.0"


def release_identity(manifest):
    """Reduce the audited build manifest to the identity shipped to players."""
    try:
        if (manifest["profile"] != "release" or manifest["mod"] != "waw_gauntlet"
                or manifest["audits"]["status"] != "pass"):
            raise ValueError("Expected an audited waw_gauntlet release")
        identity = {"version": VERSION, "build": manifest["version"],
                    "sha256": {n: manifest["artifacts"][n]["sha256"] for n in RELEASE_FILES}}
    except (KeyError, TypeError) as exc:
        raise ValueError("Incomplete release manifest") from exc
    return identity


def read_identity(release):
    bundled = release.parent / IDENTITY
    if bundled.is_file():
        return json.loads(bundled.read_bytes())
    return release_identity(json.loads((release.parent / "manifest.json").read_bytes()))


def verify_release(release, identity):
    try:
        version, build_id, hashes = identity["version"], identity["build"], identity["sha256"]
        if (version != VERSION or not re.fullmatch(re.escape(VERSION) + r"-[0-9a-f]{7,40}(?:-dirty)?", build_id)
                or not isinstance(hashes, dict) or set(hashes) != set(RELEASE_FILES)
                or not all(re.fullmatch("[0-9a-f]{64}", v) for v in hashes.values())):
            raise ValueError("Invalid 0.26.0 release identity")
    except (KeyError, TypeError) as exc:
        raise ValueError("Invalid release identity") from exc
    verify(release, hashes)
    with ZipFile(release / "waw_gauntlet.iwd") as package:
        try:
            package.getinfo(CALLBACK)
            stamp = package.read("maps/_bz_version.gsc")
        except KeyError as exc:
            raise ValueError("Missing integrated Kino callback or version") from exc
        if any(f'return "{part}";'.encode() not in stamp for part in build_id.split("-", 1)):
            raise ValueError("Release stamp does not match the manifest")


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
        try:
            return archive.read(FONT)
        except KeyError as exc:
            raise ValueError("Missing English WaW lobby font") from exc


def install(kino, release, mods, game=None, identity=None):
    kino, release, mods = (p.resolve(strict=True) for p in (kino, release, mods))
    base = mods / "waw_gauntlet"
    # A player may already have this exact build installed. Add only the
    # nested profile in that case. Never patch or replace an older build.
    existing = base == release
    target = base / "kino" if existing else base
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    verify(kino, KINO_HASHES)
    if identity is None:
        identity = read_identity(release)
    verify_release(release, identity)
    with TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / target.name
        staged.mkdir()
        profile = staged
        if not existing:
            for name in RELEASE_FILES:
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
        (profile / IDENTITY).write_text(json.dumps(identity, sort_keys=True), encoding="ascii")
        staged.rename(target)
    return base


def library_paths(text):
    # Only LibraryFolders -> numeric record -> path. The nested apps
    # records also have numeric keys, with byte counts as their values.
    stack = []
    key = None
    paths = []
    for token in re.findall(r'"[^"\r\n]*"|[{}]|//[^\r\n]*', text):
        if token.startswith("//"):
            continue
        if token == "{":
            stack.append(key or "")
            key = None
        elif token == "}":
            if not stack:
                break
            stack.pop()
            key = None
        elif key is None:
            key = token[1:-1].lower()
        else:
            if len(stack) == 2 and stack[0] == "libraryfolders" and stack[1].isdigit() and key == "path":
                path = token[1:-1].replace("\\\\", "\\")
                if Path(path).is_absolute() or PureWindowsPath(path).is_absolute():
                    paths.append(Path(path))
            key = None
    return paths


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
        raise FileNotFoundError(f"Use the kit with the 0.26.0 release or install it at {base}.")
    if (base / "kino").exists():
        verify_lan(base, game, kit)
        return base
    identity = read_identity(kit / "waw_gauntlet") if (kit / IDENTITY).exists() else read_identity(release)
    return install(kino, release, mods, game, identity)


def verify_lan(base, game, kit=None):
    profile = base / "kino"
    if not (profile / LAN_FONT).is_file():
        raise ValueError(f"Older solo layout at {profile}. Close WaW, move that folder outside mods "
                         "and repeat setup with this kit.")
    identity = json.loads((profile / IDENTITY).read_bytes())
    if kit and (kit / IDENTITY).is_file() and identity != json.loads((kit / IDENTITY).read_bytes()):
        raise ValueError("Installed release differs from the Windows kit")
    verify_release(base, identity)
    verify(profile, {**KINO_HASHES, **identity["sha256"], "localized_kinodertoten.ff": KINO_HASHES["mod.ff"]})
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
