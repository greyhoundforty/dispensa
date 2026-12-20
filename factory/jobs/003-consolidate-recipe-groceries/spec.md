# 003-consolidate-recipe-groceries: Consolidate duplicate recipe grocery requirements

## Goal
Adding recipes to shopping repeatedly (a second recipe that needs the same flour, a double click, a recipe plus "Add week to shopping") should not leave several lines for the same item on the list. Each need is added to the one open line for that item, store and package.

## What "duplicate" means here (interpretation)
The bead has no description, so I read `recipes.shop` and the README. Three kinds of duplicate are possible:

1. **Same item, several ingredients or recipes in one call.** Already consolidated. `shop` sums by `item_id` before rounding up, and a week of meals is one call (`test_ingredients_sharing_an_item_make_one_line`, `test_week_shopping_...`). Nothing to do.
2. **Same item across separate shop calls.** Not consolidated. Every call `INSERT`s a new `groceries` row, so recipe A then recipe B, a repeated click, or a recipe plus the week all leave several Flour lines. The README says so ("Repeated recipe additions may create duplicate grocery entries"). The roadmap row "Consolidate duplicate grocery requirements safely" and the test `test_line_uses_catalog_store_and_repeat_shopping_adds_another_line` record this behavior.
3. **Manual `POST /api/items` duplicates.** A different feature, so out of scope.

**Chosen: interpretation 2.** It is the only duplicate the recipe code creates, and the repo already names it as known. `shop` writes lines in packages, not requirements, so it cannot re-round across calls. The merge is therefore done on whole packages. See Risks.

## Scope
**In**
- In `recipes.shop`, for each item, look for an existing **open** line (`done=0`) with the same `item_id`, `store_id` (NULL-safe), `package_size` and `unit`. If one exists, add the new package count to its `quantity` (lowest `id` if several). If none, insert as today.
- Applies to `POST /api/recipes/{id}/shop` and `POST /api/meal-plans/shop`.
- Update the README sentence "Repeated recipe additions may create duplicate grocery entries" and the "duplicate consolidation | Planned" feature row to match.
- Tests (see end).

**Out**
- Merging into lines already ticked as bought (`done=1`). A new need after ticking is a new line.
- Merging lines with a different package size, unit or store. Never mix units.
- Cleaning up duplicates that already exist, and any rewrite of `groceries` or `history` rows.
- `POST /api/items` and `PUT /api/items/{id}` behavior.
- Making repeat clicks idempotent. A second click on the same recipe adds the need again, because lines do not record where they came from.
- Exact re-rounding across calls, pantry inventory, unit conversion.
- Any price, cost or expense field. Auth changes, new dependencies, UI changes (`buy()` already refreshes the list).

## Acceptance criteria
Disposable database. Flour has package size 250 g, unit `g`, `store_id` 2. Recipes are made with `POST /api/recipes`.

- **AC1** Recipe A (2 servings, 100 g Flour) and recipe B (2 servings, 100 g Flour). `POST /api/recipes/{A}/shop {"servings":2}` then the same for B returns 200 `{"count":1}` each time. `GET /api/state` has exactly one Flour line with `quantity` 2, `package_size` 250, `store_id` 2.
- **AC2** Shopping recipe A twice leaves one line with `quantity` 2 (not two lines of 1).
- **AC3** Shopping recipe A, then `POST /api/meal-plans/shop?start=...` with A planned that week, leaves one Flour line with `quantity` 2.
- **AC4** Items that differ stay separate. Different items give one line each. The same item at a different `store_id` (change `catalog.store_id` between calls) gives two lines. A different `package_size` (change `catalog.package_size` between calls) gives two lines.
- **AC5** An open line with `done=1` is never merged into. Shop, tick the line (`PUT /api/items/{id}` with `done:true`), shop again: two lines, the first unchanged and `done=1`.
- **AC6** A manual open line made with `POST /api/items` (Flour, size 250, `g`, store 2) takes the recipe's packages: quantity becomes manual quantity plus the recipe's packages, still one line. The line's other fields are unchanged.
- **AC7** If two open matching lines already exist, shopping adds to the lower `id` and leaves the other line unchanged.
- **AC8** Unchanged behavior: within one call, ingredients sharing an item sum before rounding. The response is still `{"count": <distinct items>}`, 422 for bad servings and 404 for an unknown recipe, an empty week gives `{"count":0}`, and `POST /api/checkout/{id}` writes the merged line to `history` with the merged quantity. Without a session cookie both shop routes return 401.
- **AC9** `python -m unittest discover -s tests -v` (`mise run test`) passes. `mise run check` passes.

## Data and migration
No schema change. No new table or column, no backfill. Rollback is a code revert. Lines merged by the new code are ordinary `groceries` rows, so the old code reads them as before.

## Risks
- **Over-buying from rounding.** Packages are rounded per call and then added. Two 100 g needs of 250 g flour make 2 packages, where one combined call would make 1. This errs toward buying enough and never too little, and the user can edit quantity. Do not "fix" it by guessing the amount from the line, since `groceries` stores packages only. State this in the README sentence.
- **Lost update.** Use one SQL statement for the merge (`UPDATE ... SET quantity=quantity+? WHERE id=(SELECT min(id) ...)`, then insert if `rowcount` is 0) rather than read, add and write in Python. Reviewers should check this and the NULL-safe store match (`store_id IS ?`).
- **Data loss.** The change only adds to `quantity` on open lines. Nothing is deleted. Reviewers should check that `done=1` rows, `history` and `catalog` are never touched.
- **Behavior change for users.** A second click on the same recipe now raises one line instead of adding another. The existing test that records the old behavior must be rewritten, not deleted.
- **Auth.** No new routes. The shop routes stay under `/api/`, covered by the middleware.

## Tests to add or change
In `tests/test_recipes.py` (class `RecipeShoppingTests`, helpers `catalog`, `create`):
- Change `test_line_uses_catalog_store_and_repeat_shopping_adds_another_line` into `test_repeat_shopping_adds_to_the_same_line`. It expects `[(2, 2)]` (AC2).
- Add tests: two recipes, same item (AC1); different store, different package size and different item stay separate (AC4); a done line is not merged into (AC5); a manual line from `add_item` is merged into (AC6); two pre-existing matching lines, the lower id gets the quantity (AC7, insert the second row with `self.sql`); checkout of a merged line writes the merged quantity to `history`, and shop routes return 401 with `token=None` (AC8).

In `tests/test_meal_plans.py` (class `MealPlanShoppingTests`):
- Add: recipe shopped, then the week shopped, gives one line with quantity 2 (AC3). Shopping the week twice gives one line with doubled packages.
