"""Multi-widget desktop runner, macOS X11 desktop placement, and context actions."""
import logging
from pathlib import Path
import sys
import time
import uuid

from PyQt6.QtCore import QProcess, QSize, Qt, QTimer
from PyQt6.QtGui import QAction
from PyQt6.QtNetwork import QLocalSocket
from PyQt6.QtWidgets import QApplication

from . import window_activation
from .appearance import AppearanceMonitor, desktop_preferences
from .desktop_backdrop import set_live_blur
from .glass import GlassMenu, decorate_menu
from .cards import ClockCalendarCard, PomodoroCard, SystemMonitorCard
from .config import resolve_glass_position
from .feed import QuotaFeed
from .ring_card import GRID_GAP, QuotaRingCard, SHADOW, effective_dark
from .sources import SystemMetricsSource
from .x11_layer import X11Layer

TITLE = '桌面小组件中心'
STUDIO_ID = 'linux-desktop-widgets-studio'
ROOT = Path(__file__).resolve().parents[1]
STACK_OFFSETS = {'quota': 0, 'clock': 400, 'system': 600, 'pomodoro': 800}
BLUR_RETRY_MS = (400, 1000, 2000, 3500, 5000)


def launch_manager(timestamp=0, widget_id=None, socket_name=None):
    if socket_name:
        socket = QLocalSocket()
        socket.connectToServer(socket_name)
        if socket.waitForConnected(250):
            if widget_id:
                socket.write(widget_id.encode('utf-8'))
                socket.flush()
                socket.waitForBytesWritten(250)
            socket.disconnectFromServer()
            return
    platform = QApplication.platformName()
    if platform in ('wayland', 'xcb'):
        if window_activation.request_activation((STUDIO_ID,), TITLE) == 'activated' and not widget_id:
            return
    if platform == 'xcb' and timestamp and not widget_id:
        window = window_activation.find_window((STUDIO_ID,), TITLE)
        if window:
            activator = window_activation.InputShape()
            try:
                if activator.activate_window(window, timestamp):
                    return
            finally:
                activator.close()
    args = ['-m', 'desktop_widgets', '--manager']
    if widget_id:
        args.extend(['--select', widget_id])
    QProcess.startDetached(sys.executable, args, str(ROOT))


class _DesktopWindowMixin:
    widget_id = 'quota'

    def _init_desktop(self, settings, *, theme=None, screenshot=False, sibling_rects=None):
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWindowRole('linreburn-glass-menu')
        self.setWindowTitle(f'linreburn-glass-{uuid.uuid4().hex}')
        self.settings = settings
        self.theme = theme
        self.screenshot = screenshot
        self.sibling_rects = sibling_rects
        self.drag_offset = None
        self._pressed_hit = None
        self.applied_layer = None
        self.blur_request = 0
        self._blur_retries = 0
        self.x11 = X11Layer(self) if not screenshot and QApplication.platformName() == 'xcb' else None
        self.blur_timer = QTimer(self)
        self.blur_timer.setSingleShot(True)
        self.blur_timer.setInterval(80)
        self.blur_timer.timeout.connect(self._request_blur)
        self._screen_timer = QTimer(self)
        self._screen_timer.setSingleShot(True)
        self._screen_timer.setInterval(200)
        self._screen_timer.timeout.connect(self._apply_screen_change)
        self.appearance = AppearanceMonitor(self)
        self.appearance.changed.connect(self.refresh_appearance)
        self.settings.changed.connect(self.sync_config)
        app = QApplication.instance()
        assert isinstance(app, QApplication)
        app.screenAdded.connect(self._watch_screen)
        app.screenRemoved.connect(self._screen_changed)
        app.primaryScreenChanged.connect(self._screen_changed)
        for screen in app.screens():
            self._watch_screen(screen, update=False)

    def _widget_config(self):
        return self.settings.value.widget_config(self.widget_id)

    def _watch_screen(self, screen, *, update=True):
        screen.availableGeometryChanged.connect(self._screen_changed)
        if update:
            self._screen_changed()

    def _screen_changed(self, *_):
        if self.drag_offset is None and not self.screenshot:
            self._screen_timer.start()

    def _apply_screen_change(self):
        if self.drag_offset is None:
            self.place()
            if self.isVisible() and not self.screenshot:
                self._schedule_blur(reset_retries=True)
                if self.x11:
                    QTimer.singleShot(0, self.x11.restack)
                    QTimer.singleShot(1500, self.x11.restack)

    @staticmethod
    def _workareas():
        primary = QApplication.primaryScreen()
        screens = ([primary] + [s for s in QApplication.screens() if s != primary]) if primary else []
        areas = [screen.availableGeometry().getRect() for screen in screens]
        return [area for area in areas if area[2] >= 100 and area[3] >= 100]

    def place(self):
        areas = self._workareas()
        hint = self.sizeHint()
        position = self._widget_config().position
        if areas:
            width, height = areas[0][2:]
            scale = min(1., width / max(1, hint.width()), height / max(1, hint.height()))
            hint = QSize(max(1, int(hint.width() * scale)), max(1, int(hint.height() * scale)))
        self.setFixedSize(hint)
        siblings = (self.sibling_rects(self.widget_id)
                    if self.sibling_rects is not None and not self.screenshot else ())
        target = resolve_glass_position(
            position, (hint.width(), hint.height()), siblings, areas,
            shadow_x=SHADOW, shadow_top=6,
            stack_offset=STACK_OFFSETS.get(self.widget_id, 0),
            gap=GRID_GAP, snap=False,
        )
        self.move(*target)

    def _should_show(self, cfg):
        return self.screenshot or cfg.enabled

    def sync_config(self):
        cfg = self._widget_config()
        if cfg.locked:
            self.drag_offset = None
        self.set_config(cfg)
        visible = self._should_show(cfg)
        if self.isVisible() and (not visible or self.applied_layer != cfg.layer):
            self.hide()
            if self.x11:
                self.x11.window = None
                self.destroy()
        if self.drag_offset is None:
            self.place()
        self.refresh_appearance()
        if visible and not self.isVisible():
            self.applied_layer = cfg.layer
            if self.x11:
                window = int(self.winId())
                QApplication.sync()
                self.x11.apply(window, cfg.layer)
            elif not self.screenshot:
                self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, cfg.layer == 'above')
            self.show()
            if self.x11:
                QTimer.singleShot(0, self.x11.restack)
                QTimer.singleShot(1500, self.x11.restack)

    def refresh_appearance(self):
        cfg = self._widget_config()
        theme = self.theme or cfg.theme
        preferences = desktop_preferences(int(time.monotonic() / 2))
        self.set_appearance(effective_dark(theme, preferences), preferences['contrast'])

    def _schedule_blur(self, delay_ms=80, *, reset_retries=False):
        if reset_retries:
            self._blur_retries = 0
        self.blur_timer.start(delay_ms)

    def showEvent(self, event):
        super().showEvent(event)
        if not self.screenshot:
            self.appearance.start()
            self._schedule_blur(reset_retries=True)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.appearance.stop()
        self.blur_timer.stop()
        self._screen_timer.stop()
        self.blur_request += 1
        self._blur_retries = 0
        self.live_blur = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.isVisible() and not self.screenshot:
            self._schedule_blur(reset_retries=True)

    def _request_blur(self):
        if not self.isVisible() or self.screenshot:
            return
        bounds, radius = self.glass_region()
        self.blur_request += 1
        request = self.blur_request
        set_live_blur(self, self.windowTitle(), bounds, radius,
                      lambda available: self._blur_ready(request, available))

    def _blur_ready(self, request, available):
        if request != self.blur_request:
            return
        self.live_blur = self.isVisible() and available
        self.update()
        if self.isVisible() and not available and self._blur_retries < len(BLUR_RETRY_MS):
            delay = BLUR_RETRY_MS[self._blur_retries]
            self._blur_retries += 1
            self._schedule_blur(delay)
        elif available:
            self._blur_retries = 0

    def _change(self, **values):
        try:
            self.settings.update_widget(self.widget_id, **values)
        except OSError as error:
            logging.warning('Could not write widget preferences: %s', error)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self.interactive_hit(event.position())
            if hit is not None:
                self._pressed_hit = hit
                event.accept()
                return
            if not self._widget_config().locked:
                self.drag_offset = event.globalPosition().toPoint() - self.pos()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self.drag_offset)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._pressed_hit is not None:
            hit = self._pressed_hit
            self._pressed_hit = None
            if self.interactive_hit(event.position()) == hit:
                self.trigger(hit)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self.drag_offset is not None:
            self.drag_offset = None
            position = self.pos()
            raw = (position.x(), position.y())
            siblings = self.sibling_rects(self.widget_id) if self.sibling_rects is not None else ()
            target = resolve_glass_position(
                raw, (self.width(), self.height()), siblings, self._workareas(),
                shadow_x=SHADOW, shadow_top=6,
                stack_offset=STACK_OFFSETS.get(self.widget_id, 0),
                gap=GRID_GAP, snap=True,
            )
            self.move(*target)
            self._change(position=target)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def _add_context_actions(self, menu):
        pass

    def contextMenuEvent(self, event):
        self.settings.reload()
        cfg = self._widget_config()
        theme = {'light': 'light', 'dark': 'dark'}.get(self.theme or cfg.theme, 'auto')
        menu = GlassMenu(parent=self, preferences={'menuAppearance': theme})
        self._add_context_actions(menu)
        lock = QAction('锁定位置', menu)
        menu.addAction(lock)
        lock.setCheckable(True)
        lock.setChecked(cfg.locked)
        lock.triggered.connect(lambda checked: self._change(locked=checked))
        manage = QAction('管理与设置…', menu)
        menu.addAction(manage)
        menu.addSeparator()
        menu.addAction('隐藏此小组件', lambda: self._change(enabled=False))
        decorate_menu(menu)
        if menu.exec(event.globalPos()) == manage:
            timestamp = menu.input_timestamp
            widget_id = self.widget_id
            QTimer.singleShot(0, lambda: launch_manager(timestamp, widget_id))
        menu.deleteLater()

    def shutdown(self):
        self.hide()
        if self.x11:
            self.x11.close()


class DesktopWindow(_DesktopWindowMixin, QuotaRingCard):
    widget_id = 'quota'

    def __init__(self, settings, *, demo=False, theme=None, screenshot=False, sibling_rects=None):
        super().__init__()
        self.feed = QuotaFeed(self, demo=demo)
        self.feed.changed.connect(self.set_readings)
        self.feed.tick.connect(self.refresh_text)
        self._init_desktop(settings, theme=theme, screenshot=screenshot, sibling_rects=sibling_rects)

    def _should_show(self, cfg):
        return self.screenshot or (cfg.enabled and bool(cfg.rows()))

    def showEvent(self, event):
        super().showEvent(event)
        if not self.screenshot:
            self.feed.start()

    def hideEvent(self, event):
        self.feed.stop()
        super().hideEvent(event)

    def _add_context_actions(self, menu):
        menu.addAction('立即刷新额度', self.feed.refresh)

    def shutdown(self):
        super().shutdown()
        self.feed.pool.waitForDone()


class ClockDesktopWindow(_DesktopWindowMixin, ClockCalendarCard):
    widget_id = 'clock'

    def __init__(self, settings, *, demo=False, theme=None, screenshot=False, sibling_rects=None):
        super().__init__()
        self._init_desktop(settings, theme=theme, screenshot=screenshot, sibling_rects=sibling_rects)


class SystemDesktopWindow(_DesktopWindowMixin, SystemMonitorCard):
    widget_id = 'system'

    def __init__(self, settings, *, demo=False, theme=None, screenshot=False, sibling_rects=None):
        super().__init__(demo=demo, source=None if demo else SystemMetricsSource())
        self._init_desktop(settings, theme=theme, screenshot=screenshot, sibling_rects=sibling_rects)

    def _add_context_actions(self, menu):
        menu.addAction('立即刷新', self.refresh)


class PomodoroDesktopWindow(_DesktopWindowMixin, PomodoroCard):
    widget_id = 'pomodoro'

    def __init__(self, settings, *, demo=False, theme=None, screenshot=False, sibling_rects=None):
        super().__init__(demo=demo)
        self._init_desktop(settings, theme=theme, screenshot=screenshot, sibling_rects=sibling_rects)

    def _add_context_actions(self, menu):
        menu.addAction('暂停' if self.running else '开始', lambda: self.trigger('toggle'))
        menu.addAction('重置计时', lambda: self.trigger('reset'))
        menu.addAction('切换专注 / 休息', lambda: self.trigger('switch'))


DESKTOP_WINDOWS = {
    'quota': DesktopWindow,
    'clock': ClockDesktopWindow,
    'system': SystemDesktopWindow,
    'pomodoro': PomodoroDesktopWindow,
}


class DesktopRunner:
    def __init__(self, settings, *, demo=False, theme=None):
        self.windows = {
            widget_id: window_type(settings, demo=demo, theme=theme, sibling_rects=self._sibling_rects)
            for widget_id, window_type in DESKTOP_WINDOWS.items()
        }

    def _sibling_rects(self, own_id):
        rects = []
        for wid, window in self.windows.items():
            if wid != own_id and window.isVisible():
                rects.append((window.x() + SHADOW, window.y() + 6,
                              max(1, window.width() - 2 * SHADOW), max(1, window.height() - SHADOW - 6)))
        return rects

    def sync_all(self):
        for window in self.windows.values():
            window.sync_config()

    def shutdown(self):
        for window in self.windows.values():
            window.shutdown()
