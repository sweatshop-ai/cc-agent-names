#!/usr/bin/env python3
"""The SessionStart hook calls pick() in process: what the picker says reaches the
session, and a picker that fails never blocks it.

Run: python3 tests/test_adapters.py
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "session_start_name.py"

failures = []


def check(label, condition, detail=""):
    print(f"{'ok  ' if condition else 'FAIL'} {label}{'' if condition else '  -- ' + detail}")
    if not condition:
        failures.append(label)


for var in ("CAN_NAMES", "CAN_BLOCKLIST", "CAN_AREAS", "CAN_NAME", "CAN_SEED"):
    os.environ.pop(var, None)

BREAK = tempfile.TemporaryDirectory()
Path(BREAK.name, "sitecustomize.py").write_text(
    "import importlib.abc, importlib.util, sys\n"
    "class Wrap(importlib.abc.MetaPathFinder):\n"
    "    def find_spec(self, name, path, target=None):\n"
    "        if name != 'pick_name':\n"
    "            return None\n"
    "        sys.meta_path.remove(self)\n"
    "        spec = importlib.util.find_spec(name)\n"
    "        load = spec.loader.exec_module\n"
    "        def exec_module(module):\n"
    "            load(module)\n"
    "            def broken(*a, **k):\n"
    "                raise RuntimeError('the picker broke')\n"
    "            module.pick = broken\n"
    "        spec.loader.exec_module = exec_module\n"
    "        return spec\n"
    "sys.meta_path.insert(0, Wrap())\n")


def sleeper():
    proc = subprocess.Popen(["sleep", "60"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    stat = Path(f"/proc/{proc.pid}/stat").read_text()
    return proc, stat[stat.rindex(")") + 2:].split()[19]


def peer(cfg, proc, start, sid, name, source):
    path = cfg / "sessions" / f"{proc.pid}.json"
    path.write_text(json.dumps({"pid": proc.pid, "sessionId": sid, "cwd": "/tmp/proj",
                                "kind": "interactive", "name": name, "nameSource": source,
                                "procStart": start}))
    return path


def run_hook(env_extra, other_holder=None, broken=False, reserved=None, named=None, assigned=None,
             residents=None, source="user"):
    """Run the hook for a derived-label session; returns (rc, stdout, name in its peer file)."""
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "cfg"
        (cfg / "agent-names").mkdir(parents=True)
        (cfg / "sessions").mkdir()
        (cfg / "agent-names" / "names.txt").write_text("Anna\nBea\nCleo\n")
        if reserved:      # a session that is starting has reserved the name; no record yet
            (cfg / "agent-names" / "reservations.json").write_text(json.dumps(
                {reserved: {"at": time.time(), "sid": "s-starting"}}))
        if residents:
            (cfg / "agent-names" / "residents.txt").write_text(residents)
        if assigned:
            (cfg / "agent-names" / "sessions.json").write_text(json.dumps(
                {"s-h": {"name": assigned, "assigned": True}}))
        procs = []
        try:
            mine, start = sleeper()
            procs.append(mine)
            path = (peer(cfg, mine, start, "s-h", named, source) if named
                    else peer(cfg, mine, start, "s-h", "derived-label", "derived"))
            if other_holder:
                other, ostart = sleeper()
                procs.append(other)
                (cfg / "sessions" / f"{other.pid}.json").write_text(json.dumps(
                    {"pid": other.pid, "sessionId": "s-other", "cwd": "/tmp/else",
                     "kind": "interactive", "name": other_holder, "nameSource": "user",
                     "procStart": ostart}))
            env = dict(os.environ, CLAUDE_CONFIG_DIR=str(cfg), HOME=tmp, **env_extra)
            if broken:
                env["PYTHONPATH"] = BREAK.name
            out = subprocess.run([sys.executable, str(HOOK)], capture_output=True, text=True,
                                 timeout=30, env=env, input=json.dumps(
                                     {"session_id": "s-h", "hook_event_name": "SessionStart",
                                      "cwd": "/tmp/proj"}))
            return out.returncode, out.stdout, json.loads(path.read_text())["name"]
        finally:
            for proc in procs:
                proc.kill()
                proc.wait()


rc, stdout, name = run_hook({"CAN_NAME": "James"}, other_holder="James")
context = json.loads(stdout)["hookSpecificOutput"]["additionalContext"] if stdout.strip() else ""
check("a resident's clash with a live session reaches the session's context",
      rc == 0 and name == "James" and "James is held by a live session" in context,
      f"{rc} {name!r} {stdout!r}")
rc, stdout, name = run_hook({"CAN_NAME": "James"})
context = json.loads(stdout)["hookSpecificOutput"]["additionalContext"] if stdout.strip() else ""
check("and a resident nobody else holds is told its name with no warning",
      name == "James" and "Your name in this session is James" in context
      and "held by" not in context, f"{name!r} {stdout!r}")

rc, stdout, name = run_hook({"CAN_NAME": "James"}, reserved="James")
context = json.loads(stdout)["hookSpecificOutput"]["additionalContext"] if stdout.strip() else ""
check("a resident's clash with a reservation made before the record exists reaches the context",
      rc == 0 and name == "James" and "James is reserved by a session that is starting" in context,
      f"{rc} {name!r} {stdout!r}")

# the shell wrapper named the resident at launch and discarded the picker's words
rc, stdout, name = run_hook({"CAN_NAME": "James"}, reserved="James", named="James")
context = json.loads(stdout)["hookSpecificOutput"]["additionalContext"] if stdout.strip() else ""
check("a resident the wrapper already named still hears the reservation clash",
      name == "James" and "James is reserved by a session that is starting" in context,
      f"{name!r} {stdout!r}")

# an old assignment that became a resident's name does not stop CAN_NAME from applying
rc, stdout, name = run_hook({"CAN_NAME": "Bob"}, named="Alice", assigned="Alice", residents="Alice\n",
                              source="derived")
check("CAN_NAME is applied over an old assignment that is now a resident's name",
      name == "Bob", f"{name!r} {stdout!r}")

rc, stdout, name = run_hook({}, broken=True)
check("a picker that raises does not block the session: exit 0, no output, label kept",
      rc == 0 and stdout.strip() == "" and name == "derived-label", f"{rc} {stdout!r} {name!r}")
rc, stdout, name = run_hook({})
check("and the same session is named once the picker works",
      rc == 0 and name in ("Anna", "Bea", "Cleo"), f"{rc} {name!r}")

# agent-name get: the caller's CAN_NAME is not the queried session's
with tempfile.TemporaryDirectory() as tmp:
    cfg = Path(tmp) / "cfg"
    (cfg / "agent-names").mkdir(parents=True)
    (cfg / "agent-names" / "blocklist.txt").write_text("Anna\n")
    (cfg / "agent-names" / "residents.txt").write_text("Anna\n")
    (cfg / "agent-names" / "sessions.json").write_text(json.dumps({"s-x": {"name": "Anna"}}))
    env = dict(os.environ, CLAUDE_CONFIG_DIR=str(cfg), HOME=tmp, CAN_NAME="Anna")
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "agent_name.py"), "get", "s-x"],
                         capture_output=True, text=True, timeout=30, env=env)
    check("agent-name get never reports a blocked name, whatever the caller's CAN_NAME",
          out.stdout.strip() == "", f"{out.stdout!r} {out.stderr!r}")

# agent-name refuses a resident's name
with tempfile.TemporaryDirectory() as tmp:
    cfg = Path(tmp) / "cfg"
    (cfg / "agent-names").mkdir(parents=True)
    (cfg / "agent-names" / "residents.txt").write_text("James\n")
    env = dict(os.environ, CLAUDE_CONFIG_DIR=str(cfg), HOME=tmp)
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "agent_name.py"), "set", "s-x", "James"],
                         capture_output=True, text=True, timeout=30, env=env)
    check("agent-name set refuses a resident's name",
          out.returncode == 1 and "resident" in out.stderr, f"{out.returncode} {out.stderr!r}")

# agent-name honours CAN_BLOCKLIST, as the picker does
with tempfile.TemporaryDirectory() as tmp:
    cfg = Path(tmp) / "cfg"
    (cfg / "agent-names").mkdir(parents=True)
    other = Path(tmp) / "elsewhere.txt"
    other.write_text("Bea\n")
    env = dict(os.environ, CLAUDE_CONFIG_DIR=str(cfg), HOME=tmp, CAN_BLOCKLIST=str(other))
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "agent_name.py"), "set", "s-x", "Bea"],
                         capture_output=True, text=True, timeout=30, env=env)
    check("agent-name set refuses a name on the blocklist CAN_BLOCKLIST names",
          out.returncode == 1 and "blocklist" in out.stderr, f"{out.returncode} {out.stderr!r}")

if failures:
    print(f"\n{len(failures)} failing")
    sys.exit(1)
print("\nall passing")
