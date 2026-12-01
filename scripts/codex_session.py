"""Reserve Codex session names in the Claude agent-names registry (Linux only).

Codex runs this as a SessionStart and SessionEnd hook. The name comes from
pick_name.pick(), the same chooser the Claude hook runs, so work areas
and a session's remembered name apply to Codex exactly as they do to Claude.
The record is written as `sessions/codex-<pid>-<session id>.json`, where every
reader of the registry finds it like any other peer.
"""
import contextlib
import dataclasses
import fcntl
import json
import os
from pathlib import Path
import re
import sys
import time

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
        comm = registry.comm(pid, PROC)
        if not comm:
            break                       # unreadable: nothing above it is trusted
        if comm.startswith("codex"):     # also the release binaries, codex-x86_64-...
            return pid
    raise RuntimeError("No Codex ancestor for the naming hook")


def client_for(cwd, app_server, taken):
    """The terminal Codex process that owns a session, as (pid, start), or None.

    Codex keeps a session in its app-server after the terminal that opened it
    exits, and SessionEnd does not fire then (it comes on archive, a normal Codex
    close or 30 idle minutes with no client). The app-server's pid therefore says
    nothing about the session, but the terminal process does. It is the first
    `codex` ancestor with a controlling terminal, when the server runs below the
    terminal; otherwise, when the server is a shared daemon, the newest `codex`
    process with a terminal in the session's cwd that no live record has taken,
    and when all are taken, the newest of them (a `/new` inside one terminal).
    """
    parent = os.getppid()
    for pid in [parent, *registry.ancestors(parent, PROC)]:
        info = registry.process(pid, PROC)
        if info and registry.comm(pid, PROC).startswith("codex") and info["tty"] != 0:
            return pid, info["start"]
    found = []
    for pid in registry.pids(PROC):
        info = registry.process(pid, PROC)
        if (pid == app_server or not info or info["state"] == "Z" or info["tty"] == 0
                or not registry.comm(pid, PROC).startswith("codex")
                or registry.cwd(pid, PROC) != cwd):
            continue
        found.append((int(info["start"]), pid, info["start"]))
    found.sort(reverse=True)
    for _start_time, pid, start in found:
        if (pid, start) not in taken:
            return pid, start
    return (found[0][1], found[0][2]) if found else None


def sweep():
    """Delete the Codex records whose session is provably gone.

    A record is gone when registry.is_live says so: its app-server is dead (the
    record of a session that ended before 0.9.1 knew better), or its terminal
    client is. Only `codex-*.json` files that parse and say `kind: codex` are
    looked at; Claude's peer files are never touched.
    """
    for path in sorted((CFG / "sessions").glob("codex-*.json")):
        try:
            text = path.read_text(encoding="utf-8")
            rec = json.loads(text)
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and rec.get("kind") == "codex" and not registry.is_live(rec, PROC):
            # A hook for a resumed session may have rewritten the file since it was read.
            try:
                if path.read_text(encoding="utf-8") == text:
                    path.unlink(missing_ok=True)
            except OSError:
                pass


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


def _taken_clients(own_path):
    taken = set()
    for rec in registry.live(CFG, PROC):
        if rec.get("kind") == "codex" and rec.get("clientPid") is not None and rec["path"] != own_path:
            taken.add((int(rec["clientPid"]), str(rec.get("clientStart"))))
    return taken


@contextlib.contextmanager
def _claiming():
    """Serialise choosing a client and writing the record, so two sessions starting
    together under one app-server cannot both claim the same terminal. Waits at most
    3 seconds (Codex gives the hook 5) and then goes on without the lock."""
    (CFG / "sessions").mkdir(parents=True, exist_ok=True)
    fd = os.open(CFG / "sessions" / ".codex-claim.lock", os.O_CREAT | os.O_RDWR, 0o600)
    locked = False
    try:
        deadline = time.monotonic() + 3
        while not locked:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
            except OSError:
                if time.monotonic() > deadline:
                    break
                time.sleep(0.02)
        yield
    finally:
        os.close(fd)          # closing releases the lock


def update(event, sid, cwd, pid, client=False):
    """`client`: False to look for the terminal client, None for none, or (pid, start)."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", sid):
        raise ValueError("Invalid Codex session ID")
    record = CFG / "sessions" / f"codex-{pid}-{sid}.json"
    sweep()
    if event == "SessionEnd":
        record.unlink(missing_ok=True)
        return None
    info = registry.process(pid, PROC)
    if not info or info["state"] == "Z":
        raise RuntimeError("Codex process is no longer live")

    with _claiming():
        existing = next((e for e in registry.sessions_of(pid, CFG, PROC)
                         if e["path"] == str(record)), None)
        # A 0.9.0 record has no client: it is bound now, keeping its name.
        if existing and existing.get("clientPid") is not None:
            return existing["name"]
        if client is False:
            client = client_for(cwd, pid, _taken_clients(str(record)))
        name = existing["name"] if existing else pick(sid, cwd)
        record.parent.mkdir(parents=True, exist_ok=True)
        # One temp file per hook process: two SessionStart handlers may run at once.
        tmp = record.with_suffix(f".{os.getpid()}.tmp")
        body = {
            "pid": pid, "procStart": info["start"], "sessionId": sid,
            "cwd": cwd, "name": name, "kind": "codex", "entrypoint": "codex",
        }
        if client:
            body["clientPid"], body["clientStart"] = client[0], str(client[1])
        tmp.write_text(json.dumps(body), encoding="utf-8")
        tmp.replace(record)
    release(name)           # the record now says the name is taken
    return name


def main(argv, stdin):
    if not registry.has_proc(PROC):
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
