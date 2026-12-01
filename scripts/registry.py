#!/usr/bin/env python3
"""Claude Code's session registry: which sessions are alive, and their records.

Claude Code publishes one peer file per running session,
`$CLAUDE_CONFIG_DIR/sessions/<pid>.json`; the Codex hook adds
`codex-<pid>-<session id>.json` beside them. It writes the file when a session
starts and does not always remove it when the session ends, so a file that
exists says only that a session *was* there.

A session is live when all of these hold:

- its pid exists;
- the process's start time equals the record's `procStart`, so a pid the kernel has handed to another process does not
  count. A record without `procStart` is not live;
- the process is not a zombie;
- a Codex record that names a terminal client (`clientPid`, `clientStart`) has
  that client alive too, by the same pid and start-time test;
- a session started from a terminal (`entrypoint == "cli"`) still has a
  controlling terminal. Closing the window orphans the process rather than
  ending it, and an orphan answers every other test like a working session.

A stopped process (Ctrl-Z) is live: its terminal is still there.

`process(pid)` is where all of that is read. Where there is a /proc it reads
`/proc/<pid>/stat`, and the start time is field 22. Where there is none (macOS)
it asks `ps`, and the start time is the text of `LC_ALL=C TZ=UTC ps -o lstart=`.
Both are what Claude Code itself writes into `procStart` on that system. On
native Windows nothing is asked (`can_tell` is False).

Records are returned as Claude Code wrote them, plus `path`. This module only
reads; it never writes or deletes a peer file.

Used as a CLI from shell scripts:

    registry.py live            one JSON record per line
    registry.py by-sid SID      the record, or exit 1
    registry.py by-pid PID      the record, or exit 1
    registry.py own             the record of the session this runs under

As a library, besides `live`, `by_sid`, `by_pid`, `own` and `is_live`: `own_sessions(pid)`
(every record of the session a process runs under, several when it is ambiguous),
`process(pid)` and `ancestors(pid)`
describe a process without a client having to ask the system itself, and `sessions_of(pid)` lists
every live record under one pid, Claude's `<pid>.json` and Codex's
`codex-<pid>-<session id>.json` alike.

Vendored into agentview and claude-boss; the master copy is in cc-agent-names.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path


def config_dir(cfg=None):
    if cfg is not None:
        return Path(cfg)
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


PS = "/bin/ps"
WINDOWS = os.name == "nt"


def has_proc(proc="/proc"):
    """Whether processes are described under `proc`: not on macOS, and not by a
    mount point with nothing mounted on it or one that refuses a look."""
    try:
        return Path(proc, "self", "stat").exists()
    except OSError:
        return False


def can_tell(proc="/proc"):
    """Whether liveness can be asked here at all: not on native Windows, nor
    with neither /proc nor `ps`. A caller that holds a session id then has to
    take the record on that alone."""
    return has_proc(proc) or (not WINDOWS and os.path.exists(PS))


def process(pid, proc="/proc"):
    """What the system says about a pid, or None when there is no such process.

    A dict with `pid`, `state` (a letter: S, R, T, Z..., which `ps` may follow
    with flags), `ppid`, `start` (the start time, as the string a record keeps in
    `procStart`) and `tty` (0 for no controlling terminal, non-zero otherwise).
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError, OverflowError):
        return None
    # A tree the caller names is read as it is; only a missing /proc means `ps`.
    if str(proc) == "/proc" and not has_proc(proc):
        return _from_ps(pid)
    return _from_proc(pid, proc)


def _from_proc(pid, proc):
    try:
        text = (Path(proc) / str(pid) / "stat").read_text(encoding="utf-8")
        # The command sits in parentheses and may itself hold spaces and
        # parentheses, so the fields are counted from the last one.
        fields = text[text.rindex(")") + 2:].split()
        return {"pid": pid, "state": fields[0], "ppid": int(fields[1]),
                "tty": int(fields[4]), "start": fields[19]}
    except (OSError, ValueError, IndexError):
        return None


def _from_ps(pid):
    # Never signal on Windows: there `os.kill` does not probe, it can terminate.
    if WINDOWS or pid < 1:
        return None
    try:
        os.kill(pid, 0)              # a dead pid is not worth starting `ps` for
    except PermissionError:
        pass                         # alive, and someone else's
    except (OSError, OverflowError):
        return None
    try:
        # One -o per column: BSD ps reads the rest of `-o a=,b=` as a header.
        out = subprocess.run(
            [PS, "-o", "ppid=", "-o", "state=", "-o", "tty=", "-o", "lstart=", "-p", str(pid)],
            capture_output=True, text=True, timeout=2,
            env=dict(os.environ, LC_ALL="C", TZ="UTC"))
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.match(r"\s*(\d+)\s+(\S+)\s+(\S+)\s+(\S.*?)\s*$", out.stdout)
    if out.returncode != 0 or not found:
        return None
    ppid, state, tty, start = found.groups()
    # No terminal is "??" on macOS and "?" with procps.
    return {"pid": pid, "state": state, "ppid": int(ppid),
            "tty": 0 if set(tty) <= {"?", "-"} else 1, "start": start}


def ancestors(pid, proc="/proc"):
    """The pids above this one, parent first, up to and including pid 1.

    The walk stops at the first pid with no process, and at a pid it has
    already seen, so a loop in a fake or damaged tree ends too. Empty when `pid`
    itself is gone.
    """
    found = []
    seen = set()
    info = process(pid, proc)
    while info:
        seen.add(info["pid"])
        parent = info["ppid"]
        if parent < 1 or parent in seen:
            break
        info = process(parent, proc)
        if info is None:
            break
        found.append(parent)
        if parent == 1:
            break
    return found


def records(cfg=None):
    """Every peer file that parses, live or not."""
    for path in sorted((config_dir(cfg) / "sessions").glob("*.json")):
        rec = _read(path)
        if rec is not None:
            yield rec


def is_live(rec, proc="/proc"):
    info = _running(rec.get("pid"), rec.get("procStart"), proc)
    if info is None:
        return False
    if rec.get("entrypoint") == "cli" and info["tty"] == 0:
        return False
    if rec.get("clientPid") is not None and not _client_alive(rec, proc):
        return False
    return True


def comm(pid, proc="/proc"):
    """The process's command name (`/proc/<pid>/comm`), or "" when there is none."""
    try:
        return (Path(proc) / str(int(pid)) / "comm").read_text().strip()
    except (OSError, TypeError, ValueError, OverflowError):
        return ""


def cwd(pid, proc="/proc"):
    """The process's working directory, or None when it cannot be read."""
    try:
        return os.readlink(Path(proc) / str(int(pid)) / "cwd")
    except (OSError, TypeError, ValueError, OverflowError):
        return None


def pids(proc="/proc"):
    """Every pid /proc lists."""
    try:
        return [int(e.name) for e in Path(proc).iterdir() if e.name.isdigit()]
    except OSError:
        return []


def _running(pid, start, proc):
    """`process(pid)` while it is still the one that started at `start`, not a zombie."""
    info = process(pid, proc) if start else None
    if info is None or info["state"].startswith("Z") or info["start"] != str(start):
        return None
    return info


def _client_alive(rec, proc):
    """A Codex record names the terminal client that owns its session.

    Codex keeps a session in its app-server after the terminal that opened it
    has gone, so the app-server's pid outlives the session. The record's
    `clientPid` and `clientStart` are that terminal process.
    """
    return _running(rec.get("clientPid"), rec.get("clientStart"), proc) is not None


def live(cfg=None, proc="/proc"):
    return [rec for rec in records(cfg) if is_live(rec, proc)]


def _read(path):
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(rec, dict):
        return None
    rec["path"] = str(path)
    return rec


def by_pid(pid, cfg=None):
    """The Claude peer file named after this pid (not a Codex one), live or not, or None."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    return _read(config_dir(cfg) / "sessions" / f"{pid}.json")


def _holds(rec, pid):
    try:
        return int(rec.get("pid")) == pid
    except (TypeError, ValueError, OverflowError):
        return False


def _files_of(pid, cfg):
    """The records filed under this pid, Claude's and Codex's, in file-name order.

    A file that vanishes or does not parse is left out; a file named for one pid
    but written for another is too.
    """
    sessions = config_dir(cfg) / "sessions"
    paths = [sessions / f"{pid}.json"] + sorted(sessions.glob(f"codex-{pid}-*.json"))
    return [rec for rec in map(_read, paths) if rec is not None and _holds(rec, pid)]


def sessions_of(pid, cfg=None, proc="/proc"):
    """Every live record held by this pid, in file-name order.

    Claude Code's `<pid>.json` and a Codex hook's `codex-<pid>-<session id>.json`
    both count, so a caller that finds two says so instead of choosing one.
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return []
    return [rec for rec in _files_of(pid, cfg) if is_live(rec, proc)]


def _belonging(info, cfg, proc="/proc"):
    """The records that belong to the process `info` (from `process()`) describes.

    A record belongs when it is filed under the pid and its `procStart` is the
    start time in `info`, so a leftover file from an earlier owner of a reused
    pid never does, nor one whose terminal client (`clientPid`) has gone. Liveness
    beyond that (a terminal, a zombie) is not asked: the caller is running below
    this process.
    """
    return [rec for rec in _files_of(info["pid"], cfg)
            if rec.get("procStart") and str(rec["procStart"]) == info["start"]
            and (rec.get("clientPid") is None or _client_alive(rec, proc))]


def by_sid(session_id, cfg=None, proc="/proc"):
    """The record for a session id, live or not, or None.

    Files are named by pid, so this reads them all. A resumed session gets a
    new pid while the old file may linger with the same id; the live record
    wins.
    """
    found = None
    for rec in records(cfg):
        if rec.get("sessionId") != session_id:
            continue
        if is_live(rec, proc):
            return rec
        found = found or rec
    return found


def own_sessions(pid=None, cfg=None, proc="/proc", env=None):
    """Every record of the session this process runs under (usually one).

    The pid itself and then its parents are looked at, up to and including
    pid 1, and the first pid with a record that belongs to it (see `_belonging`)
    ends the walk: a hook, a tool call and a script it starts all sit somewhere
    below their session's `claude` or `codex` process. Several records there
    (two Codex threads under one app-server) are all returned.

    Each step reads a process once, so its start time and its parent come from
    the same instant, and then reads the child again: a parent that is not
    still the child's parent was replaced while we looked, and the walk ends
    rather than answer for a stranger. When the walk finds nothing, Claude
    Code's own `CLAUDE_CODE_SESSION_ID` is asked, and only a live record answers
    (any record, where liveness cannot be asked: see `can_tell`).
    """
    pid = os.getpid() if pid is None else int(pid)
    child = info = process(pid, proc)
    seen = set()
    while info and info["pid"] not in seen:
        seen.add(info["pid"])
        found = _belonging(info, cfg, proc)
        if found:
            return found
        parent = info["ppid"]
        if parent < 1:
            break
        info = process(parent, proc)
        again = process(child["pid"], proc)
        if info is None or again is None or again["ppid"] != parent or again["start"] != child["start"]:
            break                         # the tree changed under us
        child = info
    sid = (os.environ if env is None else env).get("CLAUDE_CODE_SESSION_ID")
    rec = by_sid(sid, cfg, proc) if sid else None
    if rec is None:
        return []
    return [rec] if not can_tell(proc) or is_live(rec, proc) else []


def own(pid=None, cfg=None, proc="/proc", env=None):
    """The record of the session this process runs under, or None.

    None also when the answer is ambiguous (see `own_sessions`): it never picks
    one of several.
    """
    found = own_sessions(pid, cfg, proc, env)
    return found[0] if len(found) == 1 else None


def _encode(cwd):
    # Claude Code files transcripts under the cwd with every character that is
    # not a letter or a digit turned into a dash: ~/.claude -> -home-u--claude.
    return re.sub(r"[^a-zA-Z0-9]", "-", cwd)


def transcript_of(rec, cfg=None):
    """The path of a session's transcript, or None.

    The direct path is one stat away. A session whose cwd moved after it
    started is filed under the old one, so it is looked for wider.
    """
    sid = rec.get("sessionId")
    if not sid:
        return None
    projects = config_dir(cfg) / "projects"
    direct = projects / _encode(rec.get("cwd") or "") / f"{sid}.jsonl"
    if direct.is_file():
        return direct
    for hit in projects.glob(f"*/{sid}.jsonl"):
        return hit
    return None


def main(argv):
    cmd, arg = (argv + [None, None])[:2]
    if cmd == "live":
        for rec in live():
            print(json.dumps(rec))
        return 0
    if cmd == "by-sid" and arg:
        rec = by_sid(arg)
    elif cmd == "by-pid" and arg:
        rec = by_pid(arg)
    elif cmd == "own":
        rec = own(pid=os.getppid())
    else:
        print(__doc__.split("Used as a CLI")[1].split("Vendored")[0].strip(), file=sys.stderr)
        return 2
    if rec is None:
        return 1
    print(json.dumps(rec))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
