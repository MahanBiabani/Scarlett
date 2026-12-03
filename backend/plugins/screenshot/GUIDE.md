# Screenshot & OCR plugin

Tools: `take_screenshot`, `read_screen_text`.

## How it works

- `take_screenshot` grabs **all monitors**, saves a PNG in the active project's `screenshots/`
  folder, and pushes a downscaled JPEG into the live session as a video frame. The image arrives
  as visual context - you can then talk about what is visible without another tool call.
- `read_screen_text` performs the same capture and runs **Tesseract OCR** (system binary, not a
  Python package) over it. Use it when exact characters matter: error dialogs, compiler output,
  code, addresses, serial numbers.
- OCR is lossy: don't quote a critical value from it without saying it came from OCR. If the text
  looks garbled, prefer `take_screenshot` and describe the image.
- Tesseract language packs are limited. Default `eng`; only pass another language if the user
  works in one and the pack is installed. Wrong languages produce noise.

## Gotchas

- On Wayland, native compositor tools are tried first (`grim` on Hyprland/wlroots, then
  `gnome-screenshot`, `spectacle`, `scrot`, ImageMagick `import`); `mss` is last because it reads the
  XWayland root, which compositors often leave black. On X11 `mss` comes first.
- Every frame is checked for being blank/black before use. A capture that "succeeds" but returns a
  black rectangle is rejected and the next backend is tried, so the model never receives a black image.
- The backend console logs `[screenshot] Captured <w>x<h> via <backend>` for every capture. If a
  specific backend is needed, set `SCREENSHOT_BACKEND` (`grim`, `mss`, `spectacle`, ... or `auto`).
- If every backend fails, the error lists exactly why - pass it on instead of claiming there's no screen.
- The image is attached to the session, not embedded in the tool result. After calling
  `take_screenshot`, just describe/answer - don't call it twice for the same moment.
- Screenshots accumulate in the project folder; they are intentional artifacts, not temp files.
- Never and NEVER talk about the content on the Screen by your context window and your Memory. Always check the new Screenshot
