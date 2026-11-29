#!/usr/bin/env python3
"""The naming policy: which names may exist, as one snapshot.

`Policy.load(cfg)` reads the roster file, the work areas and the blocklist once
and answers every question the picker, the hook, the status line and
`adopt_all` used to answer for themselves from the same three files:

    pool             the names that may be handed out, in roster order
    allowed(name)    not blocked (a suffixed `Anna-2` is Anna's)
    ours(name)       allowed, and on the roster, on an area roster, or suffixed
                     off one: a name this plugin could have given
    area_for(cwd)    the work area covering a directory, its roster minus the
                     blocked names
    residents        names kept for sessions started with CAN_NAME (none yet)

`blocklist.py` and `areas.py` stay as the readers of their files.
"""
import os
from pathlib import Path

import areas
import blocklist
from blocklist import base_name  # noqa: F401  (re-exported: the one definition)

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
                if name and not name.startswith("#") and name not in seen:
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
        return cls(pool, blocked, table)

    def is_blocked(self, name):
        return blocklist.is_blocked(name, self.blocked)

    def allowed(self, name):
        return not self.is_blocked(name)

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
