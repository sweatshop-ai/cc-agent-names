"""Wire the status line from a plugin install, which cannot declare one.

Claude Code takes only `agent` and `subagentStatusLine` from a plugin's
settings, so the SessionStart hook does it: once, and never over a status line
the user already has.
"""
import fcntl
import json
import os
from pathlib import Path

import statusline_launcher as launcher

# Written once the question is settled; while it exists nothing is wired again,
# so a status line the user removed stays removed. install.sh writes it too.
MARKER = "statusline-wired"


def plugin_root():
    """The installed plugin this hook runs from, or None.

    None for a checkout (install.sh wires that one) and for `--plugin-dir`: only
    a directory in the plugin cache, `cache/<marketplace>/<plugin>/<version>`.
    """
    root = Path(__file__).resolve().parent.parent
    declared = os.environ.get("CLAUDE_PLUGIN_ROOT")
    if not declared or Path(declared).resolve() != root:
        return None
    return root if root.parents[2].name == "cache" else None


def put(path, text, mode=None):
    if launcher.read_bytes(path) != text.encode("utf-8"):
        launcher.write_atomic(path, text, mode)
    elif mode is not None and path.stat().st_mode & 0o7777 != mode:
        path.chmod(mode)


def on_session_start(cfg):
    """Wire the status line if that was never settled. Returns what the session
    should tell the user, or ""."""
    root = plugin_root()
    # statusLine is user-wide: a project or local install does not write it.
    if not root or launcher.disabled(Path(os.path.abspath(cfg)) / "agent-names", root):
        return ""
    # Absolute: Claude Code runs the command from whatever directory it is in.
    state = Path(os.path.abspath(cfg)) / "agent-names"
    state.mkdir(parents=True, exist_ok=True)
    # Refreshed at every start, so the launcher follows the plugin's updates.
    put(state / launcher.RENDERER,
        (root / "scripts" / "statusline_launcher.py").read_text(encoding="utf-8"), 0o755)
    put(state / "plugin-root", f"{root}\n")
    marker = state / MARKER
    # Sessions start side by side; the lock goes with the process, killed or not.
    with open(state / f"{MARKER}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if marker.exists():
            return ""
        note = wire(state)
        marker.touch()      # only once settled: a failed or killed start retries
        return note


def checkout_hooked(settings):
    """Whether install.sh registered this project's naming hook."""
    for group in (settings.get("hooks") or {}).get("SessionStart", []):
        for hook in group.get("hooks", []):
            for word in str(hook.get("command", "")).split():
                path = Path(word.strip("'\""))
                if path.name == "session_start_name.py" and (
                        "agent-names" in str(path)
                        or (path.parent.parent / "scripts" / "claude_session.py").exists()):
                    return True
    return False


def wire(state):
    settings_path = state.parent / "settings.json"
    settings = launcher.load(settings_path)
    current = settings.get("statusLine")
    ours = launcher.command_for(state)
    if current is None:
        # install.sh run before the marker existed, WRAP_STATUSLINE=0: its choice stands.
        if checkout_hooked(settings):
            return ""
        # An inner command remembered from an earlier install is not brought back.
        config = launcher.load(state / "config.json")
        if config.pop("statusline", None) is not None:
            config.pop("statusline_original", None)
            config.pop("fast", None)
            launcher.write_atomic(state / "config.json", json.dumps(config, indent=2))
        new = {"type": "command", "command": ours, "padding": 0}
        current = launcher.set_status_line(
            settings_path, lambda line: new if line is None else line)
    command = launcher.command_of(current)
    if command == ours:
        return ""
    if launcher.in_plugin_cache(command):
        return ("Tell the user once: their status line runs agent-names from a versioned "
                "path that the next plugin update breaks. To move it to a stable one: "
                f"python3 {ours} --wrap")
    if launcher.renderers(command):
        return ""
    return ("Tell the user once: agent-names left their status line as it is, so it does "
            f"not show the session name. To put the name in front of it: python3 {ours} "
            "--wrap (--remove undoes it).")
