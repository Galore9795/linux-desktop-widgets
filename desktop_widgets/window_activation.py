"""User-initiated window lookup and activation on GNOME Wayland and X11."""
import os
import re
import shutil
import subprocess
import time

_SERVICE = 'local.linreburn.CrossPet'
_DEST = 'org.gnome.Shell'
_PATH = '/local/linreburn/CrossPet'
_BUS = None


def _call(method, params=None, timeout=800):
    global _BUS
    from gi.repository import Gio, GLib
    if _BUS is None:
        _BUS = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    reply = _BUS.call_sync(
        _DEST, _PATH, _SERVICE, method, params,
        GLib.VariantType.new('(s)'),
        Gio.DBusCallFlags.NONE, timeout, None)
    return reply.unpack()[0]


def available():
    return bool(os.environ.get('DBUS_SESSION_BUS_ADDRESS'))


def request_activation(identities=(), title='', *, wait_for_change=False):
    """Return 'activated', 'pending', 'denied', or None when unavailable."""
    if not available():
        return None
    try:
        from gi.repository import GLib
    except ImportError:
        return None
    try:
        params = GLib.Variant('(assb)', (identities, title, wait_for_change))
        return _call('RequestActivation', params, timeout=250)
    except (ImportError, GLib.Error):
        return None


def find_window(identities, title=''):
    """Find an exact X11/XWayland app match, topmost first."""
    if not os.environ.get('DISPLAY') or not shutil.which('xprop'):
        return None
    names = {name.lower().removesuffix('.desktop') for name in identities}

    def query(*args, timeout):
        return subprocess.run(['xprop', *args], capture_output=True, text=True,
                              errors='replace', timeout=timeout, check=False).stdout

    deadline = time.monotonic() + .25
    try:
        stack = query('-root', '_NET_CLIENT_LIST_STACKING', timeout=.1)
        for window in reversed(re.findall(r'0x[0-9a-fA-F]+', stack)):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            details = query('-id', window, 'WM_CLASS', '_GTK_APPLICATION_ID',
                            '_NET_WM_WINDOW_TYPE', '_NET_WM_NAME', timeout=remaining)
            props = {line.split('(', 1)[0]: line.partition(' = ')[2] for line in details.splitlines()}
            if title and props.get('_NET_WM_NAME') != f'"{title}"':
                continue
            kind = props.get('_NET_WM_WINDOW_TYPE')
            if kind and '_NET_WM_WINDOW_TYPE_NORMAL' not in kind and not title:
                continue
            classes = re.findall(r'"([^"\n]+)"', props.get('WM_CLASS', '') + props.get('_GTK_APPLICATION_ID', ''))
            if any(name.lower().removesuffix('.desktop') in names for name in classes):
                return int(window, 16)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return None


class InputShape:
    """Minimal X11 client helper for activating an existing studio window."""

    def __init__(self):
        import ctypes
        from ctypes.util import find_library
        self.display = None
        self.lib = None
        self.xevent_type = None
        self.c = ctypes
        try:
            self.lib = ctypes.CDLL(find_library('X11'))
            self.lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
            self.lib.XOpenDisplay.restype = ctypes.c_void_p
            self.lib.XFlush.argtypes = [ctypes.c_void_p]
            self.lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
            self.lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
            self.lib.XInternAtom.restype = ctypes.c_ulong
            self.lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            self.lib.XDefaultRootWindow.restype = ctypes.c_ulong

            class XClientMessageData(ctypes.Union):
                _fields_ = [('b', ctypes.c_char * 20), ('s', ctypes.c_short * 10), ('l', ctypes.c_long * 5)]

            class XClientMessageEvent(ctypes.Structure):
                _fields_ = [('type', ctypes.c_int), ('serial', ctypes.c_ulong), ('send_event', ctypes.c_int),
                            ('display', ctypes.c_void_p), ('window', ctypes.c_ulong), ('message_type', ctypes.c_ulong),
                            ('format', ctypes.c_int), ('data', XClientMessageData)]

            class XEvent(ctypes.Union):
                _fields_ = [('type', ctypes.c_int), ('xclient', XClientMessageEvent), ('pad', ctypes.c_long * 24)]

            self.xevent_type = XEvent
            self.lib.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.POINTER(XEvent)]
            self.lib.XSendEvent.restype = ctypes.c_int
            self.display = self.lib.XOpenDisplay(None)
        except (OSError, TypeError, AttributeError):
            pass

    def activate_window(self, window, timestamp):
        return self._window_request(window, b'_NET_ACTIVE_WINDOW', 2, timestamp)

    def _window_request(self, window, message, first, second):
        if not self.display or not self.xevent_type:
            return False
        event = self.xevent_type()
        event.xclient.type = 33  # ClientMessage
        event.xclient.send_event = 1
        event.xclient.display = self.display
        event.xclient.window = int(window)
        event.xclient.message_type = self.lib.XInternAtom(self.display, message, 0)
        event.xclient.format = 32
        event.xclient.data.l[0] = first
        event.xclient.data.l[1] = second
        root = self.lib.XDefaultRootWindow(self.display)
        mask = (1 << 19) | (1 << 20)  # SubstructureNotifyMask | SubstructureRedirectMask
        sent = self.lib.XSendEvent(self.display, root, 0, mask, self.c.byref(event))
        self.lib.XFlush(self.display)
        return bool(sent)

    def close(self):
        if self.display:
            self.lib.XCloseDisplay(self.display)
            self.display = None
