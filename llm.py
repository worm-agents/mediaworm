"""Calls to the local Claude Code CLI (`claude -p`), which uses your Claude subscription.

`ask` runs without tools and returns JSON that matches a schema. `browse` does the same but turns on
Claude in Chrome, so Claude can drive your own Chrome (where you are logged in to TikTok).
"""

from __future__ import annotations

import json
import shutil
import subprocess

import store


class LLMError(RuntimeError):
    pass


def claude_path() -> str | None:
    return shutil.which("claude")


def _run(prompt: str, schema: dict, model: str, timeout: int, system: str | None, extra: list[str],
         tools: str = "") -> dict:
    exe = claude_path()
    if not exe:
        raise LLMError("No se encontró el CLI `claude` en el PATH. Instalá Claude Code e iniciá sesión.")
    cmd = [exe, "-p", "--model", model, "--output-format", "json", "--tools", tools,
           "--no-session-persistence", "--json-schema", json.dumps(schema), *extra]
    if system:
        cmd += ["--system-prompt", system]
    # Runs from data/ so no project instructions (CLAUDE.md) leak into the prompt.
    store.DATA.mkdir(exist_ok=True)
    try:
        done = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", cwd=store.DATA,
                              timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise LLMError("Claude no respondió a tiempo") from exc
    try:
        result = json.loads(done.stdout)
    except json.JSONDecodeError as exc:
        raise LLMError(f"Salida inesperada de Claude: {(done.stdout or done.stderr)[:400]}") from exc
    if result.get("is_error") or not isinstance(result.get("structured_output"), dict):
        raise LLMError(f"Claude devolvió un error: {str(result.get('result') or result)[:400]}")
    return result["structured_output"]


def ask(system: str, prompt: str, schema: dict, model: str = "sonnet", timeout: int = 240) -> dict:
    """Plain text task, no tools."""
    return _run(prompt, schema, model, timeout, system, [])


def browse(prompt: str, schema: dict, model: str = "sonnet", timeout: int = 900, files_dir=None) -> dict:
    """Task in your Chrome through Claude in Chrome. Only the browser tools are allowed.

    `files_dir` is the folder Claude may upload files from (file_upload only reads shared folders).
    """
    allowed = ["mcp__claude-in-chrome"]
    extra: list[str] = []
    tools = ""
    if files_dir:
        # file_upload goes through the Read permission, so Read is enabled but only for this folder.
        tools = "Read"
        allowed.append(f"Read({permission_path(files_dir)}/**)")
        extra = ["--add-dir", str(files_dir)]
    return _run(prompt, schema, model, timeout, None, ["--chrome", "--allowedTools", *allowed, *extra], tools)


def permission_path(folder) -> str:
    """Windows path (D:/a/b) to the absolute form Claude Code permission rules use (//d/a/b)."""
    text = str(folder).replace("\\", "/")
    if len(text) > 1 and text[1] == ":":
        text = f"//{text[0].lower()}{text[2:]}"
    return text
