VERDICT: PASS

No user-facing part. The diff touches only `tests/` and `mise.toml`. `app.py`, `recipes.py` and `static/` are unchanged (checked with `git diff main...factory/001-api-regression-tests --stat`). No flows, states, copy, accessibility or scope (expense tracking) are affected for a household member.

## Notes
- `mise.toml:19-24`, minor: the new `test` task has a `description`, but the existing tasks do not. This is harmless, and no change is needed.
- `mise.toml:24`, minor: `check` now runs the roughly 12 s suite first (within the spec's 30 s limit). A maintainer who wants only the syntax check has no task for that now. Optional: keep a fast syntax-only task. Not required by the spec.
