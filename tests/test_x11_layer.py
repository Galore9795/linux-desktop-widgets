import ctypes
import unittest
from unittest.mock import Mock, patch

from desktop_widgets import x11_layer as x11


class LayerTests(unittest.TestCase):
    def test_desktop_ewmh(self):
        self.assertEqual(x11.layer_properties('desktop'), {
            '_NET_WM_WINDOW_TYPE': ('ATOM', ('_NET_WM_WINDOW_TYPE_DESKTOP',)),
            '_NET_WM_STATE': ('ATOM', ('_NET_WM_STATE_SKIP_TASKBAR', '_NET_WM_STATE_SKIP_PAGER',
                                      '_NET_WM_STATE_STICKY')),
            '_NET_WM_DESKTOP': ('CARDINAL', (0xFFFFFFFF,)),
        })

    def test_above_ewmh(self):
        self.assertEqual(x11.layer_properties('above'), {
            '_NET_WM_WINDOW_TYPE': ('ATOM', ('_NET_WM_WINDOW_TYPE_UTILITY',)),
            '_NET_WM_STATE': ('ATOM', ('_NET_WM_STATE_SKIP_TASKBAR', '_NET_WM_STATE_SKIP_PAGER',
                                      '_NET_WM_STATE_STICKY', '_NET_WM_STATE_ABOVE')),
            '_NET_WM_DESKTOP': ('CARDINAL', (0xFFFFFFFF,)),
        })

    def test_format_32_passes_native_long_array_and_syncs_properties(self):
        with patch.object(x11, '_xlib', return_value=None):
            layer = x11.X11Layer(None)
        layer.display = 1
        layer.lib = Mock()
        names = {}

        def atom(_, name, create):
            return names.setdefault(name.decode(), len(names) + 1)

        layer.lib.XInternAtom.side_effect = atom
        changes = []

        def change(_, win, prop, kind, fmt, mode, data, count):
            changes.append((win, prop, kind, fmt, mode,
                            ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))[:count]))

        layer.lib.XChangeProperty.side_effect = change
        layer.apply(42, 'desktop')
        self.assertEqual(changes[2], (42, names[x11.DESKTOP], names['CARDINAL'], 32, 0, [0xFFFFFFFF]))
        self.assertEqual(changes[3], (42, names['_NET_WM_USER_TIME'], names['CARDINAL'], 32, 0, [0]))
        self.assertEqual(changes[1][-1], [names[state] for state in x11.SHARED_STATES])
        layer.lib.XSync.assert_called_once_with(1, 0)
        self.assertEqual(layer.lib.mock_calls[-1][0], 'XSync')

    def test_restack_targets_ding_sibling_only_when_needed(self):
        with patch.object(x11, '_xlib', return_value=None):
            layer = x11.X11Layer(None)
        layer.display, layer.root, layer.window, layer.layer = 1, 10, 11, 'desktop'
        layer.lib = Mock()
        layer.properties = Mock()
        layer._atom = Mock(side_effect=lambda name: 20 if name.endswith('_DESKTOP') else 21)
        lookup = {(10, x11.STACK): [11, 12, 13], (12, x11.WINDOW_TYPE): [20],
                  (12, '_NET_WM_NAME'): b'@!0,0;BDHF', (13, x11.WINDOW_TYPE): [99]}
        layer._read = Mock(side_effect=lambda win, key, *_: lookup.get((win, key)))
        sent = []

        def send(_, root, propagate, mask, pointer):
            event = ctypes.cast(pointer, ctypes.POINTER(x11.XEvent)).contents.client
            sent.append((root, event.window, list(event.data)))

        layer.lib.XSendEvent.side_effect = send
        layer.restack()
        self.assertEqual(sent, [(10, 11, [2, 12, 0, 0, 0])])
        lookup[12, '_NET_WM_NAME'] = b'Desktop Icons 1'
        layer.restack()
        self.assertEqual(sent[-1], (10, 11, [2, 12, 0, 0, 0]))
        lookup[10, x11.STACK] = [12, 11, 13]
        layer.restack()
        layer.layer = 'above'
        lookup[10, x11.STACK] = [11, 12, 13]
        layer.restack()
        self.assertEqual(len(sent), 2)
