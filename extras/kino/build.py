"""Link A-Grand Kino to the matching local WaW Zombies playtest build."""
import argparse
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
RELEASE = HERE.parents[1] / 'dist/release/waw_gauntlet'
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
    "mod.ff": "7b9d288d6645f2eaf1504b756ef3cd6313bb016668214e5b751797507be2dc9e",
    "waw_gauntlet.iwd": "811fe6c550c15b1dd5e798527750cf648e1bc55974e6769505fb3c08fd1466e6"
}


def verify(folder, hashes):
    for name, expected in hashes.items():
        with (folder / name).open("rb") as infile:
            if hashlib.file_digest(infile, "sha256").hexdigest() != expected:
                raise ValueError(f"Unsupported build: {folder / name}")


def link(source, dest):
    if os.name == "nt":
        os.link(source, dest)
    else:
        dest.symlink_to(source)


def install(kino, release, mods):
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
        for name in KINO_HASHES:
            link(kino / name, profile / name)
        link(release / "mod.ff", profile / "localized_kinodertoten.ff")
        link(release / "waw_gauntlet.iwd", profile / "waw_gauntlet.iwd")
        staged.rename(target)
    return base


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kino", type=Path, required=True)
    parser.add_argument("--release", type=Path, default=RELEASE)
    parser.add_argument("--mods", type=Path, required=True)
    args = parser.parse_args()
    print("Installed:", install(args.kino, args.release, args.mods))


if __name__ == "__main__":
    main()
