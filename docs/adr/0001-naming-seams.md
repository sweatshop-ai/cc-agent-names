# Naming policy, picking and session memory are separate modules behind in-process interfaces

Status: accepted

The rules for which names may exist, the choice of a name, and the memory of what a session was called are spread over `pick_name.py`, `session_start_name.py`, `statusline.py`, `adopt_all.py`, `agent_name.py` and `codex_session.py`. Each caller re-derives the roster, re-implements "is this name ours", and starts `pick_name.py` as a subprocess configured through `CAN_*` environment variables. We decided on four modules with the seams below. This is a design record: the code changes in ticket 10, in steps that each keep the tests green.

## What the review found

- **The roster is built three times.** `pick_name.load_pool`, `session_start_name.roster` and `adopt_all.roster` read the same files. Only the first applies the blocklist, so the hook and `adopt_all` disagree with the picker about what "ours" means.
- **"Is this name a machine label?" is written three times.** The `MACHINE` tuple and the `nameSource` tests sit in the hook, the status line and `adopt_all`. The same test decides whether a running session is renamed (R6).
- **The picker's interface is its environment.** `CAN_CWD`, `CAN_SESSION`, `CAN_PID`, `CAN_PROCSTART`, `CAN_NAME` and `CAN_SEED` are read at import time into module globals (`cfg`, `state`, `names_file`). Four callers each assemble that environment by hand, one of them strips `CAN_NAME` from it, and none can read the picker's `stderr` back (the hook discards it, which is why the resident clash warning never reaches anyone).
- **`main()` in `pick_name.py` is 160 lines** that read state, decide and write state in one pass under one lock. The decision cannot be tested without files.
- **The picker depends on `agent_name`'s internals.** `pick_name` imports `agent_name.claim`, and `agent_name` imports `areas` and `blocklist`: the memory of what a session was called has no module of its own.
- **`registry` has no public interface for a second client.** `codex_session.py` calls `registry._stat` and `registry._read`. `by_pid` and `own` see only `<pid>.json`, so `whois` cannot see a Codex session (ticket 13).
- **Nothing validates a name before it reaches model context.** A line in `names.txt`, an area roster entry, `CAN_NAME` or `agent-name set NAME` is interpolated as-is into the `additionalContext` the hook returns (`context()`), and into the Codex hook's output. A name with a newline or a sentence in it becomes an instruction to the model.
- **Library modules extend `sys.path` themselves** (seven files). That works but hides the import graph.

## Decision

Four modules. Callers cross each interface; tests cross the same interface.

1. **`registry`** (exists, widened). Reads peer records of every client. Adds a public process interface, `process(pid)` (state, parent, start time, terminal, or `None`) and `ancestors(pid)`, so no client touches `_stat` or `_read`. Adds `sessions_of(pid)`, every live record under a pid, Claude and Codex, so a lookup that finds two says so instead of choosing. Existing public names (`live`, `by_sid`, `by_pid`, `own`, `is_live`, `records`, `transcript_of`, `config_dir`) keep their signatures, because agentview and claude-boss vendor this file. `registry` still only reads: the Codex adapter keeps writing its own `codex-<pid>-<sid>.json` files.
2. **`naming`** (new). The naming policy as one snapshot: `Policy.load(cfg)` reads the roster file, the areas, the blocklist and the resident list once, and answers `valid(name)`, `allowed(name)` (valid and not blocked), `ours(name)` (on the roster, an area roster or suffixed off one), `pool`, `area_for(cwd)` and `residents`. It also owns `needs_name(rec, policy, assigned, fixed)`, the one place that decides whether a record's current name is ours to replace. `blocklist.py` and `areas.py` stay as its file readers.
3. **`memory`** (new, extracted from `pick_name` and `agent_name`). What was called what: `sessions.json`, `projects.json`, `reservations.json`, the lock, `claim`, `carry`, `told`, `release`. One interface, `with memory.locked(cfg) as m:`, so the picker and `agent-name` use one lock and one set of writes.
4. **`pick_name`** (becomes a module with a function). `pick(request, settings) -> Pick(name, warnings)`, where `request` is cwd, session id, process identity and an optional resident name, and `settings` is the configuration the picker runs under: the state directory, the roster, blocklist and areas files, the random seed, and a lock timeout. `naming.Settings.from_env(environ)` builds it from `CLAUDE_CONFIG_DIR`, `CAN_NAMES`, `CAN_BLOCKLIST`, `CAN_AREAS` and `CAN_SEED`, so an in-process caller keeps the overrides and the seed that make `adopt_all`'s preview and run agree (it passes the same settings to both). The lock timeout replaces the subprocess timeouts of today (5 s in the status line, 8 s in the hook, 20 s in the Codex hook): a process holding `pick.lock` makes `pick` raise `Busy` instead of stalling its caller. Inside, `decide(policy, snapshot, request)` is a pure function over the policy, the live names, the reservations and the remembered state; the only work left around it is reading the snapshot and writing the result under the lock. `python3 pick_name.py` remains as a command-line adapter that builds `Settings` and the request from the `CAN_*` variables and prints the name, for shells and for tests that start it as a process. Only `Settings.from_env` and that adapter read `CAN_*`.

The hook, the status line, `adopt_all` and the Codex hook become adapters: each reads its own client's records, builds a request, calls `pick`, and writes the name into its client's record. Each wraps the call so a failure, including `Busy`, never blocks a session, as the hooks do today.

### Where a name is validated

One predicate, `naming.valid(name)`: the first character is a letter (`str.isalpha()`), the rest are letters, decimal digits (`str.isdecimal()`), underscore or hyphen, at most 32 characters in all. Unicode letters are allowed; superscripts and other non-decimal numerals are not. No whitespace, quotes, braces, colons, newlines or control characters. It is applied at four points, so no path reaches model context unchecked:

- **When the policy loads:** a roster, area roster or resident entry that is not valid is dropped, so it can never be drawn. A roster entry is also dropped when longer than 28 characters, so that an overflow suffix (`-2` to `-999`) keeps the name within 32. This covers the bundled `names.txt` and the owner's own.
- **At the entrances that bypass the roster:** `agent-name set` refuses an invalid name (exit 1, nothing remembered, as it does for a blocked one), and `CAN_NAME` is refused by the picker as a blocked resident is today.
- **At the exits of the picker:** `pick` checks the name it is about to return, overflow suffixes included, and a name restored from `sessions.json` or `projects.json` (a remembered one, or an assignment stored before the upgrade) is treated like a blocked one: dropped, and the session is picked for afresh.
- **At the last step:** the hook's `context()` and the Codex hook's message refuse an invalid name and say nothing, so a record written by another tool cannot be echoed to the model either.

The blocklist is not validated: its entries are compared, never emitted.

## Considered options

- **Keep `pick_name.py` as the subprocess seam, and only de-duplicate the roster.** Rejected: the environment stays the interface, stderr stays unreadable, and the `decide` logic stays untestable without files. Four callers keep four copies of the environment.
- **Pass the picker its input as JSON on stdin and read JSON back.** Rejected: it fixes the readable-output problem and keeps a process per pick. The status line renders constantly and starts a Python interpreter per adoption; in-process removes that cost. Ticket 10 measures it before and after.
- **One `naming` module holding policy, picking and memory.** Rejected: that is the file `pick_name.py` already is. The three concerns change for different reasons (what is allowed, how a name is chosen, what is remembered), and `agent-name` needs the memory without the choice.
- **A `Store` interface with a fake adapter for tests.** Rejected: one real adapter would make it a hypothetical seam. Tests use a temporary state directory, which they already do. If a second store appears (a shared database for several machines), the seam is `memory`'s interface.
- **Make `scripts/` a Python package.** Rejected: `registry.py` is vendored as a single file by two other projects, and the hooks run as scripts from the plugin root. Entry points keep their one `sys.path` line; library modules stop adding it.
- **Split `statusline.py` (315 lines) and `pick_name.py` for size.** Rejected for `statusline.py`: its length is widget rendering, which has one implementation and no seam. Only its naming code (`adopt`, `session_name`) moves behind `pick`. `pick_name.py` shrinks because of the split above, not for its own sake.
- **Validate only in the hook's `context()`.** Rejected: an invalid name would still be written to the peer record and shown to every other session and tool. The gate that matters is where a name enters, with the last step as a backstop.

## Decisions on the open risks

- **R5, Codex taking an offline resident's name; the clash warning swallowed.** Decision: the policy knows residents from an optional `agent-names/residents.txt` (one name per line, as `names.txt`). A resident name is reserved the way a blocked one is: it is not drawn, restored from memory, or reached by an overflow suffix (`Anna-2` for a resident `Anna-2` is skipped) for any session without `CAN_NAME`, Claude or Codex, even while the resident is offline, and `agent-name set` refuses it. `CAN_NAME` itself takes a resident's name. Without the file nothing changes. The warning for a resident that finds its name held becomes `Pick.warnings`, and the hook puts it in the session's `additionalContext` instead of discarding it. Ticket 10 builds the interface (`Policy.residents`, `Pick.warnings`, empty by default); ticket 13 reads the file, fills them and writes the tests.
- **R6, a running session renamed by a blocklist change (ticket 14).** Decision: a session whose peer record holds a name is left alone, blocked or not. The blocklist outranks a remembered or assigned name only when the session needs a name, at its next pick. `needs_name` is the one place this is decided, so the three paths ticket 14 fixes (the relabelled job, the resumed session's stale record, the blocked off-roster assigned name) cannot diverge again. Ticket 14 states the rule in `CONTEXT.md` and the README; ticket 10 moves it behind `needs_name` without changing it, and starts after ticket 14 has merged.
- **R13, two profiles sharing one `CLAUDE_CONFIG_DIR`.** Decision: supported, as one namespace. Both read the same `sessions/`, `agent-names/` and `pick.lock`, so drawn names are unique across them and one profile's reservation is seen by the other. The one exception is R5's: a resident started with `CAN_NAME` keeps its name even when another session holds it, and the clash is returned as a warning, never silent. Per-profile overrides (`CAN_NAMES`, `CAN_BLOCKLIST`, `CAN_AREAS`) still apply to the profile that sets them: two profiles can hold different policies over one namespace, and the owner who sets them accepts that. Explicit non-goals: profiles with different config directories never see each other, so the same name can run in both; a config directory on a network filesystem or shared between machines, because the lock is `flock` on one host.

## Consequences

- Ticket 13 designs the Codex lookup on `registry.sessions_of` and `registry.process`, and fills `Policy.residents` and `Pick.warnings`. It needs no private `registry` function.
- Validation is the one deliberate behaviour change in ticket 10. A name in a roster that fails it stops being handed out, where today it is.
- Seed and overrides travel in `Settings`, so an in-process `adopt_all` preview and run still agree.
- Moving the picker in-process changes its failure mode: an exception no longer ends a child process. Every adapter keeps its catch-all.
- `CONTEXT.md` gains the terms **Naming policy**, **Valid name** and **Pick**.
