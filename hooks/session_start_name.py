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
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import agent_name  # noqa: E402
import areas  # noqa: E402
import blocklist  # noqa: E402
import registry  # noqa: E402

# Claude Code writes the peer file at startup; the hook can win the race.
WAIT_TOTAL = 3.0
WAIT_STEP = 0.1

# Names Claude Code assigned itself. Anything else -- including a name you set
# with /rename, which reports "user" -- is left alone.
MACHINE = ("derived", "auto", "collision")

# Interactive sessions and background jobs. Both are long-lived, both are
# addressed by name in ListAgents, and a job's auto label is worse than a name:
# it is derived from the opening prompt and never revised, so a job that starts
# on one subject and spends its life on another answers to the wrong thing.
# Genuine task subagents are still skipped -- their label IS the task.
NAMED_KINDS = ("interactive", "bg")

HERE = Path(__file__).resolve().parent
PICK = HERE.parent / "scripts" / "pick_name.py"
CFG = Path(os.environ.get("CLAUDE_CONFIG_DIR", str(Path.home() / ".claude")))


def roster():
    """The names this plugin hands out.

    A job's name has no nameSource to check -- Claude Code writes the label
    without one -- so membership of the roster is what distinguishes a name we
    gave from a label we should replace. Names on an area roster count too.
    """
    cfg_names = CFG / "agent-names" / "names.txt"
    path = cfg_names if cfg_names.is_file() else (HERE.parent / "data" / "names.txt")
    in_areas = areas.names_in(CFG / "agent-names")
    try:
        with path.open(encoding="utf-8") as fh:
            return in_areas | {ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")}
    except OSError:
        return in_areas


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


def pick(cwd, session_id, rec=None, running=False):
    # The session's own directory decides which project's name it inherits; its
    # id decides whether it already has one of its own to go back to.
    env = dict(os.environ, CAN_CWD=cwd or os.getcwd(), CAN_SESSION=session_id,
               CAN_PID=str((rec or {}).get("pid") or ""),
               CAN_PROCSTART=str((rec or {}).get("procStart") or ""))
    if running:
        env["CAN_RUNNING"] = "1"      # it already answers to its remembered name
    try:
        out = subprocess.run([sys.executable, str(PICK)], env=env,
                             capture_output=True, text=True, timeout=8)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip()


def release(name):
    try:
        subprocess.run([sys.executable, str(PICK), "--release", name],
                       capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def replaceable(rec, pool, assigned=None, fixed=""):
    """True when this session's current name is Claude Code's, not a person's.

    Two shapes of machine name exist. An interactive session carries
    nameSource "derived"; a background job carries a label with no nameSource
    at all, so the only way to recognise it is that it is not a name from our
    roster. A name set with /rename reports "user" and is never touched.
    """
    source = rec.get("nameSource")
    if source == "user":
        return False
    if fixed:
        return rec.get("name") != fixed   # CAN_NAME: any other name gives way
    if assigned:
        # Given to it by the boss or a restore, on purpose: any other name that
        # is not the person's gives way, a roster name the shell wrapper chose
        # included. If another live session holds it the picker names this one
        # otherwise and drops the assignment, so this cannot repeat.
        return rec.get("name") != assigned
    if source in MACHINE:
        return True
    # A suffix (`Leila-2`) is ours when its base is: more sessions than names.
    name = rec.get("name") or ""
    root, _, n = name.rpartition("-")
    return name not in pool and not (n.isdigit() and root in pool)


def write_name(path, name, pool, fixed="", assigned=None):
    """Replace the name in place, atomically -- never a half-written peer file."""
    try:
        with path.open(encoding="utf-8") as fh:
            fresh = json.load(fh)
        if not replaceable(fresh, pool, assigned, fixed):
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


def context(name):
    return (
        f"Your name in this session is {name}. Other Claude Code sessions on this "
        f"machine see you as \"{name}\" in ListAgents and reach you with "
        f"SendMessage {{to: \"{name}\"}}. Open a reply to a peer with your own name "
        f"so the conversation is readable. This is an address, not an identity: it "
        f"does not change how you work or who you are."
    )


def emit(name, event="SessionStart"):
    json.dump({"hookSpecificOutput": {
        "hookEventName": event,
        "additionalContext": context(name),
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
    same_process = agent_name.ran_as(rec, CFG)
    # A new id on a process we have seen is /clear: the name goes with it.
    agent_name.carry(session_id, rec, CFG)

    pool = roster()
    # CAN_NAME in the session's environment fixes its name, like an assigned one.
    fixed = (os.environ.get("CAN_NAME") or "").strip()
    assigned = agent_name.assigned(session_id, CFG)
    # A blocked CAN_NAME is refused, as the picker refuses it. A blocked assigned
    # name is dropped: the picker names the session otherwise.
    blocked = blocklist.load(CFG)
    if fixed and blocklist.is_blocked(fixed, blocked):
        return
    if assigned and blocklist.is_blocked(assigned, blocked):
        if rec.get("name") == assigned:
            return        # running on it: left alone, and never told a blocked name
        assigned = None
    if (not fixed and not assigned and rec.get("name")
            and rec.get("nameSource") not in MACHINE
            and blocklist.is_blocked(rec["name"], blocked)):
        return                # running on a name since blocked: left alone, not announced
    if not replaceable(rec, pool, assigned, fixed):
        # Already named -- by /rename, by us on an earlier start, by us on an
        # earlier prompt, or from outside with `agent-name set`. Tell the session
        # what it is called at its start; repeating it on every prompt would be
        # noise. The exception is a name assigned from outside that the session
        # has not heard yet: the boss names a worker seconds after SessionStart,
        # and a session never told answers peers under a name nobody uses.
        existing = rec.get("name") or ""
        new_to_it = existing == assigned and agent_name.told(session_id, CFG) != existing
        if blocklist.is_blocked(existing, blocked):
            return                # it keeps the name, but is never told it
        if existing and (event == "SessionStart" or new_to_it):
            emit(existing, event)
            if existing == assigned:
                agent_name.mark_told(session_id, existing, CFG)
        return

    # A process that already holds this id's name keeps it even if blocked since,
    # when Claude Code relabels it over the name. A resume is not that process.
    name = pick(rec.get("cwd") or payload.get("cwd") or "", session_id, rec,
                running=same_process)
    if not name:
        return
    if write_name(path, name, pool, fixed, assigned):
        # The peer file now says the name is taken, so the reservation that
        # covered the gap has nothing left to cover. Dropping it here is what
        # keeps a short-lived session from locking its project out of its own
        # name on the next launch.
        release(name)
        agent_name.carry(session_id, rec, CFG)   # the pick just rewrote the entry
        if blocklist.is_blocked(name, blocked):
            return            # kept, not announced
        emit(name, event)
        if name == assigned:
            agent_name.mark_told(session_id, name, CFG)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass   # a naming hook must never break a session that is starting
