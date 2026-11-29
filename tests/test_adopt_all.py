#!/usr/bin/env python3
"""adopt_all: what it renames, and that its preview is what the real run does.

Run: python3 tests/test_adopt_all.py

Issue #17: a live session named off-roster by the plugin (a resident started
with CAN_NAME) was renamed to a roster name. Issue #18: the dry run and the real
run chose names independently, so the preview could name one person and the run
another. Around them, the state the dry run reads: it must write nothing it can
reach, and the real run must not rename a set the preview did not show.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "session_start_name.py"
ADOPT = ROOT / "scripts" / "adopt_all.py"

failures = []


def check(label, condition, detail=""):
    print(f"{'ok  ' if condition else 'FAIL'} {label}{'' if condition else '  -- ' + detail}")
    if not condition:
        failures.append(label)


class Laptop:
    """A config dir whose sessions are real `sleep` processes with peer files."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name) / "cfg"
        self.home = Path(self.tmp.name) / "home"
        (self.cfg / "sessions").mkdir(parents=True)
        (self.cfg / "agent-names").mkdir()
        self.real, self.cwd, self.n = {}, {}, 0

    def env(self, extra=None):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.cfg), HOME=str(self.home))
        env.pop("CAN_NAME", None)
        env.pop("CAN_AREAS", None)
        env.update(extra or {})
        return env

    def peer(self, sid):
        return self.cfg / "sessions" / f"{self.real[sid].pid}.json"

    def start(self, name="some-derived-label", source="derived", hook_env=None, cwd=None):
        """A session starts with a label Claude Code chose; the hook runs if hook_env is given."""
        self.n += 1
        sid = f"s-{self.n}"
        self.real[sid] = subprocess.Popen(["sleep", "300"], stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL)
        self.cwd[sid] = cwd or str(self.home / f"proj{self.n}")
        self.write(sid, name, source)
        if hook_env is not None:
            subprocess.run([sys.executable, str(HOOK)], env=self.env(hook_env), timeout=30,
                           capture_output=True, text=True,
                           input=json.dumps({"session_id": sid, "hook_event_name": "SessionStart",
                                             "cwd": self.cwd[sid]}))
        return sid

    def write(self, sid, name, source="derived", **more):
        stat = Path(f"/proc/{self.real[sid].pid}/stat").read_text()
        rec = {"pid": self.real[sid].pid, "sessionId": sid, "cwd": self.cwd[sid],
               "kind": "interactive", "name": name,
               "procStart": stat[stat.rindex(")") + 2:].split()[19], **more}
        if source:
            rec["nameSource"] = source
        self.peer(sid).write_text(json.dumps(rec))

    def rec(self, sid):
        return json.loads(self.peer(sid).read_text())

    def name(self, sid):
        return self.rec(sid).get("name")

    def adopt(self, *flags, extra=None):
        return subprocess.run([sys.executable, str(ADOPT), *flags], env=self.env(extra),
                              capture_output=True, text=True, timeout=60)

    def stop(self, sid):
        self.peer(sid).unlink()
        self.real.pop(sid).kill()

    def close(self):
        for proc in self.real.values():
            proc.kill()
            proc.wait()
        self.tmp.cleanup()


def renames(out):
    """{old -> new} lines of an adopt_all report, sorted, without the dry-run wording."""
    return sorted(ln.replace("would rename", "").split("(")[0].strip()
                  for ln in out.splitlines() if " -> " in ln)


def plan_of(out):
    for ln in out.splitlines():
        if ln.startswith("plan "):
            return ln.split()[1]
    return None


# --- #17: a resident named off-roster is ours ----------------------------------

lap = Laptop()
james = lap.start(hook_env={"CAN_NAME": "James"})
check("setup: the hook named the resident James",
      lap.name(james) == "James" and "nameSource" not in lap.rec(james), f"got {lap.rec(james)}")
out = lap.adopt()
check("adopt_all leaves a resident named by CAN_NAME alone (#17)",
      lap.name(james) == "James" and "James ->" not in out.stdout,
      f"became {lap.name(james)!r}, stdout {out.stdout!r}")

stray = lap.start(name="James", source=None)
out = lap.adopt()
check("a session that merely carries an off-roster name nobody gave it is still adopted",
      lap.name(stray) != "James", f"stayed {lap.name(stray)!r}")
lap.close()

# --- #18: the preview is what the real run does --------------------------------

mismatches = []
for round_ in range(6):
    lap = Laptop()
    for i in range(4):
        lap.start(name=f"label-{i}")          # distinct, so a swap between sessions shows
    preview = lap.adopt("--dry-run")
    real = lap.adopt()
    if not (renames(preview.stdout) == renames(real.stdout) and len(renames(real.stdout)) == 4):
        mismatches.append((renames(preview.stdout), renames(real.stdout)))
    lap.close()
check("the dry run names each session what the real run then names it (#18, 6 rounds of 4)",
      not mismatches, f"first mismatch {mismatches[:1]}")

# Two dry runs on one registry state agree too.
lap = Laptop()
for _ in range(4):
    lap.start()
a, b = lap.adopt("--dry-run"), lap.adopt("--dry-run")
check("two dry runs on one state say the same thing",
      renames(a.stdout) == renames(b.stdout) and renames(a.stdout), f"{a.stdout!r} / {b.stdout!r}")
lap.close()

# --- the real run refuses a state the preview did not show ----------------------

lap = Laptop()
mine = [lap.start() for _ in range(2)]
preview = lap.adopt("--dry-run")
token = plan_of(preview.stdout)
check("a dry run prints a plan id to hand to the real run", bool(token), f"stdout {preview.stdout!r}")

newcomer = lap.start()                              # a session starts after the preview
refused = lap.adopt("--plan", token or "none")
check("the real run refuses when a session started since the preview",
      refused.returncode != 0 and renames(refused.stdout) == [],
      f"rc {refused.returncode}, stdout {refused.stdout!r}, stderr {refused.stderr!r}")
check("and renamed nothing",
      all(lap.name(s) == "some-derived-label" for s in mine + [newcomer]),
      f"{[lap.name(s) for s in mine + [newcomer]]}")
check("and says why",
      "dry run" in refused.stderr, f"stderr {refused.stderr!r}")

lap.stop(newcomer)                                  # back to the state the preview saw
again = lap.adopt("--plan", token or "none")
check("the real run goes ahead on the state the preview showed, and does what it showed",
      again.returncode == 0 and renames(again.stdout) == renames(preview.stdout)
      and all(lap.name(s) != "some-derived-label" for s in mine),
      f"rc {again.returncode}, {again.stdout!r} {again.stderr!r}, preview {preview.stdout!r}")
lap.close()

bad = lap_bad = Laptop()
for flags in (["--plan"], ["--plan", "--dry-run"], ["--dry-run", "--plan", "abc"],
              ["--plan=abc"], ["--dry-run", "--oops"], ["--plan", "abc", "--plan"],
              ["--plan", "abc", "abc"], ["--plan", ""]):
    r = bad.adopt(*flags)
    check(f"{' '.join(flags)} is a usage error that renames nothing",
          r.returncode != 0 and "usage" in r.stderr, f"rc {r.returncode}, {r.stderr!r}")
bad.close()

# a resident that Claude Code marks `collision` is still the resident
lap = Laptop()
james = lap.start(hook_env={"CAN_NAME": "James"})
lap.write(james, "James", "collision")
lap.adopt()
check("a resident Claude Code marks `collision` keeps its recorded name",
      lap.name(james) == "James", f"became {lap.name(james)!r}")
lap.close()

# --- the dry run writes nothing it can reach through a symlink ------------------

lap = Laptop()
other = Path(lap.tmp.name) / "other-profile"
(other / "sessions").mkdir(parents=True)
(other / "agent-names").mkdir()
victims = {}
for rel in ("agent-names/projects.json", "agent-names/sessions.json",
            "agent-names/reservations.json", "agent-names/areas.json"):
    victim = other / rel
    victim.write_text("{}\n")
    (lap.cfg / rel).symlink_to(victim)
    victims[victim] = victim.read_bytes()
sid = lap.start()
foreign = lap.start()
# a peer file in this profile that is a link into another profile's registry
target = other / "sessions" / "foreign.json"
target.write_text(lap.peer(foreign).read_text())
lap.peer(foreign).unlink()
lap.peer(foreign).symlink_to(target)
victims[target] = target.read_bytes()
rel = lap.start()                                  # a peer file that is a relative link
relative = Path(lap.tmp.name) / "elsewhere" / "rel.json"
relative.parent.mkdir()
relative.write_text(lap.peer(rel).read_text())
lap.peer(rel).unlink()
lap.peer(rel).symlink_to(os.path.relpath(relative, lap.peer(rel).parent))
victims[relative] = relative.read_bytes()
os.symlink(other / "agent-names", lap.cfg / "linked-dir")        # not a state dir: ignored
dry = lap.adopt("--dry-run")
changed = [str(v) for v, before in victims.items() if v.read_bytes() != before]
check("a dry run writes nothing through a symlink into the real roster or another profile",
      not changed and dry.returncode == 0, f"changed {changed}, stderr {dry.stderr[-300:]!r}")
check("and still previews every session, a relative link included",
      len(renames(dry.stdout)) == 3, f"stdout {dry.stdout!r}")
lap.close()

# a CAN_AREAS file that is not there yet stays that way through a dry run
lap = Laptop()
lap.start()
missing = lap.cfg / "later-areas.json"
lap.adopt("--dry-run", extra={"CAN_AREAS": str(missing)})
check("a dry run never creates the CAN_AREAS file", not missing.exists())
# ... and a real area roster at that path is copied, not grown in place
roster = lap.cfg / "later-areas.json"
roster.write_text(json.dumps({"areas": {"a": {"paths": ["/"], "roster": ["Only"]}}}))
before = roster.read_bytes()
lap.adopt("--dry-run", extra={"CAN_AREAS": str(roster)})
check("and leaves one that exists as it was", roster.read_bytes() == before)
lap.close()

# --- an owner's /rename between read and write is not reverted ------------------

HARNESS = """
import json, sys
sys.argv = ["adopt_all.py"]
sys.path.insert(0, {scripts!r})
import adopt_all
from pathlib import Path
peer = Path({peer!r})

def pick(cwd, session_id="", rec=None):
    rec = json.loads(peer.read_text())
    if {mode!r} == "rename":
        rec.update(name="Custom", nameSource="user")
    elif {mode!r} == "same":
        sessions = Path({peer!r}).parent.parent / "agent-names" / "sessions.json"
        sessions.write_text(json.dumps({{rec["sessionId"]: {{"name": rec["name"]}}}}))
        return rec["name"]
    elif {mode!r} == "swap":
        rec["sessionId"] = "another-session"
    elif {mode!r} == "relabel":
        rec["name"] = "relabelled-by-claude"
    else:
        rec["updatedAt"] = 99
    peer.write_text(json.dumps(rec))
    return "Zed"

adopt_all.pick = pick
adopt_all.adopt()
"""


def interleaved(mode):
    lap = Laptop()
    sid = lap.start(source="derived")
    script = HARNESS.format(scripts=str(ROOT / "scripts"), peer=str(lap.peer(sid)), mode=mode)
    run = subprocess.run([sys.executable, "-c", script], env=lap.env(), capture_output=True,
                         text=True, timeout=30)
    rec = lap.rec(sid)
    lap.close()
    return rec, run


rec, run = interleaved("rename")
check("a /rename that lands between read and write is kept",
      rec.get("name") == "Custom" and rec.get("nameSource") == "user",
      f"rec {rec}, stderr {run.stderr[-300:]!r}")
rec, run = interleaved("other")
check("another field written between read and write is kept when the name is written",
      rec.get("name") == "Zed" and rec.get("updatedAt") == 99, f"rec {rec}, {run.stderr[-300:]!r}")
rec, run = interleaved("relabel")
check("a label Claude Code rewrites after the scan is not overwritten with a name the plan did not cover",
      rec.get("name") == "relabelled-by-claude", f"rec {rec}, {run.stderr[-300:]!r}")
rec, run = interleaved("same")
check("a pick that lands on the session's current label still adopts it",
      "nameSource" not in rec, f"rec {rec}, {run.stderr[-300:]!r}")
rec, run = interleaved("swap")
check("another session's peer file under the same path is left alone",
      rec.get("name") == "some-derived-label" and rec.get("sessionId") == "another-session",
      f"rec {rec}, {run.stderr[-300:]!r}")


print()
if failures:
    print(f"{len(failures)} failing: " + ", ".join(failures))
    raise SystemExit(1)
