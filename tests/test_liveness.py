#!/usr/bin/env python3
"""Liveness where there is no /proc (macOS): issue #1.

Run: python3 tests/test_liveness.py

/proc is made absent inside this process, so the verdict is the same on Linux
and on macOS. `procStart` is written the way Claude Code writes it off /proc:
the trimmed output of `LC_ALL=C TZ=UTC ps -o lstart= -p <pid>`.
"""
import json
import os
import pty
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
for var in ("CAN_NAME", "CAN_SESSION", "CAN_CWD", "CAN_PID", "CAN_PROCSTART"):
    os.environ.pop(var, None)

import claude_session  # noqa: E402
import naming  # noqa: E402
import registry  # noqa: E402

failures = []


def check(label, condition, detail=""):
    print(f"{'ok  ' if condition else 'FAIL'} {label}{'' if condition else '  -- ' + detail}")
    if not condition:
        failures.append(label)


def hide_proc():
    """Every Path read of /proc behaves as on a system that has none."""
    def under_proc(path):
        return str(path) == "/proc" or str(path).startswith("/proc/")

    for method, absent in (("exists", False), ("is_dir", False), ("read_text", None),
                           ("iterdir", None)):
        real = getattr(Path, method)

        def hidden(self, *a, _real=real, _absent=absent, **k):
            if not under_proc(self):
                return _real(self, *a, **k)
            if _absent is None:
                raise FileNotFoundError(2, "no /proc here", str(self))
            return _absent
        setattr(Path, method, hidden)


def lstart(pid):
    out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True,
                         env=dict(os.environ, LC_ALL="C", TZ="UTC"), check=True)
    return out.stdout.strip()


hide_proc()
tmp = tempfile.TemporaryDirectory()
cfg = Path(tmp.name) / "cfg"
os.environ["CLAUDE_CONFIG_DIR"] = str(cfg)
(cfg / "sessions").mkdir(parents=True)
(cfg / "agent-names").mkdir()
(cfg / "agent-names" / "names.txt").write_text("Anna\n")
children = []


def start(sid, **over):
    proc = subprocess.Popen(["sleep", "300"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    children.append(proc)
    rec = {"pid": proc.pid, "sessionId": sid, "cwd": tmp.name, "kind": "interactive",
           "name": "derived-label", "nameSource": "derived", "procStart": lstart(proc.pid), **over}
    path = cfg / "sessions" / f"{proc.pid}.json"
    path.write_text(json.dumps(rec))
    return proc, path, rec


try:
    settings = naming.Settings.from_env({"CLAUDE_CONFIG_DIR": str(cfg)})
    first, first_path, first_rec = start("s-1")
    claude_session.name_session(first_path, first_rec, settings)
    # The state more than RESERVE_TTL later: no reservation, only the peer file.
    (cfg / "agent-names" / "reservations.json").unlink(missing_ok=True)
    second, second_path, second_rec = start("s-2")
    claude_session.name_session(second_path, second_rec, settings)
    names = [json.loads(p.read_text())["name"] for p in (first_path, second_path)]
    check("a second live session does not get the first session's name",
          names == ["Anna", "Anna-2"], repr(names))

    rec = json.loads(first_path.read_text())
    check("a live process is live", registry.is_live(rec, "/proc"))
    check("a pid reused by a process with another start time is not",
          not registry.is_live(dict(rec, procStart="Thu Jan  1 00:00:00 1970")))
    first.kill()
    first.wait()
    check("a dead pid is not", not registry.is_live(rec))

    # The real `ps` of this system, with and without a controlling terminal.
    child, master = pty.fork()
    if child == 0:
        os.write(1, b"r")           # the terminal is attached once this arrives
        os.execvp("sleep", ["sleep", "300"])
    try:
        os.read(master, 1)
        info = registry.process(child)
        check("a process on a terminal has one", info and info["tty"] != 0, repr(info))
    finally:
        os.kill(child, signal.SIGKILL)
        os.waitpid(child, 0)
        os.close(master)
    alone = subprocess.Popen(["sleep", "300"], start_new_session=True)
    children.append(alone)
    info = registry.process(alone.pid)
    check("a process in a session of its own has none", info and info["tty"] == 0, repr(info))

    # What `ps` says on macOS, from a stand-in that prints one line of it.
    fake_ps = Path(tmp.name) / "ps"
    real_ps, registry.PS = registry.PS, str(fake_ps)

    def ps_says(line):
        fake_ps.write_text(f"#!/bin/sh\necho '{line}'\n")
        fake_ps.chmod(0o755)
        return registry.process(os.getpid())

    info = ps_says("  501 S+   ttys000  Tue Dec  1 15:40:00 2026    ")
    check("ps: parent, state, terminal, and the start time as Claude Code writes it",
          info == {"pid": os.getpid(), "ppid": 501, "state": "S+", "tty": 1,
                   "start": "Tue Dec  1 15:40:00 2026"}, repr(info))
    mine = {"pid": os.getpid(), "procStart": "Tue Dec  1 15:40:00 2026", "entrypoint": "cli"}
    check("a terminal session with its terminal is live", registry.is_live(mine))
    ps_says("    1 S    ??       Tue Dec  1 15:40:00 2026")
    check("ps: a terminal session that lost its terminal is not live", not registry.is_live(mine))
    ps_says("  501 Z+   ttys000  Tue Dec  1 15:40:00 2026")
    check("ps: a zombie is not live", not registry.is_live(mine))
    registry.PS = str(Path(tmp.name) / "no-ps-here")
    check("with no ps to ask, nothing is claimed live", registry.process(os.getpid()) is None)
    mine = registry.own_sessions(cfg=cfg, env={"CLAUDE_CODE_SESSION_ID": "s-2"})
    check("with neither /proc nor ps, the session id alone still finds the session",
          [r["sessionId"] for r in mine] == ["s-2"], repr(mine))
    registry.PS = real_ps

    # Native Windows: liveness cannot be asked there. `os.kill(pid, 0)` is not a
    # probe on Windows (it can terminate the process), and the session id still answers.
    sys.path.insert(0, str(ROOT / "hooks"))
    import session_start_name  # noqa: E402
    session_start_name.WAIT_TOTAL = 0
    kills = []
    real_kill, os.kill = os.kill, lambda *a: kills.append(a)
    registry.WINDOWS = True
    try:
        check("on Windows no pid is signalled",
              registry.process(second.pid) is None and not kills, repr(kills))
        mine = registry.own_sessions(cfg=cfg, env={"CLAUDE_CODE_SESSION_ID": "s-2"})
        check("on Windows the session id alone still finds the session",
              [r["sessionId"] for r in mine] == ["s-2"] and not kills, repr(mine))
        path, found = session_start_name.peer_file("s-2", cfg)
        check("on Windows the hook still takes its session's record", path == second_path, repr(path))
    finally:
        registry.WINDOWS = False
        os.kill = real_kill
finally:
    for child in children:
        child.kill()
        child.wait()
    tmp.cleanup()

print()
if failures:
    print(f"{len(failures)} failing: " + ", ".join(failures))
    raise SystemExit(1)
print("all passing")
