VERDICT: PASS

Reviewed `git diff main...factory/003-consolidate-recipe-groceries` (one commit, `517b1be`; touches only `README.md`, `recipes.py`, `tests/test_meal_plans.py`, `tests/test_recipes.py`). Re-ran `mise run check`: 97 tests OK, `compileall`, `node --check` and `docker compose config` pass.

## Acceptance criteria
- AC1 to AC7: each has a matching test in the diff with a concrete assertion (not just a claim in `build.md`). AC1 `test_two_recipes_with_the_same_item_make_one_line`, AC2 `test_repeat_shopping_adds_to_the_same_line`, AC3 `test_recipe_then_week_makes_one_line`, AC4 `test_different_item_store_or_package_size_stay_separate`, AC5 `test_done_line_is_not_merged_into`, AC6 `test_manual_open_line_takes_the_recipe_packages` (compares the whole row before and after), AC7 `test_packages_go_to_the_lowest_id_when_lines_already_repeat`.
- AC8: the checkout, 401 and week-twice tests are present. The 422, 404, empty week and within-call summing checks rely on existing tests, which still pass.
- AC9: passes (above).

## Correctness
- `recipes.py:101-108`: the merge is one `UPDATE ... WHERE id = (SELECT min(id) ...)`, so there is no read-add-write in Python. Store matching is NULL-safe (`store_id IS ?`), and only `done = 0` rows are matched. The `INSERT` runs only when `rowcount` is 0. Nothing is deleted, and `history` and `catalog` are not touched.
- The `package_size` used for the match is the same value the old `INSERT` stored (per-store override included), so the match key equals the line key. The `INSERT` column order was changed to match the tuple, and the values line up.
- The `{'count': len(totals)}` response is unchanged. The empty week and the 404 and 422 paths are unaffected, because the loop never runs or raises before the merge.
- No schema change, so no migration is needed. Rollback is a code revert, as `build.md` says.

## Simplicity and conventions
- The change in `recipes.py` is small and in the typed PEP 8 style. There are no new dependencies, UI changes, auth changes or price fields.
- Nothing under `factory/` or any `.env` or database file is in the diff. The tracked `factory/` files and `.env.example` are already on `main` and not part of this change.

## Notes (minor, no change required)
- `README.md:166`: the roadmap row "P1 | Consolidate duplicate grocery requirements safely" is untouched, so it still reads as open work next to the new "Available" feature row at line 25. `build.md` says this was left on purpose. Consider updating or removing it in a later job.
- `README.md:24`: the feature row was split into "Per-store package catalog | Planned". This may be stale if job 002 delivers it, so check it when that job merges.
- `tests/test_recipes.py` (`test_shop_routes_need_a_session`): the second URL is an f-string with no placeholder (`f'/api/meal-plans/shop?start=2030-01-07'`). Drop the `f`.
- The unit part of the match key has no dedicated test. `build.md` explains why: `POST /api/items` overwrites the catalog unit, so the case can't be built. This is acceptable.
