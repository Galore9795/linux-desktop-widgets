"""Shared transparency settings and a live preview of the glass adapters."""
import argparse
from pathlib import Path
import sys
import time

from PyQt6.QtCore import QEasingCurve, QLineF, QPointF, QRectF, Qt, QTimer, QVariantAnimation
from PyQt6.QtGui import (
    QBrush, QColor, QFont, QFontDatabase, QLinearGradient, QPainter, QPainterPath,
    QPalette, QPen, QPixmap, QRadialGradient,
)
from PyQt6.QtWidgets import (
    QApplication, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QProxyStyle,
    QPushButton, QSlider, QStyle, QStyleOptionSlider, QVBoxLayout, QWidget,
)

from .appearance import AppearanceMonitor, desktop_preferences
from .glass import blur_backdrop, symbol
from .glass_motion import duration
from .glass_settings import (
    DEFAULT_TRANSPARENCY, candidate_glass_details, shared_settings, write_transparency,
)


ALIGN_LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
ALIGN_CENTER = Qt.AlignmentFlag.AlignCenter
LIGHT_TINT = (248, 250, 253)
DARK_TINT = (30, 33, 42)
LIGHT_CONTROLS = dict(
    background='#f4f4f6', ink='#1c1c1e', secondary='#555860', group='#ffffff',
    border='#d7d8de', button='#ffffff', button_border='#b5b8c2',
    hover='#eeeef2', pressed='#e2e3e9', accent='#0064c9', accent_ink='#ffffff',
    accent_hover='#075ab6', accent_pressed='#00488f', track='#d6d9e0',
    primary_focus='#003269', thumb='#ffffff', thumb_hover='#eef5ff', thumb_edge='#777e8b',
)
DARK_CONTROLS = dict(
    background='#1c1c1e', ink='#f5f5f7', secondary='#c4c5ce', group='#26262a',
    border='#424249', button='#303036', button_border='#696975',
    hover='#3b3b44', pressed='#474752', accent='#65b5ff', accent_ink='#0b1120',
    accent_hover='#87c7ff', accent_pressed='#a4d4ff', track='#545660',
    primary_focus='#f5f5f7', thumb='#eef2fa', thumb_hover='#ffffff', thumb_edge='#777e8b',
)


def control_colors(dark, high_contrast):
    colors = (DARK_CONTROLS if dark else LIGHT_CONTROLS).copy()
    if high_contrast:
        surface, ink = ('#000000', '#ffffff') if dark else ('#ffffff', '#000000')
        colors.update(background=surface, group=surface, button=surface, ink=ink,
                      secondary=ink, border=ink, button_border=ink,
                      hover=('#202020' if dark else '#eeeeee'),
                      pressed=('#303030' if dark else '#dddddd'), accent=ink,
                      accent_hover=('#eeeeee' if dark else '#202020'),
                      accent_pressed=('#dddddd' if dark else '#303030'), primary_focus=ink,
                      accent_ink=surface, track=('#707070' if dark else '#898989'),
                      thumb=surface, thumb_hover=surface, thumb_edge=ink)
    return colors


def interface_font(size, weight=QFont.Weight.Normal):
    font = QFont()
    font.setFamilies(['Noto Sans CJK SC', 'sans-serif'])
    font.setPixelSize(size)
    font.setWeight(weight)
    return font


def rounded_path(rect, radius):
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path


class SliderStyle(QProxyStyle):
    def pixelMetric(self, metric, option=None, widget=None):
        if metric == QStyle.PixelMetric.PM_SliderLength:
            return 30
        return super().pixelMetric(metric, option, widget)


class TransparencySlider(QSlider):
    """Keep Qt's slider hit testing and leave space around both ends of the track."""

    def __init__(self):
        super().__init__(Qt.Orientation.Horizontal)
        slider_style = SliderStyle()
        slider_style.setParent(self)
        self.setStyle(slider_style)
        self.setMinimumHeight(34)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setRange(0, 100)
        self.setAccessibleName('所有玻璃界面的透明度')
        self.colors = LIGHT_CONTROLS
        self.high_contrast = False

    def paintEvent(self, _event):
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        control = QStyle.ComplexControl.CC_Slider
        handle = QStyle.SubControl.SC_SliderHandle
        active = option.activeSubControls == handle or self.isSliderDown()
        thumb_x = self.style().subControlRect(control, option, handle, self).center().x() + .5
        option.sliderPosition = self.minimum()
        start_x = self.style().subControlRect(control, option, handle, self).center().x() + .5
        option.sliderPosition = self.maximum()
        end_x = self.style().subControlRect(control, option, handle, self).center().x() + .5
        y = self.height() / 2
        center = QPointF(thumb_x, y)
        colors = self.colors

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for x, color in ((end_x, colors['track']), (thumb_x, colors['accent'])):
            if x != start_x:
                painter.setPen(QPen(QColor(color), 6, Qt.PenStyle.SolidLine,
                                    Qt.PenCapStyle.RoundCap))
                painter.drawLine(QLineF(start_x, y, x, y))
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(colors['accent']), 2))
            painter.drawEllipse(center, 13, 13)
        elif not self.high_contrast:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 34))
            painter.drawEllipse(center + QPointF(0, 1.5), 10.5, 10.5)

        painter.setPen(QPen(QColor(colors['thumb_edge']), 2 if self.high_contrast else 1))
        painter.setBrush(QColor(colors['thumb_hover' if active else 'thumb']))
        painter.drawEllipse(center, 9.5, 9.5)


class MaterialPreview(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(318)
        self.setAccessibleName('玻璃材质预览')
        self.setAccessibleDescription('输入法候选栏、桌宠菜单与共享玻璃组件的实时预览')
        self.transparency = DEFAULT_TRANSPARENCY
        self._display_transparency = float(self.transparency)
        self._dark = False
        self._high_contrast = False
        self._motion = True
        self._background_key = None
        self._material_animation = QVariantAnimation(self)
        self._material_animation.setDuration(duration('material'))
        self._material_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._material_animation.valueChanged.connect(self._material_frame)

    def set_appearance(self, dark, high_contrast, motion):
        self._dark = dark
        self._high_contrast = high_contrast
        self._motion = motion
        if not motion:
            self._material_animation.stop()
            self._material_frame(self.transparency)
        self.update()

    def setTransparency(self, value):
        if self.transparency == value:
            return
        self.transparency = value
        self._material_animation.stop()
        if not self.isVisible() or not self._motion:
            self._material_frame(value)
        else:
            self._material_animation.setStartValue(self._display_transparency)
            self._material_animation.setEndValue(float(value))
            self._material_animation.start()

    def hideEvent(self, event):
        self._material_animation.stop()
        self._material_frame(self.transparency)
        super().hideEvent(event)

    def _material_frame(self, value):
        self._display_transparency = float(value)
        self.update()

    def _background(self):
        ratio = self.devicePixelRatioF()
        key = (self.size(), self._dark, ratio)
        if key == self._background_key:
            return
        self._background_key = key
        width, height = self.width(), self.height()
        self.background = QPixmap(round(width * ratio), round(height * ratio))
        self.background.setDevicePixelRatio(ratio)
        painter = QPainter(self.background)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = QLinearGradient(0, 0, width, height)
        if self._dark:
            base_colors = ('#0d111a', '#161b32', '#111824')
            orbs = ('#355aab', '#23626b', '#694360', '#514199')
        else:
            base_colors = ('#e7efff', '#edefee', '#f5eafd')
            orbs = ('#84b9f8', '#82dcc9', '#fac0ab', '#b49ef0')
        for stop, color in zip((0., .57, 1.), base_colors):
            base.setColorAt(stop, QColor(color))
        painter.fillRect(self.rect(), base)

        # Stretch overlapping radial gradients across the canvas for a soft mesh.
        painter.save()
        painter.scale(width, height)
        for (x, y, radius), color in zip(
            ((.10, .18, .57), (.25, 1.00, .54), (.72, .19, .47), (.99, .81, .54)), orbs
        ):
            glow = QRadialGradient(QPointF(x, y), radius)
            for stop, alpha in ((0., 231), (.33, 168), (.69, 57), (1., 0)):
                shade = QColor(color)
                shade.setAlpha(alpha)
                glow.setColorAt(stop, shade)
            painter.fillRect(QRectF(0, 0, 1, 1), glow)
        painter.restore()

        for x, y, w, h in ((-.045, .20, .40, .65), (.72, .26, .33, .51), (.55, .71, .38, .40)):
            block = QRectF(x * width, y * height, w * width, h * height)
            window = rounded_path(block, 22)
            pane = QLinearGradient(block.topLeft(), block.bottomRight())
            pane.setColorAt(0, QColor(225, 237, 255, 23 if self._dark else 63))
            pane.setColorAt(1, QColor(225, 237, 255, 5 if self._dark else 24))
            painter.fillPath(window, pane)
            painter.setPen(QPen(QColor(255, 255, 255, 19 if self._dark else 58), 1))
            painter.drawPath(window)
        painter.end()
        self.blurred = blur_backdrop(self.background)

    def _surface(self, painter, rect, radius, tint):
        shape = rounded_path(rect, radius)
        if self._high_contrast:
            painter.fillPath(shape, QColor('#000000' if self._dark else '#ffffff'))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(self._ink, 2))
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), radius - 1, radius - 1)
            return

        painter.setPen(Qt.PenStyle.NoPen)
        for spread in range(10, 0, -1):
            painter.setBrush(QColor(9, 16, 34, 5 if self._dark else 3))
            offset = rect.adjusted(-spread, 3 - spread, spread, 4 + spread)
            painter.drawRoundedRect(offset, radius + spread, radius + spread)

        canvas = QRectF(self.rect())
        painter.save()
        painter.setClipPath(shape, Qt.ClipOperation.IntersectClip)
        painter.drawPixmap(canvas, self.background, QRectF(self.background.rect()))
        painter.drawPixmap(canvas, self.blurred, QRectF(self.blurred.rect()))
        painter.fillPath(shape, tint)

        wash = QLinearGradient(rect.topLeft(), rect.bottomRight())
        wash.setColorAt(0, QColor(255, 255, 255, 21 if self._dark else 81))
        wash.setColorAt(.48, QColor(255, 255, 255, 0))
        wash.setColorAt(1, QColor(183, 206, 245, 8 if self._dark else 20))
        painter.fillPath(shape, wash)

        # A narrow band bends the wallpaper slightly along the optical edge.
        inner = rounded_path(rect.adjusted(2, 2, -2, -2), radius - 2)
        painter.setClipPath(shape.subtracted(inner), Qt.ClipOperation.IntersectClip)
        painter.setOpacity(.24 * (1 - tint.alphaF()))
        painter.drawPixmap(canvas.adjusted(-5, -4, 5, 4), self.background,
                           QRectF(self.background.rect()))
        painter.restore()

        rim = QLinearGradient(rect.topLeft(), rect.bottomRight())
        for stop, alpha in ((0., 150 if self._dark else 247), (.43, 42 if self._dark else 133),
                            (.76, 23 if self._dark else 101), (1., 138 if self._dark else 233)):
            rim.setColorAt(stop, QColor(255, 255, 255, alpha))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QBrush(rim), 1))
        painter.drawRoundedRect(rect.adjusted(.5, .5, -.5, -.5), radius - .5, radius - .5)

    def _paint_candidates(self, painter, bar):
        details = candidate_glass_details(self._display_transparency)
        fill_alpha = details.get('fill_alpha', 1 - .28 * round(self._display_transparency) / 100)
        tint = (22, 25, 30) if self._dark else (247, 248, 250)
        self._surface(painter, bar, 22, QColor(*tint, round(fill_alpha * 255)))
        ink = self._ink if self._high_contrast else QColor('#f5f5f7' if self._dark else '#1c1c1e')

        painter.setFont(interface_font(13, QFont.Weight.DemiBold))
        painter.setPen(ink)
        painter.drawText(QRectF(bar.left() + 19, bar.top() + 7, bar.width() - 38, 21),
                         ALIGN_LEFT, '输入法候选栏')
        grid = bar.adjusted(10, 32, -10, -8)
        row_h = grid.height() / 3
        cell_w = grid.width() / 5
        row = QRectF(grid.x(), grid.y(), grid.width(), row_h)
        if not self._high_contrast:
            wash = QColor(255, 255, 255)
            wash.setAlphaF(details['selected_row_alpha'])
            painter.fillPath(rounded_path(row, 10), wash)
        separator = QColor(ink)
        if not self._high_contrast:
            separator.setAlphaF(details['separator_alpha'])
        painter.setPen(QPen(separator, 1))
        for index in (1, 2):
            y = grid.top() + index * row_h
            painter.drawLine(QLineF(grid.left() + 7, y, grid.right() - 7, y))

        accent = (self._ink if self._high_contrast
                  else QColor('#0a68e8' if self._dark else '#0064c9'))
        on_accent = QColor('#000000' if self._high_contrast and self._dark else '#ffffff')
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        pill = QRectF(grid.left() + 2, grid.top() + 2, cell_w - 6, row_h - 4)
        painter.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
        painter.setFont(interface_font(14))
        labels = ('1  你好世界', '2  你们', '3  拟好', '4  霓号', '5  您好',
                  '你好吗', '你好啊', '倪好', '拟合', '拟人',
                  '泥土', '你好呀', '逆光', '你说', '昵称')
        for index, text in enumerate(labels):
            row_index, column = divmod(index, 5)
            cell = QRectF(grid.x() + column * cell_w, grid.y() + row_index * row_h,
                          cell_w, row_h)
            painter.setPen(on_accent if index == 0 else ink)
            painter.drawText(pill if index == 0 else cell, ALIGN_CENTER, text)

    def _paint_menu(self, painter, menu, tint):
        self._surface(painter, menu, 20, tint)
        inner = menu.adjusted(10, 9, -10, -9)
        row_h = inner.height() / 4
        painter.setFont(interface_font(14))
        for index, (icon, title) in enumerate(
            (('heart', '摸摸头'), ('settings', '设置…'), ('play', '动作与场景'), ('eye', '隐藏桌宠'))
        ):
            row = QRectF(inner.x(), inner.y() + index * row_h, inner.width(), row_h)
            ink = self._ink
            if index == 1:
                capsule = row.adjusted(1, 2, -1, -2)
                path = rounded_path(capsule, capsule.height() / 2)
                if self._high_contrast:
                    painter.fillPath(path, ink)
                    ink = QColor('#000000' if self._dark else '#ffffff')
                else:
                    lens = QLinearGradient(capsule.topLeft(), capsule.bottomLeft())
                    lens.setColorAt(0, QColor(255, 255, 255, 37 if self._dark else 233))
                    lens.setColorAt(1, QColor(255, 255, 255, 14 if self._dark else 154))
                    painter.fillPath(path, lens)
                    painter.setPen(QPen(QColor(255, 255, 255, 48 if self._dark else 203), 1))
                    painter.drawPath(path)
                    ink = QColor('#85c5ff' if self._dark else '#0064c9')
            symbol(icon, ink.name()).render(
                painter, QRectF(row.left() + 13, row.center().y() - 8, 16, 16)
            )
            painter.setPen(ink)
            painter.drawText(row.adjusted(39, 0, -12, 0), ALIGN_LEFT, title)

    def _paint_summary(self, painter, summary, tint):
        self._surface(painter, summary, 20, tint)
        inner = summary.adjusted(16, 9, -16, -9)
        painter.setFont(interface_font(14, QFont.Weight.DemiBold))
        painter.setPen(self._ink)
        painter.drawText(QRectF(inner.x(), inner.y(), inner.width(), 26), ALIGN_LEFT, '共享玻璃组件')

        status_h = 27
        row_h = (inner.height() - 29 - status_h) / 3
        painter.setFont(interface_font(13))
        for index, (icon, text) in enumerate(
            (('grid', '输入法候选栏'), ('layers', '桌宠与工作台菜单'), ('power', 'Veee+ 与电量组件'))
        ):
            row = QRectF(inner.x(), inner.y() + 26 + index * row_h, inner.width(), row_h)
            symbol(icon, self._ink.name()).render(
                painter, QRectF(row.left() + 1, row.center().y() - 7, 14, 14)
            )
            painter.setPen(self._ink)
            painter.drawText(row.adjusted(23, 0, 0, 0), ALIGN_LEFT, text)

        status = QRectF(inner.x() - 1, inner.bottom() - status_h, inner.width() + 2, status_h)
        painter.setFont(interface_font(12))
        painter.setPen(Qt.PenStyle.NoPen)
        if self._high_contrast:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(self._ink, 1))
        else:
            painter.setBrush(QColor(0, 0, 0, 36) if self._dark else QColor(255, 255, 255, 147))
        painter.drawRoundedRect(status, 8, 8)
        status_ink = (self._ink if self._high_contrast
                      else QColor('#dce5f4' if self._dark else '#41454f'))
        painter.setPen(status_ink)
        painter.drawText(status.adjusted(9, 0, -9, 0), ALIGN_LEFT,
                         f'当前透明度 {round(self._display_transparency)}% · 自动保障可读对比度')

    def paintEvent(self, _event):
        self._background()
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        frame = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        frame_path = rounded_path(frame, 18)
        painter.setClipPath(frame_path)
        painter.drawPixmap(0, 0, self.background)
        self._ink = QColor(('#ffffff' if self._dark else '#000000') if self._high_contrast
                           else ('#f7f8fc' if self._dark else '#202632'))

        margin, gap = 23, 15
        area = QRectF(self.rect()).adjusted(margin, 19, -margin, -21)
        candidate_h = min(131., area.height() * .43)
        lower_top = area.top() + candidate_h + gap
        lower_h = area.bottom() - lower_top
        menu_w = (area.width() - gap) * .43
        self._paint_candidates(painter, QRectF(area.x(), area.y(), area.width(), candidate_h))
        tint = DARK_TINT if self._dark else LIGHT_TINT
        alpha = round((1 - .43 * self._display_transparency / 100) * 255)
        regular = QColor(*tint, alpha)
        self._paint_menu(painter, QRectF(area.x(), lower_top, menu_w, lower_h), regular)
        self._paint_summary(painter, QRectF(area.x() + menu_w + gap, lower_top,
                                            area.width() - menu_w - gap, lower_h), regular)

        painter.setClipping(False)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self._high_contrast:
            painter.setPen(QPen(self._ink, 2))
            painter.drawRoundedRect(frame.adjusted(.5, .5, -.5, -.5), 17.5, 17.5)
        else:
            painter.setPen(QPen(QColor('#484c60' if self._dark else '#c1c6d4'), 1))
            painter.drawPath(frame_path)


class GlassConsole(QDialog):
    def __init__(self, *, _preview_preferences=None):
        super().__init__(None, Qt.WindowType.Window)
        self.setObjectName('glassConsole')
        self.setWindowTitle('玻璃外观设置')
        self.setMinimumWidth(680)
        self.resize(740, 620)
        self.setFont(interface_font(13))
        self._preview_preferences = _preview_preferences
        self._appearance_state = None
        self.material = shared_settings()
        self.appearance = AppearanceMonitor(self)
        self.appearance.changed.connect(self.refresh_appearance)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(14)
        header = QVBoxLayout()
        header.setSpacing(3)
        title = QLabel('玻璃外观设置')
        title.setFont(interface_font(20, QFont.Weight.Bold))
        header.addWidget(title)
        header.addWidget(self._secondary_label('统一调整桌面小组件与玻璃界面的透明度'))
        layout.addLayout(header)

        self.preview = MaterialPreview()
        layout.addWidget(self.preview, 1)

        group = QFrame()
        group.setObjectName('transparencyGroup')
        group_layout = QVBoxLayout(group)
        group_layout.setContentsMargins(17, 10, 17, 10)
        group_layout.setSpacing(2)
        heading = QHBoxLayout()
        label = QLabel('玻璃透明度')
        label.setFont(interface_font(14, QFont.Weight.DemiBold))
        heading.addWidget(label)
        heading.addStretch(1)
        self.percent = QLabel()
        number_font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        number_font.setPixelSize(15)
        number_font.setBold(True)
        self.percent.setFont(number_font)
        self.percent.setAlignment(Qt.AlignmentFlag.AlignRight)
        heading.addWidget(self.percent)
        group_layout.addLayout(heading)

        self.slider = TransparencySlider()
        label.setBuddy(self.slider)
        group_layout.addWidget(self.slider)
        ends = QGridLayout()
        ends.setContentsMargins(4, 0, 4, 0)
        for column, (text, alignment) in enumerate((
            ('更实', Qt.AlignmentFlag.AlignLeft),
            (f'默认 {DEFAULT_TRANSPARENCY}%', Qt.AlignmentFlag.AlignHCenter),
            ('更透', Qt.AlignmentFlag.AlignRight),
        )):
            ends.setColumnStretch(column, 1)
            ends.addWidget(self._secondary_label(text), 0, column, alignment)
        group_layout.addLayout(ends)

        self.contrast_banner = QLabel('当前已开启系统高对比度，所有玻璃界面自动保持不透明以确保可读性')
        self.contrast_banner.setObjectName('contrastBanner')
        self.contrast_banner.setWordWrap(True)
        group_layout.addWidget(self.contrast_banner)
        layout.addWidget(group)

        footer = QHBoxLayout()
        footer.setSpacing(9)
        footer.addWidget(self._secondary_label('自动保存 · 实时联动所有已接入界面'))
        footer.addStretch(1)
        reset = QPushButton('恢复默认')
        reset.setFixedHeight(34)
        reset.setAutoDefault(False)
        reset.clicked.connect(lambda: self.slider.setValue(DEFAULT_TRANSPARENCY))
        footer.addWidget(reset)
        done = QPushButton('完成')
        done.setFixedHeight(34)
        done.setObjectName('doneButton')
        done.setDefault(True)
        done.setAutoDefault(False)
        done.clicked.connect(self.close)
        footer.addWidget(done)
        layout.addLayout(footer)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(60)
        self.timer.timeout.connect(self.save)
        self.slider.valueChanged.connect(self.change)
        self.slider.sliderReleased.connect(self.save)
        if self._preview_preferences is None:
            self.material.changed.connect(self.sync)
        self.refresh_appearance()
        self.sync()

    @staticmethod
    def _secondary_label(text):
        label = QLabel(text)
        label.setProperty('secondary', True)
        return label

    def refresh_appearance(self):
        preferences = self._preview_preferences
        if preferences is None:
            preferences = desktop_preferences(int(time.monotonic() / 3))
        state = (preferences['dark'], preferences['contrast'], preferences['motion'])
        if self._appearance_state == state:
            return
        self._appearance_state = state
        self.dark, self.high_contrast, motion = state
        self.preview.set_appearance(self.dark, self.high_contrast, motion)
        self.contrast_banner.setVisible(self.high_contrast)
        colors = control_colors(self.dark, self.high_contrast)
        self.slider.colors = colors
        self.slider.high_contrast = self.high_contrast
        self.slider.update()
        palette = QPalette(self.palette())
        palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(colors['group']))
        palette.setColor(QPalette.ColorRole.ToolTipText, QColor(colors['ink']))
        self.setPalette(palette)
        border = 2 if self.high_contrast else 1
        contrast_focus = (
            f"""
                QPushButton:focus {{ color: {colors['group']}; background: {colors['ink']}; }}
                QPushButton#doneButton:focus {{ color: {colors['ink']}; background: {colors['group']}; }}
            """
            if self.high_contrast else ''
        )
        self.setStyleSheet(f"""
            QDialog#glassConsole {{ background: {colors['background']}; }}
            QLabel {{ color: {colors['ink']}; }}
            QLabel[secondary="true"] {{ color: {colors['secondary']}; }}
            QFrame#transparencyGroup {{
                background: {colors['group']}; border: {border}px solid {colors['border']};
                border-radius: 14px;
            }}
            QLabel#contrastBanner {{
                border-top: 1px solid {colors['border']}; padding: 7px 0 1px; margin-top: 4px;
            }}
            QPushButton {{
                color: {colors['ink']}; background: {colors['button']};
                border: {border}px solid {colors['button_border']}; border-radius: 8px;
                min-height: 30px; min-width: 45px; padding: 0 {17 - border}px;
            }}
            QPushButton:hover {{ background: {colors['hover']}; }}
            QPushButton:pressed {{ background: {colors['pressed']}; }}
            QPushButton:focus {{
                border: 2px solid {colors['accent']};
                padding: 0 15px; min-height: 30px;
            }}
            QPushButton#doneButton {{
                color: {colors['accent_ink']}; background: {colors['accent']};
                border-color: {colors['accent']}; font-weight: 600;
            }}
            QPushButton#doneButton:hover {{ background: {colors['accent_hover']}; }}
            QPushButton#doneButton:pressed {{ background: {colors['accent_pressed']}; }}
            QPushButton#doneButton:focus {{ border: 2px solid {colors['primary_focus']}; }}
            {contrast_focus}
        """)

    def showEvent(self, event):
        super().showEvent(event)
        if self._preview_preferences is None:
            self.appearance.start()

    def hideEvent(self, event):
        self.appearance.stop()
        super().hideEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            event.accept()
        else:
            super().keyPressEvent(event)

    def sync(self):
        previous = self.slider.blockSignals(True)
        self.slider.setValue(self.material.transparency)
        self.slider.blockSignals(previous)
        self.render_value(self.material.transparency)

    def render_value(self, value):
        self.percent.setText(f'{value}%')
        self.slider.setToolTip(f'玻璃透明度 {value}%')
        self.preview.setTransparency(value)

    def change(self, value):
        self.render_value(value)
        if self._preview_preferences is None and not self.timer.isActive():
            self.timer.start()

    def save(self):
        self.timer.stop()
        if self._preview_preferences is None:
            write_transparency(self.slider.value())
            self.material.reload()

    def closeEvent(self, event):
        self.save()
        super().closeEvent(event)


def main():
    parser = argparse.ArgumentParser(description='玻璃外观设置')
    parser.add_argument('--screenshot', type=Path, metavar='PATH', help='save a PNG preview and exit')
    parser.add_argument('--theme', choices=('light', 'dark'), help='override the preview appearance')
    parser.add_argument('--high-contrast', action='store_true', help='preview high contrast')
    parser.add_argument('--value', type=int, metavar='0–100', help='override the preview transparency')
    args, qt_args = parser.parse_known_args()
    if args.value is not None and not 0 <= args.value <= 100:
        parser.error('--value must be between 0 and 100')

    app = QApplication.instance() or QApplication([sys.argv[0], *qt_args])
    app.setApplicationName('玻璃外观设置')
    app.setDesktopFileName('linux-desktop-widgets-glass')
    preview_mode = any((args.screenshot, args.theme, args.high_contrast, args.value is not None))
    preferences = (dict(dark=args.theme == 'dark', contrast=args.high_contrast, motion=False)
                   if preview_mode else None)
    window = GlassConsole(_preview_preferences=preferences)
    if preview_mode:
        window.slider.setValue(DEFAULT_TRANSPARENCY if args.value is None else args.value)
    if args.screenshot:
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.show()
    if not args.screenshot:
        return app.exec()

    app.processEvents()
    window.setFocus()
    if not window.grab().save(str(args.screenshot), 'PNG'):
        parser.exit(1, f'Could not save screenshot to {args.screenshot}\n')
    window.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
