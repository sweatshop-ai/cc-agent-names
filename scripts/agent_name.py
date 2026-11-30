#!/usr/bin/env python3
"""Give a session a name from outside the plugin, and keep it.

    agent-name set SESSION_ID NAME   name the session, and remember the name as assigned
    agent-name get SESSION_ID        the name it has now, or the one it will get back
    agent-name forget SESSION_ID     drop what this session was called
    agent-name areas --from-projects propose an areas.json from projects.json

`set` refuses a name on `blocklist.txt` or one that is not a valid name
(`naming.valid`): exit 1, nothing remembered.

The boss names a worker this way, and agentview names a conversation it is
about to resume. The name need not be on the roster. An assigned name is
remembered in `sessions.json` with `assigned: true`, which is what keeps it:
the hook leaves a session alone while it carries its assigned name, and hands
the name back when the session resumes.

To start a new session under a name -- a restart of a worker that peers know
by name -- choose its id first: `agent-name set ID NAME`, then
`claude --session-id ID`. The hook names it that at SessionStart. Setting the
name after the session started works too, but the session has by then been
told another name; the hook tells it the new one on its next prompt.

A name you set yourself with /rename (`nameSource: "user"`) is never
overwritten; `set` prints the name in effect either way.

This is the only way in for other tools. The files under
`$CLAUDE_CONFIG_DIR/agent-names/` are this plugin's own.
"""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import areas  # noqa: E402
import blocklist  # noqa: E402
import memory  # noqa: E402
import naming  # noqa: E402
import registry  # noqa: E402


state_dir = memory.state_dir


def _write_peer(path, name):
    """Put the name in the peer file unless a person named the session."""
    fresh = json.loads(path.read_text(encoding="utf-8"))
    if fresh.get("nameSource") == "user":
        return fresh.get("name") or ""
    fresh["name"] = name
    fresh.pop("nameSource", None)
    tmp = path.with_suffix(".json.agent-names-tmp")
    tmp.write_text(json.dumps(fresh), encoding="utf-8")
    os.replace(tmp, path)
    return name


def set_name(session_id, name, cfg=None, proc="/proc"):
    """Name the session and remember it as assigned. Returns the name in effect."""
    rec = registry.by_sid(session_id, cfg, proc)
    if rec and registry.is_live(rec, proc) and rec.get("nameSource") == "user":
        return rec.get("name") or ""

    def remember(sessions):
        sessions[session_id] = {"name": name, "last_used": int(time.time()), "assigned": True}
        if rec and registry.is_live(rec, proc):
            # Keep which process it is, or a /clear before the hook next runs
            # finds nothing to carry.
            sessions[session_id]["pid"] = rec["pid"]
            sessions[session_id]["procStart"] = str(rec["procStart"])
            memory.claim(sessions, session_id, rec["pid"], rec["procStart"], cfg)
    memory.change_sessions(cfg, remember)

    if rec and registry.is_live(rec, proc):
        try:
            return _write_peer(Path(rec["path"]), name)
        except (OSError, ValueError):
            pass
    return name


def _settings(cfg=None):
    """The environment's files (`CAN_BLOCKLIST`, `CAN_AREAS`), as the picker reads them."""
    return naming.Settings.from_env(cfg=registry.config_dir(cfg))


def _is_blocked(name, cfg=None):
    settings = _settings(cfg)
    return blocklist.is_blocked(name, blocklist.load(settings.cfg, settings.blocklist_path))


def get_name(session_id, cfg=None, proc="/proc"):
    rec = registry.by_sid(session_id, cfg, proc)
    if rec and registry.is_live(rec, proc) and rec.get("name"):
        return rec["name"]
    entry = memory.load_map(state_dir(cfg) / "sessions.json").get(session_id)
    name = (entry or {}).get("name") or "" if isinstance(entry, dict) else ""
    # The picker will not restore a blocked name, so it is not the name to expect.
    settings = _settings(cfg)
    if name and not naming.valid(name):
        return ""
    if name:
        policy = naming.Policy.load(settings)
        # A resident's own remembered name is its to keep; a blocked one never is.
        if policy.is_blocked(name) or (policy.is_resident(name) and name != settings.name):
            return ""
    return name


def forget(session_id, cfg=None):
    memory.forget(session_id, cfg)


def propose_areas(cfg=None):
    """Print an areas.json proposal. Reads projects.json, writes nothing."""
    path = state_dir(cfg) / "projects.json"
    projects = memory.load_map(path)
    proposed, covered = areas.propose(projects)
    target = _settings(cfg).areas_path
    note = (f"Proposed from {len(projects)} entries in {path}: {len(proposed)} areas, "
            f"covering {covered} checkouts; every other path stays named per project. "
            f"Review it, then save it as {target}.")
    print(json.dumps({"_proposal": note, "areas": proposed}, indent=1, ensure_ascii=False))


def main(argv):
    cmd, args = (argv[0] if argv else ""), argv[1:]
    if cmd == "set" and len(args) == 2 and args[1].strip():
        name = args[1].strip()
        if not naming.valid(name):
            print(f"agent-name: {name!r} is not a valid name (a letter, then letters, "
                  f"digits, _ or -, at most {naming.MAX_NAME} characters)", file=sys.stderr)
            return 1
        if _is_blocked(name):
            print(f"agent-name: {name} is on the blocklist "
                  f"({_settings().blocklist_path})", file=sys.stderr)
            return 1
        if naming.Policy.load(_settings()).is_resident(name):
            print(f"agent-name: {name} is a resident's name ({_settings().residents_path})",
                  file=sys.stderr)
            return 1
        print(set_name(args[0], name))
        return 0
    if cmd == "get" and len(args) == 1:
        name = get_name(args[0])
        if not name:
            return 1
        print(name)
        return 0
    if cmd == "areas" and args == ["--from-projects"]:
        propose_areas()
        return 0
    if cmd == "forget" and len(args) == 1:
        forget(args[0])
        return 0
    print(__doc__.strip().split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
