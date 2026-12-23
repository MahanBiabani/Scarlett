# Applications plugin

Tool: `open_application(app_name)`.

- Pass the app's name only, not a command, path, URL or arguments.
- If it returns a list of candidates, call it again with the exact name that clearly matches
  what the user meant (e.g. "vscode" -> "Visual Studio Code"). If none does, ask the user.
- "Launched X." means the app was started; it does not confirm that a window appeared.
- Only apps in the Linux application menu or the Windows Start menu can be found.
  Terminal apps are not supported.

## Windows (Windows OS, Hyprland, GNOME and KDE Plasma)

Tools: `list_windows()`, `control_window(window_id, action, workspace)`, `close_window(window_id)`.

- Always call `list_windows` first. Ids change, so never guess or reuse old ones.
- If several windows match what the user said, ask which one.
- `fullscreen` toggles. On Windows it means maximize.
- `minimize` does not work on Hyprland. `move_to_workspace` does not work on Windows.
  On GNOME and KDE the workspace is a number starting at 1.

### GNOME setup (once)

GNOME needs the bundled Shell extension. From the Scarlett folder:

```sh
mkdir -p ~/.local/share/gnome-shell/extensions
cp -r backend/plugins/apps/gnome-extension/scarlett-windows@scarlett ~/.local/share/gnome-shell/extensions/
# log out and in again, then:
gnome-extensions enable scarlett-windows@scarlett
```

While it is enabled, any program on your session bus can list and control windows.
KDE Plasma needs no setup.
