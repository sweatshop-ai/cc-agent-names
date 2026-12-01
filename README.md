# cc-agent-names

Give every Claude Code session a human first name, so the sessions you run in
parallel become people you can talk with and about.

```
Tomas
```

That is the whole statusline on a fresh install. If you already have one, the
name is prefixed to it and the rest is yours, untouched:

```
Tomas │ Model: Opus 5 | Ctx: 70.4k | ⎇ master | (+1,-0)
```

Everything after the `│` in that second example comes from
[ccstatusline](https://github.com/sirmalloc/ccstatusline), which is a separate
tool. This plugin renders the name and nothing else.

Instead of `webapp-bc`, `backend-75` and `projects-16`, you get Tomas, Yuki and
Amir. *"Check that with Yuki"* then means something precise, because `Yuki` is
the literal address `SendMessage` delivers to.

**And it is a name you can type.** Claude Code lets you `@`-mention another live
session, so the name becomes something you address directly, in the prompt:

```
check with @Yuki and @Tomas before you deploy
```

That is the difference the plugin makes to a feature you already had. `@` a
session called `webapp-bc` and you first have to work out which one that is;
`@Yuki` you just know.

Ask a session who it is and it answers. Ask it to check something with Yuki and
it finds Yuki and asks.

![Four named sessions coordinating](docs/agents-talking.gif)

Four sessions on one repo. Nadia is coordinating; Yuki, Tomas and Amir each own
one file. Nobody is addressed by a machine name. Nadia sends to *Tomas* and to
*Amir*, and their replies arrive stamped with the sender's name.

<details>
<summary>The same moment as a still</summary>

![Nadia dispatching work to Tomas and Amir](docs/nadia-dispatch.png)

`"Go ahead, hand grid to Amir" → sent to Tomas`. The lead session addresses a
peer by name, and the peer receives it as `Message from @Nadia`.

</details>

## Name and title are different things

This is the distinction the whole design turns on:

| | What it is | Where you see it |
|---|---|---|
| **Agent name** | Stable identity, fixed at launch | `ListAgents`, `SendMessage`, statusline |
| **Conversation title** | What Claude thinks you're doing, rewritten as it learns | Tab / window label |

You want both: the tab should say *"Bootable USB stick for Ubuntu Studio"*,
while the session is *Tomas*.

That rules out every built-in route. `claude -n Tomas`, `/rename Tomas`, and a
`UserPromptSubmit` hook returning `sessionTitle` all set the name, and all
overwrite the title with it, so your tabs stop telling you what you're working
on. This writes the name straight into the session's peer file instead, which
is the record `ListAgents` reads and `SendMessage` resolves, and leaves the
title alone.

## Names stay with a project

A name is remembered per git top level:

```
~/work/api        →  Oskar,  every session, every day
~/work/api/src    →  Oskar   (same repo)
~/work/frontend   →  Mira
```

So *"Oskar wrote this"* keeps meaning something after a restart. It is a
preference, never a reservation: a remembered name is only handed out when no
live session holds it, so Oskar is exactly one session at a time. Open a second
session in the same repo and it takes its own name rather than waiting.
Worktrees count as separate projects, since parallel branches are parallel work.

Preferences live in `~/.claude/agent-names/projects.json`.

A session also keeps its own name for as long as it runs, and gets it back when
it resumes. Claude Code rewrites the peer record on its own schedule, which puts
a machine name back and asks for the session to be named a second time; what it
was called the first time is remembered by session id, so the answer is the same
name rather than a new one. It outranks the project preference, since a sibling
session may be holding that. Still never a reservation: a name a live session
holds is off limits, so a session that has genuinely lost its name to someone
else takes a different one.

## Names per work area

Per project means every worktree brings a new person. When the same people
should keep working on the same client or repo family, give it an area in
`~/.claude/agent-names/areas.json`:

```json
{"areas": {
  "acme/bolt": {"paths": ["~/Projects/acme*/clients/bolt"],
                "roster": ["Dmitri", "Leila", "Tomas"]},
  "acme":      {"paths": ["~/Projects/acme", "~/Projects/acme-*"],
                "roster": ["Amir", "Yuki"]}
}}
```

A session whose directory a glob covers, or lies anywhere under one, belongs to
the area. Globs match one path component at a time (`*` never crosses a `/`),
and when several areas match, the deepest glob wins: above, a session in
`acme-wt-bf/clients/bolt` is Bolt's, one in `acme-wt-bf/docs`
the family's.

```
acme/clients/bolt             →  Dmitri
acme-wt-chiara/clients/bolt   →  Leila   (Dmitri is running)
acme-wt-bf/clients/bolt       →  Tomas
a fourth, all three running   →  Hassan, who joins Bolt's roster for good
the next day, first session   →  Dmitri
```

The first free name of the roster goes to the next session. A spent roster
grows by a name no area holds, written into `areas.json`, never a `Dmitri-2`.
A session that already has a name keeps it, as everywhere else. A path no area
covers is named per project as before; without an `areas.json` nothing changes.
`CAN_AREAS` points at a different file.

To start from what you have, `agent-name areas --from-projects` reads
`projects.json` (only reads it) and prints a proposal: a repo family wherever a
main checkout has worktrees beside it, a client folder wherever a session's
scratchpad shows one was worked in, and a roster of up to three names those
checkouts already carry. Review it, then save it as `areas.json`.

### A fixed name: `CAN_NAME`

A resident -- a service on a server running `claude -p` every night -- should be
the same person on every run. Set `CAN_NAME` in its environment:

```
Environment=CAN_NAME=James
```

Every session started with it is James, wherever it runs and whether or not
another James is live, with no roster or project consulted. The name need not
be on any roster. `/rename` still wins.

## Install

As a plugin:

```
/plugin marketplace add sweatshop-ai/cc-agent-names
/plugin install agent-names@sweatshop-ai
```

That gives you the naming hook, the skill and the name in your statusline. Your
shell rc is not touched.

A plugin cannot declare a statusline, so the hook sets it up at the first
session that starts after the install (a session already open does not count):

A statusline is user-wide, so this happens only for a user-scope install, not a
project or local one.

- **You have no `statusLine`:** it adds one to your user `settings.json`,
  changing no other key, after copying the file to `settings.json.bak-an`. It
  points at `~/.claude/agent-names/statusline.py`, which renders with whichever
  version of the plugin is installed, so updates do not break it.
- **You have one already:** it is left as it is. The session is told once to
  give you the command that puts the name in front of it:

  ```bash
  python3 ~/.claude/agent-names/statusline.py --wrap
  ```

If yours runs agent-names by a path inside the plugin cache, the same command
moves it to the stable one. Disabling the plugin in your user settings stops the
name from rendering. If an earlier `install.sh` registered its hook without a
statusline, none is added.

This happens once. `~/.claude/agent-names/statusline-wired` records it, so a
statusline you remove stays removed; delete that file to have it set up again.
(Under `CLAUDE_CONFIG_DIR`, read that directory for `~/.claude`.)

**Removing it.** Uninstalling a plugin runs nothing, so do this for the
statusline:

```bash
python3 ~/.claude/agent-names/statusline.py --remove
```

It restores the statusline you had, or removes the key if you had none.
`./uninstall.sh` from a checkout does the same (and where only `install.sh` ever
set the statusline, forgets that, so a later plugin install sets it up). If you uninstall the plugin
without it, the line shows your own statusline if you wrapped one and is empty
otherwise.

Or from a checkout, which wraps your statusline in one go:

```bash
git clone https://github.com/sweatshop-ai/cc-agent-names.git
cd cc-agent-names
./install.sh
```

The installer backs up everything it touches, then registers a `SessionStart`
hook and points `statusLine` at `scripts/statusline.py`, which shows the name
followed by whatever statusline you already had.

Pick one or the other. Running both registers the hook twice. They do not fight
over the statusline: `install.sh` takes over the one the plugin set, and the
plugin leaves alone whatever `install.sh` decided, `WRAP_STATUSLINE=0` included.

```bash
WRAP_STATUSLINE=0 ./install.sh   # leave the statusline alone
SHELL_RC=1        ./install.sh   # also wrap `claude` in your shell (see below)
NO_HOOK=1         ./install.sh   # skip the hook (nothing will name sessions)
```

`./uninstall.sh` reverses all of it, restoring your original statusline and
leaving your rc byte-identical.

**Your shell rc is not touched by default.** The hook names sessions wherever
Claude Code runs (terminal, IDE extensions, the desktop app, the web), so
there is nothing a shell wrapper needs to do. See
[the one thing it buys](#what-the-shell-wrapper-buys) if you want it anyway.

## How names are handed out

Names come from `data/names.txt`: 217 short, phonetically distinct first names
from a wide spread of languages, picked so "Yuki" is never misheard as "Yuri".
That is far more than anyone runs at once, so a name is effectively never
reused while its session is alive.

**The pool is yours to replace.** Write your own list, one name per line, to
`~/.claude/agent-names/names.txt` and it wins over the bundled one. Upgrades
never touch that file, so a roster you have customised survives them. Delete a
name from the list to retire it: a project that had remembered it picks a new
one instead of resurrecting it.

Say you want French names only:

```bash
cat > ~/.claude/agent-names/names.txt <<'EOF'
Margaux
Thibault
Solene
Anouk
Cyprien
Oceane
Bastien
Maelys
Fabien
Amandine
Gaspard
Sidonie
Lucien
Delphine
Aurelien
Clemence
# blank lines and # comments are skipped, so group them however you like
EOF
```

Your next session is one of those, picked at random from the ones no live
session is holding.

**Keep some names out.** A colleague called Yuki makes "check with Yuki" ambiguous.
List the names to avoid in `~/.claude/agent-names/blocklist.txt`, one per line
(`#` comments and blank lines are skipped, case does not matter):

```
# colleagues
Yuki
Amir
```

It is subtracted from whichever pool is active, the bundled one or your own
`names.txt`, so upgrades keep adding names and these stay out. Blocking `Yuki`
also blocks the `Yuki-2` names handed out when sessions outnumber names, and
`agent-name set` refuses a blocked name. A project or session that had
remembered a name you then block gets a new one at its next pick. A work area's
roster skips a blocked name, and a `CAN_NAME` that is blocked is refused: the
session is handed no name. A session that is already running keeps its name
until it ends, whether the name was picked, assigned or set with `agent-name
set`: blocking it never renames the session, and a job Claude Code relabels gets
the same name back. A new session never gets a blocked name.

**Make the list long: more names than the repos you work in, plus a few.** Fifty
is comfortable for most people. The bundled roster is 217.

Repos is the number, not sessions. A name is remembered per repo, and a name one
repo has claimed is skipped when a new repo picks, so the pool is spent by repos
accumulated over months rather than by sessions alive right now. Ten sessions
across forty repos wants forty names. That memory never expires on its own: a
repo you touched once a year ago still owns its name. Prune `projects.json` to
get those back.

Add a few on top for headless `claude -p` runs, which take a name like anything
else, so every routine on a timer holds one while it runs.

Too tight and the feature erodes before it breaks. New repos start borrowing
names that belong to other repos, so a name stops identifying one place. Once
every name is held you get `Margaux-2`, which is the machine label again.

`CAN_NAMES` points at a different file for one session, which is handy for
trying a list out before you commit to it.

There is no registry to maintain. Claude Code already writes a peer file per
live session containing its name, so *"which names are taken"* is answered from
the system's own state: nothing to drift, nothing to clean up, and a crashed
session frees its name the moment its peer file disappears. A short-lived
reservation covers the gap between choosing a name and Claude registering it.

## Known limits

**A session sees its own old name.** Claude Code fixes a session's name in
memory at startup, before any hook can run. So a named session still shows the
machine name (`my-app-3f`) in its *own* `ListAgents` row, and on the envelope of
messages it sends to peers.

This is visible only to that session. Every other session sees the real name,
`SendMessage {to: "Yuki"}` delivers, and the statusline is right. Two things
paper over the rest:

- The name is injected into the session's context at startup, so it signs its
  messages *"Yuki here"* even when the envelope disagrees.
- `scripts/whois.py <from-address>` resolves any peer's real name from the
  address on its message. The lookup is exact, since every session records its
  messaging socket in its peer file next to its current name. The bundled skill
  tells sessions to use it.

<a name="what-the-shell-wrapper-buys"></a>
**What the shell wrapper buys.** Setting `CLAUDE_CODE_SESSION_NAME` before
Claude starts is in time, so those envelopes read `Yuki` too. That is the only
difference. It costs a line in your shell rc, only covers sessions launched
from that shell, and does not work on Windows. That is why it is opt-in:

```bash
SHELL_RC=1 ./install.sh
```

**`CLAUDE_CODE_SESSION_NAME` is undocumented.** It is not in Claude Code's
public environment-variable reference. It works as of 2.1.241, and naming never
blocks a session from starting if it stops working, but you should know it is
not a promised interface.

## Using it with your own statusline

The agent name is **not** in the statusline payload Claude Code sends. The
payload's `session_name` field carries the *title*, so a widget reading it shows
what you're working on, never who you are. The name lives only in the peer file.

To show it in a statusline you already like:

| Statusline | How |
|---|---|
| [ccstatusline](https://github.com/sirmalloc/ccstatusline) | its **Custom Command** widget, pointed at `scripts/whois.py` |
| [claude-powerline](https://github.com/Owloops/claude-powerline) | shell composition: `npx -y @owloops/claude-powerline && scripts/whois.py` |
| anything with `"type": "command"` | append `scripts/whois.py` output to it |

`scripts/whois.py` with no argument prints the current session's name.

## The bundled statusline

`scripts/statusline.py` renders the common widgets natively instead of shelling
out to ccstatusline, which is worth doing because ccstatusline is a 3MB bundle
that node spends over a second parsing before drawing anything:

| | per render |
|---|---|
| `npx -y ccstatusline@latest` | 6.4s |
| vendored copy via node | 3.3s |
| native fast renderer | **0.18s** |

The `npx` number is a misconfiguration, not ccstatusline's real cost. `npx -y`
re-resolves the package on every render. Against a fair baseline it is **18×**.

The fast renderer reproduces your ccstatusline config **byte-for-byte**, or it
refuses. Powerline mode, extra rows, an unknown widget, a colour it hasn't
confirmed. Any of those and it silently runs the real ccstatusline instead.
Supported: `model`, `context-length`, `git-branch`, `git-changes`, `separator`.

This part is incidental to naming and will probably move to its own project.
`WRAP_STATUSLINE=0` skips it entirely.

## Naming a session from another tool

`agent-name` is on the PATH of every Claude Code session once the plugin is
installed (Claude Code adds each plugin's `bin/` directory):

```
agent-name set <session-id> <name>   # name it, and keep the name
agent-name get <session-id>          # the name it has, or will get back
agent-name forget <session-id>       # drop what it was called
```

A name set this way need not be on the roster. It is remembered as assigned,
so the hook leaves the session alone while it carries it, and a resume hands
it back. A name set with `/rename` is never overwritten; `set` prints the name
in effect. [claude-boss](https://github.com/sweatshop-ai/claude-boss) names its
workers this way, and agentview names a conversation it is about to restore.

Writing `name` into `~/.claude/sessions/<pid>.json` directly still works until
the next prompt: a name that is not on the roster and not assigned looks like
Claude Code's own label, and the hook replaces it.

## Codex sessions

`scripts/codex_session.py` gives an OpenAI Codex session a name from the same
roster and registry, so a Codex session and a Claude Code session never share
one. The name comes from the same chooser the Claude hook runs, so
[work areas](#names-per-work-area) and a session's remembered name apply to
Codex too; `CAN_NAME` does not, so a Codex session never takes a resident's
name. **Linux only**: it finds the Codex process through `/proc`,
and on a system without it the hook exits 1 with `Linux only (needs /proc)`.

`whois` run from a Codex session names it; if two Codex threads share one app-server process it says it cannot tell which is yours (the tool process runs below the app-server, which does not say which thread called). When one of the two ends, the other is named again. A Claude resident started with `CAN_NAME` keeps its fixed name even when a Codex
session (or another Claude session) already holds it, or has just reserved it; the
session is told so in its context.

To keep a resident's name from every other session while the resident is offline,
list it in `agent-names/residents.txt` (one name per line, like `names.txt`). No
session without `CAN_NAME`, Claude or Codex, is drawn, restored or suffixed onto
such a name, and `agent-name set` refuses it. Without the file nothing changes.

On `SessionStart` it reserves a name and prints it for Codex to read; on
`SessionEnd` it releases it. The record is `sessions/codex-<pid>-<session id>.json`
in the Claude config directory, so the name picker counts its name as taken, like any other live peer. A session id outside `[A-Za-z0-9_-]{1,128}`, a hook with no
Codex ancestor, a Codex process that has already exited and input the hook
cannot read each print one line to stderr and exit 1, with no file written.

Codex keeps a session in its app-server after the terminal that opened it has
closed, and runs `SessionEnd` only on archive or delete, a normal Codex close, or
30 idle minutes after the last client leaves. So the record also names the
terminal client that owns the session (`clientPid`, `clientStart`): the `codex`
ancestor with a controlling terminal, otherwise the newest `codex` terminal process
in the session's cwd that no live record has taken. A record is live only while
that client is, and every Codex hook deletes the records that are not live.
Limits: a session whose cwd differs from its terminal's has no client and lives as
long as its app-server; two terminals started in one directory may swap clients,
which changes which of the two names is released first, never how many are held;
a `/new` inside one terminal keeps the earlier session's name until the terminal
closes, and a `/new` from the older of two terminals in one directory may be bound
to the newer one; a terminal in the same directory that is connected to a different
app-server can be taken as the client of a session that has none, because a hook
under a shared app-server cannot see which terminal is connected to it. Two sessions
starting at the same moment are told apart by a short lock.

Wire it in `~/.codex/hooks.json`:

```json
{
  "hooks": {
    "SessionStart": [{"hooks": [{"type": "command",
      "command": "sh -c 'exec python3 -B ~/path/to/cc-agent-names/scripts/codex_session.py'",
      "timeout": 5}]}],
    "SessionEnd": [{"hooks": [{"type": "command",
      "command": "sh -c 'exec python3 -B ~/path/to/cc-agent-names/scripts/codex_session.py'",
      "timeout": 3}]}]
  }
}
```

Codex runs a new hook only after you review and trust it: open `/hooks` in
Codex once after editing the file and trust both entries, or no name is
assigned. Codex limits a `SessionEnd` hook to 3 seconds.

Point `~/path/to/cc-agent-names` at a git checkout of this repository: that path
does not change when the plugin updates. The installed plugin sits in a
directory named after its version
(`~/.claude/plugins/cache/<marketplace>/agent-names/<version>`), which a plugin
update replaces; if you point the hook there, edit both paths after every
update. The `sh -c` wrapper makes the shell expand `~` whatever way Codex starts
the command.

## Customising

Everything user-editable lives in `~/.claude/agent-names/`:

| File | Purpose |
|---|---|
| `names.txt` | Your own roster. Create it to override the bundled pool; upgrades never touch it. Delete a name and no project will use it again. |
| `blocklist.txt` | Names never to hand out, one per line. Subtracted from the bundled roster or your own `names.txt`. |
| `projects.json` | Which name each project keeps. Delete an entry to let a project pick a new one. |
| `areas.json` | Work areas and their rosters (see [Names per work area](#names-per-work-area)). A spent roster grows here on its own. |
| `config.json` | `statusline` (inner command), `fast` (use the native renderer). |
| `sessions.json` | Which name each session keeps, so it survives a relabel or a resume. Machine-managed; entries expire after a month. |
| `reservations.json` | Machine-managed; safe to delete. |

Set `AGENT_NAME_BADGE` to put a prefix before the name (e.g. an emoji). Empty by
default, because the same icon on every session adds nothing.

## Sessions this does not name

Task subagents are left alone deliberately: a subagent does not outlive its
opening task, so its label (`Merge to main`) stays true for as long as it exists
and a first name would only add a lookup.

**Headless `claude -p` runs are named**, which may surprise you if you drive
routines from a cron job or a systemd timer. A headless run writes a peer file
like any other and reports itself as `kind: "interactive"`, so there is nothing
in the record to tell it apart. It holds a name while it runs and frees it on
exit. Against the bundled 217 you will never notice. Against a hand-written
roster of eight, two routines firing at once can push an interactive session to
`Margaux-2`.

**Background jobs (`kind: "bg"`) are named.** They are long-lived and
conversational, and their auto label is worse than a name: Claude Code derives it
from the opening prompt and never revises it, so a job that starts on one subject
and spends its life on another answers to the wrong thing. Naming them needs a
second hook, because the relabel lands about two minutes after start, long after
`SessionStart` has finished. So the plugin also runs on `UserPromptSubmit`, where
the write is idempotent and heals the label the moment it appears. A job carries
no `nameSource`, so "already ours" is decided by membership of the roster.

Upgrading from a version that only wired `SessionStart`: re-run `./install.sh`.
It adds the missing `UserPromptSubmit` entry and leaves the existing one alone.

Sessions already running when you install are named in place by `./install.sh`;
to do it by hand at any time:

```bash
python3 scripts/adopt_all.py --dry-run   # see what would change; ends with "plan ID"
python3 scripts/adopt_all.py             # do it
python3 scripts/adopt_all.py --plan ID   # do exactly what the preview showed, or refuse
```

`--plan` rehearses first and exits 3 with nothing renamed if sessions started,
exited or took names since the preview; exit 3 after a run means they changed
during it. A plain run, as `install.sh` does, acts on the state it finds. Every
pick is seeded with its session id through `CAN_SEED` (also usable on
`pick_name.py` by hand: the same seed and state give the same name).

Names you set yourself with `/rename` report `nameSource: "user"` and are never
touched.

## Requirements

Claude Code ≥ 2.1 and `python3`. The hook path works on Linux, macOS and
Windows; the optional shell wrapper needs bash or zsh, and warns rather than
going quiet if it is sourced from anything else.

Tested on Linux, under bash 5.2 and zsh 5.9. macOS is not yet verified end to
end. [#1](https://github.com/sweatshop-ai/cc-agent-names/issues/1) tracks
that.

## License

MIT
