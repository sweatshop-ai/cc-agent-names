#!/usr/bin/env python3
"""The status line a plugin install points at, at a path no update moves.

The plugin lives in a directory named after its version, so `settings.json`
cannot point there. The hook copies this file to `<config>/agent-names/statusline.py`
and records beside it, in `plugin-root`, the version it ran from; this renders
with that version's `scripts/statusline.py`. Standard library only and nothing
from the plugin: it has to work when the plugin is gone.

    statusline.py            render (what Claude Code runs)
    statusline.py --add      add it to settings.json, where there is no statusLine
    statusline.py --remove   take it out of settings.json again
"""
import io
import json
import os
import re
import runpy
import shlex
import shutil
import sys
import tempfile
import time
from pathlib import Path

RENDERER = "statusline.py"


def command_for(state):
    """The statusLine command that runs the launcher kept in `state`."""
    return shlex.quote(str(Path(state) / RENDERER))


def load(path):
    """A JSON object from `path`, {} when there is none; anything else raises."""
    try:
        data = json.loads(Path(path).read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a JSON object")
    return data


def write_atomic(path, text, mode=None, unless_changed_from=False):
    """Replace `path` in one step, through a symlink to the file it names.

    With `unless_changed_from` (the bytes it held, None for no file), refuse if
    it holds something else just before the rename.
    """
    path = Path(os.path.realpath(path))
    if mode is None and path.exists():
        mode = path.stat().st_mode & 0o7777
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        if mode is not None:
            os.chmod(tmp, mode)
        if unless_changed_from is not False and read_bytes(path) != unless_changed_from:
            raise RuntimeError(f"{path} changed while it was being edited")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def read_bytes(path):
    try:
        return Path(path).read_bytes()
    except FileNotFoundError:
        return None


def set_status_line(settings_path, change):
    """Apply `change(current statusLine)` to that one key of settings.json.

    `change` sees the value just read and returns the new one, None to take the
    key out; returning what it got writes nothing. The file is backed up first,
    and left alone if someone else wrote it meanwhile (Claude Code takes no lock,
    so a write landing during the rename itself cannot be seen). Returns the
    value the key now has.
    """
    before = read_bytes(settings_path)
    settings = load(settings_path)
    current = settings.get("statusLine")
    new = change(current)
    if new == current:
        return current
    if new is None:
        settings.pop("statusLine", None)
    else:
        settings["statusLine"] = new
    if before is not None:
        backup = Path(f"{settings_path}.bak-an")
        if backup.exists():
            backup = Path(f"{backup}.{time.time_ns()}")
        shutil.copy2(settings_path, backup)
    text = json.dumps(settings, indent=2, ensure_ascii=False) + "\n"
    write_atomic(settings_path, text, unless_changed_from=before)
    return new


def command_of(status_line):
    return status_line.get("command", "") if isinstance(status_line, dict) else ""


def words(command):
    """The command's words as a shell splits them: `x|cat` is x, |, cat."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError:
        return []


def renderers(command):
    """The agent-names renderers a statusLine command runs."""
    parts = words(command)
    # Any word: `python3 .../statusline.py` runs it as much as the path alone.
    paths = (Path(part).expanduser() for part in [*parts, command])
    return [p for p in paths if p.name == RENDERER and (
        (p.parent / "claude_session.py").exists() or "agent-names" in str(p))]


def in_plugin_cache(command):
    """Whether it runs a renderer by its versioned path, which an update moves."""
    return any({"plugins", "cache"} <= set(p.parts) for p in renderers(command))


def alone(command):
    """Whether the command is a renderer and nothing around it."""
    parts = words(command)
    return "\n" not in command and (len(parts) == 1 or (
        len(parts) == 2 and Path(parts[0]).name.startswith("python")))


def add(state):
    ours = command_for(state)
    new = {"type": "command", "command": ours, "padding": 0}
    settings_path = state.parent / "settings.json"
    had_none = load(settings_path).get("statusLine") is None
    current = set_status_line(settings_path, lambda line: new if line is None else line)
    if had_none and command_of(current) == ours:
        # An inner command remembered from an earlier install is not brought back.
        config = load(state / "config.json")
        if config.pop("statusline", None) is not None:
            config.pop("statusline_original", None)
            config.pop("fast", None)
            write_atomic(state / "config.json", json.dumps(config, indent=2))
    if command_of(current) == ours:
        print(f"The status line shows the session name. Undo: python3 {ours} --remove")
    else:
        print("You already have a status line; nothing changed.")


def remove(state):
    ours = command_for(state)
    done = []

    def change(current):
        if command_of(current) != ours:
            return current
        done.append(True)
        return None

    set_status_line(state.parent / "settings.json", change)
    print("statusLine removed" if done
          else "The status line is not the one agent-names set; nothing changed.")


def version_key(root):
    return [int(n) for n in re.findall(r"\d+", root.name)]


def disabled(state, root, project=None):
    """Whether the settings do not turn this plugin on: the project's local ones
    first, then the project's, then the user's, the first that names it."""
    key = f"{root.parent.name}@{root.parent.parent.name}"
    files = [state.parent / "settings.json"]
    if project:
        files[:0] = [Path(project) / ".claude" / name
                     for name in ("settings.local.json", "settings.json")]
    for path in files:
        try:
            enabled = load(path).get("enabledPlugins") or {}
            if key in enabled:
                return enabled[key] is not True
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return True


def installed(state, project=None):
    """The plugin directory to render with, or None when it is uninstalled or disabled.

    The one the last session ran from, unless an update has replaced it since:
    Claude Code marks a replaced or uninstalled version `.orphaned_at` and
    deletes it later, so then the newest unmarked version beside it.
    """
    try:
        root = Path((state / "plugin-root").read_text(encoding="utf-8").strip())
    except OSError:
        return None
    if disabled(state, root, project):
        return None

    def usable(path):
        return (path / "scripts" / RENDERER).is_file() and not (path / ".orphaned_at").exists()

    if usable(root):
        return root
    try:
        others = [p for p in root.parent.iterdir() if usable(p)]
    except OSError:
        return None
    return max(others, key=version_key, default=None)


def project_of(payload):
    try:
        data = json.loads(payload)
        return (data.get("workspace") or {}).get("project_dir") or data.get("cwd")
    except (ValueError, AttributeError):
        return None


def render(state):
    payload = sys.stdin.read()
    sys.stdin = io.StringIO(payload)     # the renderer reads it too
    root = installed(state, project_of(payload))
    if root:
        # In this process: a second interpreter would be paid on every render.
        runpy.run_path(str(root / "scripts" / RENDERER), run_name="__main__")


def main():
    state = Path(os.path.abspath(__file__)).parent
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action == "--add":
        add(state)
    elif action == "--remove":
        remove(state)
    else:
        try:
            render(state)
        except Exception:
            pass   # never break someone's statusline


if __name__ == "__main__":
    main()
