from datetime import datetime, timedelta
from unittest.mock import Mock, patch

from PyQt6.QtCore import QCoreApplication, QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QMouseEvent, QPixmap
from PyQt6.QtTest import QTest

from .support import WidgetTest


class RenderingTests(WidgetTest):
    def setUp(self):
        super().setUp()
        self.app = self.qt_app()
        from desktop_widgets import desktop_window, glass_settings, studio
        from desktop_widgets.config import WidgetSettings
        self.enterContext(patch.object(glass_settings, '_settings', None))
        self.studio = studio
        self.desktop = desktop_window
        self.settings = WidgetSettings()
        preferences = dict(dark=False, contrast=False, motion=False)
        self.enterContext(patch.object(studio, 'desktop_preferences', return_value=preferences))
        self.enterContext(patch.object(desktop_window, 'desktop_preferences', return_value=preferences))

    def _png(self, window, name):
        path = self.root / f'{name}.png'
        self.app.processEvents()
        self.assertTrue(window.grab().save(str(path), 'PNG'))
        image = QImage(str(path))
        self.assertFalse(image.isNull())
        self.assertGreater(path.stat().st_size, 1000)
        return image

    def test_runner_card_draws_both_themes_missing_data_and_low_battery(self):
        from desktop_widgets.sources import Reading, demo_readings
        pixels = {}
        for theme in ('dark', 'light'):
            widget = self.desktop.DesktopWindow(self.settings, demo=True, theme=theme, screenshot=True)
            self.addCleanup(widget.shutdown)
            readings = demo_readings()
            readings['battery'] = Reading(15, status='充电中')
            del readings['codex_weekly']
            widget.set_readings(readings)
            widget.sync_config()
            self.assertTrue(widget.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
            self.assertNotEqual(widget.windowType(), Qt.WindowType.Desktop)
            self.assertIn('Codex 周 暂无数据', widget.accessibleDescription())
            png = self._png(widget, f'runner-{theme}')
            self.assertEqual(png.size(), widget.sizeHint())
            self.assertEqual(png.pixelColor(0, 0).alpha(), 0)
            pixels[theme] = png.pixelColor(png.width() // 2, png.height() - 18)
            self.assertTrue(any(png.pixelColor(x, y).name() == '#ff453a'
                                for x in range(30, 120) for y in range(60, 145)))
        self.assertGreater(pixels['light'].lightness(), pixels['dark'].lightness())

    def test_curated_library_cards_render_and_pomodoro_interacts(self):
        from dataclasses import replace
        from desktop_widgets import ring_card
        clock = self.desktop.ClockDesktopWindow(self.settings, demo=True, screenshot=True)
        self.addCleanup(clock.shutdown)
        self.assertEqual(clock._now().utcoffset(), timedelta(hours=8))
        clock.set_now(datetime(2026, 12, 10, 20, 30))
        clock.sync_config()
        self.assertEqual(clock.sizeHint(), ring_card.window_size_for(384, 184))
        clock_png = self._png(clock, 'card-clock')
        self.assertEqual(clock_png.pixelColor(0, 0).alpha(), 0)
        self.assertIn('2026年12月10日 周四 20:30', clock.accessibleDescription())

        compact_clock = ring_card.window_size_for(184, 184)
        self.settings.update_widget('clock', style='compact')
        clock.sync_config()
        self.assertEqual(clock.sizeHint(), compact_clock)

        sys_card = self.desktop.SystemDesktopWindow(self.settings, demo=True, screenshot=True)
        self.addCleanup(sys_card.shutdown)
        sys_card.sync_config()
        self.assertEqual(sys_card.sizeHint(), ring_card.window_size_for(384, 184))
        sys_card.set_config(replace(sys_card.config, show_disk=False, show_network=False))
        self.assertEqual(sys_card.sizeHint(), ring_card.window_size_for(384, 184))
        sys_png = self._png(sys_card, 'card-system')
        self.assertEqual(sys_png.pixelColor(0, 0).alpha(), 0)
        self.assertIn('CPU 28%', sys_card.accessibleDescription())

        pomo = self.desktop.PomodoroDesktopWindow(self.settings, demo=True, screenshot=True)
        self.addCleanup(pomo.shutdown)
        pomo.sync_config()
        self.assertEqual(pomo.sizeHint(), ring_card.window_size_for(384, 184))
        self._png(pomo, 'card-pomodoro')

        quota = self.desktop.DesktopWindow(self.settings, demo=True, screenshot=True)
        self.addCleanup(quota.shutdown)
        quota.sync_config()
        self.assertEqual(quota.sizeHint(), ring_card.window_size_for(384, 384))
        self.settings.change(layout='single-row')
        quota.sync_config()
        self.assertEqual(quota.sizeHint(), ring_card.window_size_for(784, 184))
        self.settings.change(grid=('battery', 'claude_5h', 'gemini_5h', 'codex_5h',
                                   'claude_weekly', 'gemini_weekly', None, None))
        quota.sync_config()
        self.assertEqual(quota.sizeHint(), ring_card.window_size_for(584, 184))
        self.settings.change(grid=('battery', 'claude_5h', 'gemini_5h', 'codex_5h',
                                   None, None, None, None))
        quota.sync_config()
        self.assertEqual(quota.sizeHint(), ring_card.window_size_for(384, 184))
        self.assertFalse(pomo.running)
        rects = pomo._button_rects(ring_card.card_bounds(pomo.sizeHint()))
        center = rects['toggle'].center()
        for kind in (QMouseEvent.Type.MouseButtonPress, QMouseEvent.Type.MouseButtonRelease):
            button = Qt.MouseButton.LeftButton
            buttons = Qt.MouseButton.NoButton if kind == QMouseEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
            QCoreApplication.sendEvent(pomo, QMouseEvent(kind, center, center, button, buttons, Qt.KeyboardModifier.NoModifier))
        self.assertTrue(pomo.running)
        pomo.trigger('switch')
        self.assertEqual(pomo.phase, 'break')
        pomo.trigger('reset')
        self.assertFalse(pomo.running)

    def test_runner_hot_settings_lock_drag_home_layer_and_visibility(self):
        from desktop_widgets.config import WidgetSettings
        peer = WidgetSettings()
        window = self.desktop.DesktopWindow(self.settings, demo=True, screenshot=False)
        self.addCleanup(window.shutdown)
        with patch.object(window.appearance, 'start'), patch.object(self.desktop, 'set_live_blur'):
            window.sync_config()
            self.assertTrue(window.isVisible())
            home = window.pos()
            for kind, x, y in ((QMouseEvent.Type.MouseButtonPress, 25, 25),
                               (QMouseEvent.Type.MouseMove, -15, 65),
                               (QMouseEvent.Type.MouseButtonRelease, -15, 65)):
                button = Qt.MouseButton.NoButton if kind == QMouseEvent.Type.MouseMove else Qt.MouseButton.LeftButton
                buttons = Qt.MouseButton.NoButton if kind == QMouseEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
                event = QMouseEvent(kind, QPointF(25, 25), QPointF(home.x() + x, home.y() + y),
                                    button, buttons, Qt.KeyboardModifier.NoModifier)
                QCoreApplication.sendEvent(window, event)
            self.assertEqual(self.settings.value.position, (home.x() - 40, home.y() + 40))
            peer.change(locked=True, position=None, layer='above')
            QTest.qWait(50)
            self.assertEqual(window.pos(), home)
            self.assertIsNone(window.drag_offset)
            self.assertTrue(window.config.locked)
            self.assertEqual(window.applied_layer, 'above')
            peer.change(enabled=False)
            QTest.qWait(50)
            self.assertFalse(window.isVisible())
            peer.change(enabled=True, grid=(None,) * 8)
            QTest.qWait(50)
            self.assertFalse(window.isVisible())

    def test_studio_draws_gallery_demo_wallpaper_and_mesh_in_both_themes(self):
        for theme in ('light', 'dark'):
            with self.subTest(theme=theme):
                wallpaper = QPixmap(96, 54)
                wallpaper.fill(QColor('#496887'))
                loader = Mock(return_value=wallpaper if theme == 'light' else QPixmap())
                window = self.studio.WidgetStudio(self.settings, demo=True, theme=theme, screenshot=True,
                                                  wallpaper_reader=loader)
                try:
                    window.show()
                    png = self._png(window, f'studio-{theme}')
                    loader.assert_called_once_with(False)
                    self.assertEqual(window.gallery.wallpaper.isNull(), theme == 'dark')
                    self.assertEqual(window.gallery.card.dark, theme == 'dark')
                    self.assertIn('本机电量 76%', window.gallery.card.accessibleDescription())
                    self.assertEqual(png.pixelColor(2, 2).name(), '#212227' if theme == 'dark' else '#eceef3')
                    window.resize(375, 705)
                    self._png(window, f'studio-{theme}-compact')
                    self.assertEqual(window.columns.direction(), self.studio.QBoxLayout.Direction.TopToBottom)
                    self.assertLessEqual(window.scroller.widget().minimumSizeHint().width(),
                                         window.scroller.viewport().width())
                    self.assertLessEqual(window.gallery.card.width(), window.gallery.width())
                    self.assertGreater(window.scroller.verticalScrollBar().maximum(), 0)
                finally:
                    window.shutdown()

    def test_studio_switches_draw_distinct_states_across_themes(self):
        def switch_colors(control):
            pixmap = control.grab()
            ratio = pixmap.devicePixelRatio()
            image = pixmap.toImage()
            w, h = control.width(), control.height()
            return [image.pixelColor(round(x * ratio), round(y * ratio)).name()
                    for y in range(max(1, h // 2 - 4), min(h, h // 2 + 5))
                    for x in range(max(1, w // 2 - 14), min(w, w // 2 + 15))]

        for theme, contrast in (('dark', False), ('light', False), ('dark', True), ('light', True)):
            with self.subTest(theme=theme, contrast=contrast), \
                    patch.object(self.studio, 'desktop_preferences',
                                 return_value={'dark': theme == 'dark', 'contrast': contrast}):
                window = self.studio.WidgetStudio(self.settings, demo=True, theme=theme, screenshot=True,
                                                  wallpaper_reader=lambda _: QPixmap())
                try:
                    window.show()
                    self.app.processEvents()
                    self.assertTrue(window.enabled.isChecked())
                    self.assertFalse(window.locked.isChecked())
                    palette = self.studio.control_colors(theme == 'dark', contrast)
                    active = palette['ink' if contrast else 'accent']
                    on_pixels = switch_colors(window.enabled)
                    off_pixels = switch_colors(window.locked)
                    self.assertNotEqual(on_pixels, off_pixels)
                    if contrast:
                        # High-contrast: ON fills the left half of the track with ink; OFF fills right half with button.
                        left_x = round((window.enabled.width() / 2 - 10) * window.enabled.devicePixelRatio())
                        right_x = round((window.locked.width() / 2 + 10) * window.locked.devicePixelRatio())
                        cy = round(window.enabled.height() / 2 * window.enabled.devicePixelRatio())
                        on_img = window.enabled.grab().toImage()
                        off_img = window.locked.grab().toImage()
                        self.assertEqual(on_img.pixelColor(left_x, cy).name(), active)
                        self.assertEqual(off_img.pixelColor(right_x, cy).name(), palette['button'])
                    else:
                        self.assertGreater(on_pixels.count(active), len(on_pixels) // 4)
                        self.assertNotIn(active, off_pixels)
                finally:
                    window.shutdown()

    def test_studio_grid_drag_snap_and_widget_library_switching(self):
        from desktop_widgets import glass_settings
        self.settings.change(enabled=False, position=(30, 50))
        service = Mock(available=True)
        service.read.side_effect = lambda finished: finished(False)
        service.set_enabled.side_effect = lambda _, finished: finished(True)
        start_runner = Mock(return_value=True)
        window = self.studio.WidgetStudio(self.settings, autostart=service, start_runner=start_runner,
                                          wallpaper_reader=lambda _: QPixmap(), source=Mock(read=lambda: {}))
        self.addCleanup(window.shutdown)
        with patch.object(self.studio.shutil, 'which', return_value=None), patch.object(window.appearance, 'start'):
            window.show()
        self.app.processEvents()

        enabled = window.enabled
        enabled.setFocus()
        self.assertTrue(enabled.hasFocus())
        QTest.keyClick(enabled, Qt.Key.Key_Space)
        self.assertTrue(self.settings.value.enabled)
        _, _, status, quick = window.catalog_controls['quota']
        self.assertTrue(quick.isChecked())
        self.assertIn('桌面显示中', status.text())
        start_runner.assert_called_once_with()

        # Drag cell 0 onto cell 7 (empty) in SlotGridEditor
        editor = window.grid_editor
        editor.resize(360, editor.sizeHint().height())
        src = editor._cell_rect(0).center()
        dst = editor._cell_rect(7).center()
        QCoreApplication.sendEvent(editor, QMouseEvent(
            QMouseEvent.Type.MouseButtonPress, src, src, Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        QCoreApplication.sendEvent(editor, QMouseEvent(
            QMouseEvent.Type.MouseMove, dst, dst, Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        QCoreApplication.sendEvent(editor, QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease, dst, dst, Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        self.assertIsNone(self.settings.value.grid[0])
        self.assertEqual(self.settings.value.grid[7], 'battery')

        # Switch widget library to clock, system, pomodoro
        for wid in ('clock', 'system', 'pomodoro'):
            window.select_widget(wid)
            self.assertEqual(window.gallery.active_id, wid)
            self.assertEqual(window.custom_stack.currentIndex(), self.studio.WIDGET_IDS.index(wid))

        window.select_widget('quota')
        window.layout_choice.setCurrentIndex(window.layout_choice.findData('single-row'))
        self.assertEqual(len(window.gallery.card.config.rows()), 1)
        window.layer_choice.setCurrentIndex(window.layer_choice.findData('above'))
        self.assertEqual(self.settings.value.layer, 'above')
        window.theme_choice.setCurrentIndex(window.theme_choice.findData('dark'))
        self.assertEqual(self.settings.value.theme, 'dark')
        self.assertFalse(window.gallery.card.dark)
        window.preview_theme.setCurrentIndex(window.preview_theme.findData('dark'))
        self.assertTrue(window.gallery.card.dark)
        window.preview_data.setCurrentIndex(window.preview_data.findData('demo'))
        self.assertIn('Claude/GPT 5h 68%', window.gallery.card.accessibleDescription())
        window.slider.setValue(35)
        QTest.qWait(160)
        self.assertEqual(glass_settings.read_transparency(), 35)
        glass_settings.write_transparency(54)
        self.assertTrue(self._wait(lambda: window.slider.value() == 54))
        window._change_selected(position=None)
        self.assertIsNone(self.settings.value.position)

    def test_transient_monitor_shift_preserves_saved_position_and_locked_state(self):
        self.settings.change(position=(16, 243), locked=True)
        window = self.desktop.DesktopWindow(self.settings, demo=True, screenshot=False)
        self.addCleanup(window.shutdown)
        areas = [(2560, 28, 2560, 1412)]
        with patch.object(window.appearance, 'start'), \
                patch.object(self.desktop, 'set_live_blur'), \
                patch.object(window, '_workareas', side_effect=lambda: list(areas)):
            window.sync_config()
            # Clamped temporarily to shifted monitor, but saved config stays untouched.
            self.assertEqual((window.x(), window.y()), (2560, 243))
            self.assertEqual(self.settings.value.position, (16, 243))
            self.assertTrue(self.settings.value.locked)
            # Once DP-0 settles back to origin, window returns to its saved left position.
            areas[:] = [(0, 28, 2560, 1412)]
            window._apply_screen_change()
            self.assertEqual((window.x(), window.y()), (16, 243))
            self.assertEqual(self.settings.value.position, (16, 243))
            self.assertTrue(self.settings.value.locked)

    def test_live_blur_retries_after_initial_boot_failure(self):
        window = self.desktop.DesktopWindow(self.settings, demo=True, screenshot=False)
        self.addCleanup(window.shutdown)
        outcomes = iter([False, True])

        def fake_blur(_owner, _token, _bounds, _radius, ready):
            ready(next(outcomes))

        with patch.object(window.appearance, 'start'), \
                patch.object(self.desktop, 'BLUR_RETRY_MS', (15, 30)), \
                patch.object(self.desktop, 'set_live_blur', side_effect=fake_blur) as call_blur:
            window.sync_config()
            window._request_blur()
            self.assertFalse(window.live_blur)
            self.assertTrue(self._wait(lambda: window.live_blur))
            self.assertEqual(call_blur.call_count, 2)

    def _wait(self, predicate):
        for _ in range(60):
            if predicate():
                return True
            QTest.qWait(10)
        return predicate()
