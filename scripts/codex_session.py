"""Reserve Codex session names in the Claude agent-names registry (Linux only).

Codex runs this as a SessionStart and SessionEnd hook. The name comes from
pick_name.pick(), the same chooser the Claude hook runs, so work areas
and a session's remembered name apply to Codex exactly as they do to Claude.
The record is written as `sessions/codex-<pid>-<session id>.json`, where every
reader of the registry finds it like any other peer.
"""
import dataclasses
import json
import os
from pathlib import Path
import re
import sys

import memory
import naming
import pick_name
import registry

PROC = "/proc"
CFG = Path(os.environ.get("CLAUDE_CONFIG_DIR", str(Path.home() / ".claude")))


def codex_pid():
    parent = os.getppid()
    # ancestors() ends with PID 1, which counts: Codex is PID 1 in a container.
    for pid in [parent, *registry.ancestors(parent, PROC)]:
        try:
            comm = (Path(PROC) / str(pid) / "comm").read_text().strip()
        except OSError:
            break
        if comm.startswith("codex"):     # also the release binaries, codex-x86_64-...
            return pid
    raise RuntimeError("No Codex ancestor for the naming hook")


def pick(sid, cwd):
    # CAN_NAME fixes a resident's name and skips the occupied-name check; a
    # Codex session that inherited it would publish another session's name.
    settings = dataclasses.replace(naming.Settings.from_env(cfg=CFG), name="", lock_timeout=20.0)
    try:
        out = pick_name.pick(pick_name.Request(cwd=cwd, session_id=sid), settings).name
    except Exception:                    # Busy, or a state file the picker cannot read
        out = ""
    if not out:
        raise RuntimeError("No agent name could be picked (is the name pool empty?)")
    return out


def release(name):
    memory.release(name, CFG)


def update(event, sid, cwd, pid):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", sid):
        raise ValueError("Invalid Codex session ID")
    record = CFG / "sessions" / f"codex-{pid}-{sid}.json"
    if event == "SessionEnd":
        record.unlink(missing_ok=True)
        return None
    info = registry.process(pid, PROC)
    if not info or info["state"] == "Z":
        raise RuntimeError("Codex process is no longer live")

    for existing in registry.sessions_of(pid, CFG, PROC):
        if existing["path"] == str(record):
            return existing["name"]

    name = pick(sid, cwd)
    record.parent.mkdir(parents=True, exist_ok=True)
    # One temp file per hook process: two SessionStart handlers may run at once.
    tmp = record.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps({
        "pid": pid, "procStart": info["start"], "sessionId": sid,
        "cwd": cwd, "name": name, "kind": "codex", "entrypoint": "codex",
    }), encoding="utf-8")
    tmp.replace(record)
    release(name)           # the record now says the name is taken
    return name


def main(argv, stdin):
    if not Path(PROC, "self", "stat").exists():
        print("codex_session: Linux only (needs /proc)", file=sys.stderr)
        return 1
    try:
        payload = json.load(stdin)
        event = payload["hook_event_name"]
        if event not in ("SessionStart", "SessionEnd"):
            return 0
        pid = int(argv[0]) if argv else codex_pid()
        name = update(event, payload["session_id"], payload["cwd"], pid)
    except (ValueError, RuntimeError, OSError, KeyError, TypeError,
            pick_name.Busy) as err:
        print(f"codex_session: {type(err).__name__}: {err}", file=sys.stderr)
        return 1
    if name and naming.valid(name):
        print(f"Your shared agent name for this Codex session is {name}. "
              "Use it when identifying yourself to other agents.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdin))
