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

NAME = "statusline.py"


def command_for(state):
    """The statusLine command that runs the launcher kept in `state`."""
    return shlex.quote(str(Path(state) / NAME))


def load(path):
    """A JSON object from `path`, {} when there is none; anything else raises."""
    try:
        data = json.loads(Path(path).read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a JSON object")
    return data


def write_atomic(path, text, mode=None):
    """Replace `path` in one step, through a symlink to the file it names."""
    path = Path(os.path.realpath(path))
    if mode is None and path.exists():
        mode = path.stat().st_mode & 0o7777
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        if mode is not None:
            os.chmod(tmp, mode)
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

    `change` returns the new value, or None to take the key out. The file is
    backed up first, and left alone if someone else wrote it meanwhile.
    """
    before = read_bytes(settings_path)
    settings = load(settings_path)
    new = change(settings.get("statusLine"))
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
    if read_bytes(settings_path) != before:
        raise RuntimeError(f"{settings_path} changed while it was being edited")
    write_atomic(settings_path, text)


def command_of(status_line):
    return status_line.get("command", "") if isinstance(status_line, dict) else ""


def wrap(state):
    settings_path = state.parent / "settings.json"
    ours = command_for(state)
    current = load(settings_path).get("statusLine")
    if command_of(current) == ours:
        print("The status line already shows the name.")
        return
    config = load(state / "config.json")
    config.pop("statusline_original", None)
    inner = command_of(current)
    config["statusline"] = inner
    # The native renderer only reproduces ccstatusline, and falls back to the command.
    config["fast"] = "ccstatusline" in inner
    write_atomic(state / "config.json", json.dumps(config, indent=2))
    base = current if isinstance(current, dict) else {"padding": 0}
    set_status_line(settings_path, lambda _: {**base, "type": "command", "command": ours})
    print(f"The name now leads your status line. Undo: python3 {ours} --remove")


def remove(state):
    settings_path = state.parent / "settings.json"
    current = load(settings_path).get("statusLine")
    if command_of(current) != command_for(state):
        print("The status line is not the one agent-names set; nothing changed.")
        return
    config = load(state / "config.json")
    inner = config.get("statusline_original") or config.get("statusline", "")
    set_status_line(settings_path,
                    lambda line: {**line, "command": inner} if inner else None)
    print(f"statusLine restored to: {inner}" if inner else "statusLine removed")


def version_key(root):
    return [int(n) for n in re.findall(r"\d+", root.name)]


def installed(state):
    """The plugin directory to render with, or None when it was uninstalled.

    The one the last session ran from, unless an update has replaced it since:
    Claude Code marks a replaced or uninstalled version `.orphaned_at` and
    deletes it later, so then the newest unmarked version beside it.
    """
    try:
        root = Path((state / "plugin-root").read_text(encoding="utf-8").strip())
    except OSError:
        return None

    def usable(path):
        return (path / "scripts" / NAME).is_file() and not (path / ".orphaned_at").exists()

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
        runpy.run_path(str(root / "scripts" / NAME), run_name="__main__")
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
