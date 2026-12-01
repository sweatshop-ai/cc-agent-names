#!/usr/bin/env python3
"""claude_session: naming a Claude session, whoever asks -- the hook, the status
line, adopt_all -- and writing a person's name with `agent-name set`.

Run: python3 tests/test_claude_session.py
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import registry  # noqa: E402

if not registry.can_tell():
    print("skipped: these tests need real processes whose liveness can be asked")
    sys.exit(0)

STATUSLINE = ROOT / "scripts" / "statusline.py"
ADOPT = ROOT / "scripts" / "adopt_all.py"

for var in ("CAN_NAMES", "CAN_BLOCKLIST", "CAN_AREAS", "CAN_NAME", "CAN_SEED",
            "CLAUDE_CODE_SESSION_NAME", "TMUX", "TMUX_PANE"):
    os.environ.pop(var, None)

failures = []


def check(label, condition, detail=""):
    print(f"{'ok  ' if condition else 'FAIL'} {label}{'' if condition else '  -- ' + detail}")
    if not condition:
        failures.append(label)


class Box:
    """A config dir whose sessions are real `sleep` processes with peer files."""

    def __init__(self, roster="Anna\nBea\nCleo\n"):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name) / "cfg"
        (self.cfg / "sessions").mkdir(parents=True)
        (self.cfg / "agent-names").mkdir()
        (self.cfg / "agent-names" / "names.txt").write_text(roster)
        self.procs = {}

    def start(self, sid, name="derived-label", source="derived", cwd="/tmp/proj", **more):
        proc = subprocess.Popen(["sleep", "300"], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
        self.procs[sid] = proc
        start = registry.process(proc.pid)["start"]
        rec = {"pid": proc.pid, "sessionId": sid, "cwd": cwd, "kind": "interactive",
               "name": name, "procStart": start, **more}
        if source:
            rec["nameSource"] = source
        self.path(sid).write_text(json.dumps(rec))
        return rec

    def path(self, sid):
        return self.cfg / "sessions" / f"{self.procs[sid].pid}.json"

    def rec(self, sid):
        return json.loads(self.path(sid).read_text())

    def name(self, sid):
        return self.rec(sid).get("name")

    def state(self, file):
        try:
            return json.loads((self.cfg / "agent-names" / file).read_text())
        except (OSError, ValueError):
            return {}

    def env(self, **extra):
        return dict(os.environ, CLAUDE_CONFIG_DIR=str(self.cfg), HOME=self.tmp.name,
                    AGENT_NAME_COLOR="off", **extra)

    def statusline(self, sid, **extra):
        return subprocess.run([sys.executable, str(STATUSLINE)], input=json.dumps({"session_id": sid}),
                              capture_output=True, text=True, timeout=30, env=self.env(**extra))

    def adopt_all(self, *flags):
        return subprocess.run([sys.executable, str(ADOPT), *flags], capture_output=True,
                              text=True, timeout=60, env=self.env())

    def close(self):
        for proc in self.procs.values():
            proc.kill()
            proc.wait()
        self.tmp.cleanup()


# --- the callers release the reservation once the name is in the peer file ------
#
# A reservation covers only the gap before the peer file says the name is taken.
# The hook dropped it after writing; the status line and adopt_all left it to
# expire after RESERVE_TTL, locking the name out of the next launch.

box = Box()
box.start("s-1")
out = box.statusline("s-1")
check("the status line names a machine-labelled session",
      box.name("s-1") in ("Anna", "Bea", "Cleo") and box.name("s-1") in out.stdout,
      f"{box.name('s-1')!r} {out.stdout!r} {out.stderr[-300:]!r}")
check("and leaves no reservation behind", box.state("reservations.json") == {},
      repr(box.state("reservations.json")))
box.close()

box = Box()
box.start("s-1")
box.start("s-2", name="other-label")
out = box.adopt_all()
check("adopt_all names every machine-labelled session",
      {box.name("s-1"), box.name("s-2")} <= {"Anna", "Bea", "Cleo"}
      and box.name("s-1") != box.name("s-2"), f"{box.name('s-1')!r} {box.name('s-2')!r} {out.stderr!r}")
check("and leaves no reservation behind", box.state("reservations.json") == {},
      repr(box.state("reservations.json")))
box.close()

# CLAUDE_CONFIG_DIR set but empty is the default directory everywhere in the
# plugin; the status line used to read it as the current directory.
box = Box()
home = Path(box.tmp.name) / "home"
home.mkdir()
(home / ".claude").symlink_to(box.cfg)
box.start("s-1")
out = subprocess.run([sys.executable, str(STATUSLINE)], input=json.dumps({"session_id": "s-1"}),
                     capture_output=True, text=True, timeout=30, cwd=box.tmp.name,
                     env=dict(box.env(), CLAUDE_CONFIG_DIR="", HOME=str(home)))
check("an empty CLAUDE_CONFIG_DIR is the default directory for the status line too",
      box.name("s-1") in ("Anna", "Bea", "Cleo") and box.name("s-1") in out.stdout,
      f"{box.name('s-1')!r} {out.stdout!r}")
box.close()

# A record naming leaves alone still shows its own label in the status line.
box = Box()
box.start("s-t", kind="task", name="fix-the-login-bug")
out = box.statusline("s-t")
check("the status line shows the label of a session it does not name",
      "fix-the-login-bug" in out.stdout and box.name("s-t") == "fix-the-login-bug", repr(out.stdout))
box.close()

# After /clear the session has a new id; the name the picker gave its process
# is still its own. adopt_all cannot see CAN_NAME, so a resident named off the
# roster is known by its process.
box = Box()
rec = box.start("s-new", name="James")
(box.cfg / "agent-names" / "sessions.json").write_text(json.dumps(
    {"s-old": {"name": "James", "last_used": int(time.time()), "pid": rec["pid"],
               "procStart": rec["procStart"]}}))
out = box.adopt_all()
check("adopt_all leaves a resident's name alone after /clear", box.name("s-new") == "James",
      f"{box.name('s-new')!r} {out.stdout!r}")
box.close()


# --- in process: claude_session itself -------------------------------------------

sys.path.insert(0, str(ROOT / "scripts"))
import claude_session  # noqa: E402
import naming  # noqa: E402
import pick_name  # noqa: E402

REAL_PICK = pick_name.pick


def settings(box, **more):
    return naming.Settings(cfg=box.cfg, **more)


def name(box, sid, **more):
    """Name session `sid` as the hook, the status line and adopt_all do."""
    rec = json.loads(box.path(sid).read_text())
    return claude_session.name_session(box.path(sid), rec, settings(box), **more)


# A peer file that changes between the read and the write (adopt_all #19, the
# hook and the status line alike): the picker runs in that gap.
def interleaved(mode, **more):
    box = Box()
    box.start("s-1")
    path = box.path("s-1")

    def pick(request, st):
        (box.cfg / "agent-names" / "reservations.json").write_text(
            json.dumps({"Zed": {"at": time.time(), "sid": "s-1"}}))
        rec = json.loads(path.read_text())
        if mode == "rename":
            rec.update(name="Custom", nameSource="user")
        elif mode == "swap":
            rec["sessionId"] = "another-session"
        elif mode == "relabel":
            rec["name"] = "relabelled-by-claude"
        elif mode == "same":
            path.write_text(json.dumps(rec))
            return pick_name.Pick(rec["name"])
        else:
            rec["updatedAt"] = 99
        path.write_text(json.dumps(rec))
        return pick_name.Pick("Zed")
    pick_name.pick = pick
    try:
        named = name(box, "s-1", **more)
    finally:
        pick_name.pick = REAL_PICK
    rec = box.rec("s-1")
    reserved = box.state("reservations.json")
    box.close()
    return named, rec, reserved


named, rec, reserved = interleaved("rename")
check("a /rename that lands between read and write is kept",
      rec.get("name") == "Custom" and rec.get("nameSource") == "user" and not named.new, f"{rec} {named}")
check("and the session answers to it: the status line shows the rename, not the old label",
      named.name == "Custom", repr(named))
check("a write that did not happen leaves the reservation to expire (another writer may be "
      "putting the same pick in this file)", "Zed" in reserved, repr(reserved))
named, rec, reserved = interleaved("other")
check("a write that happened releases it", reserved == {}, repr(reserved))
named, rec, _ = interleaved("other")
check("another field written between read and write is kept when the name is written",
      rec.get("name") == "Zed" and rec.get("updatedAt") == 99 and named == ("Zed", (), True, False, False),
      f"{rec} {named}")
named, rec, _ = interleaved("relabel", as_read=True)
check("as_read (adopt_all): a label Claude Code rewrote after the scan is not overwritten",
      rec.get("name") == "relabelled-by-claude" and not named.new, f"{rec} {named}")
named, rec, _ = interleaved("relabel")
check("without it (hook, status line): the new label is a machine label too, and is named",
      rec.get("name") == "Zed" and named.new, f"{rec} {named}")
named, rec, _ = interleaved("same")
check("a pick that lands on the session's current label still adopts it",
      "nameSource" not in rec and named.new, f"{rec} {named}")
named, rec, _ = interleaved("swap")
check("another session's peer file under the same path is left alone",
      rec.get("name") == "derived-label" and rec.get("sessionId") == "another-session"
      and not named.new, f"{rec} {named}")

# A write that fails (disk, permissions) is no name, never the label read
# before: the hook would announce it. And it leaves no temporary file.
box = Box()
box.start("s-1")
real_replace = claude_session.os.replace


def failing(src, dst):
    if Path(dst) == box.path("s-1"):
        raise OSError("disk full")
    return real_replace(src, dst)


claude_session.os.replace = failing
try:
    named = name(box, "s-1")
finally:
    claude_session.os.replace = real_replace
check("a write that fails gives no name", named == claude_session.Named(), repr(named))
check("and leaves no temporary file", sorted(p.name for p in (box.cfg / "sessions").iterdir())
      == [box.path("s-1").name], repr(list((box.cfg / "sessions").iterdir())))
box.close()

# Two callers that both read the label: the first writes its pick; the second
# picks the same name again for the same session and finds it already there.
# The name is in the peer file, so its reservation goes too.
box = Box()
box.start("s-1")
path = box.path("s-1")


def already_there(request, st):
    (box.cfg / "agent-names" / "reservations.json").write_text(
        json.dumps({"Anna": {"at": time.time(), "sid": "s-1"}}))
    rec = json.loads(path.read_text())
    rec["name"] = "Anna"
    rec.pop("nameSource", None)
    path.write_text(json.dumps(rec))
    return pick_name.Pick("Anna")


pick_name.pick = already_there
try:
    named = name(box, "s-1")
finally:
    pick_name.pick = REAL_PICK
check("a pick another caller already wrote releases its reservation",
      named.name == "Anna" and box.state("reservations.json") == {},
      f"{named} {box.state('reservations.json')}")
box.close()

# Released by the first caller, the name was reserved again by a successor
# session before the delayed caller got here: that reservation is not ours.
box = Box()
box.start("s-1")
path = box.path("s-1")


def successor_holds(request, st):
    already_there(request, st)
    (box.cfg / "agent-names" / "reservations.json").write_text(
        json.dumps({"Anna": {"at": time.time(), "sid": "s-successor"}}))
    return pick_name.Pick("Anna")


pick_name.pick = successor_holds
try:
    name(box, "s-1")
finally:
    pick_name.pick = REAL_PICK
check("and leaves another session's reservation of the same name alone",
      "Anna" in box.state("reservations.json"), repr(box.state("reservations.json")))
box.close()


# A picker that fails never blocks the session: no name, the label stays.
box = Box()
box.start("s-1")


def broken(request, st):
    raise RuntimeError("the picker broke")


pick_name.pick = broken
try:
    named = name(box, "s-1")
finally:
    pick_name.pick = REAL_PICK
check("a picker that raises gives no name and leaves the label",
      named == claude_session.Named() and box.name("s-1") == "derived-label", f"{named} {box.name('s-1')!r}")
named = name(box, "s-1")
check("and the same session is named once the picker works",
      named.new and named.name in ("Anna", "Bea", "Cleo") and box.name("s-1") == named.name, repr(named))
named = name(box, "s-1")
check("and asked again it keeps the name, not new", named == (box.name("s-1"), (), False, False, False),
      repr(named))
box.close()


# A session already settled costs no pick: the picker takes the lock and reads
# every state file, and the hook asks on every prompt.
class Counted:
    def __enter__(self):
        self.n = 0

        def counted(request, st):
            self.n += 1
            return REAL_PICK(request, st)
        pick_name.pick = counted
        return self

    def __exit__(self, *exc):
        pick_name.pick = REAL_PICK


def empty_area(box, extra=None):
    (box.cfg / "agent-names" / "areas.json").write_text(json.dumps(
        {"areas": {"empty": {"paths": ["/tmp/proj"], "roster": []}, **(extra or {})}}))


for assigned in ("reviewer-1", "Anna"):                       # off the roster, and on it
    box = Box()
    empty_area(box)
    box.start("s-w")
    name(box, "s-w")
    claude_session.set_name("s-w", assigned, box.cfg)
    with Counted() as picks:
        results = [name(box, "s-w") for _ in range(4)]
    check(f"an assigned name ({assigned}) in an empty-roster area costs no pick",
          picks.n == 0 and box.name("s-w") == assigned
          and all(r.name == assigned and r.assigned and not r.new for r in results),
          f"{picks.n} picks, name {box.name('s-w')!r}, {results[0]}")
    box.close()

box = Box()
empty_area(box)
claude_session.set_name("s-pre", "reviewer-1", box.cfg)        # before the session exists
box.start("s-pre")
with Counted() as picks:
    first = name(box, "s-pre")
    after_first = picks.n
    for _ in range(3):
        name(box, "s-pre")
check("a name assigned before the session starts costs one pick, not one per prompt",
      box.name("s-pre") == "reviewer-1" and first.new and first.assigned
      and after_first == 1 and picks.n == 1, f"{after_first} then {picks.n} picks, {first}")
box.close()

# A session that got nothing because every name was spoken for asks again, and
# is named once a name is free.
box = Box(roster="Solo\n")
empty_area(box, {"other": {"paths": ["/tmp/elsewhere"], "roster": ["Solo"]}})
box.start("s-w")
with Counted() as picks:
    stuck = [name(box, "s-w") for _ in range(3)]
    (box.cfg / "agent-names" / "names.txt").write_text("Solo\nFree\n")
    named = name(box, "s-w")
check("a session with nothing to hand out asks again, and is named once a name is free",
      all(r == claude_session.Named() for r in stuck) and box.name("s-w") == "Free"
      and named.new and picks.n == 4, f"{stuck[0]} {named} {picks.n} picks")
box.close()


# --- writing a person's name -------------------------------------------------------

box = Box()
box.start("s-u", name="my-own", source="user")              # /rename
check("set_name never overwrites a /rename, and returns the name in effect",
      claude_session.set_name("s-u", "reviewer-1", box.cfg) == "my-own" and box.name("s-u") == "my-own")
box.start("s-d")
check("and writes over Claude Code's label, remembered as assigned",
      claude_session.set_name("s-d", "reviewer-1", box.cfg) == "reviewer-1"
      and box.name("s-d") == "reviewer-1" and "nameSource" not in box.rec("s-d")
      and box.state("sessions.json")["s-d"]["assigned"] is True)
box.close()


# The process behind a session id can end, and its pid be reused, while
# `agent-name set` waits for the lock: the peer file then belongs to another
# session, which must not get this one's name.
import memory  # noqa: E402

box = Box()
box.start("s-d")
real_change = memory.change_sessions


def swapped(cfg, change, **kw):
    rec = box.rec("s-d")
    rec.update(sessionId="s-other", name="other-label")
    box.path("s-d").write_text(json.dumps(rec))
    return real_change(cfg, change, **kw)


memory.change_sessions = swapped
try:
    claude_session.set_name("s-d", "reviewer-1", box.cfg)
finally:
    memory.change_sessions = real_change
check("set_name leaves alone a peer file another session took over meanwhile",
      box.rec("s-d").get("name") == "other-label", repr(box.rec("s-d")))
box.close()

# A task subagent keeps its label: it says what the task is.
box = Box()
box.start("s-t", kind="task")
check("a task subagent is not named", name(box, "s-t") == claude_session.Named()
      and box.name("s-t") == "derived-label")
box.close()


if failures:
    print(f"\n{len(failures)} failing")
    sys.exit(1)
print("\nall passing")
