"""Use the shared GNOME glass backdrop service."""
import base64
import json
from PyQt6.QtDBus import QDBusConnection, QDBusMessage, QDBusPendingCallWatcher, QDBusPendingReply
from PyQt6.QtGui import QGuiApplication, QPixmap

INTERFACE = 'local.linreburn.MenuBackdrop'
LIVE_PATH = '/local/linreburn/CrossPetBackdrop'
LEGACY_PATH = '/local/linreburn/MenuBackdrop'


def set_live_blur(owner, window_token, area, radius, ready, popup_parent=None, popup_depth=0):
    region = [round(value) for value in area.getRect()]
    layout = {'width': owner.width(), 'height': owner.height(), 'regions': [[*region, round(radius), 1000]]}
    message = QDBusMessage.createMethodCall(
        'org.gnome.Shell', LIVE_PATH, INTERFACE, 'SetLiveBlur')
    message.setArguments([window_token, popup_parent or '', popup_depth, json.dumps(layout)])
    watcher = QDBusPendingCallWatcher(QDBusConnection.sessionBus().asyncCall(message, 2500), owner)

    def finished(call):
        reply = QDBusPendingReply(call).reply()
        ready(reply.type() == QDBusMessage.MessageType.ReplyMessage and reply.arguments() == [True])
        call.deleteLater()

    watcher.finished.connect(finished)
    return watcher


def capture(owner, area, ready, window_token=None, popup_parent=None, popup_depth=0):
    message = QDBusMessage.createMethodCall(
        'org.gnome.Shell', LIVE_PATH if window_token else LEGACY_PATH, INTERFACE,
        'CapturePopup' if popup_parent is not None else 'CaptureWindow' if window_token else 'Capture')
    message.setArguments([window_token, popup_parent, popup_depth] if popup_parent is not None
                         else [window_token] if window_token else [area.x(), area.y(), area.width(), area.height()])
    watcher = QDBusPendingCallWatcher(QDBusConnection.sessionBus().asyncCall(message, 800 if window_token else 450), owner)

    def finished(call):
        pixmap = QPixmap()
        reply = QDBusPendingReply(call).reply()
        if (window_token and reply.type() == QDBusMessage.MessageType.ErrorMessage
                and reply.errorName() in ('org.freedesktop.DBus.Error.UnknownMethod',
                                          'org.freedesktop.DBus.Error.UnknownObject')
                and QGuiApplication.platformName() == 'xcb'):
            # Keep existing XWayland installs working while the shared Shell
            # service is upgraded. Native Wayland cannot use estimated global
            # coordinates as a truthful substitute for compositor placement.
            call.deleteLater()
            owner._legacy_capture_request = capture(owner, area, ready)
            return
        if reply.type() == QDBusMessage.MessageType.ReplyMessage and reply.arguments():
            try:
                pixmap.loadFromData(base64.b64decode(reply.arguments()[0], validate=True), 'PNG')
                if not pixmap.isNull():
                    pixmap.setDevicePixelRatio(pixmap.width() / area.width())
            except (ValueError, TypeError):
                pass
        ready(pixmap)
        call.deleteLater()

    watcher.finished.connect(finished)
    return watcher
