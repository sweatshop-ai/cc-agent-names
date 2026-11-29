# 08: the name survives a session id change, issue #5

**What to build:** a session's name changes mid-conversation when Claude Code gives it a new session id (resume, `/clear`, compaction: find out which). Reproduce first; the fix follows from the cause.

**Blocked by:** 04

**Status:** ready-for-agent

- [ ] The trigger is named with evidence (transcript or hook payload), in the issue.
- [ ] A test replays that id change and keeps the name.
- [ ] #5 closed.
