#!/usr/bin/env python3
"""needs_name: the one rule for "is this session's name Claude Code's, not a person's".

Run: python3 tests/test_needs_name.py

The three paths of ticket 14 (hook, picker, status line) are covered in
test_blocklist.py and pass through the same function. Here: the function on its
own, and the paths ticket 14 left out of adopt_all.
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
import naming  # noqa: E402

ADOPT = ROOT / "scripts" / "adopt_all.py"
failures = []


def check(label, condition, detail=""):
    print(f"{'ok  ' if condition else 'FAIL'} {label}{'' if condition else '  -- ' + detail}")
    if not condition:
        failures.append(label)


for var in ("CAN_NAMES", "CAN_BLOCKLIST", "CAN_AREAS", "CAN_NAME", "CAN_SEED"):
    os.environ.pop(var, None)


def world(roster, blocked=()):
    tmp = tempfile.TemporaryDirectory()
    cfg = Path(tmp.name) / "cfg"
    (cfg / "agent-names").mkdir(parents=True)
    (cfg / "sessions").mkdir()
    (cfg / "agent-names" / "names.txt").write_text("\n".join(roster) + "\n")
    if blocked:
        (cfg / "agent-names" / "blocklist.txt").write_text("\n".join(blocked) + "\n")
    return tmp, cfg


tmp, cfg = world(["Anna", "Bo", "Cy"], blocked=["Anna"])
policy = naming.Policy.load(cfg)


def rec(name, source=None):
    r = {"name": name}
    if source:
        r["nameSource"] = source
    return r


need = lambda r, **kw: naming.needs_name(r, policy, **kw)  # noqa: E731
check("a name set with /rename is never replaced, even with an assigned one",
      not need(rec("x", "user")) and not need(rec("x", "user"), assigned="Bo"))
check("a derived, auto or collision label is replaced",
      all(need(rec("swift-fox", s)) for s in ("derived", "auto", "collision")))
check("a roster name, and a suffix off it, is kept",
      not need(rec("Bo")) and not need(rec("Bo-2")))
check("a stranger's name on a job (no nameSource) is replaced", need(rec("fix the login page")))
check("CAN_NAME and an assigned name decide: any other name gives way, that one stays",
      need(rec("Bo"), fixed="Cy") and not need(rec("Cy"), fixed="Cy")
      and need(rec("Bo"), assigned="Cy") and not need(rec("Cy"), assigned="Cy"))
check("an established name that is blocked since is kept, running or not",
      not need(rec("Anna")) and not need(rec("Anna"), running=True))
check("a blocked machine label is replaced, unless the process already holds it",
      need(rec("Anna", "derived")) and not need(rec("Anna", "derived"), running=True))
check("running keeps nothing else: a relabelled job is replaced",
      need(rec("fix the login page"), running=True))
tmp.cleanup()


# --- adopt_all: the paths ticket 14 left out ----------------------------------

def job(cfg, sid, name, source=None):
    proc = subprocess.Popen(["sleep", "120"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    stat = Path(f"/proc/{proc.pid}/stat").read_text()
    r = {"pid": proc.pid, "sessionId": sid, "cwd": "/tmp/proj", "kind": "bg", "name": name,
         "procStart": stat[stat.rindex(")") + 2:].split()[19]}
    if source:
        r["nameSource"] = source
    path = cfg / "sessions" / f"{proc.pid}.json"
    path.write_text(json.dumps(r))
    return proc, path, r


def adopt(tmp_root, cfg):
    env = dict(os.environ, CLAUDE_CONFIG_DIR=str(cfg), HOME=str(tmp_root))
    return subprocess.run([sys.executable, str(ADOPT)], env=env, capture_output=True, text=True, timeout=60)


# A running job that Claude Code relabelled gets the blocked name it held back.
tmp, cfg = world(["Anna", "Bo"], blocked=["Anna"])
proc, path, r = job(cfg, "s-1", "fix the login page")
(cfg / "agent-names" / "sessions.json").write_text(json.dumps({"s-1": {
    "name": "Anna", "last_used": int(time.time()), "pid": r["pid"], "procStart": r["procStart"]}}))
out = adopt(tmp.name, cfg)
check("adopt_all gives a relabelled running job the blocked name it held, not a new one",
      json.loads(path.read_text())["name"] == "Anna", out.stdout + out.stderr)
proc.kill(); proc.wait(); tmp.cleanup()

# The same label on a process we never named is a stranger's: named afresh.
tmp, cfg = world(["Anna", "Bo"], blocked=["Anna"])
proc, path, r = job(cfg, "s-2", "fix the login page")
out = adopt(tmp.name, cfg)
check("adopt_all names a job it never named, and never with a blocked name",
      json.loads(path.read_text())["name"] == "Bo", out.stdout + out.stderr)
proc.kill(); proc.wait(); tmp.cleanup()

# A job whose label equals a blocklist entry is an established name: left alone.
tmp, cfg = world(["Anna", "Bo"], blocked=["Anna"])
proc, path, r = job(cfg, "s-3", "Anna")
out = adopt(tmp.name, cfg)
check("adopt_all leaves a job labelled with a blocklist entry alone",
      json.loads(path.read_text())["name"] == "Anna" and "left alone 1" in out.stdout,
      out.stdout + out.stderr)
proc.kill(); proc.wait(); tmp.cleanup()

print()
if failures:
    print(f"{len(failures)} failing: " + ", ".join(failures))
    raise SystemExit(1)
print("all passing")
