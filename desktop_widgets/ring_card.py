"""Shared Liquid Glass surface and redesigned AI quota & battery ring card."""
from functools import lru_cache
import time

from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QWidget

from .glass_settings import shared_settings
from .glass_console import interface_font
from .config import Config, SLOTS

RADIUS = 26
SHADOW = 12
UNIT = 184
GRID_GAP = 16


def grid_card_size(cols: int, rows: int) -> tuple[int, int]:
    """Return modular glass card size in pixels for integer grid spans."""
    return (cols * UNIT + max(0, cols - 1) * GRID_GAP,
            rows * UNIT + max(0, rows - 1) * GRID_GAP)


SIZE_SMALL = grid_card_size(1, 1)
SIZE_MEDIUM = grid_card_size(2, 1)
SIZE_LARGE = grid_card_size(2, 2)

CELL_WIDTH = 84
COL_GAP = 6
HEADER_HEIGHT = 24


def window_size_for(card_w: int, card_h: int) -> QSize:
    return QSize(card_w + 2 * SHADOW, card_h + SHADOW + 6)

_RING_SVGS = {
    'laptop': (
        '<rect x="4" y="5" width="16" height="11" rx="2" fill="none" stroke="{c}" stroke-width="1.8"/>'
        '<path d="M2.5 18.5h19" fill="none" stroke="{c}" stroke-width="1.9" stroke-linecap="round"/>'
    ),
    'claude': (
        '<path fill="{c}" d="m4.7144 15.9555 4.7174-2.6471.079-.2307-.079-.1275h-.2307l-.7893-.0486-2.6956-.0729'
        '-2.3375-.0971-2.2646-.1214-.5707-.1215-.5343-.7042.0546-.3522.4797-.3218.686.0608 1.5179.1032 '
        '2.2767.1578 1.6514.0972 2.4468.255h.3886l.0546-.1579-.1336-.0971-.1032-.0972L6.973 9.8356l-2.55-1.6879'
        '-1.3356-.9714-.7225-.4918-.3643-.4614-.1578-1.0078.6557-.7225.8803.0607.2246.0607.8925.686 '
        '1.9064 1.4754 2.4893 1.8336.3643.3035.1457-.1032.0182-.0728-.164-.2733-1.3539-2.4467-1.445-2.4893'
        '-.6435-1.032-.17-.6194c-.0607-.255-.1032-.4674-.1032-.7285L6.287.1335 6.6997 0l.9957.1336.419.3642'
        '.6192 1.4147 1.0018 2.2282 1.5543 3.0296.4553.8985.2429.8318.091.255h.1579v-.1457l.1275-1.706'
        '.2368-2.0947.2307-2.6957.0789-.7589.3764-.9107.7468-.4918.5828.2793.4797.686-.0668.4433-.2853 1.8517'
        '-.5586 2.9021-.3643 1.9429h.2125l.2429-.2429.9835-1.3053 1.6514-2.0643.7286-.8196.85-.9046.5464-.4311'
        'h1.0321l.759 1.1293-.34 1.1657-1.0625 1.3478-.8804 1.1414-1.2628 1.7-.7893 1.36.0729.1093.1882-.0183 '
        '2.8535-.607 1.5421-.2794 1.8396-.3157.8318.3886.091.3946-.3278.8075-1.967.4857-2.3072.4614-3.4364.8136'
        '-.0425.0304.0486.0607 1.5482.1457.6618.0364h1.621l3.0175.2247.7892.522.4736.6376-.079.4857-1.2142.6193'
        '-1.6393-.3886-3.825-.9107-1.3113-.3279h-.1822v.1093l1.0929 1.0686 2.0035 1.8092 2.5075 2.3314.1275.5768'
        '-.3218.4554-.34-.0486-2.2039-1.6575-.85-.7468-1.9246-1.621h-.1275v.17l.4432.6496 2.3436 3.5214'
        '.1214 1.0807-.17.3521-.6071.2125-.6679-.1214-1.3721-1.9246L14.38 17.959l-1.1414-1.9428-.1397.079'
        '-.674 7.2552-.3156.3703-.7286.2793-.6071-.4614-.3218-.7468.3218-1.4753.3886-1.9246.3157-1.53'
        '.2853-1.9004.17-.6314-.0121-.0425-.1397.0182-1.4328 1.9672-2.1796 2.9446-1.7243 1.8456-.4128.164'
        '-.7164-.3704.0667-.6618.4008-.5889 2.386-3.0357 1.4389-1.882.929-1.0868-.0062-.1579h-.0546'
        'l-6.3385 4.1164-1.1293.1457-.4857-.4554.0608-.7467.2307-.2429 1.9064-1.3114Z"/>'
    ),
    'gemini': (
        '<path fill="{c}" d="M12 1.5c.35 5.45 4.05 9.15 9.5 10.5-5.45 1.35-9.15 5.05-9.5 10.5'
        '-.35-5.45-4.05-9.15-9.5-10.5 5.45-1.35 9.15-5.05 9.5-10.5Z"/>'
    ),
    'openai': (
        '<path fill="{c}" d="M22.2819 9.8211a5.9847 5.9847 0 0 0-.5157-4.9108 6.0462 6.0462 0 0 0-6.5098-2.9'
        'A6.0651 6.0651 0 0 0 4.9807 4.1818a5.9847 5.9847 0 0 0-3.9977 2.9 6.0462 6.0462 0 0 0 .7427 7.0966 '
        '5.98 5.98 0 0 0 .511 4.9107 6.051 6.051 0 0 0 6.5146 2.9001A5.9847 5.9847 0 0 0 13.2599 24a6.0557 '
        '6.0557 0 0 0 5.7718-4.2058 5.9894 5.9894 0 0 0 3.9977-2.9001 6.0557 6.0557 0 0 0-.7475-7.0729z'
        'm-9.022 12.6081a4.4755 4.4755 0 0 1-2.8764-1.0408l.1419-.0804 4.7783-2.7582a.7948.7948 0 0 0 '
        '.3927-.6813v-6.7369l2.02 1.1686a.071.071 0 0 1 .038.052v5.5826a4.504 4.504 0 0 1-4.4945 4.4944z'
        'm-9.6607-4.1254a4.4708 4.4708 0 0 1-.5346-3.0137l.142.0852 4.783 2.7582a.7712.7712 0 0 0 .7806 0'
        'l5.8428-3.3685v2.3324a.0804.0804 0 0 1-.0332.0615L9.74 19.9502a4.4992 4.4992 0 0 1-6.1408-1.6464z'
        'M2.3408 7.8956a4.485 4.485 0 0 1 2.3655-1.9728V11.6a.7664.7664 0 0 0 .3879.6765l5.8144 3.3543'
        '-2.0201 1.1685a.0757.0757 0 0 1-.071 0l-4.8303-2.7865A4.504 4.504 0 0 1 2.3408 7.872z'
        'm16.5963 3.8558L13.1038 8.364 15.1192 7.2a.0757.0757 0 0 1 .071 0l4.8303 2.7913a4.4944 4.4944 0 0 1'
        '-.6765 8.1042v-5.6772a.79.79 0 0 0-.407-.667zm2.0107-3.0231l-.142-.0852-4.7735-2.7818a.7759.7759 0 0 0'
        '-.7854 0L9.409 9.2297V6.8974a.0662.0662 0 0 1 .0284-.0615l4.8303-2.7866a4.4992 4.4992 0 0 1 6.6802 4.66z'
        'M8.3065 12.863l-2.02-1.1638a.0804.0804 0 0 1-.038-.0567V6.0742a4.4992 4.4992 0 0 1 7.3757-3.4537'
        'l-.142.0805L8.704 5.459a.7948.7948 0 0 0-.3927.6813zm1.0976-2.3654l2.602-1.4998 2.6069 1.4998v2.9994'
        'l-2.5974 1.4997-2.6067-1.4997Z"/>'
    ),
    'cpu': (
        '<rect x="7" y="7" width="10" height="10" rx="2" fill="none" stroke="{c}" stroke-width="1.8"/>'
        '<rect x="10" y="10" width="4" height="4" rx="0.8" fill="{c}"/>'
        '<path d="M9.5 4v3M14.5 4v3M9.5 17v3M14.5 17v3M4 9.5h3M4 14.5h3M17 9.5h3M17 14.5h3" '
        'fill="none" stroke="{c}" stroke-width="1.7" stroke-linecap="round"/>'
    ),
    'memory': (
        '<rect x="3.5" y="6.5" width="17" height="10" rx="2" fill="none" stroke="{c}" stroke-width="1.8"/>'
        '<path d="M7.5 10v3M12 10v3M16.5 10v3M6 16.5v2M10 16.5v2M14 16.5v2M18 16.5v2" '
        'fill="none" stroke="{c}" stroke-width="1.7" stroke-linecap="round"/>'
    ),
    'clock': (
        '<circle cx="12" cy="12" r="8.5" fill="none" stroke="{c}" stroke-width="1.8"/>'
        '<path d="M12 7.5V12l3.2 2.2" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    'system': (
        '<rect x="3.5" y="4.5" width="17" height="15" rx="3" fill="none" stroke="{c}" stroke-width="1.8"/>'
        '<path d="M6.5 13.5h2.5l2-4.5 2.5 6 1.8-3h2.2" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    'pomodoro': (
        '<circle cx="12" cy="13" r="7.5" fill="none" stroke="{c}" stroke-width="1.8"/>'
        '<path d="M12 9v4l2.5 1.5M9.5 3.5h5M12 3.5v2" fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
}


@lru_cache(maxsize=128)
def ring_icon(name: str, color: str) -> QSvgRenderer:
    body = _RING_SVGS.get(name, _RING_SVGS['laptop']).format(c=color)
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">{body}</svg>'
    return QSvgRenderer(svg.encode())


def card_bounds(size: QSize) -> QRectF:
    return QRectF(0, 0, size.width(), size.height()).adjusted(SHADOW, 6, -SHADOW, -SHADOW)


def effective_dark(theme, preferences):
    return preferences['dark'] if theme == 'system' else theme == 'dark'


class GlassCardBase(QWidget):
    card_radius = RADIUS

    def __init__(self, parent=None):
        super().__init__(parent)
        self.dark = self.contrast = self.live_blur = False
        self.material = shared_settings()
        self.material.changed.connect(self.update)
        self.value_font = interface_font(16, QFont.Weight.Bold)
        self.name_font = interface_font(11, QFont.Weight.Medium)
        self.detail_font = interface_font(10)

    def set_appearance(self, dark, contrast):
        self.dark, self.contrast = dark, contrast
        self.update()

    def _scale(self, hint):
        return min(self.width() / max(1, hint.width()), self.height() / max(1, hint.height()))

    def glass_region(self):
        hint = self.sizeHint()
        scale = self._scale(hint)
        bounds = card_bounds(hint)
        region = QRectF(bounds.x() * scale, bounds.y() * scale, bounds.width() * scale, bounds.height() * scale)
        region.translate((self.width() - hint.width() * scale) / 2,
                         (self.height() - hint.height() * scale) / 2)
        return region, self.card_radius * scale

    def _paint_glass(self, painter, glass):
        radius = self.card_radius
        for spread in range(8, 0, -1):
            shadow = glass.adjusted(-spread, -spread, spread, spread).translated(0, 4)
            painter.setPen(Qt.PenStyle.NoPen)
            alpha = max(1, (9 - spread) * (2 if self.dark else 1))
            painter.setBrush(QColor(0, 0, 0, min(20, alpha)))
            painter.drawRoundedRect(shadow, radius + spread, radius + spread)

        if self.contrast:
            painter.setBrush(QColor('#08080a' if self.dark else '#ffffff'))
            painter.setPen(QPen(QColor('#ffffff' if self.dark else '#141419'), 2))
            painter.drawRoundedRect(glass, radius, radius)
            return

        minimum = .68 if self.dark else .72
        if self.live_blur:
            minimum -= .06
        alpha = minimum + (1 - minimum) * self.material.opacity
        base = QColor('#161922' if self.dark else '#f7f9fc')
        base.setAlphaF(alpha)
        grad = QLinearGradient(glass.topLeft(), glass.bottomRight())
        grad.setColorAt(0, base.lighter(108 if self.dark else 102))
        grad.setColorAt(1, base)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawRoundedRect(glass, radius, radius)

        clip = QPainterPath()
        clip.addRoundedRect(glass, radius, radius)
        painter.save()
        painter.setClipPath(clip)
        wash = QLinearGradient(glass.topLeft(), glass.bottomRight())
        wash.setColorAt(0, QColor(255, 255, 255, 22 if self.dark else 115))
        wash.setColorAt(.48, QColor(255, 255, 255, 0))
        wash.setColorAt(1, QColor(190, 212, 255, 10 if self.dark else 20))
        painter.fillPath(clip, wash)
        painter.restore()

        rim = QLinearGradient(glass.topLeft(), glass.bottomRight())
        if self.dark:
            stops = ((0., 118), (.45, 32), (.75, 24), (1., 76))
        else:
            stops = ((0., 235), (.45, 110), (.75, 86), (1., 185))
        for stop, rim_alpha in stops:
            rim.setColorAt(stop, QColor(255, 255, 255, rim_alpha))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(rim, 1))
        painter.drawRoundedRect(glass.adjusted(.5, .5, -.5, -.5), radius - .5, radius - .5)

    def _text(self, painter, rect, text, font, color, align=Qt.AlignmentFlag.AlignCenter):
        painter.setFont(font)
        painter.setPen(color)
        painter.drawText(rect, align, text)

    def _ink(self):
        return QColor('#f8f9fc' if self.dark else '#151822')

    def _secondary(self):
        return self._ink() if self.contrast else QColor('#cfd4e0' if self.dark else '#4c5262')

    def interactive_hit(self, pos) -> str | None:
        return None

    def paint_content(self, painter, glass):
        pass

    def paintEvent(self, event):
        size = self.sizeHint()
        scale = self._scale(size)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.translate((self.width() - size.width() * scale) / 2,
                          (self.height() - size.height() * scale) / 2)
        painter.scale(scale, scale)
        glass = card_bounds(size)
        self._paint_glass(painter, glass)
        self.paint_content(painter, glass)
        painter.end()


class QuotaRingCard(GlassCardBase):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.config = Config()
        self.readings = {}
        self.header_font = interface_font(12, QFont.Weight.DemiBold)
        self.setAccessibleName('AI 额度与电量')

    def _grid_span(self) -> tuple[int, int]:
        rows = self.config.rows()
        if len(rows) >= 2:
            return 2, 2
        max_cols = max((len(row) for row in rows), default=4)
        return max(2, (max_cols + 1) // 2), 1

    def sizeHint(self):
        return window_size_for(*grid_card_size(*self._grid_span()))

    def set_config(self, config):
        self.config = config
        self.updateGeometry()
        self.refresh_text()

    def set_readings(self, readings):
        self.readings = readings
        self.refresh_text()

    def refresh_text(self):
        details = []
        now = time.time()
        for key in self.config.slots:
            sample = self.readings.get(key)
            value = f'{sample.remaining}%，{sample.detail(now)}'.rstrip('，') if sample else '暂无数据'
            details.append(f'{SLOTS[key].label} {value}')
        self.setAccessibleDescription('，'.join(details))
        self.update()

    def _paint_slot(self, painter, key, x, y, now, *, large=False):
        slot = SLOTS[key]
        sample = self.readings.get(key)
        ink = self._ink()
        secondary = self._secondary()
        if self.contrast:
            track = QColor('#767676')
        else:
            track = QColor(255, 255, 255, 42) if self.dark else QColor(20, 24, 38, 28)
        ring_size = 62 if large else 56
        stroke = 5.5 if large else 5.2
        icon_size = 24 if large else 22
        ring = QRectF(x + (CELL_WIDTH - ring_size) / 2, y + 4, ring_size, ring_size)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(track, stroke))
        painter.drawEllipse(ring)
        if sample and sample.remaining:
            color = '#FF453A' if key == 'battery' and sample.remaining <= 20 else slot.color
            pen = QPen(QColor(color), stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawArc(ring, 90 * 16, -round(360 * 16 * sample.remaining / 100))
        icon = QRectF(0, 0, icon_size, icon_size)
        icon.moveCenter(ring.center())
        ring_icon(slot.icon, ink.name()).render(painter, icon)
        value_y = y + (72 if large else 66)
        name_y = y + (96 if large else 88)
        detail_y = y + (114 if large else 104)
        self._text(painter, QRectF(x, value_y, CELL_WIDTH, 22),
                   f'{sample.remaining}%' if sample else '--', self.value_font, ink)
        self._text(painter, QRectF(x, name_y, CELL_WIDTH, 16), slot.short_label, self.name_font, ink)
        self._text(painter, QRectF(x, detail_y, CELL_WIDTH, 14),
                   sample.detail(now) if sample else '', self.detail_font, secondary)

    def paint_content(self, painter, glass):
        now = time.time()
        rows = self.config.rows()
        if not rows:
            self._text(painter, glass, '请在小组件中心拖入至少一个环形项', self.name_font, self._ink())
            return
        large = len(rows) >= 2
        if large:
            header = QRectF(glass.left() + 22, glass.top() + 18, glass.width() - 44, HEADER_HEIGHT)
            self._text(painter, header, 'AI 额度与电量', self.header_font, self._ink(),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            count = sum(1 for key in self.config.slots if key in SLOTS)
            self._text(painter, header, f'{count} 项监控', self.detail_font, self._secondary(),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            div_y = glass.top() + 48
            div_color = QColor(255, 255, 255, 22) if self.dark else QColor(20, 24, 38, 16)
            painter.setPen(QPen(div_color, 1))
            painter.drawLine(int(glass.left() + 22), int(div_y), int(glass.right() - 22), int(div_y))
            start_y = glass.top() + 60
            row_step = 136 + 28
        else:
            start_y = glass.top() + (glass.height() - 122) / 2
            row_step = 0

        for row_index, row in enumerate(rows):
            row_width = len(row) * CELL_WIDTH + max(0, len(row) - 1) * COL_GAP
            left = glass.left() + (glass.width() - row_width) / 2
            y = start_y + row_index * row_step
            for col_index, key in enumerate(row):
                if key is not None and key in SLOTS:
                    self._paint_slot(painter, key, left + col_index * (CELL_WIDTH + COL_GAP),
                                     y, now, large=large)
