# 03: the public README names no client and no private path

**What to build:** `README.md` lines 109–123 use the owner's real project paths, a private organisation and a real client as the work-area example. Replace them with invented paths and a fictional client, keeping the example's logic (two areas, a nested worktree path, the name each path gets). Then scan the rest of the tree for the same organisation and client names (read them off those lines), for personal email addresses and for `/home/` paths, and fix every hit that is not the author field or the GitHub org. The PR body and commit message do not repeat the names being removed.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] The example still reads correctly against `scripts/areas.py` (same glob rules, same outcome).
- [ ] The scan returns only deliberate hits, each listed in the PR body by file and line, not by name.
- [ ] Git history is not rewritten.
