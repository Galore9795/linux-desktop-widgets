"""Launch the widget studio or the multi-widget desktop runner."""
import argparse
import hashlib
import os
from pathlib import Path
import sys

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication

from .config import WIDGET_IDS, WidgetSettings, file_lock, state_path
from .desktop_window import DESKTOP_WINDOWS, DesktopRunner, DesktopWindow, STUDIO_ID
from .sources import demo_readings
from .studio import RUNNER_LOCK, WidgetStudio


def _present(window):
    window.showNormal()
    window.raise_()
    window.activateWindow()


def _studio(app, settings, args):
    def create():
        return WidgetStudio(settings, demo=args.demo, theme=args.theme,
                            selected_widget=args.select or 'quota')

    if args.demo:
        window = create()
        window.show()
        try:
            return app.exec()
        finally:
            window.shutdown()

    path = state_path('widgets-studio.lock')
    digest = hashlib.sha256(os.fsencode(path.resolve())).hexdigest()[:24]
    name = f'{STUDIO_ID}-{os.getuid()}-{digest}'
    with file_lock(path, nonblocking=True) as available:
        if not available:
            socket = QLocalSocket()
            socket.connectToServer(name)
            if not socket.waitForConnected(1000):
                return 1
            if args.select:
                socket.write(args.select.encode('utf-8'))
                socket.flush()
                socket.waitForBytesWritten(500)
            socket.disconnectFromServer()
            return 0
        server = QLocalServer()
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        QLocalServer.removeServer(name)
        if not server.listen(name):
            print(server.errorString(), file=sys.stderr)
            return 1
        window = create()

        def activate():
            while server.hasPendingConnections():
                connection = server.nextPendingConnection()
                if connection is not None:
                    if connection.waitForReadyRead(100):
                        payload = bytes(connection.readAll()).decode('utf-8', errors='ignore').strip()
                        if payload in WIDGET_IDS:
                            window.select_widget(payload)
                    connection.disconnectFromServer()
                    connection.deleteLater()
            _present(window)

        server.newConnection.connect(activate)
        window.show()
        try:
            return app.exec()
        finally:
            window.shutdown()
            server.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description='桌面小组件中心')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--manager', action='store_true', help='open the studio (default)')
    mode.add_argument('--runner', action='store_true', help='show the desktop widgets')
    parser.add_argument('--widget', choices=WIDGET_IDS, default='quota',
                        help='widget to capture when used with --runner --screenshot')
    parser.add_argument('--select', choices=WIDGET_IDS, help='select widget in studio')
    parser.add_argument('--demo', action='store_true', help='show sample readings')
    parser.add_argument('--theme', choices=('light', 'dark'))
    parser.add_argument('--screenshot', metavar='PATH', type=Path)
    args = parser.parse_args(argv)
    if args.screenshot:
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

    name = 'linux-desktop-widgets' if args.runner else STUDIO_ID
    app = QApplication([name])
    app.setApplicationName(name)
    app.setDesktopFileName(name)
    settings = WidgetSettings()
    if args.screenshot:
        if args.runner:
            window_type = DESKTOP_WINDOWS.get(args.widget, DesktopWindow)
            window = window_type(settings, demo=args.demo, theme=args.theme, screenshot=True)
            window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
            if args.widget == 'quota':
                window.set_readings(demo_readings() if args.demo else window.feed.source.read())
            elif args.widget == 'system' and not args.demo and window.source is not None:
                window.refresh()
            window.sync_config()
        else:
            window = WidgetStudio(settings, demo=args.demo, theme=args.theme, screenshot=True,
                                  selected_widget=args.select or 'quota')
            window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
            window.show()
        app.processEvents()
        saved = window.grab().save(str(args.screenshot), 'PNG')
        window.shutdown()
        if not saved:
            parser.exit(1, f'Could not save screenshot to {args.screenshot}\n')
        return 0

    if args.runner:
        with file_lock(state_path(RUNNER_LOCK), nonblocking=True) as available:
            if not available:
                return 0
            app.setQuitOnLastWindowClosed(False)
            runner = DesktopRunner(settings, demo=args.demo, theme=args.theme)
            QTimer.singleShot(0, runner.sync_all)
            try:
                return app.exec()
            finally:
                runner.shutdown()
    return _studio(app, settings, args)


if __name__ == '__main__':
    raise SystemExit(main())
