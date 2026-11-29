# 06: adopt_all fixes, issues #17 and #18

**What to build:** both bugs sit in `scripts/adopt_all.py`. #17: a live session named off-roster is renamed through `CAN_NAME`. #18: the dry run and the real run pick names independently, so the dry run does not show what the real run will do. Diagnose each with `mattpocock-skills:diagnosing-bugs`, fix test-first with `mattpocock-skills:tdd`, one PR.

**Blocked by:** 04

**Status:** ready-for-agent

- [ ] Each issue has a failing test before its fix, linked in the PR.
- [ ] Dry run output equals the real run's renames for the same registry state.
- [ ] #17 and #18 closed by the PR.
