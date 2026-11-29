#!/usr/bin/env python3
"""The naming policy: one snapshot of the roster, the areas and the blocklist.

Run: python3 tests/test_policy.py
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import naming  # noqa: E402

failures = []


def check(label, condition, detail=""):
    print(f"{'ok  ' if condition else 'FAIL'} {label}{'' if condition else '  -- ' + detail}")
    if not condition:
        failures.append(label)


def state(tmp, names="Anna\nBea\nCleo\n", blocked="", areas=None):
    cfg = Path(tmp) / "cfg"
    (cfg / "agent-names").mkdir(parents=True)
    (cfg / "sessions").mkdir()
    (cfg / "agent-names" / "names.txt").write_text(names)
    if blocked:
        (cfg / "agent-names" / "blocklist.txt").write_text(blocked)
    if areas:
        (cfg / "agent-names" / "areas.json").write_text(json.dumps(areas))
    return cfg


for var in ("CAN_NAMES", "CAN_BLOCKLIST", "CAN_AREAS"):
    os.environ.pop(var, None)

with tempfile.TemporaryDirectory() as tmp:
    cfg = state(tmp, names="# the roster\nAnna\nBea\nBea\n\nCleo\n", blocked="anna\n",
                areas={"areas": {"x": {"paths": ["/work/x"], "roster": ["Anna", "Dara"]}}})
    p = naming.Policy.load(cfg)
    check("the pool is the roster minus the blocked names, in order, without repeats",
          p.pool == ["Bea", "Cleo"], repr(p.pool))
    check("allowed() refuses a blocked name, in any case, and the overflow names off it",
          not p.allowed("Anna") and not p.allowed("ANNA") and not p.allowed("Anna-2")
          and p.allowed("Bea") and p.allowed("Bea-2"))
    check("ours() is a roster name, an area roster name, or a suffix off one",
          p.ours("Bea") and p.ours("Bea-7") and p.ours("Dara") and p.ours("Dara-2"))
    check("ours() is not a stranger's name, and not a blocked one, even on a roster",
          not p.ours("Zed") and not p.ours("some-derived-label") and not p.ours("")
          and not p.ours("Anna") and not p.ours("Anna-2"))
    check("in_areas keeps a blocked name, so no other area takes it",
          p.in_areas == {"Anna", "Dara"}, repr(p.in_areas))
    name, area = p.area_for("/work/x/sub")
    check("area_for() returns the area with its blocked names left off the roster",
          name == "x" and area["roster"] == ["Dara"], repr((name, area)))
    check("area_for() answers (None, None) outside every area",
          p.area_for("/elsewhere") == (None, None))
    check("residents is empty until a resident list is read", p.residents == frozenset())

with tempfile.TemporaryDirectory() as tmp:
    cfg = state(tmp)
    (cfg / "agent-names" / "names.txt").unlink()
    p = naming.Policy.load(cfg)
    check("without the owner's roster file the bundled one is used", len(p.pool) > 50, repr(len(p.pool)))
    check("without a blocklist or areas file nothing is blocked and no area exists",
          p.blocked == set() and p.areas == {} and p.allowed("Anna"))

# --- the hook and adopt_all now agree with the picker on what is "ours" ------------

HOOK = ROOT / "hooks" / "session_start_name.py"
ADOPT = ROOT / "scripts" / "adopt_all.py"

with tempfile.TemporaryDirectory() as tmp:
    cfg = state(tmp, names="Anna\nBea\nCleo\n", blocked="Anna\n")
    proc = subprocess.Popen(["sleep", "120"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        stat = Path(f"/proc/{proc.pid}/stat").read_text()
        peer = cfg / "sessions" / f"{proc.pid}.json"
        peer.write_text(json.dumps({
            "pid": proc.pid, "sessionId": "s-job", "cwd": "/tmp/proj", "kind": "bg",
            "name": "Anna", "procStart": stat[stat.rindex(")") + 2:].split()[19]}))
        env = dict(os.environ, CLAUDE_CONFIG_DIR=str(cfg), HOME=tmp)
        out = subprocess.run([sys.executable, str(ADOPT)], env=env, capture_output=True,
                             text=True, timeout=60)
        now = json.loads(peer.read_text())["name"]
        check("adopt_all no longer counts a blocked roster name as ours: a job labelled with it is named",
              now in ("Bea", "Cleo"), f"{now!r} {out.stdout!r} {out.stderr!r}")
    finally:
        proc.kill()
        proc.wait()

print()
if failures:
    print(f"{len(failures)} failing: " + ", ".join(failures))
    raise SystemExit(1)
print("all passing")
