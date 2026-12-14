"""XDG directories, atomic JSON persistence, and bounded Codex session log helpers."""
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import tempfile


def xdg(name, fallback):
    value = Path(os.environ.get(name, str(Path.home() / fallback))).expanduser()
    return value if value.is_absolute() else Path.home() / fallback


def config_dir():
    return xdg("XDG_CONFIG_HOME", ".config") / "linux-desktop-widgets"


def state_dir():
    value = os.environ.get("DESKTOP_WIDGETS_STATE_DIR")
    return Path(value).expanduser() if value else xdg("XDG_STATE_HOME", ".local/state") / "linux-desktop-widgets"


def sessions_dir():
    value = os.environ.get("DESKTOP_WIDGETS_CODEX_SESSIONS")
    return Path(value).expanduser() if value else Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))) / "sessions"


def read_json(file, default=None, limit=65536):
    try:
        with Path(file).open("rb") as stream:
            raw = stream.read(limit + 1)
        return json.loads(raw.decode("utf-8-sig")) if len(raw) <= limit else default
    except (OSError, UnicodeError, ValueError):
        return default


def write_json(file, value):
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix=".widgets-", dir=file.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temporary, file)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def quota_from_record(record):
    """Log-derived usage only; unknown or malformed values remain unavailable."""
    if not isinstance(record, dict):
        return None
    payload = record.get("payload", {})
    limits = payload.get("rate_limits") if isinstance(payload, dict) else None
    limits = limits or record.get("rate_limits")
    if not isinstance(limits, dict):
        return None
    try:
        stamp = datetime.fromisoformat(record["timestamp"].replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            return None
        ts = stamp.timestamp()
    except (ValueError, TypeError, KeyError, OverflowError, AttributeError):
        return None
    windows = []
    for key in ("primary", "secondary"):
        value = limits.get(key)
        if not isinstance(value, dict):
            continue
        used, minutes, reset = value.get("used_percent"), value.get("window_minutes"), value.get("resets_at")
        if isinstance(used, bool) or not isinstance(used, (int, float)) or not math.isfinite(used) or not 0 <= used <= 100:
            continue
        minutes = minutes if isinstance(minutes, (int, float)) and math.isfinite(minutes) and minutes > 0 else None
        label = "本周" if minutes and minutes >= 10080 else "每日" if minutes == 1440 else f"{minutes/60:g}小时" if minutes else key
        reset = reset if isinstance(reset, (int, float)) and not isinstance(reset, bool) and math.isfinite(reset) and reset > 0 else None
        if reset and reset > 1e11:
            reset /= 1000
        windows.append({"label": label, "remaining": round(100 - used), "reset": reset})
    return {"windows": windows, "ts": ts, "source": "codex-session-log"} if windows else None


def session_files(base, now=None):
    now = datetime.now(timezone.utc) if now is None else now
    folders = set()
    for day in range(14):
        stamp = now - timedelta(days=day)
        for date in (stamp, stamp.astimezone()):
            folders.add(Path(base) / date.strftime("%Y/%m/%d"))
    files = []
    for folder in folders:
        try:
            for file in folder.glob("*.jsonl"):
                try:
                    files.append((file.stat().st_mtime_ns, file))
                except OSError:
                    pass
        except OSError:
            pass
    return [file for _, file in sorted(files, reverse=True)[:16]]


def fit_position(x, y, width, height, areas):
    """Clamp a window to a real monitor, including negative monitor origins."""
    if not areas:
        return (0, 0)
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (x, y)):
        a = areas[0]
        x, y = a[0] + a[2] - width - 20, a[1] + a[3] - height - 20
    a = min(areas, key=lambda a: max(a[0] - x, 0, x - (a[0] + a[2] - width)) ** 2 + max(a[1] - y, 0, y - (a[1] + a[3] - height)) ** 2)
    return (round(max(a[0], min(x, a[0] + max(0, a[2] - width)))),
            round(max(a[1], min(y, a[1] + max(0, a[3] - height)))))
