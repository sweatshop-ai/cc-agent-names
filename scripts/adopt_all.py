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
Every pick is seeded (one `Settings`, one seed, for the preview and the run), so
the same state gives the same names whichever run asks.

The preview ends with a plan id, a fingerprint of the renames it shows. Give it
back (`--plan ID`) and the real run first rehearses on a copy and refuses, with
nothing written, if sessions started, exited or took names since and it would
now rename something else. Without `--plan` the real run does whatever the state
is when it runs.
"""
import contextlib
import dataclasses
import hashlib
import shutil
import stat
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_session  # noqa: E402
import memory  # noqa: E402
import naming  # noqa: E402
import registry  # noqa: E402

# One Settings for the preview and the run: the seed is what makes them agree.
# CAN_NAME belongs to the shell this runs from, not to the sessions it adopts.
settings = dataclasses.replace(naming.Settings.from_env(), name="", seed="adopt-all")
cfg = settings.cfg
dry_run = "--dry-run" in sys.argv
plan_id = None
_args = sys.argv[1:]
if _args[:1] == ["--plan"] and len(_args) == 2 and _args[1] and not _args[1].startswith("-"):
    plan_id = _args[1]
elif _args not in ([], ["--dry-run"]):
    sys.exit("usage: adopt_all.py [--dry-run | --plan ID]")


def carries_its_name(rec):
    """Whether the session is left to its own hook: it carries the very name
    the picker recorded for it, or its process was named before a /clear.

    That is how a resident started with CAN_NAME (James, on no roster) is told
    from a session that merely carries a stranger's name: this command runs from
    another shell and cannot see the session's CAN_NAME. Everything else is
    `claude_session`'s to decide, as for the hook and the status line.
    """
    name = rec.get("name")
    if name and memory.remembered(rec.get("sessionId"), cfg) == name:
        return True
    # /clear: Claude Code may have put its label back over the name. The hook
    # restores it on the next prompt, and it knows CAN_NAME; adopt_all does not,
    # and would hand a resident off the roster a roster name instead.
    return memory.remembered_by_process(rec, cfg) is not None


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
    """Point this run, and its picks, at a copy of the state in tmp.

    The plugin's vendored packages and cache are no state, may hold dangling
    symlinks, and are left out. A symlink in the state is copied as the file it
    points to, never as a link: the pickers write into the copy, and a link
    would carry that write out to the real roster or another profile.
    """
    global cfg, settings
    for sub in ("sessions", "agent-names"):
        if (cfg / sub).is_dir():
            copy_state(cfg / sub, tmp / sub)
    (tmp / "sessions").mkdir(exist_ok=True)
    areas_file = settings.areas_file
    if areas_file:
        # Always inside the copy, present or not: a file that appears later is
        # not the one a picker should grow.
        if Path(areas_file).is_file():
            shutil.copy(areas_file, tmp / "areas-dry-run.json")
        areas_file = tmp / "areas-dry-run.json"
    cfg = tmp
    settings = dataclasses.replace(settings, cfg=tmp, areas_file=areas_file)


@contextlib.contextmanager
def rehearsal():
    """Run inside a throwaway copy of the state; this process's own is restored after."""
    global cfg, settings
    saved = (cfg, settings)
    tmp = Path(tempfile.mkdtemp(prefix="agent-names-dry-run-"))
    try:
        sandbox(tmp)
        yield
    finally:
        cfg, settings = saved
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
    done = []
    skipped = 0
    # Live sessions only: a peer file its session left behind has nobody to
    # answer to the name.
    for rec in registry.live(cfg):
        path = rec.pop("path")
        if carries_its_name(rec):
            skipped += 1
            continue
        old = rec.get("name") or "?"
        # Each session is named from its own directory and id, never this
        # command's: adopting a batch from one terminal must give each the name
        # its own project remembers. Only over the label the scan read, so a
        # rename the plan did not show is never written.
        named = claude_session.name_session(path, rec, settings, as_read=True)
        if not named.new:
            skipped += bool(named.name)
            continue
        cwd = (rec.get("cwd") or "").replace(str(Path.home()), "~")
        if not quiet:
            print(f"  {'would rename ' if dry else ''}{old} -> {named.name}   ({cwd})")
        done.append((rec.get("sessionId") or "", old, named.name))

    if not quiet:
        verb = "would rename" if dry else "renamed"
        print(f"\n{verb} {len(done)}; left alone {skipped} already-named")
    return done


if __name__ == "__main__":
    sys.exit(main())
