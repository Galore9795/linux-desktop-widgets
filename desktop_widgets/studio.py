"""Apple-inspired desktop widget library, live wallpaper gallery, and 8-cell snap editor."""
from dataclasses import dataclass
import shutil
import subprocess
import sys
import time

from PyQt6.QtCore import QPointF, QProcess, QRectF, QSignalBlocker, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import (
    QColor, QFont, QIcon, QImageReader, QLinearGradient, QPainter, QPainterPath, QPalette, QPen,
    QPixmap, QPolygonF, QRadialGradient,
)
from PyQt6.QtWidgets import (
    QBoxLayout, QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from . import paths as core
from .appearance import AppearanceMonitor, desktop_preferences
from .glass import blur_backdrop, symbol
from .glass_settings import shared_settings, write_transparency
from .glass_console import GlassConsole, TransparencySlider, control_colors, interface_font, rounded_path
from .cards import ClockCalendarCard, PomodoroCard, SystemMonitorCard
from .config import (
    DEFAULT_GRID, GRID_COLS, GRID_ROWS, GRID_SIZE, SLOTS, WIDGET_IDS, file_lock, remove_cell,
    snap_move_cell, snap_place_slot, state_path,
)
from .desktop_window import ROOT, TITLE
from .feed import QuotaFeed
from .ring_card import QuotaRingCard, effective_dark, ring_icon
from .sources import SystemMetricsSource, demo_readings, demo_system_metrics

THEMES = (('跟随', 'system'), ('深色', 'dark'), ('浅色', 'light'))
SERVICE = 'linux-desktop-widgets.service'
RUNNER_LOCK = 'widgets-runner.lock'
BACKGROUND = 'org.gnome.desktop.background'


@dataclass(frozen=True)
class WidgetEntry:
    name: str
    icon: str
    badge_color: str
    card: type[QWidget]
    has_data_mode: bool = False


WIDGETS = {
    'quota': WidgetEntry('AI 额度与电量', 'laptop', '#0A84FF', QuotaRingCard, has_data_mode=True),
    'clock': WidgetEntry('时钟与月历', 'clock', '#FF453A', ClockCalendarCard),
    'system': WidgetEntry('系统性能监控', 'system', '#AF52DE', SystemMonitorCard, has_data_mode=True),
    'pomodoro': WidgetEntry('专注番茄钟', 'pomodoro', '#FF6B4A', PomodoroCard),
}


class SegmentedControl(QWidget):
    """macOS-style pill segmented selector compatible with QComboBox's data API."""
    currentIndexChanged = pyqtSignal(int)

    def __init__(self, options=(), accessible_name='', parent=None):
        super().__init__(parent)
        self._items: list[tuple[str, object]] = []
        self._index = -1
        self._hover = -1
        self.colors = control_colors(False, False)
        self.dark = False
        self.high_contrast = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        if accessible_name:
            self.setAccessibleName(accessible_name)
        for text, data in options:
            self.addItem(text, data)

    def addItem(self, text: str, data=None):
        self._items.append((text, data))
        if self._index < 0:
            self._index = 0
        self.updateGeometry()
        self.update()

    def count(self) -> int:
        return len(self._items)

    def currentIndex(self) -> int:
        return self._index

    def currentData(self):
        if 0 <= self._index < len(self._items):
            return self._items[self._index][1]
        return None

    def findData(self, value) -> int:
        for idx, (_, data) in enumerate(self._items):
            if data == value:
                return idx
        return -1

    def setCurrentIndex(self, index: int):
        if not 0 <= index < len(self._items) or index == self._index:
            return
        self._index = index
        self.update()
        if not self.signalsBlocked():
            self.currentIndexChanged.emit(index)

    def set_appearance(self, colors, dark, high_contrast):
        self.colors = colors
        self.dark = dark
        self.high_contrast = high_contrast
        self.update()

    def sizeHint(self):
        if not self._items:
            return QSize(64, 28)
        fm = self.fontMetrics()
        seg_w = max(fm.horizontalAdvance(text) + 20 for text, _ in self._items)
        return QSize(max(44, seg_w) * len(self._items) + 6, 28)

    def minimumSizeHint(self):
        return self.sizeHint()

    def _segment_rect(self, index: int) -> QRectF:
        count = max(1, len(self._items))
        inner = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        w = inner.width() / count
        return QRectF(inner.left() + index * w, inner.top(), w, inner.height())

    def _index_at(self, pos) -> int:
        if not self._items:
            return -1
        for idx in range(len(self._items)):
            if self._segment_rect(idx).contains(QPointF(pos)):
                return idx
        return -1

    def mouseMoveEvent(self, event):
        hovered = self._index_at(event.position())
        if hovered != self._hover:
            self._hover = hovered
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self._hover != -1:
            self._hover = -1
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            idx = self._index_at(event.position())
            if idx >= 0:
                self.setCurrentIndex(idx)
                event.accept()
                return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Up) and self._index > 0:
            self.setCurrentIndex(self._index - 1)
            event.accept()
        elif event.key() in (Qt.Key.Key_Right, Qt.Key.Key_Down) and self._index + 1 < len(self._items):
            self.setCurrentIndex(self._index + 1)
            event.accept()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self.colors
        bounds = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        if self.high_contrast:
            track = QColor(c['group'])
            track_border = QColor(c['border'])
        else:
            track = QColor('#2b2d34' if self.dark else '#e4e6ec')
            track_border = QColor('#3b3e48' if self.dark else '#d3d6df')
        painter.setBrush(track)
        painter.setPen(QPen(track_border, 1))
        painter.drawRoundedRect(bounds, 8, 8)

        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(c['primary_focus']), 1.5))
            painter.drawRoundedRect(bounds.adjusted(1, 1, -1, -1), 7, 7)

        for idx, (text, _) in enumerate(self._items):
            rect = self._segment_rect(idx)
            active = idx == self._index
            if active:
                if self.high_contrast:
                    pill_bg, pill_fg, pill_edge = QColor(c['ink']), QColor(c['background']), QColor(c['ink'])
                else:
                    pill_bg = QColor('#434652' if self.dark else '#ffffff')
                    pill_fg = QColor(c['ink'])
                    pill_edge = QColor('#585c6b' if self.dark else '#d0d3dc')
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(0, 0, 0, 28 if self.dark else 16))
                    painter.drawRoundedRect(rect.translated(0, 1), 6, 6)
                painter.setBrush(pill_bg)
                painter.setPen(QPen(pill_edge, 1))
                painter.drawRoundedRect(rect, 6, 6)
            else:
                if idx == self._hover:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(255, 255, 255, 16) if self.dark else QColor(0, 0, 0, 10))
                    painter.drawRoundedRect(rect, 6, 6)
                pill_fg = QColor(c['ink'] if self.high_contrast else c['secondary'])
            painter.setFont(interface_font(12, QFont.Weight.DemiBold if active else QFont.Weight.Medium))
            painter.setPen(pill_fg)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.end()


class StudioSwitch(QCheckBox):
    """macOS-style pill toggle switch retaining QCheckBox signal/accessibility semantics."""

    def __init__(self, text='', parent=None):
        super().__init__(text, parent)
        self.colors = control_colors(False, False)
        self.dark = False
        self.high_contrast = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def set_appearance(self, colors, dark, high_contrast):
        self.colors = colors
        self.dark = dark
        self.high_contrast = high_contrast
        self.update()

    def sizeHint(self):
        return QSize(42, 24)

    def minimumSizeHint(self):
        return self.sizeHint()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self.colors
        checked = self.isChecked()
        enabled = self.isEnabled()
        if not enabled:
            painter.setOpacity(.55)

        track = QRectF((self.width() - 38) / 2, (self.height() - 22) / 2, 38, 22)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(c['primary_focus']), 1.5))
            painter.drawRoundedRect(track.adjusted(-2, -2, 2, 2), 13, 13)

        if self.high_contrast:
            bg = QColor(c['ink'] if checked else c['button'])
            edge = QColor(c['ink'])
            thumb = QColor(c['background'] if checked else c['ink'])
        else:
            bg = QColor(c['accent'] if checked else ('#3c3f49' if self.dark else '#d1d4dc'))
            if self.underMouse() and enabled:
                bg = bg.lighter(108 if self.dark else 96)
            edge = QColor(bg if checked else ('#4e525f' if self.dark else '#c2c5cf'))
            thumb = QColor('#ffffff')

        painter.setBrush(bg)
        painter.setPen(QPen(edge, 1))
        painter.drawRoundedRect(track, 11, 11)

        tx = track.right() - 20 if checked else track.left() + 2
        knob = QRectF(tx, track.top() + 2, 18, 18)
        if not self.high_contrast:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 42))
            painter.drawEllipse(knob.translated(0, 1))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(thumb)
        painter.drawEllipse(knob)
        painter.end()


class StudioCheckBox(QCheckBox):
    def __init__(self, text=''):
        super().__init__(text)
        self.colors = control_colors(False, False)
        self.high_contrast = False
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def set_appearance(self, colors, high_contrast):
        self.colors = colors
        self.high_contrast = high_contrast
        self.update()

    def paintEvent(self, event):
        option = self._option()
        style = self.style()
        assert style is not None
        from PyQt6.QtWidgets import QStyle
        indicator = QRectF(style.subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._paint_indicator(painter, indicator, option.state)
        if self.text():
            option.rect = style.subElementRect(QStyle.SubElement.SE_CheckBoxContents, option, self)
            style.drawControl(QStyle.ControlElement.CE_CheckBoxLabel, option, painter, self)
        painter.end()

    def _option(self):
        from PyQt6.QtWidgets import QStyleOptionButton
        option = QStyleOptionButton()
        self.initStyleOption(option)
        return option

    def _paint_indicator(self, painter, rect, state):
        from PyQt6.QtWidgets import QStyle
        colors = self.colors
        flags = QStyle.StateFlag
        checked = bool(state & (flags.State_On | flags.State_NoChange))
        interaction = ''
        if state & flags.State_Enabled:
            if state & flags.State_Sunken:
                interaction = 'pressed'
            elif state & flags.State_MouseOver:
                interaction = 'hover'

        if checked and self.high_contrast:
            fill, border = colors['ink'], colors[interaction or 'ink']
        elif checked:
            fill = border = colors[f'accent_{interaction}' if interaction else 'accent']
        else:
            fill, border = colors[interaction or 'button'], colors['button_border']

        painter.save()
        if not state & flags.State_Enabled:
            painter.setOpacity(.65)
        if state & flags.State_HasFocus:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(colors['primary_focus']), 1.5))
            painter.drawRoundedRect(rect.adjusted(-2, -2, 2, 2), 6, 6)

        painter.translate(rect.topLeft())
        width = 2 if self.high_contrast else 1
        inset = width / 2
        painter.setBrush(QColor(fill))
        painter.setPen(QPen(QColor(border), width))
        painter.drawRoundedRect(QRectF(inset, inset, rect.width() - width, rect.height() - width), 4.5, 4.5)
        if checked:
            mark = colors['background' if self.high_contrast else 'accent_ink']
            painter.setPen(QPen(QColor(mark), 2.2, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.drawPolyline(QPolygonF([QPointF(4, 8), QPointF(7, 11), QPointF(12, 5)]))
        painter.restore()


class SlotGridEditor(QWidget):
    """Interactive 4x2 8-cell grid with drag-and-snap to the nearest empty cell."""
    gridChanged = pyqtSignal(tuple)

    CELL_H = 54
    GRID_GAP = 8
    CHIP_H = 26

    def __init__(self, parent=None):
        super().__init__(parent)
        self.grid: tuple[str | None, ...] = DEFAULT_GRID
        self.colors = control_colors(False, False)
        self.dark = False
        self.high_contrast = False
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName('8 格环形排布编辑器')
        self._drag_src: tuple[str, int | str] | None = None
        self._drag_start = QPointF()
        self._drag_pos = QPointF()
        self._dragging = False
        self._snap_idx: int | None = None
        self._hover_idx: int | None = None
        self._hover_remove: int | None = None
        self._tray_rects: list[tuple[str, QRectF]] = []

    def set_grid(self, grid: tuple[str | None, ...]):
        if tuple(grid) != self.grid:
            self.grid = tuple(grid)
            self.updateGeometry()
            self.update()

    def set_appearance(self, colors, dark, high_contrast):
        self.colors = colors
        self.dark = dark
        self.high_contrast = high_contrast
        self.update()

    def unplaced_slots(self) -> list[str]:
        placed = {key for key in self.grid if key is not None}
        return [key for key in SLOTS if key not in placed]

    def sizeHint(self):
        grid_h = GRID_ROWS * self.CELL_H + (GRID_ROWS - 1) * self.GRID_GAP
        tray_h = 56 if self.unplaced_slots() else 26
        return QSize(300, grid_h + 12 + tray_h)

    def minimumSizeHint(self):
        grid_h = GRID_ROWS * self.CELL_H + (GRID_ROWS - 1) * self.GRID_GAP
        tray_h = 56 if self.unplaced_slots() else 26
        return QSize(220, grid_h + 12 + tray_h)

    def _cell_rect(self, index: int) -> QRectF:
        col, row = index % GRID_COLS, index // GRID_COLS
        w = max(48.0, (self.width() - (GRID_COLS - 1) * self.GRID_GAP) / GRID_COLS)
        return QRectF(col * (w + self.GRID_GAP), row * (self.CELL_H + self.GRID_GAP), w, self.CELL_H)

    def _remove_rect(self, cell: QRectF) -> QRectF:
        return QRectF(cell.right() - 18, cell.top() + 3, 15, 15)

    def _nearest_cell_at(self, pos: QPointF) -> int | None:
        grid_bottom = GRID_ROWS * self.CELL_H + (GRID_ROWS - 1) * self.GRID_GAP
        if pos.y() > grid_bottom + 20:
            return None
        best_idx = 0
        best_dist = float('inf')
        for idx in range(GRID_SIZE):
            c = self._cell_rect(idx).center()
            dist = (c.x() - pos.x()) ** 2 + (c.y() - pos.y()) ** 2
            if dist < best_dist:
                best_dist = dist
                best_idx = idx
        return best_idx

    def _compute_tray_rects(self) -> list[tuple[str, QRectF]]:
        y = GRID_ROWS * self.CELL_H + (GRID_ROWS - 1) * self.GRID_GAP + 30
        x = 0.0
        rects: list[tuple[str, QRectF]] = []
        fm = self.fontMetrics()
        max_w = max(120, self.width())
        for key in self.unplaced_slots():
            w = fm.horizontalAdvance(SLOTS[key].short_label) + 34
            if x > 0 and x + w > max_w:
                x = 0.0
                y += self.CHIP_H + 6
            rects.append((key, QRectF(x, y, w, self.CHIP_H)))
            x += w + 8
        return rects

    def _snap_preview_for(self, pos: QPointF) -> int | None:
        if self._drag_src is None:
            return None
        hovered = self._nearest_cell_at(pos)
        if hovered is None:
            return None
        kind, value = self._drag_src
        if kind == 'cell':
            assert isinstance(value, int)
            from .config import nearest_empty_cell
            dest = nearest_empty_cell(self.grid, hovered, exclude_idx=value)
            return dest if dest is not None else hovered
        from .config import nearest_empty_cell
        return nearest_empty_cell(self.grid, hovered)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            for idx in range(GRID_SIZE):
                cell = self._cell_rect(idx)
                if self.grid[idx] is not None and self._remove_rect(cell).contains(pos):
                    self.gridChanged.emit(remove_cell(self.grid, idx))
                    event.accept()
                    return
                if self.grid[idx] is not None and cell.contains(pos):
                    self._drag_src = ('cell', idx)
                    self._drag_start = pos
                    self._drag_pos = pos
                    self._dragging = False
                    self._snap_idx = idx
                    event.accept()
                    return
            for key, rect in self._compute_tray_rects():
                if rect.contains(pos):
                    self._drag_src = ('tray', key)
                    self._drag_start = pos
                    self._drag_pos = pos
                    self._dragging = False
                    self._snap_idx = None
                    event.accept()
                    return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self._drag_src is not None:
            if not self._dragging and (pos - self._drag_start).manhattanLength() > 5:
                self._dragging = True
            self._drag_pos = pos
            if self._dragging:
                self._snap_idx = self._snap_preview_for(pos)
            self.update()
            event.accept()
            return
        hover_idx = None
        hover_remove = None
        for idx in range(GRID_SIZE):
            cell = self._cell_rect(idx)
            if cell.contains(pos):
                hover_idx = idx
                if self.grid[idx] is not None and self._remove_rect(cell).contains(pos):
                    hover_remove = idx
                break
        if hover_idx != self._hover_idx or hover_remove != self._hover_remove:
            self._hover_idx, self._hover_remove = hover_idx, hover_remove
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._drag_src is not None:
            src = self._drag_src
            was_dragging = self._dragging
            pos = event.position()
            self._drag_src = None
            self._dragging = False
            self._snap_idx = None
            if src[0] == 'cell':
                src_idx = src[1]
                assert isinstance(src_idx, int)
                if was_dragging:
                    hovered = self._nearest_cell_at(pos)
                    if hovered is not None and hovered != src_idx:
                        updated = snap_move_cell(self.grid, src_idx, hovered)
                        if updated != self.grid:
                            self.gridChanged.emit(updated)
            else:
                slot_key = str(src[1])
                if was_dragging:
                    hovered = self._nearest_cell_at(pos)
                    if hovered is not None:
                        updated = snap_place_slot(self.grid, slot_key, hovered)
                        if updated != self.grid:
                            self.gridChanged.emit(updated)
                else:
                    updated = snap_place_slot(self.grid, slot_key)
                    if updated != self.grid:
                        self.gridChanged.emit(updated)
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event):
        self._hover_idx = self._hover_remove = None
        self.update()
        super().leaveEvent(event)

    def _paint_slot_card(self, painter, rect: QRectF, key: str, *, ghost=False, highlight=False):
        c = self.colors
        slot = SLOTS[key]
        painter.save()
        if ghost:
            painter.setOpacity(.88)
        fill = QColor('#343742' if self.dark else '#ffffff') if not self.high_contrast else QColor(c['group'])
        edge = QColor(c['accent'] if highlight else ('#4a4e5d' if self.dark else '#d5d8e2'))
        if self.high_contrast:
            edge = QColor(c['ink'])
        painter.setBrush(fill)
        painter.setPen(QPen(edge, 1.5 if highlight else 1))
        painter.drawRoundedRect(rect, 10, 10)

        badge = QRectF(rect.left() + 8, rect.top() + 8, 18, 18)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(slot.color))
        painter.drawRoundedRect(badge, 6, 6)
        ring_icon(slot.icon, '#ffffff').render(painter, badge.adjusted(3, 3, -3, -3))

        painter.setFont(interface_font(11, QFont.Weight.Medium))
        painter.setPen(QColor(c['ink']))
        painter.drawText(QRectF(rect.left() + 6, rect.bottom() - 22, rect.width() - 12, 16),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, slot.short_label)
        painter.restore()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self.colors
        drag_cell = self._drag_src[1] if (self._dragging and self._drag_src and self._drag_src[0] == 'cell') else None

        for idx in range(GRID_SIZE):
            rect = self._cell_rect(idx)
            key = self.grid[idx]
            is_snap = self._dragging and self._snap_idx == idx

            if key is None or idx == drag_cell:
                pen = QPen(QColor(c['accent'] if is_snap else c['border']),
                           1.8 if is_snap else 1.1, Qt.PenStyle.DashLine)
                painter.setPen(pen)
                if is_snap:
                    accent = QColor(c['accent'])
                    accent.setAlpha(32)
                    painter.setBrush(accent)
                else:
                    painter.setBrush(QColor('#202229' if self.dark else '#f0f1f5')
                                     if not self.high_contrast else QColor(c['background']))
                painter.drawRoundedRect(rect, 10, 10)
                painter.setFont(interface_font(13, QFont.Weight.Medium))
                painter.setPen(QColor(c['accent'] if is_snap else c['secondary']))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, '吸附' if is_snap else '+')
            else:
                self._paint_slot_card(painter, rect, key, highlight=is_snap)
                if is_snap:
                    accent = QColor(c['accent'])
                    accent.setAlpha(28)
                    painter.setBrush(accent)
                    painter.setPen(QPen(QColor(c['accent']), 1.8))
                    painter.drawRoundedRect(rect, 10, 10)
                if not self._dragging and self._hover_idx == idx:
                    rm = self._remove_rect(rect)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor('#ff453a' if self._hover_remove == idx else
                                            ('#484c5a' if self.dark else '#dcdfe8')))
                    painter.drawEllipse(rm)
                    painter.setPen(QPen(QColor('#ffffff' if self._hover_remove == idx else c['ink']), 1.3))
                    painter.drawLine(QPointF(rm.left() + 4.5, rm.top() + 4.5),
                                     QPointF(rm.right() - 4.5, rm.bottom() - 4.5))
                    painter.drawLine(QPointF(rm.right() - 4.5, rm.top() + 4.5),
                                     QPointF(rm.left() + 4.5, rm.bottom() - 4.5))

        unplaced = self.unplaced_slots()
        tray_y = GRID_ROWS * self.CELL_H + (GRID_ROWS - 1) * self.GRID_GAP + 10
        painter.setFont(interface_font(11))
        painter.setPen(QColor(c['secondary']))
        caption = '可添加项目（拖拽到格子或点击添加）：' if unplaced else '8 个格子已放满，可直接拖拽调整顺序或点 × 移除'
        painter.drawText(QRectF(0, tray_y, self.width(), 16),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, caption)

        self._tray_rects = self._compute_tray_rects()
        for key, rect in self._tray_rects:
            slot = SLOTS[key]
            painter.setBrush(QColor(c['button']))
            painter.setPen(QPen(QColor(c['button_border']), 1))
            painter.drawRoundedRect(rect, 13, 13)
            dot = QRectF(rect.left() + 8, rect.center().y() - 4, 8, 8)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(slot.color))
            painter.drawEllipse(dot)
            painter.setFont(interface_font(11, QFont.Weight.Medium))
            painter.setPen(QColor(c['ink']))
            painter.drawText(rect.adjusted(20, 0, -8, 0),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f'+ {slot.short_label}')

        if self._dragging and self._drag_src is not None:
            drag_key = self.grid[self._drag_src[1]] if self._drag_src[0] == 'cell' else self._drag_src[1]
            if isinstance(drag_key, str) and drag_key in SLOTS:
                floating = QRectF(0, 0, 82, 48)
                floating.moveCenter(self._drag_pos)
                self._paint_slot_card(painter, floating, drag_key, ghost=True, highlight=True)
        painter.end()


def read_wallpaper(dark):
    for key in (('picture-uri-dark', 'picture-uri') if dark else ('picture-uri',)):
        try:
            result = subprocess.run(['gsettings', 'get', BACKGROUND, key], capture_output=True,
                                    text=True, timeout=.35, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return QPixmap()
        url = QUrl(result.stdout.strip().strip("'"))
        if result.returncode or not url.isLocalFile():
            continue
        reader = QImageReader(url.toLocalFile())
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid() and max(size.width(), size.height()) > 1600:
            size.scale(QSize(1600, 1600), Qt.AspectRatioMode.KeepAspectRatio)
            reader.setScaledSize(size)
        image = reader.read()
        if not image.isNull():
            return QPixmap.fromImage(image)
    return QPixmap()


def launch_runner():
    with file_lock(state_path(RUNNER_LOCK), nonblocking=True) as available:
        if not available:
            return True
    success, _ = QProcess.startDetached(sys.executable, ['-m', 'desktop_widgets', '--runner'], str(ROOT))
    return success


class ServiceAutostart:
    """Systemd enablement is independent of the widget's current visibility."""
    def __init__(self, parent):
        self.parent = parent
        self.available = bool(shutil.which('systemctl')) and (
            core.xdg('XDG_CONFIG_HOME', '.config') / 'systemd/user' / SERVICE).is_file()

    def _run(self, action, finished):
        process = QProcess(self.parent)
        deadline = QTimer(process)
        deadline.setSingleShot(True)
        deadline.setInterval(3000)
        deadline.timeout.connect(process.kill)

        def complete(code, *_):
            deadline.stop()
            output = process.readAllStandardOutput().data().decode(errors='replace').strip()
            finished(code == 0, output)
            process.deleteLater()

        process.finished.connect(complete)
        process.errorOccurred.connect(
            lambda error: complete(1) if error == QProcess.ProcessError.FailedToStart else None)
        deadline.start()
        process.start('systemctl', ['--user', action, SERVICE])

    def read(self, finished):
        self._run('is-enabled', lambda ok, value:
                  finished(value == 'enabled' if ok or value == 'disabled' else None))

    def set_enabled(self, enabled, finished):
        self._run('enable' if enabled else 'disable', lambda ok, _: finished(ok))


class Gallery(QWidget):
    def __init__(self, wallpaper_reader, *, demo=False, metrics_source=None):
        super().__init__()
        self.setMinimumHeight(304)
        self.wallpaper_reader = wallpaper_reader
        self.cards: dict[str, QWidget] = {
            'quota': QuotaRingCard(self),
            'clock': ClockCalendarCard(self),
            'system': SystemMonitorCard(self, demo=demo, source=metrics_source),
            'pomodoro': PomodoroCard(self, demo=demo),
        }
        self.active_id = 'quota'
        for key, card in self.cards.items():
            card.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            card.live_blur = True
            card.setVisible(key == self.active_id)
        self.wallpaper = self.scene = self.blurred = QPixmap()
        self.wallpaper_dark = None
        self.dark = False
        self.contrast = False
        self._pressed_hit = None

    @property
    def card(self) -> QWidget:
        return self.cards[self.active_id]

    def select_widget(self, widget_id: str):
        if widget_id not in self.cards or widget_id == self.active_id:
            return
        self.active_id = widget_id
        for key, card in self.cards.items():
            card.setVisible(key == widget_id)
        self.place_card()

    def set_appearance(self, dark, contrast, wallpaper_dark):
        changed = dark != self.dark or contrast != self.contrast
        self.dark = dark
        self.contrast = contrast
        for card in self.cards.values():
            card.set_appearance(dark, contrast)
        if self.wallpaper_dark != wallpaper_dark:
            self.wallpaper_dark = wallpaper_dark
            self.reload_wallpaper()
        elif changed:
            self.scene = QPixmap()
            self.update()

    def reload_wallpaper(self):
        self.wallpaper = self.wallpaper_reader(bool(self.wallpaper_dark))
        self.scene = QPixmap()
        self.update()

    def place_card(self):
        card = self.card
        hint = card.sizeHint()
        scale = min(1., max(1, self.width() - 28) / max(1, hint.width()),
                    max(1, self.height() - 24) / max(1, hint.height()))
        width, height = max(1, round(hint.width() * scale)), max(1, round(hint.height() * scale))
        card.setGeometry((self.width() - width) // 2, (self.height() - height) // 2, width, height)
        self.update()

    def resizeEvent(self, event):
        self.scene = QPixmap()
        self.place_card()
        super().resizeEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.active_id == 'pomodoro':
            card = self.cards['pomodoro']
            local = card.mapFrom(self, event.position().toPoint())
            hit = card.interactive_hit(QPointF(local))
            if hit is not None:
                self._pressed_hit = hit
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._pressed_hit is not None:
            hit = self._pressed_hit
            self._pressed_hit = None
            card = self.cards['pomodoro']
            local = card.mapFrom(self, event.position().toPoint())
            if card.interactive_hit(QPointF(local)) == hit:
                card.trigger(hit)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _build_scene(self):
        ratio = self.devicePixelRatioF()
        self.scene = QPixmap(round(self.width() * ratio), round(self.height() * ratio))
        self.scene.setDevicePixelRatio(ratio)
        painter = QPainter(self.scene)
        if self.wallpaper.isNull():
            self._paint_mesh(painter)
        else:
            source = QRectF(self.wallpaper.rect())
            crop = QRectF(0, 0, self.width(), self.height())
            crop.setSize(crop.size() * min(source.width() / max(1, crop.width()),
                                           source.height() / max(1, crop.height())))
            crop.moveCenter(source.center())
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawPixmap(QRectF(self.rect()), self.wallpaper, crop)
        painter.end()
        self.blurred = blur_backdrop(self.scene)

    def _paint_mesh(self, painter):
        palette = (('#101625', '#282239', '#365da4', '#256269', '#694d81') if self.dark else
                   ('#e5edff', '#f3e8f9', '#8bbbf2', '#95d9c7', '#cfabe9'))
        base = QLinearGradient(0, 0, self.width(), self.height())
        base.setColorAt(0, QColor(palette[0]))
        base.setColorAt(1, QColor(palette[1]))
        painter.fillRect(self.rect(), base)
        painter.scale(self.width(), self.height())
        for (x, y), color in zip(((.06, .14), (.46, 1.04), (.94, .2)), palette[2:]):
            glow = QRadialGradient(x, y, .65)
            shade = QColor(color)
            glow.setColorAt(0, shade)
            shade.setAlpha(0)
            glow.setColorAt(1, shade)
            painter.fillRect(QRectF(0, 0, 1, 1), glow)

    def paintEvent(self, event):
        if self.scene.isNull() or self.scene.devicePixelRatio() != self.devicePixelRatioF():
            self._build_scene()
        canvas = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setClipPath(rounded_path(canvas, 18))
        painter.drawPixmap(0, 0, self.scene)
        card = self.card
        glass, radius = card.glass_region()
        glass.translate(card.x(), card.y())
        painter.setClipPath(rounded_path(glass, radius), Qt.ClipOperation.IntersectClip)
        painter.drawPixmap(QRectF(self.rect()), self.blurred, QRectF(self.blurred.rect()))
        painter.setClipping(False)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        border_color = QColor(255, 255, 255, 30 if self.dark else 160) if not self.contrast else QColor(
            '#ffffff' if self.dark else '#000000')
        painter.setPen(QPen(border_color, 1))
        painter.drawRoundedRect(canvas, 18, 18)
        painter.end()


class WidgetStudio(QWidget):
    def __init__(self, settings, *, demo=False, theme=None, screenshot=False, source=None,
                 autostart=None, start_runner=launch_runner, wallpaper_reader=read_wallpaper,
                 selected_widget='quota'):
        super().__init__()
        self.setObjectName('widgetStudio')
        self.setWindowTitle(TITLE)
        self.resize(980, 750)
        self.setMinimumWidth(340)
        self.setFont(interface_font(13))
        self.settings = settings
        self.theme = theme
        self.screenshot = screenshot
        self.demo_mode = demo
        self.start_runner = start_runner
        self.wallpaper_reader = wallpaper_reader
        self.selected_widget = selected_widget if selected_widget in WIDGETS else 'quota'
        self.autostart = autostart if autostart is not None else (
            None if screenshot or demo else ServiceAutostart(self))
        self.autostart_enabled = None
        self.glass_console = None
        self.material = shared_settings()
        self.appearance = AppearanceMonitor(self)
        self.appearance.changed.connect(self.refresh_appearance)
        self.wallpaper_monitor = QProcess(self)
        self.wallpaper_monitor.readyReadStandardOutput.connect(self._wallpaper_changed)
        self.feed = QuotaFeed(self, source=source)
        self.feed.changed.connect(self._receive_readings)
        self.feed.tick.connect(self._tick)
        self.metrics_source = None if (demo or source is not None) else SystemMetricsSource()
        if self.metrics_source is not None:
            self.metrics_source.read()
        self.live_readings = {}
        self.live_metrics = demo_system_metrics() if demo else None
        self._appearance_key = None
        self.colors = None
        self._initial_focus_cleared = False
        self._build()
        self.settings.changed.connect(self.sync_config)
        self.material.changed.connect(self.sync_transparency)
        self.select_widget(self.selected_widget)
        self.sync_transparency()

    @staticmethod
    def _heading(text, size, weight=QFont.Weight.DemiBold):
        label = QLabel(text)
        label.setFont(interface_font(size, weight))
        return label

    @staticmethod
    def _group(title=''):
        frame = QFrame()
        frame.setProperty('panel', True)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        if title:
            layout.addWidget(WidgetStudio._heading(title, 14))
        return frame, layout

    @staticmethod
    def _hairline():
        line = QFrame()
        line.setProperty('hairline', True)
        line.setFixedHeight(1)
        return line

    @staticmethod
    def _setting_row(label_text: str, *controls):
        row = QHBoxLayout()
        row.setContentsMargins(0, 2, 0, 2)
        row.setSpacing(8)
        label = QLabel(label_text)
        label.setFont(interface_font(13))
        row.addWidget(label)
        row.addStretch(1)
        for ctrl in controls:
            row.addWidget(ctrl)
        return row

    @staticmethod
    def _choices(options, name):
        return SegmentedControl(options, accessible_name=name)

    @staticmethod
    def _assign(control, value):
        with QSignalBlocker(control):
            if isinstance(control, QCheckBox):
                control.setChecked(bool(value))
            else:
                idx = control.findData(value)
                if idx >= 0:
                    control.setCurrentIndex(idx)

    def _build(self):
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.columns.setContentsMargins(0, 0, 0, 0)
        self.columns.setSpacing(0)

        self._build_sidebar()
        self.sidebar_divider = QFrame()
        self.sidebar_divider.setProperty('hairline', True)
        self.sidebar_divider.setFixedWidth(1)
        self.columns.addWidget(self.sidebar_divider)

        self.scroller = QScrollArea()
        self.scroller.setObjectName('studioScroller')
        self.scroller.setFrameShape(QFrame.Shape.NoFrame)
        self.scroller.setWidgetResizable(True)
        self.scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.columns.addWidget(self.scroller, 1)

        content = QWidget()
        content.setObjectName('studioContent')
        self.scroller.setWidget(content)
        self.detail = QVBoxLayout(content)
        self.detail.setContentsMargins(22, 18, 22, 20)
        self.detail.setSpacing(14)

        self._build_gallery()
        self._build_preferences()
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.feedback.setProperty('secondary', True)
        self.feedback.hide()
        self.detail.addWidget(self.feedback)
        self.detail.addStretch(1)

    def _build_sidebar(self):
        self.catalog = QFrame()
        self.catalog.setObjectName('studioSidebar')
        self.catalog.setFixedWidth(238)
        side = QVBoxLayout(self.catalog)
        side.setContentsMargins(14, 16, 14, 14)
        side.setSpacing(8)

        head = QHBoxLayout()
        head.setContentsMargins(4, 0, 4, 2)
        title = self._heading('小组件库', 12)
        title.setProperty('secondary', True)
        self.active_count = QLabel()
        self.active_count.setFont(interface_font(11))
        self.active_count.setProperty('secondary', True)
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.active_count)
        side.addLayout(head)

        self.catalog_controls = {}
        for wid in WIDGET_IDS:
            entry = WIDGETS[wid]
            item = QFrame()
            item.setProperty('navItem', True)
            item.setCursor(Qt.CursorShape.PointingHandCursor)
            item.mousePressEvent = lambda ev, key=wid: (
                self.select_widget(key) if ev.button() == Qt.MouseButton.LeftButton else None)
            row = QHBoxLayout(item)
            row.setContentsMargins(8, 8, 8, 8)
            row.setSpacing(9)

            badge = QLabel()
            badge.setFixedSize(30, 30)
            badge.setProperty('badgeColor', entry.badge_color)
            badge.setProperty('badgeIcon', entry.icon)

            name_col = QVBoxLayout()
            name_col.setSpacing(1)
            name_lbl = self._heading(entry.name, 13)
            status_lbl = QLabel()
            status_lbl.setFont(interface_font(11))
            status_lbl.setProperty('secondary', True)
            name_col.addWidget(name_lbl)
            name_col.addWidget(status_lbl)

            switch = StudioSwitch()
            switch.setAccessibleName(f'在桌面显示{entry.name}')
            switch.toggled.connect(lambda checked, key=wid: self._set_widget_enabled(key, checked))

            row.addWidget(badge)
            row.addLayout(name_col, 1)
            row.addWidget(switch)
            side.addWidget(item)
            self.catalog_controls[wid] = item, badge, status_lbl, switch

        side.addStretch(1)
        side.addWidget(self._hairline())
        self.glass_button = QPushButton('打开玻璃外观设置…')
        self.glass_button.setObjectName('sidebarFooterBtn')
        self.glass_button.clicked.connect(self._open_glass_console)
        side.addWidget(self.glass_button)
        hint = QLabel('所有桌面小组件实时共享玻璃透明度')
        hint.setFont(interface_font(11))
        hint.setProperty('secondary', True)
        hint.setContentsMargins(4, 0, 4, 0)
        side.addWidget(hint)
        self.columns.addWidget(self.catalog)

    def _build_gallery(self):
        self.preview_toolbar = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.preview_toolbar.setSpacing(8)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self.hero_title = self._heading(WIDGETS['quota'].name, 18, QFont.Weight.Bold)
        self.hero_status = QLabel()
        self.hero_status.setFont(interface_font(11, QFont.Weight.Medium))
        self.hero_status.setObjectName('heroStatusPill')
        title_row.addWidget(self.hero_title)
        title_row.addWidget(self.hero_status)
        title_row.addStretch(1)

        controls_row = QHBoxLayout()
        controls_row.setSpacing(8)
        self.preview_theme = self._choices(THEMES, '预览主题')
        self.preview_theme.setCurrentIndex(self.preview_theme.findData(self.theme or 'system'))
        self.preview_theme.currentIndexChanged.connect(self.refresh_appearance)
        self.preview_data = self._choices((('实时', 'live'), ('示例', 'demo')), '预览数据')
        self.preview_data.setCurrentIndex(int(self.demo_mode))
        self.preview_data.currentIndexChanged.connect(self._select_data)
        self.refresh_button = QPushButton('刷新')
        self.refresh_button.clicked.connect(self._refresh_data)
        controls_row.addWidget(self.preview_theme)
        controls_row.addWidget(self.preview_data)
        controls_row.addWidget(self.refresh_button)

        self.preview_toolbar.addLayout(title_row, 1)
        self.preview_toolbar.addLayout(controls_row)
        self.detail.addLayout(self.preview_toolbar)

        self.gallery = Gallery(self.wallpaper_reader, demo=self.demo_mode, metrics_source=self.metrics_source)
        self.detail.addWidget(self.gallery)

    def _build_preferences(self):
        self.preferences = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.preferences.setSpacing(14)
        self.detail.addLayout(self.preferences)

        appearance, layout = self._group('桌面与外观')
        self.preferences.addWidget(appearance, 1)
        self.enabled = StudioSwitch()
        self.enabled.setAccessibleName('在桌面显示')
        self.enabled.toggled.connect(self._set_enabled)
        self.startup = StudioSwitch()
        self.startup.setAccessibleName('开机自动启动')
        self.startup.setEnabled(False)
        self.startup.setToolTip('通过 install.sh 安装后可用' if not self.autostart or not self.autostart.available else '')
        self.startup.toggled.connect(self._set_autostart)
        self.locked = StudioSwitch()
        self.locked.setAccessibleName('锁定桌面位置')
        self.locked.toggled.connect(lambda value: self._change_selected(locked=value))
        recenter = QPushButton('桌面归位')
        recenter.clicked.connect(lambda: self._change_selected(position=None))

        self.layer_choice = self._choices((('桌面层', 'desktop'), ('置顶', 'above')), '窗口层级')
        self.layer_choice.currentIndexChanged.connect(
            lambda _: self._change_selected(layer=self.layer_choice.currentData()))
        self.theme_choice = self._choices(THEMES, '卡片主题')
        self.theme_choice.currentIndexChanged.connect(
            lambda _: self._change_selected(theme=self.theme_choice.currentData()))

        self.slider = TransparencySlider()
        self.percent = QLabel()
        self.percent.setMinimumWidth(40)
        self.percent.setFont(interface_font(12, QFont.Weight.DemiBold))
        self.percent.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.slider.valueChanged.connect(self._transparency_edited)
        self.glass_timer = QTimer(self)
        self.glass_timer.setInterval(100)
        self.glass_timer.setSingleShot(True)
        self.glass_timer.timeout.connect(self._save_transparency)

        slider_row = QHBoxLayout()
        slider_row.setContentsMargins(0, 2, 0, 2)
        slider_row.setSpacing(12)
        slider_label = QLabel('玻璃透明度')
        slider_label.setFont(interface_font(13))
        slider_row.addWidget(slider_label)
        slider_row.addWidget(self.slider, 1)
        slider_row.addWidget(self.percent)

        rows = (
            self._setting_row('在桌面显示', self.enabled),
            self._setting_row('开机自动启动', self.startup),
            self._setting_row('锁定桌面位置', recenter, self.locked),
            self._setting_row('窗口层级', self.layer_choice),
            self._setting_row('卡片主题', self.theme_choice),
            slider_row,
        )
        for index, row in enumerate(rows):
            if index > 0:
                layout.addWidget(self._hairline())
            layout.addLayout(row)
        layout.addStretch(1)

        self.custom_stack = QStackedWidget()
        self.custom_stack.setContentsMargins(0, 0, 0, 0)
        self.preferences.addWidget(self.custom_stack, 1)

        # Page 0: quota (8-cell snap grid)
        quota_card, q_layout = self._group('')
        q_head = QHBoxLayout()
        q_head.addWidget(self._heading('8 格排布与槽位', 14))
        q_head.addStretch(1)
        reset_grid = QPushButton('重置默认')
        reset_grid.clicked.connect(lambda: self._change_selected(grid=DEFAULT_GRID, layout='two-row'))
        q_head.addWidget(reset_grid)
        q_layout.addLayout(q_head)
        self.layout_choice = self._choices((('两行', 'two-row'), ('单行', 'single-row')), '布局')
        self.layout_choice.currentIndexChanged.connect(
            lambda _: self._change_selected(layout=self.layout_choice.currentData()))
        q_layout.addLayout(self._setting_row('排布方式', self.layout_choice))
        q_layout.addWidget(self._hairline())
        self.grid_editor = SlotGridEditor()
        self.grid_editor.gridChanged.connect(lambda grid: self._change_selected(grid=grid))
        q_layout.addWidget(self.grid_editor)
        q_layout.addStretch(1)
        self.custom_stack.addWidget(quota_card)

        # Page 1: clock
        clock_card, c_layout = self._group('时钟与日历选项')
        self.clock_style_choice = self._choices((('时钟+月历', 'calendar'), ('精简时钟', 'compact')), '时钟样式')
        self.clock_style_choice.currentIndexChanged.connect(
            lambda _: self._change('clock', style=self.clock_style_choice.currentData()))
        self.clock_seconds = StudioSwitch()
        self.clock_seconds.setAccessibleName('显示秒数')
        self.clock_seconds.toggled.connect(lambda v: self._change('clock', show_seconds=v))
        c_layout.addLayout(self._setting_row('显示样式', self.clock_style_choice))
        c_layout.addWidget(self._hairline())
        c_layout.addLayout(self._setting_row('显示秒数', self.clock_seconds))
        c_layout.addStretch(1)
        self.custom_stack.addWidget(clock_card)

        # Page 2: system
        sys_card, s_layout = self._group('系统监控项')
        self.sys_disk = StudioSwitch()
        self.sys_disk.setAccessibleName('显示磁盘空间')
        self.sys_disk.toggled.connect(lambda v: self._change('system', show_disk=v))
        self.sys_network = StudioSwitch()
        self.sys_network.setAccessibleName('显示实时网速')
        self.sys_network.toggled.connect(lambda v: self._change('system', show_network=v))
        s_layout.addLayout(self._setting_row('显示磁盘占用', self.sys_disk))
        s_layout.addWidget(self._hairline())
        s_layout.addLayout(self._setting_row('显示实时网速', self.sys_network))
        s_layout.addStretch(1)
        self.custom_stack.addWidget(sys_card)

        # Page 3: pomodoro
        pomo_card, p_layout = self._group('番茄钟时长')
        self.pomo_work = self._choices(
            (('15分', 15), ('25分', 25), ('45分', 45), ('60分', 60)), '专注时长')
        self.pomo_work.currentIndexChanged.connect(
            lambda _: self._change('pomodoro', work_minutes=self.pomo_work.currentData()))
        self.pomo_break = self._choices((('5分', 5), ('10分', 10), ('15分', 15)), '休息时长')
        self.pomo_break.currentIndexChanged.connect(
            lambda _: self._change('pomodoro', break_minutes=self.pomo_break.currentData()))
        p_layout.addLayout(self._setting_row('专注时长', self.pomo_work))
        p_layout.addWidget(self._hairline())
        p_layout.addLayout(self._setting_row('休息时长', self.pomo_break))
        p_layout.addStretch(1)
        self.custom_stack.addWidget(pomo_card)

    def _layout_for_width(self):
        width = self.width()
        compact = width < 855
        self.columns.setDirection(QBoxLayout.Direction.TopToBottom if compact
                                  else QBoxLayout.Direction.LeftToRight)
        self.sidebar_divider.setVisible(not compact)
        if compact:
            self.catalog.setMinimumWidth(0)
            self.catalog.setMaximumWidth(16777215)
            self.catalog.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        else:
            self.catalog.setFixedWidth(238)
            self.catalog.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        margin = 12 if width < 520 else 22
        self.detail.setContentsMargins(margin, 14 if width < 520 else 18, margin, 18)
        self.preferences.setDirection(QBoxLayout.Direction.TopToBottom if width < 700
                                      else QBoxLayout.Direction.LeftToRight)
        self.preview_toolbar.setDirection(QBoxLayout.Direction.TopToBottom if width < 520
                                          else QBoxLayout.Direction.LeftToRight)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_for_width()

    def showEvent(self, event):
        super().showEvent(event)
        self._layout_for_width()
        if not self._initial_focus_cleared:
            self._initial_focus_cleared = True
            QTimer.singleShot(0, lambda: self.focusWidget().clearFocus() if self.focusWidget() else None)
        if self.screenshot:
            self._refresh_data()
        else:
            self.appearance.start()
            self._select_data()
            if shutil.which('gsettings'):
                self.wallpaper_monitor.start('gsettings', ['monitor', BACKGROUND])
            if self.autostart and self.autostart.available:
                self.autostart.read(self._read_autostart)
            cfg = self.settings.value
            if any(cfg.widget_config(wid).enabled for wid in WIDGET_IDS):
                self._ensure_runner()

    def hideEvent(self, event):
        self.appearance.stop()
        self.feed.stop()
        if self.glass_timer.isActive():
            self.glass_timer.stop()
            self._save_transparency()
        if self.wallpaper_monitor.state() != QProcess.ProcessState.NotRunning:
            self.wallpaper_monitor.kill()
            self.wallpaper_monitor.waitForFinished(100)
        super().hideEvent(event)

    def _wallpaper_changed(self):
        self.wallpaper_monitor.readAllStandardOutput()
        self.gallery.reload_wallpaper()

    def _select_data(self):
        demo = self.preview_data.currentData() == 'demo'
        self.gallery.cards['system'].demo = demo
        self.gallery.cards['pomodoro'].demo = demo
        if demo:
            self.feed.stop()
            self._refresh_data()
        else:
            self.gallery.cards['quota'].set_readings(self.live_readings)
            self.feed.start()
            if self.metrics_source is not None:
                self.gallery.cards['system'].refresh()

    def _refresh_data(self):
        demo = self.preview_data.currentData() == 'demo'
        if demo:
            self.gallery.cards['quota'].set_readings(demo_readings())
            self.gallery.cards['system'].set_metrics(demo_system_metrics())
        elif self.screenshot:
            self._receive_readings(self.feed.source.read())
            if self.metrics_source is not None:
                self.gallery.cards['system'].set_metrics(self.metrics_source.read())
        else:
            self.feed.refresh()
            if self.metrics_source is not None:
                self.gallery.cards['system'].refresh()

    def _receive_readings(self, readings):
        self.live_readings = readings
        if self.preview_data.currentData() == 'live':
            self.gallery.cards['quota'].set_readings(readings)

    def _tick(self):
        self.gallery.cards['quota'].refresh_text()

    def _feedback(self, label):
        self.feedback.setText(label)
        self.feedback.setVisible(bool(label))

    def _change(self, widget_id: str, **values):
        try:
            self.settings.update_widget(widget_id, **values)
        except OSError:
            self.sync_config()
            self._feedback('无法保存桌面小组件设置。')
            return False
        return True

    def _change_selected(self, **values):
        return self._change(self.selected_widget, **values)

    def _set_widget_enabled(self, widget_id: str, enabled: bool):
        if self._change(widget_id, enabled=enabled) and enabled:
            self._ensure_runner()

    def _set_enabled(self, enabled):
        self._set_widget_enabled(self.selected_widget, enabled)

    def _ensure_runner(self):
        if self.demo_mode or self.screenshot:
            return
        try:
            if self.start_runner():
                return
        except OSError:
            pass
        self._feedback('无法启动桌面小组件。')

    def _read_autostart(self, enabled):
        self.autostart_enabled = enabled
        self._assign(self.startup, bool(enabled))
        self.startup.setEnabled(enabled is not None)
        if enabled is None:
            self._feedback('无法读取开机自启状态。')

    def _set_autostart(self, enabled):
        self.startup.setEnabled(False)

        def finished(success):
            if not success:
                self._feedback('无法修改开机自启状态。')
            else:
                self._feedback('')
            self._read_autostart(enabled if success else self.autostart_enabled)

        self.autostart.set_enabled(enabled, finished)

    def select_widget(self, widget_id: str):
        if widget_id not in WIDGETS:
            return
        self.selected_widget = widget_id
        entry = WIDGETS[widget_id]
        self.hero_title.setText(entry.name)
        self.preview_data.setVisible(entry.has_data_mode)
        self.refresh_button.setVisible(entry.has_data_mode)
        self.custom_stack.setCurrentIndex(WIDGET_IDS.index(widget_id))
        self.gallery.select_widget(widget_id)
        for wid, (item, _, _, _) in self.catalog_controls.items():
            item.setProperty('selected', wid == widget_id)
            item.style().unpolish(item)
            item.style().polish(item)
        self.sync_config()

    def sync_config(self):
        config = self.settings.value
        enabled_total = sum(1 for wid in WIDGET_IDS if config.widget_config(wid).enabled)
        self.active_count.setText(f'{enabled_total}/{len(WIDGET_IDS)} 已启用')

        for wid in WIDGET_IDS:
            wcfg = config.widget_config(wid)
            _, _, status, switch = self.catalog_controls[wid]
            self._assign(switch, wcfg.enabled)
            shown = wcfg.enabled and (bool(config.rows()) if wid == 'quota' else True)
            label = '桌面显示中' if shown else '未选择槽位' if wcfg.enabled else '未启用'
            status.setProperty('displayed', shown)
            status.setProperty('stateLabel', label)
            self._set_status(status)

        selected_cfg = config.widget_config(self.selected_widget)
        self._assign(self.enabled, selected_cfg.enabled)
        self._assign(self.locked, selected_cfg.locked)
        self._assign(self.layer_choice, selected_cfg.layer)
        self._assign(self.theme_choice, selected_cfg.theme)

        shown = selected_cfg.enabled and (bool(config.rows()) if self.selected_widget == 'quota' else True)
        self.hero_status.setText('● 桌面显示中' if shown else '未启用')
        self.hero_status.setProperty('displayed', shown)
        self.hero_status.style().unpolish(self.hero_status)
        self.hero_status.style().polish(self.hero_status)

        self._assign(self.layout_choice, config.layout)
        self.grid_editor.set_grid(config.grid)

        self._assign(self.clock_style_choice, config.clock.style)
        self._assign(self.clock_seconds, config.clock.show_seconds)
        self._assign(self.sys_disk, config.system.show_disk)
        self._assign(self.sys_network, config.system.show_network)
        self._assign(self.pomo_work, config.pomodoro.work_minutes)
        self._assign(self.pomo_break, config.pomodoro.break_minutes)

        self.gallery.cards['quota'].set_config(config)
        self.gallery.cards['clock'].set_config(config.clock)
        self.gallery.cards['system'].set_config(config.system)
        self.gallery.cards['pomodoro'].set_config(config.pomodoro)
        self.gallery.place_card()
        self.refresh_appearance()

    def sync_transparency(self):
        if not self.glass_timer.isActive():
            with QSignalBlocker(self.slider):
                self.slider.setValue(self.material.transparency)
            self.percent.setText(f'{self.material.transparency}%')

    def _transparency_edited(self, value):
        self.percent.setText(f'{value}%')
        self.glass_timer.start()

    def _save_transparency(self):
        try:
            write_transparency(self.slider.value(), self.material.path)
            self.material.reload()
        except OSError:
            self._feedback('无法保存玻璃透明度。')
            self.sync_transparency()

    def _open_glass_console(self):
        if self.glass_console is None:
            self.glass_console = GlassConsole()
        self.glass_console.showNormal()
        self.glass_console.raise_()
        self.glass_console.activateWindow()

    def refresh_appearance(self, *_):
        preferences = desktop_preferences(int(time.monotonic() / 2))
        dark = effective_dark(self.theme or 'system', preferences)
        contrast = preferences['contrast']
        self.gallery.set_appearance(effective_dark(self.preview_theme.currentData(), preferences),
                                    contrast, preferences['dark'])
        if self._appearance_key == (dark, contrast):
            return
        self._appearance_key = dark, contrast
        colors = control_colors(dark, contrast)
        self.colors = colors
        self.slider.colors, self.slider.high_contrast = colors, contrast
        self.slider.update()
        self.grid_editor.set_appearance(colors, dark, contrast)
        for seg in self.findChildren(SegmentedControl):
            seg.set_appearance(colors, dark, contrast)
        for switch in self.findChildren(StudioSwitch):
            switch.set_appearance(colors, dark, contrast)
        for checkbox in self.findChildren(StudioCheckBox):
            checkbox.set_appearance(colors, contrast)
        self._style(colors, dark, contrast)

    def _set_status(self, status):
        label = status.property('stateLabel')
        if self.colors:
            displayed = status.property('displayed')
            color = self.colors['accent'] if displayed else self.colors['secondary']
            status.setText(f'<span style="color:{color}">●</span> {label}')
        else:
            status.setText(label)

    def _style(self, c, dark, contrast):
        sidebar_bg = c['background'] if contrast else ('#212227' if dark else '#eceef3')
        canvas_bg = c['background'] if contrast else ('#17181c' if dark else '#f5f5f7')
        nav_selected = c['group'] if contrast else ('rgba(101, 181, 255, 0.16)' if dark else 'rgba(0, 100, 201, 0.10)')
        nav_hover = c['hover'] if contrast else ('rgba(255, 255, 255, 0.05)' if dark else 'rgba(0, 0, 0, 0.04)')
        hairline = c['border'] if contrast else ('rgba(255, 255, 255, 0.09)' if dark else 'rgba(0, 0, 0, 0.07)')
        pill_bg = 'rgba(101, 181, 255, 0.16)' if dark else 'rgba(0, 100, 201, 0.10)'
        pill_off = 'rgba(255, 255, 255, 0.07)' if dark else 'rgba(0, 0, 0, 0.05)'

        palette = self.palette()
        for role, key in ((QPalette.ColorRole.Window, 'background'), (QPalette.ColorRole.WindowText, 'ink'),
                          (QPalette.ColorRole.Base, 'group'), (QPalette.ColorRole.Text, 'ink'),
                          (QPalette.ColorRole.ButtonText, 'ink'), (QPalette.ColorRole.Button, 'button'),
                          (QPalette.ColorRole.Highlight, 'accent'), (QPalette.ColorRole.HighlightedText, 'accent_ink')):
            palette.setColor(role, QColor(c[key]))
        self.setPalette(palette)

        for wid, (_, badge, status, _) in self.catalog_controls.items():
            pixmap = QPixmap(badge.size())
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c['ink'] if contrast else badge.property('badgeColor')))
            painter.drawRoundedRect(QRectF(0, 0, 30, 30), 8, 8)
            fg = c['background'] if contrast else '#ffffff'
            ring_icon(badge.property('badgeIcon'), fg).render(painter, QRectF(6, 6, 18, 18))
            painter.end()
            badge.setPixmap(pixmap)
            self._set_status(status)

        refresh_icon = QPixmap(14, 14)
        refresh_icon.fill(Qt.GlobalColor.transparent)
        painter = QPainter(refresh_icon)
        symbol('refresh', c['ink']).render(painter)
        painter.end()
        self.refresh_button.setIcon(QIcon(refresh_icon))

        border = 2 if contrast else 1
        self.setStyleSheet(f"""
            #widgetStudio {{ background: {canvas_bg}; }}
            #studioSidebar {{ background: {sidebar_bg}; }}
            #studioScroller, #studioContent {{ background: {canvas_bg}; }}
            QFrame[hairline="true"] {{ background: {hairline}; border: none; }}
            QFrame[navItem="true"] {{ border-radius: 11px; border: 1px solid transparent; }}
            QFrame[navItem="true"]:hover {{ background: {nav_hover}; }}
            QFrame[navItem="true"][selected="true"] {{
                background: {nav_selected};
                border: 1px solid {c['accent'] if contrast else 'transparent'};
            }}
            QFrame[panel="true"] {{
                background: {c['group']}; border: {border}px solid {c['border']}; border-radius: 14px;
            }}
            QLabel {{ color: {c['ink']}; }}
            QLabel[secondary="true"] {{ color: {c['secondary']}; }}
            QLabel#heroStatusPill {{
                padding: 3px 10px; border-radius: 10px;
                background: {pill_off}; color: {c['secondary']};
            }}
            QLabel#heroStatusPill[displayed="true"] {{
                background: {pill_bg}; color: {c['accent']};
            }}
            QPushButton {{
                color: {c['ink']}; background: {c['button']}; border-radius: 8px;
                border: 1px solid {c['button_border']}; padding: 4px 12px; min-height: 22px;
                font-weight: 500;
            }}
            QPushButton:hover {{ background: {c['hover']}; }}
            QPushButton:pressed {{ background: {c['pressed']}; }}
            QPushButton:focus {{ border: 2px solid {c['primary_focus']}; }}
            QPushButton#sidebarFooterBtn {{
                background: transparent; border: 1px solid transparent;
                text-align: left; padding: 6px 10px; border-radius: 8px;
            }}
            QPushButton#sidebarFooterBtn:hover {{ background: {nav_hover}; border-color: {hairline}; }}
            QPushButton:disabled {{ color: {c['secondary']}; }}
        """)

    def shutdown(self):
        self.hide()
        self.feed.pool.waitForDone()
        if self.glass_console:
            self.glass_console.close()
