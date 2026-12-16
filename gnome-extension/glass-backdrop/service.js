// One composite sample per menu opening. Pixels stay in memory and only the
// requested rectangle is returned to the local Qt host, never a full desktop.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GdkPixbuf from 'gi://GdkPixbuf';
import Shell from 'gi://Shell';
import {captureWindow, resolveWindow} from './window_capture.js';
import {LiveBackdrop, parseLayout} from './live_backdrop.js';
const XML = `<node><interface name="local.linreburn.MenuBackdrop">
<method name="Capture"><arg type="i" direction="in"/><arg type="i" direction="in"/>
<arg type="i" direction="in"/><arg type="i" direction="in"/>
<arg type="s" direction="out"/></method>
<method name="CaptureWindow"><arg type="s" direction="in"/>
<arg type="s" direction="out"/></method>
<method name="CapturePopup"><arg type="s" direction="in"/>
<arg type="s" direction="in"/><arg type="i" direction="in"/>
<arg type="s" direction="out"/></method>
<method name="SetLiveBlur"><arg type="s" direction="in"/><arg type="s" direction="in"/>
<arg type="i" direction="in"/><arg type="s" direction="in"/>
<arg type="b" direction="out"/></method></interface></node>`;
export class MenuBackdrop {
    constructor() {
        this._alive = true;
        this._pending = new Set();
        this._live = new LiveBackdrop();
        this._object = Gio.DBusExportedObject.wrapJSObject(XML, this);
        this._object.export(Gio.DBus.session, '/local/linreburn/CrossPetBackdrop');
    }
    CaptureAsync([x, y, width, height], invocation) {
        this._capture([x, y, width, height], this._request(invocation));
    }
    CaptureWindowAsync([title], invocation) {
        const request = this._request(invocation);
        if (!this._alive) {request.finish(''); return;}
        captureWindow(title, invocation, request, rect => this._capture(rect, request));
    }
    CapturePopupAsync([title, parentTitle, depth], invocation) {
        const request = this._request(invocation);
        if (!this._alive || parentTitle.length > 512 || depth < 0 || depth > 8) {request.finish(''); return;}
        captureWindow(title, invocation, request, rect => this._capture(rect, request), {parentTitle, depth});
    }
    async SetLiveBlurAsync([title, parentTitle, depth, text], invocation) {
        const request = this._request(invocation, true);
        try {
            const layout = parseLayout(text);
            if (!this._alive || !layout || parentTitle.length > 512 || depth < 0 || depth > 8) {
                request.finish(false);
                return;
            }
            const backend = layout.regions.length ? await this._live.prepare() : null;
            if (request.done)
                return;
            if (layout.regions.length && !backend) {
                request.finish(false);
                return;
            }
            resolveWindow(title, invocation, request, actor => {
                try {
                    request.finish(this._live.apply(actor, layout, backend));
                } catch (error) {
                    this._live.remove(actor);
                    request.finish(false);
                    logError(error);
                }
            }, {parentTitle, depth});
        } catch (error) {
            request.finish(false);
        }
    }
    _request(invocation, live = false) {
        const request = {done: false, timer: 0, timeout: 0, restore: null, cancellable: new Gio.Cancellable()};
        request.reveal = () => {
            const restore = request.restore;
            request.restore = null;
            try {restore?.();} catch (error) {logError(error);}
        };
        request.finish = value => {
            if (request.done) return;
            request.done = true;
            if (request.timer) GLib.source_remove(request.timer);
            if (request.timeout) GLib.source_remove(request.timeout);
            request.timer = 0;
            request.timeout = 0;
            request.cancellable.cancel();
            request.reveal();
            this._pending.delete(request);
            invocation.return_value(live ? new GLib.Variant('(b)', [Boolean(value)])
                                         : new GLib.Variant('(s)', [value]));
        };
        this._pending.add(request);
        request.timeout = GLib.timeout_add(GLib.PRIORITY_DEFAULT, live ? 2000 : 700, () => {
            request.timeout = 0;
            request.finish('');
            return GLib.SOURCE_REMOVE;
        });
        return request;
    }
    _capture([x, y, width, height], request) {
        const fail = () => request.finish('');
        if (!this._alive || width <= 0 || height <= 0 || width > 4096 || height > 4096) {
            fail(); return;
        }
        const shot = new Shell.Screenshot();
        try {shot.screenshot_stage_to_content((object, result) => {
            try {
                const [content, scale] = object.screenshot_stage_to_content_finish(result);
                request.reveal();
                if (request.done) return;
                if (!this._alive) { fail(); return; }
                const texture = content.get_texture();
                // The stage texture has one content scale even with mixed-DPI
                // monitors. Keep the requested extent: clipping just its origin
                // shifts the backdrop; returning a smaller image changes Qt's
                // inferred DPR and stretches it across the original menu.
                const left = Math.round(x * scale);
                const top = Math.round(y * scale);
                const outputWidth = Math.round((x + width) * scale) - left;
                const outputHeight = Math.round((y + height) * scale) - top;
                if (outputWidth <= 0 || outputHeight <= 0 ||
                    outputWidth * outputHeight > 16 * 1024 * 1024) {
                    fail(); return;
                }
                const sx = Math.max(0, left);
                const sy = Math.max(0, top);
                const w = Math.min(left + outputWidth, texture.get_width()) - sx;
                const h = Math.min(top + outputHeight, texture.get_height()) - sy;
                if (w <= 0 || h <= 0) { fail(); return; }
                const stream = Gio.MemoryOutputStream.new_resizable();
                Shell.Screenshot.composite_to_stream(texture, sx, sy, w, h, 1,
                    null, 0, 0, 1, stream, (_source, output) => {
                        try {
                            const pixbuf = Shell.Screenshot.composite_to_stream_finish(output);
                            stream.close(null);
                            if (request.done) return;
                            let bytes;
                            if (w === outputWidth && h === outputHeight) {
                                bytes = stream.steal_as_bytes().get_data();
                            } else {
                                // Only edge-clipped requests need a second PNG
                                // encode. No additional desktop pixels are read.
                                const padded = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB,
                                    true, 8, outputWidth, outputHeight);
                                padded.fill(0);
                                pixbuf.copy_area(0, 0, w, h, padded, sx - left, sy - top);
                                const [ok, png] = padded.save_to_bufferv('png', [], []);
                                if (!ok) { fail(); return; }
                                bytes = png;
                            }
                            request.finish(this._alive ? GLib.base64_encode(bytes) : '');
                        } catch (_error) { fail(); }
                        finally { if (!stream.is_closed()) stream.close(null); }
                    });
            } catch (_error) { fail(); }
        });} catch (_error) {fail();}
    }
    destroy() {
        this._alive = false;
        for (const request of [...this._pending]) request.finish('');
        this._live.destroy();
        this._object.unexport();
    }
}
