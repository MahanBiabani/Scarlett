# Smarthome plugin (MQTT)
- Call `list_smart_devices` first and use device ids (not names or IPs) as `target`/`robot`.
- `control_light`: `turn_on`, `turn_off`, `set` (brightness 0-100, colour).
- `control_door`: `open_door`, `close_door`; asks the user for confirmation.
- `move_robot`: forward, backward, left, right, stop. Never invent an id.
- A result of "Failed" means the device did not confirm. Say so.
