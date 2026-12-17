# Code Viewer plugin

Tool: `show_code`.

- Call `show_code` whenever you want to show the user a piece of code on the UI (instead of, or in addition to, pasting it in the chat), e.g. when you write, generate, fix, or explain code.
- You must determine the language yourself for every file you pass (e.g. `python`, `javascript`, `typescript`, `html`, `css`, `json`, `java`, `c`, `cpp`, `csharp`, `go`, `rust`, `php`, `ruby`, `sql`, `bash`, `yaml`, `markdown`, `jsx`, `tsx`). If you are unsure, use your best guess - never leave it empty.
- Pass raw code only - do NOT wrap it in markdown triple-backtick fences, the viewer already renders it as a highlighted code block.
- To show several related files at once (e.g. an `index.html` with its own `style.css` and `script.js`), pass multiple entries in `files`; they appear as tabs the user can click through.
- Calling `show_code` again replaces whatever is currently shown (e.g. after the user asks you to fix or change the code) - the window stays open and just updates.
- This tool only displays code, it never executes it.
