"""Poll blocking local quota and system metric sources off the Qt event loop."""
import logging

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, QTimer, pyqtSignal

from .sources import Reading, SnapshotSource, SystemMetricsSource, demo_readings


class _ReadJob(QRunnable):
    def __init__(self, source, metrics, finished):
        super().__init__()
        self.source = source
        self.metrics = metrics
        self.finished = finished

    def run(self):
        readings = {}
        try:
            readings = dict(self.source.read())
            if self.metrics is not None:
                sys_metrics = self.metrics.read()
                if sys_metrics.cpu_percent is not None:
                    status = f'{sys_metrics.cpu_temp}°C' if sys_metrics.cpu_temp else ''
                    readings.setdefault('cpu', Reading(sys_metrics.cpu_percent, status=status))
                if sys_metrics.mem_percent is not None:
                    status = f'{sys_metrics.mem_used_gb:.1f}/{sys_metrics.mem_total_gb:.0f}G'
                    readings.setdefault('memory', Reading(sys_metrics.mem_percent, status=status))
        except Exception:
            logging.exception('Could not refresh widget readings')
        finally:
            self.finished.emit(readings)


class QuotaFeed(QObject):
    changed = pyqtSignal(dict)
    tick = pyqtSignal()
    _finished = pyqtSignal(dict)

    def __init__(self, parent, *, demo=False, source=None):
        super().__init__(parent)
        self.demo = demo
        self.source = source if source is not None else SnapshotSource()
        self.metrics = SystemMetricsSource() if source is None else None
        if self.metrics is not None:
            self.metrics.read()
        self.pool = QThreadPool(self)
        self.running = False
        self.pending = False
        self.poll = QTimer(self)
        self.poll.setInterval(45_000)
        self.poll.timeout.connect(self.refresh)
        self.clock = QTimer(self)
        self.clock.setInterval(60_000)
        self.clock.timeout.connect(self.tick)
        self._finished.connect(self._publish)

    def start(self, *, immediate=True):
        self.poll.start()
        self.clock.start()
        if immediate:
            self.refresh()

    def stop(self):
        self.poll.stop()
        self.clock.stop()
        self.pending = False

    def refresh(self):
        if self.demo:
            self.changed.emit(demo_readings())
        elif self.running:
            self.pending = True
        else:
            self.running = True
            self.pool.start(_ReadJob(self.source, self.metrics, self._finished))

    def _publish(self, readings):
        self.running = False
        self.changed.emit(readings)
        if self.pending:
            self.pending = False
            self.refresh()
