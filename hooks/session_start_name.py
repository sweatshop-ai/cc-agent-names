#!/usr/bin/env python3
"""Give this session a human name, without touching its title.

Runs on two events. SessionStart covers interactive sessions, which are named
once and keep it. UserPromptSubmit covers background jobs, which cannot be
named once: Claude Code relabels a `bg` session about two minutes in, with a
phrase derived from its opening prompt, and that write lands long after
SessionStart has finished. So for jobs the name is re-asserted on each prompt --
idempotent, and it heals the label the moment it appears.

Why a hook and not a shell wrapper: a wrapper only reaches sessions you launch
from a shell you control, and never reaches a background job at all. Hooks fire wherever Claude Code runs -- terminal, IDE
extensions, the desktop app, the web -- and they ship inside the plugin, so
installing it never edits your shell rc.

Why not `sessionTitle`: that is the one hook output that renames a session, and
it sets the conversation *title* too, so your tab stops saying what you are
working on. This writes the name straight into the session's peer file instead,
which is the same record `ListAgents` reads and `SendMessage` resolves.

The name is also returned as `additionalContext`, so the session knows what to
call itself when it answers a peer -- the part a peer-file write alone cannot do.
"""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import memory  # noqa: E402
import naming  # noqa: E402
import registry  # noqa: E402

# Claude Code writes the peer file at startup; the hook can win the race.
WAIT_TOTAL = 3.0
WAIT_STEP = 0.1

# Names Claude Code assigned itself. Anything else -- including a name you set
# with /rename, which reports "user" -- is left alone.

# Interactive sessions and background jobs. Both are long-lived, both are
# addressed by name in ListAgents, and a job's auto label is worse than a name:
# it is derived from the opening prompt and never revised, so a job that starts
# on one subject and spends its life on another answers to the wrong thing.
# Genuine task subagents are still skipped -- their label IS the task.
NAMED_KINDS = ("interactive", "bg")

HERE = Path(__file__).resolve().parent
CFG = Path(os.environ.get("CLAUDE_CONFIG_DIR", str(Path.home() / ".claude")))


def peer_file(session_id):
    """The peer record for this session, waiting briefly for it to appear.

    A resumed session can find the file its previous run left behind under the
    same id. Only the live one is the session's: a dead file is never named,
    announced to or read for a name, so the wait is for the live file and the
    hook does nothing when it does not come.
    """
    deadline = time.time() + WAIT_TOTAL
    while True:
        rec = registry.by_sid(session_id, CFG)
        # Where there is no /proc (macOS) liveness cannot be read: take the record.
        if rec and (registry.is_live(rec) or not Path("/proc/self").exists()):
            return Path(rec.pop("path")), rec
        if time.time() >= deadline:
            return None, None
        time.sleep(WAIT_STEP)


def pick(settings, cwd, session_id, rec=None, running=False):
    """The picker's answer, or an empty Pick: Busy and any failure are no name."""
    import pick_name      # only a session that needs a name pays for the import
    rec = rec or {}
    # The session's own directory decides which project's name it inherits; its
    # id decides whether it already has one of its own to go back to.
    request = pick_name.Request(
        cwd=cwd or os.getcwd(), session_id=session_id, pid=str(rec.get("pid") or ""),
        procstart=str(rec.get("procStart") or ""),
        running=running,      # it already answers to its remembered name
        fixed=settings.name)
    try:
        return pick_name.pick(request, settings)
    except Exception:
        return pick_name.Pick("")


def clash_warnings(name, session_id):
    """The resident clash for a name this session already holds: held live elsewhere,
    or reserved by another session that is starting (its record is not written yet)."""
    import pick_name
    try:
        live = {r["name"] for r in registry.live(CFG)
                if r.get("name") and r.get("sessionId") != session_id}
        held = memory.load_map(CFG / "agent-names" / "reservations.json").get(name)
        now = time.time()
        pending = set()
        if held is not None:
            at, sid = memory.reservation(held)
            if now - at < memory.RESERVE_TTL and sid and sid != session_id:
                pending = {name}
        return pick_name.clash(name, live, live | pending)
    except Exception:
        return ()


def release(name):
    memory.release(name, CFG)


def write_name(path, name, policy, fixed="", assigned=None, running=False):
    """Replace the name in place, atomically -- never a half-written peer file."""
    try:
        with path.open(encoding="utf-8") as fh:
            fresh = json.load(fh)
        if not naming.needs_name(fresh, policy, assigned, fixed, running):
            return False          # someone named it while we were choosing
        fresh["name"] = name
        fresh.pop("nameSource", None)
        tmp = path.with_suffix(".json.agent-names-tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(fresh, fh)
        os.replace(tmp, path)
    except (OSError, ValueError):
        return False
    return True


def context(name, warnings=()):
    text = (
        f"Your name in this session is {name}. Other Claude Code sessions on this "
        f"machine see you as \"{name}\" in ListAgents and reach you with "
        f"SendMessage {{to: \"{name}\"}}. Open a reply to a peer with your own name "
        f"so the conversation is readable. This is an address, not an identity: it "
        f"does not change how you work or who you are."
    )
    # What the picker had to say: a resident's name that another session holds.
    return " ".join([text, *warnings])


def emit(name, event="SessionStart", warnings=()):
    if not naming.valid(name):
        return                # a name another tool wrote is not echoed to the model
    json.dump({"hookSpecificOutput": {
        "hookEventName": event,
        "additionalContext": context(name, warnings),
    }}, sys.stdout)


def main():
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        return
    session_id = payload.get("session_id") or ""
    if not session_id:
        return
    event = payload.get("hook_event_name") or "SessionStart"

    path, rec = peer_file(session_id)
    if not rec:
        return
    # Task subagents keep their label, which says more about them than a first
    # name would.
    #
    # Headless `claude -p` runs are NOT excluded here, and cannot be: measured
    # on 2.1.252, a headless run writes a peer file like any other and reports
    # `kind: "interactive"`, so nothing in the record tells it apart. It takes a
    # name for as long as it runs and gives it back on exit. Harmless against
    # the bundled 217, but worth knowing if you cut the roster down to a few.
    if rec.get("kind") not in NAMED_KINDS:
        return

    # Whether this very process was already given a name, before carry restamps
    # the entries: /clear changes the id, not the process; a resume is a new one.
    same_process = memory.ran_as(rec, CFG)
    # A new id on a process we have seen is /clear: the name goes with it.
    memory.carry(session_id, rec, CFG)

    settings = naming.Settings.from_env(cfg=CFG)
    policy = naming.Policy.load(settings)
    # CAN_NAME in the session's environment fixes its name, like an assigned one.
    fixed = settings.name
    assigned = memory.assigned(session_id, CFG)
    # A blocked CAN_NAME is refused, as the picker refuses it. A blocked assigned
    # name is dropped: the picker names the session otherwise.
    if fixed and (policy.is_blocked(fixed) or not naming.valid(fixed)):
        return                # refused: a blocked or invalid CAN_NAME is not a name
    if assigned and not naming.valid(assigned):
        assigned = None       # stored before names were validated, or by hand
    if assigned and assigned != fixed and policy.is_reserved(assigned):
        if rec.get("name") == assigned and not fixed:
            return        # running on it: left alone, and never told a blocked name
        assigned = None
    if not naming.needs_name(rec, policy, assigned, fixed, same_process):
        # Already named -- by /rename, by us on an earlier start, by us on an
        # earlier prompt, or from outside with `agent-name set`. Tell the session
        # what it is called at its start; repeating it on every prompt would be
        # noise. The exception is a name assigned from outside that the session
        # has not heard yet: the boss names a worker seconds after SessionStart,
        # and a session never told answers peers under a name nobody uses.
        existing = rec.get("name") or ""
        new_to_it = existing == assigned and memory.told(session_id, CFG) != existing
        if policy.is_blocked(existing):
            return                # it keeps the name, but is never told it
        if existing and (event == "SessionStart" or new_to_it):
            # The shell wrapper named a resident at launch and threw the picker's
            # words away; the clash is still there to be told.
            emit(existing, event, clash_warnings(existing, session_id) if existing == fixed else ())
            if existing == assigned:
                memory.mark_told(session_id, existing, CFG)
        return

    # A process that already holds this id's name keeps it even if blocked since,
    # when Claude Code relabels it over the name. A resume is not that process.
    chosen = pick(settings, rec.get("cwd") or payload.get("cwd") or "", session_id, rec,
                  running=same_process)
    name = chosen.name
    if not name:
        return
    if write_name(path, name, policy, fixed, assigned, same_process):
        # The peer file now says the name is taken, so the reservation that
        # covered the gap has nothing left to cover. Dropping it here is what
        # keeps a short-lived session from locking its project out of its own
        # name on the next launch.
        release(name)
        memory.carry(session_id, rec, CFG)   # the pick just rewrote the entry
        if policy.is_blocked(name):
            return            # kept, not announced
        emit(name, event, chosen.warnings)
        if name == assigned:
            memory.mark_told(session_id, name, CFG)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass   # a naming hook must never break a session that is starting
