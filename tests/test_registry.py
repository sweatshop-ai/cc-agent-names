#!/usr/bin/env python3
"""The session registry, read against a throwaway config dir and fake processes.

Run: python3 tests/test_registry.py

Every case builds its own CLAUDE_CONFIG_DIR with peer files in `sessions/`,
and its own table of processes (see fake_processes), so liveness is decided by
what the test wrote and never by what happens to be running on the machine.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import fake_processes  # noqa: E402
import registry  # noqa: E402

failures = []

PTS = fake_processes.PTS


def check(label, condition, detail=""):
    print(f"{'ok  ' if condition else 'FAIL'} {label}{'' if condition else '  -- ' + detail}")
    if not condition:
        failures.append(label)


class World:
    """A config dir and a process table, both empty until a test fills them."""

    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.cfg = base / "claude"
        self.proc = base / "proc"
        (self.cfg / "sessions").mkdir(parents=True)
        fake_processes.world(self.proc)

    def process(self, pid, start=1000, state="S", tty=PTS, ppid=1):
        fake_processes.add(self.proc, pid, start, state, tty, ppid)

    def peer(self, pid, sid, start=1000, **over):
        rec = {"pid": pid, "sessionId": sid, "cwd": "/tmp/project",
               "procStart": str(start), "kind": "interactive", "entrypoint": "cli",
               "name": "Petra"}
        rec.update(over)
        (self.cfg / "sessions" / f"{pid}.json").write_text(json.dumps(rec))
        return rec

    def live_ids(self):
        return sorted(r["sessionId"] for r in registry.live(cfg=self.cfg, proc=self.proc))

    def close(self):
        self._tmp.cleanup()


# --- liveness -----------------------------------------------------------------

w = World()
w.process(100, start=5000)
w.peer(100, "s-live", start=5000)
w.process(200, start=7777)
w.peer(200, "s-reused", start=5000)            # pid 200 now belongs to someone else
w.peer(300, "s-gone")                          # no process at all
check("live() keeps a session whose pid and start time match, and drops a reused or gone pid",
      w.live_ids() == ["s-live"], repr(w.live_ids()))
w.close()

w = World()
w.process(100, tty=0)
w.peer(100, "s-orphan")                                   # window closed on it
w.process(200, tty=0)
w.peer(200, "s-routine", entrypoint="sdk-cli")            # never had a terminal
check("a terminal session that lost its terminal is not live; a headless one is",
      w.live_ids() == ["s-routine"], repr(w.live_ids()))
w.close()

w = World()
w.process(100, state="Z")
w.peer(100, "s-zombie")
w.process(200, state="T")
w.peer(200, "s-suspended")                                # Ctrl-Z in an open window
w.process(300)
w.peer(300, "s-no-start", procStart=None)
check("a zombie is not live, a suspended session is, and a record without procStart is not",
      w.live_ids() == ["s-suspended"], repr(w.live_ids()))
w.close()

# --- lookups ------------------------------------------------------------------

w = World()
w.peer(100, "s-resumed", name="Old")                     # the window before the resume
w.process(200)
w.peer(200, "s-resumed", name="New")                     # the resume, live
w.peer(300, "s-stale", name="Ghost")
hit = registry.by_sid("s-resumed", cfg=w.cfg, proc=w.proc)
check("by_sid prefers the live record when a stale file shares the session id",
      hit and hit["name"] == "New" and hit["path"].endswith("200.json"), repr(hit))
hit = registry.by_sid("s-stale", cfg=w.cfg, proc=w.proc)
check("by_sid still finds a record that is not live",
      hit and hit["name"] == "Ghost", repr(hit))
check("by_sid answers None for an unknown session",
      registry.by_sid("s-nobody", cfg=w.cfg, proc=w.proc) is None)
hit = registry.by_pid(300, cfg=w.cfg)
check("by_pid reads the peer file named after the pid",
      hit and hit["sessionId"] == "s-stale", repr(hit))
check("by_pid answers None when there is no such file",
      registry.by_pid(999, cfg=w.cfg) is None)
w.close()

w = World()
w.process(100)
w.peer(100, "s-mine")
w.process(400, ppid=100)                                  # the shell Claude started
w.process(500, ppid=400)                                  # this script
hit = registry.own(pid=500, cfg=w.cfg, proc=w.proc)
check("own() walks up the parents to the session this runs under",
      hit and hit["sessionId"] == "s-mine", repr(hit))
w.process(600, ppid=1)
check("own() answers None outside any session",
      registry.own(pid=600, cfg=w.cfg, proc=w.proc, env={}) is None)
hit = registry.own(pid=600, cfg=w.cfg, proc=w.proc, env={"CLAUDE_CODE_SESSION_ID": "s-mine"})
check("own() falls back to CLAUDE_CODE_SESSION_ID when the parents do not say",
      hit and hit["sessionId"] == "s-mine", repr(hit))
w.close()

# --- transcripts --------------------------------------------------------------

w = World()
here = w.cfg / "projects" / "-home-u--claude-my-skills"          # dots become dashes too
here.mkdir(parents=True)
(here / "s-here.jsonl").write_text("{}\n")
moved = w.cfg / "projects" / "-home-u-elsewhere"
moved.mkdir(parents=True)
(moved / "s-moved.jsonl").write_text("{}\n")
got = registry.transcript_of({"sessionId": "s-here", "cwd": "/home/u/.claude/my-skills"}, cfg=w.cfg)
check("transcript_of finds the transcript under the encoded cwd",
      got == here / "s-here.jsonl", repr(got))
got = registry.transcript_of({"sessionId": "s-moved", "cwd": "/home/u/now-here"}, cfg=w.cfg)
check("transcript_of finds a session whose cwd changed since it started",
      got == moved / "s-moved.jsonl", repr(got))
check("transcript_of answers None when there is none",
      registry.transcript_of({"sessionId": "s-none", "cwd": "/x"}, cfg=w.cfg) is None)
w.close()

# --- the CLI, against real processes ------------------------------------------

w = World()
child = subprocess.Popen(["sleep", "30"])
try:
    start = registry.process(child.pid)["start"]
    w.peer(child.pid, "s-child", start=start, entrypoint="sdk-cli")
    w.peer(child.pid + 100000, "s-dead")
    env = dict(os.environ, CLAUDE_CONFIG_DIR=str(w.cfg))
    cli = [sys.executable, str(ROOT / "scripts" / "registry.py")]
    out = subprocess.run(cli + ["live"], capture_output=True, text=True, env=env)
    ids = [json.loads(ln)["sessionId"] for ln in out.stdout.splitlines()]
    check("registry.py live prints one JSON record per live session",
          out.returncode == 0 and ids == ["s-child"], repr((out.returncode, ids, out.stderr)))
    out = subprocess.run(cli + ["by-sid", "s-dead"], capture_output=True, text=True, env=env)
    check("registry.py by-sid prints the record",
          out.returncode == 0 and json.loads(out.stdout)["sessionId"] == "s-dead", repr(out))
    out = subprocess.run(cli + ["by-pid", str(child.pid)], capture_output=True, text=True, env=env)
    check("registry.py by-pid prints the record",
          out.returncode == 0 and json.loads(out.stdout)["sessionId"] == "s-child", repr(out))
    out = subprocess.run(cli + ["by-sid", "s-nobody"], capture_output=True, text=True, env=env)
    check("registry.py exits 1 with nothing on stdout when there is no such session",
          out.returncode == 1 and out.stdout == "", repr(out))
finally:
    child.kill()
    child.wait()
w.close()


# --- the process interface ------------------------------------------------------

# The /proc reader itself, so here (and only here) a stat line is written.
with tempfile.TemporaryDirectory() as tmp:
    proc = Path(tmp)
    for pid, line in ((100, "100 (claude (x) y) T 50 0 0 34820 " + "0 " * 14 + "5000 0"),
                      (300, "300 (short) S 1 0")):
        (proc / str(pid)).mkdir()
        (proc / str(pid) / "stat").write_text(line + "\n")
    info = registry.process(100, proc=proc)
    check("process() reports state, parent, start time and terminal",
          info == {"pid": 100, "state": "T", "ppid": 50, "tty": 34820, "start": "5000"}, repr(info))
    check("process() answers None for a pid with no /proc entry, or a garbled pid",
          registry.process(999, proc=proc) is None and registry.process("x", proc=proc) is None)
    check("process() answers None for a stat line too short to hold a start time",
          registry.process(300, proc=proc) is None)
    check("a tree the caller names is never swapped for the system's own processes",
          registry.process(os.getpid(), proc=proc) is None)

real_exists = Path.exists


def denied(self, *a, **k):
    if str(self).endswith("self/stat"):
        raise PermissionError(13, "denied", str(self))
    return real_exists(self, *a, **k)


Path.exists = denied
try:
    answer = registry.has_proc()
except OSError as err:
    answer = err
finally:
    Path.exists = real_exists
check("a /proc that refuses a look is no /proc, not a crash", answer is False, repr(answer))

w = World()
w.process(1, ppid=0)
w.process(10, ppid=1)
w.process(20, ppid=10)
w.process(30, ppid=20)
check("ancestors() lists the parents, nearest first, ending at pid 1",
      registry.ancestors(30, proc=w.proc) == [20, 10, 1], repr(registry.ancestors(30, proc=w.proc)))
check("ancestors() of pid 1 and of a pid that is gone are empty",
      registry.ancestors(1, proc=w.proc) == [] and registry.ancestors(77, proc=w.proc) == [])
w.process(40, ppid=99)                                    # the parent has no /proc entry
check("ancestors() stops at a parent that is gone",
      registry.ancestors(40, proc=w.proc) == [], repr(registry.ancestors(40, proc=w.proc)))
w.process(50, ppid=60)
w.process(60, ppid=50)                                    # a loop
check("ancestors() ends on a loop",
      registry.ancestors(50, proc=w.proc) == [60], repr(registry.ancestors(50, proc=w.proc)))
w.close()

w = World()
w.process(100, start=5000)
w.peer(100, "s-claude", start=5000)
codex = {"pid": 100, "procStart": "5000", "sessionId": "s-codex", "cwd": "/tmp/p",
         "name": "Cora", "kind": "codex", "entrypoint": "codex"}
(w.cfg / "sessions" / "codex-100-s-codex.json").write_text(json.dumps(codex))
(w.cfg / "sessions" / "codex-1000-s-other.json").write_text(json.dumps(dict(codex, pid=1000)))
found = registry.sessions_of(100, cfg=w.cfg, proc=w.proc)
check("sessions_of() returns the Claude record and the Codex record under one pid, and no other pid's",
      [r["sessionId"] for r in found] == ["s-claude", "s-codex"], repr(found))
(w.cfg / "sessions" / "codex-100-s-liar.json").write_text(json.dumps(dict(codex, pid=7, sessionId="s-liar")))
(w.cfg / "sessions" / "codex-100-s-huge.json").write_text('{"pid": 1e400, "procStart": "1"}')
check("sessions_of() ignores a file whose record says another pid, and survives a pid that overflows",
      [r["sessionId"] for r in registry.sessions_of(100, cfg=w.cfg, proc=w.proc)] == ["s-claude", "s-codex"])
w.process(200, start=1)
w.peer(200, "s-stale", start=5000)                        # pid reused: not live
check("sessions_of() leaves out a record that is not live",
      registry.sessions_of(200, cfg=w.cfg, proc=w.proc) == [])
check("sessions_of() answers an empty list for a pid with no record or a garbled pid",
      registry.sessions_of(555, cfg=w.cfg, proc=w.proc) == []
      and registry.sessions_of("x", cfg=w.cfg, proc=w.proc) == [])
w.close()

# --- own(): one rule for Claude and Codex records ------------------------------
# A record belongs to a process when it is named for that pid, says that pid,
# and its procStart is the process's start time now. own() looks at the pid and
# then at each ancestor, pid 1 included, and stops at the first pid holding a
# matching record: one is the answer, several are ambiguous (own() says None,
# own_sessions() lists them).


def codex_rec(w, pid, sid, start=1000, name="Cora", **over):
    rec = {"pid": pid, "procStart": str(start), "sessionId": sid, "cwd": "/tmp/p",
           "name": name, "kind": "codex", "entrypoint": "codex"}
    rec.update(over)
    (w.cfg / "sessions" / f"codex-{pid}-{sid}.json").write_text(json.dumps(rec))
    return rec


w = World()
w.process(100, start=5000, tty=0)
codex_rec(w, 100, "s-codex", start=5000)
w.process(400, ppid=100)
w.process(500, ppid=400)
hit = registry.own(pid=500, cfg=w.cfg, proc=w.proc, env={})
check("own() finds a Codex session above the process",
      hit and hit["sessionId"] == "s-codex", repr(hit))

codex_rec(w, 100, "s-codex-2", start=5000, name="Dora")
check("own() with two Codex threads under one pid says None, never the newest",
      registry.own(pid=500, cfg=w.cfg, proc=w.proc, env={}) is None)
check("own_sessions() lists both",
      sorted(r["sessionId"] for r in registry.own_sessions(pid=500, cfg=w.cfg, proc=w.proc, env={}))
      == ["s-codex", "s-codex-2"])
hit = registry.own(pid=500, cfg=w.cfg, proc=w.proc, env={"CLAUDE_CODE_SESSION_ID": "s-codex"})
check("an ambiguous pid is not settled by the environment either",
      hit is None, repr(hit))
w.close()

w = World()
w.process(100, start=9999)                                 # pid 100 was reused
w.peer(100, "s-stale", start=5000)                         # leftover Claude file
w.process(500, ppid=100)
check("own() ignores a leftover Claude file on a reused pid",
      registry.own(pid=500, cfg=w.cfg, proc=w.proc, env={}) is None)
codex_rec(w, 100, "s-codex", start=9999)
hit = registry.own(pid=500, cfg=w.cfg, proc=w.proc, env={})
check("a stale Claude <pid>.json does not win over the live Codex record",
      hit and hit["sessionId"] == "s-codex", repr(hit))
check("by-start-time: sessions_of agrees",
      [r["sessionId"] for r in registry.sessions_of(100, cfg=w.cfg, proc=w.proc)] == ["s-codex"])
w.close()

w = World()
w.process(100, start=9999)
codex_rec(w, 100, "s-old", start=5000)                     # Codex record of the previous owner of pid 100
w.process(500, ppid=100)
check("own() ignores a Codex record whose start time differs",
      registry.own(pid=500, cfg=w.cfg, proc=w.proc, env={}) is None)
w.close()

w = World()
w.process(1, start=10, ppid=0)                             # a container: the session is pid 1
w.peer(1, "s-init", start=10)
w.process(500, ppid=1)
hit = registry.own(pid=500, cfg=w.cfg, proc=w.proc, env={})
check("own() reaches a session that is pid 1",
      hit and hit["sessionId"] == "s-init", repr(hit))
hit = registry.own(pid=1, cfg=w.cfg, proc=w.proc, env={})
check("own(pid=1) answers the session at pid 1",
      hit and hit["sessionId"] == "s-init", repr(hit))
w.close()

w = World()
w.process(100, start=5000)
w.peer(100, "s-gone", start=5000)
w.process(500, ppid=100)
path = w.cfg / "sessions" / "100.json"
real_read = Path.read_text


def vanishing(self, *a, **k):
    if self == path:
        path.unlink(missing_ok=True)                       # SessionEnd lands between listing and reading
    return real_read(self, *a, **k)


Path.read_text = vanishing
try:
    out = (registry.own(pid=500, cfg=w.cfg, proc=w.proc, env={}),
           registry.sessions_of(100, cfg=w.cfg, proc=w.proc),
           registry.live(cfg=w.cfg, proc=w.proc))
    ok = out[0] is None and out[1] == [] and out[2] == []
except Exception as exc:                                    # noqa: BLE001
    ok, out = False, repr(exc)
finally:
    Path.read_text = real_read
check("a record unlinked during the lookup is skipped, not an error", ok, repr(out))
w.close()

w = World()
w.process(100, start=5000)
w.peer(100, "s-claude", start=5000)
codex_rec(w, 100, "s-codex", start=5000)
w.process(500, ppid=100)
check("a Claude record and a Codex record under one pid are ambiguous too",
      registry.own(pid=500, cfg=w.cfg, proc=w.proc, env={}) is None
      and len(registry.own_sessions(pid=500, cfg=w.cfg, proc=w.proc, env={})) == 2)
w.close()

w = World()
w.process(600, start=1, ppid=1)
w.peer(100, "s-dead", start=5000)                          # its process is gone
check("the CLAUDE_CODE_SESSION_ID fallback does not answer with a dead record",
      registry.own(pid=600, cfg=w.cfg, proc=w.proc, env={"CLAUDE_CODE_SESSION_ID": "s-dead"}) is None)
w.close()

w = World()
w.process(100, start=1000)
w.peer(100, "s-parent", start=1000)
w.process(500, start=2001, ppid=100)
real_process = registry.process
reads = {"n": 0}


def reparented(pid, proc="/proc"):
    info = real_process(pid, proc)
    if info and info["pid"] == 500:
        reads["n"] += 1
        if reads["n"] > 1:
            info["ppid"] = 1                                # the parent exited while we looked; init adopted us
    return info


registry.process = reparented
try:
    got = registry.own(pid=500, cfg=w.cfg, proc=w.proc, env={})
finally:
    registry.process = real_process
check("a walk whose parent changed under it ends instead of answering for the old parent",
      got is None, repr(got))
w.close()

# --- no client reaches into the module ----------------------------------------------

import ast  # noqa: E402


def private_registry_use(source):
    """True when Python source reaches a private name of `registry`, however it is imported."""
    tree = ast.parse(source)
    aliases = {"registry"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            aliases |= {a.asname or a.name for a in node.names if a.name == "registry"}
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id in aliases and node.attr.startswith("_")
                and not node.attr.startswith("__")):
            return True
        if (isinstance(node, ast.ImportFrom) and node.module == "registry"
                and any(a.name.startswith("_") and not a.name.startswith("__") for a in node.names)):
            return True
    return False


check("the private-use guard sees an alias and a parenthesised import",
      private_registry_use("import registry as reg\nreg._stat(1)")
      and private_registry_use("from registry import (\n    live,\n    _read,\n)")
      and not private_registry_use("import registry\nregistry.live()"))
private_use = []
for path in sorted(ROOT.rglob("*.py")):
    rel = path.relative_to(ROOT)
    if rel.parts[0] in (".git", "tests") or path.name == "registry.py":
        continue
    try:
        if private_registry_use(path.read_text(encoding="utf-8")):
            private_use.append(str(rel))
    except (OSError, UnicodeDecodeError, SyntaxError):
        continue
check("no script outside registry.py uses a private name of registry",
      not private_use, repr(private_use))


print()
if failures:
    print(f"{len(failures)} failing: " + ", ".join(failures))
    raise SystemExit(1)
print("all passing")
