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
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import claude_session  # noqa: E402
import memory  # noqa: E402
import naming  # noqa: E402
import registry  # noqa: E402

# Claude Code writes the peer file at startup; the hook can win the race.
WAIT_TOTAL = 3.0
WAIT_STEP = 0.1


def peer_file(session_id, cfg):
    """The peer record for this session, waiting briefly for it to appear.

    A resumed session can find the file its previous run left behind under the
    same id. Only the live one is the session's: a dead file is never named,
    announced to or read for a name, so the wait is for the live file and the
    hook does nothing when it does not come.
    """
    deadline = time.time() + WAIT_TOTAL
    while True:
        rec = registry.by_sid(session_id, cfg)
        # Where there is no /proc (macOS) liveness cannot be read: take the record.
        if rec and (registry.is_live(rec) or not Path("/proc/self").exists()):
            return Path(rec.pop("path")), rec
        if time.time() >= deadline:
            return None, None
        time.sleep(WAIT_STEP)


def clash_warnings(name, session_id, cfg):
    """The resident clash for a name this session already holds: held live elsewhere,
    or reserved by another session that is starting (its record is not written yet)."""
    import pick_name
    try:
        live = {r["name"] for r in registry.live(cfg)
                if r.get("name") and r.get("sessionId") != session_id}
        held = memory.load_map(Path(cfg) / "agent-names" / "reservations.json").get(name)
        now = time.time()
        pending = set()
        if held is not None:
            at, sid = memory.reservation(held)
            if now - at < memory.RESERVE_TTL and sid and sid != session_id:
                pending = {name}
        return pick_name.clash(name, live, live | pending)
    except Exception:
        return ()


def context(name, warnings=()):
    text = (
        f"Your name in this session is {name}. Peers see you as \"{name}\" in "
        f"ListAgents and reach you with SendMessage {{to: \"{name}\"}}. Open each "
        f"reply to a peer with it. It is an address, not an identity."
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
    settings = naming.Settings.from_env()
    cfg = settings.cfg

    path, rec = peer_file(session_id, cfg)
    if not rec:
        return
    # Headless `claude -p` runs are named too, and cannot be told apart: measured
    # on 2.1.252, a headless run writes a peer file like any other and reports
    # `kind: "interactive"`. It takes a name for as long as it runs and gives it
    # back on exit. Harmless against the bundled 217, but worth knowing if you cut
    # the roster down to a few.
    if not rec.get("cwd") and payload.get("cwd"):
        rec["cwd"] = payload["cwd"]
    named = claude_session.name_session(path, rec, settings)
    if not named.name or named.quiet:
        return                # no name, or one kept but never told (blocked)
    # Told at its start and whenever the name is new to it; repeating it on every
    # prompt would be noise. A name assigned from outside that the session has
    # not heard yet is told on the next prompt: the boss names a worker seconds
    # after SessionStart, and a session never told answers under a name nobody uses.
    unheard = named.assigned and memory.told(session_id, cfg) != named.name
    if not (named.new or event == "SessionStart" or unheard):
        return
    warnings = named.warnings
    if not named.new and named.name == settings.name:
        # The shell wrapper named a resident at launch and threw the picker's
        # words away; the clash is still there to be told.
        warnings = clash_warnings(named.name, session_id, cfg)
    emit(named.name, event, warnings)
    if named.assigned:
        memory.mark_told(session_id, named.name, cfg)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass   # a naming hook must never break a session that is starting
