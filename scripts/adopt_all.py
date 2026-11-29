#!/usr/bin/env python3
"""Give a human name to every running session that still has a machine one.

Useful right after installing, so sessions that were already open don't keep
names like `webapp-94` until you restart them. New sessions don't need this:
the launcher names them, and the statusline adopts any that slip through.

Names set by hand with /rename (`nameSource: "user"`) are never touched.

Background jobs are adopted too. Their label carries no nameSource, so the test
for "already ours" is membership of the roster rather than that field.

`--dry-run` is a real run on a throwaway copy of the peer files and the
plugin's state, so its preview is what a real run would do -- names an earlier
rename frees, a roster an earlier one grows -- and nothing of yours is written.
Every pick is seeded with its session's id, so the same state gives the same
names whichever run asks.

The preview ends with a plan id, a fingerprint of the renames it shows. Give it
back (`--plan ID`) and the real run first rehearses on a copy and refuses, with
nothing written, if sessions started, exited or took names since and it would
now rename something else. Without `--plan` the real run does whatever the state
is when it runs.
"""
import contextlib
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import areas  # noqa: E402
import registry  # noqa: E402
from pick_name import base_name  # noqa: E402

HERE = Path(__file__).resolve().parent
MACHINE_NAMED = ("derived", "auto", "collision")
NAMED_KINDS = ("interactive", "bg")

cfg = Path(os.environ.get("CLAUDE_CONFIG_DIR", str(Path.home() / ".claude")))
dry_run = "--dry-run" in sys.argv
plan_id = None
_args = sys.argv[1:]
if _args[:1] == ["--plan"] and len(_args) == 2 and _args[1] and not _args[1].startswith("-"):
    plan_id = _args[1]
elif _args not in ([], ["--dry-run"]):
    sys.exit("usage: adopt_all.py [--dry-run | --plan ID]")


def pick(cwd, session_id="", rec=None):
    """Choose a name for a session, keyed to the directory that session is in.

    Not to ours: adopting a batch of sessions from one terminal must still give
    each of them the name its own project remembers, or every adopted session
    would record a preference against whatever directory this command was run
    from.

    Keyed to its id too, so a session adopted here answers to the same name
    afterwards rather than being re-picked the next time Claude Code relabels it.
    """
    env = dict(os.environ, CAN_CWD=cwd or os.getcwd(), CAN_SESSION=session_id,
               CAN_PID=str((rec or {}).get("pid") or ""),
               CAN_PROCSTART=str((rec or {}).get("procStart") or ""),
               CAN_SEED=session_id or cwd or "")
    # CAN_NAME belongs to the shell this runs from, not to the sessions it adopts.
    env.pop("CAN_NAME", None)
    try:
        out = subprocess.run([sys.executable, str(HERE / "pick_name.py")], env=env,
                             capture_output=True, text=True, timeout=8)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip()


def roster():
    """The names this plugin hands out: the files pick_name.py reads, areas included."""
    override = cfg / "agent-names" / "names.txt"
    path = override if override.is_file() else (HERE.parent / "data" / "names.txt")
    in_areas = areas.names_in(cfg / "agent-names")
    try:
        with path.open(encoding="utf-8") as fh:
            return in_areas | {ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")}
    except OSError:
        return in_areas


def ours(name, pool):
    """Whether the plugin handed this name out: a roster name, or one suffixed
    off it (`Anna-2`) when the roster was spent."""
    name = name or ""
    return name in pool or base_name(name) in pool


def remembered(session_id):
    """The name the picker last gave this session, or None (sessions.json)."""
    try:
        with (cfg / "agent-names" / "sessions.json").open(encoding="utf-8") as fh:
            entry = json.load(fh).get(session_id)
    except (OSError, ValueError, AttributeError):
        return None
    return entry.get("name") if isinstance(entry, dict) else None


def is_ours(rec, pool):
    """Whether the plugin handed this session the name it carries.

    The very name the picker recorded for this session, whatever Claude Code
    calls its source: that is how a resident started with CAN_NAME (James, on
    no roster) is told from a session that merely carries a stranger's name.
    Otherwise a roster name, or one suffixed off it, unless Claude Code derived it.
    """
    name = rec.get("name")
    if name and remembered(rec.get("sessionId")) == name:
        return True
    return rec.get("nameSource") not in MACHINE_NAMED and ours(name, pool)


def copy_state(src, dst):
    """Copy a state directory, a symlink as the file or directory it points to.

    Left out: the plugin's vendored packages and cache, lock files, and a link
    whose target is gone. A relative link is resolved from its own directory.
    """
    dst.mkdir(parents=True, exist_ok=True)
    for entry in sorted(src.iterdir()):
        if entry.name in ("vendor", "cache") or entry.name.endswith((".lock", ".tmp")):
            continue
        try:
            mode = entry.stat().st_mode          # follows a link; raises, never guesses
        except FileNotFoundError:
            continue                             # a broken link, or gone since the listing
        if stat.S_ISDIR(mode):
            copy_state(entry, dst / entry.name)
        elif stat.S_ISREG(mode):
            try:
                shutil.copyfile(entry, dst / entry.name)
            except FileNotFoundError:
                continue
            # any other error (permissions, disk) stops the run


def sandbox(tmp):
    """Point this run, and the pickers it starts, at a copy of the state in tmp.

    The plugin's vendored packages and cache are no state, may hold dangling
    symlinks, and are left out. A symlink in the state is copied as the file it
    points to, never as a link: the pickers write into the copy, and a link
    would carry that write out to the real roster or another profile.
    """
    global cfg
    for sub in ("sessions", "agent-names"):
        if (cfg / sub).is_dir():
            copy_state(cfg / sub, tmp / sub)
    (tmp / "sessions").mkdir(exist_ok=True)
    areas_file = os.environ.get("CAN_AREAS")
    if areas_file:
        # Always inside the copy, present or not: a file that appears later is
        # not the one a picker should grow.
        if Path(areas_file).is_file():
            shutil.copy(areas_file, tmp / "areas-dry-run.json")
        os.environ["CAN_AREAS"] = str(tmp / "areas-dry-run.json")
    cfg = tmp
    os.environ["CLAUDE_CONFIG_DIR"] = str(tmp)


@contextlib.contextmanager
def rehearsal():
    """Run inside a throwaway copy of the state; this process's own is restored after."""
    global cfg
    saved = (cfg, os.environ.get("CLAUDE_CONFIG_DIR"), os.environ.get("CAN_AREAS"))
    tmp = Path(tempfile.mkdtemp(prefix="agent-names-dry-run-"))
    try:
        sandbox(tmp)
        yield
    finally:
        cfg = saved[0]
        for key, value in zip(("CLAUDE_CONFIG_DIR", "CAN_AREAS"), saved[1:]):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(tmp, ignore_errors=True)


def fingerprint(renames):
    """A short id for a set of renames: which session, from what, to what."""
    text = "\n".join(f"{sid}\t{old}\t{new}" for sid, old, new in sorted(renames))
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def main():
    if dry_run:
        with rehearsal():
            renames = adopt(dry=True)
        print(f"plan {fingerprint(renames)}   (apply exactly this: adopt_all.py --plan {fingerprint(renames)})")
        return 0
    if plan_id is not None:
        with rehearsal():
            planned = adopt(dry=True, quiet=True)
        if fingerprint(planned) != plan_id:
            print(f"adopt_all: the sessions changed since the dry run (plan {plan_id}, "
                  f"now {fingerprint(planned)}); nothing was renamed. Run the dry run again.",
                  file=sys.stderr)
            return 3
    renames = adopt()
    if plan_id is not None and fingerprint(renames) != plan_id:
        print(f"adopt_all: the sessions changed during the run; it renamed {fingerprint(renames)}, "
              f"not plan {plan_id}.", file=sys.stderr)
        return 3
    return 0


def adopt(dry=False, quiet=False):
    """Rename every live session that still has a machine name; returns what was
    renamed as (session id, old name, new name)."""
    pool = roster()
    done = []
    skipped = 0
    # Live sessions only: a peer file its session left behind has nobody to
    # answer to the name.
    for rec in registry.live(cfg):
        path = Path(rec["path"])
        if rec.get("kind") not in NAMED_KINDS:
            continue
        # A background job carries a label with no nameSource, so roster
        # membership is the only signal that the name is already ours.
        if is_ours(rec, pool):
            skipped += 1
            continue
        if rec.get("nameSource") == "user":
            skipped += 1
            continue

        old = rec.get("name") or "?"
        new = pick(rec.get("cwd") or "", rec.get("sessionId") or "", rec)
        if not new:
            continue

        try:
            with path.open(encoding="utf-8") as fh:
                fresh = json.load(fh)
            if fresh.get("nameSource") == "user":
                continue
            # Not the session or the label we planned for: a relabel, or another
            # session's peer file under the same path. (The picker has by now
            # recorded `new` for this session, so ownership is not asked again.)
            if (fresh.get("name") != rec.get("name")
                    or fresh.get("sessionId") != rec.get("sessionId")):
                continue
            fresh["name"] = new
            fresh.pop("nameSource", None)
            tmp = path.with_suffix(".json.agent-names-tmp")
            with tmp.open("w", encoding="utf-8") as fh:
                json.dump(fresh, fh)
            os.replace(tmp, path)      # atomic: never a half-written peer file
        except (OSError, ValueError):
            continue
        cwd = (fresh.get("cwd") or "").replace(str(Path.home()), "~")
        if not quiet:
            print(f"  {'would rename ' if dry else ''}{old} -> {new}   ({cwd})")
        done.append((rec.get("sessionId") or "", old, new))

    if not quiet:
        verb = "would rename" if dry else "renamed"
        print(f"\n{verb} {len(done)}; left alone {skipped} already-named")
    return done


if __name__ == "__main__":
    sys.exit(main())
