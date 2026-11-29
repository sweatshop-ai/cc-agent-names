# 02: remove superseded branches and the finished worktree

**What to build:** delete local `master` and `feat/sessionstart-naming` (history from before the 2026-08-24 rewrite; their content is in `main`, e.g. the rename limit at `README.md` 266–282), the remote branches `chore/rebrand-sweatshop-ai` and `release/0.5.0` (0 commits not in `main`), and the worktree `/home/tiroir/Projects/cc-agent-names-wt/rashid` with `/home/tiroir/Projects/cc-agent-names-wt/rashid-reviews/`.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Before deleting `master` and `feat/sessionstart-naming`: `git diff main <branch> -- README.md scripts/` read, and any sentence or behaviour missing from `main` reported, not dropped.
- [ ] The untracked handoff note in that worktree is saved to the owner's notes folder (`~/Documents/brain/01-projects/cc-agent-names/`) before the worktree is removed; it is never committed here.
- [ ] `git branch -a` shows only `main`, `feat/blocklist` (ticket 05), `feat/codex-naming` (ticket 01) and branches of tickets in flight.
