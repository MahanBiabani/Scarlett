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

## Clicking, scrolling and typing (Windows OS, Hyprland, GNOME and KDE Plasma)

Tools: `click_element(description, button, double)`, `click_screen(x, y, button, double)`, `scroll_screen(direction, amount, x, y)`, `type_text(text)`, `press_keys(keys)`.

- These tools act on what `take_screenshot` shows you. Always take a screenshot immediately
  before clicking, and another one after, to verify what happened.
- Prefer `click_element`: describe the target and it is located for you.
- `x`, `y` are on a 0-1000 grid over the last screenshot, never pixels.
- `type_text` types into the window that has keyboard focus. Focus it first with
  `control_window(window_id, "focus")`. For shortcuts and single keys use
  `press_keys` (`ctrl+c`, `alt+tab`, `enter`), not `type_text`.
- `scroll_screen` scrolls whatever is under the cursor; give `x`, `y` (same 0-1000
  grid) to move the cursor onto the right element first.
- After clicking, typing or scrolling, the screen may have changed - re-read it before
  acting further.

### Setup per desktop

- Windows: nothing to install.
- GNOME: the same bundled Shell extension also provides clicking, scrolling and typing -
  no extra tools needed. Text that no keyboard layout can produce (Persian, CJK, emoji) is
  typed by copying it to the clipboard and pasting it, which overwrites the clipboard.
- Hyprland: install `wlrctl` for clicks and scrolling; typing uses `wtype` or `wlrctl`.
  Moving the cursor uses `hyprctl`, which is always present.
- KDE Plasma: install `ydotool` and start `ydotoold` (click, move, typing), or `dotool`
  (also for scrolling). KWin offers no input API to scripts, so these tools are required.
- X11 sessions fall back to pyautogui / xdotool automatically.
