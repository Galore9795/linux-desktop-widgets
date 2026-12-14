// Resolve only the calling client's uniquely tagged menu. Qt's Wayland global
// coordinates are estimates; Mutter owns the actual position and dimensions.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Meta from 'gi://Meta';

function matchesPopup(window, popup, pid) {
    if (!popup?.parentTitle || window.get_client_type() !== Meta.WindowClientType.WAYLAND)
        return false;
    const types = [Meta.WindowType.MENU, Meta.WindowType.DROPDOWN_MENU, Meta.WindowType.POPUP_MENU];
    if (!types.includes(window.get_window_type())) return false;
    let parent = window.get_transient_for();
    let depth = 0;
    while (parent && (types.includes(parent.get_window_type()) ||
        /^linreburn-glass-[a-f0-9]{32}$/.test(parent.get_title() ?? ''))) {
        if (++depth > 8) return false;
        parent = parent.get_transient_for();
    }
    return depth === popup.depth && parent?.get_pid() === pid &&
        parent.get_title() === popup.parentTitle;
}

export function resolveWindow(title, invocation, request, ready, popup = null) {
    if (!/^linreburn-glass-[a-f0-9]{32}$/.test(title)) {
        request.finish(''); return;
    }
    Gio.DBus.session.call('org.freedesktop.DBus', '/org/freedesktop/DBus',
        'org.freedesktop.DBus', 'GetConnectionUnixProcessID',
        new GLib.Variant('(s)', [invocation.get_sender()]),
        new GLib.VariantType('(u)'), Gio.DBusCallFlags.NONE, 500,
        request.cancellable, (connection, result) => {
            try {
                const [pid] = connection.call_finish(result).deep_unpack();
                if (request.done) return;
                const deadline = GLib.get_monotonic_time() + 300000;
                const lookup = () => {
                    try {
                        if (request.done) return GLib.SOURCE_REMOVE;
                        const candidates = global.get_window_actors().filter(a =>
                            a.meta_window?.get_pid() === pid && a.visible && a.has_allocation());
                        // xdg_popup has no title setter. Match its actual
                        // transient ancestry, not Qt's estimated global origin.
                        const actor = candidates.find(a => a.meta_window.get_title() === title) ??
                            candidates.filter(a => matchesPopup(a.meta_window, popup, pid))
                                .sort((a, b) => b.meta_window.get_stable_sequence() -
                                    a.meta_window.get_stable_sequence())[0];
                        if (!actor) {
                            if (GLib.get_monotonic_time() < deadline) return GLib.SOURCE_CONTINUE;
                            request.timer = 0; request.finish(''); return GLib.SOURCE_REMOVE;
                        }
                        request.timer = 0;
                        ready(actor);
                        return GLib.SOURCE_REMOVE;
                    } catch (_error) {
                        request.timer = 0; request.finish('');
                        return GLib.SOURCE_REMOVE;
                    }
                };
                // Always defer once: the DBus request can arrive before the
                // newly mapped Qt menu has received its first allocation.
                request.timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 15, lookup);
            } catch (_error) {request.finish('');}
        });
}

export function captureWindow(title, invocation, request, ready, popup = null) {
    resolveWindow(title, invocation, request, actor => {
        const window = actor.meta_window;
        const rect = window.get_frame_rect();
        let liveActor = actor;
        let liveWindow = window;
        let destroyed = actor.connect('destroy', () => {liveActor = null; destroyed = 0;});
        let unmanaged = window.connect('unmanaged', () => {liveWindow = null; unmanaged = 0;});
        // Exclude only this actor while the compositor reads
        // the snapshot; restore without reviving closed windows.
        request.restore = () => {
            if (liveActor) {
                if (destroyed && GObject.signal_handler_is_connected(liveActor, destroyed))
                    liveActor.disconnect(destroyed);
                if (liveWindow && !liveWindow.minimized &&
                    liveWindow.get_compositor_private() === liveActor) {
                    liveActor.show();
                }
            }
            if (liveWindow && unmanaged && GObject.signal_handler_is_connected(liveWindow, unmanaged))
                liveWindow.disconnect(unmanaged);
            liveActor = liveWindow = null;
        };
        actor.hide();
        ready([rect.x, rect.y, rect.width, rect.height]);
    }, popup);
}
