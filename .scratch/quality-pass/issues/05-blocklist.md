# 05: blocklist (PR #8) lands as 0.9.0

**What to build:** rebase `feat/blocklist` (one commit, 4fb52f7, based on 3245f31 from 2026-09-26) onto `main`. Its version line says 0.8.0, which the work areas already took: it becomes part of 0.9.0 under Unreleased. Resolve conflicts in `pick_name.py`, `agent_name.py`, `README.md`, `CONTEXT.md` so that areas, assigned names and `CAN_NAME` all respect the blocklist.

**Blocked by:** 04

**Status:** ready-for-agent

- [ ] After the rebase `tests/test_role_label.py` and the areas tests are still there and pass.
- [ ] New tests: a blocked name is never handed out by an area roster, nor by `CAN_NAME` (refused or reported, decided and written in the PR).
- [ ] PR #8 is force-pushed and merged after one review round; CI green.
