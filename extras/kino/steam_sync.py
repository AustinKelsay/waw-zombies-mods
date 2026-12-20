#!/usr/bin/env python3
"""Inspect Steam WaW or explicitly install a verified five-map release."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile
import zlib

if __package__:
    from . import build, updater
else:
    import build
    import updater

MAP = "kinodertoten_updated"
MOD = "waw_gauntlet"
INVALID = (OSError, ValueError, BadZipFile, KeyError, TypeError, RuntimeError, EOFError, zlib.error)


def default_mods():
    if os.name == "nt":
        local = Path(os.environ["LOCALAPPDATA"])
    else:
        local = Path.home() / ".local/share/Steam/steamapps/compatdata/10090/pfx/drive_c/users/steamuser/AppData/Local"
    return local / "Activision/CoDWaW/mods"


def find_game():
    if os.name == "nt":
        return build.find_game()
    return build.find_game([Path.home() / ".local/share/Steam", Path.home() / ".steam/steam"])


def check_game(game):
    if not game:
        raise FileNotFoundError("Cannot find Steam WaW. Specify --game.")
    with (game / "CoDWaW.exe").open("rb") as stream:
        if 'versionNumber="1.7.0.0"'.encode('utf-16le') not in stream.read(16 * 1024 * 1024):
            raise ValueError("Expected Steam WaW 1.7")
    build.stock_font(game)


def installed_version(base):
    for folder in (base / "kino", base):
        try:
            version = json.loads((folder / build.IDENTITY).read_bytes())["version"]
            if re.fullmatch(r"\d+\.\d+\.\d+", version):
                return version
        except INVALID:
            pass
    try:
        with ZipFile(base / "waw_gauntlet.iwd") as archive:
            stamp = archive.read("maps/_bz_version.gsc")
        match = re.search(rb'return\s+"(\d+\.\d+\.\d+)"', stamp)
        if match:
            return match[1].decode()
    except INVALID:
        pass
    return None


def verify_map(folder):
    # A link into the old mod could pass the hashes and break during the swap.
    for name in build.KINO_HASHES:
        info = (folder / name).lstat()
        if (not stat.S_ISREG(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError(f"Expected an installed map file: {folder / name}")
    build.verify(folder, build.KINO_HASHES)


def selected_release(release):
    if release is None and (build.HERE / build.IDENTITY).is_file():
        return build.HERE / MOD
    return release


def inspect_steam(steam_mods=None, game=None, release=None):
    """Read only. Return no local paths or exception text to the launcher."""
    mods = steam_mods or default_mods()
    game = game or find_game()
    base, kino = mods / MOD, mods / MAP
    game_ok = kino_ok = lan_ok = False
    try:
        check_game(game)
        game_ok = True
        release = selected_release(release)
        expected = build.read_identity(release) if release else None
        build.verify_lan(base, game, expected=expected)
        lan_ok = True
    except INVALID:
        pass
    try:
        verify_map(kino)
        kino_ok = True
    except INVALID:
        pass
    ready = lan_ok and kino_ok
    if ready:
        action = "Open Steam WaW and select the same mod as your friends."
    elif not game_ok:
        action = "Install English Steam WaW 1.7 and start it once."
    elif kino.exists() and not kino_ok:
        action = "Move the unverified Kino folder outside mods and install A-Grand’s supported map."
    elif os.name == "nt":
        action = "Install A-Grand’s map and run Setup Kino."
    else:
        action = "Close WaW and run steam_sync.py --apply with the verified release and map."
    return dict(game_ok=game_ok, installed=base.is_dir(), version=installed_version(base),
                kino_ok=kino_ok, lan_ok=lan_ok, ready=ready, action=action)


def check_path(path, *, lock=False):
    """Steam allows compatdata. Never descend through links or Windows junctions."""
    if {"..", "players", "sessions"}.intersection(p.casefold() for p in path.parts):
        raise ValueError(f"Protected path: {path}")
    for item in (*reversed(path.parents), path):
        try:
            info = item.lstat()
        except FileNotFoundError:
            return
        if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f"Linked path: {item}")
        if lock and item == path:
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError(f"Unsafe lock: {item}")
        elif not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"Expected a directory: {item}")


def steam_lock(appdata):
    path = appdata / ".kino.lock"
    check_path(path, lock=True)
    return updater.file_lock(path)


def inventory(folder):
    """Include empty directories and link targets without following links."""
    result = {}
    for item in folder.iterdir():
        if item.is_symlink():
            result[item.name] = item.readlink()
        elif item.is_dir():
            check_path(item)
            result[item.name] = inventory(item)
        elif item.is_file():
            with item.open("rb") as stream:
                result[item.name] = hashlib.file_digest(stream, "sha256").digest()
        else:
            raise ValueError(f"Cannot back up {item}")
    return result


def verified_backup(base, root):
    expected = inventory(base)
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as tmp:
        copy = Path(tmp) / "copy"
        shutil.copytree(base, copy, symlinks=True)
        if inventory(copy) != expected:
            raise ValueError("Steam backup verification failed")
        dest = root / datetime.now().strftime("waw_gauntlet-%Y%m%d-%H%M%S-%f")
        copy.rename(dest)
    return dest


def link_map(source, dest):
    # A symlink into the staging directory would break when the map moves.
    try:
        os.link(source, dest)
    except OSError:
        shutil.copyfile(source, dest)


def sync_steam(steam_mods=None, game=None, release=None, kino=None, backup_root=None, *, report=lambda path: None):
    """Return the verified backup path, or None on a first install."""
    if updater.game_running():
        raise RuntimeError("Close WaW before syncing.")
    mods = (steam_mods or default_mods()).absolute()
    game = game or find_game()
    check_game(game)
    base, target = mods / MOD, mods / MAP
    backups = (backup_root or mods.parent / "backups").absolute()
    for path in (base, target, backups):
        check_path(path)
    if (backups.is_relative_to(mods) or any(p.casefold() == "mods" for p in backups.parts)
            or game.resolve().is_relative_to(base)
            or any(p.is_relative_to(game.resolve()) for p in (mods, backups))):
        raise ValueError("Keep backups outside mods and both destinations outside the game.")
    release = selected_release(release) or build.RELEASE
    kino = kino or target
    identity = build.read_identity(release)
    version = build.supported_version(identity)
    build.verify_release(release, identity, version=version)
    build.verify(kino, build.KINO_HASHES)
    mods.parent.mkdir(parents=True, exist_ok=True)
    with steam_lock(mods.parent):
        mods.mkdir(exist_ok=True)
        check_path(base)
        check_path(target)
        check_path(backups)
        with TemporaryDirectory(dir=mods) as tmp:
            work = Path(tmp)
            source = target
            if target.exists():
                verify_map(target)
            else:
                source = work / MAP
                source.mkdir()
                for name in build.KINO_HASHES:
                    shutil.copyfile(kino / name, source / name)
            staged = build.install(source, release, work, game, identity, version=version,
                                   copy_release=True, link_map=link_map)
            build.verify_lan(staged, game, expected=identity)
            backup = None
            if base.exists():
                backup = verified_backup(base, backups)
                report(backup)
            added = moved = False
            if updater.game_running():
                raise RuntimeError("Close WaW before syncing.")
            try:
                if source != target:
                    os.replace(source, target)
                    added = True
                if backup:
                    os.replace(base, work / "previous")
                    moved = True
                os.replace(staged, base)
            except BaseException:
                try:
                    if moved:
                        (work / "previous").rename(base)
                except OSError as exc:
                    raise RuntimeError(f"Restore the verified Steam backup from {backup}") from exc
                finally:
                    if added:
                        target.rename(source)
                raise
            return backup


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="print read-only status")
    action.add_argument("--apply", action="store_true", help="back up and install into Steam")
    for option in ("steam-mods", "game", "release", "kino", "backup-root"):
        parser.add_argument("--" + option, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.check:
            print(json.dumps(inspect_steam(args.steam_mods, args.game, args.release), indent=2))
        else:
            sync_steam(args.steam_mods, args.game, args.release, args.kino, args.backup_root,
                       report=lambda path: print("Verified backup:", path, flush=True))
            mods = args.steam_mods or default_mods()
            print(f"Installed v{installed_version(mods / MOD)} + Kino in {mods}")
    except (*INVALID, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
