## Round 0

Branch `factory/003-consolidate-recipe-groceries`. Commit: `517b1be`.

### What changed
- `recipes.py`, `shop()`: per item, one `UPDATE groceries SET quantity = quantity + ? WHERE id = (SELECT min(id) ... WHERE done = 0 AND item_id = ? AND store_id IS ? AND package_size = ? AND unit = ?)`. If `rowcount` is 0, the old `INSERT` runs. One statement, no read-add-write in Python. NULL-safe store match via `IS ?`. Nothing is deleted; only open lines gain quantity. No schema change, so rollback is a code revert.
- `README.md`: feature row split into "Per-store package catalog | Planned" and a new "Consolidating repeated recipe additions into one open grocery line | Available". The "may create duplicate grocery entries" sentence now describes the merge, the per-addition rounding (possible over-buying) and that repeating an addition adds the need again. I left the P1 roadmap row "Consolidate duplicate grocery requirements safely" unchanged (the spec did not ask to touch it).
- `tests/test_recipes.py`: `test_line_uses_catalog_store_and_repeat_shopping_adds_another_line` rewritten as `test_repeat_shopping_adds_to_the_same_line`. Added tests for two recipes, separate item/store/package size, done line, manual line, lowest id, checkout history, 401. Added helpers `flour`, `shop`, `lines`.
- `tests/test_meal_plans.py`: added `test_recipe_then_week_makes_one_line` and `test_shopping_the_week_twice_doubles_the_packages`.

### Acceptance criteria
All run with `python -m unittest discover -s tests` through the test harness (`tests/support.py`: a uvicorn subprocess on a database in a temp dir, refusing any other path). No household DB, Docker app or volume was touched. I did not run a browser or Docker test.

- AC1: `test_two_recipes_with_the_same_item_make_one_line` (each shop returns 200 `{"count":1}`; one line, quantity 2, package 250, store 2). Pass.
- AC2: `test_repeat_shopping_adds_to_the_same_line`. Pass.
- AC3: `test_recipe_then_week_makes_one_line` (recipe, then `/api/meal-plans/shop`; one line, quantity 2). Also the week twice gives 4 from 2+2. Pass.
- AC4: `test_different_item_store_or_package_size_stay_separate` (Flour and Sugar separate; catalog store change gives a second line; catalog package size change gives a third). Pass.
- AC5: `test_done_line_is_not_merged_into` (first line stays quantity 1, done=1; new open line). Pass.
- AC6: `test_manual_open_line_takes_the_recipe_packages` (manual 3 + 1 = 4; all other fields of the row equal the pre-shop row). Pass.
- AC7: `test_packages_go_to_the_lowest_id_when_lines_already_repeat` (quantities 1 and 5 become 2 and 5). Pass.
- AC8: within-call summing is covered by the existing `test_ingredients_sharing_an_item_make_one_line`. Existing tests still cover 422 servings, 404 unknown recipe, empty week `{"count":0}`. New `test_checkout_writes_the_merged_quantity_to_history` (history quantity 2) and `test_shop_routes_need_a_session` (401 on both routes, no lines written). Pass.
- AC9: `mise run check` runs the tests (97 tests, OK), `compileall`, `node --check` and `docker compose config --quiet`. Pass.

### Notes
- I tried an extra test for a unit mismatch between a manual line and the catalog. It failed because `POST /api/items` also overwrites the catalog unit, so the scenario can't be built. I dropped it. The unit is part of the match, as the spec says, but it has no dedicated test.
- Rounding risk from the spec stands: packages are rounded per call and then added, so it can over-buy. It is stated in the README.
