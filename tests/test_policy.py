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

# --- the hook and adopt_all ask the policy, not a roster of their own ---------

sys.path.insert(0, str(ROOT / "hooks"))
import session_start_name  # noqa: E402

check("the hook no longer builds a roster of its own",
      not hasattr(session_start_name, "roster") and session_start_name.naming is naming)
src = (ROOT / "scripts" / "adopt_all.py").read_text()
adapter = (ROOT / "scripts" / "claude_session.py").read_text()
check("adopt_all no longer builds a roster of its own: claude_session asks the policy",
      "def roster" not in src and "def ours" not in src and "claude_session.name_session" in src
      and "naming.Policy.load" in adapter)

print()
with tempfile.TemporaryDirectory() as tmp:
    cfg = state(tmp)
    (cfg / "agent-names" / "residents.txt").write_text("# kept\nBea\nnot valid!\nZed\n")
    p = naming.Policy.load(cfg)
    check("residents come from residents.txt; an entry that is not a valid name is dropped",
          p.residents == {"Bea", "Zed"}, repr(p.residents))
    check("a resident's name leaves the pool and is reserved in any case",
          p.pool == ["Anna", "Cleo"] and p.is_reserved("BEA") and p.is_resident("Zed")
          and not p.is_reserved("Anna"))
    check("a resident's name is still allowed(): CAN_NAME may take it", p.allowed("Bea"))
    check("without the file nothing changes",
          naming.Policy.load(state(tmp + "/x")).residents == frozenset())

with tempfile.TemporaryDirectory() as tmp:
    cfg = state(tmp)
    long_name = "L" * 31
    (cfg / "agent-names" / "residents.txt").write_text(long_name + "\n")
    check("a valid resident name longer than a roster name may be is still reserved",
          naming.Policy.load(cfg).is_reserved(long_name))

with tempfile.TemporaryDirectory() as tmp:
    cfg = state(tmp)
    (cfg / "agent-names" / "residents.txt").write_bytes(b"Anna\n\xff\xfe\n")
    check("a residents.txt that is not UTF-8 reserves nothing and does not raise",
          naming.Policy.load(cfg).residents == frozenset())

if failures:
    print(f"{len(failures)} failing: " + ", ".join(failures))
    raise SystemExit(1)
print("all passing")
