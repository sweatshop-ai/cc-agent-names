#!/usr/bin/env python3
"""Names you never want handed out -- a colleague's first name, say.

Run: python3 tests/test_blocklist.py

`~/.claude/agent-names/blocklist.txt` is subtracted from whichever pool is
active, bundled or your own. It governs every route a name takes: the random
pick, the overflow suffix, a remembered project name, a session's own name on
resume, and `agent-name set`. It never renames a session that is already
running.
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
PICK = ROOT / "scripts" / "pick_name.py"
HOOK = ROOT / "hooks" / "session_start_name.py"
AGENT_NAME = ROOT / "bin" / "agent-name"
BUNDLED = [ln.strip() for ln in (ROOT / "data" / "names.txt").read_text().splitlines()
           if ln.strip() and not ln.startswith("#")]

failures = []


def check(label, condition, detail=""):
    print(f"{'ok  ' if condition else 'FAIL'} {label}{'' if condition else '  -- ' + detail}")
    if not condition:
        failures.append(label)


class Cfg:
    """A private config dir, optionally with its own roster and blocklist."""

    def __init__(self, roster=None, blocked=None):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name)
        self.state = self.cfg / "agent-names"
        self.state.mkdir()
        (self.cfg / "sessions").mkdir()
        if roster is not None:
            (self.state / "names.txt").write_text("\n".join(roster) + "\n")
        if blocked is not None:
            (self.state / "blocklist.txt").write_text("\n".join(blocked) + "\n")
        self.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.cfg))
        for var in ("CAN_NAMES", "CAN_NAME", "CAN_BLOCKLIST", "CAN_AREAS", "CAN_SESSION", "CAN_CWD"):
            self.env.pop(var, None)
        self.cwd = os.path.realpath(self.tmp.name)

    def pick(self, sid="s-1"):
        env = dict(self.env, CAN_CWD=self.cwd, CAN_SESSION=sid)
        return subprocess.run([sys.executable, str(PICK)], env=env, capture_output=True,
                              text=True, timeout=30).stdout.strip()

    def write(self, name, data):
        (self.state / name).write_text(json.dumps(data))

    def agent_name(self, *args):
        return subprocess.run([str(AGENT_NAME), *args], env=self.env, capture_output=True,
                              text=True, timeout=30)

    def close(self):
        self.tmp.cleanup()


import threading  # noqa: E402


def live_peer(c, key, sid, name, kind="interactive", source=None):
    """A peer file for a real process, as Claude Code writes it."""
    proc = subprocess.Popen(["sleep", "300"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    start = registry.process(proc.pid)["start"]
    rec = {"pid": proc.pid, "sessionId": sid, "cwd": c.cwd, "kind": kind, "name": name,
           "procStart": start}
    if source:
        rec["nameSource"] = source
    path = c.cfg / "sessions" / f"{key}.json"
    path.write_text(json.dumps(rec))
    return proc, path


def fire(c, sid, event):
    return subprocess.run([sys.executable, str(HOOK)], env=c.env, capture_output=True, text=True,
                          timeout=30, input=json.dumps({"session_id": sid, "hook_event_name": event,
                                                        "cwd": c.cwd}))


# --- the pick never lands on a blocked name ----------------------------------

c = Cfg(roster=["Anna", "Bo", "Cy"], blocked=["Anna"])
picks = set()
for i in range(12):
    c.write("reservations.json", {})
    picks.add(c.pick(f"s-{i}"))
check("a blocked name is never picked", picks and "Anna" not in picks, repr(picks))
check("the other names still are", picks <= {"Bo", "Cy"} and picks, repr(picks))
c.close()

# --- it is subtracted from the bundled pool too ------------------------------

everyone_else = [n for n in BUNDLED if n != "Tomas"]
c = Cfg(blocked=everyone_else)
check("the blocklist applies to the bundled pool",
      c.pick() == "Tomas", "did not resolve to the one name left")
c.close()

# --- file syntax: case, comments, blank lines --------------------------------

c = Cfg(roster=["Anna", "Bo"], blocked=["# colleagues", "", "  anna  "])
check("matching is case-insensitive; # comments and blank lines are skipped",
      c.pick() == "Bo")
c.close()

c = Cfg(roster=["Anna", "Bo"])
check("no blocklist file is no blocking", c.pick() in ("Anna", "Bo"))
c.close()

# --- the overflow suffix ------------------------------------------------------
#
# More sessions than names appends -2 to a name from the pool. It must come from
# the filtered pool, or blocking Anna still produces Anna-2.

c = Cfg(roster=["Anna", "Bo"], blocked=["Anna"])
seen = set()
for i in range(10):
    c.write("reservations.json", {"Bo": {"at": time.time(), "sid": "someone-else"}})
    seen.add(c.pick(f"s-{i}"))
check("overflow never suffixes a blocked name", seen == {"Bo-2"}, repr(seen))
c.close()

# --- a name that is blocked after it was remembered --------------------------

c = Cfg(roster=["Anna", "Bo"], blocked=["Anna"])
c.write("projects.json", {c.cwd: {"name": "Anna", "last_used": int(time.time())}})
check("a project's remembered name that is now blocked is not resurrected",
      c.pick() == "Bo")
c.close()

for assigned in (False, True):
    c = Cfg(roster=["Anna", "Bo"], blocked=["Anna"])
    entry = {"name": "Anna", "last_used": int(time.time())}
    if assigned:
        entry["assigned"] = True
    c.write("sessions.json", {"s-old": entry})
    check(f"a resumed session's own name that is now blocked is not handed back "
          f"({'assigned' if assigned else 'picked'})", c.pick("s-old") == "Bo")
    c.close()

# --- agent-name set refuses a blocked name -----------------------------------

c = Cfg(roster=["Anna", "Bo"], blocked=["Anna"])
for name in ("Anna", "anna", "Anna-2"):
    out = c.agent_name("set", "s-x", name)
    check(f"agent-name set refuses {name!r}",
          out.returncode == 1 and out.stdout == "" and "blocklist" in out.stderr,
          repr((out.returncode, out.stdout, out.stderr)))
check("and remembers nothing for it", not (c.state / "sessions.json").exists())
out = c.agent_name("set", "s-x", "Bo")
check("an unblocked name is still accepted",
      out.returncode == 0 and out.stdout.strip() == "Bo", repr((out.returncode, out.stderr)))
c.close()

# --- a running session is never renamed --------------------------------------
#
# The hook treats "on the roster" as "a name we gave". A session already called
# Anna when Anna is blocked is still ours; it keeps the name until it ends.

c = Cfg(roster=["Anna", "Bo"], blocked=["Anna"])
proc, peer = live_peer(c, "4242", "s-live", "Anna", kind="bg")
fire(c, "s-live", "UserPromptSubmit")
check("a session already holding a name that is then blocked keeps it",
      json.loads(peer.read_text())["name"] == "Anna", peer.read_text())
proc.kill()
c.close()


# --- work areas and CAN_NAME respect the blocklist ---------------------------

def pick_in(c, sid, env_extra=None):
    env = dict(c.env, CAN_CWD=c.cwd, CAN_SESSION=sid, **(env_extra or {}))
    return subprocess.run([sys.executable, str(PICK)], env=env, capture_output=True,
                          text=True, timeout=30).stdout.strip()


def area_cfg(roster, blocked, pool=("Zed", "Yan", "Xu")):
    c = Cfg(roster=list(pool) + [n for n in roster if n not in pool], blocked=blocked)
    c.write("areas.json", {"areas": {"acme": {"paths": [c.cwd], "roster": roster}}})
    return c


c = area_cfg(["Anna", "Bo", "Cy"], ["Anna"])
got = [pick_in(c, f"s-{i}") for i in range(3)]
check("an area roster skips a blocked name", "Anna" not in got and got[:2] == ["Bo", "Cy"], repr(got))
check("a spent area roster grows by an unblocked name", got[2] not in ("", "Anna"), repr(got))
c.close()

c = area_cfg(["Anna", "Bo"], ["Anna"])
check("a blocked area name is not a suffixed overflow either",
      all(not pick_in(c, f"t-{i}").startswith("Anna") for i in range(6)))
c.close()

c = area_cfg(["Anna"], ["anna"])
check("a roster of only blocked names hands out none of them",
      pick_in(c, "s-a") not in ("Anna", "Anna-2"))
c.close()

c = Cfg(roster=["Bo"], blocked=["Anna"])
check("CAN_NAME naming a blocked name is refused: nothing handed out",
      pick_in(c, "s-r", {"CAN_NAME": "Anna"}) == "")
check("CAN_NAME naming a blocked overflow name is refused too",
      pick_in(c, "s-r2", {"CAN_NAME": "anna-2"}) == "")
check("CAN_NAME naming an unblocked name still holds",
      pick_in(c, "s-r3", {"CAN_NAME": "Bo"}) == "Bo")
c.close()

# --- the hook never announces a blocked CAN_NAME or assigned name -------------

def hook_out(c, sid, env_extra=None, peer_name="Anna"):
    proc, peer = live_peer(c, "5151", sid, peer_name)
    r = subprocess.run([sys.executable, str(HOOK)], env=dict(c.env, **(env_extra or {})),
                       capture_output=True, text=True, timeout=30,
                       input=json.dumps({"session_id": sid, "hook_event_name": "SessionStart",
                                         "cwd": c.cwd}))
    proc.kill()
    return r.stdout


c = Cfg(roster=["Anna", "Bo"], blocked=["Anna"])
check("the hook does not announce a blocked CAN_NAME",
      "Anna" not in hook_out(c, "s-h1", {"CAN_NAME": "Anna"}))
c.close()

c = Cfg(roster=["Anna", "Bo"], blocked=["Anna"])
c.write("sessions.json", {"s-h2": {"name": "Anna", "assigned": True, "last_used": int(time.time())}})
check("the hook does not announce a blocked assigned name", "Anna" not in hook_out(c, "s-h2"))
c.close()
# --- edges Codex found --------------------------------------------------------

c = Cfg(roster=["Anna"], blocked=["Anna"])
c.write("sessions.json", {"s-e1": {"name": "Zoe", "assigned": True, "last_used": int(time.time())}})
check("an assigned name survives a pool that is entirely blocked", c.pick("s-e1") == "Zoe")
c.close()

c = Cfg(roster=["Anna", "Bo"], blocked=["Anna"])
c.write("sessions.json", {"s-e2": {"name": "Anna", "last_used": int(time.time())}})
check("agent-name get does not promise a blocked remembered name",
      c.agent_name("get", "s-e2").stdout.strip() == "")
(c.state / "blocklist.txt").write_bytes("Bo\n".encode("utf-16"))
out = c.agent_name("set", "s-e3", "Zed")
check("a blocklist in a foreign encoding blocks nothing and crashes nothing",
      out.returncode == 0 and out.stdout.strip() == "Zed", repr((out.returncode, out.stderr[-200:])))
c.close()

c = Cfg(roster=["Anna"], blocked=["anna-2"])
c.write("reservations.json", {"Anna": {"at": time.time(), "sid": "x"}})
check("the overflow suffix skips an explicitly blocked name", c.pick("s-o9") == "Anna-3")
c.close()

# --- a running session keeps its name when the blocklist changes (#14) -------
#
# The rule: a session whose live peer record already holds a name is left
# alone, blocked or not. Only a session without one is named, and never with a
# blocked name. Three paths used to break it.

import threading  # noqa: E402


# 1. A job Claude Code relabels after its name was blocked gets its name back.
c = Cfg(roster=["Anna", "Bo"], blocked=["Anna"])
proc, peer = live_peer(c, "r1", "s-r1", "fix the login page", kind="bg")
rec1 = json.loads(peer.read_text())
c.write("sessions.json", {"s-r1": {"name": "Anna", "last_used": int(time.time()),
                                   "pid": rec1["pid"], "procStart": rec1["procStart"]}})
fire(c, "s-r1", "UserPromptSubmit")
check("a relabelled running job gets its blocked name back, not a new one",
      json.loads(peer.read_text())["name"] == "Anna", peer.read_text())
proc.kill()
c.close()

# 2. A resumed session's dead peer file is never written to or announced.
c = Cfg(roster=["Anna", "Bo"], blocked=["Anna"])
dead = subprocess.Popen(["true"])
dead.wait()
stale = c.cfg / "sessions" / f"{dead.pid}.json"
stale.write_text(json.dumps({"pid": dead.pid, "sessionId": "s-r2", "cwd": c.cwd,
                             "kind": "interactive", "name": "old-label", "nameSource": "derived",
                             "procStart": "1"}))
before = stale.read_text()
out = fire(c, "s-r2", "SessionStart")
check("a resumed session's dead peer file is left as it was", stale.read_text() == before,
      stale.read_text())
check("and nothing is announced to it", out.stdout.strip() == "", out.stdout)
c.close()

# 2b. The live file of a resumed session appears after its dead one: the name
# goes to the live one, and a blocked roster name on the dead one is no reason
# to skip it.
c = Cfg(roster=["Anna", "Bo"], blocked=["Anna"])
dead = subprocess.Popen(["true"])
dead.wait()
(c.cfg / "sessions" / f"{dead.pid}.json").write_text(json.dumps(
    {"pid": dead.pid, "sessionId": "s-r3", "cwd": c.cwd, "kind": "interactive",
     "name": "Anna", "procStart": "1"}))
box = {}


def late():
    time.sleep(1)
    box["proc"], box["peer"] = live_peer(c, "late", "s-r3", "new-label", source="derived")


t = threading.Thread(target=late)
t.start()
fire(c, "s-r3", "SessionStart")
t.join()
check("a resumed session whose live file comes late is named there, not skipped",
      json.loads(box["peer"].read_text())["name"] == "Bo", box["peer"].read_text())
box["proc"].kill()
c.close()

# 1b. A resumed session (same id, a new process) is not running on the name its
# id was given by an earlier run: if SessionStart missed it, it is named afresh.
c = Cfg(roster=["Anna", "Bo"], blocked=["Anna"])
c.write("sessions.json", {"s-r5": {"name": "Anna", "last_used": int(time.time()),
                                   "pid": 1, "procStart": "1"}})
proc, peer = live_peer(c, "r5", "s-r5", "new-label", source="derived")
fire(c, "s-r5", "UserPromptSubmit")
check("a resumed session is never handed back a blocked name",
      json.loads(peer.read_text())["name"] == "Bo", peer.read_text())
proc.kill()
c.close()

# 1c. A live session on a picked name blocked since is left alone at SessionStart
# too (compaction, /clear), not only at a prompt.
c = Cfg(roster=["Anna", "Bo"], blocked=["Anna"])
proc, peer = live_peer(c, "r6", "s-r6", "Anna")
out = fire(c, "s-r6", "SessionStart")
check("a live session on a blocked picked name keeps it at SessionStart",
      json.loads(peer.read_text())["name"] == "Anna" and out.stdout.strip() == "",
      peer.read_text() + out.stdout)
proc.kill()
c.close()

# 1d. /clear: the same process under a new id, its name reset to a label. The
# name it holds is still its own, so it comes back even though blocked since.
c = Cfg(roster=["Anna", "Bo"], blocked=["Anna"])
proc, peer = live_peer(c, "r7", "s-r7b", "cleared-label", source="derived")
rec7 = json.loads(peer.read_text())
c.write("sessions.json", {"s-r7a": {"name": "Anna", "last_used": int(time.time()),
                                    "pid": rec7["pid"], "procStart": rec7["procStart"]}})
fire(c, "s-r7b", "SessionStart")
check("a /clear keeps a name that is blocked since",
      json.loads(peer.read_text())["name"] == "Anna", peer.read_text())
proc.kill()
c.close()

# 3. Blocking an off-roster name set with `agent-name set` leaves the running
# session on it.
c = Cfg(roster=["Anna", "Bo"], blocked=["Zed"])
c.write("sessions.json", {"s-r4": {"name": "Zed", "assigned": True, "last_used": int(time.time())}})
proc, peer = live_peer(c, "r4", "s-r4", "Zed")
out = fire(c, "s-r4", "UserPromptSubmit")
check("a running session on a blocked off-roster assigned name keeps it",
      json.loads(peer.read_text())["name"] == "Zed", peer.read_text())
check("and is not told the blocked name", "Zed" not in out.stdout, out.stdout)
proc.kill()
c.close()

print()
if failures:
    print(f"{len(failures)} failing: " + ", ".join(failures))
    raise SystemExit(1)
print("all passing")
