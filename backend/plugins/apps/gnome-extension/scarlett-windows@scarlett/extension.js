import Gio from 'gi://Gio';
import Meta from 'gi://Meta';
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
  </interface>
</node>`;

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
    }

    disable() {
        this._dbus.unexport();
        this._dbus = null;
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
}
