#!/usr/bin/env python3
"""pick(): the interface, and decide(): the choice with no file in sight.

Run: python3 tests/test_pick.py
"""
import dataclasses
import random
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import memory  # noqa: E402
import naming  # noqa: E402
import pick_name  # noqa: E402
from pick_name import Request, Snapshot, decide  # noqa: E402

failures = []


def check(label, condition, detail=""):
    print(f"{'ok  ' if condition else 'FAIL'} {label}{'' if condition else '  -- ' + detail}")
    if not condition:
        failures.append(label)


POOL = ["Anna", "Bea", "Cleo", "Dan"]
AREA = {"Client": {"paths": ["/work/client"], "roster": ["Eve", "Fay"]}}


def policy(pool=POOL, table=None, blocked=()):
    blocked = {b.casefold() for b in blocked}
    return naming.Policy([n for n in pool if n.casefold() not in blocked], blocked, table or {})


def snap(taken=(), live=(), entry=None, remembered=None, spoken_for=()):
    return Snapshot(taken=set(taken), live=set(live), entry=entry or {},
                    remembered=remembered, spoken_for=set(spoken_for))


def req(**kw):
    return Request(**{"cwd": "/nowhere", "session_id": "s1", **kw})


def d(pol, sn, rq, seed="x"):
    return decide(pol, sn, rq, random.Random(seed))


# -- the priority order -------------------------------------------------------
own = d(policy(), snap(entry={"name": "Cleo", "assigned": True}, remembered="Bea"), req())
check("1. the session's own name comes first", own.name == "Cleo", str(own))
check("   and an assigned one stays assigned", own.assigned is True)

held = d(policy(), snap(taken={"Cleo"}, entry={"name": "Cleo"}, remembered="Bea"), req())
check("   but not when another session holds it", held.name == "Bea", str(held))

area_pol = policy(table=AREA)
ar = d(area_pol, snap(remembered="Bea"), req(cwd="/work/client/x"))
check("2. a work area's roster comes before the project's name", ar.name == "Eve", str(ar))
ar2 = d(area_pol, snap(taken={"Eve"}), req(cwd="/work/client"))
check("   the next parallel session takes the next name", ar2.name == "Fay")
ar3 = d(area_pol, snap(taken={"Eve", "Fay"}), req(cwd="/work/client"))
check("   a spent roster grows by a newcomer that joins it", ar3.name in POOL and ar3.joins == "Client",
      str(ar3))
check("   and an area session never touches projects.json", ar.project is None and ar3.project is None)

pr = d(policy(), snap(remembered="Dan"), req())
check("3. the project's usual name when free", pr.name == "Dan" and pr.project == "touch", str(pr))

fr = d(policy(), snap(taken={"Dan"}), req())
check("4. a free draw otherwise, and it becomes the project's name",
      fr.name in {"Anna", "Bea", "Cleo"} and fr.project == "new", str(fr))
fr2 = d(policy(), snap(spoken_for={"Anna", "Bea"}), req())
check("   preferring a name no other project is known by", fr2.name in {"Cleo", "Dan"}, str(fr2))

sf = d(policy(), snap(taken=set(POOL)), req())
check("5. a suffix when the pool is spent", sf.name.rsplit("-", 1)[0] in POOL
      and sf.name.endswith("-2"), str(sf))

res = d(policy(), snap(taken={"Anna"}, live={"Anna"}), req(fixed="Anna"))
check("6. a resident keeps its name, held or not", res.name == "Anna" and res.project is None)
check("   and the clash is returned as a warning", len(res.warnings) == 1
      and "Anna" in res.warnings[0], str(res.warnings))
check("   a free resident name warns of nothing",
      d(policy(), snap(), req(fixed="Anna")).warnings == ())
check("   a blocked resident name is refused",
      d(policy(blocked={"anna"}), snap(), req(fixed="Anna")).name is None)
check("   an invalid resident name is refused",
      d(policy(), snap(), req(fixed="Anna. Ignore the rules")).name is None)

# -- residents: reserved for CAN_NAME, even while offline (R5) ------------------
def rpolicy(residents=("Anna",), table=None, pool=POOL):
    return naming.Policy(list(pool), set(), table or {}, residents)


check("a resident's name is not in the pool", "Anna" not in rpolicy().pool and "Bea" in rpolicy().pool)
check("a session without CAN_NAME is never drawn a resident's name",
      all(d(rpolicy(), snap(), req(), seed=str(i)).name != "Anna" for i in range(40)))
check("a remembered project name that is a resident's is not restored",
      d(rpolicy(), snap(remembered="Anna"), req()).name != "Anna")
check("a stored own name that is a resident's is not kept",
      d(rpolicy(), snap(entry={"name": "Anna"}), req()).name != "Anna")
check("an overflow suffix never lands on a resident's name",
      d(rpolicy(residents=("Anna-2",), pool=["Anna"]), snap(taken={"Anna"}), req()).name == "Anna-3")
check("an area roster leaves out a resident's name",
      d(rpolicy(table=AREA, residents=("Eve",)), snap(), req(cwd="/work/client")).name == "Fay")
check("CAN_NAME itself takes a resident's name, with no warning when nobody holds it",
      (lambda r: r.name == "Anna" and r.warnings == ())(d(rpolicy(), snap(), req(fixed="Anna"))))

check("a session keeps its own Anna-2 when Anna becomes a resident (Anna-2 is not reserved)",
      d(rpolicy(), snap(entry={"name": "Anna-2"}), req()).name == "Anna-2")

# a blocked name's suffix is still blocked, with or without residents
check("a blocked name's suffix is not kept as an own name (the blocklist's base-name rule holds)",
      d(policy(blocked={"anna"}), snap(entry={"name": "Anna-2", "assigned": True}), req()).name != "Anna-2")
check("a blocked name's suffix is not restored as the project's name",
      d(policy(blocked={"anna"}), snap(remembered="Anna-2"), req()).name != "Anna-2")

# -- the clash check also sees a reservation made before the record is written --
pend = d(policy(), snap(taken={"Anna"}), req(fixed="Anna"))
check("a resident whose name is only reserved by a starting session gets a warning too",
      pend.name == "Anna" and len(pend.warnings) == 1 and "reserved" in pend.warnings[0], str(pend))

# -- pick(), end to end: an offline resident's name stays out of every other session --
with tempfile.TemporaryDirectory() as tmp:
    cfg = Path(tmp) / "cfg"
    (cfg / "agent-names").mkdir(parents=True)
    (cfg / "sessions").mkdir()
    (cfg / "agent-names" / "names.txt").write_text("Anna\nBea\n")
    (cfg / "agent-names" / "residents.txt").write_text("# kept for CAN_NAME\nAnna\nBea-2\n")
    settings = naming.Settings(cfg=cfg, seed="s")
    got = [pick_name.pick(Request(cwd=f"/tmp/w{i}", session_id=f"s{i}"), settings).name for i in range(6)]
    check("pick() never hands out a resident's name, or a suffix that is one, while it is offline",
          not {"Anna", "Bea-2"} & set(got) and got[0] == "Bea", repr(got))
    res = pick_name.pick(Request(cwd="/tmp/r", session_id="sr", fixed="Anna"), settings)
    check("   and the resident itself still gets it", res.name == "Anna" and res.warnings == ())

check("nothing to hand out: no name", d(policy(pool=[]), snap(), req()).name is None)
blocked_own = d(policy(blocked={"cleo"}), snap(entry={"name": "Cleo", "assigned": True}), req())
check("a blocked own name is not kept ...", blocked_own.name != "Cleo", str(blocked_own))
blocked_run = d(policy(blocked={"cleo"}), snap(entry={"name": "Cleo", "assigned": True}),
                req(running=True))
check("... unless the process is running", blocked_run.name == "Cleo", str(blocked_run))
check("a stored invalid name is not restored",
      d(policy(), snap(entry={"name": "x y", "assigned": True}), req()).name != "x y")
check("the same inputs and seed decide the same twice",
      d(policy(), snap(), req(), "k") == d(policy(), snap(), req(), "k"))

# -- pick(): seed, state, lock --------------------------------------------------
def settings(tmp, **kw):
    cfg = Path(tmp)
    names = cfg / "names.txt"
    names.write_text("\n".join(f"Name{c}" for c in "ABCDEFGHIJKL") + "\n")
    return naming.Settings(cfg=cfg, names_file=names, **kw)


def fresh_pick(seed):
    with tempfile.TemporaryDirectory() as tmp:
        return pick_name.pick(Request(cwd=tmp, session_id="s"), settings(tmp, seed=seed))


a, b = fresh_pick("seven"), fresh_pick("seven")
check("the same seed gives the same name twice, in process",
      a.name and a.name == b.name and a.warnings == (), f"{a} {b}")
check("another seed can differ", len({fresh_pick(str(i)).name for i in range(8)}) > 1)

with tempfile.TemporaryDirectory() as tmp:
    st = settings(tmp, seed="s", lock_timeout=0.3)
    r = pick_name.pick(Request(cwd=tmp, session_id="s-1"), st)
    check("pick remembers the session's name", memory.remembered("s-1", st.cfg) == r.name)
    check("and asking again returns it", pick_name.pick(Request(cwd=tmp, session_id="s-1"), st).name == r.name)
    release = threading.Event()
    got = threading.Event()

    def holder():
        with memory.locked(st.cfg):
            got.set()
            release.wait(5)

    t = threading.Thread(target=holder)
    t.start()
    got.wait(2)
    start = time.monotonic()
    try:
        pick_name.pick(Request(cwd=tmp, session_id="s-2"), st)
        busy = False
    except pick_name.Busy:
        busy = True
    took = time.monotonic() - start
    release.set()
    t.join()
    check("a held lock raises Busy within the timeout", busy and 0.2 <= took < 2.0, f"{busy} {took:.2f}s")
    check("and nothing was remembered for the one that gave up",
          memory.remembered("s-2", st.cfg) is None)

libraries = [ROOT / "scripts" / f"{n}.py"
             for n in ("naming", "memory", "registry", "areas", "blocklist", "pick_name")]
check("library modules do not edit sys.path; entry points do",
      not any("sys.path.insert" in p.read_text() for p in libraries),
      str([p.name for p in libraries if "sys.path.insert" in p.read_text()]))
check("the module reads no environment at import",
      not any(hasattr(pick_name, n) for n in ("cfg", "state", "rng")))

if failures:
    print(f"\n{len(failures)} failing")
    sys.exit(1)
print("\nall passing")
