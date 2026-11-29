# Context

Terms this repo uses, and that agentview and claude-boss use the same way.

**Session registry** — the peer files Claude Code writes, one per running
session, at `$CLAUDE_CONFIG_DIR/sessions/<pid>.json`. They are named by pid,
not by session id, and are not always removed when a session ends.
`scripts/registry.py` is the only reader; agentview and claude-boss carry a
vendored copy of it.

**Live session** — a registry record whose pid exists, whose `/proc/<pid>/stat`
start time equals the record's `procStart`, that is not a zombie, and that —
when started from a terminal (`entrypoint: cli`) — still has a controlling
terminal. A suspended (Ctrl-Z) session is live. A record without `procStart`
is not.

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
that name on every run, with no roster draw.

**Blocklist** — `agent-names/blocklist.txt`, names never to hand out. Subtracted
from the active roster; `Anna` blocks `Anna-2`. It outranks a remembered or
assigned name at the next pick. **A running session is left alone:** one whose
live peer record holds a name keeps it when that name is blocked later, however
it got it (picked, assigned, set with `agent-name set`). A job Claude Code
relabels gets its own name back. A resumed session is named only in its live
peer file, never in a leftover one. A new session never gets a blocked name.
