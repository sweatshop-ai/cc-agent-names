#!/usr/bin/env python3
"""A session keeps its name when Claude Code gives it a new session id (#5).

Run: python3 tests/test_session_id_change.py

Measured on Claude Code 2.1.326, hook payloads in a throwaway config dir:

- `/clear` changes the session id. The process stays: same pid, same start
  time. The peer file is rewritten in place with the new id, and a name set
  from outside is put back to a derived label. SessionStart reports
  source "clear".
- Resume (`--resume ID`, `--continue`) keeps the id. SessionStart reports
  source "resume".
- Compaction keeps the id. SessionStart reports source "compact".
- `--fork-session` gives a new id in a new process, beside the parent.

So the one id change inside a running process is /clear, and the process is
what identifies the conversation across it: pid plus start time, since the OS
reuses pids.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import registry  # noqa: E402
HOOK = ROOT / "hooks" / "session_start_name.py"
AGENT_NAME = ROOT / "bin" / "agent-name"

failures = []


def check(label, condition, detail=""):
    print(f"{'ok  ' if condition else 'FAIL'} {label}{'' if condition else '  -- ' + detail}")
    if not condition:
        failures.append(label)


class Life:
    """A config dir whose sessions are real `sleep` processes, as in test_assigned."""

    def __init__(self, cwd="/tmp/project"):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name)
        (self.cfg / "sessions").mkdir()
        self.cwd = cwd
        self.real = {}
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.cfg))

    def start(self, key, sid, name="derived-label", source="derived"):
        self.real[key] = subprocess.Popen(["sleep", "300"], stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL)
        pid = self.real[key].pid
        start = registry.process(pid)["start"]
        rec = {"pid": pid, "sessionId": sid, "cwd": self.cwd, "kind": "interactive",
               "name": name, "procStart": start}
        if source:
            rec["nameSource"] = source
        self.path(key).write_text(json.dumps(rec))

    def clear(self, key, sid, name="derived-label", source="derived"):
        """/clear: the same process, a new id, and the name reset to a label."""
        rec = json.loads(self.path(key).read_text())
        rec.update(sessionId=sid, name=name)
        rec.pop("nameSource", None)
        if source:
            rec["nameSource"] = source
        self.path(key).write_text(json.dumps(rec))

    def path(self, key):
        return self.cfg / "sessions" / f"{self.real[key].pid}.json"

    def name(self, key):
        return json.loads(self.path(key).read_text()).get("name")

    def fire(self, sid, event, source="startup"):
        return subprocess.run([sys.executable, str(HOOK)], env=self.env, capture_output=True,
                              text=True, timeout=30,
                              input=json.dumps({"session_id": sid, "hook_event_name": event,
                                                "source": source, "cwd": self.cwd})).stdout

    def agent_name(self, *args):
        return subprocess.run([str(AGENT_NAME), *args], env=self.env, capture_output=True,
                              text=True, timeout=30)

    def close(self):
        for proc in self.real.values():
            proc.kill()
            proc.wait()
        self.tmp.cleanup()


# --- /clear: a name assigned from outside survives it --------------------------

for assigned in ("reviewer-1", "Marek"):                      # off the roster, and on it
    life = Life()
    life.start("w", "s-before")
    life.fire("s-before", "SessionStart")
    life.agent_name("set", "s-before", assigned)
    life.fire("s-before", "UserPromptSubmit")                 # the hook has seen the process
    life.clear("w", "s-after")
    out = life.fire("s-after", "SessionStart", "clear")
    check(f"/clear keeps an assigned name ({assigned})",
          life.name("w") == assigned, f"now {life.name('w')!r}")
    check(f"and tells the cleared session its name ({assigned})",
          assigned in out, repr(out))
    life.close()

# --- /clear: a name the hook picked survives it, when Claude resets the label --

life = Life()
life.start("w", "s-before")
life.fire("s-before", "SessionStart")
picked = life.name("w")
entry = json.loads((life.cfg / "agent-names" / "sessions.json").read_text())["s-before"]
check("the first pick already records which process it named",
      entry.get("pid") == life.real["w"].pid and entry.get("procStart"), repr(entry))
life.clear("w", "s-after")
life.fire("s-after", "SessionStart", "clear")
check("/clear keeps the name the hook picked, after Claude reset it to a label",
      life.name("w") == picked and picked != "derived-label",
      f"picked {picked!r}, now {life.name('w')!r}")
life.close()

# --- two /clear in a row -------------------------------------------------------

life = Life()
life.start("w", "s-1")
life.fire("s-1", "SessionStart")
life.agent_name("set", "s-1", "reviewer-1")
life.fire("s-1", "UserPromptSubmit")
life.clear("w", "s-2")
life.fire("s-2", "SessionStart", "clear")
life.clear("w", "s-3")
life.fire("s-3", "SessionStart", "clear")
check("a second /clear keeps it too", life.name("w") == "reviewer-1", repr(life.name("w")))
life.close()

# --- the review's cases ---------------------------------------------------------

# agent-name set after the hook last ran, then /clear before it runs again.
life = Life()
life.start("w", "s-1")
life.fire("s-1", "SessionStart")
life.agent_name("set", "s-1", "reviewer-1")                   # no hook fires after this
life.clear("w", "s-2")
life.fire("s-2", "SessionStart", "clear")
check("a name set just before /clear survives it", life.name("w") == "reviewer-1", repr(life.name("w")))
life.close()

# The status line names the new id before the hook runs.
life = Life()
life.start("w", "s-1")
life.fire("s-1", "SessionStart")
life.agent_name("set", "s-1", "reviewer-1")
life.fire("s-1", "UserPromptSubmit")
life.clear("w", "s-2")
subprocess.run([sys.executable, str(ROOT / "scripts" / "pick_name.py")], capture_output=True,
               env=dict(life.env, CAN_SESSION="s-2", CAN_CWD=life.cwd))
life.fire("s-2", "SessionStart", "clear")
check("a pick for the new id before the hook runs does not block the carry",
      life.name("w") == "reviewer-1", repr(life.name("w")))
life.close()

# The status line picks for the new id AND writes the peer file, as it does for a
# derived label, before the hook runs.
life = Life()
life.start("w", "s-1")
life.fire("s-1", "SessionStart")
life.agent_name("set", "s-1", "reviewer-1")
life.fire("s-1", "UserPromptSubmit")
life.clear("w", "s-2")
rec = json.loads(life.path("w").read_text())
picked = subprocess.run([sys.executable, str(ROOT / "scripts" / "pick_name.py")], capture_output=True,
                        text=True, env=dict(life.env, CAN_SESSION="s-2", CAN_CWD=life.cwd,
                                            CAN_PID=str(rec["pid"]), CAN_PROCSTART=rec["procStart"])).stdout.strip()
rec["name"] = picked
rec.pop("nameSource", None)
life.path("w").write_text(json.dumps(rec))
life.fire("s-2", "SessionStart", "clear")
check("a name the status line wrote for the new id is the carried one",
      picked == "reviewer-1" and life.name("w") == "reviewer-1", f"picked {picked!r}, now {life.name('w')!r}")
life.close()

# agent-name set on the new id before the hook, then /forget and clear again.
life = Life()
life.start("w", "s-1")
life.fire("s-1", "SessionStart")
life.agent_name("set", "s-1", "reviewer-1")
life.fire("s-1", "UserPromptSubmit")
life.clear("w", "s-2")
life.agent_name("set", "s-2", "reviewer-2")                   # before any hook for s-2
life.agent_name("forget", "s-2")
life.clear("w", "s-3")
life.fire("s-3", "SessionStart", "clear")
check("a set on the new id leaves the process with that id alone",
      life.name("w") not in ("reviewer-1", "reviewer-2"), repr(life.name("w")))
life.close()

# A re-pick of the same id (adopt_all, the status line) keeps which process it is.
life = Life()
life.start("w", "s-1")
life.fire("s-1", "SessionStart")
life.agent_name("set", "s-1", "reviewer-1")
life.fire("s-1", "UserPromptSubmit")
rec = json.loads(life.path("w").read_text())
subprocess.run([sys.executable, str(ROOT / "scripts" / "pick_name.py")], capture_output=True,
               env=dict(life.env, CAN_SESSION="s-1", CAN_CWD=life.cwd,
                        CAN_PID=str(rec["pid"]), CAN_PROCSTART=rec["procStart"]))
life.clear("w", "s-2")
life.fire("s-2", "SessionStart", "clear")
check("a re-pick for the same id does not lose the process identity",
      life.name("w") == "reviewer-1", repr(life.name("w")))
life.close()

# agent-name set on the new id before the hook: the new assignment is the one kept.
life = Life()
life.start("w", "s-1")
life.fire("s-1", "SessionStart")
life.agent_name("set", "s-1", "reviewer-1")
life.fire("s-1", "UserPromptSubmit")
life.clear("w", "s-2")
life.agent_name("set", "s-2", "reviewer-2")
life.fire("s-2", "SessionStart", "clear")
check("a set on the new id before the hook beats the carried name",
      life.name("w") == "reviewer-2", repr(life.name("w")))
life.close()

# A first adoption by the picker stamps the process, so a clear right after carries it.
life = Life()
life.start("w", "s-1")
rec = json.loads(life.path("w").read_text())
first = subprocess.run([sys.executable, str(ROOT / "scripts" / "pick_name.py")], capture_output=True,
                       text=True, env=dict(life.env, CAN_SESSION="s-1", CAN_CWD=life.cwd,
                                           CAN_PID=str(rec["pid"]), CAN_PROCSTART=rec["procStart"])).stdout.strip()
rec["name"] = first
rec.pop("nameSource", None)
life.path("w").write_text(json.dumps(rec))
life.clear("w", "s-2")
life.fire("s-2", "SessionStart", "clear")
check("a name the picker gave before any hook ran goes through /clear",
      life.name("w") == first, f"first {first!r}, now {life.name('w')!r}")
life.close()

# A late pick for the old id does not take the process back from the new one.
life = Life()
life.start("w", "s-1")
life.fire("s-1", "SessionStart")
life.agent_name("set", "s-1", "reviewer-1")
life.fire("s-1", "UserPromptSubmit")
life.clear("w", "s-2")
life.fire("s-2", "SessionStart", "clear")
rec = json.loads(life.path("w").read_text())
subprocess.run([sys.executable, str(ROOT / "scripts" / "pick_name.py")], capture_output=True,
               env=dict(life.env, CAN_SESSION="s-1", CAN_CWD=life.cwd,
                        CAN_PID=str(rec["pid"]), CAN_PROCSTART=rec["procStart"]))
life.clear("w", "s-3")
life.fire("s-3", "SessionStart", "clear")
check("a late pick for the old id does not take the process back",
      life.name("w") == "reviewer-1", repr(life.name("w")))
life.close()

# Renamed between clears, and forgotten after one.
life = Life()
life.start("w", "s-1")
life.fire("s-1", "SessionStart")
life.agent_name("set", "s-1", "reviewer-1")
life.fire("s-1", "UserPromptSubmit")
life.clear("w", "s-2")
life.fire("s-2", "SessionStart", "clear")
life.agent_name("set", "s-2", "reviewer-2")
life.clear("w", "s-3")
life.fire("s-3", "SessionStart", "clear")
check("the newest name wins across rapid clears", life.name("w") == "reviewer-2", repr(life.name("w")))
life.agent_name("forget", "s-3")
life.clear("w", "s-4")
life.fire("s-4", "SessionStart", "clear")
check("forget is not undone by an older id's entry",
      life.name("w") not in ("reviewer-1", "reviewer-2"), repr(life.name("w")))
life.close()

# --- a name you chose yourself still wins --------------------------------------

life = Life()
life.start("w", "s-before")
life.fire("s-before", "SessionStart")
life.agent_name("set", "s-before", "reviewer-1")
life.fire("s-before", "UserPromptSubmit")
life.clear("w", "s-after", name="my-own", source="user")
life.fire("s-after", "SessionStart", "clear")
check("a /rename after /clear is never overwritten by the carried name",
      life.name("w") == "my-own", repr(life.name("w")))
life.close()

# --- PID reuse is not continuity -----------------------------------------------
#
# The kernel hands a pid to a new process. The same pid with another start time
# is another session, and must not inherit the old one's name.

life = Life()
life.start("w", "s-old")
life.fire("s-old", "SessionStart")
life.agent_name("set", "s-old", "reviewer-1")
life.fire("s-old", "UserPromptSubmit")
rec = json.loads(life.path("w").read_text())
rec.update(sessionId="s-new", name="derived-label", nameSource="derived")
life.path("w").write_text(json.dumps(rec))
# The entry names an earlier process with this pid: same pid, another start time.
sess = json.loads((life.cfg / "agent-names" / "sessions.json").read_text())
sess["s-old"]["procStart"] = str(int(rec["procStart"]) - 1)
(life.cfg / "agent-names" / "sessions.json").write_text(json.dumps(sess))
life.fire("s-new", "SessionStart", "startup")
check("the same pid with another start time does not inherit the name",
      life.name("w") not in ("reviewer-1", "derived-label"), repr(life.name("w")))
life.close()

# --- the id changes that do not change the process -----------------------------

life = Life()
life.start("w", "s-1")
life.fire("s-1", "SessionStart")
life.agent_name("set", "s-1", "reviewer-1")
life.fire("s-1", "UserPromptSubmit")
life.fire("s-1", "SessionStart", "compact")
check("compaction (same id) keeps the name", life.name("w") == "reviewer-1", repr(life.name("w")))
life.close()

life = Life()
life.start("w", "s-1")
life.fire("s-1", "SessionStart")
life.agent_name("set", "s-1", "reviewer-1")
life.real["w"].kill()
life.real["w"].wait()
life.path("w").unlink()
life.start("w2", "s-1")                                       # resume: new process, same id
life.fire("s-1", "SessionStart", "resume")
check("resume (same id, new process) keeps the name",
      life.name("w2") == "reviewer-1", repr(life.name("w2")))
life.close()

# --- resume, then /clear in the resumed process ----------------------------------

life = Life()
life.start("w", "s-1")
life.fire("s-1", "SessionStart")
life.agent_name("set", "s-1", "reviewer-1")
life.fire("s-1", "UserPromptSubmit")
life.real["w"].kill()
life.real["w"].wait()
life.path("w").unlink()
life.start("w2", "s-1")
life.fire("s-1", "SessionStart", "resume")
life.clear("w2", "s-2")
life.fire("s-2", "SessionStart", "clear")
check("the first /clear after a resume keeps the name",
      life.name("w2") == "reviewer-1", repr(life.name("w2")))
life.close()

# --- a fork is another session, beside its parent -------------------------------

life = Life()
life.start("parent", "s-1")
life.fire("s-1", "SessionStart")
life.agent_name("set", "s-1", "reviewer-1")
life.fire("s-1", "UserPromptSubmit")
life.start("fork", "s-fork")
life.fire("s-fork", "SessionStart", "fork")
check("a fork (new process, new id) does not take its parent's name",
      life.name("fork") != "reviewer-1" and life.name("parent") == "reviewer-1",
      f"fork {life.name('fork')!r}, parent {life.name('parent')!r}")
life.close()


print()
if failures:
    print(f"{len(failures)} failing: " + ", ".join(failures))
    raise SystemExit(1)
print("all passing")
