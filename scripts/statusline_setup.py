"""Offer the status line to a plugin install, which cannot declare one.

Claude Code takes only `agent` and `subagentStatusLine` from a plugin's
settings. The SessionStart hook keeps a launcher at a path no update moves and
says, once, which command adds it; it never writes settings.json itself.
"""
import os
from pathlib import Path

import statusline_launcher as launcher

# Written once the user was told, or install.sh settled the question.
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
    """Keep the launcher current. Returns what the session should tell the
    user, or ""."""
    root = plugin_root()
    # statusLine is user-wide: a project or local install does not offer it.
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
    if marker.exists():
        return ""
    current = launcher.load(state.parent / "settings.json").get("statusLine")
    try:
        marker.touch(exist_ok=False)     # claims it: sessions start side by side
    except FileExistsError:
        return ""
    ours = launcher.command_for(state)
    if current is None:
        return ("Tell the user once: their status line does not show the session name yet. "
                f"To add it: python3 {ours} --add (--remove undoes it).")
    command = launcher.command_of(current)
    if launcher.in_plugin_cache(command):
        return ("Tell the user once: their status line runs agent-names from a versioned "
                "path that the next plugin update breaks. To fix it: remove the statusLine "
                f"key from settings.json, then run python3 {ours} --add")
    if launcher.renderers(command):
        return ""
    return ("Tell the user once: agent-names left their status line as it is, so it does "
            "may not show the session name. If it does not, the agent-names README says how "
            "to use it with their own status line.")
