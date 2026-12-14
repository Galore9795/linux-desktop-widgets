"""Keep widget tests away from the desktop user's configuration."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


class WidgetTest(unittest.TestCase):
    app = None

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {
            'HOME': str(self.root),
            'XDG_CONFIG_HOME': str(self.root / 'config'),
            'XDG_DATA_HOME': str(self.root / 'data'),
            'XDG_STATE_HOME': str(self.root / 'state'),
            'DESKTOP_WIDGETS_GLASS_CONFIG': str(self.root / 'glass.json'),
            'DESKTOP_WIDGETS_CODEX_SESSIONS': str(self.root / 'sessions'),
            'QT_QPA_PLATFORM': 'offscreen',
        }))

    def qt_app(self):
        from PyQt6.QtWidgets import QApplication
        if WidgetTest.app is None:
            WidgetTest.app = QApplication.instance() or QApplication(['widget-tests'])
        return WidgetTest.app
