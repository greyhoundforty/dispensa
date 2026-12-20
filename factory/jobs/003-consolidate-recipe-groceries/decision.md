APPROVE
All four round-1 reviews (code, security, ui, ux) start with `VERDICT: PASS`, and none raises a blocker.
`mise run check` passed when I re-ran it: 97 tests OK, plus `compileall`, `node --check` and `docker compose config`.
`build.md` gives a named, passing test for AC1 to AC9. The unit part of the match key has no dedicated test, because `POST /api/items` overwrites the catalog unit. The code reviewer accepted this.
The diff touches only `recipes.py`, `README.md` and two test files. There is no schema change, no auth change, no new route, no price field, and no `.env`, database or `factory/` files. The merge is one parameterized `UPDATE`, with an `INSERT` only if no row matched.
Hard rules in `factory/repo.md` are intact. Rollback is a code revert.
Minor follow-ups, not blocking: the README roadmap row "Consolidate duplicate grocery requirements safely" still reads as open. The new README sentence is long. Drop the stray `f` prefix in `test_shop_routes_need_a_session`.
