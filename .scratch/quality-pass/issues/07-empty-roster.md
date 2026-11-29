# 07: an area with an empty roster stops re-running the picker, issue #15

**What to build:** an assigned name in an area whose roster is empty runs the picker on every prompt. Diagnose with `mattpocock-skills:diagnosing-bugs`, fix test-first.

**Blocked by:** 04, 05 (both change `pick_name.py`)

**Status:** ready-for-agent

- [ ] A test counts picker calls across several prompts and fails before the fix.
- [ ] The status line stays within its current time budget (measure before and after, numbers in the PR).
- [ ] #15 closed.
