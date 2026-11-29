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
"""
import os
import random
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import areas  # noqa: E402
import registry  # noqa: E402
import blocklist  # noqa: E402
import memory  # noqa: E402
import naming  # noqa: E402
from naming import base_name  # noqa: E402

cfg = Path(os.environ.get("CLAUDE_CONFIG_DIR", str(Path.home() / ".claude")))
state = cfg / "agent-names"
# CAN_SEED makes every random choice a function of the seed and the state, so a
# caller that asks twice about the same state (adopt_all's preview, then its run)
# gets the same answer. Unset, each pick is a fresh roll, as it always was.
rng = random.Random(os.environ["CAN_SEED"]) if os.environ.get("CAN_SEED") else random


def live_names(mine=""):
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


def suffixed(pool, taken, blocked=frozenset()):
    """More sessions than names: suffix rather than collide."""
    base = rng.choice(pool)
    n = 2
    while f"{base}-{n}" in taken or f"{base}-{n}".casefold() in blocked:
        n += 1
    return f"{base}-{n}"


def area_pick(area, taken, pool, in_areas, spoken_for, blocked=frozenset()):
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
        return (suffixed(own, taken | in_areas, blocked) if own else None), False
    return rng.choice([n for n in newcomers if n not in spoken_for] or newcomers), True


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--release":
        memory.release(sys.argv[2], cfg)
        return

    with memory.locked(cfg) as m:
        now = time.time()
        # Reservations whose session has had ample time to register are dropped,
        # and so are sessions not seen in a month.
        m.expire(now)
        held = m.held

        cwd = os.environ.get("CAN_CWD") or os.getcwd()
        areas_file = areas.path_of(state)
        # Read under the lock, so the pool, the areas and the blocklist are one
        # snapshot. A blocked name stays on an area's roster file but is never
        # handed out from it; it still counts in in_areas, so no other area
        # takes it.
        policy = naming.Policy.load(cfg)
        area_name, area = policy.area_for(cwd)
        in_areas = policy.in_areas
        blocked = policy.blocked
        pool = policy.pool
        fixed = (os.environ.get("CAN_NAME") or "").strip()
        if fixed and not policy.allowed(fixed):
            return                           # a resident's blocked or invalid name is refused

        projects = m.projects
        key = project_key(cwd)

        # What each session has been called. Pruned by age: a session id that
        # has not been seen in a month is not coming back.
        sid = os.environ.get("CAN_SESSION") or ""
        sessions = m.sessions

        # The same process under an earlier id is this session: /clear gives a
        # new id, not a new conversation. The callers say which process it is.
        pid, start = os.environ.get("CAN_PID") or "", os.environ.get("CAN_PROCSTART") or ""
        mine_sids = {sid, (sessions.get(sid) or {}).get("from") if isinstance(
            sessions.get(sid), dict) else None}
        if sid and pid.isdigit() and start:
            # What an earlier id of this process reserved is this session's too.
            mine_sids |= {s for s, e in sessions.items() if isinstance(e, dict)
                          and e.get("pid") == int(pid) and e.get("procStart") == start}
            if m.claim(sid, int(pid), start):
                m.save_sessions()

        # A session's own reservation must not count against it. The statusline
        # can adopt the same session twice inside the window, and the second pass
        # would otherwise find the name it just chose already spoken for.
        taken = live_names(sid) | {n for n, e in held.items()
                                   if not sid or memory.reservation(e)[1] not in mine_sids}
        free = [n for n in pool if n not in taken]

        remembered = (projects.get(key) or {}).get("name")
        # Editing a name out of names.txt is how you retire it, and blocklist.txt
        # is how you keep one out of a roster you do not own. A preference
        # recorded before that must not resurrect it.
        if remembered and (remembered not in pool or blocklist.is_blocked(remembered, blocked)
                           or not naming.valid(remembered)):
            remembered = None
        # Every name another project has claimed, so a new project starts with
        # an identity of its own rather than borrowing one already in use.
        spoken_for = {(v or {}).get("name") for k, v in projects.items() if k != key}

        # What this session was called the last time it was named. It outranks
        # the project's usual name, which a sibling session may well be holding:
        # keeping one session on one name matters more than which name a project
        # tends to use, and peers have already been told this one.
        entry = (sessions.get(sid) or {}) if sid else {}
        mine = entry.get("name")
        # A name assigned from outside (`agent-name set`) was never the roster's
        # to retire; anything else leaves with its roster entry. Blocking a name
        # outranks both: it is the one thing an assignment cannot keep.
        # A running session is the exception: it is handed back its own name,
        # blocked or not, never a new one.
        running = bool(os.environ.get("CAN_RUNNING"))
        if mine and not naming.valid(mine):
            mine = None                  # stored before names were validated, or by hand
        elif mine and blocklist.is_blocked(mine, blocked):
            if not running:
                mine = None
        elif mine and (not entry.get("assigned") and base_name(mine) not in pool
                       and base_name(mine) not in in_areas):
            mine = None
        if not pool and not fixed and not (area and area["roster"]) and not mine:
            return                                 # nothing to hand out

        # A resident or an area session is never named per project, so it
        # leaves projects.json as it found it.
        per_project = not fixed and area is None
        if fixed:
            # A resident's name, set in its environment: the same on every run,
            # held or not, and no roster or project is consulted.
            chosen = fixed
            if fixed in live_names(sid):
                # The resident keeps its name; the clash is said, not silent.
                print(f"pick_name: {fixed} is held by a live session; "
                      "two sessions now answer to it", file=sys.stderr)
        elif mine and mine not in taken:
            chosen = mine                          # this session's own name, free
        elif area is not None:
            chosen, joins = area_pick(area, taken, pool, in_areas, spoken_for, blocked)
            if chosen is None:
                return                             # nothing to hand out
            if joins:
                areas.grow(areas_file, area_name, chosen)
        elif remembered and remembered not in taken:
            chosen = remembered                    # this project's usual name, free
        elif free:
            # A name nobody is known by, else one another project is known by;
            # an area's name only when nothing else is free.
            outside = [n for n in free if n not in in_areas]
            fresh = [n for n in outside if n not in spoken_for]
            chosen = rng.choice(fresh or outside or free)
            if not remembered:
                # First session in this project: this becomes its name.
                projects[key] = {"name": chosen, "last_used": int(now)}
                m.save_projects()
        elif pool:
            chosen = suffixed(pool, taken, blocked)
        else:
            return                                 # nothing to hand out

        if not naming.valid(chosen):
            return                                 # an overflow suffix cannot make one, but a gate is a gate

        if per_project and remembered == chosen:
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
            if chosen == mine and entry.get("assigned"):
                sessions[sid]["assigned"] = True
            m.save_sessions()

        held[chosen] = {"at": now, "sid": sid}
        m.save_held()

    print(chosen)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # never block a session from starting
