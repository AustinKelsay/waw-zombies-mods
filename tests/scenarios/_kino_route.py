"""Opt-in three-map solo run on a private Xvfb display, using a temporary Proton profile."""
import argparse
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import tempfile
import threading
from unittest.mock import patch
from zipfile import ZipFile

from extras.kino import build, play, run_history
from tests.scenarios._kino import check_route, require

HOME = Path("test/pfx/drive_c/users/steamuser/AppData/Local/Activision/CoDWaW")
FACTORY = "nazi_zombie_factory"
NACHT = "nazi_zombie_prototype"
SEAM = "maps/_bz_test_seam.gsc"


def short_route(script):
    """Override only fixture controls. The full test agent exceeds Kino's script budget."""
    values = dict(stage_span="1", banner_delay="1", prep_duration="8", autoclear="true",
                  cycle_order=f'"{FACTORY},{play.KINO},{NACHT},nazi_zombie_asylum"')
    for name, value in values.items():
        script, count = re.subn(r"(gauntlet_test_" + name + r"\(\)\s*\{\s*return )[^;]+;",
                                r"\g<1>" + value + ";", script)
        require(count == 1, f"Expected one fixture for {name}")
    return script


def prepare(root, work):
    require((root / ".kino-private").is_file(), "Expected a private Kino launcher directory")
    for folder in ("test", "game"):
        source = root / folder
        require(source.is_dir(), f"Missing {source}")
        subprocess.run(["cp", "-a", "--reflink=auto", str(source.resolve()), str(work / folder)], check=True)
    (work / ".kino-private").touch()
    base = work / HOME / "mods" / play.MOD
    for folder in (base, base / "kino", work / HOME / "players/profiles"):
        require(folder.resolve() == folder and folder.is_dir(), f"Expected a local directory at {folder}")
    build.verify_lan(base, work / "game", root)
    with ZipFile(base / "waw_gauntlet.iwd") as archive:
        script = short_route(archive.read(SEAM).decode())
    for folder in (base, base / "kino"):
        (folder / "console.log").unlink(missing_ok=True)  # Never archive a copied player log.
        with ZipFile(folder / "zzz_short_route.iwd", "x") as archive:
            archive.writestr(SEAM, script)
    return base


class Route:
    def __init__(self):
        self.stop = threading.Event()

    def progress(self, message):
        print(message, flush=True)

    def watch(self, base):
        # Stop after the third spawn. play.run archives the last log on shutdown.
        for _ in range(720):
            if self.stop.wait(.5):
                return
            try:
                data = (base / "console.log").read_bytes()
            except FileNotFoundError:
                continue
            if (b"GAUNTLET_EVENT|STAGE_INIT|cycle=1;stage=3;" in data and
                    b"BZ_EVENT|ROUND_START|round=3;" in data):
                self.stop.wait(1)
                break
        self.stop.set()


@contextmanager
def display():
    """Use a fresh X server with no window manager, as for the standalone launcher."""
    from scripts.waw_harness import session

    command = ["Xvfb", "-displayfd", "1", "-screen", "0", session.LEGACY_GEOMETRY, "-nolisten", "tcp"]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as server:
        try:
            require(select.select([server.stdout], [], [], 10)[0], "Xvfb startup timed out")
            number = server.stdout.readline().strip()
            require(number.isdigit(), "No private Xvfb display")
            name = ":" + number.decode()
            with patch.dict(os.environ, session.sanitized_env(), clear=True), session.DialogResponder(name):
                os.environ["DISPLAY"] = name
                yield
        finally:
            server.terminate()


def run(root, mode):
    output = Path(".smoke_logs/kino-route").resolve()
    output.mkdir(exist_ok=True, parents=True)
    evidence = Path(tempfile.mkdtemp(prefix=mode + "-", dir=output))
    print("Evidence", evidence, flush=True)
    with tempfile.TemporaryDirectory(dir=evidence) as tmp:
        work = Path(tmp)
        base = prepare(root, work)
        control = Route()
        monitor = threading.Thread(target=control.watch, args=(base,), daemon=True)
        monitor.start()
        try:
            with display(), ExitStack() as stack:
                result = play.start_session(stack, ["--root", str(work), "--map", FACTORY,
                                            "--mode", mode, "--resolution", "1280x720"], control=control)
        finally:
            control.stop.set()
            monitor.join()
            if (work / "sessions").is_dir():
                shutil.move(work / "sessions", evidence / "sessions")
        require(result == 0, f"Launcher exited with {result}")
    paths = sorted(evidence.glob("sessions/*/00[1-3]-*.log"))
    check_route([path.read_text(encoding="latin1") for path in paths], mode == "roguelite")
    cards = run_history.read(evidence, [])
    require(len(cards) == 1 and cards[0]["mode"].lower() == mode and
            cards[0]["maps"] == {FACTORY: 1, play.KINO: 2, NACHT: 3}, "Inconsistent History card")
    print(mode, "passed both transitions and History")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--mode", choices=("gauntlet", "roguelite"), required=True)
    args = parser.parse_args()
    run(args.root.resolve(), args.mode)
