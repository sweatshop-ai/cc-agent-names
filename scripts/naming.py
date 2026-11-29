#!/usr/bin/env python3
"""The naming policy: which names may exist, as one snapshot.

`Policy.load(cfg)` reads the roster file, the work areas and the blocklist once
and answers every question the picker, the hook, the status line and
`adopt_all` used to answer for themselves from the same three files:

    pool             the names that may be handed out, in roster order
    allowed(name)    valid and not blocked (a suffixed `Anna-2` is Anna's)
    ours(name)       allowed, and on the roster, on an area roster, or suffixed
                     off one: a name this plugin could have given
    area_for(cwd)    the work area covering a directory, its roster minus the
                     blocked names
    residents        names kept for sessions started with CAN_NAME (none yet)
    valid(name)      the one test a name passes before a model may see it

`blocklist.py` and `areas.py` stay as the readers of their files.
"""
import os
from pathlib import Path

import areas
import blocklist
from blocklist import base_name  # noqa: F401  (re-exported: the one definition)

# The longest a name may be, and the longest a roster entry may be: an overflow
# suffix (`-2` to `-999`) adds at most four characters.
MAX_NAME = 32
MAX_ROSTER_NAME = 28


def valid(name):
    """Whether a name may be shown to a model and written into a record.

    The first character is a letter, the rest are letters, decimal digits,
    underscore or hyphen, at most 32 in all. Unicode letters pass (`Zoë`);
    superscripts and other numerals that are not decimal digits do not. No
    whitespace, quotes, braces, colons, newlines or control characters, so a
    name can never carry a sentence into a prompt.
    """
    if not isinstance(name, str) or not 1 <= len(name) <= MAX_NAME:
        return False
    return name[0].isalpha() and all(c.isalpha() or c.isdecimal() or c in "_-" for c in name)


# What Claude Code calls a session it named itself. A background job carries no
# nameSource at all: for it the test is that its label is not one of ours.
MACHINE_SOURCES = ("derived", "auto", "collision")


def needs_name(rec, policy, assigned="", fixed="", running=False):
    """Whether the name in this peer record is Claude Code's, not a person's.

    The one place the rule is decided; the hook, the status line and `adopt_all`
    ask it and nobody else reads `nameSource`.

    - A name set with /rename (`nameSource: "user"`) is never touched.
    - `fixed` (CAN_NAME) and `assigned` (given from outside) are what the session
      is called: any other name gives way.
    - A name on the blocklist that the session already holds is kept: an
      established name (not a machine label) is left alone, and so is any name
      held by a process we already named (`running`: /clear changes the id, not
      the process). The blocklist outranks a name only when a session needs one.
    - Otherwise a machine label gives way, and so does any name that is not ours
      (a suffix such as `Leila-2` is ours when its base is).
    """
    source = rec.get("nameSource")
    if source == "user":
        return False
    name = rec.get("name") or ""
    if fixed:
        return name != fixed
    if assigned:
        return name != assigned
    machine = source in MACHINE_SOURCES
    if name and policy.is_blocked(name) and (running or not machine):
        return False
    if machine:
        return True
    return not policy.ours(name)


def roster_name(name):
    """A name a roster may hold: valid, with room left for an overflow suffix."""
    return valid(name) and len(name) <= MAX_ROSTER_NAME


BUNDLED = Path(__file__).resolve().parent.parent / "data" / "names.txt"


def names_path(cfg, environ=None):
    """The roster file: `CAN_NAMES`, else the owner's, else the bundled one."""
    environ = os.environ if environ is None else environ
    path = Path(environ.get("CAN_NAMES") or (Path(cfg) / "agent-names" / "names.txt"))
    return path if path.is_file() else BUNDLED


def _roster(path):
    """The names in a roster file, in order, without comments or repeats."""
    seen, out = set(), []
    try:
        with Path(path).open(encoding="utf-8") as fh:
            for line in fh:
                name = line.strip()
                if (name and not name.startswith("#") and name not in seen
                        and roster_name(name)):
                    seen.add(name)
                    out.append(name)
    except OSError:
        return []
    return out


class Policy:
    def __init__(self, pool, blocked, area_table, residents=()):
        self.pool = pool                     # the roster, blocked names removed
        self.blocked = blocked               # case-folded blocklist
        self.areas = area_table              # every area, rosters as written
        self.in_areas = areas.names(area_table)
        self.residents = frozenset(residents)
        self._members = set(pool) | self.in_areas

    @classmethod
    def load(cls, cfg, names=None, blocklist_file=None, areas_file=None):
        """One snapshot of the files under `cfg`.

        The three paths default to where the environment points (`CAN_NAMES`,
        `CAN_BLOCKLIST`, `CAN_AREAS`), then to the state directory.
        """
        state = Path(cfg) / "agent-names"
        blocked = blocklist.load(cfg) if blocklist_file is None else _blocked_of(blocklist_file)
        roster = _roster(names if names is not None else names_path(cfg))
        pool = [n for n in roster if not blocklist.is_blocked(n, blocked)]
        table = areas.load(areas_file if areas_file is not None else areas.path_of(state))
        table = {k: dict(a, roster=[n for n in a["roster"] if roster_name(n)])
                 for k, a in table.items()}
        return cls(pool, blocked, table)

    def is_blocked(self, name):
        return blocklist.is_blocked(name, self.blocked)

    def allowed(self, name):
        """Valid, and not blocked."""
        return valid(name) and not self.is_blocked(name)

    def ours(self, name):
        """A name this plugin could have handed out, and may still.

        On the roster or an area roster, or suffixed off one (`Anna-2` when the
        roster was spent), and not blocked. A name another tool or a person
        gave is not ours.
        """
        name = name or ""
        return self.allowed(name) and (name in self._members or base_name(name) in self._members)

    def area_for(self, cwd):
        """(name, area) of the work area covering cwd, or (None, None).

        The area's roster leaves out blocked names: they stay in the file and
        in `in_areas`, so no other area takes them, but are never handed out.
        """
        name, area = areas.match(cwd, self.areas)
        if area is not None:
            area = dict(area, roster=[n for n in area["roster"] if not self.is_blocked(n)])
        return name, area


def _blocked_of(path):
    try:
        with Path(path).open(encoding="utf-8") as fh:
            lines = [ln.strip() for ln in fh]
    except (OSError, UnicodeError):
        return set()
    return {ln.casefold() for ln in lines if ln and not ln.startswith("#")}
