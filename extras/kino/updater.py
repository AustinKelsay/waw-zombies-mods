"""Download verified release assets and swap only launcher-owned paths."""
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
import hashlib
from http.client import HTTPConnection, HTTPSConnection, IncompleteRead
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory, mkdtemp
from types import ModuleType
from urllib.parse import urljoin, urlsplit
from zipfile import BadZipFile, ZipFile
import zlib

if __package__:
    from . import build
else:
    import build

version = build.version_tuple
GITHUB_HOSTS = {"api.github.com", "github.com", "objects.githubusercontent.com",
                "release-assets.githubusercontent.com", "github-releases.githubusercontent.com"}
LATEST = "https://api.github.com/repos/AustinKelsay/waw-zombies-mods/releases/latest"
MIB = 1024 * 1024
LIMIT = 128 * MIB
KIT_FILES = ("README.md", "play.py", "build.py", "coop.py", "play.cmd", "Setup Kino.cmd",
             "Play WaW Zombies (Solo).cmd", "Host Kino Co-op.cmd", "Join Kino Co-op.cmd",
             "gui.py", "updater.py", "steam_sync.py", "run_history.py", "ui/index.html", "WaW-Zombies.cmd")


class UpdateError(RuntimeError):
    """Fixed, player-facing messages. Do not include paths, URLs or remote text."""


def endpoint(url, *, allow_loopback_http=False):
    if not isinstance(url, str) or re.search(r"[\x00-\x20\\]", url):
        raise ValueError("Invalid URL")
    parts = urlsplit(url)
    github = parts.scheme == "https" and parts.hostname in GITHUB_HOSTS and parts.port in (None, 443)
    local = allow_loopback_http and parts.scheme == "http" and parts.hostname in ("127.0.0.1", "::1", "localhost")
    if parts.username is not None or parts.fragment or not (github or local):
        raise ValueError("Expected a GitHub release URL")
    return parts


def download(url, limit, expected=None, *, metadata=False, allow_loopback_http=False):
    # Handle redirects here so each hop is checked before connecting or reading a body.
    for _ in range(6):
        parts = endpoint(url, allow_loopback_http=allow_loopback_http)
        connection = HTTPSConnection if parts.scheme == "https" else HTTPConnection
        host = "127.0.0.1" if parts.hostname == "localhost" else parts.hostname
        conn = connection(host, parts.port, timeout=15)
        try:
            path = parts.path or "/"
            conn.request("GET", path + ("?" + parts.query if parts.query else ""),
                         headers={"User-Agent": "WaW-Zombies/" + build.VERSION})
            reply = conn.getresponse()
            if reply.status in (301, 302, 303, 307, 308):
                locations = reply.headers.get_all("Location", [])
                if len(locations) != 1 or not locations[0]:
                    raise ValueError("Invalid redirect")
                url = urljoin(url, locations[0])
                if parts.scheme == "https":
                    allow_loopback_http = False
                continue
            lengths = reply.headers.get_all("Content-Length", [])
            encodings = reply.headers.get_all("Transfer-Encoding", [])
            # GitHub's JSON API may use chunked transfer. Assets require a declared size.
            if metadata and not lengths and encodings == ["chunked"]:
                length = None
            elif not encodings and len(lengths) == 1 and re.fullmatch("[0-9]{1,10}", lengths[0]):
                length = int(lengths[0])
                if not 0 < length <= limit or expected is not None and length != expected:
                    raise ValueError("Unexpected download size")
            else:
                raise ValueError("Invalid Content-Length")
            if reply.status != 200 or reply.headers.get("Content-Encoding", "identity") != "identity":
                raise ValueError("Invalid release response")
            data = reply.read(limit + 1)
            if len(data) > limit or length is not None and len(data) != length:
                raise ValueError("Incomplete or oversized download")
            return data
        except IncompleteRead as exc:
            raise ValueError("Incomplete download") from exc
        finally:
            conn.close()
    raise ValueError("Redirect limit exceeded")


@dataclass(frozen=True)
class Release:
    version: str
    notes: str
    available: bool
    windows: bool
    name: str
    url: str
    sums: str
    size: int | None
    allow_loopback_http: bool = False


def check(url=LATEST, *, windows=os.name == "nt", current=build.VERSION):
    # Only an explicit loopback metadata URL selects fixture mode.
    local = endpoint(url, allow_loopback_http=True).scheme == "http"
    info = json.loads(download(url, MIB, metadata=True, allow_loopback_http=local))
    tag = info["tag_name"]
    if not isinstance(tag, str) or not tag.startswith("v") or info.get("draft") or info.get("prerelease"):
        raise ValueError("Expected a stable release")
    latest = tag[1:]
    available = version(latest) > version(current)
    name = f"WaW-Zombies-{latest}-Kino-Windows-Kit.zip" if windows else "waw_gauntlet.zip"

    def asset(key):
        matches = [a for a in info["assets"] if a["name"] == key]
        if len(matches) != 1:
            raise ValueError("Missing or ambiguous release asset")
        item = matches[0]
        endpoint(item["browser_download_url"], allow_loopback_http=local)
        return item

    binary = asset(name)
    size = binary.get("size")
    if size is not None and (type(size) is not int or not 0 < size <= LIMIT):
        raise ValueError("Invalid asset size")
    notes = info.get("body") or ""
    if not isinstance(notes, str):
        raise ValueError("Invalid release notes")
    return Release(latest, notes[:3000], available, windows, name,
                   binary["browser_download_url"], asset("SHA256SUMS.txt")["browser_download_url"], size, local)


def verified_asset(release):
    sums = download(release.sums, 128 * 1024, allow_loopback_http=release.allow_loopback_http).decode("utf-8-sig")
    matches = re.findall(r"^([a-fA-F0-9]{64})[ \t]+\*?(?:\./)?" + re.escape(release.name) + r"\r?$", sums, re.M)
    if len(matches) != 1:
        raise UpdateError("Missing or ambiguous SHA-256. Check the release and retry.")
    data = download(release.url, LIMIT, release.size, allow_loopback_http=release.allow_loopback_http)
    if hashlib.sha256(data).hexdigest() != matches[0].lower():
        raise UpdateError("SHA-256 mismatch. Nothing was installed.")
    return data


def plain(path, *, directory=True):
    """Check all ancestors, including junctions on Windows Python 3.11."""
    protected = {"..", "compatdata", "kinodertoten_updated", "sessions", "players"}
    if protected.intersection(part.casefold() for part in path.parts):
        raise ValueError("Invalid destination")
    for parent in (*reversed(path.parents), path):
        try:
            info = parent.lstat()
        except FileNotFoundError:
            return False
        if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Linked destination")
        if directory or parent != path:
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError("Invalid destination directory")
        elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Linked destination file")
    return True


@contextmanager
def lock(root):
    path = root / ".kino.lock"
    plain(path, directory=False)
    with file_lock(path):
        yield


@contextmanager
def file_lock(path):
    """Lock a file after the caller has checked its destination policy."""
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def game_running():
    if os.name == "nt":
        tasklist = Path(os.environ["SystemRoot"]) / "System32/tasklist.exe"
        tasks = subprocess.check_output([tasklist, "/fo", "csv", "/nh"], timeout=8)
        return bool(re.search(rb'(?im)^"?codwaw(?:mp)?\.exe"?[, \t]', tasks))
    for process in Path("/proc").iterdir():
        if process.name.isdigit():
            try:
                if (process / "comm").read_bytes().strip().lower() in (b"codwaw.exe", b"codwawmp.exe"):
                    return True
            except (FileNotFoundError, ProcessLookupError):
                continue
    return False


def unpack(data, stage, windows):
    allowed = {"waw_gauntlet/" + name for name in build.RELEASE_FILES}
    if windows:
        allowed.update((*KIT_FILES, build.IDENTITY))
    with ZipFile(BytesIO(data)) as archive:
        seen = set()
        total = 0
        for entry in archive.infolist():
            name = entry.filename
            kind = stat.S_IFMT(entry.external_attr >> 16)
            total += entry.file_size
            # Reject nonstandard link metadata, DOS reparse flags and noncanonical names.
            if (entry.orig_filename != name or entry.extra or entry.flag_bits & 1
                    or entry.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or name.casefold() in seen or total > 256 * MIB or len(seen) >= 256
                    or kind not in (0, stat.S_IFDIR if entry.is_dir() else stat.S_IFREG)):
                raise ValueError("Unsafe ZIP metadata")
            seen.add(name.casefold())
            if entry.is_dir() and name in ("waw_gauntlet/", "ui/", "runtime/"):
                continue
            runtime = windows and re.fullmatch(r"runtime/[a-zA-Z0-9_.-]+", name)
            if runtime:
                leaf = name.split("/")[1]
                if leaf.endswith(".") or re.fullmatch(r"(?i)(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", leaf):
                    raise ValueError("Unsafe runtime file")
            elif name not in allowed:
                raise ValueError("Unexpected ZIP member")
            dest = stage / name
            plain(dest, directory=False)
            dest.parent.mkdir(exist_ok=True)
            with archive.open(entry) as src, dest.open("xb") as out:
                shutil.copyfileobj(src, out)
        if not all(name.casefold() in seen for name in allowed):
            raise ValueError("Incomplete release")


def identity(stage, release):
    mod = stage / "waw_gauntlet"
    if release.windows:
        result = build.read_identity(mod)
        source = (stage / "build.py").read_text(encoding="utf-8")
        if f'VERSION = "{release.version}"' not in source:
            raise ValueError("Kit version mismatch")
    else:
        with ZipFile(mod / "waw_gauntlet.iwd") as archive:
            with archive.open("maps/_bz_version.gsc") as stream:
                stamp = stream.read(4096)
        commit, = re.findall(rb'return "([0-9a-f]{7,40})";', stamp)
        hashes = {n: hashlib.sha256((mod / n).read_bytes()).hexdigest() for n in build.RELEASE_FILES}
        result = dict(version=release.version, build=release.version + "-" + commit.decode(), sha256=hashes)
        (stage / build.IDENTITY).write_text(json.dumps(result), encoding="ascii")
    build.verify_release(mod, result, version=release.version)
    return result


def check_targets(root, appdata, windows):
    """Only allow the release pair, including links created by Windows Setup."""
    mod = root / "waw_gauntlet"
    if not plain(mod):
        return
    for file in mod.iterdir():
        if file.name not in build.RELEASE_FILES:
            raise ValueError("Unexpected file in bundled release")
        info = file.lstat()
        if windows and appdata and stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
            # Windows Setup hardlinks the kit pair into both playable directories.
            # Validate all siblings and move whole directories without writing through them.
            base = appdata / "mods/waw_gauntlet"
            if (plain(base / "kino") and info.st_nlink == 3 and all(
                    stat.S_ISREG(other.lstat().st_mode) and file.samefile(other)
                    for other in (base / file.name, base / "kino" / file.name))):
                continue
        plain(file, directory=False)


def check_runtime(stage, root):
    # The running embedded interpreter and DLLs cannot be replaced in place.
    # Require an unchanged runtime for in-place updates.
    if not (stage / "runtime/python.exe").is_file():
        raise ValueError("Missing runtime")
    for item in (stage / "runtime").iterdir():
        installed = root / "runtime" / item.name
        if not plain(installed, directory=False) or installed.read_bytes() != item.read_bytes():
            raise UpdateError("Python has changed. Extract the new kit into a fresh folder.")


def swap(changes):
    # A target directory moves as a unit. Never descend into its linked dependencies.
    undo = []
    try:
        for src, dest, backup in changes:
            exists = plain(dest, directory=src.is_dir())
            dest.parent.mkdir(exist_ok=True)
            if exists:
                os.replace(dest, backup)
            undo.append((src, dest, backup, exists))
            os.replace(src, dest)
    except BaseException:
        errors = []
        for src, dest, backup, existed in reversed(undo):
            try:
                if not src.exists():
                    os.replace(dest, src)
                if existed:
                    os.replace(backup, dest)
            except OSError as exc:
                errors.append(exc)
        if errors:
            raise UpdateError("Automatic restore failed. Restore both rollback folders before playing.") from errors[0]
        raise


def kit_builder(stage, expected_version):
    # Execute only the verified source in a private namespace. No import cache
    # or bytecode files should survive the swap.
    path = stage / "build.py"
    module = ModuleType("kino_incoming_build")
    module.__file__ = str(path)
    exec(compile(path.read_bytes(), str(path), "exec"), module.__dict__)
    if module.VERSION != expected_version:
        raise ValueError("Kit version mismatch")
    return module


def installed_map(base, game, root, windows):
    if not base or not plain(base):
        if windows:
            return None  # Setup Kino may still be pending.
        raise UpdateError("Set up the private five-map installation before updating.")
    if base == root / "waw_gauntlet" or base in root.parents or root == base:
        raise ValueError("Keep the kit outside the installed mod")
    plain(base / "kino")
    try:
        if not game:
            raise ValueError("Missing game")
        build.verify_lan(base, game, root)
        if windows:
            return base.parent / "kinodertoten_updated"
        kino = (base / "kino/kinodertoten.ff").resolve(strict=True).parent
        if base in kino.parents:
            raise ValueError("Original Kino folder required")
        return kino
    except (OSError, ValueError, BadZipFile, KeyError, TypeError, EOFError, zlib.error) as exc:
        raise UpdateError("Verify the five-map installation before updating.") from exc


def install(release, root, *, appdata=None, game=None, progress=lambda message: None):
    if not release.available or version(release.version) <= version(build.VERSION):
        raise ValueError("No newer release")
    base = appdata / "mods/waw_gauntlet" if appdata else None
    with ExitStack() as stack:
        # On a new private root, validate before creating even the lock file.
        locked = release.windows or plain(root / ".kino.lock", directory=False)
        if locked:
            stack.enter_context(lock(root))
        if appdata and os.name == "nt":
            plain(appdata)
            appdata.mkdir(parents=True, exist_ok=True)
            stack.enter_context(lock(appdata))
        if game_running():
            raise UpdateError("Close WaW before installing the update.")
        kino = installed_map(base, game, root, release.windows)
        if not locked:
            stack.enter_context(lock(root))
        check_targets(root, appdata, release.windows)
        if plain(root / build.IDENTITY, directory=False):
            current = build.read_identity(root / "waw_gauntlet")["version"]
            if version(current) >= version(release.version):
                raise ValueError("Already installed")
        progress("Downloading and checking SHA-256…")
        data = verified_asset(release)
        progress("Verifying release files…")
        stage = Path(stack.enter_context(TemporaryDirectory(dir=root)))
        unpack(data, stage, release.windows)
        new = identity(stage, release)
        rollback = Path(mkdtemp(prefix="rollback-", dir=root))
        changes = []
        names = ["waw_gauntlet", build.IDENTITY]
        if release.windows:
            check_runtime(stage, root)
            names.extend(KIT_FILES)
        for name in names:
            dest = root / name
            plain(dest, directory=name == "waw_gauntlet")
            changes.append((stage / name, dest, rollback / name.replace("/", "-")))
        if kino:
            progress("Rebuilding the local Kino add-on…")
            work = Path(stack.enter_context(TemporaryDirectory(dir=base.parent)))
            builder = kit_builder(stage, release.version) if release.windows else build
            fresh = builder.install(kino, stage / "waw_gauntlet", work, game, new,
                                    version=release.version, copy_release=True)
            builder.verify_lan(fresh, game, stage)
            backup = Path(mkdtemp(prefix="rollback-", dir=appdata))
            changes.append((fresh, base, backup / base.name))
        if game_running():
            raise UpdateError("Close WaW before installing the update.")
        progress("Installing verified files…")
        swap(changes)
