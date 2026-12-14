"""Read-only Antigravity local quota summary reader."""
from datetime import datetime
import http.client
import json
import os
from pathlib import Path
import ssl
import time

from . import paths as core

WINDOW_LABELS = {'5h': '5小时', 'daily': '今日', 'weekly': '本周'}
WINDOW_ORDER = {window: index for index, window in enumerate(WINDOW_LABELS)}


def _hub_files(directory):
    hubs = []
    for file in directory.glob('hub_*.json'):
        try:
            metadata = file.lstat()
        except OSError:
            continue
        if file.is_symlink() or not file.is_file() or metadata.st_uid != os.getuid():
            continue
        hubs.append((metadata.st_mtime, file))
    for _, file in sorted(hubs, reverse=True):
        hub = core.read_json(file, limit=8192)
        if not isinstance(hub, dict):
            continue
        pid, port, token = (hub.get(key) for key in ('pid', 'httpsPort', 'csrfToken'))
        if type(pid) is not int or pid <= 0 or type(port) is not int or not 0 < port < 65536:
            continue
        if not isinstance(token, str) or not 0 < len(token) <= 1024 or not token.isascii() or not token.isprintable():
            continue
        proc = Path('/proc') / str(pid)
        try:
            exe = (proc / 'exe').readlink()
            if proc.stat().st_uid == os.getuid() and exe.name.startswith('language_server') and 'antigravity' in str(exe).lower():
                yield port, token
        except OSError:
            continue


def read_quota():
    directory = Path.home() / '.gemini/antigravity/daemon'
    for port, token in _hub_files(directory):
        # Antigravity uses a self-signed certificate for its loopback service.
        # HTTPSConnection sends directly to this address, with no redirects or proxy.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        conn = http.client.HTTPSConnection('127.0.0.1', port, timeout=3, context=context)
        try:
            conn.request('POST', '/exa.language_server_pb.LanguageServerService/RetrieveUserQuotaSummary',
                         '{"metadata":{"ideName":"antigravity","extensionName":"antigravity","locale":"en"}}',
                         {'Content-Type': 'application/json', 'X-Codeium-Csrf-Token': token})
            with conn.getresponse() as response:
                if response.status != 200:
                    continue
                raw = response.read(524289)
            if len(raw) <= 524288 and (quota := parse_quota(json.loads(raw))):
                return quota
        except (OSError, http.client.HTTPException, ValueError):
            continue
        finally:
            conn.close()
    return None


def _objects(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _reset_time(value):
    if not isinstance(value, str):
        return None
    try:
        reset = datetime.fromisoformat(value)
        return int(reset.timestamp()) if reset.tzinfo else None
    except (ValueError, OSError, OverflowError):
        return None


def parse_quota(payload):
    response = payload.get('response') if isinstance(payload, dict) else None
    if not isinstance(response, dict):
        return None
    bars = []
    groups = _objects(response.get('groups'))
    groups.sort(key=lambda group: str(group.get('displayName', '')).casefold() != 'gemini models')
    for group in groups:
        name = group.get('displayName')
        if not isinstance(name, str) or not name.strip():
            continue
        title = name.casefold()
        pool = 'Gemini' if title == 'gemini models' else 'Claude/GPT' if 'claude' in title or 'gpt' in title else name[:60]
        buckets = [bucket for bucket in _objects(group.get('buckets')) if isinstance(bucket.get('window'), str)]
        for bucket in sorted(buckets, key=lambda item: WINDOW_ORDER.get(item['window'], len(WINDOW_ORDER))):
            window = bucket.get('window')
            if not window:
                continue
            # Protobuf omits remainingFraction when the real value is zero.
            left = bucket.get('remainingFraction', 0)
            if type(left) not in (int, float) or not 0 <= left <= 1:
                continue
            label = WINDOW_LABELS.get(window, bucket.get('displayName') or window)
            if not isinstance(label, str):
                continue
            bar = dict(label=f'{pool} {label[:30]}', left=left, group=pool)
            if (reset := _reset_time(bucket.get('resetTime'))) and reset > 0:
                bar['reset'] = reset
            bars.append(bar)
    return {'bars': bars, 'at': time.time()} if bars else None


def quota_snapshot(quota, live, mode, *, pool=None):
    """Adapt the cached Antigravity bars to the quota card."""
    if not isinstance(quota, dict):
        return None
    at = quota.get('at')
    if type(at) not in (int, float) or not 0 < at <= time.time() + 10:
        return None
    groups = {}
    for bar in _objects(quota.get('bars')):
        group, label, left = (bar.get(key) for key in ('group', 'label', 'left'))
        if not isinstance(group, str) or not isinstance(label, str) or type(left) not in (int, float) or not 0 <= left <= 1:
            continue
        reset = bar.get('reset')
        if type(reset) not in (int, float) or not at - 366 * 86400 < reset < at + 366 * 86400:
            reset = None
        groups.setdefault(group, []).append({'label': label, 'left': left, 'reset': reset})
    if not groups:
        return None
    if pool is None and mode != 'cg' and 'Gemini' in groups:
        pool = 'Gemini'
    if pool is not None:
        if pool not in groups:
            return None
        windows = [{**bar, 'label': bar['label'].removeprefix(f'{pool} ')} for bar in groups[pool]]
    else:
        windows = []
        for bars in groups.values():
            tightest = min(bars, key=lambda bar: (bar['left'], -(bar['reset'] or 0)))
            five_hour = next((bar for bar in bars if bar['label'].endswith(' 5小时')), None)
            pick = five_hour if tightest['left'] > .1 and five_hour and five_hour['left'] < 1 else tightest
            windows.append(pick)
    return {'ts': at, 'stale': not live, 'windows': [
        {'label': w['label'], 'remaining': int(w['left'] * 100 + .5), 'reset': w['reset']} for w in windows
    ]}
