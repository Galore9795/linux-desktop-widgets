import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import {MenuBackdrop} from './service.js';
export default class extends Extension {
    enable() { this._service = new MenuBackdrop(); }
    disable() { this._service?.destroy(); this._service = null; }
}
