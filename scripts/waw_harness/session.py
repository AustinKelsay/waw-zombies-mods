"""Proton / Xvfb engine orchestration shared by every live verifier and scenario.

One copy of what used to be duplicated in ten ``verify_*.py`` scripts:

- ``VirtualDisplay`` / ``start_virtual_display``: an Xvfb screen plus ``xfwm4 --compositor=off``.
- ``launch_env``: the Proton environment with host Wayland/NVIDIA GLX variables stripped
  (Xvfb only offers Mesa GLX; a host ``__GLX_VENDOR_LIBRARY_NAME=nvidia`` hangs wined3d at
  the ``sys_configSum`` hardware re-detect).
- ``launch_command``: ``proton waitforexitandrun CoDWaW.exe +set ...``.
- ``StartupStallWatch`` + ``run_engine``: launch, poll ``console.log``, retry the transient
  Wine pre-``common.ff`` stall, and always tear the game down (``SIGTERM`` -> ``SIGKILL`` on
  the process group, then ``wineserver -k`` / ``-w``).
- ``DialogResponder``: declines the "Set Optimal Settings?" dialog (python-xlib or xdotool).
- ``EngineSession``: a long-lived windowed session (Xvfb >= 1600x900 so the decorated
  1280x720 window is not clipped) for bridge / XTest scenarios, holding a prefix lease.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from typing import Callable, Sequence

SCRIPT_DIR = Path(__file__).resolve().parent.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import build_mod  # noqa: E402
from waw_harness import lease as _lease  # noqa: E402
from waw_harness.logtail import FATAL_LOG_PATTERNS, LogTail  # noqa: E402

APPDATA_REL = Path("pfx/drive_c/users/steamuser/AppData/Local/Activision/CoDWaW")
FS_HOMEPATH = r"C:\users\steamuser\AppData\Local\Activision\CoDWaW"
DEFAULT_PLAYTEST_PREFIX = build_mod.DEFAULT_DEV_ROOT / "playtest"
DEFAULT_PROTON = Path(
    os.environ.get(
        "WAW_PROTON",
        build_mod.DEFAULT_STEAM_ROOT / "steamapps/common/Proton - Experimental/proton",
    )
)
# Host variables that must never reach Wine on the isolated Xvfb display.
STRIPPED_ENV_KEYS = ("WAYLAND_DISPLAY", "WAYLAND_SOCKET", "DESKTOP_STARTUP_ID", "__GLX_VENDOR_LIBRARY_NAME")
LEGACY_GEOMETRY = "1280x720x24"  # fullscreen verifiers (unchanged since #9)
WINDOWED_GEOMETRY = "1600x900x24"  # S2: decorated 1280x720 window fits with client origin (3, 58)
DEFAULT_R_MODE = "1280x720"
OPTIMAL_SETTINGS_TITLE = "Set Optimal Settings?"


def appdata_for(prefix: Path) -> Path:
    return Path(prefix) / APPDATA_REL


@contextmanager
def playtest_lease(prefix: Path, label: str):
    # SIGTERM must unwind the game/profile cleanup before releasing the lease.
    with build_mod._sigterm_as_exit(), _lease.prefix_lease(
        prefix, label=f"{label}:{build_mod.REPO_ROOT}", timeout_s=_lease.prefix_wait_s(),
        wait_message=f"Waiting for playtest prefix lease at {prefix}...",
    ) as held:
        yield held


def ensure_expected_build(dist: Path, appdata: Path, prefix: Path) -> dict | None:
    """Check the two boot artifacts under the caller's prefix lease and repair drift."""
    if not _lease.is_held(Path(prefix) / _lease.PREFIX_LEASE_NAME):
        raise RuntimeError(f"Checking installed artifacts requires the playtest prefix lease at {prefix}")
    names = ("mod.ff", f"{build_mod.MOD_NAME}.iwd")
    missing = [str(dist / name) for name in names if not (dist / name).is_file()]
    if missing:
        raise FileNotFoundError("Expected build is missing required artifacts: " + ", ".join(missing))
    deployed = appdata / "mods" / build_mod.MOD_NAME
    old_parts = [build_mod.sha256_file(deployed / name) if (deployed / name).is_file() else "missing" for name in names]
    new_parts = [build_mod.sha256_file(dist / name) for name in names]
    if old_parts == new_parts:
        return None
    build_mod.deploy_mod(dist, appdata, playtest_prefix=prefix)
    changed = next(i for i, (old, new) in enumerate(zip(old_parts, new_parts)) if old != new)
    print(f"Redeployed expected build: {names[changed]} ({old_parts[changed][:16]} -> {new_parts[changed][:16]})",
          flush=True)
    return {"old_sha256": ":".join(old_parts), "new_sha256": ":".join(new_parts), "artifacts": list(names)}


# --------------------------------------------------------------------------------------
# Virtual display
# --------------------------------------------------------------------------------------


def find_free_display(start: int = 110, end: int = 160) -> int:
    for display_num in range(start, end):
        socket_path = Path(f"/tmp/.X11-unix/X{display_num}")
        lock_path = Path(f"/tmp/.X{display_num}-lock")
        if not socket_path.exists() and not lock_path.exists():
            return display_num
    raise RuntimeError(f"No free X11 display found in :{start}-:{end - 1}")


def _xdg_parent() -> str | None:
    """/tmp is quota-limited on plebdev-ultra; prefer the dev root for xfwm4's config dir."""
    dev_tmp = build_mod.DEFAULT_DEV_ROOT / "harness-tmp"
    try:
        dev_tmp.mkdir(parents=True, exist_ok=True)
        return str(dev_tmp)
    except OSError:
        return None


def sanitized_env(base: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base is None else base)
    for key in STRIPPED_ENV_KEYS:
        env.pop(key, None)
    return env


def start_virtual_display(
    geometry: str = LEGACY_GEOMETRY,
) -> tuple[int, subprocess.Popen[bytes], subprocess.Popen[bytes], TemporaryDirectory[str]]:
    display_num = find_free_display()
    display_str = f":{display_num}"
    xdg_tmp = TemporaryDirectory(prefix="waw_smoke_xdg_", dir=_xdg_parent())

    xvfb = subprocess.Popen(
        ["Xvfb", display_str, "-screen", "0", geometry, "-nolisten", "tcp"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    socket_path = Path(f"/tmp/.X11-unix/X{display_num}")
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if xvfb.poll() is not None:
            xdg_tmp.cleanup()
            raise RuntimeError(f"Xvfb exited unexpectedly with code {xvfb.returncode}")
        if socket_path.exists():
            break
        time.sleep(0.1)
    else:
        xvfb.terminate()
        try:
            xvfb.wait(timeout=5)
        except subprocess.TimeoutExpired:
            xvfb.kill()
            xvfb.wait(timeout=5)
        xdg_tmp.cleanup()
        raise RuntimeError(f"Timed out waiting for Xvfb socket {socket_path}")

    wm_env = sanitized_env()
    wm_env["DISPLAY"] = display_str
    wm_env["XDG_SESSION_TYPE"] = "x11"
    wm_env["XDG_CONFIG_HOME"] = xdg_tmp.name
    try:
        xfwm = subprocess.Popen(
            ["xfwm4", "--compositor=off"],
            env=wm_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except BaseException:
        xvfb.terminate()
        try:
            xvfb.wait(timeout=5)
        except subprocess.TimeoutExpired:
            xvfb.kill()
            xvfb.wait(timeout=5)
        xdg_tmp.cleanup()
        raise
    time.sleep(0.6)
    return display_num, xvfb, xfwm, xdg_tmp


def stop_virtual_display(
    xvfb: subprocess.Popen[bytes],
    xfwm: subprocess.Popen[bytes],
    xdg_tmp: TemporaryDirectory[str],
) -> None:
    for proc in (xfwm, xvfb):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
    xdg_tmp.cleanup()


@dataclass
class VirtualDisplay:
    """Context-managed Xvfb + xfwm4 display."""

    geometry: str = LEGACY_GEOMETRY
    number: int = -1
    _handles: tuple | None = None

    @property
    def name(self) -> str:
        return f":{self.number}"

    @property
    def xdg_config_home(self) -> str:
        return self._handles[2].name if self._handles else ""

    @property
    def size(self) -> tuple[int, int]:
        w, h = self.geometry.split("x")[:2]
        return int(w), int(h)

    def start(self) -> "VirtualDisplay":
        if self._handles is None:
            num, xvfb, xfwm, xdg = start_virtual_display(self.geometry)
            self.number = num
            self._handles = (xvfb, xfwm, xdg)
        return self

    def stop(self) -> None:
        if self._handles is not None:
            handles, self._handles = self._handles, None
            stop_virtual_display(*handles)

    def __enter__(self) -> "VirtualDisplay":
        return self.start()

    def __exit__(self, *_exc) -> None:
        self.stop()


# --------------------------------------------------------------------------------------
# Launch
# --------------------------------------------------------------------------------------


def launch_env(
    *,
    steam_root: Path,
    prefix: Path,
    steam_game: Path,
    display_num: int,
    xdg_config_home: str,
    base: dict[str, str] | None = None,
) -> dict[str, str]:
    env = sanitized_env(base)
    env["STEAM_COMPAT_CLIENT_INSTALL_PATH"] = str(steam_root)
    env["STEAM_COMPAT_DATA_PATH"] = str(prefix)
    env["STEAM_COMPAT_INSTALL_PATH"] = str(steam_game)
    env["SteamAppId"] = "10090"
    env["SteamGameId"] = "10090"
    env["PROTON_USE_WINED3D"] = "1"
    # Rendering is Mesa GL on Xvfb, so no Vulkan driver is needed. Wine still loads every installed
    # one into the 32-bit game (the host NVIDIA driver costs ~500 MB of its 4 GB address space),
    # and a long run then dies in glBufferStorage (GL_OUT_OF_MEMORY, #147).
    env["VK_LOADER_DRIVERS_DISABLE"] = "*"
    env.setdefault("WINE_D3D_CONFIG", "VideoMemorySize=512")
    env["DISPLAY"] = f":{display_num}"
    env["XDG_SESSION_TYPE"] = "x11"
    env["XDG_CONFIG_HOME"] = xdg_config_home
    return env


def launch_command(
    *,
    proton: Path,
    steam_game: Path,
    map_name: str,
    dvars: Sequence[tuple[str, str]] = (),
    launch_cmd: str = "+map",
    fullscreen: bool = True,
    r_mode: str = DEFAULT_R_MODE,
    extra_args: Sequence[str] = (),
    stock: bool = False,
) -> list[str]:
    """``proton waitforexitandrun CoDWaW.exe`` with the canonical base dvars, then ``dvars``."""
    cmd = [
        str(proton),
        "waitforexitandrun",
        str(Path(steam_game) / "CoDWaW.exe"),
        "+set", "fs_homepath", FS_HOMEPATH,
        "+set", "fs_game", "" if stock else f"mods/{build_mod.MOD_NAME}",
        "+set", "logfile", "2",
        "+set", "r_fullscreen", "1" if fullscreen else "0",
        "+set", "r_mode", r_mode,
        "+set", "com_introPlayed", "1",
        "+set", "vid_xpos", "0",
        "+set", "vid_ypos", "0",
    ]
    for key, val in dvars:
        cmd.extend(["+set", str(key), str(val)])
    cmd.extend(extra_args)
    if launch_cmd:
        cmd.extend([launch_cmd, map_name])
    return cmd


def popen_game(cmd: Sequence[str], *, steam_game: Path, env: dict[str, str]) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        list(cmd),
        cwd=str(steam_game),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def terminate_process_group(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=5)


def kill_prefix_wineserver(proton: Path, playtest_prefix: Path) -> None:
    wineserver = Path(proton).parent / "files" / "bin" / "wineserver"
    pfx = Path(playtest_prefix) / "pfx"
    if wineserver.is_file() and pfx.is_dir():
        env = os.environ.copy()
        env["WINEPREFIX"] = str(pfx)
        for flag in ("-k", "-w"):
            try:
                subprocess.run(
                    [str(wineserver), flag],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    timeout=10,
                )
            except subprocess.TimeoutExpired:
                pass


@contextmanager
def guard_playtest_profile(appdata: Path, *, expected_profile: str | None = "WaveTest",
                           before_restore: Callable[[], None] | None = None):
    """Snapshot the active profile under the lease; restore bytes after Wine exits.

    Only the separately licensed LAN guest may use its own named profile.
    Preserve conventional trailing line endings, including their original bytes.
    """
    profiles = appdata / "players" / "profiles"
    active = profiles / "active.txt"

    def check_path(path: Path) -> None:
        if path.is_symlink() or not path.resolve().is_relative_to(appdata.resolve()):
            raise RuntimeError(f"Unsafe playtest profile path: {path}")

    check_path(active)
    try:
        original_active = active.read_bytes()
        name = original_active.rstrip(b"\r\n").decode("utf-8")
    except (OSError, UnicodeError) as exc:
        raise RuntimeError(f"Cannot read playtest profile {active}: {exc}") from exc
    if expected_profile is not None and name != expected_profile:
        raise RuntimeError(
            f"Refusing playtest launch: {active} selects {name!r}, expected {expected_profile!r}. "
            "Select the correct profile before retrying."
        )
    if not name or name in {".", ".."} or Path(name).name != name:
        raise RuntimeError(f"Invalid playtest profile {name!r} in {active}")
    config = profiles / name / "config.cfg"
    check_path(config)
    if not config.parent.is_dir() or not config.is_file():
        raise RuntimeError(f"Refusing playtest launch: missing initialized profile {config}")
    originals = {active: original_active, config: config.read_bytes()}

    try:
        yield
    finally:
        for path in originals:
            check_path(path)
        changed = {path: original for path, original in originals.items()
                   if not path.is_file() or path.read_bytes() != original}
        try:
            if changed and before_restore is not None:
                before_restore()
        finally:
            for path, original in changed.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as scratch:
                    scratch_path = Path(scratch.name)
                    try:
                        scratch.write(original)
                        scratch.close()
                        scratch_path.replace(path)
                    finally:
                        scratch_path.unlink(missing_ok=True)
            for path in changed:
                print(f"Restored playtest profile: {path}", file=sys.stderr, flush=True)


@contextmanager
def guarded_game(cmd: Sequence[str], *, steam_game: Path, env: dict[str, str],
                 appdata: Path, proton: Path, prefix: Path,
                 expected_profile: str | None = "WaveTest", profile_managed_externally: bool = False,
                 before_launch: Callable[[], None] | None = None,
                 before_restore: Callable[[], None] | None = None):
    """The shared process lifetime: preflight, launch, tear down Wine, restore profile."""
    profile_cm = (nullcontext() if profile_managed_externally else
                  guard_playtest_profile(appdata, expected_profile=expected_profile,
                                         before_restore=before_restore))
    with profile_cm:
        if before_launch is not None:
            before_launch()
        proc = None
        try:
            proc = popen_game(cmd, steam_game=steam_game, env=env)
            yield proc
        finally:
            try:
                if proc is not None:
                    terminate_process_group(proc)
            finally:
                kill_prefix_wineserver(proton, prefix)
                time.sleep(0.5)
                (appdata / "__CoDWaW").unlink(missing_ok=True)


def read_console_logs(appdata: Path) -> tuple[str, Path | None]:
    candidates = [
        appdata / "mods" / build_mod.MOD_NAME / "console.log",
        appdata / "main" / "console.log",
    ]
    existing = [p for p in candidates if p.is_file() and p.stat().st_size > 0]
    if not existing:
        return "", None
    latest = max(existing, key=lambda p: p.stat().st_mtime)
    return latest.read_text(encoding="latin1", errors="replace"), latest


def clear_previous_run_state(appdata: Path) -> None:
    # Remove WaW's crash-recovery sentinel so the "Run in Safe Mode?" modal never triggers.
    (appdata / "__CoDWaW").unlink(missing_ok=True)
    for rel in (f"mods/{build_mod.MOD_NAME}/console.log", "main/console.log"):
        (appdata / rel).unlink(missing_ok=True)


# --------------------------------------------------------------------------------------
# 32-bit address space (#147)
# --------------------------------------------------------------------------------------

ADDRESS_SPACE_LOW = 0x10000
ADDRESS_SPACE_HIGH = 0x100000000
# WaW allocates vertex buffers of ~9 MB per map; below this a map load is expected to die.
EXHAUSTED_BLOCK_MB = 16


def parse_free_address_space(maps_text: str) -> tuple[int, int]:
    """``(total_free, largest_free_block)`` bytes below 4 GiB, from ``/proc/<pid>/maps`` text."""
    free = largest = 0
    previous = ADDRESS_SPACE_LOW
    for line in maps_text.splitlines():
        try:
            start, end = (int(part, 16) for part in line.split(None, 1)[0].split("-"))
        except (IndexError, ValueError):
            continue
        if start >= ADDRESS_SPACE_HIGH:
            break
        gap = max(0, start - previous)
        free += gap
        largest = max(largest, gap)
        previous = max(previous, end)
    gap = max(0, ADDRESS_SPACE_HIGH - previous)
    return free + gap, max(largest, gap)


def largest_free_block_mb(prefix: Path) -> int | None:
    """Largest free block (MB) of the CoDWaW.exe running in ``prefix``; None when not found."""
    # Not STEAM_COMPAT_DATA_PATH: the running Steam client rewrites that to its own prefix.
    marker = f"WINEPREFIX={Path(prefix) / 'pfx'}".encode()
    for comm in Path("/proc").glob("[0-9]*/comm"):
        try:
            if not comm.read_text().startswith("CoDWaW"):
                continue
            environ = (comm.parent / "environ").read_bytes().split(b"\0")
            if marker not in (entry.rstrip(b"/") for entry in environ):
                continue
            maps = (comm.parent / "maps").read_text()
        except OSError:
            continue
        if maps:
            return parse_free_address_space(maps)[1] >> 20
    return None


class StartupStallWatch:
    """Spots the transient Wine boot hangs before common.ff loads.

    The console log stops growing either right after the hardware re-detect
    (``dvar set sys_configSum``) or at ``Waiting for $init to finish.`` with no
    ``end $init``. ``init_seen_s`` additionally flags a ``$init`` wait that has been
    visible that long even while unrelated lines still trickle in. Callers restart the
    game when ``stalled`` returns True.
    """

    def __init__(self, t0: float, quiet_s: float = 12.0, init_seen_s: float | None = None) -> None:
        self.quiet_s = quiet_s
        self.init_seen_s = init_seen_s
        self.last_len = 0
        self.last_growth_at = t0
        self.init_seen_at: float | None = None

    def stalled(self, log_text: str, now: float) -> bool:
        if "Loading fastfile 'common'" in log_text:
            return False
        waiting_init = "Waiting for $init to finish." in log_text and "end $init" not in log_text
        if waiting_init and self.init_seen_s is not None:
            if self.init_seen_at is None:
                self.init_seen_at = now
            elif now - self.init_seen_at >= self.init_seen_s:
                return True
        if len(log_text) != self.last_len:
            self.last_len = len(log_text)
            self.last_growth_at = now
            return False
        return (
            self.last_len > 0
            and ("sys_configSum" in log_text or waiting_init)
            and now - self.last_growth_at >= self.quiet_s
        )


@dataclass
class EngineRun:
    """Outcome of ``run_engine``."""

    log_text: str
    completed: bool
    timed_out: bool
    fatal: bool
    exited: bool
    attempts: int
    stall_retries: int
    duration_s: float
    exit_code: int | None = None
    min_free_block_mb: int | None = None


def describe_engine_exit(run: EngineRun) -> str:
    """One error line for a game that exited before ``done``; empty when it did not."""
    if not run.exited or run.completed:
        return ""
    loads = re.findall(r"Loading fastfile '([A-Za-z0-9_]+)_load'", run.log_text)
    where = f" in or after map load {len(loads)} ({loads[-1]})" if loads else " before any map load"
    text = f"CoDWaW.exe exited with code {run.exit_code}{where} after {run.duration_s:.1f}s"
    if run.min_free_block_mb is not None:
        text += f"; largest free 32-bit address space block fell to {run.min_free_block_mb} MB"
        if run.min_free_block_mb < EXHAUSTED_BLOCK_MB:
            text += " (exhausted: the next large buffer allocation fails, see #147)"
    return text


def run_engine(
    cmd: Sequence[str],
    *,
    env: dict[str, str],
    steam_game: Path,
    appdata: Path,
    proton: Path,
    prefix: Path,
    timeout_s: float,
    done: Callable[[str], bool],
    expected_dist: Path,
    settle_s: float = 0.0,
    on_log: Callable[[str, float], None] | None = None,
    on_attempt: Callable[[int], None] | None = None,
    max_attempts: int = 2,
    poll_s: float = 0.4,
    total_budget: bool = False,
    take_lease: bool = True,
) -> EngineRun:
    """Launch, poll console.log until ``done`` (+``settle_s``), fatal, exit, or timeout.

    A transient pre-``common.ff`` Wine stall restarts the game (up to ``max_attempts``
    launches). ``total_budget`` makes ``timeout_s`` span every attempt instead of each one.
    ``on_log(text, elapsed)`` runs whenever the log grows. The game process group and the
    prefix's wineserver are always torn down, and the crash sentinel is removed. Each
    launch checks the artifacts in ``expected_dist`` while holding the prefix lease.
    """
    lease_cm = playtest_lease(prefix, "run_engine") if take_lease else nullcontext()
    with build_mod._sigterm_as_exit(), lease_cm:
        t0 = time.monotonic()
        log_text = ""
        timed_out = completed = fatal = exited = False
        exit_code: int | None = None
        min_free_block_mb: int | None = None
        attempt = 0
        stall_retries = 0
        while True:
            attempt += 1
            ensure_expected_build(expected_dist, appdata, prefix)
            clear_previous_run_state(appdata)
            if on_attempt is not None:
                on_attempt(attempt)
            attempt_t0 = time.monotonic()
            budget_t0 = t0 if total_budget else attempt_t0
            stall_watch = StartupStallWatch(attempt_t0, init_seen_s=10.0)
            log_text = ""
            timed_out = completed = fatal = exited = False
            stall = False
            done_at: float | None = None
            last_len = 0
            exit_code = min_free_block_mb = None
            next_space_sample = attempt_t0
            with guarded_game(cmd, steam_game=steam_game, env=env, appdata=appdata,
                              proton=proton, prefix=prefix) as proc:
                while True:
                    now = time.monotonic()
                    if now >= next_space_sample:
                        next_space_sample = now + 1.0
                        block = largest_free_block_mb(prefix)
                        if block is not None:
                            min_free_block_mb = block if min_free_block_mb is None else min(min_free_block_mb, block)
                    log_text, _ = read_console_logs(appdata)
                    if len(log_text) != last_len:
                        last_len = len(log_text)
                        if on_log is not None:
                            on_log(log_text, now - attempt_t0)
                    if any(pat.search(log_text) for _, pat in FATAL_LOG_PATTERNS):
                        fatal = True
                        break
                    if attempt < max_attempts and stall_watch.stalled(log_text, now):
                        print("    [WARN] Transient Wine early startup stall detected; retrying...", flush=True)
                        stall = True
                        break
                    if done(log_text):
                        if done_at is None:
                            done_at = now
                        if now - done_at >= settle_s:
                            completed = True
                            log_text, _ = read_console_logs(appdata)
                            break
                    if proc.poll() is not None:
                        time.sleep(0.3)
                        log_text, _ = read_console_logs(appdata)
                        exited = True
                        exit_code = proc.returncode
                        completed = done(log_text)
                        break
                    if now - budget_t0 >= timeout_s:
                        timed_out = True
                        break
                    time.sleep(poll_s)
            final_log, _ = read_console_logs(appdata)
            if len(final_log) >= len(log_text):
                log_text = final_log
            if not stall:
                break
            stall_retries += 1
            if total_budget and time.monotonic() - t0 >= timeout_s:
                timed_out = True
                break
        return EngineRun(
            log_text=log_text,
            completed=completed,
            timed_out=timed_out,
            fatal=fatal,
            exited=exited,
            attempts=attempt,
            stall_retries=stall_retries,
            duration_s=time.monotonic() - t0,
            exit_code=exit_code,
            min_free_block_mb=min_free_block_mb,
        )


def save_log(log_dir: Path, filename: str, text: str) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / filename
    path.write_text(text, encoding="utf-8", errors="replace")
    return path


class EventPrinter:
    """``on_log`` callback that prints newly parsed events once (resets per launch attempt)."""

    def __init__(self, parse: Callable[[str], list], prefix: str = "    ") -> None:
        self.parse = parse
        self.prefix = prefix
        self.count = 0

    def reset(self, _attempt: int = 0) -> None:
        self.count = 0

    def __call__(self, log_text: str, elapsed: float) -> None:
        parsed = self.parse(log_text)
        for event in parsed[self.count:]:
            print(f"{self.prefix}[{elapsed:5.1f}s] {event.raw}", flush=True)
        self.count = max(self.count, len(parsed))


# --------------------------------------------------------------------------------------
# Startup dialog responder
# --------------------------------------------------------------------------------------


def require_dialog_responder() -> str:
    """Return the available X11 responder backend or raise an actionable dependency error."""
    if shutil.which("xdotool") is not None:
        return "xdotool"
    if importlib.util.find_spec("Xlib") is not None:
        return "xlib"
    raise RuntimeError(
        "Missing X11 startup-dialog responder: install python-xlib or xdotool so "
        "'Set Optimal Settings?' cannot hang headless runs."
    )


def dismiss_optimal_settings(display_name: str, stop: Event) -> None:
    """Decline the optional hardware-settings dialog on the isolated X11 display."""
    if shutil.which("xdotool") is not None:
        env = dict(os.environ, DISPLAY=display_name)
        while not stop.is_set():
            try:
                res = subprocess.run(
                    ["xdotool", "search", "--onlyvisible", "--name", "^Set Optimal Settings\\?$"],
                    env=env, capture_output=True, text=True, timeout=2, check=False,
                )
                for wid in res.stdout.split():
                    subprocess.run(
                        ["xdotool", "windowfocus", "--sync", wid, "key", "Alt+n"],
                        env=env, capture_output=True, timeout=2, check=False,
                    )
            except (OSError, subprocess.SubprocessError):
                pass
            stop.wait(0.25)
        return

    try:
        from Xlib import X, XK, display, error
        from Xlib.ext import xtest
    except ImportError as exc:
        raise RuntimeError(
            "Missing X11 startup-dialog responder: install python-xlib or xdotool so "
            "'Set Optimal Settings?' cannot hang headless runs."
        ) from exc

    try:
        connection = display.Display(display_name)
    except (OSError, error.DisplayError):
        return

    try:
        if not connection.has_extension("XTEST"):
            return
        root = connection.screen().root
        net_name = connection.intern_atom("_NET_WM_NAME")
        utf8 = connection.intern_atom("UTF8_STRING")
        while not stop.is_set():
            for frame in root.query_tree().children:
                try:
                    for window in [frame, *frame.query_tree().children]:
                        if window.get_attributes().map_state != X.IsViewable:
                            continue
                        title = window.get_wm_name()
                        if not title:
                            prop = window.get_full_property(net_name, utf8)
                            if prop is not None:
                                title = prop.value.decode("utf-8", errors="replace")
                        if title != OPTIMAL_SETTINGS_TITLE:
                            continue
                        window.set_input_focus(X.RevertToParent, X.CurrentTime)
                        # Alt+N selects No and preserves the requested capture resolution.
                        alt = connection.keysym_to_keycode(XK.string_to_keysym("Alt_L"))
                        no = connection.keysym_to_keycode(XK.string_to_keysym("n"))
                        for action, key in (
                            (X.KeyPress, alt), (X.KeyPress, no), (X.KeyRelease, no), (X.KeyRelease, alt),
                        ):
                            xtest.fake_input(connection, action, key)
                        connection.sync()
                except error.BadWindow:
                    # Wine and xfwm can destroy startup windows between queries.
                    continue
            stop.wait(0.25)
    except (OSError, error.XError, error.DisplayError):
        pass
    finally:
        connection.close()


class DialogResponder:
    """Background thread running ``dismiss_optimal_settings`` until ``stop()``."""

    def __init__(self, display_name: str) -> None:
        self._stop = Event()
        self._thread = Thread(target=dismiss_optimal_settings, args=(display_name, self._stop), daemon=True)

    def start(self) -> "DialogResponder":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread.ident is not None:
            self._thread.join(timeout=2)

    def __enter__(self) -> "DialogResponder":
        return self.start()

    def __exit__(self, *_exc) -> None:
        self.stop()


# --------------------------------------------------------------------------------------
# Long-lived session for bridge / XTest scenarios
# --------------------------------------------------------------------------------------


class SessionError(RuntimeError):
    pass


@dataclass
class EngineSession:
    """One windowed CoDWaW.exe on its own Xvfb display, owned for a group of scenarios.

    ``role`` labels the client ("host" today; TH-T5 adds a LAN peer). ``display`` reuses an
    already-running ``VirtualDisplay``; by default the session starts its own
    ``WINDOWED_GEOMETRY`` screen. Entering the session takes the prefix lease; ``close``
    stops the game, tears down the wineserver, the dialog responder, and the display.
    """

    role: str = "host"
    prefix: Path = DEFAULT_PLAYTEST_PREFIX
    display: VirtualDisplay | None = None
    proton: Path = DEFAULT_PROTON
    steam_root: Path = build_mod.DEFAULT_STEAM_ROOT
    steam_game: Path = build_mod.DEFAULT_STEAM_GAME
    geometry: str = WINDOWED_GEOMETRY
    r_mode: str = DEFAULT_R_MODE
    fullscreen: bool = False
    max_attempts: int = 3
    # Recorder alone stages and restores its audited offline profile under this lease.
    profile_managed_externally: bool = False
    tail: LogTail = field(init=False)
    proc: subprocess.Popen[bytes] | None = field(default=None, init=False)
    map_name: str = field(default="", init=False)
    launch_count: int = field(default=0, init=False)
    build_redeploy: dict | None = field(default=None, init=False)
    _owns_display: bool = field(default=False, init=False)
    _responder: DialogResponder | None = field(default=None, init=False)
    _lease_cm: object | None = field(default=None, init=False)
    _game_cm: object | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        self.prefix = Path(self.prefix)
        self.tail = LogTail(self.appdata, build_mod.MOD_NAME)

    @property
    def appdata(self) -> Path:
        return appdata_for(self.prefix)

    @property
    def display_name(self) -> str:
        if self.display is None:
            raise SessionError("EngineSession display not started")
        return self.display.name

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    @property
    def owns_prefix(self) -> bool:
        return self._lease_cm is not None

    def open(self) -> "EngineSession":
        if not self.appdata.is_dir():
            raise SessionError(f"Playtest AppData folder missing: {self.appdata}")
        if not Path(self.proton).is_file():
            raise SessionError(f"Proton launcher not found: {self.proton}")
        if not self.owns_prefix:
            cm = playtest_lease(self.prefix, f"EngineSession:{self.role}")
            cm.__enter__()
            self._lease_cm = cm
        try:
            if self.display is None:
                self.display = VirtualDisplay(self.geometry)
                self._owns_display = True
            self.display.start()
            if self._responder is None:
                try:
                    require_dialog_responder()
                    self._responder = DialogResponder(self.display.name).start()
                except RuntimeError:
                    self._responder = None
        except BaseException:
            self.close()
            raise
        return self

    def launch(
        self,
        map_name: str,
        dvars: Sequence[tuple[str, str]] = (),
        *,
        ready: Callable[[LogTail], object],
        expected_dist: Path | None,
        launch_cmd: str = "+devmap",
        extra_args: Sequence[str] = (),
        timeout_s: float = 120.0,
        before_launch: Callable[[], None] | None = None,
        launch_audit: object | None = None,
    ) -> object:
        """Boot and wait for ``ready(tail)``. Pass no expected build to launch stock WaW."""
        self.open()
        cmd = launch_command(
            proton=self.proton, steam_game=self.steam_game, map_name=map_name, dvars=dvars,
            launch_cmd=launch_cmd, fullscreen=self.fullscreen, r_mode=self.r_mode, extra_args=extra_args,
            stock=expected_dist is None,
        )
        env = launch_env(
            steam_root=self.steam_root, prefix=self.prefix, steam_game=self.steam_game,
            display_num=self.display.number, xdg_config_home=self.display.xdg_config_home,
        )
        last_error = "not launched"
        self.build_redeploy = None
        for attempt in range(1, self.max_attempts + 1):
            self.stop_game()
            if expected_dist is not None:
                repair = ensure_expected_build(expected_dist, self.appdata, self.prefix)
                if repair is not None:
                    self.build_redeploy = repair
            clear_previous_run_state(self.appdata)

            def preflight() -> None:
                if before_launch is not None:
                    before_launch()
                self.tail.reset()
                self.map_name = map_name
                self.launch_count += 1
                if launch_audit is not None:
                    launch_audit.argv(cmd, attempt=attempt)

            def audit_before_restore() -> None:
                # Restoration must not hide a contaminated shutdown config from Player Bot.
                if launch_audit is not None:
                    from waw_harness import bridge, playerbot
                    try:
                        launch_audit.config(self.appdata, self.appdata / "main" / bridge.BINDS_CFG_NAME, final=True)
                    except playerbot.IntegrityError:
                        pass  # The audit already recorded the rejection.

            cm = guarded_game(
                cmd, steam_game=self.steam_game, env=env, appdata=self.appdata,
                proton=self.proton, prefix=self.prefix,
                expected_profile=None if self.role == "guest" else "WaveTest",
                profile_managed_externally=self.profile_managed_externally,
                before_launch=preflight, before_restore=audit_before_restore,
            )
            self.proc = cm.__enter__()
            self._game_cm = cm
            t0 = time.monotonic()
            stall_watch = StartupStallWatch(t0, init_seen_s=10.0)
            while True:
                now = time.monotonic()
                self.tail.poll()
                value = ready(self.tail)
                if value:
                    return value
                if self.tail.fatal:
                    err = self.tail.fatal[0][1]
                    self.stop_game()
                    raise SessionError(f"Fatal engine error during boot: {err}")
                if not self.alive():
                    last_error = "CoDWaW.exe exited during boot"
                    break
                if attempt < self.max_attempts and stall_watch.stalled(self.tail.text, now):
                    print("    [WARN] Transient Wine early startup stall detected; relaunching...", flush=True)
                    last_error = "startup stall"
                    break
                if now - t0 >= timeout_s:
                    self.stop_game()
                    raise SessionError(f"Timed out after {timeout_s:.0f}s booting {map_name}")
                time.sleep(0.1)
            if launch_audit is not None:
                self.stop_game()  # include final log writes before resetting for a retry
                launch_audit.startup_retry(self.tail, attempt, last_error)
        self.stop_game()
        raise SessionError(f"Could not boot {map_name}: {last_error}")

    def stop_game(self) -> None:
        if self._game_cm is not None:
            cm, self._game_cm = self._game_cm, None
            self.proc = None
            try:
                cm.__exit__(None, None, None)
            finally:
                self.tail.poll()

    def close(self) -> None:
        try:
            self.stop_game()
        finally:
            try:
                if self._responder is not None:
                    resp, self._responder = self._responder, None
                    resp.stop()
            finally:
                try:
                    if self._owns_display and self.display is not None:
                        disp, self.display, self._owns_display = self.display, None, False
                        disp.stop()
                finally:
                    if self._lease_cm is not None:
                        cm, self._lease_cm = self._lease_cm, None
                        cm.__exit__(None, None, None)

    def __enter__(self) -> "EngineSession":
        return self.open()

    def __exit__(self, *_exc) -> None:
        self.close()


def make_temp_dir(prefix: str) -> Path:
    """Scratch directory under the dev root (``/tmp`` is quota-limited on plebdev-ultra)."""
    parent = _xdg_parent()
    return Path(tempfile.mkdtemp(prefix=prefix, dir=parent))
