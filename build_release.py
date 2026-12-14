#!/usr/bin/env python3
"""Generate MANIFEST.json and build the reproducible release tarball + SHA-256."""
import hashlib
import json
import os
from pathlib import Path
import tarfile

from desktop_widgets import __version__

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
ARCHIVE_NAME = f"linux-desktop-widgets-v{__version__}-linux.tar.gz"
ARCHIVE_PREFIX = f"linux-desktop-widgets-v{__version__}"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def collect_install_files() -> list[str]:
    files = [
        path.relative_to(ROOT).as_posix()
        for path in sorted((ROOT / "desktop_widgets").glob("*.py"))
    ]
    files.append("assets/icon.svg")
    return sorted(files)


def write_manifest() -> Path:
    manifest = {
        "version": __version__,
        "files": {rel: sha256_file(ROOT / rel) for rel in collect_install_files()},
    }
    target = ROOT / "MANIFEST.json"
    target.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target


def collect_release_files() -> list[str]:
    files = list(collect_install_files())
    files.extend(
        path.relative_to(ROOT).as_posix()
        for path in sorted((ROOT / "gnome-extension/glass-backdrop").iterdir())
        if path.is_file()
    )
    files.extend([
        "LICENSE",
        "MANIFEST.json",
        "README.md",
        "install.sh",
        "installer.py",
        "pyproject.toml",
    ])
    return sorted(set(files))


def build_tarball() -> tuple[Path, Path]:
    write_manifest()
    DIST.mkdir(parents=True, exist_ok=True)
    tar_path = DIST / ARCHIVE_NAME
    sha_path = DIST / f"{ARCHIVE_NAME}.sha256"

    with tarfile.open(tar_path, "w:gz", compresslevel=9) as tar:
        for rel in collect_release_files():
            src = ROOT / rel
            info = tar.gettarinfo(str(src), arcname=f"{ARCHIVE_PREFIX}/{rel}")
            info.uid = 0
            info.gid = 0
            info.uname = "root"
            info.gname = "root"
            info.mtime = 0
            info.mode = 0o755 if rel == "install.sh" or os.access(src, os.X_OK) else 0o644
            with src.open("rb") as stream:
                tar.addfile(info, stream)

    digest = sha256_file(tar_path)
    sha_path.write_text(f"{digest}  {ARCHIVE_NAME}\n", encoding="utf-8")
    return tar_path, sha_path


if __name__ == "__main__":
    tar_path, sha_path = build_tarball()
    print(f"Built {tar_path}\nBuilt {sha_path}")
