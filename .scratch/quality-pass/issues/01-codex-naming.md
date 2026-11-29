# 01: Codex session naming ships as a supported feature

**What to build:** `scripts/codex_session.py` (branch `feat/codex-naming`, commit 94752d5, worktree `/home/tiroir/Projects/cc-agent-names-wt/codex-naming`) gets tests, a README section ("Codex sessions") with the `~/.codex/hooks.json` snippet, a CHANGELOG line under Unreleased, and a PR to `main`.

Why (the owner, 2026-11-29): the file ran from an untracked copy in the main checkout, wired into `~/.codex/hooks.json`, and the owner chose to ship it in the public plugin.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Tests cover SessionStart (name reserved), SessionEnd (name released), an invalid session id (refused), and no Codex ancestor (clear error, exit without a traceback).
- [ ] README and CHANGELOG updated; the README example uses `~`, not a path under `/home/tiroir`.
- [ ] PR open, one review round (`mattpocock-skills:code-review`, then `/codex-review`), merged.
- [ ] `~/.codex/hooks.json` is NOT repointed here; ticket 12 does that after the release.
