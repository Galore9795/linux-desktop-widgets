"""Shared, live material preferences for the personal glass interfaces."""
import json
import os
from pathlib import Path
import tempfile

from PyQt6.QtCore import QObject, QFileSystemWatcher, pyqtSignal

DEFAULT_TRANSPARENCY = 88


def config_path():
    override = os.environ.get('DESKTOP_WIDGETS_GLASS_CONFIG') or os.environ.get('LINREBURN_GLASS_CONFIG')
    if override:
        return Path(override).expanduser()
    base = Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home()/'.config')))
    return base/'linux-desktop-widgets'/'glass.json'


def normalize(value):
    try:
        value = float(value)
        if not 0 <= value <= 100:
            return DEFAULT_TRANSPARENCY
        return round(value)
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_TRANSPARENCY


def read_transparency(path=None):
    try:
        data = json.loads((path or config_path()).read_text())
        return normalize(data.get('transparency', DEFAULT_TRANSPARENCY))
    except (OSError, ValueError, AttributeError):
        return DEFAULT_TRANSPARENCY


def write_transparency(value, path=None):
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.glass-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump({'version': 1, 'transparency': normalize(value)}, stream)
            stream.write('\n')
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class GlassSettings(QObject):
    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.path = config_path()
        self.transparency = read_transparency(self.path)
        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(self.reload)
        self.watcher.fileChanged.connect(self.reload)
        self._watch()

    @property
    def opacity(self):
        return 1 - self.transparency / 100

    def _watch(self):
        parent = self.path.parent
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        existing = set(self.watcher.files()+self.watcher.directories())
        for path in [parent, self.path]:
            if path.exists() and str(path) not in existing:
                self.watcher.addPath(str(path))

    def reload(self, *_):
        value = read_transparency(self.path)
        self._watch()
        if value != self.transparency:
            self.transparency = value
            self.changed.emit()


_settings = None


def shared_settings():
    global _settings
    if _settings is None:
        _settings = GlassSettings()
    return _settings


def candidate_white_text(samples, transparency):
    """Match the candidate adapter's threshold after the neutral glass tint."""
    try:
        value = float(transparency)
        if not 0 <= value <= 100:
            value = DEFAULT_TRANSPARENCY
    except (TypeError, ValueError):
        value = DEFAULT_TRANSPARENCY
    alpha = 1 - value / 100
    def linear(channel):
        value = (channel * (1 - alpha) + 128 * alpha) / 255
        return value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4
    values = sorted(.2126 * linear(r) + .7152 * linear(g) + .0722 * linear(b)
                    for r, g, b in samples)
    if not values:
        return False
    import math
    return values[math.ceil(len(values) * .9) - 1] <= 1.05 / 4.5 - .05


def candidate_glass_details(transparency):
    """Same row and separator material tokens as the native candidate panel."""
    value = normalize(transparency)
    effective = value * .28
    return dict(selected_row_alpha=.10,
                separator_alpha=.12,
                selected_transparency=effective * .9)
