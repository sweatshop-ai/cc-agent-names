"""The Claude adapter: naming a Claude Code session, and writing a person's name into it.

Two operations, for the four callers that touch a Claude peer record:

    name_session(path, rec, settings)   the hook, the status line and adopt_all
    set_name(session_id, name, cfg)     `agent-name set`

and `resident_clash(rec, settings)`, for the hook to warn a resident the shell
wrapper named before Claude started.

`name_session` decides whether the session in `rec` needs a name of ours, picks
one, writes it into the peer file and returns what the caller tells or shows. It
never raises: a failed pick, a busy lock or an unreadable file is no name.

Behind it, in this order: whether this process was already named (`ran_as`, read
before `carry` restamps the entries), `carry` across a /clear, the session's
resident and assigned names, `naming.needs_name`, the pick, a re-read of the peer
file and the same `needs_name` on it, the atomic write, `release` of the
reservation the pick made, and `carry` again for the entry the pick rewrote.

What stays with the callers: the hook reads stdin, waits for the peer file, and
words the announcement and remembers it was told (`told`); the status line
renders; adopt_all runs in its sandbox, keeps its plan id and prints. Codex
sessions have their own adapter, `codex_session.py`.

Every path comes from `settings.cfg`, never from the environment.
"""
import contextlib
import json
import os
import time
from pathlib import Path
from typing import NamedTuple

import memory
import naming
import registry

# Interactive sessions and background jobs. Both are long-lived and addressed by
# name in ListAgents; a job's label is derived from its opening prompt and never
# revised. Task subagents are skipped: their label IS the task.
NAMED_KINDS = ("interactive", "bg")


class Named(NamedTuple):
    """What naming a session came to.

    name      the name the session answers to now, ours or not; "" when it
              needed one and got none, or is not a kind we name
    warnings  what the picker said: a resident whose name another session holds
    new       written by this call: tell the session
    assigned  the name is the session's assigned one (`agent-name set`)
    quiet     kept, but never told to the session: it is blocked
    """
    name: str = ""
    warnings: tuple = ()
    new: bool = False
    assigned: bool = False
    quiet: bool = False


def name_session(path, rec, settings, as_read=False):
    """Name the Claude session whose peer record `rec` was read from `path`.

    `as_read` writes only over the very label in `rec`: adopt_all renames what its
    plan showed, and a label Claude Code rewrote since is not in the plan.
    """
    try:
        return _name(Path(path), rec, settings, as_read)
    except Exception:          # a naming step must never break a session or its status line
        return Named()


def _name(path, rec, settings, as_read):
    if rec.get("kind") not in NAMED_KINDS:
        return Named()
    cfg, sid = settings.cfg, rec.get("sessionId") or ""
    # Whether this very process was already given a name, before carry restamps
    # the entries: /clear changes the id, not the process; a resume is a new one.
    running = memory.ran_as(rec, cfg)
    _carry(sid, rec, settings)       # a new id on a process we have seen is /clear

    policy = naming.Policy.load(settings)
    fixed = settings.name            # CAN_NAME: the resident's name, like an assigned one
    assigned = memory.assigned(sid, cfg) if sid else None
    if fixed and not policy.allowed(fixed):
        return Named()               # a blocked or invalid CAN_NAME is not a name
    if assigned and not naming.valid(assigned):
        assigned = None              # stored before names were validated, or by hand
    if assigned and assigned != fixed and policy.is_reserved(assigned):
        if rec.get("name") == assigned and not fixed:
            return Named(assigned, quiet=True)   # running on it: kept, never told
        assigned = None              # blocked since: the picker names it otherwise

    if not naming.needs_name(rec, policy, assigned, fixed, running):
        # Already named: by /rename, by us earlier, or from outside.
        existing = rec.get("name") or ""
        return Named(existing, assigned=bool(existing) and existing == assigned,
                     quiet=policy.is_blocked(existing))

    chosen = _pick(rec, settings, running)
    if not chosen.name:
        return Named(warnings=chosen.warnings)

    def still_needs(fresh):
        if fresh.get("sessionId") != rec.get("sessionId"):
            return False             # another session's peer file under the same path
        if as_read and fresh.get("name") != rec.get("name"):
            return False
        return naming.needs_name(fresh, policy, assigned, fixed, running)

    seen = {}

    def ok(fresh):
        seen.update(fresh)
        return still_needs(fresh)
    outcome = _write(path, chosen.name, ok)
    if outcome == FAILED or seen.get("sessionId") != rec.get("sessionId"):
        return Named()               # no name written, or the file is another session's now
    if outcome == REFUSED:
        # A /rename or another caller won the race: that is the name in effect.
        kept = seen.get("name") or ""
        if kept == chosen.name:
            memory.release(chosen.name, cfg, sid)   # our pick is in the file already
        # Otherwise the reservation stays until it expires: another caller may
        # be writing the same pick for this session right now.
        return Named(kept, assigned=bool(kept) and kept == assigned,
                     quiet=policy.is_blocked(kept))
    # The peer file now says the name is taken: the reservation that covered the
    # gap has nothing left to cover. Dropping it keeps a short-lived session from
    # locking its project out of its own name.
    memory.release(chosen.name, cfg, sid)
    _carry(sid, rec, settings)       # the pick just rewrote the entry
    return Named(chosen.name, chosen.warnings, new=True, assigned=chosen.name == assigned,
                 quiet=policy.is_blocked(chosen.name))


def _carry(sid, rec, settings):
    with contextlib.suppress(memory.Busy):
        memory.carry(sid, rec, settings.cfg, timeout=settings.lock_timeout)


def _pick(rec, settings, running):
    import pick_name             # only a session that needs a name pays for the import
    # The session's own directory and id, not this process's: the status line and
    # adopt_all run elsewhere, and the id is what keeps the name across relabels.
    request = pick_name.Request(
        cwd=rec.get("cwd") or os.getcwd(), session_id=rec.get("sessionId") or "",
        pid=str(rec.get("pid") or ""), procstart=str(rec.get("procStart") or ""),
        running=running,         # this process already holds a name: keep it
        fixed=settings.name)
    try:
        return pick_name.pick(request, settings)
    except Exception:            # Busy, or a state file the picker cannot read
        return pick_name.Pick("")


def resident_clash(rec, settings):
    """What a resident the shell wrapper already named is told about its name:
    held by a live session, or reserved by another that is starting. Never raises."""
    import pick_name
    try:
        return pick_name.resident_clash(settings.name, rec, settings.cfg)
    except Exception:
        return ()


WRITTEN, REFUSED, FAILED = "written", "refused", "failed"


def _write(path, name, ok):
    """Put `name` in the peer file if `ok(fresh record)`, atomically: Claude Code
    may have rewritten the file since it was read, and never a half-written one.

    WRITTEN, REFUSED when `ok` said no, FAILED when the file could not be read
    or written. Claude Code writes the file without our lock, so a /rename in
    the instant between the re-read and the replace is still lost; the re-read
    makes that window as short as it can be.
    """
    try:
        with path.open(encoding="utf-8") as fh:
            fresh = json.load(fh)
    except (OSError, ValueError):
        return FAILED
    if not isinstance(fresh, dict) or not ok(fresh):
        return REFUSED
    fresh["name"] = name
    fresh.pop("nameSource", None)
    # One temporary file per writer: the hook, the status line and
    # `agent-name set` can write the same peer file at once.
    tmp = path.with_name(f"{path.name}.agent-names-{os.getpid()}-tmp")
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(fresh, fh)
        os.replace(tmp, path)
    except (OSError, ValueError):
        with contextlib.suppress(OSError):
            tmp.unlink()
        return FAILED
    return WRITTEN


def set_name(session_id, name, cfg=None, proc="/proc"):
    """Name the session and remember it as assigned, unless a person named it
    with /rename. Returns the name in effect. The caller has checked the name."""
    rec = registry.by_sid(session_id, cfg, proc)
    live = bool(rec) and registry.is_live(rec, proc)
    if live and naming.by_person(rec):
        return rec.get("name") or ""

    def remember(sessions):
        sessions[session_id] = {"name": name, "last_used": int(time.time()),
                                "assigned": True}
        if live:
            # Keep which process it is, or a /clear before the hook next runs
            # finds nothing to carry.
            sessions[session_id]["pid"] = rec["pid"]
            sessions[session_id]["procStart"] = str(rec["procStart"])
            memory.claim(sessions, session_id, rec["pid"], rec["procStart"], cfg)
    memory.change_sessions(cfg, remember)

    if live:
        written = {}

        def unless_person(fresh):
            if fresh.get("sessionId") != session_id:
                return False         # the process ended and its pid went to another session
            if naming.by_person(fresh):
                written["kept"] = fresh.get("name") or ""
                return False
            return True
        if _write(Path(rec["path"]), name, unless_person) == REFUSED and "kept" in written:
            return written["kept"]
    return name
