import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import Meta from 'gi://Meta';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const INTERFACE = `
<node>
  <interface name="org.scarlett.WindowControl">
    <method name="List">
      <arg type="s" direction="out" name="windows"/>
    </method>
    <method name="Action">
      <arg type="s" direction="in" name="id"/>
      <arg type="s" direction="in" name="action"/>
      <arg type="s" direction="in" name="workspace"/>
      <arg type="s" direction="out" name="error"/>
    </method>
    <method name="Input">
      <arg type="s" direction="in" name="op"/>
      <arg type="d" direction="in" name="x"/>
      <arg type="d" direction="in" name="y"/>
      <arg type="s" direction="in" name="extra"/>
      <arg type="s" direction="out" name="error"/>
    </method>
  </interface>
</node>`;

// evdev button codes, as clutter's virtual input devices expect them.
const BUTTON = {left: 0x110, right: 0x111, middle: 0x112};
// X keysyms; printable latin-1 characters use their code point directly.
const KEYSYM = {backspace: 0xff08, tab: 0xff09, enter: 0xff0d, shift: 0xffe1, ctrl: 0xffe3};

function windows() {
    const types = [Meta.WindowType.NORMAL, Meta.WindowType.DIALOG, Meta.WindowType.MODAL_DIALOG];
    return global.get_window_actors()
        .map(actor => actor.meta_window)
        .filter(w => types.includes(w.get_window_type()) && !w.is_skip_taskbar());
}

export default class ScarlettWindowControl extends Extension {
    enable() {
        this._dbus = Gio.DBusExportedObject.wrapJSObject(INTERFACE, this);
        this._dbus.export(Gio.DBus.session, '/org/scarlett/WindowControl');

        // Virtual input devices only work inside the compositor process, which
        // is exactly why the input tools live here and not in the backend.
        // Failure must not take down window control, so devices stay null and
        // Input() reports it per call.
        try {
            this._seat = global.backend.get_default_seat();
            this._pointer = this._seat.create_virtual_device(Clutter.InputDeviceType.POINTER_DEVICE);
            this._keyboard = this._seat.create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
            this._time = global.get_current_time() * 1000;
        } catch (e) {
            this._seat = this._pointer = this._keyboard = null;
        }
    }

    disable() {
        this._dbus.unexport();
        this._dbus = null;
        this._seat = this._pointer = this._keyboard = null;
    }

    List() {
        return JSON.stringify(windows().map(w => ({
            id: String(w.get_id()),
            app: w.get_wm_class() ?? '',
            title: w.get_title() ?? '',
            workspace: w.is_on_all_workspaces() ? 'all' : String(w.get_workspace().index() + 1),
        })));
    }

    Action(id, action, workspace) {
        const window = windows().find(w => String(w.get_id()) === id);
        if (!window)
            return 'The window is gone. Call list_windows again.';
        const time = global.get_current_time();

        if (action === 'focus') {
            window.unminimize();
            window.activate(time);
        } else if (action === 'fullscreen') {
            if (window.is_fullscreen())
                window.unmake_fullscreen();
            else
                window.make_fullscreen();
        } else if (action === 'minimize') {
            if (!window.can_minimize())
                return 'This window cannot be minimized.';
            window.minimize();
        } else if (action === 'close') {
            window.delete(time);
        } else if (action === 'move_to_workspace') {
            const n = Number(workspace);
            if (!Number.isInteger(n) || n < 1 || n > global.workspace_manager.n_workspaces)
                return `There is no workspace ${workspace}.`;
            window.change_workspace_by_index(n - 1, false);
        } else {
            return 'Unknown action.';
        }
        return '';
    }

    Input(op, x, y, extra) {
        if (!this._pointer || !this._keyboard)
            return 'No virtual input devices in this GNOME session; log out and in again.';
        try {
            const p = JSON.parse(extra || '{}');

            if (op === 'click') {
                const button = BUTTON[p.button || 'left'];
                if (!button)
                    return `Unknown button '${p.button}'.`;
                this._motion(x, y);
                const clicks = Math.max(1, Math.min(3, p.clicks || 1));
                for (let i = 0; i < clicks; i++) {
                    this._button(button, true);
                    this._button(button, false);
                    this._time += 40000;  // a believable gap between double-click pairs
                }
            } else if (op === 'scroll') {
                if (x >= 0 && y >= 0)
                    this._motion(x, y);
                this._scroll(Math.trunc(p.dx || 0), Math.trunc(p.dy || 0));
            } else if (op === 'keys') {
                const keysyms = p.keysyms || [];
                for (const keysym of keysyms)
                    this._keyval(keysym, true);
                for (const keysym of [...keysyms].reverse())
                    this._keyval(keysym, false);
            } else if (op === 'type') {
                return this._type(String(p.text ?? ''));
            } else {
                return `Unknown input op '${op}'.`;
            }
            return '';
        } catch (e) {
            return String(e.message ?? e);
        }
    }

    // ---- input helpers -----------------------------------------------------

    _tick() {
        this._time += 1000;  // 1 ms between synthetic events
        return this._time;
    }

    _motion(x, y) {
        // GNOME 45-48 and 49+ name this differently.
        if (this._pointer.notify_absolute_motion)
            this._pointer.notify_absolute_motion(this._tick(), x, y);
        else
            this._pointer.notify_motion_absolute(this._tick(), x, y);
    }

    _button(button, pressed) {
        const state = pressed ? Clutter.ButtonState.PRESSED : Clutter.ButtonState.RELEASED;
        this._pointer.notify_button(this._tick(), button, state);
    }

    // dx and dy are wheel notches; down and right are positive.
    _scroll(dx, dy) {
        if (!dx && !dy)
            return;
        if (this._pointer.notify_scroll_discrete) {
            // GNOME 49+: one call, 120 units per notch.
            this._pointer.notify_scroll_discrete(
                this._tick(), dx * 120, dy * 120, Clutter.ScrollSource.WHEEL);
        } else if (this._pointer.notify_discrete_scroll) {
            for (let i = 0; i < Math.abs(dy); i++) {
                const dir = dy > 0 ? Clutter.ScrollDirection.DOWN : Clutter.ScrollDirection.UP;
                this._pointer.notify_discrete_scroll(this._tick(), dir, Clutter.ScrollSource.WHEEL);
            }
            for (let i = 0; i < Math.abs(dx); i++) {
                const dir = dx > 0 ? Clutter.ScrollDirection.RIGHT : Clutter.ScrollDirection.LEFT;
                this._pointer.notify_discrete_scroll(this._tick(), dir, Clutter.ScrollSource.WHEEL);
            }
        } else {
            throw new Error('This GNOME version has no virtual scroll support.');
        }
    }

    _keyval(keysym, pressed) {
        const state = pressed ? Clutter.KeyState.PRESSED : Clutter.KeyState.RELEASED;
        this._keyboard.notify_keyval(this._tick(), keysym, state);
    }

    _key(keysym) {
        this._keyval(keysym, true);
        this._keyval(keysym, false);
    }

    _type(text) {
        if (!text)
            return '';
        // Plain latin-1 text goes through the virtual keyboard, which works in
        // any focused app. Everything a keyboard layout cannot produce (Persian,
        // CJK, emoji...) is typed by copying to the clipboard and pasting.
        if (/^[\t\n\r\x20-\x7e\xa0-\xff]*$/.test(text)) {
            for (const ch of text) {
                if (ch === '\n' || ch === '\r')
                    this._key(KEYSYM.enter);
                else if (ch === '\t')
                    this._key(KEYSYM.tab);
                else
                    this._key(ch.codePointAt(0));
            }
            return '';
        }
        return this._paste(text);
    }

    _paste(text) {
        const clipboard = St.Clipboard.get_default(global.display);
        clipboard.set_text(St.ClipboardType.CLIPBOARD, text);

        // Terminals paste with Ctrl+Shift+V; everything else with Ctrl+V.
        const focused = global.display.focus_window;
        const id = focused ? `${focused.get_wm_class() ?? ''} ${focused.get_title() ?? ''}` : '';
        const terminal = /terminal|konsole|kitty|alacritty|wezterm|foot|tilix|xterm|yakuake|guake/i.test(id);

        this._keyval(KEYSYM.ctrl, true);
        if (terminal)
            this._keyval(KEYSYM.shift, true);
        this._key('v'.codePointAt(0));
        if (terminal)
            this._keyval(KEYSYM.shift, false);
        this._keyval(KEYSYM.ctrl, false);
        return '';
    }
}
