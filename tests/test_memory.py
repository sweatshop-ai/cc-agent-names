#!/usr/bin/env python3
"""memory: the three state files and the one lock, behind one interface.

Run: python3 tests/test_memory.py
"""
import fcntl
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import memory  # noqa: E402

failures = []


def check(label, condition, detail=""):
    print(f"{'ok  ' if condition else 'FAIL'} {label}{'' if condition else '  -- ' + detail}")
    if not condition:
        failures.append(label)


with tempfile.TemporaryDirectory() as tmp:
    cfg = Path(tmp)
    with memory.locked(cfg) as m:
        m.sessions["s-1"] = {"name": "Anna", "last_used": int(time.time()), "assigned": True}
        m.projects["/p"] = {"name": "Anna", "last_used": 1}
        m.held["Bea"] = {"at": time.time(), "sid": "s-2"}
        m.save_sessions()
        m.save_projects()
        m.save_held()
    check("what was saved under the lock is read back by the single reads",
          memory.assigned("s-1", cfg) == "Anna" and memory.remembered("s-1", cfg) == "Anna"
          and memory.told("s-1", cfg) is None)
    with memory.locked(cfg) as m:
        check("a second locked() sees the three maps",
              "s-1" in m.sessions and "/p" in m.projects and "Bea" in m.held)
    memory.mark_told("s-1", "Anna", cfg)
    check("mark_told is remembered", memory.told("s-1", cfg) == "Anna")
    memory.release("Bea", cfg)
    with memory.locked(cfg) as m:
        check("release drops a reservation", "Bea" not in m.held)
    memory.forget("s-1", cfg)
    check("forget drops what a session was called", memory.remembered("s-1", cfg) is None)

    old = time.time() - memory.RESERVE_TTL - 1
    with memory.locked(cfg) as m:
        m.held = {"Old": {"at": old, "sid": ""}, "New": {"at": time.time(), "sid": ""}, "Bare": old}
        m.sessions = {"gone": {"name": "X", "last_used": 1}, "kept": {"name": "Y", "last_used": int(time.time())},
                      "junk": "not a dict"}
        m.expire(time.time())
        check("expire drops stale reservations (old format too) and sessions not seen in a month",
              set(m.held) == {"New"} and set(m.sessions) == {"kept"}, repr((m.held, m.sessions)))

    check("a bare timestamp is a reservation that belongs to nobody",
          memory.reservation(5) == (5, "") and memory.reservation({"at": 7, "sid": "x"}) == (7, "x")
          and memory.reservation("junk") == (0, ""))

    sessions = {"old": {"name": "Anna", "pid": 4242, "procStart": "9", "last_used": 1}}
    changed = memory.claim(sessions, "new", 4242, "9", cfg)
    check("claim hands the process's entry to its newest id and takes the stamp off the old one",
          changed and sessions["new"]["name"] == "Anna" and sessions["new"]["from"] == "old"
          and "pid" not in sessions["old"], repr(sessions))
    check("ran_as is false for a record whose process has no entry",
          not memory.ran_as({"pid": 1, "procStart": "1"}, cfg) and not memory.ran_as({}, cfg))

    state = memory.state_dir(cfg)
    holder = open(state / "pick.lock", "a+")
    fcntl.flock(holder, fcntl.LOCK_EX)
    started = time.monotonic()
    try:
        with memory.locked(cfg, timeout=0.3):
            raised = False
    except memory.Busy:
        raised = True
    waited = time.monotonic() - started
    check("a lock that is not free in time raises Busy, after about the timeout",
          raised and 0.25 <= waited < 2, repr((raised, waited)))
    fcntl.flock(holder, fcntl.LOCK_UN)
    holder.close()
    with memory.locked(cfg, timeout=0.3):
        pass
    check("and a free lock is taken at once", True)

# -- names held by other sessions --
now = 1_000_000.0
held = {"Own": {"at": now, "sid": "s-new"}, "PreClear": {"at": now, "sid": "s-old"},
        "Other": {"at": now, "sid": "s-x"}, "Wrapper": {"at": now, "sid": ""},
        "Old": now, "Expired": {"at": now - memory.RESERVE_TTL - 1, "sid": "s-x"}}
sessions = {"s-new": {"name": "Own", "pid": 42, "procStart": "7"},
            "s-old": {"name": "PreClear", "pid": 42, "procStart": "7"}}
others = memory.held_by_others(held, sessions, "s-new", 42, "7", now)
check("held by others: another session's reservation, and one that belongs to nobody",
      others == {"Other": "s-x", "Wrapper": "", "Old": ""}, repr(others))
check("   not this session's, nor its process's under the id it had before /clear",
      "Own" not in others and "PreClear" not in others)
others = memory.held_by_others(held, {"s-new": {"name": "Own", "from": "s-old"}}, "s-new", now=now)
check("   the id a /clear came from counts as this session's without the process",
      "PreClear" not in others, repr(others))
others = memory.held_by_others(held, sessions, "s-new", 43, "7", now)
check("   another process with the same entries' ids is not this session",
      "PreClear" in others, repr(others))
others = memory.held_by_others(held, sessions, "s-new", "not-a-pid", "7", now)
check("   a record with an unreadable pid still gets an answer, by its id alone",
      "Own" not in others and "PreClear" in others, repr(others))
# two /clears inside the window: A -> B -> C, only C keeps the process stamp
chain = {"A": {"name": "James"}, "B": {"name": "James", "from": "A"},
         "C": {"name": "James", "from": "B", "pid": 42, "procStart": "7"}}
others = memory.held_by_others({"James": {"at": now, "sid": "A"}}, chain, "C", 42, "7", now)
check("   every id this process had before a run of /clears is its own", others == {}, repr(others))
# A was resumed in another process after A -> B: A's reservations are that process's
resumed = {"A": {"name": "Zed", "pid": 84, "procStart": "9"},
           "B": {"name": "James", "from": "A", "pid": 42, "procStart": "7"}}
others = memory.held_by_others({"James": {"at": now, "sid": "A"}}, resumed, "B", 42, "7", now)
check("   but not an earlier id that was resumed in another process since",
      others == {"James": "A"}, repr(others))
others = memory.held_by_others({"Bad": {"at": "x", "sid": "s-x"}, "Other": {"at": now, "sid": "s-x"}},
                               sessions, "s-new", 42, "7", now)
check("   a reservation with an unreadable time is gone, and the rest still answered",
      others == {"Other": "s-x"}, repr(others))
# the picker asks before C has an entry: B carries the process stamp and the link to A
early = {"A": {"name": "James"}, "B": {"name": "James", "from": "A", "pid": 42, "procStart": "7"}}
others = memory.held_by_others({"James": {"at": now, "sid": "A"}}, early, "C", 42, "7", now)
check("   also before the newest id has an entry of its own", others == {}, repr(others))
odd = {"C": {"name": "James", "from": ["A"], "pid": 42, "procStart": "7"}}
others = memory.held_by_others({"Other": {"at": now, "sid": "s-x"}}, odd, "C", "²", "7", now)
check("   an unreadable link or pid ends the walk, and the rest is still answered",
      others == {"Other": "s-x"}, repr(others))
others = memory.held_by_others({"Huge": {"at": 10 ** 309, "sid": "s-x"}, "Other": {"at": now, "sid": "s-x"}},
                               sessions, "s-new", 42, "7", now)
check("   a reservation with an impossible time is gone", others == {"Other": "s-x"}, repr(others))
check("   a session with no id has no reservation of its own",
      set(memory.held_by_others(held, sessions, "", now=now)) == set(held) - {"Expired"})

print()
if failures:
    print(f"{len(failures)} failing: " + ", ".join(failures))
    raise SystemExit(1)
print("all passing")
