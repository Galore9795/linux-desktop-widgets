from datetime import datetime, timezone
import json
import os
from unittest.mock import patch

from .support import WidgetTest


NOW = 1_800_000_000


def record(stamp, **windows):
    return {'timestamp': datetime.fromtimestamp(stamp, timezone.utc).isoformat(),
            'payload': {'rate_limits': {key: {'used_percent': used, 'window_minutes': minutes,
                                             'resets_at': reset}
                                        for key, (used, minutes, reset) in windows.items()}}}


class SourceTests(WidgetTest):
    def setUp(self):
        super().setUp()
        from desktop_widgets import sources
        self.sources = sources

    def test_battery_capacity_and_status(self):
        self.assertIsNone(self.sources.read_battery(self.root))
        bad = self.root / 'BAT0'
        bad.mkdir()
        (bad / 'capacity').write_text('999')
        battery = self.root / 'BAT1'
        battery.mkdir()
        (battery / 'capacity').write_text('20\n')
        for state, label in (('Charging', '充电中'), ('Full', '已充满'), ('Discharging', '')):
            (battery / 'status').write_text(state + '\n')
            self.assertEqual(self.sources.read_battery(self.root), self.sources.Reading(20, status=label))
        (battery / 'status').unlink()
        self.assertEqual(self.sources.read_battery(self.root).status, '')

    def test_system_metrics_reader_with_isolated_proc_files(self):
        stat = self.root / 'stat'
        meminfo = self.root / 'meminfo'
        net = self.root / 'dev'
        thermal = self.root / 'thermal'
        (thermal / 'thermal_zone0').mkdir(parents=True)
        (thermal / 'thermal_zone0/type').write_text('x86_pkg_temp\n')
        (thermal / 'thermal_zone0/temp').write_text('51400\n')
        meminfo.write_text('MemTotal:       16777216 kB\nMemAvailable:    4194304 kB\n')
        stat.write_text('cpu  100 0 100 800 0 0 0 0 0 0\n')
        net.write_text('Inter-|\n face |\n lo: 100 0 0 0 0 0 0 0 100\n eth0: 1000 0 0 0 0 0 0 0 500\n')
        src = self.sources.SystemMetricsSource(
            stat_path=stat, meminfo_path=meminfo, net_path=net, thermal_dir=thermal, disk_path=str(self.root))
        first = src.read(now=10.0)
        self.assertIsNone(first.cpu_percent)
        self.assertIsNone(first.rx_bps)
        self.assertEqual(first.cpu_temp, 51)
        self.assertEqual(first.mem_percent, 75)
        self.assertIsNotNone(first.disk_percent)

        stat.write_text('cpu  140 0 110 850 0 0 0 0 0 0\n')
        net.write_text('Inter-|\n face |\n lo: 999 0 0 0 0 0 0 0 999\n eth0: 3048 0 0 0 0 0 0 0 1524\n')
        second = src.read(now=12.0)
        self.assertEqual(second.cpu_percent, 50)
        self.assertEqual(second.rx_bps, 1024.0)
        self.assertEqual(second.tx_bps, 512.0)
        self.assertEqual(self.sources.format_rate(second.rx_bps), '1 KB/s')
        self.assertEqual(self.sources.format_rate(2.5 * 1024 * 1024), '2.5 MB/s')

    def test_antigravity_explicit_pool_and_period_mapping(self):
        payload = {'response': {'groups': [
            {'displayName': 'Gemini Models', 'buckets': [
                {'window': 'weekly', 'remainingFraction': .53},
                {'window': 'daily', 'remainingFraction': .31},
                {'window': '5h', 'remainingFraction': 1},
            ]},
            {'displayName': 'Claude / GPT Models', 'buckets': [
                {'window': 'weekly', 'remainingFraction': .63},
                {'window': '5h', 'resetTime': datetime.fromtimestamp(NOW + 900, timezone.utc).isoformat()},
            ]},
            {'displayName': 'Other Models', 'buckets': [{'window': 'weekly', 'remainingFraction': .2}]},
        ]}}
        with patch.object(self.sources.time, 'time', return_value=NOW):
            quota = self.sources.antigravity.parse_quota(payload)
            with patch.object(self.sources.antigravity, 'read_quota', return_value=quota) as fetch:
                readings = self.sources.read_antigravity()
        fetch.assert_called_once_with()
        self.assertEqual({key: value.remaining for key, value in readings.items()},
                         {'claude_5h': 0, 'claude_weekly': 63, 'gemini_5h': 100, 'gemini_weekly': 53})
        self.assertEqual(readings['claude_5h'].reset, NOW + 900)
        self.assertEqual(readings['gemini_5h'].detail(NOW), '已满额')

    def test_codex_recent_logs_reuse_signature_and_newest_period(self):
        day = datetime.fromtimestamp(NOW, timezone.utc).strftime('%Y/%m/%d')
        directory = self.root / 'sessions'
        folder = directory / day
        folder.mkdir(parents=True)
        first, second = folder / 'one.jsonl', folder / 'two.jsonl'
        first.write_text(json.dumps(record(NOW - 60, primary=(25, 300, NOW + 600),
                                           secondary=(90, 10080, (NOW + 999) * 1000))) + '\n')
        second.write_text('{"rate_limits":BROKEN}\n' +
                          json.dumps(record(NOW - 5, secondary=(10, 300, None))) + '\n' +
                          json.dumps(record(NOW + 600, primary=(1, 300, None))) + '\n' +
                          json.dumps(record(NOW, primary=(5, 60, None))) + '\n')
        log = self.sources.CodexLog()
        with patch.object(log, '_read_file', wraps=log._read_file) as parse:
            one = log.read(directory, NOW)
            self.assertEqual(one['codex_5h'].remaining, 90)
            self.assertEqual(one['codex_weekly'].reset, NOW + 999)
            self.assertEqual(one, log.read(directory, NOW))
            self.assertEqual(parse.call_count, 2)
            mtime = second.stat().st_mtime_ns
            with second.open('a') as stream:
                stream.write(json.dumps(record(NOW, primary=(50, 300, None))) + '\n')
            os.utime(second, ns=(mtime, mtime))
            self.assertEqual(log.read(directory, NOW)['codex_5h'].remaining, 50)
            self.assertEqual(parse.call_count, 3)
            second.unlink()
            self.assertEqual(log.read(directory, NOW)['codex_5h'].remaining, 75)

    def test_countdown_ages_resets_and_open_full_windows(self):
        for offset, label in ((4 * 86400 + 3 * 3600, '4天3时后'), (4 * 3600 + 22 * 60, '4时22分后'),
                              (15 * 60, '15分后'), (59, '<1分后'), (0, '待刷新'), (-1, '待刷新')):
            self.assertEqual(self.sources.format_countdown(NOW + offset, NOW), label)
        reading = self.sources.Reading(100, observed=NOW)
        self.assertEqual(reading.detail(NOW), '已满额')
        self.assertEqual(reading.detail(NOW + self.sources.STALE_AFTER), '待刷新')
        self.assertEqual(self.sources.Reading(100, NOW, NOW).detail(NOW), '待刷新')

    def test_partial_and_offline_cache_round_trip_with_real_sample_timestamp(self):
        reading = self.sources.Reading(75, NOW + 900, NOW)
        weekly = self.sources.Reading(24, observed=NOW + 20)
        with patch.object(self.sources, 'read_battery', return_value=None), \
                patch.object(self.sources.time, 'time', side_effect=[NOW, NOW + 20, NOW + 30]), \
                patch.object(self.sources, 'read_antigravity', side_effect=[
                    {'claude_5h': reading}, {'claude_weekly': weekly}, OSError('offline')]):
            source = self.sources.SnapshotSource()
            self.assertEqual(source.read(), {'claude_5h': reading})
            online = self.sources.SnapshotSource().read()
            offline = self.sources.SnapshotSource().read()
        data = json.loads(source.cache.read_text())
        self.assertEqual(source.cache, self.root / 'state/linux-desktop-widgets/widget-quota-cache.json')
        self.assertEqual(data['claude_5h']['observed'], NOW)
        self.assertTrue(online['claude_5h'].stale)
        self.assertFalse(online['claude_weekly'].stale)
        self.assertTrue(all(sample.stale for sample in offline.values()))
        self.assertEqual(offline['claude_5h'].detail(NOW + 30), '待刷新')

    def test_no_sources_no_percentages_or_cache_write(self):
        with patch.object(self.sources, 'read_battery', return_value=None), \
                patch.object(self.sources.antigravity, 'read_quota', return_value=None):
            source = self.sources.SnapshotSource()
            self.assertEqual(source.read(), {})
            self.assertFalse(source.cache.exists())
            source.cache.parent.mkdir(parents=True)
            source.cache.write_text('{"gemini_5h":{"remaining":-7,"observed":10}}')
            self.assertEqual(source.read(), {})
