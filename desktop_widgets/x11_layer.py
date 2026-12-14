"""EWMH desktop placement for a regular, non-focusable Qt window."""
import ctypes as C
from ctypes.util import find_library
import re

from PyQt6.QtCore import QObject, QSocketNotifier


WINDOW_TYPE = '_NET_WM_WINDOW_TYPE'
STATE = '_NET_WM_STATE'
DESKTOP = '_NET_WM_DESKTOP'
STACK = '_NET_CLIENT_LIST_STACKING'
SHARED_STATES = (f'{STATE}_SKIP_TASKBAR', f'{STATE}_SKIP_PAGER', f'{STATE}_STICKY')
# DING initially names its windows "Desktop Icons N". It can switch to
# the coordinate form once it has received updated display geometry.
DING_TITLE = re.compile(rb'(?:@![^;]*;[A-Z]*D[A-Z]*|Desktop Icons [1-9][0-9]*)')

Window = Atom = C.c_ulong
Display = C.c_void_p


def layer_properties(layer):
    above = layer == 'above'
    return {
        WINDOW_TYPE: ('ATOM', (f'{WINDOW_TYPE}_{"UTILITY" if above else "DESKTOP"}',)),
        STATE: ('ATOM', SHARED_STATES + ((f'{STATE}_ABOVE',) if above else ())),
        DESKTOP: ('CARDINAL', (0xFFFFFFFF,)),
    }


class ClientMessage(C.Structure):
    _fields_ = [('type', C.c_int), ('serial', C.c_ulong), ('send_event', C.c_int),
                ('display', Display), ('window', Window), ('message_type', Atom),
                ('format', C.c_int), ('data', C.c_long * 5)]


class PropertyEvent(C.Structure):
    _fields_ = [('type', C.c_int), ('serial', C.c_ulong), ('send_event', C.c_int),
                ('display', Display), ('window', Window), ('atom', Atom),
                ('time', C.c_ulong), ('state', C.c_int)]


class XEvent(C.Union):
    _fields_ = [('type', C.c_int), ('client', ClientMessage), ('property', PropertyEvent),
                ('pad', C.c_long * 24)]


class PropertyCookie(C.Structure):
    _fields_ = [('sequence', C.c_uint)]


class PropertyReply(C.Structure):
    _fields_ = [('response_type', C.c_uint8), ('format', C.c_uint8),
                ('sequence', C.c_uint16), ('length', C.c_uint32),
                ('type', C.c_uint32), ('bytes_after', C.c_uint32), ('value_len', C.c_uint32)]


class WindowProperties:
    """Use checked XCB reads so a sibling vanishing mid-restack is harmless."""
    def __init__(self, display):
        bridge = C.CDLL('libX11-xcb.so.1')
        bridge.XGetXCBConnection.argtypes = [Display]
        bridge.XGetXCBConnection.restype = C.c_void_p
        self.connection = bridge.XGetXCBConnection(display)
        self.lib = C.CDLL('libxcb.so.1')
        self.lib.xcb_get_property.argtypes = [C.c_void_p, C.c_uint8, *[C.c_uint32] * 5]
        self.lib.xcb_get_property.restype = PropertyCookie
        self.lib.xcb_get_property_reply.argtypes = [C.c_void_p, PropertyCookie, C.c_void_p]
        self.lib.xcb_get_property_reply.restype = C.POINTER(PropertyReply)
        self.lib.xcb_get_property_value.argtypes = [C.POINTER(PropertyReply)]
        self.lib.xcb_get_property_value.restype = C.c_void_p
        self.free = C.CDLL(None).free
        self.free.argtypes = [C.c_void_p]
        self.free.restype = None

    def read(self, window, key, kind, limit):
        cookie = self.lib.xcb_get_property(self.connection, 0, window, key, kind, 0, limit)
        reply = self.lib.xcb_get_property_reply(self.connection, cookie, None)
        if not reply:
            return None
        try:
            info = reply.contents
            if info.type == kind:
                data = self.lib.xcb_get_property_value(reply)
                if info.format == 32:
                    return C.cast(data, C.POINTER(C.c_uint32))[:info.value_len]
                if info.format == 8:
                    return C.string_at(data, info.value_len)
            return None
        finally:
            self.free(reply)


def _xlib():
    name = find_library('X11')
    if not name:
        return None
    lib = C.CDLL(name)
    byte_pointer = C.POINTER(C.c_ubyte)
    functions = {
        'XOpenDisplay': (Display, [C.c_char_p]),
        'XCloseDisplay': (C.c_int, [Display]),
        'XConnectionNumber': (C.c_int, [Display]),
        'XDefaultRootWindow': (Window, [Display]),
        'XInternAtom': (Atom, [Display, C.c_char_p, C.c_int]),
        'XChangeProperty': (C.c_int, [Display, Window, Atom, Atom, C.c_int, C.c_int, byte_pointer, C.c_int]),
        'XSelectInput': (C.c_int, [Display, Window, C.c_long]),
        'XSync': (C.c_int, [Display, C.c_int]),
        'XPending': (C.c_int, [Display]),
        'XNextEvent': (C.c_int, [Display, C.POINTER(XEvent)]),
        'XSendEvent': (C.c_int, [Display, Window, C.c_int, C.c_long, C.POINTER(XEvent)]),
        'XFlush': (C.c_int, [Display]),
    }
    for name, (result, args) in functions.items():
        function = getattr(lib, name)
        function.restype = result
        function.argtypes = args
    return lib


class X11Layer(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.display = None
        self.properties = None
        self.notifier = None
        self.window = None
        self.layer = None
        self.atoms = {}
        try:
            self.lib = _xlib()
            self.display = self.lib.XOpenDisplay(None) if self.lib else None
        except (AttributeError, OSError):
            return
        if self.display:
            self.root = self.lib.XDefaultRootWindow(self.display)
            try:
                self.properties = WindowProperties(self.display)
            except (AttributeError, OSError):
                return
            self.notifier = QSocketNotifier(self.lib.XConnectionNumber(self.display),
                                            QSocketNotifier.Type.Read, self)
            self.notifier.activated.connect(self._process_events)
            self.lib.XSelectInput(self.display, self.root, 1 << 22)  # PropertyChangeMask
            self.lib.XFlush(self.display)

    def _atom(self, name):
        if name not in self.atoms:
            self.atoms[name] = self.lib.XInternAtom(self.display, name.encode('ascii'), 0)
        return self.atoms[name]

    def apply(self, window, layer):
        if not self.display:
            return
        self.window, self.layer = window, layer
        properties = layer_properties(layer)
        properties['_NET_WM_USER_TIME'] = ('CARDINAL', (0,))
        for prop, (kind, values) in properties.items():
            numbers = [self._atom(value) if isinstance(value, str) else value for value in values]
            # Xlib's format 32 uses native longs even on 64-bit machines.
            data = (C.c_ulong * len(numbers))(*numbers)
            self.lib.XChangeProperty(self.display, window, self._atom(prop), self._atom(kind),
                                     32, 0, C.cast(data, C.POINTER(C.c_ubyte)), len(data))
        # Complete property changes before Qt maps using its own X connection.
        self.lib.XSync(self.display, 0)

    def _read(self, window, key, kind, limit):
        assert self.properties is not None
        return self.properties.read(window, self._atom(key), self._atom(kind), limit)

    def restack(self):
        if not self.properties or self.layer != 'desktop' or not self.window:
            return
        stack = self._read(self.root, STACK, 'WINDOW', 4096) or []
        if self.window not in stack:
            return
        desktop_type = self._atom(f'{WINDOW_TYPE}_DESKTOP')
        for sibling in reversed(stack[stack.index(self.window) + 1:]):
            if desktop_type not in (self._read(sibling, WINDOW_TYPE, 'ATOM', 8) or []):
                continue
            title = self._read(sibling, '_NET_WM_NAME', 'UTF8_STRING', 128) or b''
            if DING_TITLE.fullmatch(title):
                # Request a sibling-relative move through the WM. Mutter constrains
                # it to the DESKTOP layer, below every normal application window.
                event = XEvent()
                event.client = ClientMessage(33, 0, 1, self.display, self.window,
                                             self._atom('_NET_RESTACK_WINDOW'), 32,
                                             (C.c_long * 5)(2, sibling, 0, 0, 0))
                self.lib.XSendEvent(self.display, self.root, 0, (1 << 19) | (1 << 20), C.byref(event))
                self.lib.XFlush(self.display)
                break

    def _process_events(self):
        event = XEvent()
        changed = False
        while self.display and self.lib.XPending(self.display):
            self.lib.XNextEvent(self.display, C.byref(event))
            if event.type == 28 and event.property.atom == self._atom(STACK):
                changed = True
        if changed:
            self.restack()

    def close(self):
        if self.display:
            if self.notifier is not None:
                self.notifier.setEnabled(False)
            self.lib.XCloseDisplay(self.display)
            self.display = None
            self.properties = None
