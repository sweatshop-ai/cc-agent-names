# Changelog

## Unreleased

- **README no longer claims the hook path works on Windows**: the hook imports `fcntl` (in `memory.py`), which native Windows lacks, so it fails at import there. Requirements now say Linux and macOS, with WSL as Linux.

## 0.11.1 (2026-12-01)

- **`statusline.py --add` no longer deletes the inner status line from `agent-names/config.json`**: where an older `install.sh` had left `statusline`, `statusline_original` and `fast`, `--add` removed all three, so the bar shrank to the name alone and the user's own command was lost. `--add` now writes only the `statusLine` key of `settings.json`, and `--remove` takes only that key out, so both files come back as they were.

## 0.11.0 (2026-12-01)

- **A plugin install can put the name in the status line with one command**: Claude Code takes no `statusLine` from a plugin, so the first session after a user-scope install says to run `agent-names/statusline.py --add`. It adds the line only where there is none (backup `settings.json.bak-an`) and keeps working across plugin updates; `--remove` or `./uninstall.sh` takes it out. The hook itself never writes `settings.json`. The shipped hook command now runs from a path with a space.
- **On macOS, two live sessions no longer get the same name (#1)**: liveness was read from `/proc`, which macOS does not have, so every record read as not live and only the 30-second reservation kept a name from being handed out twice. `registry.process` now reads `/proc/<pid>/stat` where there is one and asks `ps` where there is none, matching `procStart` in the form Claude Code writes there. On macOS the status line starts one `ps` per render for a session it has to look up. The Codex adapter is still Linux only.
- **The "take any record" fallbacks are for native Windows only**: on macOS the SessionStart hook and `registry.own_sessions` require a live record, as on Linux. Windows has no way to ask, and no process is ever signalled there.
- **The macOS CI job is blocking.**

## 0.10.0 (2026-12-01)

- **One adapter names a Claude session**: the SessionStart hook, the status line, `adopt_all` and `agent-name set` now go through `scripts/claude_session.py` (`name_session`, `set_name`) instead of each reading the peer record, picking, writing and releasing on their own. Only `naming.py` reads `nameSource`.
- **The status line and `adopt_all` no longer leave a reservation behind**: they release it once the name is in the peer file, as the hook did, so a name they hand out is not locked away from the next launch for 30 seconds. They also carry the name across `/clear`.
- **An empty `CLAUDE_CONFIG_DIR` is the default directory for the status line too**: it used to read it as the current directory.
- **The status line names any record Claude Code labelled**, background jobs included, by the same test as the hook.
- **A resident is no longer warned about its own reservation after `/clear`**: `/clear` gives the session a new id, and the hook took the reservation the same process made under its earlier id for another session's. `memory.held_by_others` now answers which names other sessions hold, for the picker and the hook alike, and the hook no longer reads `reservations.json` itself.

## 0.9.1 (2026-11-30)

- **A Codex session's name is released when its terminal closes (#35)**: Codex keeps a session in its app-server after the terminal that opened it exits, and it does not run `SessionEnd` then (the hook runs on archive or delete, on a normal Codex close, or 30 idle minutes after the last client leaves). The record was filed under the app-server's pid, which stays alive, so a finished session held its name for as long as the server ran. The record now also names the terminal client (`clientPid`, `clientStart`): the `codex` ancestor that has a controlling terminal, or else the newest unclaimed `codex` terminal process in the session's cwd. `registry.is_live` and `own_sessions` require that client to be alive, so a finished session stops holding its name and `whois` stops counting it.
- **Codex records of finished sessions are swept**: each Codex hook deletes the `codex-*.json` records that are no longer live (dead app-server pid, as the pre-0.9.0 record was, or dead client). Claude's peer files are never touched.

## 0.9.0 (2026-11-30)

- **Residents' names stay reserved while they are offline (R5)**: an optional `agent-names/residents.txt` (one name per line) keeps those names out of the pool, area rosters, remembered names and overflow suffixes for every session without `CAN_NAME`, Claude or Codex, and `agent-name set` refuses them. `CAN_NAME` itself still takes the name. A resident whose name another session has only reserved (its record not written yet) now gets the clash warning too, not only one whose name a live session holds.

- **Shorter texts for agents**: the context a session receives at start is 51
  tokens instead of 75 (187 characters instead of 314, `cl100k_base`), with the
  same name, address and reply rule. The `agent-names` skill is rewritten against
  the code as it is now: one section less on what earns a name, the project and
  roster details left to the README, the role label explained. The repo gains
  `AGENTS.md` and `CLAUDE.md` (tests, release, public repo) and a `CONTEXT.md`
  entry for the role label.
- **Names are validated before a model can see them**: a name is a letter
  followed by letters, digits, `_` or `-`, at most 32 characters (Unicode names
  such as `Zoë` pass). A roster or area line that is invalid or longer than 28
  characters is dropped; `agent-name set`, `CAN_NAME`, a name restored from the
  state files, a name in a peer record and the name either hook tells the session
  are refused when invalid, so a line in a roster can no longer put a sentence
  into a session's context. `agent-name set` exits 1 and remembers nothing.
- **The picker is a function** (`docs/adr/0001-naming-seams.md`): `pick_name.pick(request,
  settings)` returns a name and its warnings, `decide` is the choice with no file in
  sight, and `naming.Settings.from_env` is the one place the `CAN_*` files and seed are
  read. The hook, the status line, `adopt_all.py` and the Codex hook call it in process
  instead of starting `pick_name.py`; `python3 pick_name.py` stays as the command-line
  adapter. A held lock gives no name rather than a hang. A resident's clash with a live
  session now reaches the session's context, not only stderr. One naming policy
  (`naming.Policy`) and one rule for "does this session need a name" (`naming.needs_name`)
  replace the copies in the hook, the status line and `adopt_all.py`; state files and
  the lock live in `memory`. No other behaviour change.
- **`whois` and `registry.own()` see Codex sessions**: `own_sessions(pid)` lists every record of the session a process runs under, and `own()` answers None when there are several (two Codex threads under one app-server), never the newest. A record counts only when its `procStart` matches the process, so a leftover file on a reused pid no longer answers, and a session that is pid 1 is found. `whois` with no argument says why when it cannot tell.
- **`registry` has a public process interface**: `process(pid)`, `ancestors(pid)`
  and `sessions_of(pid)` (every live record under a pid, Claude and Codex). The
  Codex hook no longer calls the module's private functions, and a test fails if
  any script does. No behaviour change; existing names keep their signatures.
- **A running session keeps its name when the blocklist changes (#14)**: a job
  Claude Code relabels after its name was blocked gets that name back instead of
  a new one; blocking an off-roster name set with `agent-name set` no longer
  renames the running session; a resumed session's leftover peer file is never
  written to or announced to, the hook waits for the live one.
- **A session keeps its name across `/clear`** (#5): `/clear` gives the running process a new
  session id and Claude Code puts an assigned name back to a derived label. The hook now carries
  the name over when the same process (pid and start time) turns up under a new id.
- **`adopt_all.py` no longer renames a resident (#17)**: a live session the
  picker named off-roster, such as one started with `CAN_NAME=James`, is ours
  and is left alone.
- **`adopt_all.py --dry-run` is what the real run does (#18)**: picks are seeded
  by session id, so the same registry state gives the same names. The preview
  ends with a plan id; `adopt_all.py --plan ID` rehearses first and refuses,
  writing nothing, if the sessions changed since the preview. The preview's
  copy of the state follows symlinks instead of keeping them.

### 0.9.0: names you never want handed out

- **`~/.claude/agent-names/blocklist.txt`.** One name per line, same syntax as
  `names.txt`, case-insensitive. It is subtracted from the active pool, bundled
  or your own, so a colleague's first name stays out without copying the whole
  roster into your own `names.txt` and losing every name added by upgrades.
- Blocking `Anna` also blocks `Anna-2`, the overflow name.
- A work area's roster skips a blocked name, and a blocked name never joins a
  roster. `CAN_NAME` set to a blocked name is refused: nothing is handed out.
- A project's remembered name, or a session's own (assigned or picked), that is
  now blocked is not handed back; the next pick chooses another.
- `agent-name set` refuses a blocked name: exit 1, nothing remembered.
- A running session keeps its name until it ends.

### Also

- **Codex sessions get a name from the shared registry**: `scripts/codex_session.py`
  reserves one on `SessionStart` and releases it on `SessionEnd`; a bad session id or
  a missing Codex process is a one-line error. See "Codex sessions" in the README.
- **The status line labels a boss and a concierge**: `Anton [boss]`, `Fatima [concierge]`.
  Display only; the name in the peer record, `ListAgents` and `SendMessage` stays bare.

## 0.8.0

Names per work area: the same people come back to the same client.

- **`areas.json`** maps path globs to an area with a small roster. A session
  anywhere under an area, in any worktree, takes the roster's first free name;
  a parallel session takes the next; a spent roster grows by a free name that
  stays in it for good, never a suffix. A path no area covers is named per
  project as before, and without an `areas.json` nothing changes.
- **`CAN_NAME`** in a session's environment fixes its name on every run, for a
  resident such as a nightly `claude -p` service.
- **`agent-name areas --from-projects`** prints a proposed `areas.json` from
  today's `projects.json`, which it only reads.

## 0.7.1

The `agent-names` skill description is shorter: 412 → 141 characters.

Claude Code lists every skill's description in every session, so each character
is paid on every turn. The description now leads with its triggers, one per
case: "who am I", "who's running on what", a name the user says that the session
does not know (dictated text included), and a peer name that looks
machine-made. "what's my name" is the first case said twice; "list the agents",
"who is working on X" and "about to message a peer and need its name" are the
second.

## 0.7.0

A name given to a session from outside the plugin is kept.

- **`agent-name set <session-id> <name>`**, on the PATH of every session.
  The boss named workers by writing the peer file itself, and the hook took a
  name that was not on the roster for Claude Code's own label: it was replaced
  on the next prompt. A roster name survived the prompt but not a resume,
  because only the hook's own pick was remembered. An assigned name is now
  remembered as such, left alone by the hook, and handed back on resume.
- **`agent-name get` and `agent-name forget`.** Other tools stop reading and
  writing `agent-names/sessions.json`; it is this plugin's own file.
- A name set with `/rename` is still never overwritten.

## 0.6.0

Only a live session holds a name, and every script reads Claude Code's session
registry the same way.

- **A name held by a leftover peer file is free again.** Claude Code does not
  always remove `sessions/<pid>.json` when a session ends, and a file was
  enough to keep its name taken. A session is now live only when its pid
  exists with the start time the file records (`procStart`), it is not a
  zombie, and a terminal session still has its terminal. A suspended (Ctrl-Z)
  session is live.
- **A resumed session is named in its own peer file.** A resume gets a new pid
  while the previous run's file can linger under the same session id; the hook
  wrote the name into whichever the directory listing met first, and the
  resumed session stayed unnamed.
- **`roster.py` marks your own session again.** It looked for
  `CLAUDE_SESSION_ID`, which Claude Code never sets.
- **`scripts/registry.py`** is the one reader of the registry: `live()`,
  `by_pid()`, `by_sid()`, `own()`, `transcript_of()`, and a CLI for shell
  scripts. agentview and claude-boss carry a vendored copy. `CONTEXT.md`
  defines the terms.
- **Removed `optional/hook-mode` and `scripts/lib.sh`**, the older hook path
  with its own `registry.json`. It could not run beside the main path.
  `uninstall.sh` still unwires an old registration of it.

## 0.5.0

The plugin moves to the sweatshop-ai org, and a session stops being renamed
mid-conversation.

- **The plugin lives at `sweatshop-ai/cc-agent-names` now.** The repo moved out
  of its earlier org, so the marketplace is named `sweatshop-ai` and the
  install line is `/plugin install agent-names@sweatshop-ai`. GitHub redirects
  the old URL, so existing clones and `git pull` keep working untouched. Anyone
  who added the marketplace under the old name has to add it again -- a
  marketplace name is an identifier, not a link, and nothing redirects it.
- **A session keeps one name for its whole life.** Claude Code rewrites the peer
  record on its own schedule, and a rewrite puts a derived name back, which made
  the session eligible for naming a second time. Nothing tied that second pick to
  the first, so it drew again at random and a session peers already knew by name
  began answering to another one. Across 2206 transcripts, 10 sessions had been
  told two or more names; one ran through four in four hours while a sibling
  session in the same project held the name that project remembers. What a
  session was called is now remembered by session id, ranked above project
  stickiness, and handed back on any later pick. It stays a preference -- a name
  a live session actually holds is still off limits.
- **Three other paths picked from scratch too.** `adopt_all.py` passed the
  session's directory but not its id. The statusline passed neither, so every
  render of a machine-named record was an independent draw. A session's own
  reservation also counted against it, which pushed it off the name it had just
  chosen when it was adopted twice inside the 30-second window; reservations now
  record who made them, and honour the older bare-timestamp format on the way in.
- **A session's own peer record no longer counts against it.** A `collision` or a
  re-derived label asks for a rename while the record still holds our name, and
  that name being in the taken set guaranteed the session was moved off it.
- `tests/test_naming.py` covers the five cases, driving the hook and the
  statusline across a session's whole life rather than a single firing.

- **The skill says which worker a job wants.** It covered naming and messaging
  sessions and said nothing about subagents, so a session with idle named peers
  could reasonably launch its own workers instead. A new *Peers or subagents*
  section puts the two `ListAgents` lists side by side, says when each is right,
  and makes the rule explicit: if the user names sessions, use those sessions.
- **The skill fires on a name it does not recognise.** Its triggers assumed you
  already knew you needed a peer's name. A name in the user's message is now one
  of them, dictated text included -- two first names buried in a garbled voice
  prompt read as transcription noise, which is when a `ListAgents` call is worth
  more than an interpretation.
- **One test says what gets a name.** A name is worth having when the thing
  outlives its opening task. A subagent never does, so its label is true for its
  whole life and a first name would only add a lookup; a session does, which is
  why its name has to survive the drift its title follows. `bg` jobs sit on the
  session side for the same reason. The skill and the README used to give the
  weaker reason -- that a task label says more than a first name -- and the
  README's version of it was wrong for `bg` jobs, which this plugin does name.

- **The shell wrapper picks its branch by shell, not by guesswork.** It tested
  `BASH_SOURCE` to decide whether it was in bash, which worked but leaned on
  zsh happening to return empty for an unset bash array. It now reads
  `ZSH_VERSION` / `BASH_VERSION`. Behaviour in bash and zsh is unchanged --
  verified under bash 5.2 and zsh 5.9.
- **Sourcing from a third shell no longer dies on `Bad substitution`.** dash is
  `/bin/sh` on Debian and Ubuntu, and the old bash test was a parse error there,
  which aborted the file before its own fallback could run. Unrecognised shells
  now get one line on stderr and an untouched `claude`.
- **An unresolvable plugin root says so.** It used to export an empty root and
  leave a wrapper that started every session unnamed, silently, forever.
- `tests/test_shell_init.py` covers all of the above, per shell, asserting on
  the name that actually reached the `claude` process.

## 0.4.0

Sessions are named by a `SessionStart` hook instead of a shell wrapper, and a
name now stays with a project.

- **Named everywhere.** The hook ships inside the plugin and fires wherever
  Claude Code runs: terminal, IDE extensions, the desktop app, the web. The
  installer no longer edits your shell rc unless you ask it to (`SHELL_RC=1`),
  and the hook path works on Windows.
- **The session knows its own name.** It arrives as injected context, so a
  session answers "what's your name" and signs its replies to peers, instead of
  only appearing in a statusline it cannot read.
- **Names stay with a project.** Remembered per git top level, so "Oskar wrote
  this" survives a restart. A preference, never a reservation: a remembered name
  is only handed out when no live session holds it.
- **`scripts/whois.py`** resolves a peer's real name from the address on its
  message, and its own name when called with no argument.
- The bundled skill teaches both: resolve an incoming sender, and trust the peer
  file over a stale self-row.

Known limit: Claude Code fixes a session's name in memory at startup, before any
hook can run, so a hook-named session still shows the machine name in its *own*
`ListAgents` row and on the envelope of messages it sends. Peers see the real
name. The optional shell wrapper closes that last gap.

## 0.3.0

- Name sessions that are already running, in place, without restarting them.
- Name sessions at launch via `CLAUDE_CODE_SESSION_NAME`, leaving the
  conversation title alone.
- Native statusline renderer: 0.18s per render, falling back to ccstatusline
  whenever it cannot reproduce your config byte-for-byte.
