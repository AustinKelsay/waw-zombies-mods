"""Reentrant ``fcntl.flock`` leases for the shared linker workspace and playtest prefixes.

Two harness processes must never link into the same ``tools_root/mods/waw_gauntlet`` stage
or boot the same Wine prefix at once. Each lease is an exclusive ``flock`` on a small lock
file. Leases are reentrant inside one process (a verifier holding a prefix lease can call a
helper that takes it again), because ``flock`` on a second descriptor of the same file
would otherwise deadlock the process against itself.
"""

from __future__ import annotations

import fcntl
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

PREFIX_LEASE_NAME = ".waw_harness.lease"
LINKER_LEASE_NAME = ".waw_harness_linker.lease"


class LeaseBusy(RuntimeError):
    """Another process holds the lease."""


_HELD: dict[str, list] = {}  # resolved path -> [fd, depth]
_HELD_LOCK = threading.Lock()


def _holder_info(path: Path) -> str:
    try:
        return path.read_text(encoding="ascii", errors="replace").strip() or "unknown holder"
    except OSError:
        return "unknown holder"


def _acquire(path: Path, label: str, timeout_s: float | None, poll_s: float, wait_message: str | None = None) -> None:
    key = str(path.resolve())
    with _HELD_LOCK:
        held = _HELD.get(key)
        if held is not None:
            held[1] += 1
            return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    deadline = None if timeout_s is None else time.monotonic() + timeout_s
    waiting_reported = False
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if wait_message and not waiting_reported:
                    print(wait_message, flush=True)
                    waiting_reported = True
                if deadline is not None and time.monotonic() >= deadline:
                    raise LeaseBusy(f"Lease {path} is held by {_holder_info(path)}") from None
                time.sleep(poll_s)
        os.ftruncate(fd, 0)
        os.write(fd, f"pid={os.getpid()} label={label}\n".encode("ascii", "replace"))
    except BaseException:
        os.close(fd)
        raise
    with _HELD_LOCK:
        _HELD[key] = [fd, 1]


def _release(path: Path) -> None:
    key = str(path.resolve())
    with _HELD_LOCK:
        held = _HELD.get(key)
        if held is None:
            return
        held[1] -= 1
        if held[1] > 0:
            return
        del _HELD[key]
    fd = held[0]
    try:
        os.ftruncate(fd, 0)
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


@contextmanager
def lease(
    path: Path, *, label: str = "", timeout_s: float | None = 0.0, poll_s: float = 0.25,
    wait_message: str | None = None,
) -> Iterator[Path]:
    """Hold an exclusive lease on ``path`` (a lock file) for the ``with`` body.

    ``timeout_s=0`` fails fast with ``LeaseBusy``; ``None`` waits forever.
    """
    _acquire(Path(path), label, timeout_s, poll_s, wait_message)
    try:
        yield Path(path)
    finally:
        _release(Path(path))


def is_held(path: Path) -> bool:
    """True when this process currently holds ``path``."""
    with _HELD_LOCK:
        return str(Path(path).resolve()) in _HELD


def prefix_wait_s(env: dict | None = None) -> float:
    """How long a session waits for a prefix another worktree is using (``WAW_PREFIX_LEASE_WAIT_S``, default 30 min).

    Waiting is safe: the kernel drops a dead holder's ``flock``, so a busy lease always has a live owner.
    """
    raw = (os.environ if env is None else env).get("WAW_PREFIX_LEASE_WAIT_S", "")
    try:
        return max(0.0, float(raw)) if raw else 1800.0
    except ValueError:
        return 1800.0


def prefix_lease(
    prefix: Path, *, label: str = "playtest", timeout_s: float | None = 0.0,
    wait_message: str | None = None,
):
    """Lease on one Proton prefix (``STEAM_COMPAT_DATA_PATH``)."""
    return lease(Path(prefix) / PREFIX_LEASE_NAME, label=label, timeout_s=timeout_s, wait_message=wait_message)


def linker_lease(tools_root: Path, *, label: str = "build", timeout_s: float | None = None):
    """Lease on the shared linker workspace (``tools_root``: raw/, mods/waw_gauntlet stage, zone_source)."""
    return lease(Path(tools_root) / LINKER_LEASE_NAME, label=label, timeout_s=timeout_s)
