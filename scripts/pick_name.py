#!/usr/bin/env python3
"""Pick a free human name for a session that is about to start.

Prints the name on stdout, or nothing if none could be chosen.

Which names are taken is never bookkept. Claude Code already writes a peer file
per live session containing its name, so the system's own state answers it --
nothing to drift, nothing to clean up, and a crashed session releases its name
the moment its peer file disappears.

The one gap is the window between choosing a name and Claude writing its peer
file. A short-lived reservation file covers exactly that window.

What a session was called *is* remembered, per session id. A session can need
naming more than once -- Claude Code rewrites the peer record on its own
schedule, and a rewrite puts a derived name back -- and without that memory the
second pick is a fresh roll of the dice, so a session peers already know by name
starts answering to another one. Like project stickiness this is a preference,
never a reservation: a remembered name is only ever handed back if no live
session holds it.

Names are sticky per project: the session you open in a repo tomorrow gets the
name the last one had, so "Oskar wrote this" keeps meaning something across
sessions. Stickiness is a preference, never a reservation -- a name is only
ever handed out if no live session holds it, so Oskar is still exactly one
session at a time. Open a second session in the same project and it gets its
own name rather than waiting for the first to exit.

A path covered by a work area (`areas.json`, see areas.py) is named from the
area's roster instead, and never touches projects.json. `CAN_NAME` in the
environment overrides everything but the person's own /rename.

`pick(request, settings)` is the interface; `decide` is the choice itself, a
function of the policy, a snapshot of the state, the request and a random
source, with no file in sight. `python3 pick_name.py` is the adapter the shell
wrapper uses: it reads the environment into a `Request` and `Settings`.
"""
import dataclasses
import os
import random
import subprocess
import sys
import time
from typing import NamedTuple

import areas
import memory
import naming
import registry
from memory import Busy  # noqa: F401  (re-exported: what `pick` raises)
from naming import base_name


@dataclasses.dataclass(frozen=True)
class Request:
    """Who is asking for a name.

    cwd        the session's own directory: it decides which project's name it
               inherits
    session_id decides whether it already has a name of its own to go back to
    pid, procstart  which process it is, so /clear (a new id, the same process)
               keeps the name
    running    this process already holds a name: keep it, blocked or not
    fixed      the resident's name (`CAN_NAME`): the same on every run
    """
    cwd: str = ""
    session_id: str = ""
    pid: str = ""
    procstart: str = ""
    running: bool = False
    fixed: str = ""


class Pick(NamedTuple):
    name: str                 # "" when there is nothing to hand out
    warnings: tuple = ()      # said, never silent: a resident clash


@dataclasses.dataclass
class Snapshot:
    """The state `decide` reads, already narrowed to this request."""
    taken: set                # held by a live session or reserved by another
    live: set                 # held by a live session other than the asker
    entry: dict               # what this session was last called (sessions.json)
    remembered: str = None    # this project's usual name (projects.json)
    spoken_for: set = frozenset()    # every name another project has claimed


class Decision(NamedTuple):
    name: str = None
    warnings: tuple = ()
    project: str = None       # "new": the project's first name; "touch": used again
    joins: str = None         # the area whose roster the name joins for good
    assigned: bool = False    # the session's own assigned name, handed back


def live_names(cfg, mine=""):
    """Names currently held by live sessions, per Claude's own registry.

    A session's own record is skipped. Otherwise a session asking to be renamed
    -- which is what a `collision` or a re-derived label amounts to -- would find
    its own name in the taken set and be pushed off it by itself.

    Only live sessions count. A peer file that outlived its session used to
    hold its name forever.
    """
    return {rec["name"] for rec in registry.live(cfg)
            if rec.get("name") and not (mine and rec.get("sessionId") == mine)}


def project_key(cwd):
    """What counts as "the same project" for the purposes of keeping a name.

    The git top level, so every session in a repo shares one identity no matter
    which subdirectory you start from. A worktree reports its own top level, so
    parallel branches get their own names -- which is what you want, since they
    are parallel work.
    """
    try:
        out = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        out = None
    if out is not None and out.returncode == 0:
        top = out.stdout.strip()
        if top:
            return top
    return os.path.realpath(cwd)


def suffixed(pool, taken, rng, blocked=frozenset()):
    """More sessions than names: suffix rather than collide."""
    base = rng.choice(pool)
    n = 2
    while f"{base}-{n}" in taken or f"{base}-{n}".casefold() in blocked:
        n += 1
    return f"{base}-{n}"


def area_pick(area, taken, pool, in_areas, spoken_for, rng, blocked=frozenset()):
    """(name, joins): the first free name of the area's roster, or a newcomer.

    A newcomer comes when the roster is spent, and joins it for good. It is a
    name no area holds, so a person works on one area only; a name no other
    project is known by is preferred. Only an exhausted pool falls back on a
    suffix of the area's own names, which never joins a roster. An empty roster
    with every pool name on some area's has nothing to hand out: (None, False).
    """
    for name in area["roster"]:
        if name not in taken:
            return name, False
    newcomers = [n for n in pool if n not in taken and n not in in_areas]
    if not newcomers:
        # An empty roster (a malformed one reads as []) borrows no area's name.
        own = area["roster"] or [n for n in pool if n not in in_areas]
        return (suffixed(own, taken | in_areas, rng, blocked) if own else None), False
    return rng.choice([n for n in newcomers if n not in spoken_for] or newcomers), True


def clash(name, live, taken):
    """What a resident is told when its name is already in use: a tuple, empty if free.

    `live` holds the names of live sessions, `taken` those and the reservations of
    sessions that are starting (their record is not written yet).
    """
    if name in live:
        return (f"{name} is held by a live session; two sessions now answer to it",)
    if name in taken:
        return (f"{name} is reserved by a session that is starting; two sessions will answer to it",)
    return ()


def resident_clash(name, rec, cfg):
    """`clash` for a resident already running on its name, read without the lock.

    The shell wrapper names a resident at launch and drops what the picker said,
    so the hook asks again. A reservation with no session id is the wrapper's
    own for this very launch, and is not a clash.
    """
    live = live_names(cfg, rec.get("sessionId") or "")
    reserved = memory.reserved_by_others(rec.get("sessionId") or "", rec.get("pid"),
                                         rec.get("procStart"), cfg)
    pending = {n for n, holder in reserved.items() if holder}
    return clash(name, live, live | pending)


def decide(policy, snap, request, rng):
    """The name for this request, and what choosing it changes. No I/O.

    In order of priority: a resident's own name; this session's own name when
    free; its work area's roster; this project's usual name when free; a free
    name from the pool; a suffixed name when the pool is spent.
    """
    fixed = request.fixed
    if fixed and not policy.allowed(fixed):
        return Decision()                    # a resident's blocked or invalid name is refused
    pool, in_areas, blocked = policy.pool, policy.in_areas, policy.reserved
    area_name, area = policy.area_for(request.cwd)
    taken, spoken_for = snap.taken, snap.spoken_for

    remembered = snap.remembered
    # Editing a name out of names.txt is how you retire it, and blocklist.txt is
    # how you keep one out of a roster you do not own. A preference recorded
    # before that must not resurrect it.
    if remembered and (remembered not in pool or policy.is_reserved(remembered)
                       or not naming.valid(remembered)):
        remembered = None

    # What this session was called the last time it was named. It outranks the
    # project's usual name, which a sibling session may well be holding: keeping
    # one session on one name matters more than which name a project tends to
    # use, and peers have already been told this one.
    entry = snap.entry
    mine = entry.get("name")
    # A name assigned from outside (`agent-name set`) was never the roster's to
    # retire; anything else leaves with its roster entry. Blocking a name
    # outranks both: it is the one thing an assignment cannot keep. A running
    # session is the exception: it is handed back its own name, blocked or not.
    if mine and not naming.valid(mine):
        mine = None                  # stored before names were validated, or by hand
    elif mine and policy.is_reserved(mine):
        if not request.running:
            mine = None
    elif mine and (not entry.get("assigned") and not policy.on_roster(mine)):
        mine = None
    if not pool and not fixed and not (area and area["roster"]) and not mine:
        return Decision()                    # nothing to hand out

    warnings, project, joins = (), None, None
    if fixed:
        # A resident's name, set in its environment: the same on every run,
        # held or not, and no roster or project is consulted.
        chosen = fixed
        warnings = clash(fixed, snap.live, snap.taken)
    elif mine and mine not in taken:
        chosen = mine                        # this session's own name, free
    elif area is not None:
        chosen, newcomer = area_pick(area, taken, pool, in_areas, spoken_for, rng, blocked)
        if chosen is None:
            return Decision()                # nothing to hand out
        joins = area_name if newcomer else None
    elif remembered and remembered not in taken:
        chosen = remembered                  # this project's usual name, free
    elif free := [n for n in pool if n not in taken]:
        # A name nobody is known by, else one another project is known by; an
        # area's name only when nothing else is free.
        outside = [n for n in free if n not in in_areas]
        fresh = [n for n in outside if n not in spoken_for]
        chosen = rng.choice(fresh or outside or free)
        if not remembered:
            project = "new"                  # first session in this project: its name
    elif pool:
        chosen = suffixed(pool, taken, rng, blocked)
    else:
        return Decision()                    # nothing to hand out

    if not naming.valid(chosen):
        return Decision()                    # a gate, whatever got here
    # A resident or an area session is never named per project.
    if project is None and not fixed and area is None and remembered == chosen:
        project = "touch"
    return Decision(chosen, warnings, project, joins,
                    bool(chosen == mine and entry.get("assigned")))


def pick(request, settings):
    """Choose a free name for the session in `request`, remember it, return it.

    Raises `Busy` when the picker's lock is not free within
    `settings.lock_timeout`. The policy, the live names and the memory are read
    under that lock, so they are one snapshot.
    """
    rng = random.Random(settings.seed) if settings.seed else random.Random()
    cfg, sid = settings.cfg, request.session_id
    with memory.locked(cfg, settings.lock_timeout) as m:
        now = time.time()
        # Reservations whose session has had ample time to register are dropped,
        # and so are sessions not seen in a month.
        m.expire(now)
        policy = naming.Policy.load(settings)
        cwd = request.cwd or os.getcwd()
        request = dataclasses.replace(request, cwd=cwd)
        key = project_key(cwd)
        sessions, projects, held = m.sessions, m.projects, m.held

        # The same process under an earlier id is this session: /clear gives a
        # new id, not a new conversation. The callers say which process it is.
        # Its reservations, and those of earlier ids of this process, are its
        # own: the status line can adopt the same session twice inside the
        # window, and the second pass would otherwise find the name it just
        # chose already spoken for. Read before claim moves the process stamp.
        pid, start = request.pid, request.procstart
        has_process = pid.isdigit() and start
        reserved = m.held_by_others(sid, pid, start, now)     # {name: holder's id}
        if sid and has_process and m.claim(sid, int(pid), start):
            m.save_sessions()

        live = live_names(cfg, sid)
        taken = live | set(reserved)
        entry = (sessions.get(sid) or {}) if sid else {}
        snap = Snapshot(
            taken=taken, live=live, entry=entry,
            remembered=(projects.get(key) or {}).get("name"),
            # Every name another project has claimed, so a new project starts
            # with an identity of its own rather than borrowing one in use.
            spoken_for={(v or {}).get("name") for k, v in projects.items() if k != key})
        decision = decide(policy, snap, request, rng)
        chosen = decision.name
        if not chosen:
            return Pick("", decision.warnings)

        if decision.joins:
            areas.grow(settings.areas_path, decision.joins, chosen)
        if decision.project == "new":
            projects[key] = {"name": chosen, "last_used": int(now)}
            m.save_projects()
        elif decision.project == "touch":
            projects[key]["last_used"] = int(now)
            m.save_projects()

        if sid:
            sessions[sid] = {"name": chosen, "last_used": int(now)}
            for k in ("pid", "procStart"):
                if k in entry:
                    sessions[sid][k] = entry[k]            # which process it is
            if "pid" not in entry and pid.isdigit() and start:
                # A first adoption: no entry existed for claim to stamp.
                m.claim(sid, int(pid), start)
            if entry.get("told"):
                sessions[sid]["told"] = entry["told"]   # what the hook last said
            if decision.assigned:
                sessions[sid]["assigned"] = True
            m.save_sessions()

        held[chosen] = {"at": now, "sid": sid}
        m.save_held()
    return Pick(chosen, decision.warnings)


def main(argv=None, environ=None):
    """The shell wrapper's way in: the environment is the request."""
    argv = sys.argv if argv is None else argv
    environ = os.environ if environ is None else environ
    settings = naming.Settings.from_env(environ)
    if len(argv) > 2 and argv[1] == "--release":
        memory.release(argv[2], settings.cfg)
        return
    request = Request(
        cwd=environ.get("CAN_CWD") or os.getcwd(), session_id=environ.get("CAN_SESSION") or "",
        pid=environ.get("CAN_PID") or "", procstart=environ.get("CAN_PROCSTART") or "",
        running=bool(environ.get("CAN_RUNNING")), fixed=settings.name)
    try:
        result = pick(request, settings)
    except Busy:
        return
    for warning in result.warnings:
        print(f"pick_name: {warning}", file=sys.stderr)
    if result.name:
        print(result.name)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # never block a session from starting
