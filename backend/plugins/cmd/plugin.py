import asyncio
import locale
import os
import platform
import re
import shlex
import signal
import subprocess

IS_WINDOWS = platform.system() == "Windows"
DEFAULT_TIMEOUT = 30.0

# Full-screen programs need a real terminal; REPLs are refused only when bare.
TUI_PROGRAMS = {"vim", "vi", "nano", "emacs", "top", "htop", "less", "more", "man"}
REPL_PROGRAMS = {"python", "python3", "ipython", "node", "bash", "sh", "zsh", "fish",
                 "cmd", "powershell", "mysql", "psql", "sqlite3", "redis-cli", "mongo"}
PREFIXES = {"sudo", "doas", "env", "nohup", "time"}


def _segments(command):
    """Token lists, one per simple command in a shell line."""
    try:
        lex = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:  # unbalanced quotes: let the shell report it
        return []
    segments, current = [], []
    for token in tokens:
        if token and set(token) <= set("();&|<>"):
            segments.append(current)
            current = []
        else:
            current.append(token)
    segments.append(current)
    return [s for s in segments if s]


def _strip_prefixes(tokens):
    i = 0
    while i < len(tokens) and (
        os.path.basename(tokens[i]) in PREFIXES
        or tokens[i].startswith("-")
        or re.match(r"^\w+=", tokens[i])
    ):
        i += 1
    return tokens[i:]


class CmdAgent:
    def __init__(self, timeout=DEFAULT_TIMEOUT):
        # Kept per agent. The process-wide cwd is never changed.
        self.current_dir = os.getcwd()
        self.changed_dir = False  # True once the user/model has used `cd`
        self.timeout = timeout
        self.internal_commands = ["cd", "clear", "help", "status"]

    def is_dangerous(self, command):
        """A safety net against obvious disasters, NOT a security boundary.
        The confirmation prompt is what protects the machine."""
        if re.search(r":\s*\(\s*\)\s*\{.*:\s*\|\s*:", command):  # fork bomb
            return True
        if IS_WINDOWS and re.search(r"(?i)\b(format\s+[a-z]:|del\s+.*/s.*\s[a-z]:\\)", command):
            return True
        for segment in _segments(command):
            tokens = _strip_prefixes(segment)
            if not tokens:
                continue
            name, args = os.path.basename(tokens[0]).lower(), tokens[1:]
            if name in ("shutdown", "reboot", "poweroff", "halt") or name.startswith("mkfs"):
                return True
            if name == "init" and args[:1] in (["0"], ["6"]):
                return True
            if name == "dd" and any(a.startswith("of=/dev/") and a != "of=/dev/null" for a in args):
                return True
            if name == "rm":
                recursive = "--recursive" in args or any(
                    a.startswith("-") and not a.startswith("--") and "r" in a.lower() for a in args
                )
                targets = {a.rstrip("/*") or "/" for a in args if not a.startswith("-")}
                home = os.path.expanduser("~")
                if recursive and targets & {"/", "~", "$HOME", "${HOME}", home}:
                    return True
        return False

    def is_interactive(self, command):
        for segment in _segments(command):
            tokens = _strip_prefixes(segment)
            if not tokens:
                continue
            name, args = os.path.basename(tokens[0]).lower(), tokens[1:]
            if name in TUI_PROGRAMS and not (name == "top" and "-b" in "".join(args)):
                # `cmd | less` / `| more` just pass text through without a tty
                if name not in ("less", "more"):
                    return True
            elif name in REPL_PROGRAMS and len(_segments(command)) == 1:
                if not args or args[0] in ("-i", "--interactive"):
                    return True
        return False

    def resolve_dir(self, path, base=None):
        path = os.path.expandvars(os.path.expanduser(path))
        return os.path.normpath(os.path.join(base or self.current_dir, path))

    async def execute_command(self, command, cwd=None):
        command = command.strip()
        if not command:
            return {"output": "", "current_dir": self._get_display_dir()}
        if self.is_dangerous(command):
            return {"error": "⚠️ DANGEROUS COMMAND BLOCKED!"}

        lowered = command.lower()
        if lowered == "clear":
            return {"output": "", "clear": True}
        if lowered == "help":
            return self.get_help()
        if lowered == "status":
            return await self.get_status()

        # A plain `cd` is remembered. `cd x && ls` goes to the shell as usual.
        unquoted = re.sub(r"'[^']*'|\"[^\"]*\"", "", command)
        if re.match(r"(?i)^cd(\s|$)", command) and not re.search(r"[;&|<>\n]", unquoted):
            return self._handle_cd(command, cwd)

        if self.is_interactive(command):
            return {"error": "❌ Interactive command blocked. Pass a script or use -c / -e instead."}

        return await self._execute_command(command, cwd or self.current_dir)

    async def _execute_command(self, command, cwd):
        if not os.path.isdir(cwd):
            return {"error": f"Directory not found: {cwd}"}

        options = dict(
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,  # keeps the real order of messages
            env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
        if IS_WINDOWS:
            options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            options["start_new_session"] = True  # own group, so children can be killed
            options["executable"] = "/bin/bash"
            options["env"]["TERM"] = "dumb"

        try:
            process = await asyncio.create_subprocess_shell(command, **options)
        except Exception as e:
            return {"error": f"Error: {e}"}

        chunks = []

        async def _read():
            while chunk := await process.stdout.read(4096):
                chunks.append(chunk)
            await process.wait()

        timed_out = False
        reader = asyncio.ensure_future(_read())
        try:
            done, _ = await asyncio.wait({reader}, timeout=self.timeout)
            if not done:
                timed_out = True
                await self._kill_tree(process)
                await asyncio.wait({reader}, timeout=3)
        finally:
            if not reader.done():  # cancelled, or a detached child holds the pipe
                reader.cancel()
                await self._kill_tree(process)

        encoding = locale.getpreferredencoding(False) if IS_WINDOWS else "utf-8"
        output = b"".join(chunks).decode(encoding, errors="replace").rstrip()
        if timed_out:
            note = f"Command timed out ({self.timeout:g}s) and was stopped."
            return {"error": f"{note}\n{output}".rstrip()}
        return {
            "output": output or "(no output)",
            "current_dir": self._get_display_dir(),
            "exit_code": process.returncode,
        }

    async def _kill_tree(self, process):
        try:
            if IS_WINDOWS:
                killer = await asyncio.create_subprocess_exec(
                    "taskkill", "/T", "/F", "/PID", str(process.pid),
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                await killer.wait()
            else:
                os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def _handle_cd(self, command, cwd=None):
        parts = command.split(maxsplit=1)
        path = parts[1].strip() if len(parts) > 1 else "~"
        if IS_WINDOWS and path.lower().startswith("/d "):
            path = path[3:].strip()
        if len(path) >= 2 and path[0] == path[-1] and path[0] in "\"'":
            path = path[1:-1]
        if IS_WINDOWS and re.fullmatch(r"[A-Za-z]:", path):
            path += "\\"
        path = self.resolve_dir(path, cwd)
        if not os.path.isdir(path):
            return {"error": f"Directory not found: {path}"}
        if not os.access(path, os.X_OK):
            return {"error": f"Permission denied: {path}"}
        self.current_dir = path
        self.changed_dir = True
        return {"output": "", "current_dir": self._get_display_dir(), "exit_code": 0}

    def _get_display_dir(self):
        home = os.path.expanduser("~")
        if not IS_WINDOWS and (self.current_dir == home or self.current_dir.startswith(home + os.sep)):
            return "~" + self.current_dir[len(home):]
        return self.current_dir

    def get_help(self):
        return {'output': """
╔══════════════════════ SCARLETT TERMINAL ═══════════════════════╗
║                                                                ║
║  ✅ All system commands work: ls, dir, cat, echo, git, pip...  ║
║  ❌ Interactive shells blocked: python, node, ipython, vim...  ║
║                                                                ║
║  For Python/Node, pass a script or use -c:                    ║
║    python script.py                                            ║
║    python -c "print('hello')"                                  ║
║    node script.js                                              ║
║    node -e "console.log('hi')"                                 ║
║                                                                ║
║  Special commands:                                             ║
║    cd <dir>     Change directory                               ║
║    clear        Clear screen                                   ║
║    help         This help                                      ║
║    status       System info                                    ║
║                                                                ║
╚══════════════════════════════════════════════════════════════════╝
        """}
    
    async def get_status(self):
        try:
            import psutil
            cpu = psutil.cpu_percent(interval=0.3)
            mem = psutil.virtual_memory()
            disk = psutil.disk_usage(self.current_dir)
            
            return {'output': f"""
System: {platform.system()} {platform.release()}
CPU: {cpu}% | Cores: {psutil.cpu_count()}
Memory: {mem.percent}% ({mem.used//(1024**3)}/{mem.total//(1024**3)} GB)
Disk: {disk.percent}% ({disk.free//(1024**3)} GB free)
Python: {platform.python_version()}
Dir: {self.current_dir}
            """.strip()}
        except ImportError:
            return {'output': f"System: {platform.system()} {platform.release()}\\nPython: {platform.python_version()}\\nDir: {self.current_dir}\\n\\n💡 pip install psutil for more info"}
    
    def get_autocomplete(self, partial):
        if not partial:
            return []
        
        suggestions = set()
        
        for cmd in self.internal_commands:
            if cmd.startswith(partial):
                suggestions.add(cmd)
        
        for path in os.environ.get('PATH', '').split(os.pathsep):
            try:
                for file in os.listdir(path):
                    if file.startswith(partial):
                        full = os.path.join(path, file)
                        if os.access(full, os.X_OK) and not os.path.isdir(full):
                            suggestions.add(file)
            except (FileNotFoundError, PermissionError):
                continue
        
        return sorted(suggestions)[:15]