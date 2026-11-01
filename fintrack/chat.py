"""Chat with your financial context, through the Claude Code CLI you already have.

Used by `fintrack ask` (terminal) and the dashboard's chat box. The profile is rebuilt on
every message, so answers reflect the latest imports. Claude may run `fintrack` commands
(read-only) and edit only your notes file, and only after you agree in the chat.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

from . import profile
from .paths import ROOT

PROMPT_FILE = ROOT / "scripts" / "ask-system-prompt.md"
DASHBOARD_NOTE = (
    "You are running inside the person's dashboard chat box next to their net worth and "
    "spending charts. Keep answers short (a few sentences or a tight list); they can ask "
    "follow-ups. Plain text with simple lists and **bold** only: no tables or headings.\n\n"
)


class ChatError(Exception):
    pass


def claude_path() -> str:
    path = os.environ.get("CLAUDE_BIN") or shutil.which("claude") or str(Path.home() / ".local/bin/claude")
    if not Path(path).exists():
        raise ChatError("Claude Code isn't installed (or set CLAUDE_BIN). Get it at https://claude.com/claude-code")
    return path


def system_prompt(conn: sqlite3.Connection, months: int = 6, dashboard: bool = False) -> str:
    notes = profile.DEFAULT_NOTES
    text = PROMPT_FILE.read_text().replace("data/me.md", str(notes))
    from . import advisor
    return (DASHBOARD_NOTE if dashboard else "") + text + profile.build(conn, months=months) + advisor.chat_summary()


def tool_args() -> list:
    notes = profile.DEFAULT_NOTES.resolve()
    try:
        notes_rule = str(notes.relative_to(ROOT))
    except ValueError:
        notes_rule = "/" + str(notes)  # Claude Code spells absolute paths with a leading //
    return ["--allowedTools", "Bash(python3 -m fintrack:*)", "Read", f"Edit({notes_rule})",
            "--disallowedTools", "Write", "WebFetch", "WebSearch"]


def interactive_command(conn: sqlite3.Connection, question: str = "", months: int = 6) -> list:
    # The question is a positional argument and must come before the variadic --allowedTools.
    cmd = [claude_path()] + ([question] if question else [])
    return cmd + ["--append-system-prompt", system_prompt(conn, months)] + tool_args()


def ask(conn: sqlite3.Connection, message: str, session_id: str | None = None,
        timeout: int = 300) -> dict:
    """One headless turn. Returns {"reply": str, "session_id": str}."""
    cmd = [claude_path(), "-p", "--output-format", "json",
           "--append-system-prompt", system_prompt(conn, dashboard=True)] + tool_args()
    if session_id:
        cmd += ["--resume", session_id]
    try:
        proc = subprocess.run(cmd, input=message, capture_output=True, text=True, timeout=timeout,
                              cwd=str(ROOT), env={**os.environ, "NO_COLOR": "1"})
    except subprocess.TimeoutExpired:
        raise ChatError("That took too long. Try a narrower question.")
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        detail = (proc.stderr or proc.stdout or "no output").strip()[-300:]
        raise ChatError(f"Claude Code didn't answer ({detail}). If it asks you to log in, run `claude` once in Terminal.")
    if data.get("is_error") or proc.returncode != 0:
        raise ChatError(str(data.get("result") or "Claude Code reported an error.")[:400])
    return {"reply": data.get("result", ""), "session_id": data.get("session_id") or session_id}
