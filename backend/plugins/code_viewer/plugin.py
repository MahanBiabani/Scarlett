class CodeViewerAgent:
    """Holds the currently-displayed code snippet(s) and pushes them to the UI."""

    # Maps common shorthand / alternate spellings to the canonical language id
    # used by the syntax highlighter on the frontend.
    LANGUAGE_ALIASES = {
        "js": "javascript",
        "mjs": "javascript",
        "cjs": "javascript",
        "ts": "typescript",
        "py": "python",
        "py3": "python",
        "rb": "ruby",
        "cs": "csharp",
        "c#": "csharp",
        "c++": "cpp",
        "h": "cpp",
        "hpp": "cpp",
        "golang": "go",
        "sh": "bash",
        "shell": "bash",
        "zsh": "bash",
        "yml": "yaml",
        "md": "markdown",
        "htm": "html",
        "kt": "kotlin",
        "rs": "rust",
        "txt": "plaintext",
        "text": "plaintext",
        "plain": "plaintext",
    }

    def __init__(self):
        self.ctx = None  # Set dynamically by @tool handlers
        self.sio = None  # Set dynamically by @ui_action handlers
        self.sid = None  # Set dynamically by @ui_action handlers
        self.title = ""
        self.note = ""
        self.files = []  # list of {"filename": str, "language": str, "code": str}

    def normalize_language(self, language):
        if not language:
            return "plaintext"
        key = str(language).strip().lower().lstrip(".")
        return self.LANGUAGE_ALIASES.get(key, key)

    def get_state(self):
        return {
            "title": self.title,
            "note": self.note,
            "files": self.files,
        }

    async def emit_state(self):
        state = self.get_state()
        if self.sio and self.sid:
            await self.sio.emit("plugin_update", {"plugin": "code_viewer", "data": state}, room=self.sid)
        elif self.ctx:
            self.ctx.emit("plugin_update", {"plugin": "code_viewer", "data": state})

    def show_files(self, raw_files, title="", note=""):
        """Validates/normalizes the files the model wants to display. Returns the
        number of files actually shown (0 means nothing valid was provided)."""
        normalized = []
        for i, f in enumerate(raw_files or []):
            code = f.get("code")
            if code is None:
                continue
            filename = (f.get("filename") or "").strip() or f"snippet_{i + 1}.txt"
            language = self.normalize_language(f.get("language"))
            normalized.append({
                "filename": filename,
                "language": language,
                "code": code,
            })

        if not normalized:
            return 0

        self.files = normalized
        self.title = (title or "").strip()
        self.note = (note or "").strip()
        return len(normalized)

    async def handle_function_call(self, fc):
        if fc.name == "show_code":
            files = fc.args.get("files") or []
            title = fc.args.get("title", "")
            note = fc.args.get("note", "")
            count = self.show_files(files, title, note)

            if count == 0:
                return "No valid files were provided (each file needs at least 'code'). Nothing was shown."

            shown = ", ".join(f"{f['filename']} ({f['language']})" for f in self.files)
            return f"Shown to the user in the code viewer: {shown}."

        return None
