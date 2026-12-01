#!/usr/bin/env python3
"""The status line a plugin install points at, at a path no update moves.

The plugin lives in a directory named after its version, so `settings.json`
cannot point there. The hook copies this file to `<config>/agent-names/statusline.py`
and records beside it, in `plugin-root`, the version it ran from; this renders
with that version's `scripts/statusline.py`. Standard library only and nothing
from the plugin: it has to work when the plugin is gone.

    statusline.py            render (what Claude Code runs)
    statusline.py --wrap     put the name in front of the status line you have
    statusline.py --remove   give settings.json back its own status line, or none
"""
import json
import os
import re
import runpy
import shlex
import shutil
import subprocess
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


def renderers(command):
    """The agent-names renderers a statusLine command runs."""
    try:
        parts = shlex.split(command)
    except ValueError:
        parts = []
    # Any word: `python3 .../statusline.py` runs it as much as the path alone.
    paths = (Path(part).expanduser() for part in [*parts, command])
    return [p for p in paths if p.name == RENDERER and (
        (p.parent / "claude_session.py").exists() or "agent-names" in str(p))]


def in_plugin_cache(command):
    """Whether it runs a renderer by its versioned path, which an update moves."""
    return any({"plugins", "cache"} <= set(p.parts) for p in renderers(command))


def alone(command):
    """Whether the command is the renderer and nothing around it."""
    if set(command) & set("|;&<>`\n") or "$(" in command:
        return False
    try:
        parts = shlex.split(command)
    except ValueError:
        return False
    return len(parts) == 1 or (len(parts) == 2 and Path(parts[0]).name.startswith("python"))


def wrap(state):
    settings_path = state.parent / "settings.json"
    ours = command_for(state)
    done = []

    def change(current):
        command = command_of(current)
        stale = in_plugin_cache(command)
        if stale and not alone(command):
            done.append(False)           # moving it would drop the rest of the command
            return current
        if command == ours or (renderers(command) and not stale):
            return current               # wrapping our own would run it inside itself
        if not stale:
            config = load(state / "config.json")
            config.pop("statusline_original", None)
            config["statusline"] = command
            config["fast"] = False       # run the command as written
            write_atomic(state / "config.json", json.dumps(config, indent=2))
        done.append(True)
        base = current if isinstance(current, dict) else {"padding": 0}
        return {**base, "type": "command", "command": ours}

    set_status_line(settings_path, change)
    if done == [False]:
        print("Your status line runs agent-names from a versioned path inside a longer "
              f"command; nothing changed. Replace that path with {ours} by hand.")
    else:
        print(f"The name now leads your status line. Undo: python3 {ours} --remove" if done
              else "The status line already shows the name.")


def remove(state):
    ours = command_for(state)
    config = load(state / "config.json")
    inner = config.get("statusline_original") or config.get("statusline", "")
    done = []

    def change(current):
        if command_of(current) != ours:
            return current
        done.append(True)
        return {**current, "command": inner} if inner else None

    set_status_line(state.parent / "settings.json", change)
    if not done:
        print("The status line is not the one agent-names set; nothing changed.")
    else:
        print(f"statusLine restored to: {inner}" if inner else "statusLine removed")


def version_key(root):
    return [int(n) for n in re.findall(r"\d+", root.name)]


def disabled(state, root):
    """Whether the user settings no longer turn this plugin on."""
    try:
        enabled = load(state.parent / "settings.json").get("enabledPlugins") or {}
        return enabled.get(f"{root.parent.name}@{root.parent.parent.name}") is not True
    except (OSError, ValueError, AttributeError):
        return True


def installed(state):
    """The plugin directory to render with, or None when it is uninstalled or disabled.

    The one the last session ran from, unless an update has replaced it since:
    Claude Code marks a replaced or uninstalled version `.orphaned_at` and
    deletes it later, so then the newest unmarked version beside it.
    """
    try:
        root = Path((state / "plugin-root").read_text(encoding="utf-8").strip())
    except OSError:
        return None
    if disabled(state, root):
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


def render(state):
    root = installed(state)
    if root:
        # In this process: a second interpreter would be paid on every render.
        runpy.run_path(str(root / "scripts" / RENDERER), run_name="__main__")
        return
    # No plugin: the wrapped status line still shows, without a name.
    inner = load(state / "config.json").get("statusline")
    if inner:
        subprocess.run(inner, shell=True, timeout=30)


def main():
    state = Path(os.path.abspath(__file__)).parent
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action == "--wrap":
        wrap(state)
    elif action == "--remove":
        remove(state)
    else:
        try:
            render(state)
        except Exception:
            pass   # never break someone's statusline


if __name__ == "__main__":
    main()
