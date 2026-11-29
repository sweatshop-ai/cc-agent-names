#!/usr/bin/env python3
"""whois answers for Codex sessions too, and says so when it cannot tell.

Run: python3 tests/test_whois.py
"""
import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import whois  # noqa: E402

failures = []


def check(label, condition, detail=""):
    print(f"{'ok  ' if condition else 'FAIL'} {label}{'' if condition else '  -- ' + detail}")
    if not condition:
        failures.append(label)


def process(proc, pid, start, ppid=1):
    d = proc / str(pid)
    d.mkdir()
    rest = ["S", str(ppid), "0", "0", "0"] + ["0"] * 14 + [str(start)] + ["0"] * 30
    (d / "stat").write_text(f"{pid} (codex) " + " ".join(rest) + "\n")


def codex(cfg, pid, sid, name, start):
    rec = {"pid": pid, "procStart": str(start), "sessionId": sid, "cwd": "/tmp/p",
           "name": name, "kind": "codex", "entrypoint": "codex"}
    (cfg / "sessions" / f"codex-{pid}-{sid}.json").write_text(json.dumps(rec))


with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    cfg, proc = base / "claude", base / "proc"
    (cfg / "sessions").mkdir(parents=True)
    proc.mkdir()
    process(proc, 100, 5000)
    process(proc, 500, 7, ppid=100)
    codex(cfg, 100, "s1", "Cora", 5000)
    check("whois names a Codex session from a script below it",
          whois.own_name(pid=500, cfg=cfg, proc=proc, env={}) == "Cora")

    codex(cfg, 100, "s2", "Dora", 5000)
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        name = whois.own_name(pid=500, cfg=cfg, proc=proc, env={})
    check("whois with two sessions under the process names neither, and says why",
          name == "" and "Cora" in err.getvalue() and "Dora" in err.getvalue(), repr((name, err.getvalue())))

print()
if failures:
    print(f"{len(failures)} failing: " + ", ".join(failures))
    raise SystemExit(1)
print("all passing")
