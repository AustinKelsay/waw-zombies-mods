"""Build a Windows kit from a pinned Python ZIP and optional local release."""
import argparse
import hashlib
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

if __package__:
    from . import build
else:
    import build

HERE = Path(__file__).resolve().parent
DIGEST = "009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b"
FILES = ("README.md", "play.py", "build.py", "coop.py", "play.cmd", "Setup Kino.cmd",
         "Play WaW Zombies (Solo).cmd", "Host Kino Co-op.cmd", "Join Kino Co-op.cmd")


def package(runtime, output, release=None):
    raw = runtime.read_bytes()
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Expected the official Python 3.11.9 embeddable x64 ZIP")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as folder:
        staged = Path(folder) / "kit.zip"
        with ZipFile(io.BytesIO(raw)) as embed, ZipFile(staged, "w", ZIP_DEFLATED) as kit:
            for name in FILES:
                path = HERE / name
                if path.is_symlink():
                    raise ValueError(f"Refusing linked kit file {path}")
                if name.endswith(".cmd"):
                    kit.writestr(name, path.read_text().replace("\n", "\r\n"))
                else:
                    kit.write(path, name)
            for name in embed.namelist():
                data = embed.read(name)
                if name == "python311._pth":
                    data = b"python311.zip\r\n.\r\n..\r\n"
                kit.writestr("runtime/" + name, data)
            if release:
                for name, digest in build.RELEASE_HASHES.items():
                    data = (release / name).read_bytes()
                    if hashlib.sha256(data).hexdigest() != digest:
                        raise ValueError(f"Unsupported build: {release / name}")
                    kit.writestr("waw_gauntlet/" + name, data)
        staged.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-zip", required=True, type=Path)
    parser.add_argument("--include-release", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    package(args.python_zip, args.out, args.include_release)
    print(args.out)
