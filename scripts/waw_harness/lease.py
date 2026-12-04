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
from contextlib import contextmanager, nullcontext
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


def _try_lock(fd: int) -> bool:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


@contextmanager
def _queue_guard(directory: Path):
    # Serialize ticket creation and admission using the directory's stable inode.
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _tickets(directory: Path) -> list[Path]:
    return sorted(directory.glob("*.ticket"), key=lambda p: int(p.stem))


@contextmanager
def _queued_lock(path: Path):
    directory = path.with_name(path.name + ".queue")
    directory.mkdir(exist_ok=True)
    with _queue_guard(directory):
        tickets = _tickets(directory)
        number = int(tickets[-1].stem) + 1 if tickets else 0
        ticket = directory / f"{number}.ticket"
        ticket_fd = os.open(ticket, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            fcntl.flock(ticket_fd, fcntl.LOCK_EX)
        except BaseException:
            os.close(ticket_fd)
            ticket.unlink(missing_ok=True)
            raise

    def try_lock(fd: int) -> bool:
        with _queue_guard(directory):
            for head in _tickets(directory):
                if head == ticket:
                    return _try_lock(fd)
                # A crashed waiter leaves an unlocked ticket. The kernel owns liveness.
                with head.open("rb") as earlier:
                    if not _try_lock(earlier.fileno()):
                        return False
                    head.unlink()
            raise RuntimeError(f"Lost prefix lease ticket {ticket}")

    try:
        yield try_lock
    finally:
        try:
            with _queue_guard(directory):
                ticket.unlink(missing_ok=True)
        finally:
            os.close(ticket_fd)


def _acquire(
    path: Path, label: str, timeout_s: float | None, poll_s: float, wait_message: str | None,
    *, queued: bool,
) -> None:
    path = path.resolve()
    key = str(path)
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
        with _queued_lock(path) if queued else nullcontext(_try_lock) as try_lock:
            while not try_lock(fd):
                if wait_message and not waiting_reported:
                    print(wait_message, flush=True)
                    waiting_reported = True
                remaining = poll_s if deadline is None else deadline - time.monotonic()
                if remaining <= 0:
                    raise LeaseBusy(f"Lease {path} is held by {_holder_info(path)}") from None
                time.sleep(min(poll_s, remaining))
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
    wait_message: str | None = None, queued: bool = False,
) -> Iterator[Path]:
    """Hold an exclusive lease on ``path`` (a lock file) for the ``with`` body.

    ``timeout_s=0`` fails fast with ``LeaseBusy``; ``None`` waits forever.
    """
    _acquire(Path(path), label, timeout_s, poll_s, wait_message, queued=queued)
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

    The kernel drops a dead holder's lease and a dead waiter's ticket lock.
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
    return lease(Path(prefix) / PREFIX_LEASE_NAME, label=label, timeout_s=timeout_s,
                 wait_message=wait_message, queued=True)


def linker_lease(tools_root: Path, *, label: str = "build", timeout_s: float | None = None):
    """Lease on the shared linker workspace (``tools_root``: raw/, mods/waw_gauntlet stage, zone_source)."""
    return lease(Path(tools_root) / LINKER_LEASE_NAME, label=label, timeout_s=timeout_s)
