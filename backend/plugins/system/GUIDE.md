# System control plugin

Tools: `get_system_status`, `set_volume`, `set_brightness`, `power_action`,
`toggle_wifi`, `toggle_bluetooth`, `media_control`.

## Safety

- `power_action` and the radio toggles are marked `requires_confirmation`, so the user gets an
  approve/deny prompt before they run. **Never** call `power_action` with `reboot` or `shutdown`
  unless the user explicitly asked for that exact action - "my PC is slow" is not permission.
- `set_volume`/`set_brightness` take 0-100 integers. Don't pass strings.
- Radio toggles are confirmation-gated too: if Wi-Fi is turned off, Scarlett loses network access.

## Backends

Resolution happens at call time; a missing backend returns a clear message rather than failing:

- Linux: `pactl`/`amixer` (volume), `brightnessctl`, `nmcli`, `bluetoothctl`, `playerctl`,
  `loginctl` (lock).
- Windows: `pycaw` for volume (optional), PowerShell/WMI for brightness, built-in shutdown/lock,
  `netsh` for Wi-Fi.
- macOS: `osascript` for volume, `pmset`, `networksetup`/`blueutil`.

## Usage notes

- Prefer `get_system_status` before suggesting a fix ("which process is eating CPU?" needs data).
- `media_control` targets whatever the OS considers the active media player - it may control the
  wrong app if several are open. If the user names an app, use that app's own controls instead.
- Volume changes are absolute, not relative: "turn it down a bit" means read the intent as a lower
  percentage (e.g. current minus 10) rather than 5%.
