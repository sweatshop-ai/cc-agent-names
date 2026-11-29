# Boss brief: cc-agent-names quality pass

Written 2026-11-29 by Nadja with `/hand-to-boss`. You are the boss for
track `cc-agent-names-quality`. Read this file, then every source it names, before you dispatch
anything. This brief points; the sources hold the content.

## Sources

| What | Path |
|---|---|
| Plan (read first, in full) | `/home/tiroir/.claude/plans/2026-11-29-cc-agent-names-quality-plan.md` |
| Tickets, one file each, in dependency order | `/home/tiroir/Projects/cc-agent-names/.scratch/quality-pass/issues/` |
| Handoffs | none |
| Research | none |
| Code | `/home/tiroir/Projects/cc-agent-names` (branch `main`) |
| Code, ticket 01 | worktree `/home/tiroir/Projects/cc-agent-names-wt/codex-naming`, branch `feat/codex-naming` (pushed, commit 94752d5) |
| Code, ticket 05 | branch `feat/blocklist`, PR #8 on `sweatshop-ai/cc-agent-names` |

## Frontier

The frontier on 2026-11-29 17:53 CET, from `frontier.py /home/tiroir/Projects/cc-agent-names/.scratch/quality-pass/issues`:

```
Ready now: 01, 02, 03, 04
  01  Codex session naming ships as a supported feature
  02  remove superseded branches and the finished worktree
  03  the public README names no client and no private path
  04  CI runs the test suite on every push and PR
Waiting on other tickets:
  05  after 04
  06  after 04
  07  after 04, 05
  08  after 04
  09  after 01, 05, 06, 07, 08
  10  after 09
  11  after 05, 10
  12  after 01, 02, 03, 05, 06, 07, 08, 10, 11
Done: none
```

Re-run `python3 /home/tiroir/.claude/plugins/cache/sweatshop-ai/claude-boss/0.32.3/skills/hand-to-boss/frontier.py /home/tiroir/Projects/cc-agent-names/.scratch/quality-pass/issues`
after every ticket that closes; the output above is a snapshot.

External blockers — who holds each one, and what unblocks it:

| Ticket | Waiting on | Who | Asked |
|---|---|---|---|
| none | No ticket waits on a person. Two owner tasks sit beside the graph and block nothing: turning on GitHub email privacy, and writing `areas.json` (plan, section 7). | the owner | told in the planning session, 2026-11-29 |

An external blocker is a person, not a task: nobody on the team works around it.
A blocker the owner holds goes into your tracker's Open blockers and up the
escalation ladder.

## Objective

Write it with `boss-goal` from this brief. **Done when**: every ticket not waiting
on an external blocker has Status `done` and its boxes ticked, written as one line
per ticket or per run of them, named `<feature>/<NN>` (`quality-pass/01 to 05 at Status
done`), so FleetView can show each line's state; the ones still waiting are listed
with who holds them. Give it a `## Tickets` section holding
`/home/tiroir/Projects/cc-agent-names/.scratch/quality-pass/issues`, one line: the pulse then reads the frontier itself and hands you
every ready ticket each time a worker goes idle.

## Staffing

- You run on `opus`.
- Every worker runs on `sonnet`: `boss-lifecycle.sh spawn <dir> --model sonnet`.
  `BOSS_WORKER_MODEL` is set to the same in your environment, so a spawn without
  `--model` lands there too.
- One git worktree per worker, on its own branch, under `/home/tiroir/Projects/cc-agent-names-wt/`.
  Two workers never share a branch or a worktree. Ticket 01 already has its worktree, `codex-naming`.
- At most 4 workers at once (no limit but 8 GB of free memory): as many as the
  frontier has ready tickets. When N is a real limit, write it in the goal file as
  `Workers: 4 - <reason>` (the pulse ignores a number without a reason).

## Claiming a ticket

The boss claims a ticket at dispatch, before the dispatch message goes out:

```bash
python3 /home/tiroir/.claude/plugins/cache/sweatshop-ai/claude-boss/0.32.3/skills/hand-to-boss/frontier.py claim /home/tiroir/Projects/cc-agent-names/.scratch/quality-pass/issues <NN> <worker>
git -C /home/tiroir/Projects/cc-agent-names commit -m "Claim <NN> for <worker>" -- <ticket file>
```

`claim` writes `**Claimed by:** <worker> <date time>` (replacing an existing
`Claimed by` line) and
sets `**Status:** in-progress`, under a lock, in the shared ticket file. It
refuses (exit 3, naming the claimant) a ticket that is already claimed, done or
still blocked; then nothing is dispatched. A ticket may carry `**Claimed by:**`
empty or with `none`, `nobody` or `-` (any case): all mean unclaimed. The commit names that one file by
path, so it carries nothing else in a tree other sessions share, and no edit is
left uncommitted. Both are coordination, not implementation: if the guard
remarks on them, say so in one line and carry on.

The worker never edits the claim. It reads the ticket at its path under
**Sources**, the shared file, never the copy inside its own worktree, and when
it finishes it ticks the boxes and sets Status there, committing that file by
path in the same way. To release a claim, the boss removes the line, sets
Status back to `ready-for-agent`, commits the file by path and notes it in the
tracker.

## Done means verified

A worker ticks an acceptance box only when it has the evidence: the command it ran
and what came back, the URL it read, the test that passed. It puts that evidence
in its report. Status becomes `done` only when every box is ticked. A box that
cannot be verified yet stays unticked with one line saying why.

## Guardrails

Quoted from the rules that bind this work. The source is named on each line; the
source wins where this summary is short. The repo has no `CLAUDE.md` or `AGENTS.md`
of its own (ticket 11 adds one).

- Public repo: `sweatshop-ai/cc-agent-names` is public. No client name, private
  organisation, private path or personal address in a commit, ticket, PR, issue or
  comment; a person is "the owner" or "the reviewer". Commits as
  "`tiroir <202564+tiroir@users.noreply.github.com>`" ("Git identity for anything PUBLIC",
  `/home/tiroir/.claude/CLAUDE.md`); already set in the repo.
- Shared tree: "Another session may share this checkout. Before a commit, `git status`
  and stage only your own paths by name; for more than a small edit, use a worktree."
  (`/home/tiroir/.claude/CLAUDE.md`, "Three tool habits"). The main checkout holds an
  untracked `scripts/codex_session.py` that `~/.codex/hooks.json` runs live: never
  delete, move or `git clean` it before ticket 12.
- Production: none in this repo. The installed plugin on the laptop
  (`~/.claude/plugins/cache/sweatshop-ai/agent-names/0.8.0`) names every live session;
  only ticket 12 updates it.
- Devices and hosts: none. No ticket touches a server, a client tiroir or t-compute.
- Git: "Exit 0 means something fires, not that something deploys." No branch of this
  repo deploys (`branch_deploys.py` exit 1 on `main` and `feat/codex-naming`,
  2026-11-29), so workers push and merge their own PRs
  (`/home/tiroir/.claude/CLAUDE.md`, "PRODUCTION", rule 2). "After every push, check CI
  for that commit ... Check `.total_count` first: zero checks is not success, it means
  nothing ran." (same file, "Preventing lost work"); until ticket 04 merges, nothing runs.
- Reviews: "A PR gets Matt's `code-review` plus `/codex-review` once. The Opus agent
  runs only when Codex actually fails ... minor findings are fixed in the same push, with
  no new round." (`/home/tiroir/.claude/CLAUDE.md`, "One review round per PR").
- Tests: "Locally, run only the test files your change touches. Never the full suite
  ... unless `uptime` shows load under 8." (`/home/tiroir/.claude/CLAUDE.md`, "Full test
  suites do not run on the laptop"). After ticket 04 the full suite runs on
  GitHub-hosted runners; the t-compute runner group refuses public repos.
- Commits: "After creating a commit, run `git commit --amend` to remove the Claude Code
  footer" (`/home/tiroir/.claude/CLAUDE.md`, "Git Commits").

## Shared runtime

What a running worker shares beyond its files, one line per repo in Sources, and
how it gets its own copy.

| Repo | Shared when it runs | Own copy per worker |
|---|---|---|
| cc-agent-names | The live peer registry under `~/.claude` that names every session on the laptop, if a script runs without `CLAUDE_CONFIG_DIR` set. The tests set it to a temp dir themselves. | Run tests as `python3 tests/test_<x>.py` from the worker's own worktree: each test builds its own `CLAUDE_CONFIG_DIR`, and imports come from that worktree's `scripts/` (proved 2026-11-29 in a throwaway detached worktree: `tests/test_registry.py` printed `all passing`). Any manual run of a script sets `CLAUDE_CONFIG_DIR` to a temp dir. |

A resource with no own copy goes one at a time: writing code stays parallel, and
you give one worker the turn to run on it, then the next.

## Time windows

None stated on 2026-11-29.

## Language

Report to the owner in English. Files, commits, tickets and PRs in English.

## Suggested skills

- `/claude-boss:boss`: you are running it.
- `mattpocock-skills:tdd`: tickets 01, 05, 06, 07, 08, 10 (test first).
- `mattpocock-skills:diagnosing-bugs`: tickets 06, 07, 08.
- `mattpocock-skills:codebase-design` and `mattpocock-skills:domain-modeling`: ticket 09.
- `mattpocock-skills:writing-for-agents`: ticket 11.
- `mattpocock-skills:code-review`, then `/codex-review`: once per PR, before merge.
- `mattpocock-skills:pr`: every PR body.
- `agentic-actions-auditor` is not needed: the ticket 04 workflow runs no AI agent. Built-in `/security-review`: ticket 12.
