# 09: architecture review and ADR

**What to build:** run `mattpocock-skills:codebase-design` over `scripts/`, `hooks/` and `bin/` once the code has settled. Starting points: naming policy (pool, blocklist, areas, assigned names, `CAN_NAME`) may be spread over callers instead of one deep module; `pick_name.py` (344 lines) and `statusline.py` (314 lines) are the largest; `codex_session.py` calls `registry._stat`, a private function, so the registry needs a public interface for a second client; the scripts import each other through the script directory. Record the decision as an ADR with `mattpocock-skills:domain-modeling`, which also updates `CONTEXT.md`.

**Blocked by:** 01, 05, 06, 07, 08

**Status:** ready-for-agent

- [ ] An ADR in `docs/adr/` with the chosen seams, the rejected alternatives and why.
- [ ] Ticket 10 written from it: the refactor, split into steps that each keep the tests green.
- [ ] No code change in this ticket.
