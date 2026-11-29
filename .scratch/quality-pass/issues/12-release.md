# 12: release 0.9.0 and run it on the laptop

**What to build:** bump `.claude-plugin/plugin.json` and `CHANGELOG.md` to 0.9.0, tag, update the installed plugin on this laptop (today 0.8.0 in `~/.claude/plugins/cache/sweatshop-ai/agent-names/0.8.0`), and repoint `~/.codex/hooks.json` from the untracked copy in the main checkout to the installed plugin's `scripts/codex_session.py`. Then delete the untracked `scripts/codex_session.py` in `/home/tiroir/Projects/cc-agent-names`.

**Blocked by:** 01, 02, 03, 05, 06, 07, 08, 10, 11

**Status:** waiting

- [ ] `/security-review` run on the release diff, findings fixed or listed.
- [ ] A new Claude session and a new Codex session both get a name from 0.9.0 (evidence: their peer records).
- [ ] No branch left unmerged except ones with an open ticket.
