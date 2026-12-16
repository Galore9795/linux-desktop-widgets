"""Per-user, versioned installation for Linux Desktop Widgets."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

from desktop_widgets.paths import state_dir

SOURCE = Path(__file__).resolve().parent
MARKER = "linux-desktop-widgets-managed-v1"
DESKTOP_MARKER = "X-DesktopWidgets-Managed=true"


def home_path(variable, fallback):
    path = Path(os.environ.get(variable, str(Path.home() / fallback))).expanduser()
    if not path.is_absolute():
        raise ValueError(f"{variable} must be absolute")
    return path


def desktop_quote(value):
    # Desktop Entry Exec quoting differs from shell quoting.
    value = str(value).replace("%", "%%")
    for char in ("\\", '"', "`", "$"):
        value = value.replace(char, "\\" + char)
    return '"' + value + '"'


def desktop_entry(launcher, icon):
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=桌面小组件中心\n"
        "Comment=Linux 液态玻璃桌面小组件中心\n"
        f"Exec={desktop_quote(launcher)} --manager\n"
        f"Icon={icon}\n"
        "Terminal=false\n"
        "Categories=Utility;\n"
        "StartupWMClass=linux-desktop-widgets-studio\n"
        f"{DESKTOP_MARKER}\n"
    )


def systemd_unit(launcher):
    command = str(launcher).replace("%", "%%")
    if any(char.isspace() or char in '\\"\'' for char in command):
        command = '"' + command.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return (
        f"# {MARKER}\n"
        "[Unit]\n"
        "Description=Linux Desktop Widgets\n"
        "PartOf=graphical-session.target\n"
        "After=graphical-session.target\n\n"
        "[Service]\n"
        f"ExecStart={command} --runner\n"
        "Restart=on-failure\n"
        "RestartSec=3\n\n"
        "[Install]\n"
        "WantedBy=graphical-session.target\n"
    )


def launcher_script(target):
    return (
        "#!/usr/bin/python3\n"
        f"# {MARKER}\n"
        "import os, sys\n"
        f"os.chdir({str(target)!r})\n"
        "os.execv('/usr/bin/python3', ['/usr/bin/python3', '-m', 'desktop_widgets', *sys.argv[1:]])\n"
    )


def atomic_text(file, content, mode=0o644):
    file.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".widgets-", dir=file.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
        os.chmod(temp, mode)
        os.replace(temp, file)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def safe_generated(file, marker):
    if file.is_symlink():
        raise ValueError(f"Refusing to overwrite symlink: {file}")
    if file.exists() and marker not in file.read_text(encoding="utf-8"):
        raise ValueError(f"Unrelated file already exists: {file}")


def verified_manifest(source=SOURCE):
    raw = (source / "MANIFEST.json").read_bytes()
    manifest = json.loads(raw)
    files = manifest["files"]
    for relative, digest in files.items():
        file = source / relative
        if Path(relative).is_absolute() or ".." in Path(relative).parts or file.is_symlink():
            raise ValueError(f"Unsafe manifest entry: {relative}")
        if not file.is_file():
            raise ValueError(f"Missing manifest file: {relative}")
        if hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Checksum mismatch: {relative}")
    return hashlib.sha256(raw).hexdigest()[:16], files


def main(argv=None):
    parser = argparse.ArgumentParser(description="Install or manage Linux Desktop Widgets")
    parser.add_argument("action", choices=("install", "uninstall", "autostart-on", "autostart-off"))
    args = parser.parse_args(argv)
    if sys.platform != "linux":
        parser.error("Run the installer on Linux")
    if os.geteuid() == 0:
        parser.error("Run as the desktop user, without sudo")

    data = home_path("XDG_DATA_HOME", ".local/share")
    config = home_path("XDG_CONFIG_HOME", ".config")
    base = data / "linux-desktop-widgets"
    launcher = Path.home() / ".local/bin/linux-desktop-widgets"
    desktop = data / "applications/linux-desktop-widgets.desktop"
    service = config / "systemd/user/linux-desktop-widgets.service"
    enabled = service.parent / "graphical-session.target.wants" / service.name
    marker = base / ".widgets-managed"

    for file in (base, launcher, desktop, service):
        if any(ord(c) < 32 for c in str(file)):
            raise ValueError("Install paths cannot contain control characters")
    if base.is_symlink() or (base.exists() and (not marker.is_file() or marker.read_text(encoding="utf-8") != MARKER)):
        raise ValueError(f"Not a managed install: {base}")

    managed_files = ((launcher, f"# {MARKER}"), (desktop, DESKTOP_MARKER), (service, f"# {MARKER}"))
    if args.action in ("install", "uninstall"):
        for file, token in managed_files:
            safe_generated(file, token)

    if args.action == "install":
        version, files = verified_manifest()
        base.mkdir(parents=True, exist_ok=True)
        atomic_text(marker, MARKER)
        versions = base / "versions"
        versions.mkdir(exist_ok=True)
        target = versions / version
        if target.exists():
            for relative, digest in files.items():
                file = target / relative
                if file.is_symlink() or not file.is_file() or hashlib.sha256(file.read_bytes()).hexdigest() != digest:
                    raise ValueError(f"Existing installation modified: {file}")
        else:
            stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=versions))
            try:
                for relative in files:
                    destination = stage / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(SOURCE / relative, destination)
                shutil.copyfile(SOURCE / "MANIFEST.json", stage / "MANIFEST.json")
                os.replace(stage, target)
            finally:
                if stage.exists():
                    shutil.rmtree(stage)

        atomic_text(launcher, launcher_script(target), 0o755)
        atomic_text(desktop, desktop_entry(launcher, target / "assets/icon.svg"))
        atomic_text(service, systemd_unit(launcher))
        print(
            f"Installed: {target}\n"
            f"Launcher: {launcher}\n"
            f"Desktop entry: {desktop}\n"
            f"Systemd unit: {service}"
        )
    elif args.action == "autostart-on":
        if not marker.is_file() or not service.is_file():
            raise ValueError("Install Linux Desktop Widgets first")
        enabled.parent.mkdir(parents=True, exist_ok=True)
        if enabled.is_symlink():
            if enabled.resolve() != service.resolve():
                raise ValueError(f"Unrelated autostart symlink exists: {enabled}")
        elif enabled.exists():
            raise ValueError(f"Unrelated autostart file exists: {enabled}")
        else:
            enabled.symlink_to(f"../{service.name}")
        print(f"已启用开机自启：{enabled}")
    elif args.action == "autostart-off":
        if not marker.is_file() or not service.is_file():
            raise ValueError("Install Linux Desktop Widgets first")
        if enabled.is_symlink():
            if enabled.resolve() != service.resolve():
                raise ValueError(f"Unrelated autostart symlink exists: {enabled}")
            enabled.unlink()
        elif enabled.exists():
            raise ValueError(f"Unrelated autostart file exists: {enabled}")
        print("已关闭开机自启。")
    else:
        state = state_dir()
        state.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (state / "widgets-runner.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ValueError("Stop linux-desktop-widgets runner before uninstalling") from error
            if enabled.is_symlink() and enabled.resolve() == service.resolve():
                enabled.unlink()
            for file in (launcher, desktop, service):
                file.unlink(missing_ok=True)
            if base.exists():
                shutil.rmtree(base)
        print("已卸载程序。保留 ~/.config/linux-desktop-widgets 与 ~/.local/state/linux-desktop-widgets 中的个人设置。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError) as error:
        print(f"Installation failed: {error}", file=sys.stderr)
        raise SystemExit(2)
