"""What the plugin remembers: which session was called what, per project, and
which names are reserved for the moment before Claude writes its peer file.

Three files under `$CLAUDE_CONFIG_DIR/agent-names/`, one lock. Nothing else
reads or writes them, and "which names do other sessions hold" is answered here
(`held_by_others`): the picker, the hook, the status line, `adopt_all` and the
`agent-name` command all come through here.

    sessions.json      session id -> {name, last_used, assigned?, told?, pid?, procStart?, from?}
    projects.json      project key -> {name, last_used}
    reservations.json  name -> {at, sid}

A change that must be atomic runs under the lock:

    with memory.locked(cfg) as m:
        m.sessions[sid] = {...}
        m.save_sessions()

The functions below the class are single reads and writes that take the lock
themselves when they write. `reserved_by_others` reads without it: it feeds a
warning, never a choice.
"""
import contextlib
import fcntl
import json
import os
import tempfile
import time
from pathlib import Path

import registry

# A reservation only has to cover the gap between choosing a name and Claude
# writing its peer file -- a second or two. After that the peer file itself says
# the name is taken, so the reservation is redundant. Holding one for longer just
# means a session that exits soon after starting keeps its project's name locked
# out of the next launch.
RELEASE_TIMEOUT = 5.0     # seconds a release waits for the lock; the reservation expires anyway
RESERVE_TTL = 30

# A session id never comes back once its session is gone for good, so the memory
# of what it was called is only useful while a resume is still plausible.
SESSION_TTL = 30 * 24 * 3600


class Busy(Exception):
    """The lock was not free within the time the caller was willing to wait."""


def state_dir(cfg=None):
    return registry.config_dir(cfg) / "agent-names"


def load_map(path):
    try:
        with Path(path).open(encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_map(path, data, strict=False):
    """Write atomically. A failure is swallowed unless `strict`: the picker must
    not break a session for a full disk, the `agent-name` command should say so."""
    path = Path(path)
    try:
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1, sort_keys=True)
        os.replace(tmp, path)
    except OSError:
        if strict:
            raise


def reservation(entry):
    """A held name's (timestamp, session id), old format or new.

    Reservations used to be a bare timestamp. One written by an older version is
    still honoured -- it just belongs to nobody, so it holds against everyone.
    """
    if isinstance(entry, dict):
        at, sid = entry.get("at"), entry.get("sid")
        at = at if isinstance(at, (int, float)) and not isinstance(at, bool) \
            and 0 <= at < 1e12 else 0
        return at, sid if isinstance(sid, str) else ""
    if isinstance(entry, (int, float)):
        return entry, ""
    return 0, ""


def _own_ids(sessions, session_id, pid, procstart):
    """This session's id, every id of its process, and the ids a run of /clears
    came from. An earlier id stamped with another process was resumed there,
    and from then on is that process's."""
    if not session_id:
        return set()
    pid = str(pid or "")
    proc = (int(pid), str(procstart)) if pid.isascii() and pid.isdigit() and procstart else None
    mine = {session_id}
    if proc:
        mine |= {s for s, e in sessions.items() if isinstance(e, dict)
                 and (e.get("pid"), str(e.get("procStart"))) == proc}
    # Walk back from each of them: the newest id may have no entry yet when the
    # picker asks, and the process stamp is then on the one before it.
    todo = list(mine)
    while todo:
        entry = sessions.get(todo.pop())
        earlier_id = entry.get("from") if isinstance(entry, dict) else None
        if not isinstance(earlier_id, str) or not earlier_id or earlier_id in mine:
            continue
        earlier = sessions.get(earlier_id)
        if isinstance(earlier, dict) and "pid" in earlier \
                and (earlier.get("pid"), str(earlier.get("procStart"))) != proc:
            continue
        mine.add(earlier_id)
        todo.append(earlier_id)
    return mine


def held_by_others(held, sessions, session_id, pid=None, procstart=None, now=None):
    """The names other sessions have reserved and not yet written, with who holds each.

    {name: holder's session id}. A reservation past RESERVE_TTL is gone. This
    session's own do not count, and neither do those of the same process under
    an earlier id, through any run of /clears (`_own_ids`): /clear gives a new
    id, not a new conversation. A reservation
    with no session id (the shell wrapper's, or an old one) is nobody's, so it
    holds against everyone; its holder is "".
    """
    now = time.time() if now is None else now
    mine = _own_ids(sessions, session_id, pid, procstart)
    others = {}
    for name, e in held.items():
        at, sid = reservation(e)
        if now - at < RESERVE_TTL and not (sid and sid in mine):
            others[name] = sid
    return others


class Memory:
    """The three maps, read under the lock. Save what you changed."""

    def __init__(self, cfg=None, strict=False):
        self.cfg = cfg
        self.state = state_dir(cfg)
        self.strict = strict
        self.sessions = load_map(self.state / "sessions.json")
        self.projects = load_map(self.state / "projects.json")
        self.held = load_map(self.state / "reservations.json")

    def expire(self, now):
        """Drop what is no longer worth keeping: reservations whose session has
        had ample time to register (a live peer file would say so if the name
        were still in use), and sessions not seen in a month."""
        self.held = {n: e for n, e in self.held.items() if now - reservation(e)[0] < RESERVE_TTL}
        self.sessions = {s: v for s, v in self.sessions.items()
                         if isinstance(v, dict) and now - (v.get("last_used") or 0) < SESSION_TTL}

    def save_sessions(self):
        save_map(self.state / "sessions.json", self.sessions, self.strict)

    def save_projects(self):
        save_map(self.state / "projects.json", self.projects, self.strict)

    def save_held(self):
        save_map(self.state / "reservations.json", self.held, strict=True)

    def claim(self, session_id, pid, start):
        return claim(self.sessions, session_id, pid, start, self.cfg)

    def held_by_others(self, session_id, pid=None, procstart=None, now=None):
        return held_by_others(self.held, self.sessions, session_id, pid, procstart, now)


@contextlib.contextmanager
def locked(cfg=None, timeout=None, strict=False):
    """The memory, under the lock the picker has always used.

    `timeout` is how long to wait for it, in seconds; None waits for ever, and a
    lock not free in time raises `Busy`.
    """
    state = state_dir(cfg)
    state.mkdir(parents=True, exist_ok=True)
    with open(state / "pick.lock", "a+") as lock:
        if timeout is None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        else:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise Busy(f"{state / 'pick.lock'} is held") from None
                    time.sleep(0.01)
        yield Memory(cfg, strict)


def change_sessions(cfg, change, strict=True, timeout=None):
    """Run change(sessions) under the lock and save, unless it returns False.
    `timeout` as for `locked`: None waits for ever, else a busy lock raises `Busy`."""
    with locked(cfg, timeout, strict=strict) as m:
        if change(m.sessions) is not False:
            m.save_sessions()


def assigned(session_id, cfg=None):
    """The name assigned to this session, or None."""
    entry = load_map(state_dir(cfg) / "sessions.json").get(session_id)
    if isinstance(entry, dict) and entry.get("assigned"):
        return entry.get("name") or None
    return None


def remembered(session_id, cfg=None):
    """The name the picker last gave this session, or None."""
    entry = load_map(state_dir(cfg) / "sessions.json").get(session_id)
    return entry.get("name") if isinstance(entry, dict) else None


def told(session_id, cfg=None):
    """The name the hook last told this session it has, or None."""
    entry = load_map(state_dir(cfg) / "sessions.json").get(session_id)
    return entry.get("told") if isinstance(entry, dict) else None


def mark_told(session_id, name, cfg=None):
    """Record that the session has been told its name.

    `agent-name set` replaces the entry and so drops this, which is what makes
    the hook tell the session its new name on the next prompt.
    """
    def mark(sessions):
        entry = sessions.get(session_id)
        if not isinstance(entry, dict):
            entry = sessions[session_id] = {"last_used": int(time.time())}
        if entry.get("told") == name:
            return False
        entry["told"] = name
    change_sessions(cfg, mark)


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
               for e in load_map(state_dir(cfg) / "sessions.json").values())


def remembered_by_process(rec, cfg=None):
    """The name the picker gave the process in `rec`, under whatever session id,
    or None. /clear changes the id, not the process."""
    pid, start = rec.get("pid"), str(rec.get("procStart") or "")
    if not pid or not start:
        return None
    for entry in load_map(state_dir(cfg) / "sessions.json").values():
        if isinstance(entry, dict) and entry.get("pid") == pid \
                and str(entry.get("procStart") or "") == start:
            return entry.get("name")
    return None


def carry(session_id, rec, cfg=None, timeout=None):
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
    change_sessions(cfg, lambda sessions: claim(sessions, session_id, pid, start, cfg),
                    timeout=timeout)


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


def reserved_by_others(session_id, pid=None, procstart=None, cfg=None):
    """`held_by_others` read without the lock, for a warning rather than a choice."""
    state = state_dir(cfg)
    return held_by_others(load_map(state / "reservations.json"),
                          load_map(state / "sessions.json"), session_id, pid, procstart)


def forget(session_id, cfg=None):
    def drop(sessions):
        if session_id not in sessions:
            return False
        del sessions[session_id]
    change_sessions(cfg, drop)


def release(name, cfg=None, session_id=None):
    """Drop a reservation, because the name is now in the peer file.

    A caller that writes the peer file itself -- `claude_session` for the hook,
    the status line and adopt_all, and the Codex hook -- says so the moment it
    lands, microseconds after choosing. Then no reservation outlives its
    purpose, and a session that exits seconds later never keeps its project
    locked out of its own name. The shell wrapper cannot do this: it
    chooses before Claude exists, so it has to fall back on RESERVE_TTL.

    With `session_id`, only a reservation held for that session is dropped:
    another session may have reserved the same name since.
    """
    try:
        with locked(cfg, RELEASE_TIMEOUT) as m:
            if name not in m.held:
                return
            held = m.held[name]
            if session_id and isinstance(held, dict) and held.get("sid") != session_id:
                return
            m.held.pop(name, None)
            m.save_held()
    except (OSError, Busy):
        pass
