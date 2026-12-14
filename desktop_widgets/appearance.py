"""GNOME appearance preferences and window-scoped Qt monitoring."""
from functools import lru_cache
import shutil
import subprocess

from PyQt6.QtCore import QObject, QProcess, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication


@lru_cache(maxsize=4)
def desktop_preferences(bucket):
    values = dict(dark=QApplication.palette().color(QApplication.palette().ColorRole.Window).lightness()<128,
                  motion=True, contrast=False)
    if not shutil.which('gsettings'):
        return values
    for schema, key in [
        ('org.gnome.desktop.interface', 'color-scheme'),
        ('org.gnome.desktop.interface', 'enable-animations'),
        ('org.gnome.desktop.interface', 'gtk-theme'),
        ('org.gnome.desktop.a11y.interface', 'high-contrast'),
    ]:
        try:
            value = subprocess.run(['gsettings', 'get', schema, key],
                                   capture_output=True, text=True, timeout=.25).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            continue
        if key == 'color-scheme' and value in ("'default'", "'prefer-light'", "'prefer-dark'"):
            values['dark'] = value == "'prefer-dark'"
        elif key == 'enable-animations' and value == 'false':
            values['motion'] = False
        elif key == 'gtk-theme' and 'highcontrast' in value.lower():
            values['contrast'] = True
        elif key == 'high-contrast':
            values['contrast'] = values['contrast'] or value == 'true'
    return values


class AppearanceMonitor(QObject):
    """Coalesce settings changes; release subprocesses while the window is hidden."""
    changed = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.processes = []
        self.active = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._notify)

    def _notify(self):
        desktop_preferences.cache_clear()
        self.changed.emit()

    def _schedule(self, *_):
        self.timer.start()

    def _read(self, process):
        process.readAllStandardOutput()
        self._schedule()

    def start(self):
        if self.active:
            return
        self.active = True
        signal = getattr(QApplication.styleHints(), "colorSchemeChanged", None)
        if signal is not None:
            signal.connect(self._schedule)
        if shutil.which('gsettings'):
            for arguments in [('monitor', 'org.gnome.desktop.interface'),
                              ('monitor', 'org.gnome.desktop.a11y.interface', 'high-contrast')]:
                process = QProcess(self)
                process.readyReadStandardOutput.connect(lambda p=process: self._read(p))
                process.start('gsettings', list(arguments))
                self.processes.append(process)
        self._notify()

    def stop(self):
        if not self.active:
            return
        self.active = False
        signal = getattr(QApplication.styleHints(), "colorSchemeChanged", None)
        if signal is not None:
            signal.disconnect(self._schedule)
        for process in self.processes:
            process.readyReadStandardOutput.disconnect()
            if process.state() != QProcess.ProcessState.NotRunning:
                process.terminate()
                if not process.waitForFinished(100):
                    process.kill()
                    process.waitForFinished(100)
            process.deleteLater()
        self.processes.clear()
        self.timer.stop()
