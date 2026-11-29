# AGENTS.md

cc-agent-names is a Claude Code plugin that gives each session a human first name. Python 3.11+, standard library only.

**This repo is public** (`sweatshop-ai/cc-agent-names`). In code, commits, PRs, issues and docs, name no client, private path or personal address; call a person "the owner". Commit with the noreply address: `git config user.email` must print it before the first commit.

## Where things are

- `CONTEXT.md`: the terms (live session, assigned name, work area, valid name...). Use them as written.
- `docs/adr/0001-naming-seams.md`: why naming policy, picking and memory are separate modules; the interfaces callers cross.
- `hooks/session_start_name.py`: the SessionStart/UserPromptSubmit hook; its `context()` text is paid for by every session on every machine, so each sentence there needs a reason.
- `skills/agent-names/SKILL.md`: the skill. Its `description` stays at or under 141 characters.

## Tests

One script per area, each sets its own `CLAUDE_CONFIG_DIR`:

```
python3 tests/test_<name>.py
```

Run the files your change touches. CI runs every `tests/test_*.py` on ubuntu and macOS.

## Release

1. Bump `version` in `.claude-plugin/plugin.json`.
2. Move the `## Unreleased` entries of `CHANGELOG.md` under that version.
3. Commit it as `Release X.Y.Z: <what changed>`.
