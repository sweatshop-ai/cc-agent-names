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
import fcntl
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import areas  # noqa: E402
import blocklist  # noqa: E402
import naming  # noqa: E402
import registry  # noqa: E402


def state_dir(cfg=None):
    return registry.config_dir(cfg) / "agent-names"


def _load(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    os.replace(tmp, path)


def _locked(cfg, change):
    """Run change(sessions) under the picker's lock and save what it returns."""
    state = state_dir(cfg)
    state.mkdir(parents=True, exist_ok=True)
    with open(state / "pick.lock", "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = state / "sessions.json"
        sessions = _load(path)
        if change(sessions) is not False:
            _save(path, sessions)


def assigned(session_id, cfg=None):
    """The name assigned to this session, or None."""
    entry = _load(state_dir(cfg) / "sessions.json").get(session_id)
    if isinstance(entry, dict) and entry.get("assigned"):
        return entry.get("name") or None
    return None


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
            claim(sessions, session_id, rec["pid"], rec["procStart"], cfg)
    _locked(cfg, remember)

    if rec and registry.is_live(rec, proc):
        try:
            return _write_peer(Path(rec["path"]), name)
        except (OSError, ValueError):
            pass
    return name


def get_name(session_id, cfg=None, proc="/proc"):
    rec = registry.by_sid(session_id, cfg, proc)
    if rec and registry.is_live(rec, proc) and rec.get("name"):
        return rec["name"]
    entry = _load(state_dir(cfg) / "sessions.json").get(session_id)
    name = (entry or {}).get("name") or "" if isinstance(entry, dict) else ""
    # The picker will not restore a blocked name, so it is not the name to expect.
    if name and blocklist.is_blocked(name, blocklist.load(registry.config_dir(cfg))):
        return ""
    return name


def told(session_id, cfg=None):
    """The name the hook last told this session it has, or None."""
    entry = _load(state_dir(cfg) / "sessions.json").get(session_id)
    return entry.get("told") if isinstance(entry, dict) else None


def mark_told(session_id, name, cfg=None):
    """Record that the session has been told its name.

    `set` replaces the entry and so drops this, which is what makes the hook
    tell the session its new name on the next prompt.
    """
    def mark(sessions):
        entry = sessions.get(session_id)
        if not isinstance(entry, dict):
            entry = sessions[session_id] = {"last_used": int(time.time())}
        if entry.get("told") == name:
            return False
        entry["told"] = name
    _locked(cfg, mark)


def ran_as(rec, cfg=None):
    """True when some entry in sessions.json already belongs to the process in `rec`.

    Read before `carry` restamps: a /clear gives the same process a new id, so
    the name it holds is still its own; a resume is a new process, and the name
    its id was given by an earlier run is not.
    """
    pid, start = rec.get("pid"), str(rec.get("procStart") or "")
    if not pid or not start:
        return False
    return any(isinstance(e, dict) and e.get("pid") == pid and str(e.get("procStart") or "") == start
               for e in _load(state_dir(cfg) / "sessions.json").values())


def carry(session_id, rec, cfg=None):
    """Keep a session's name across a change of session id.

    `/clear` gives the running process a new id (measured on Claude Code
    2.1.326); the peer file is rewritten in place and an assigned name is put
    back to a derived label. What identifies the conversation across it is the
    process: its pid and start time. The start time is what makes it safe, as
    the kernel reuses pids.

    Every call stamps this process onto the session's entry. When the id has
    no entry yet, the entry of the same process under an earlier id is copied
    to it. The earlier entry stays: a resume of that id still gets its name.
    """
    pid, start = rec.get("pid"), str(rec.get("procStart") or "")
    if not session_id or not pid or not start:
        return
    _locked(cfg, lambda sessions: claim(sessions, session_id, pid, start, cfg))


def claim(sessions, session_id, pid, start, cfg=None):
    """Make `session_id` the owner of this process in `sessions`, in place.

    Returns False when nothing changed. A process belongs to its newest id
    alone: every other entry loses the stamp, so a later clear starts from this
    entry, a tie between ids cannot happen, and `forget` on this id is not
    undone by an older one. The picker calls this under its own lock.
    """
    start = str(start)
    live = registry.by_pid(pid, cfg)
    if live is not None and live.get("sessionId") != session_id:
        return False        # a late caller for an id the process has left
    entry = sessions.get(session_id)
    changed = False
    stale = isinstance(entry, dict) and "pid" in entry and (
        entry.get("pid") != pid or entry.get("procStart") != start)
    if stale:
        # A resume: the same id in a new process. The stamp names the exited one.
        entry["pid"], entry["procStart"] = pid, start
        changed = True
    elif not isinstance(entry, dict) or "pid" not in entry:
        # No entry, or one made without knowing the process: this id has not
        # claimed it yet, so the earlier id's entry is its own.
        prior = [(sid, e) for sid, e in sessions.items()
                 if sid != session_id and isinstance(e, dict) and e.get("name")
                 and e.get("pid") == pid and e.get("procStart") == start]
        if prior:
            old_id, old = prior[0]
            entry = sessions[session_id] = {k: old[k] for k in
                                            ("name", "assigned", "told") if k in old}
            entry["from"] = old_id       # its reservations are this session's too
            entry["last_used"] = int(time.time())
        elif not isinstance(entry, dict):
            return False
        entry["pid"], entry["procStart"] = pid, start
        changed = True
    for sid, e in sessions.items():
        if sid != session_id and isinstance(e, dict) and e.get("pid") == pid \
                and e.get("procStart") == start:
            del e["pid"], e["procStart"]
            changed = True
    return changed


def forget(session_id, cfg=None):
    def drop(sessions):
        if session_id not in sessions:
            return False
        del sessions[session_id]
    _locked(cfg, drop)


def propose_areas(cfg=None):
    """Print an areas.json proposal. Reads projects.json, writes nothing."""
    path = state_dir(cfg) / "projects.json"
    projects = _load(path)
    proposed, covered = areas.propose(projects)
    target = areas.path_of(state_dir(cfg))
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
        if blocklist.is_blocked(name, blocklist.load(registry.config_dir())):
            print(f"agent-name: {name} is on the blocklist "
                  f"({blocklist.path_of(registry.config_dir())})", file=sys.stderr)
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
