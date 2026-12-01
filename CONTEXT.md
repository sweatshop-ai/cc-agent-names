# Context

Terms this repo uses, and that agentview and claude-boss use the same way.

**Session registry** — the peer files Claude Code writes, one per running
session, at `$CLAUDE_CONFIG_DIR/sessions/<pid>.json`. They are named by pid,
not by session id, and are not always removed when a session ends.
`scripts/registry.py` is the only reader; agentview and claude-boss carry a
vendored copy of it.

**Live session** — a registry record whose pid exists, whose process start time
(`/proc/<pid>/stat`, or `LC_ALL=C TZ=UTC ps -o lstart=` where there is no /proc) equals the
record's `procStart`, that is not a zombie, and that —
when started from a terminal (`entrypoint: cli`) — still has a controlling
terminal. A Codex record that names a terminal client (`clientPid`,
`clientStart`) is live only while that client is too, by the same two tests: a
Codex session outlives its terminal in the app-server, so the app-server's pid
says nothing about it. A suspended (Ctrl-Z) session is live. A record without
`procStart` is not.

**Name** — the `name` field of a registry record. This plugin picks it and
writes it; others read it, and set it only through `bin/agent-name`.

**Assigned name** — a name given to a session from outside the plugin
(`agent-name set`), by the boss or by agentview's restore. Remembered with
`assigned: true`; the hook never replaces it and a resume gives it back. It
need not be on the roster.

**Work area** — a client folder or a repo family, declared in `areas.json` by
path globs, so every worktree of it counts as the same place. A session under
an area takes a name from its area roster instead of the project's.

**Area roster** — an area's names, in order (the plain *roster* is the
whole pool of names, `names.txt`). The next session takes the first free
one; a spent roster grows by a name no area holds, kept for good.

**Resident** — a session whose environment carries `CAN_NAME`: it registers as
that name on every run, with no roster draw. `agent-names/residents.txt`
reserves resident names: no other session is given one while the resident is
offline.

**Blocklist** — `agent-names/blocklist.txt`, names never to hand out. Subtracted
from the active roster; `Anna` blocks `Anna-2`. It outranks a remembered or
assigned name at the next pick. **A running session is left alone:** one whose
live peer record holds a name keeps it when that name is blocked later, however
it got it (picked, assigned, set with `agent-name set`). A job Claude Code
relabels gets its own name back. A resumed session is named only in its live
peer file, never in a leftover one. A new session never gets a blocked name.

**Naming policy** — everything that decides which names may exist: the roster,
the area rosters, the blocklist, the residents, and what counts as a valid
name. It is read as one snapshot, so every caller applies the same rules.

**Valid name** — a name that may reach a model's context: it starts with a
letter, continues with letters, digits, `_` or `-`, and is at most 32
characters. A name that is not valid is never handed out, and `agent-name set`
refuses it.

**Pick** — the choice of a name for a session that needs one, and the warnings
that came with it. A session that already holds a name of the plugin's is not
picked for.

**Reservation** — a name the picker has just handed out, held in
`reservations.json` for the moment before the session's peer file says so. It
belongs to the session it was picked for, and to that process's earlier ids
(`/clear`); for everyone else the name counts as taken. It is released as soon
as the name is in the peer file, and expires after 30 seconds when nobody
releases it (the shell wrapper picks before Claude Code has written a file).

**Naming a session** — everything around a pick for a Claude session, done in
one place (`claude_session.name_session`) for the hook, the status line and
`adopt_all`: decide whether the record needs a name of ours, pick, write it
into the peer file if it still needs one, release the reservation, and carry
the name across `/clear`. It returns the name, the warnings, and whether the
name is new to the session; it never raises. A pick is one step of it.
Writing a name a person or tool chose (`agent-name set`) is the other
operation: it writes unless the session was named with `/rename`.

**Role label** — `[boss]` or `[concierge]`, printed by the status line after the
name for the owner's eyes. Never stored in the peer record: the name stays bare,
and `SendMessage` resolves it as such.
