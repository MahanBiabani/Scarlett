# Applications plugin

Tool: `open_application(app_name)`.

- Pass the app's name only, not a command, path, URL or arguments.
- If it returns a list of candidates, call it again with the exact name that clearly matches
  what the user meant (e.g. "vscode" -> "Visual Studio Code"). If none does, ask the user.
- "Launched X." means the app was started; it does not confirm that a window appeared.
- Only apps in the Linux application menu or the Windows Start menu can be found.
  Terminal apps are not supported.
