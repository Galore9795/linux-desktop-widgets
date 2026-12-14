"""Real battery, AI quota, and local system metrics for desktop widgets."""
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import shutil
import time

from . import antigravity_quota as antigravity, paths as core
from .config import file_lock, state_path

STALE_AFTER = 600
QUOTA_SLOTS = (
    'claude_5h', 'gemini_5h', 'codex_5h',
    'claude_weekly', 'gemini_weekly', 'codex_weekly',
)


@dataclass(frozen=True)
class Reading:
    remaining: int
    reset: float | None = None
    observed: float | None = None
    stale: bool = False
    status: str = ''

    def detail(self, now):
        if self.observed is None:
            return self.status
        if (self.stale or now - self.observed >= STALE_AFTER
                or (self.reset is not None and self.reset <= now)):
            return '待刷新'
        if self.reset is not None:
            return format_countdown(self.reset, now)
        return '已满额' if self.remaining == 100 else ''


@dataclass(frozen=True)
class SystemMetrics:
    cpu_percent: int | None = None
    cpu_temp: int | None = None
    mem_percent: int | None = None
    mem_used_gb: float = 0.0
    mem_total_gb: float = 0.0
    disk_percent: int | None = None
    disk_used_gb: float = 0.0
    disk_total_gb: float = 0.0
    rx_bps: float | None = None
    tx_bps: float | None = None


def format_countdown(reset, now):
    seconds = reset - now
    if seconds <= 0:
        return '待刷新'
    minutes = int(seconds // 60)
    if minutes == 0:
        return '<1分后'
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f'{days}天{hours}时后'
    if hours:
        return f'{hours}时{minutes}分后'
    return f'{minutes}分后'


def format_rate(bps: float | None) -> str:
    if bps is None or bps < 0 or not math.isfinite(bps):
        return '--'
    if bps < 1024:
        return f'{int(bps)} B/s'
    if bps < 1024 * 1024:
        return f'{bps / 1024:.0f} KB/s'
    return f'{bps / (1024 * 1024):.1f} MB/s'


def read_battery(directory=Path('/sys/class/power_supply')):
    for battery in sorted(directory.glob('BAT*')):
        try:
            remaining = int((battery / 'capacity').read_text())
        except (OSError, ValueError):
            continue
        if not 0 <= remaining <= 100:
            continue
        try:
            status = (battery / 'status').read_text().strip()
        except (OSError, ValueError):
            status = ''
        text = {'Charging': '充电中', 'Full': '已充满'}.get(status, '')
        return Reading(remaining, status=text)
    return None


def read_cpu_ticks(path=Path('/proc/stat')):
    try:
        first = path.read_text().splitlines()[0].split()
    except (OSError, IndexError):
        return None
    if len(first) < 5 or first[0] != 'cpu':
        return None
    try:
        numbers = [int(item) for item in first[1:]]
    except ValueError:
        return None
    total = sum(numbers)
    idle = numbers[3] + (numbers[4] if len(numbers) > 4 else 0)
    return total, idle


def read_cpu_temp(directory=Path('/sys/class/thermal')):
    best = None
    for zone in sorted(directory.glob('thermal_zone*')):
        try:
            kind = (zone / 'type').read_text().strip().lower()
            raw = int((zone / 'temp').read_text().strip())
        except (OSError, ValueError):
            continue
        celsius = round(raw / 1000) if raw > 1000 else raw
        if not 0 < celsius < 130:
            continue
        if any(token in kind for token in ('x86_pkg', 'k10temp', 'coretemp', 'cpu', 'tctl', 'acpitz')):
            return celsius
        if best is None:
            best = celsius
    return best


def read_memory_usage(path=Path('/proc/meminfo')):
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return None, 0.0, 0.0
    fields = {}
    for line in lines:
        key, _, rest = line.partition(':')
        parts = rest.split()
        if parts:
            try:
                fields[key] = int(parts[0])
            except ValueError:
                continue
    total_kb = fields.get('MemTotal', 0)
    if total_kb <= 0:
        return None, 0.0, 0.0
    avail_kb = fields.get('MemAvailable')
    if avail_kb is None:
        avail_kb = fields.get('MemFree', 0) + fields.get('Buffers', 0) + fields.get('Cached', 0)
    used_kb = max(0, total_kb - min(total_kb, avail_kb))
    percent = round(used_kb * 100 / total_kb)
    gib = 1024 * 1024
    return percent, used_kb / gib, total_kb / gib


def read_disk_usage(path='/'):
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None, 0.0, 0.0
    if usage.total <= 0:
        return None, 0.0, 0.0
    gib = 1024 ** 3
    return round(usage.used * 100 / usage.total), usage.used / gib, usage.total / gib


def read_net_bytes(path=Path('/proc/net/dev')):
    try:
        lines = path.read_text().splitlines()[2:]
    except OSError:
        return None
    rx_total = tx_total = 0
    for line in lines:
        iface, _, rest = line.partition(':')
        if not iface.strip() or iface.strip() == 'lo':
            continue
        cols = rest.split()
        if len(cols) < 9:
            continue
        try:
            rx_total += int(cols[0])
            tx_total += int(cols[8])
        except ValueError:
            continue
    return rx_total, tx_total


class SystemMetricsSource:
    def __init__(self, *, stat_path=Path('/proc/stat'), meminfo_path=Path('/proc/meminfo'),
                 net_path=Path('/proc/net/dev'), thermal_dir=Path('/sys/class/thermal'),
                 disk_path='/'):
        self.stat_path = Path(stat_path)
        self.meminfo_path = Path(meminfo_path)
        self.net_path = Path(net_path)
        self.thermal_dir = Path(thermal_dir)
        self.disk_path = disk_path
        self._prev_cpu = None
        self._prev_net = None

    def read(self, now=None):
        now = time.monotonic() if now is None else now
        cpu_percent = None
        ticks = read_cpu_ticks(self.stat_path)
        if ticks is not None:
            if self._prev_cpu is not None:
                dt = ticks[0] - self._prev_cpu[0]
                di = ticks[1] - self._prev_cpu[1]
                if dt > 0:
                    cpu_percent = max(0, min(100, round((dt - di) * 100 / dt)))
            self._prev_cpu = ticks

        rx_bps = tx_bps = None
        net = read_net_bytes(self.net_path)
        if net is not None:
            if self._prev_net is not None:
                prev_t, prev_rx, prev_tx = self._prev_net
                dt = now - prev_t
                if dt > 0 and net[0] >= prev_rx and net[1] >= prev_tx:
                    rx_bps = (net[0] - prev_rx) / dt
                    tx_bps = (net[1] - prev_tx) / dt
            self._prev_net = (now, net[0], net[1])

        mem_pct, mem_used, mem_total = read_memory_usage(self.meminfo_path)
        disk_pct, disk_used, disk_total = read_disk_usage(self.disk_path)
        return SystemMetrics(
            cpu_percent=cpu_percent,
            cpu_temp=read_cpu_temp(self.thermal_dir),
            mem_percent=mem_pct,
            mem_used_gb=mem_used,
            mem_total_gb=mem_total,
            disk_percent=disk_pct,
            disk_used_gb=disk_used,
            disk_total_gb=disk_total,
            rx_bps=rx_bps,
            tx_bps=tx_bps,
        )


def demo_system_metrics():
    return SystemMetrics(
        cpu_percent=28,
        cpu_temp=49,
        mem_percent=56,
        mem_used_gb=17.9,
        mem_total_gb=32.0,
        disk_percent=64,
        disk_used_gb=328.0,
        disk_total_gb=512.0,
        rx_bps=2.4 * 1024 * 1024,
        tx_bps=186 * 1024,
    )


def _reading(window, stamp, now):
    remaining, reset = window.get('remaining'), window.get('reset')
    if type(remaining) is not int or not 0 <= remaining <= 100:
        return None
    if type(stamp) not in (int, float) or not 0 < stamp <= now + 10:
        return None
    if type(reset) not in (int, float) or not math.isfinite(reset) or reset <= 0:
        reset = None
    return Reading(remaining, reset, stamp)


def _quota_slots(snapshot, provider, now):
    readings = {}
    for window in (snapshot or {}).get('windows', ()):
        period = {'5小时': '5h', '本周': 'weekly'}.get(window['label'])
        if period and (sample := _reading(window, snapshot['ts'], now)):
            readings[f'{provider}_{period}'] = sample
    return readings


def read_antigravity():
    raw = antigravity.read_quota()
    now = time.time()
    readings = {}
    for provider, pool in (('claude', 'Claude/GPT'), ('gemini', 'Gemini')):
        snapshot = antigravity.quota_snapshot(raw, True, 'cg', pool=pool)
        readings.update(_quota_slots(snapshot, provider, now))
    return readings


def _merge_latest(destination, source):
    for key, reading in source.items():
        if key not in destination or reading.observed >= destination[key].observed:
            destination[key] = reading


class CodexLog:
    def __init__(self):
        self.files = {}

    def read(self, directory, now):
        dated = core.session_files(directory, datetime.fromtimestamp(now, timezone.utc))
        candidates = set(dated) | set(directory.glob('*.jsonl'))
        entries = []
        for path in candidates:
            try:
                if path.is_file() and not path.is_symlink():
                    info = path.stat()
                    entries.append((info.st_mtime_ns, info.st_size, path))
            except OSError:
                continue
        active = {}
        for modified, size, path in sorted(entries, reverse=True)[:16]:
            signature = (modified, size)
            previous = self.files.get(path)
            if previous is not None and previous[0] == signature:
                active[path] = previous
                continue
            try:
                active[path] = signature, self._read_file(path, now)
            except OSError:
                continue
        self.files = active
        readings: dict[str, Reading] = {}
        for _, samples in active.values():
            _merge_latest(readings, samples)
        return readings

    @staticmethod
    def _read_file(path, now):
        readings: dict[str, Reading] = {}
        with path.open('rb') as stream:
            for line in stream:
                if b'"rate_limits"' not in line:
                    continue
                try:
                    record = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                _merge_latest(readings, _quota_slots(core.quota_from_record(record), 'codex', now))
        return readings


class SnapshotSource:
    def __init__(self, cache=None):
        self.cache = Path(cache) if cache is not None else state_path('widget-quota-cache.json')
        self.codex = CodexLog()

    def _cached(self, now):
        try:
            raw = core.read_json(self.cache)
        except RecursionError:
            return {}
        if not isinstance(raw, dict):
            return {}
        readings = {}
        for key in QUOTA_SLOTS:
            value = raw.get(key)
            if isinstance(value, dict) and (sample := _reading(value, value.get('observed'), now)):
                readings[key] = sample
        return readings

    def _save_latest(self, readings, now):
        if not readings:
            return self._cached(now)
        try:
            with file_lock(self.cache.with_suffix('.lock')):
                cached = self._cached(now)
                merged = cached.copy()
                _merge_latest(merged, readings)
                if merged != cached:
                    core.write_json(self.cache, {key: asdict(sample) for key, sample in merged.items()})
                return merged
        except OSError:
            cached = self._cached(now)
            _merge_latest(cached, readings)
            return cached

    def read(self):
        battery = read_battery()
        try:
            live = read_antigravity()
        except OSError:
            live = {}
        now = time.time()
        try:
            live.update(self.codex.read(core.sessions_dir(), now))
        except OSError:
            pass
        cached = self._save_latest(live, now)
        readings = {key: replace(sample, stale=sample != live.get(key))
                    for key, sample in cached.items()}
        if battery is not None:
            readings['battery'] = battery
        return readings


def demo_readings(now=None):
    now = time.time() if now is None else now
    return {
        'battery': Reading(76, status='充电中'),
        'claude_5h': Reading(68, now + 4 * 3600 + 22 * 60 + 30, now),
        'gemini_5h': Reading(100, observed=now),
        'codex_5h': Reading(42, now + 15 * 60 + 30, now),
        'claude_weekly': Reading(83, now + 4 * 86400 + 3 * 3600 + 30, now),
        'gemini_weekly': Reading(94, now + 2 * 86400 + 6 * 3600 + 30, now),
        'codex_weekly': Reading(57, now + 3 * 86400 + 8 * 3600 + 30, now),
        'cpu': Reading(28, status='49°C'),
        'memory': Reading(56, status='17.9/32G'),
    }
