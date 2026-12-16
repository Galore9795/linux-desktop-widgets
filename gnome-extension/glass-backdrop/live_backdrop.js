// Run the existing compositor blur at the window's paint position. This path
// never hides the client or uses a screenshot of an already composed frame.
import Gio from 'gi://Gio';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const ENGINE = 'blur-my-shell@aunetx';

export function parseLayout(text) {
    if (text.length > 512)
        return null;
    const {width, height, regions} = JSON.parse(text);
    const dimension = value => Number.isInteger(value) && value > 0 && value <= 4096;
    if (!dimension(width) || !dimension(height) || !Array.isArray(regions) || regions.length > 2)
        return null;
    if (!regions.every(region => {
        if (!Array.isArray(region) || region.length !== 6 || !region.every(Number.isInteger))
            return false;
        const [x, y, w, h, radius, strength] = region;
        return x >= 0 && y >= 0 && dimension(w) && dimension(h) &&
            x + w <= width && y + h <= height &&
            radius >= 0 && radius <= 64 && strength >= 0 && strength <= 1000;
    }))
        return null;
    return {width, height, regions};
}

export class LiveBackdrop {
    constructor() {
        this._windows = new Map();
        this._modules = null;
        this._stateSignal = Main.extensionManager.connect('extension-state-changed', (_manager, extension) => {
            if (extension.uuid === ENGINE && extension.state !== 1)
                this.clear();
        });
        this._settings = new Gio.Settings({schema_id: 'org.gnome.mutter'});
    }

    async prepare() {
        const engine = global.blur_my_shell;
        if (!engine?._effects_manager || !engine._pipelines_manager)
            return null;
        if (!this._modules) {
            const extension = Main.extensionManager.lookup(ENGINE);
            if (!extension)
                return null;
            const url = extension.dir.get_uri();
            this._modules = Promise.all([
                import(`${url}/render/dynamic_surface.js`),
                import(`${url}/components/applications/window_geometry.js`),
            ]).catch(() => null);
        }
        const modules = await this._modules;
        if (!modules || !engine._effects_manager || !engine._pipelines_manager)
            return null;
        const [{DynamicPipeline}, {compute_scale}] = modules;
        return {engine, DynamicPipeline, compute_scale};
    }

    apply(actor, layout, backend) {
        let entry = this._windows.get(actor);
        if (layout.regions.length === 0) {
            if (entry)
                this.remove(actor);
            return true;
        }
        const window = actor.meta_window;
        const frame = window.get_frame_rect();
        if (frame.width <= 0 || frame.height <= 0)
            return false;
        if (!entry) {
            entry = {
                layers: [],
                layout,
                backend,
                destroyId: actor.connect('destroy', () => this.remove(actor, true)),
                allocId: actor.connect('notify::allocation', () => {
                    if (entry.layout && entry.backend && actor.mapped)
                        this._layout(actor, entry);
                }),
            };
            this._windows.set(actor, entry);
        } else {
            entry.layout = layout;
            entry.backend = backend;
        }
        return this._layout(actor, entry);
    }

    _layout(actor, entry) {
        const {layout, backend} = entry;
        const {engine, DynamicPipeline, compute_scale} = backend;
        const window = actor.meta_window;
        const frame = window.get_frame_rect();
        if (frame.width <= 0 || frame.height <= 0)
            return false;
        const buffer = window.get_buffer_rect();
        const scale = compute_scale(window, this._settings);
        const scaleX = frame.width / (layout.width * scale);
        const scaleY = frame.height / (layout.height * scale);
        while (entry.layers.length > layout.regions.length)
            this._dispose(entry.layers.pop());
        for (const [index, [x, y, width, height, radius, strength]] of layout.regions.entries()) {
            let layer = entry.layers[index];
            const corner = radius * Math.min(scaleX, scaleY);
            if (!layer) {
                const pipeline = new DynamicPipeline(engine._effects_manager, engine._pipelines_manager,
                    'pipeline_default', {corner_radius: corner});
                const [surface, manager] = pipeline.create_background_with_effect(actor, 'linreburn-live-backdrop');
                layer = {pipeline, surface, manager, corner};
                entry.layers.push(layer);
            } else if (layer.corner !== corner) {
                layer.pipeline.set_corner_radius(corner);
                layer.corner = corner;
            }
            layer.surface.set_position((frame.x - buffer.x) / scale + x * scaleX,
                (frame.y - buffer.y) / scale + y * scaleY);
            layer.surface.set_size(width * scaleX, height * scaleY);
            layer.pipeline.set_opacity_factor(strength / 1000);
            const blur = layer.pipeline.effects?.find(effect => effect._bms_effect_type === 'dual_kawase_blur');
            if (blur)
                blur.brightness = 1;
            layer.surface.visible = strength > 0;
            layer.pipeline.repaint_effect();
        }
        return true;
    }

    _dispose({pipeline, surface, manager}, actorDestroying = false) {
        if (!actorDestroying) {
            pipeline.destroy();
            surface.destroy();
        }
        manager.destroy();
    }

    remove(actor, actorDestroying = false) {
        const entry = this._windows.get(actor);
        if (!entry)
            return;
        this._windows.delete(actor);
        if (!actorDestroying) {
            actor.disconnect(entry.destroyId);
            if (entry.allocId)
                actor.disconnect(entry.allocId);
        }
        entry.layers.forEach(layer => this._dispose(layer, actorDestroying));
    }

    clear() {
        for (const actor of this._windows.keys())
            this.remove(actor);
    }

    destroy() {
        Main.extensionManager.disconnect(this._stateSignal);
        this.clear();
    }
}
