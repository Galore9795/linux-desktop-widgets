"""Liquid Glass inspired desktop menus, retaining Qt's native menu semantics.

Apple HIG: regular material for text, one glass surface, restrained tint,
consistent icon groups, keyboard access, and reduced transparency/motion.
On X11 the backdrop is sampled once before display, never saved to disk.
"""
from functools import lru_cache
import math
from pathlib import Path
import os
import time
import uuid

from PyQt6.QtCore import QLineF, QPoint, QPointF, QRectF, Qt, QEasingCurve
from PyQt6.QtGui import QBrush, QColor, QFont, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QLinearGradient, QRadialGradient, QPixmap, QRegion
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QApplication, QGraphicsBlurEffect, QGraphicsScene, QMenu, QWidgetAction
from .appearance import desktop_preferences
from .glass_settings import shared_settings
from .glass_motion import duration, FrameAnimation

# Compact menu geometry: nested surfaces use smaller radii than their container.
PANEL_RADIUS = 16.
CARD_RADIUS = 8.
LINEAR_CHANNEL = tuple(v/255/12.92 if v/255 <= .04045 else ((v/255+.055)/1.055)**2.4 for v in range(256))
DARK_TINT = (30, 33, 42)
LIGHT_TINT = (248, 250, 253)
MENU_INK = ('#f7f8fc', '#202632')
WARNING_INK = ('#ffb4ae', '#9c1c19')
MIN_TEXT_CONTRAST = 4.5
MAX_TINT_BOOST = .24

# Original outline drawings, not Apple SF Symbols assets.
SYMBOLS = {
    'laptop': '<rect x="4" y="4.5" width="16" height="12" rx="2"/><path d="M4 16.5 2.5 20h19L20 16.5M10 18.5h4"/>',
    'widgets': '<rect x="3" y="3" width="18" height="18" rx="4"/><circle cx="8.5" cy="8.5" r="2"/><circle cx="15.5" cy="8.5" r="2"/><path d="M7 15h10M9 18h6"/>',
    'todo-note': '<path d="M6 3.5h10l4 4V19a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 19V5a1.5 1.5 0 0 1 2-1.5Z" />\n  <path d="M16 3.5V8h4M8 11h8M8 14.5h8M8 18h5" />\n',
    'heart': '<path d="M20.3 5.7a4.8 4.8 0 0 0-6.8 0L12 7.2l-1.5-1.5a4.8 4.8 0 0 0-6.8 6.8L12 21l8.3-8.5a4.8 4.8 0 0 0 0-6.8Z"/>',
    'touch': '<path d="M9 13V4a2 2 0 0 1 4 0v7m0-2a2 2 0 0 1 4 0v3m0-1a2 2 0 0 1 4 0v5c0 4-2 6-6 6h-2c-2 0-3-1-4-3l-4-6a2 2 0 0 1 3-2l1 2Z"/>',
    'sparkles': '<path d="m12 3 2.3 6.7L21 12l-6.7 2.3L12 21l-2.3-6.7L3 12l6.7-2.3L12 3Zm7-2v4m-2-2h4M4 19v4m-2-2h4"/>',
    'person': '<circle cx="12" cy="7" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2"/>',
    'layers': '<path d="m12 3 10 5-10 5L2 8l10-5ZM2 12l10 5 10-5M2 16l10 5 10-5"/>',
    'settings': '<path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="3" fill="currentColor" fill-opacity=".08"/><circle cx="15" cy="17" r="3" fill="currentColor" fill-opacity=".08"/>',
    'play': '<rect x="3" y="4" width="18" height="16" rx="4"/><path d="m10 8 6 4-6 4Z"/>',
    'grid': '<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
    'rice': '<path d="M4 11h16"/><path d="M5 11c0 4.6 3.1 7.5 7 7.5s7-2.9 7-7.5"/><path d="M7.5 11c0-2.6 2-4.6 4.5-4.6s4.5 2 4.5 4.6"/><path d="M9.4 9.3c.4-.3.9-.5 1.4-.5M13.2 8.8c.5 0 1 .2 1.4.5"/>',
    # AI brand marks adapted from Simple Icons (CC0); outlines keep the menu monochrome.
    'openai': '<path fill="none" stroke="currentColor" stroke-width="1.3" d="M22.2819 9.8211a5.9847 5.9847 0 0 0-.5157-4.9108 6.0462 6.0462 0 0 0-6.5098-2.9A6.0651 6.0651 0 0 0 4.9807 4.1818a5.9847 5.9847 0 0 0-3.9977 2.9 6.0462 6.0462 0 0 0 .7427 7.0966 5.98 5.98 0 0 0 .511 4.9107 6.051 6.051 0 0 0 6.5146 2.9001A5.9847 5.9847 0 0 0 13.2599 24a6.0557 6.0557 0 0 0 5.7718-4.2058 5.9894 5.9894 0 0 0 3.9977-2.9001 6.0557 6.0557 0 0 0-.7475-7.0729zm-9.022 12.6081a4.4755 4.4755 0 0 1-2.8764-1.0408l.1419-.0804 4.7783-2.7582a.7948.7948 0 0 0 .3927-.6813v-6.7369l2.02 1.1686a.071.071 0 0 1 .038.052v5.5826a4.504 4.504 0 0 1-4.4945 4.4944zm-9.6607-4.1254a4.4708 4.4708 0 0 1-.5346-3.0137l.142.0852 4.783 2.7582a.7712.7712 0 0 0 .7806 0l5.8428-3.3685v2.3324a.0804.0804 0 0 1-.0332.0615L9.74 19.9502a4.4992 4.4992 0 0 1-6.1408-1.6464zM2.3408 7.8956a4.485 4.485 0 0 1 2.3655-1.9728V11.6a.7664.7664 0 0 0 .3879.6765l5.8144 3.3543-2.0201 1.1685a.0757.0757 0 0 1-.071 0l-4.8303-2.7865A4.504 4.504 0 0 1 2.3408 7.872zm16.5963 3.8558L13.1038 8.364 15.1192 7.2a.0757.0757 0 0 1 .071 0l4.8303 2.7913a4.4944 4.4944 0 0 1-.6765 8.1042v-5.6772a.79.79 0 0 0-.407-.667zm2.0107-3.0231l-.142-.0852-4.7735-2.7818a.7759.7759 0 0 0-.7854 0L9.409 9.2297V6.8974a.0662.0662 0 0 1 .0284-.0615l4.8303-2.7866a4.4992 4.4992 0 0 1 6.6802 4.66zM8.3065 12.863l-2.02-1.1638a.0804.0804 0 0 1-.038-.0567V6.0742a4.4992 4.4992 0 0 1 7.3757-3.4537l-.142.0805L8.704 5.459a.7948.7948 0 0 0-.3927.6813zm1.0976-2.3654l2.602-1.4998 2.6069 1.4998v2.9994l-2.5974 1.4997-2.6067-1.4997Z"/>',
    'claude': '<path fill="none" stroke="currentColor" stroke-width="1.3" d="m4.7144 15.9555 4.7174-2.6471.079-.2307-.079-.1275h-.2307l-.7893-.0486-2.6956-.0729-2.3375-.0971-2.2646-.1214-.5707-.1215-.5343-.7042.0546-.3522.4797-.3218.686.0608 1.5179.1032 2.2767.1578 1.6514.0972 2.4468.255h.3886l.0546-.1579-.1336-.0971-.1032-.0972L6.973 9.8356l-2.55-1.6879-1.3356-.9714-.7225-.4918-.3643-.4614-.1578-1.0078.6557-.7225.8803.0607.2246.0607.8925.686 1.9064 1.4754 2.4893 1.8336.3643.3035.1457-.1032.0182-.0728-.164-.2733-1.3539-2.4467-1.445-2.4893-.6435-1.032-.17-.6194c-.0607-.255-.1032-.4674-.1032-.7285L6.287.1335 6.6997 0l.9957.1336.419.3642.6192 1.4147 1.0018 2.2282 1.5543 3.0296.4553.8985.2429.8318.091.255h.1579v-.1457l.1275-1.706.2368-2.0947.2307-2.6957.0789-.7589.3764-.9107.7468-.4918.5828.2793.4797.686-.0668.4433-.2853 1.8517-.5586 2.9021-.3643 1.9429h.2125l.2429-.2429.9835-1.3053 1.6514-2.0643.7286-.8196.85-.9046.5464-.4311h1.0321l.759 1.1293-.34 1.1657-1.0625 1.3478-.8804 1.1414-1.2628 1.7-.7893 1.36.0729.1093.1882-.0183 2.8535-.607 1.5421-.2794 1.8396-.3157.8318.3886.091.3946-.3278.8075-1.967.4857-2.3072.4614-3.4364.8136-.0425.0304.0486.0607 1.5482.1457.6618.0364h1.621l3.0175.2247.7892.522.4736.6376-.079.4857-1.2142.6193-1.6393-.3886-3.825-.9107-1.3113-.3279h-.1822v.1093l1.0929 1.0686 2.0035 1.8092 2.5075 2.3314.1275.5768-.3218.4554-.34-.0486-2.2039-1.6575-.85-.7468-1.9246-1.621h-.1275v.17l.4432.6496 2.3436 3.5214.1214 1.0807-.17.3521-.6071.2125-.6679-.1214-1.3721-1.9246L14.38 17.959l-1.1414-1.9428-.1397.079-.674 7.2552-.3156.3703-.7286.2793-.6071-.4614-.3218-.7468.3218-1.4753.3886-1.9246.3157-1.53.2853-1.9004.17-.6314-.0121-.0425-.1397.0182-1.4328 1.9672-2.1796 2.9446-1.7243 1.8456-.4128.164-.7164-.3704.0667-.6618.4008-.5889 2.386-3.0357 1.4389-1.882.929-1.0868-.0062-.1579h-.0546l-6.3385 4.1164-1.1293.1457-.4857-.4554.0608-.7467.2307-.2429 1.9064-1.3114Z"/>',
    'deepseek': '<path fill="none" stroke="currentColor" stroke-width="1.3" d="M23.748 4.651c-.254-.124-.364.113-.512.233-.051.04-.094.09-.137.137-.372.397-.806.657-1.373.626-.829-.046-1.537.214-2.163.848-.133-.782-.575-1.248-1.247-1.548-.352-.155-.708-.311-.955-.65-.172-.24-.219-.509-.305-.774-.055-.16-.11-.323-.293-.35-.2-.031-.278.136-.356.276-.313.572-.434 1.202-.422 1.84.027 1.436.633 2.58 1.838 3.393.137.094.172.187.129.323-.082.28-.18.553-.266.833-.055.179-.137.218-.328.14a5.5 5.5 0 0 1-1.737-1.179c-.857-.828-1.631-1.743-2.597-2.46a12 12 0 0 0-.689-.47c-.985-.957.13-1.743.387-1.836.27-.098.094-.433-.778-.428-.872.003-1.67.295-2.687.685a3 3 0 0 1-.465.136 9.6 9.6 0 0 0-2.883-.101c-1.885.21-3.39 1.1-4.497 2.622C.082 8.776-.231 10.854.152 13.02c.403 2.284 1.568 4.175 3.36 5.653 1.857 1.533 3.997 2.284 6.438 2.14 1.482-.085 3.132-.284 4.994-1.86.47.234.962.328 1.78.398.629.058 1.235-.031 1.705-.129.735-.155.684-.836.418-.961-2.155-1.004-1.682-.595-2.112-.926 1.095-1.295 2.768-3.598 3.284-6.733.05-.346.115-.834.108-1.114-.004-.171.035-.238.23-.257a4.2 4.2 0 0 0 1.545-.475c1.397-.763 1.96-2.016 2.093-3.517.02-.23-.004-.467-.247-.588M11.58 18.168c-2.088-1.642-3.101-2.183-3.52-2.16-.39.024-.32.472-.234.763.09.288.207.487.371.74.114.167.192.416-.113.603-.673.416-1.842-.14-1.897-.168-1.361-.801-2.5-1.86-3.301-3.306-.775-1.393-1.225-2.888-1.299-4.482-.02-.385.094-.522.477-.592a4.7 4.7 0 0 1 1.53-.038c2.131.311 3.946 1.264 5.467 2.774.868.86 1.525 1.887 2.202 2.89.72 1.066 1.494 2.082 2.48 2.915.348.291.626.513.892.677-.802.09-2.14.109-3.055-.615zm1.001-6.44a.306.306 0 0 1 .415-.287.3.3 0 0 1 .113.074.3.3 0 0 1 .086.214c0 .17-.136.307-.308.307a.303.303 0 0 1-.306-.307m3.11 1.596c-.2.081-.4.151-.591.16a1.25 1.25 0 0 1-.798-.254c-.274-.23-.47-.358-.551-.758a1.7 1.7 0 0 1 .015-.588c.07-.327-.007-.537-.238-.727-.188-.156-.426-.199-.689-.199a.6.6 0 0 1-.254-.078.253.253 0 0 1-.114-.358 1 1 0 0 1 .192-.21c.356-.202.767-.136 1.146.016.352.144.618.408 1.001.782.392.451.462.576.685.915.176.264.336.536.446.848.066.194-.02.353-.25.45"/>',
    'gemini': '<path fill="none" stroke="currentColor" stroke-width="1.3" d="M11.04 19.32Q12 21.51 12 24q0-2.49.93-4.68.96-2.19 2.58-3.81t3.81-2.55Q21.51 12 24 12q-2.49 0-4.68-.93a12.3 12.3 0 0 1-3.81-2.58 12.3 12.3 0 0 1-2.58-3.81Q12 2.49 12 0q0 2.49-.96 4.68-.93 2.19-2.55 3.81a12.3 12.3 0 0 1-3.81 2.58Q2.49 12 0 12q2.49 0 4.68.96 2.19.93 3.81 2.55t2.55 3.81"/>',
    'glm': '<circle cx="12" cy="12" r="9"/><path d="M8.5 8.5h7l-7 7h7"/>',
    'qwen': '<path fill="none" stroke="currentColor" stroke-width="1.3" d="M23.919 14.545 20.817 9.17l1.47-2.544a.56.56 0 0 0 0-.566l-1.633-2.83a.57.57 0 0 0-.49-.283h-6.207L12.487.402a.57.57 0 0 0-.49-.284H8.732a.56.56 0 0 0-.49.284L5.139 5.775h-2.94a.56.56 0 0 0-.49.284L.077 8.887a.56.56 0 0 0 0 .567L3.18 14.83l-1.47 2.545a.56.56 0 0 0 0 .566l1.634 2.83a.57.57 0 0 0 .49.283h6.205l1.47 2.545a.57.57 0 0 0 .49.284h3.266a.57.57 0 0 0 .49-.284l3.104-5.375h2.94a.57.57 0 0 0 .49-.283l1.634-2.828a.55.55 0 0 0-.004-.568M8.733.686l1.634 2.828-1.634 2.828H21.8L20.164 9.17H7.425L5.63 6.06Zm1.306 19.801-6.205-.002 1.634-2.83h3.265L2.201 6.344h3.267q3.182 5.517 6.367 11.032zm10.124-5.66L18.53 12l-6.532 11.315-1.634-2.83c2.129-3.673 4.25-7.351 6.373-11.028h3.592l3.102 5.374z"/>',
    'refresh': '<path d="M20 7a9 9 0 1 0 1 9M20 2v6h-6"/>',
    'eye': '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
    'home': '<path d="m3 11 9-8 9 8M5 10v11h14V10M9 21v-7h6v7"/>',
    'power': '<path d="M12 2v10M6 5a9 9 0 1 0 12 0"/>',
    'check': '<path d="m5 12 4 4L19 6"/>',
    'chevron': '<path d="m9 5 7 7-7 7"/>',
}


@lru_cache(maxsize=128)
def symbol(name, color):
    if name == 'session-restore':
        asset = Path(__file__).resolve().parent.parent / 'assets' / 'session-restore.svg'
        return QSvgRenderer(asset.read_bytes().replace(b'currentColor', color.encode('ascii')))
    paths = SYMBOLS.get(name,'')
    return QSvgRenderer((f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="{color}" color="{color}" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">{paths}</svg>').encode())


def blur_backdrop(pixmap):
    """Software blur once per popup; no renderer process or per-frame capture."""
    if pixmap.isNull():
        return QPixmap()
    size = pixmap.deviceIndependentSize()
    sample = pixmap.scaled(max(1,round(size.width()/2)),max(1,round(size.height()/2)),
                           Qt.AspectRatioMode.IgnoreAspectRatio,Qt.TransformationMode.SmoothTransformation)
    sample.setDevicePixelRatio(1)
    padding = 64
    padded = QPixmap(sample.width()+padding*2,sample.height()+padding*2)
    painter = QPainter(padded)
    painter.drawPixmap(padding,padding,sample)
    # Extend edge pixels so blur never mixes the menu with transparent black.
    for target, source in (
        (QRectF(padding,0,sample.width(),padding),QRectF(0,0,sample.width(),1)),
        (QRectF(padding,padding+sample.height(),sample.width(),padding),QRectF(0,sample.height()-1,sample.width(),1)),
        (QRectF(0,padding,padding,sample.height()),QRectF(0,0,1,sample.height())),
        (QRectF(padding+sample.width(),padding,padding,sample.height()),QRectF(sample.width()-1,0,1,sample.height())),
    ):
        painter.drawPixmap(target,sample,source)
    for x,sx in ((0,0),(padding+sample.width(),sample.width()-1)):
        for y,sy in ((0,0),(padding+sample.height(),sample.height()-1)):
            painter.fillRect(x,y,padding,padding,sample.toImage().pixelColor(sx,sy))
    painter.end()
    scene = QGraphicsScene()
    item = scene.addPixmap(padded)
    effect = QGraphicsBlurEffect()
    effect.setBlurRadius(15)
    effect.setBlurHints(QGraphicsBlurEffect.BlurHint.QualityHint)
    item.setGraphicsEffect(effect)
    output = QImage(sample.size(),QImage.Format.Format_ARGB32_Premultiplied)
    output.fill(Qt.GlobalColor.transparent)
    painter = QPainter(output)
    scene.render(painter,QRectF(output.rect()),QRectF(padding,padding,sample.width(),sample.height()))
    painter.end()
    return QPixmap.fromImage(output)


class GlassMenu(QMenu):
    """Custom material and painting, standard QAction/menu input and accessibility."""
    def __init__(self,title='',parent=None,preferences=None):
        super().__init__(title,parent)
        self.input_timestamp = 0
        self.preferences = preferences if preferences is not None else {}
        self.shared_material = shared_settings()
        self.shared_material.changed.connect(self._material_changed)
        self.dark = self.reduced = self.reduce_motion = self.high_contrast = False
        self.backdrop = QPixmap()
        self.blurred = QPixmap()
        self._backdrop_tint = None
        self._live_backdrop = False
        self.highlight = QRectF()
        self.highlight_target = QRectF()
        self.motion_start = QRectF()
        self.motion_progress = 1.
        self.pointer = QPointF(-1000,-1000)
        self.pressed = False
        self._capture_token = 0
        self._backdrop_id = 'linreburn-glass-' + uuid.uuid4().hex
        self._surface_opacity = 1.
        self.backdrop_samples = 0
        self._paint_cache = None
        self.setWindowRole('linreburn-glass-menu')
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint,True)
        self.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint,True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,False)
        self.setAutoFillBackground(False)
        self.setMouseTracking(True)
        font = QFont()
        font.setFamilies(['Inter','Noto Sans CJK SC','sans-serif'])
        font.setPixelSize(13)
        self.setFont(font)
        self.setAccessibleName(title or 'CrossPet 菜单')
        # Native layout still provides rows, scrolling, submenu placement and keys.
        self.setStyleSheet('''
          QMenu { background: transparent; border: none; padding: 17px 19px; }
          QMenu::item { background: transparent; padding: 5px 35px 5px 31px; margin: 1px 0; min-width: 170px; }
          QMenu::separator { height: 9px; background: transparent; margin: 0; }
          QMenu::indicator { width: 0; height: 0; }
          QMenu::right-arrow { width: 10px; height: 10px; }
        ''')
        self.fade = FrameAnimation(self)
        self.fade.valueChanged.connect(self._set_surface_opacity)
        self.fade.setDuration(duration('enter'))
        self.fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.focus_animation = FrameAnimation(self)
        self.focus_animation.setDuration(duration('selection'))
        self.focus_animation.setEasingCurve(QEasingCurve.Type.Linear)
        self.focus_animation.valueChanged.connect(self._highlight_changed)
        self.hovered.connect(self._focus)
        self.material_opacity = self.shared_material.opacity
        self.material_animation = FrameAnimation(self)
        self.material_animation.setDuration(duration('material'))
        self.material_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.material_animation.valueChanged.connect(self._material_frame)

    def addMenu(self,title):
        if isinstance(title,str):
            child = GlassMenu(title,self,self.preferences)
            super().addMenu(child)
            return child
        return super().addMenu(title)

    def panel_rect(self):
        return QRectF(self.rect()).adjusted(12,10,-12,-14)

    def _material_changed(self):
        self.material_animation.stop()
        if self.reduce_motion or not self.isVisible():
            self._material_frame(self.shared_material.opacity)
        else:
            self.material_animation.setStartValue(self.material_opacity)
            self.material_animation.setEndValue(self.shared_material.opacity)
            self.material_animation.start()

    def _material_frame(self, value):
        self.material_opacity = float(value)
        self.update()

    def refresh_appearance(self):
        desktop = desktop_preferences(int(time.monotonic()/3))
        mode = self.preferences.get('menuAppearance','auto')
        self.dark = mode=='dark' or (mode=='auto' and desktop['dark'])
        self.high_contrast = bool(self.preferences.get('menuHighContrast') or desktop['contrast'])
        self.reduced = bool(self.preferences.get('menuReduceTransparency') or self.high_contrast)
        self.reduce_motion = bool(self.preferences.get('menuReduceMotion') or not desktop['motion'])

    def _set_surface_opacity(self,value):
        if QApplication.platformName() == 'wayland':
            self._surface_opacity = float(value)
            self.update()
        else:
            self.setWindowOpacity(float(value))

    def showEvent(self,event):
        self.input_timestamp = 0
        parent = self.parentWidget()
        if QApplication.platformName() == 'wayland' and isinstance(parent, GlassMenu):
            # Qt 6.4 uses the requested popup origin as its xdg anchor. A
            # submenu pre-positioned to the left produces an out-of-parent
            # anchor and Mutter dismisses it. Start at a valid parent edge;
            # the compositor can flip/slide the popup to fit the monitor.
            row = parent.actionGeometry(self.menuAction())
            self.move(parent.mapToGlobal(QPoint(parent.width() - 1,
                max(0, min(row.y(), parent.height() - 1)))))
        self.refresh_appearance()
        self.highlight = self.highlight_target = QRectF()
        self.motion_progress = 1.
        self.pressed = False
        self._capture_token = getattr(self, '_capture_token', 0) + 1
        self._composite_pending = False
        self._backdrop_id = 'linreburn-glass-' + uuid.uuid4().hex
        self.capture_backdrop()
        super().showEvent(event)
        if self._composite_pending:
            return
        if not self.reduce_motion:
            self.fade.stop()
            self.fade.setStartValue(.82)
            self.fade.setEndValue(1.)
            self.fade.start()
        else:
            self._set_surface_opacity(1.)

    def capture_backdrop(self):
        self.backdrop = self.blurred = QPixmap()
        self._live_backdrop = False
        if (not self.reduced and os.environ.get('XDG_SESSION_TYPE') == 'wayland'
                and QApplication.platformName() in ('xcb', 'wayland')):
            from .desktop_backdrop import capture, set_live_blur
            self.fade.stop()
            self._composite_pending = True
            self.setWindowTitle(self._backdrop_id)
            token = self._capture_token
            def reveal(live):
                if token != self._capture_token or not self.isVisible():
                    return
                self._composite_pending = False
                self._live_backdrop = live
                self._paint_cache = None
                self._set_surface_opacity(1.)
                self.update()

            def ready(pixmap):
                if token != self._capture_token or not self.isVisible():
                    return
                self.backdrop = pixmap
                self.blurred = blur_backdrop(pixmap)
                if pixmap.isNull():
                    reveal(False)
                    return
                self.backdrop_samples += 1
                self._live_request = set_live_blur(self, self._backdrop_id, self.panel_rect(), PANEL_RADIUS, reveal,
                    options.get('popup_parent'), options.get('popup_depth', 0))
            options = {'window_token':self._backdrop_id}
            if QApplication.platformName() == 'wayland':
                parent = self.parentWidget()
                depth = 0
                while isinstance(parent, GlassMenu):
                    depth += 1
                    parent = parent.parentWidget()
                options.update(popup_parent=parent.window().windowTitle() if parent else '',
                               popup_depth=depth)
            self._capture_request = capture(self, self.geometry(), ready, **options)
            return
        if self.reduced or QApplication.platformName() not in ('xcb','windows','cocoa'):
            return
        screen = QGuiApplication.screenAt(self.geometry().center()) or self.screen()
        if not screen:
            return
        # QScreen's xcb/windows grabWindow(0, ...) offsets are screen-local;
        # Qt's platform backend adds the screen origin itself. Passing global
        # menu coordinates here applies that origin twice on secondary screens.
        # Cocoa uses global coordinates. Keep the sample only in RAM.
        area = self.geometry()
        if QApplication.platformName() in ('xcb','windows'):
            area.translate(-screen.geometry().topLeft())
        self.backdrop = screen.grabWindow(0,area.x(),area.y(),area.width(),area.height())
        if not self.backdrop.isNull():
            self.backdrop_samples += 1
            self.blurred = blur_backdrop(self.backdrop)

    def hideEvent(self,event):
        self._capture_token = getattr(self, '_capture_token', 0) + 1
        self._paint_cache = None
        self.fade.stop()
        self.focus_animation.stop()
        self.material_animation.stop()
        self.material_opacity = self.shared_material.opacity
        self.backdrop = self.blurred = QPixmap()
        self._backdrop_tint = None
        self._live_backdrop = False
        super().hideEvent(event)

    def _highlight_changed(self,value):
        self.motion_progress = float(value)
        # Fast approach, soft landing. Deformation is painted separately so the
        # native row hit boxes and keyboard targets never move.
        t = 1-(1-self.motion_progress)**3
        a,b = self.motion_start,self.highlight_target
        self.highlight = QRectF(a.x()+(b.x()-a.x())*t,a.y()+(b.y()-a.y())*t,
                               a.width()+(b.width()-a.width())*t,a.height()+(b.height()-a.height())*t)
        self.update()

    def _focus(self,action):
        # QMenu propagates descendant hover signals to ancestors.
        if action not in self.actions() or action.isSeparator() or isinstance(action, QWidgetAction) or not action.isEnabled():
            return
        geometry = self.actionGeometry(action)
        if geometry.isEmpty():
            return
        target = QRectF(geometry).adjusted(-2,0,2,0)
        if target==self.highlight_target:
            return
        self.focus_animation.stop()
        self.motion_start = QRectF(self.highlight if not self.highlight.isEmpty() else target)
        self.highlight_target = target
        if self.reduce_motion:
            self.motion_progress = 1.
            self.highlight = target
            self.update()
        else:
            self.focus_animation.setStartValue(0.)
            self.focus_animation.setEndValue(1.)
            self.focus_animation.start()

    def mousePressEvent(self,event):
        if not self.panel_rect().contains(event.position()):
            self.close()
            event.accept()
            return
        self.pressed = True
        self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self,event):
        self.input_timestamp = event.timestamp()
        pressed = self.pressed
        self.pressed = False
        self.update()
        if pressed and event.button() == Qt.MouseButton.LeftButton:
            if self._trigger_inline(self.actionAt(event.pos())):
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self,event):
        self.input_timestamp = event.timestamp()
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            if self._trigger_inline(self.activeAction()):
                event.accept()
                return
        super().keyPressEvent(event)

    @staticmethod
    def _trigger_inline(action):
        if action is None or not action.isEnabled() or not action.property('glassStayOpen'):
            return False
        action.trigger()
        return True

    def mouseMoveEvent(self,event):
        self.pointer = event.position()
        super().mouseMoveEvent(event)
        if self.activeAction():
            self.update()

    def selection_color(self):
        if self.high_contrast:
            return QColor('#a8d5ff' if self.dark else '#004a9f')
        return QColor('#8ac4ff' if self.dark else '#0050a4')

    def capsule_rect(self):
        rect = QRectF(self.highlight)
        if not self.reduce_motion:
            t = self.motion_progress
            travel = abs(self.highlight_target.center().y()-self.motion_start.center().y())
            # Elongate a little in transit, then gently widen as the lens settles.
            stretch = math.sin(math.pi*t)*min(3.4,1.1+travel*.035)
            settle = math.sin(math.pi*min(1,max(0,(t-.38)/.62))) * 1.2
            rect.adjust(-settle,-stretch*.5,settle,stretch*.5)
            if self.pressed:
                rect.adjust(1.4,.6,-1.4,-.6)
        return rect.adjusted(0,.2,0,-.2)

    def paint_selection(self,p):
        rect = self.capsule_rect()
        # Selected rows retain the original capsule geometry.
        radius = rect.height()/2
        path = QPainterPath();path.addRoundedRect(rect,radius,radius)
        # A neutral lens with a fine optical rim, matching the supplied reference.
        # One theme accent for the entire selected label, icon and arrow.
        # A neutral supporting lens preserves contrast without changing ink
        # along a row or falling back to white in nested menus.
        p.setPen(Qt.PenStyle.NoPen)
        for spread in (3,2,1):
            p.setBrush(QColor(0,0,0,4 if self.dark else 3))
            p.drawRoundedRect(rect.adjusted(-spread*.4,1,spread*.4,1+spread*.6),radius+1,radius+1)
        p.save();p.setClipPath(path,Qt.ClipOperation.IntersectClip)
        fill = QLinearGradient(rect.topLeft(),rect.bottomLeft())
        if self.high_contrast:
            fill.setColorAt(0,QColor('#343d4a' if self.dark else '#ffffff'))
            fill.setColorAt(1,QColor('#343d4a' if self.dark else '#ffffff'))
        elif self.reduced:
            fill.setColorAt(0,QColor('#434d5d' if self.dark else '#ffffff'))
            fill.setColorAt(1,QColor('#353e4d' if self.dark else '#edf2f8'))
        else:
            fill.setColorAt(0,QColor(40,48,63,240) if self.dark else QColor(250,252,255,235))
            fill.setColorAt(.52,QColor(33,41,56,235) if self.dark else QColor(240,246,253,230))
            fill.setColorAt(1,QColor(35,45,62,240) if self.dark else QColor(230,239,251,235))
        p.fillPath(path,fill)
        if not self.reduced:
            # One short light sweep per focus change; no persistent animation loop.
            if not self.reduce_motion and self.motion_progress<1:
                x = rect.left()-rect.width()*.6+self.motion_progress*rect.width()*2.2
                sheen = QLinearGradient(x-45,rect.top(),x+45,rect.bottom())
                sheen.setColorAt(0,QColor(255,255,255,0));sheen.setColorAt(.5,QColor(255,255,255,40 if self.dark else 95));sheen.setColorAt(1,QColor(255,255,255,0))
                p.fillPath(path,sheen)
            if rect.contains(self.pointer):
                glow = QRadialGradient(self.pointer,75)
                glow.setColorAt(0,QColor(255,255,255,22 if self.dark else 58))
                glow.setColorAt(1,QColor(255,255,255,0))
                p.fillPath(path,glow)
        p.restore()
        rim = QLinearGradient(rect.topLeft(),rect.bottomRight())
        rim.setColorAt(0,QColor(255,255,255,135 if self.dark else 170))
        rim.setColorAt(.32,QColor(193,210,230,55 if self.dark else 125))
        rim.setColorAt(.67,QColor(111,167,193,80 if self.dark else 75))
        rim.setColorAt(.86,QColor(169,161,203,75 if self.dark else 110))
        rim.setColorAt(1,QColor(255,255,255,115 if self.dark else 160))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(self.selection_color(),1.25) if self.high_contrast else QPen(QBrush(rim),.95))
        p.drawRoundedRect(rect.adjusted(.5,.5,-.5,-.5),radius-.5,radius-.5)
        p.setPen(QPen(QColor(255,255,255,25 if self.dark else 150),.65))
        p.drawRoundedRect(rect.adjusted(1.4,1.4,-1.4,-1.4),radius-1.4,radius-1.4)

    @staticmethod
    def luminance(color):
        return .2126*LINEAR_CHANNEL[color.red()]+.7152*LINEAR_CHANNEL[color.green()]+.0722*LINEAR_CHANNEL[color.blue()]

    @staticmethod
    def contrast(first, second):
        return (max(first, second) + .05) / (min(first, second) + .05)

    def adapts_to_backdrop(self):
        return (self.preferences.get('menuAppearance', 'auto') == 'auto'
                and not self.reduced and not self.blurred.isNull())

    def _tinted_luminance(self, rgb, opacity):
        tint = DARK_TINT if self.dark else LIGHT_TINT
        # Include the strongest white reflection on the dark material.
        reflection = (26 / 255) * opacity if self.dark else 0.
        color = QColor(*(round((channel + (base - channel) * opacity) * (1 - reflection)
                               + 255 * reflection) for channel, base in zip(rgb, tint)))
        return self.luminance(color)

    def _adaptive_opacity(self):
        key = (self.blurred.cacheKey(), self.dark)
        if self._backdrop_tint is None or self._backdrop_tint[0] != key:
            image = self.blurred.toImage()
            samples = [image.pixelColor((2 * column + 1) * image.width() // 18,
                                        (2 * row + 1) * image.height() // 14)
                       for row in range(7) for column in range(9)]
            samples.sort(key=self.luminance, reverse=self.dark)
            rgbs = [sample.getRgb()[:3] for sample in samples]
            average = tuple(sum(channel) / len(rgbs) for channel in zip(*rgbs))
            boundary = self.luminance(QColor(MENU_INK[0 if self.dark else 1]))
            boundary = ((boundary + .05) / 4.7 - .05 if self.dark
                        else (boundary + .05) * 4.7 - .05)

            def tint_needed(rgb):
                low, high = 0., 1.
                for _ in range(8):
                    middle = (low + high) / 2
                    brightness = self._tinted_luminance(rgb, middle)
                    meets_target = brightness <= boundary if self.dark else brightness >= boundary
                    if meets_target:
                        high = middle
                    else:
                        low = middle
                return high

            # The average handles broad changes. A sample from the more
            # challenging end catches smaller bright or dark areas.
            typical = max(tint_needed(average), tint_needed(rgbs[len(rgbs) // 10]))
            strongest = tint_needed(rgbs[0])
            self._backdrop_tint = (key, typical, strongest, rgbs[0], rgbs[-1])
        _, typical, strongest, most_difficult, easiest = self._backdrop_tint
        opacity = max(self.material_opacity, min(typical, self.material_opacity + MAX_TINT_BOOST))
        if opacity < strongest:
            dark, light = sorted(self._tinted_luminance(rgb, opacity)
                                 for rgb in (most_difficult, easiest))
            # On a mixed backdrop, add enough tint for a single ink if
            # neither pure black nor pure white works across the extremes.
            if max(self.contrast(0., dark), self.contrast(1., light)) < MIN_TEXT_CONTRAST:
                return strongest
        return opacity

    @staticmethod
    @lru_cache(maxsize=4096)
    def _ink(rgb,destructive):
        background = GlassMenu.luminance(QColor.fromRgb(rgb))
        choices = WARNING_INK if destructive else MENU_INK
        def contrast(color):
            return GlassMenu.contrast(GlassMenu.luminance(QColor(color)), background)
        best = max(choices,key=contrast)
        if contrast(best) < MIN_TEXT_CONTRAST:
            best = max(('#ffffff','#000000'),key=contrast)
        return QColor(best)

    def _row_ink(self, surface, rect, destructive):
        ratio = surface.devicePixelRatio()
        left = max(0, round((rect.left() + 5) * ratio))
        right = max(0, min(surface.width() - 1, round((rect.right() - 5) * ratio)))
        step = max(1, round(4 * ratio))
        columns = [*range(min(left, right), right, step), right]
        samples = [self.luminance(surface.pixelColor(x, y))
                   for y in {max(0, min(surface.height() - 1,
                                       round((rect.y() + rect.height() * fraction) * ratio)))
                             for fraction in (.25, .5, .75)}
                   for x in columns]
        darkest, brightest = min(samples), max(samples)
        palette = WARNING_INK if destructive else MENU_INK
        preferred = (0, 1) if self.dark else (1, 0)
        for index in preferred:
            ink = QColor(palette[index])
            luminance = self.luminance(ink)
            # A color inside the background range can match a point in it.
            background = min(brightest, max(darkest, luminance))
            if self.contrast(luminance, background) >= MIN_TEXT_CONTRAST:
                return ink
        return QColor('white' if self.contrast(1., brightest) >= self.contrast(0., darkest) else 'black')

    def foreground(self, surface, x, y, active=False, destructive=False):
        if active:
            return self.selection_color()
        ratio = surface.devicePixelRatio()
        x = max(0,min(surface.width()-1,round(x*ratio)))
        y = max(0,min(surface.height()-1,round(y*ratio)))
        return self._ink(surface.pixelColor(x,y).rgb(),destructive)

    def text_brush(self, surface, rect, active=False, destructive=False):
        if active:
            return QBrush(self.selection_color())
        # The popup may straddle unrelated light/dark windows. Adapt along the
        # label, rather than assigning one system-theme color to the whole menu.
        gradient = QLinearGradient(rect.left(),0,rect.right(),0)
        previous = None
        width = max(1,rect.width())
        for x in range(round(rect.left()),round(rect.right())+1,4):
            color = self.foreground(surface,x,rect.center().y(),active,destructive)
            position = max(0.,min(1.,(x-rect.left())/width))
            if previous is None or color != previous:
                if previous is not None:
                    gradient.setColorAt(max(0.,position-.00001),previous)
                gradient.setColorAt(position,color)
                previous = color
        if previous is not None:
            gradient.setColorAt(1.,previous)
        return QBrush(gradient)

    def _build_material(self, reference=None):
        frame = QPixmap(self.size()*self.devicePixelRatioF())
        frame.setDevicePixelRatio(self.devicePixelRatioF())
        frame.fill(Qt.GlobalColor.transparent)
        p = QPainter(frame)
        p.setRenderHints(QPainter.RenderHint.Antialiasing|QPainter.RenderHint.SmoothPixmapTransform)
        panel = self.panel_rect()
        radius = PANEL_RADIUS
        path = QPainterPath()
        path.addRoundedRect(panel,radius,radius)
        # The native menu retains its placement/hit-box margins, but those
        # margins must stay completely transparent, including in submenus.
        # Paint one glass surface only, without a second exterior plate/shadow.
        p.save()
        p.setClipPath(path)
        if reference is None and not self.blurred.isNull():
            p.drawPixmap(QRectF(self.rect()),self.blurred,QRectF(self.blurred.rect()))
        opacity = self._adaptive_opacity() if self.adapts_to_backdrop() else self.material_opacity
        alpha = 255 if self.reduced or self.blurred.isNull() else round(opacity*255)
        base = QColor(*(DARK_TINT if self.dark else LIGHT_TINT), alpha)
        if self.high_contrast:
            base = QColor('#17191f' if self.dark else '#ffffff')
        p.fillPath(path,base)
        if not self.reduced:
            wash = QLinearGradient(panel.topLeft(),panel.bottomRight())
            wash.setColorAt(0,QColor(255,255,255,round((26 if self.dark else 100)*opacity)))
            wash.setColorAt(.42,QColor(255,255,255,round(2*opacity)))
            wash.setColorAt(1,QColor(160,187,235,round((12 if self.dark else 22)*opacity)))
            p.fillPath(path,wash)
            # Thin optical rim, sampled slightly larger to suggest edge lensing.
            if reference is None and not self.backdrop.isNull():
                inner = QPainterPath(); inner.addRoundedRect(panel.adjusted(2,2,-2,-2),radius-2,radius-2)
                p.save(); p.setClipPath(path.subtracted(inner)); p.setOpacity(.34)
                p.drawPixmap(QRectF(self.rect()).adjusted(-3,-3,3,3),self.backdrop,QRectF(self.backdrop.rect()))
                p.restore()
        p.restore()
        surface = frame.toImage() if reference is None else reference
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QBrush(QColor('#e7e9ef' if self.dark else '#5d6678') if self.high_contrast else self.text_brush(surface,panel)),1.2 if self.high_contrast else 1.))
        p.setOpacity(1. if self.high_contrast else .24)
        p.drawRoundedRect(panel.adjusted(.5,.5,-.5,-.5),radius,radius)
        p.setOpacity(1.)
        p.setPen(QPen(QColor(0,0,0,40 if self.dark else 16),.7))
        p.drawRoundedRect(panel.adjusted(1.5,1.5,-1.5,-1.5),radius-1,radius-1)
        p.setClipPath(path)
        p.end()
        return frame,path

    def _cache_key(self):
        # QAction state and native row geometry can change while a popup is open.
        rows = tuple((a.text(),a.isVisible(),a.isEnabled(),a.isCheckable(),a.isChecked(),a.isSeparator(),
                      a.property('glassSymbol'),a.property('glassDestructive'),a.property('glassDetail'),bool(a.menu()),
                      self.actionGeometry(a).getRect()) for a in self.actions())
        return (self.size().width(),self.size().height(),self.devicePixelRatioF(),
                self.material_opacity,self.dark,self.reduced,self.high_contrast,self.adapts_to_backdrop(),self._live_backdrop,
                self.backdrop.cacheKey(),self.blurred.cacheKey(),self.font().toString(),rows)

    def _paint_actions(self,p,surface,actions,selected=None):
        base_opacity = p.opacity()
        adaptive = self.adapts_to_backdrop()
        for action in actions:
            if not action.isVisible() or isinstance(action, QWidgetAction):
                continue
            rect = QRectF(self.actionGeometry(action))
            if rect.isEmpty():
                continue
            if action.isSeparator():
                p.setPen(QPen(self.text_brush(surface,rect),.8))
                p.setOpacity(base_opacity*.16)
                p.drawLine(QLineF(rect.left()+5,rect.center().y(),rect.right()-5,rect.center().y()))
                p.setOpacity(base_opacity)
                continue
            active = action==selected and action.isEnabled()
            destructive = bool(action.property('glassDestructive'))
            if adaptive and not active:
                ink = self._row_ink(surface, rect, destructive)
            else:
                ink = self.foreground(surface,rect.left()+13,rect.center().y(),active,destructive)
            p.setFont(self.font())
            label = action.text().split('\t')[0].replace('&&','\0').replace('&','').replace('\0','&')
            detail = action.property('glassDetail')
            text_rect = rect.adjusted(30,0,-23,0)
            if detail:
                detail_rect = rect.adjusted(30,0,-10,0)
                metrics = p.fontMetrics()
                available = int(detail_rect.width())-metrics.horizontalAdvance(label)-12
                detail = metrics.elidedText(detail,Qt.TextElideMode.ElideRight,max(0,available))
                text_rect.setRight(detail_rect.right()-metrics.horizontalAdvance(detail)-12)
            brush = QBrush(ink) if adaptive else self.text_brush(surface,text_rect,active,destructive)
            p.setPen(QPen(brush,1))
            if not action.isEnabled():
                p.setOpacity(base_opacity*.6)
            p.drawText(text_rect,Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft,label)
            if detail:
                if not adaptive or active:
                    p.setOpacity(base_opacity*(.78 if action.isEnabled() else .6))
                detail_brush = brush if adaptive else self.text_brush(surface,detail_rect,active)
                p.setPen(QPen(detail_brush,1))
                p.drawText(detail_rect,Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignRight,detail)
            name = 'check' if action.isChecked() else action.property('glassSymbol')
            if name:
                icon_rect = QRectF(rect.left()+5,rect.center().y()-8,16,16)
                symbol(str(name),ink.name(QColor.NameFormat.HexRgb)).render(p,icon_rect)
            if action.menu():
                secondary = ink if adaptive else self.foreground(surface,rect.right()-11,rect.center().y(),active)
                symbol('chevron',secondary.name()).render(p,QRectF(rect.right()-17,rect.center().y()-6,12,12))
            p.setOpacity(base_opacity)

    def paintEvent(self,event):
        if getattr(self, '_composite_pending', False):
            # Qt Wayland has no window-opacity operation. Clear the backing
            # store until the compositor has captured behind this menu.
            p = QPainter(self)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            p.fillRect(self.rect(), Qt.GlobalColor.transparent)
            p.end()
            return
        key = self._cache_key()
        if self._paint_cache is None or self._paint_cache[0] != key:
            frame,path = self._build_material()
            reference = frame.toImage()
            glass = self._build_material(reference)[0] if self._live_backdrop else frame
            labels = QPixmap(frame.size())
            labels.setDevicePixelRatio(frame.devicePixelRatioF())
            labels.fill(Qt.GlobalColor.transparent)
            p = QPainter(labels)
            p.setRenderHints(QPainter.RenderHint.Antialiasing|QPainter.RenderHint.SmoothPixmapTransform)
            p.setClipPath(path)
            self._paint_actions(p,reference,self.actions())
            p.end()
            self._paint_cache = (key,frame,path,labels,glass)
        _,base,path,labels,glass = self._paint_cache
        selected = self.activeAction()
        dynamic = []
        frame = glass
        if selected and not selected.isSeparator() and not isinstance(selected,QWidgetAction) and selected.isEnabled():
            if self.highlight.isEmpty():
                self.highlight = QRectF(self.actionGeometry(selected)).adjusted(-2,0,2,0)
            frame = QPixmap(glass)
            p = QPainter(frame)
            p.setRenderHints(QPainter.RenderHint.Antialiasing|QPainter.RenderHint.SmoothPixmapTransform)
            p.setClipPath(path)
            self.paint_selection(p)
            p.end()
            capsule = self.capsule_rect().adjusted(-2,-3,2,3)
            dynamic = [a for a in self.actions() if a==selected or capsule.intersects(QRectF(self.actionGeometry(a)))]
        p = QPainter(self)
        if QApplication.platformName() == 'wayland':
            p.setOpacity(self._surface_opacity)
        p.setRenderHints(QPainter.RenderHint.Antialiasing|QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(0,0,frame)
        p.save()
        stable = QRegion(self.rect())
        for action in dynamic:
            stable = stable.subtracted(QRegion(self.actionGeometry(action)))
        p.setClipRegion(stable)
        p.drawPixmap(0,0,labels)
        p.restore()
        if dynamic:
            p.setClipPath(path)
            self._paint_actions(p,(base if self._live_backdrop else frame).toImage(),dynamic,selected)
        p.end()



def decorate_menu(menu):
    """Use monochrome icons consistently within the root's functional groups."""
    icons = {'摸摸头':'heart','戳一下':'touch','召唤彩蛋':'sparkles','换角色':'person','显示层级':'layers',
             '设置…':'settings','喂点白饭':'rice','自定义组件透明度':'settings','存储占用…':'grid','演示动作':'play','动作与场景':'play','动作与场景预览…':'grid','恢复真实工作状态':'refresh',
             '桌面小组件…':'widgets','立即刷新额度':'refresh','管理与设置…':'settings','隐藏此小组件':'eye',
             '暂时隐藏':'eye','显示桌宠':'eye','回到屏幕右下角':'home','退出':'power'}
    for action in menu.actions():
        if action.text() in icons:
            action.setProperty('glassSymbol',icons[action.text()])
    return menu
