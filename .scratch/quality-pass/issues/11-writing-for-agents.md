# 11: the texts agents read

**What to build:** review with `mattpocock-skills:writing-for-agents`: `skills/agent-names/SKILL.md` (191 lines, body not reviewed since areas and the role label); the SessionStart context in `hooks/session_start_name.py` (line 156), which every session on every machine pays for; `CONTEXT.md`; the agent-facing parts of `README.md`. Add `AGENTS.md` (from `~/.claude/templates/AGENTS.md`) and a `CLAUDE.md` holding `@./AGENTS.md`: how to run the tests, the release steps (`plugin.json` version, CHANGELOG), and that the repo is public.

**Blocked by:** 05, 10 (the texts must describe the final behaviour)

**Status:** ready-for-agent

- [ ] SessionStart context: character count before and after in the PR; every sentence kept has a reason.
- [ ] SKILL.md description stays at or under 141 characters.
- [ ] AGENTS.md contains no private name or path.
