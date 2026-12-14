"""Curated everyday desktop widgets sharing the Liquid Glass surface and modular grid sizes."""
import calendar
from datetime import datetime, timedelta, timezone
import shutil
import subprocess

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainterPath, QPen

from .glass_console import interface_font
from .config import ClockConfig, PomodoroConfig, SystemConfig
from .ring_card import GlassCardBase, SIZE_MEDIUM, SIZE_SMALL, card_bounds, window_size_for
from .sources import SystemMetrics, demo_system_metrics, format_rate

WEEKDAYS_ZH = ('周一', '周二', '周三', '周四', '周五', '周六', '周日')
CAL_HEADERS = ('日', '一', '二', '三', '四', '五', '六')
UTC_PLUS_8 = timezone(timedelta(hours=8))


class ClockCalendarCard(GlassCardBase):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.config = ClockConfig()
        self._fixed_now: datetime | None = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.update)
        self.setAccessibleName('时钟与月历')

    def sizeHint(self):
        return window_size_for(*(SIZE_SMALL if self.config.style == 'compact' else SIZE_MEDIUM))

    def set_config(self, config: ClockConfig):
        self.config = config
        self._sync_timer()
        self.updateGeometry()
        self.update()

    def set_now(self, dt: datetime | None):
        self._fixed_now = dt
        self.update()

    def start(self):
        self._sync_timer()

    def stop(self):
        self._timer.stop()

    def _sync_timer(self):
        if not self.isVisible() or self._fixed_now is not None:
            self._timer.stop()
            return
        self._timer.setInterval(1000 if self.config.show_seconds else 15_000)
        self._timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _now(self) -> datetime:
        return self._fixed_now if self._fixed_now is not None else datetime.now(UTC_PLUS_8)

    def paint_content(self, painter, glass):
        now = self._now()
        ink = self._ink()
        secondary = self._secondary()
        accent = QColor('#FF453A' if self.dark else '#FF3B30') if not self.contrast else ink
        time_text = now.strftime('%H:%M:%S' if self.config.show_seconds else '%H:%M')
        date_text = f'{now.month}月{now.day}日 {WEEKDAYS_ZH[now.weekday()]}'
        self.setAccessibleDescription(f'{now.year}年{date_text} {time_text}')

        if self.config.style == 'compact':
            time_font = interface_font(34 if self.config.show_seconds else 42, QFont.Weight.Bold)
            self._text(painter, QRectF(glass.left() + 12, glass.top() + 38, glass.width() - 24, 56),
                       time_text, time_font, ink)
            pill = QRectF(0, 0, 84, 22)
            pill.moveCenter(QPointF(glass.center().x(), glass.top() + 114))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 34 if not self.contrast else 255))
            painter.drawRoundedRect(pill, 11, 11)
            badge_ink = self._ink() if not self.contrast else QColor('#000000' if self.dark else '#ffffff')
            self._text(painter, pill, WEEKDAYS_ZH[now.weekday()], interface_font(11, QFont.Weight.DemiBold), badge_ink)
            self._text(painter, QRectF(glass.left() + 12, glass.top() + 134, glass.width() - 24, 20),
                       f'{now.year}/{now.month:02d}/{now.day:02d}', interface_font(12, QFont.Weight.Medium), secondary)
            return

        left = QRectF(glass.left() + 20, glass.top() + 18, 148, glass.height() - 36)
        self._text(painter, QRectF(left.left(), left.top() + 8, left.width(), 18),
                   f'{now.year}年{now.month}月', interface_font(12, QFont.Weight.DemiBold), accent,
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        time_font = interface_font(31 if self.config.show_seconds else 40, QFont.Weight.Bold)
        self._text(painter, QRectF(left.left(), left.top() + 34, left.width(), 54),
                   time_text, time_font, ink,
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._text(painter, QRectF(left.left(), left.top() + 94, left.width(), 22),
                   date_text, interface_font(13, QFont.Weight.Medium), ink,
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._text(painter, QRectF(left.left(), left.top() + 118, left.width(), 18),
                   f'第 {now.isocalendar().week} 周', interface_font(11), secondary,
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        div_x = glass.left() + 178
        painter.setPen(QPen(QColor(255, 255, 255, 28) if self.dark else QColor(20, 24, 38, 22), 1))
        painter.drawLine(QPointF(div_x, glass.top() + 22), QPointF(div_x, glass.bottom() - 22))

        cal_rect = QRectF(div_x + 14, glass.top() + 18, glass.right() - div_x - 32, glass.height() - 36)
        col_w = cal_rect.width() / 7
        head_font = interface_font(10, QFont.Weight.DemiBold)
        for col, label in enumerate(CAL_HEADERS):
            color = accent if col in (0, 6) else secondary
            self._text(painter, QRectF(cal_rect.left() + col * col_w, cal_rect.top(), col_w, 16),
                       label, head_font, color)

        weeks = calendar.Calendar(firstweekday=6).monthdayscalendar(now.year, now.month)
        row_h = (cal_rect.height() - 20) / max(len(weeks), 5)
        day_font = interface_font(11, QFont.Weight.Medium)
        today_font = interface_font(11, QFont.Weight.Bold)
        for r_idx, week in enumerate(weeks):
            for c_idx, day in enumerate(week):
                if day == 0:
                    continue
                cell = QRectF(cal_rect.left() + c_idx * col_w, cal_rect.top() + 20 + r_idx * row_h, col_w, row_h)
                if day == now.day:
                    dot = QRectF(0, 0, min(col_w, row_h) - 2, min(col_w, row_h) - 2)
                    dot.moveCenter(cell.center())
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(accent)
                    painter.drawEllipse(dot)
                    fg = QColor('#000000' if self.contrast and self.dark else '#ffffff')
                    self._text(painter, cell, str(day), today_font, fg)
                else:
                    color = secondary if c_idx in (0, 6) else ink
                    self._text(painter, cell, str(day), day_font, color)


class SystemMonitorCard(GlassCardBase):
    def __init__(self, parent=None, *, demo=False, source=None):
        super().__init__(parent)
        self.config = SystemConfig()
        self.demo = demo
        self.source = source
        self.metrics = demo_system_metrics() if demo else SystemMetrics()
        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self.refresh)
        self.setAccessibleName('系统性能监控')

    def sizeHint(self):
        return window_size_for(*SIZE_MEDIUM)

    def set_config(self, config: SystemConfig):
        self.config = config
        self.updateGeometry()
        self.update()

    def set_metrics(self, metrics: SystemMetrics):
        self.metrics = metrics
        self.setAccessibleDescription(
            f'CPU {metrics.cpu_percent or 0}%，内存 {metrics.mem_percent or 0}%')
        self.update()

    def refresh(self):
        if self.demo:
            self.set_metrics(demo_system_metrics())
        elif self.source is not None:
            self.set_metrics(self.source.read())

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        if not self.demo and self.source is not None:
            self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _draw_mini_gauge(self, painter, x, y, ring_size, title, percent, detail, color):
        ink = self._ink()
        secondary = self._secondary()
        track = QColor('#767676') if self.contrast else (
            QColor(255, 255, 255, 38) if self.dark else QColor(20, 24, 38, 26))
        ring = QRectF(x, y, ring_size, ring_size)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(track, 5.0))
        painter.drawEllipse(ring)
        if percent is not None and percent > 0:
            painter.setPen(QPen(QColor(color), 5.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(ring, 90 * 16, -round(360 * 16 * percent / 100))
        self._text(painter, ring, f'{percent}%' if percent is not None else '--',
                   interface_font(12, QFont.Weight.Bold), ink)
        text_x = x + ring_size + 12
        self._text(painter, QRectF(text_x, y + 4, 102, 20), title,
                   interface_font(13, QFont.Weight.DemiBold), ink,
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._text(painter, QRectF(text_x, y + 26, 102, 18), detail,
                   interface_font(11), secondary,
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    def paint_content(self, painter, glass):
        m = self.metrics
        ink = self._ink()
        secondary = self._secondary()
        left = glass.left() + 20
        right = glass.right() - 20
        width = right - left
        top = glass.top() + 14

        self._text(painter, QRectF(left, top, 140, 20), '系统性能',
                   interface_font(13, QFont.Weight.DemiBold), ink,
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if m.cpu_temp is not None:
            pill = QRectF(right - 52, top + 1, 52, 18)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 159, 10, 40 if not self.contrast else 255))
            painter.drawRoundedRect(pill, 9, 9)
            temp_fg = QColor('#FF9F0A' if self.dark else '#B25E00') if not self.contrast else QColor(
                '#000000' if self.dark else '#ffffff')
            self._text(painter, pill, f'{m.cpu_temp}°C', interface_font(10, QFont.Weight.Bold), temp_fg)

        extras = int(self.config.show_disk) + int(self.config.show_network)
        gauge_size = 50 if extras == 2 else 54 if extras == 1 else 60
        gauge_y = top + (30 if extras == 2 else 38 if extras == 1 else 52)
        self._draw_mini_gauge(painter, left, gauge_y, gauge_size, 'CPU', m.cpu_percent,
                              '负载平稳' if (m.cpu_percent or 0) < 70 else '高负载', '#FF9F0A')
        mem_detail = f'{m.mem_used_gb:.1f}/{m.mem_total_gb:.0f} GB' if m.mem_total_gb else '--'
        self._draw_mini_gauge(painter, left + width / 2 + 6, gauge_y, gauge_size, '内存',
                              m.mem_percent, mem_detail, '#AF52DE')

        cur_y = gauge_y + gauge_size + (14 if extras == 2 else 22)
        if self.config.show_disk:
            disk_label = f'磁盘  {m.disk_used_gb:.0f}/{m.disk_total_gb:.0f} GB' if m.disk_total_gb else '磁盘'
            self._text(painter, QRectF(left, cur_y, width - 48, 16), disk_label,
                       interface_font(11), secondary,
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._text(painter, QRectF(right - 44, cur_y, 44, 16),
                       f'{m.disk_percent}%' if m.disk_percent is not None else '--',
                       interface_font(11, QFont.Weight.DemiBold), ink,
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            bar = QRectF(left, cur_y + 18, width, 5)
            track = QColor('#767676') if self.contrast else (
                QColor(255, 255, 255, 34) if self.dark else QColor(20, 24, 38, 22))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(track)
            painter.drawRoundedRect(bar, 2.5, 2.5)
            if m.disk_percent:
                clip = QPainterPath()
                clip.addRoundedRect(bar, 2.5, 2.5)
                painter.save()
                painter.setClipPath(clip)
                painter.fillRect(QRectF(bar.left(), bar.top(), bar.width() * m.disk_percent / 100, bar.height()),
                                 QColor('#34C759'))
                painter.restore()
            cur_y += 28

        if self.config.show_network:
            net_text = f'↓ {format_rate(m.rx_bps)}    ↑ {format_rate(m.tx_bps)}'
            self._text(painter, QRectF(left, cur_y, 44, 18), '网络',
                       interface_font(11), secondary,
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._text(painter, QRectF(left + 44, cur_y, width - 44, 18), net_text,
                       interface_font(11, QFont.Weight.Medium), ink,
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)


class PomodoroCard(GlassCardBase):
    def __init__(self, parent=None, *, demo=False):
        super().__init__(parent)
        self.config = PomodoroConfig()
        self.demo = demo
        self.phase = 'focus'
        self.running = False
        self.remaining_seconds = self.config.work_minutes * 60
        if demo:
            self.remaining_seconds = 18 * 60 + 24
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self.setAccessibleName('专注番茄钟')

    def sizeHint(self):
        return window_size_for(*SIZE_MEDIUM)

    def _total_seconds(self) -> int:
        minutes = self.config.work_minutes if self.phase == 'focus' else self.config.break_minutes
        return max(60, minutes * 60)

    def set_config(self, config: PomodoroConfig):
        changed_duration = (config.work_minutes != self.config.work_minutes
                            or config.break_minutes != self.config.break_minutes)
        self.config = config
        if changed_duration and not self.running:
            self.remaining_seconds = self._total_seconds()
        self.updateGeometry()
        self.update()

    def _tick(self):
        if not self.running:
            return
        if self.remaining_seconds > 1:
            self.remaining_seconds -= 1
            self.update()
            return
        self.running = False
        self._timer.stop()
        finished_phase = self.phase
        self.phase = 'break' if finished_phase == 'focus' else 'focus'
        self.remaining_seconds = self._total_seconds()
        self.update()
        if not self.demo and shutil.which('notify-send'):
            title = '专注完成，休息一下' if finished_phase == 'focus' else '休息结束，继续专注'
            subprocess.Popen(['notify-send', '桌面番茄钟', title],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _button_rects(self, glass: QRectF):
        rx = glass.left() + 158
        rw = glass.right() - rx - 22
        primary = QRectF(rx, glass.top() + 74, rw, 34)
        gap = 10
        half = (rw - gap) / 2
        reset = QRectF(rx, glass.top() + 116, half, 30)
        switch = QRectF(rx + half + gap, glass.top() + 116, half, 30)
        return {'toggle': primary, 'reset': reset, 'switch': switch}

    def interactive_hit(self, pos) -> str | None:
        size = self.sizeHint()
        scale = self._scale(size)
        if scale <= 0:
            return None
        lx = (pos.x() - (self.width() - size.width() * scale) / 2) / scale
        ly = (pos.y() - (self.height() - size.height() * scale) / 2) / scale
        point = QPointF(lx, ly)
        glass = card_bounds(size)
        for action, rect in self._button_rects(glass).items():
            if rect.contains(point):
                return action
        return None

    def trigger(self, action: str):
        if action == 'toggle':
            self.running = not self.running
            if self.running:
                self._timer.start()
            else:
                self._timer.stop()
        elif action == 'reset':
            self.running = False
            self._timer.stop()
            self.remaining_seconds = self._total_seconds()
        elif action == 'switch':
            self.running = False
            self._timer.stop()
            self.phase = 'break' if self.phase == 'focus' else 'focus'
            self.remaining_seconds = self._total_seconds()
        self.update()

    def paint_content(self, painter, glass):
        ink = self._ink()
        secondary = self._secondary()
        accent = QColor('#FF6B4A' if self.phase == 'focus' else '#34C759')
        total = self._total_seconds()
        fraction = max(0.0, min(1.0, self.remaining_seconds / total))
        mins, secs = divmod(self.remaining_seconds, 60)
        clock_str = f'{mins:02d}:{secs:02d}'
        phase_label = ('专注中' if self.running else '准备专注') if self.phase == 'focus' else (
            '休息中' if self.running else '准备休息')
        self.setAccessibleDescription(f'{phase_label} {clock_str}')

        ring = QRectF(glass.left() + 26, glass.top() + (glass.height() - 108) / 2, 108, 108)
        track = QColor('#767676') if self.contrast else (
            QColor(255, 255, 255, 36) if self.dark else QColor(20, 24, 38, 24))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(track, 7.0))
        painter.drawEllipse(ring)
        if fraction > 0:
            painter.setPen(QPen(accent, 7.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(ring, 90 * 16, -round(360 * 16 * fraction))
        self._text(painter, ring.adjusted(0, -5, 0, -5), clock_str,
                   interface_font(24, QFont.Weight.Bold), ink)
        self._text(painter, QRectF(ring.left(), ring.top() + 66, ring.width(), 16),
                   'FOCUS' if self.phase == 'focus' else 'BREAK',
                   interface_font(9, QFont.Weight.Bold), accent)

        rx = glass.left() + 158
        rw = glass.right() - rx - 22
        self._text(painter, QRectF(rx, glass.top() + 22, rw, 22), phase_label,
                   interface_font(15, QFont.Weight.DemiBold), ink,
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._text(painter, QRectF(rx, glass.top() + 45, rw, 16),
                   f'{self.config.work_minutes} 分钟专注 · {self.config.break_minutes} 分钟休息',
                   interface_font(11), secondary,
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        rects = self._button_rects(glass)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawRoundedRect(rects['toggle'], 17, 17)
        primary_fg = QColor('#000000' if self.contrast and self.dark else '#ffffff')
        self._text(painter, rects['toggle'], '暂停' if self.running else '开始',
                   interface_font(13, QFont.Weight.DemiBold), primary_fg)

        subtle = QColor(255, 255, 255, 28 if self.dark else 160) if not self.contrast else QColor(
            '#202020' if self.dark else '#eeeeee')
        for key, label in (('reset', '重置'), ('switch', '休息' if self.phase == 'focus' else '专注')):
            painter.setPen(QPen(QColor(255, 255, 255, 36 if self.dark else 120), 1)
                           if not self.contrast else QPen(ink, 1))
            painter.setBrush(subtle)
            painter.drawRoundedRect(rects[key], 15, 15)
            self._text(painter, rects[key], label, interface_font(12, QFont.Weight.Medium), ink)
