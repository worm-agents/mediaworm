"""Calls to the local Claude Code CLI (`claude -p`), which uses your Claude subscription.

`ask` runs without tools and returns JSON that matches a schema. `browse` does the same but turns on
Claude in Chrome, so Claude can drive your own Chrome (where you are logged in to TikTok). If Chrome is closed,
`browse` opens it first and gives the extension a moment to connect.

Which Claude account pays: the profile folder chosen in Ajustes (`models.claude_profile`), passed to the CLI as
CLAUDE_CONFIG_DIR. Empty means whatever this process inherited from Windows.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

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
    env = profile_env(store.load_config()["models"]["claude_profile"])
    try:
        done = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", cwd=store.DATA,
                              env=env, timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise LLMError("Claude no respondió a tiempo") from exc
    try:
        result = json.loads(done.stdout)
    except json.JSONDecodeError as exc:
        raise LLMError(f"Salida inesperada de Claude: {(done.stdout or done.stderr)[:400]}") from exc
    if result.get("is_error") or not isinstance(result.get("structured_output"), dict):
        raise LLMError(f"Claude devolvió un error: {str(result.get('result') or result)[:400]}")
    return result["structured_output"]


DEFAULT_PROFILE = Path.home() / ".claude"


def _account_file(folder: Path) -> Path:
    # The default profile keeps its account next to the folder (~/.claude.json); the others, inside it.
    return Path.home() / ".claude.json" if folder == DEFAULT_PROFILE else folder / ".claude.json"


def profile_email(folder: Path) -> str | None:
    """The email logged in to a Claude Code profile folder, or None if it has no session."""
    try:
        data = json.loads(_account_file(folder).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    account = data.get("oauthAccount") if isinstance(data, dict) else None
    return (account or {}).get("emailAddress") or None


def profiles() -> list[dict]:
    """The Claude Code profiles of this Windows user with a session: [{"path", "email"}], ~/.claude first."""
    folders = [DEFAULT_PROFILE, *sorted(p for p in Path.home().glob(".claude-*") if p.is_dir())]
    found = []
    for folder in folders:
        email = profile_email(folder)
        if email:
            found.append({"path": str(folder), "email": email})
    return found


def inherited_profile() -> Path:
    """The profile the CLI uses when none is chosen: CLAUDE_CONFIG_DIR of this process, or ~/.claude."""
    return Path(os.environ["CLAUDE_CONFIG_DIR"]) if os.environ.get("CLAUDE_CONFIG_DIR") else DEFAULT_PROFILE


def profile_env(profile: str) -> dict:
    """The environment for the CLI with `profile` ("" = leave the inherited one) as its Claude account."""
    env = dict(os.environ)
    if profile:
        if Path(profile) == DEFAULT_PROFILE:
            env.pop("CLAUDE_CONFIG_DIR", None)  # the default profile is the absence of the variable
        else:
            env["CLAUDE_CONFIG_DIR"] = profile
    return env


def ask(system: str, prompt: str, schema: dict, model: str = "sonnet", timeout: int = 240, files_dir=None) -> dict:
    """Plain text task, no tools. With `files_dir`, Claude may read the files in that folder (and only those), for
    example the frames of a video, to look at them."""
    if not files_dir:
        return _run(prompt, schema, model, timeout, system, [])
    extra = ["--allowedTools", f"Read({permission_path(files_dir)}/**)", "--add-dir", str(files_dir)]
    return _run(prompt, schema, model, timeout, system, extra, "Read")


# The account may see other Chromes too (another computer, a cloud browser): always this computer's one, which is
# where you're signed in to TikTok and Pinterest.
LOCAL_BROWSER = """Antes de cualquier otra cosa, llamá a list_connected_browsers. Si hay más de un navegador conectado,
elegí con select_browser el de esta computadora (onThisComputer o isLocal en true, sistema Windows), aunque otro
figure como en uso. Si no hay ninguno de esta computadora, pará y contalo en el mensaje: no uses otro.

"""


def browse(prompt: str, schema: dict, model: str = "sonnet", timeout: int = 900, files_dir=None) -> dict:
    """Task in your Chrome through Claude in Chrome. Only the browser tools are allowed.

    `files_dir` is the folder Claude may upload files from (file_upload only reads shared folders).
    """
    open_chrome()
    allowed = ["mcp__claude-in-chrome"]
    extra: list[str] = []
    tools = ""
    if files_dir:
        # file_upload goes through the Read permission, so Read is enabled but only for this folder.
        tools = "Read"
        allowed.append(f"Read({permission_path(files_dir)}/**)")
        extra = ["--add-dir", str(files_dir)]
    return _run(LOCAL_BROWSER + prompt, schema, model, timeout, None, ["--chrome", "--allowedTools", *allowed, *extra],
                tools)


# How long a Chrome just opened gets before Claude starts using it (the extension has to connect).
CHROME_WARMUP = 8


def chrome_path() -> str | None:
    found = shutil.which("chrome")
    if found:
        return found
    for base in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        if os.environ.get(base):
            candidate = Path(os.environ[base]) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if candidate.exists():
                return str(candidate)
    return None


def chrome_running() -> bool:
    try:
        done = subprocess.run(["tasklist", "/FI", "IMAGENAME eq chrome.exe", "/FO", "CSV", "/NH"],
                              capture_output=True, text=True, timeout=20,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return True  # can't tell: leave it as it is
    return "chrome.exe" in done.stdout.lower()


def open_chrome() -> None:
    """Opens Chrome (your normal profile, with the Claude extension) if it isn't open. If Chrome can't be
    found, does nothing: the browser task then fails with Claude's own message."""
    if chrome_running():
        return
    exe = chrome_path()
    if not exe:
        return
    subprocess.Popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(CHROME_WARMUP)


def permission_path(folder) -> str:
    """Windows path (D:/a/b) to the absolute form Claude Code permission rules use (//d/a/b)."""
    text = str(folder).replace("\\", "/")
    if len(text) > 1 and text[1] == ":":
        text = f"//{text[0].lower()}{text[2:]}"
    return text
