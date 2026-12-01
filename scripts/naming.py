#!/usr/bin/env python3
"""The naming policy: which names may exist, as one snapshot.

`Policy.load(settings)` reads the roster file, the work areas and the blocklist once
and answers every question the picker, the hook, the status line and
`adopt_all` used to answer for themselves from the same three files:

    pool             the names that may be handed out, in roster order
    allowed(name)    valid and not blocked (a suffixed `Anna-2` is Anna's)
    ours(name)       allowed, and on the roster, on an area roster, or suffixed
                     off one: a name this plugin could have given
    area_for(cwd)    the work area covering a directory, its roster minus the
                     blocked names
    residents        names kept for sessions started with CAN_NAME, from the
                     optional `residents.txt` beside `names.txt`
    is_reserved(n)   blocked, or a resident's: never handed to a session that
                     has no `CAN_NAME`, even while the resident is offline
    valid(name)      the one test a name passes before a model may see it

`blocklist.py` and `areas.py` stay as the readers of their files.
"""
import dataclasses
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


def by_person(rec):
    """Whether a person named this session with /rename (`nameSource: "user"`)."""
    return rec.get("nameSource") == "user"


def labelled_by_us(rec):
    """Neither Claude Code's own label nor a person's /rename: no `nameSource`.
    Display only (`roster.py`); whether a name is replaced is `needs_name`'s."""
    return rec.get("nameSource") is None


def needs_name(rec, policy, assigned="", fixed="", running=False):
    """Whether the name in this peer record is Claude Code's, not a person's.

    The one place the rule is decided: `claude_session` asks it for the hook,
    the status line and `adopt_all`, and nobody outside this module reads
    `nameSource`.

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
    if by_person(rec):
        return False
    source = rec.get("nameSource")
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


@dataclasses.dataclass(frozen=True)
class Settings:
    """Everything the environment tells the plugin, read once.

    `from_env` is the only place `CAN_NAMES`, `CAN_BLOCKLIST`, `CAN_AREAS`,
    `CAN_SEED` and `CAN_NAME` are read (the picker's command-line adapter also
    reads the per-session ones, `CAN_SESSION` and the like, into a `Request`).
    A file left `None` is the one under the state directory.

    name         the resident name (`CAN_NAME`): fixes a session's name
    seed         makes every random choice a function of the seed and the state,
                 so a preview and a run that ask about the same state agree
    lock_timeout seconds to wait for the picker's lock before giving up
    """
    cfg: Path
    names_file: Path = None
    blocklist_file: Path = None
    areas_file: Path = None
    residents_file: Path = None
    seed: str = ""
    name: str = ""
    lock_timeout: float = 5.0

    @classmethod
    def from_env(cls, environ=None, cfg=None, **more):
        environ = os.environ if environ is None else environ

        def path(key):
            return Path(environ[key]) if environ.get(key) else None

        return cls(cfg=Path(cfg or environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"),
                   names_file=path("CAN_NAMES"), blocklist_file=path("CAN_BLOCKLIST"),
                   areas_file=path("CAN_AREAS"), seed=environ.get("CAN_SEED") or "",
                   name=(environ.get("CAN_NAME") or "").strip(), **more)

    @property
    def state(self):
        return Path(self.cfg) / "agent-names"

    @property
    def roster_path(self):
        """The roster file: the one named, else the owner's, else the bundled one."""
        path = Path(self.names_file or self.state / "names.txt")
        return path if path.is_file() else BUNDLED

    @property
    def blocklist_path(self):
        return Path(self.blocklist_file or blocklist.path_of(self.cfg))

    @property
    def residents_path(self):
        return Path(self.residents_file or self.state / "residents.txt")

    @property
    def areas_path(self):
        return Path(self.areas_file or areas.path_of(self.state))


def _roster(path, ok=None):
    """The names in a roster file, in order, without comments or repeats."""
    ok = ok or roster_name
    seen, out = set(), []
    try:
        with Path(path).open(encoding="utf-8") as fh:
            for line in fh:
                name = line.strip()
                if (name and not name.startswith("#") and name not in seen
                        and ok(name)):
                    seen.add(name)
                    out.append(name)
    except (OSError, ValueError):       # unreadable, or not UTF-8: no names
        return []
    return out


class Policy:
    def __init__(self, pool, blocked, area_table, residents=()):
        self.blocked = blocked               # case-folded blocklist
        self.residents = frozenset(residents)
        self.reserved = frozenset(blocked) | {r.casefold() for r in self.residents}
        self.pool = [n for n in pool if n.casefold() not in self.reserved]  # the roster, minus blocked and resident names
        self.areas = area_table              # every area, rosters as written
        self.in_areas = areas.names(area_table)
        self._members = set(pool) | self.in_areas

    @classmethod
    def load(cls, source):
        """One snapshot of the three files `source` names: a `Settings`, or a
        config directory (the files under it, whatever the environment says)."""
        settings = source if isinstance(source, Settings) else Settings(cfg=Path(source))
        blocked = blocklist.load(settings.cfg, settings.blocklist_path)
        roster = _roster(settings.roster_path)
        pool = [n for n in roster if not blocklist.is_blocked(n, blocked)]
        residents = _roster(settings.residents_path, valid)   # no room for a suffix needed
        table = areas.load(settings.areas_path)
        table = {k: dict(a, roster=[n for n in a["roster"] if roster_name(n)])
                 for k, a in table.items()}
        return cls(pool, blocked, table, residents)

    def is_blocked(self, name):
        return blocklist.is_blocked(name, self.blocked)

    def on_roster(self, name):
        """The name, or the name it is suffixed off, is on a roster or an area roster,
        whether or not it can be drawn now (a resident's or blocked base still counts)."""
        return name in self._members or base_name(name) in self._members

    def is_resident(self, name):
        return (name or "").casefold() in {r.casefold() for r in self.residents}

    def is_reserved(self, name):
        """Blocked (an `Anna` also blocks `Anna-2`), or exactly a resident's name."""
        return self.is_blocked(name) or self.is_resident(name)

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

        The area's roster leaves out blocked and resident names: they stay in the file and
        in `in_areas`, so no other area takes them, but are never handed out.
        """
        name, area = areas.match(cwd, self.areas)
        if area is not None:
            area = dict(area, roster=[n for n in area["roster"] if not self.is_reserved(n)])
        return name, area
