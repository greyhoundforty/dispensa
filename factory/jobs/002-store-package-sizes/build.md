# Build notes: 002-store-package-sizes

## Round 0

Branch `factory/002-store-package-sizes`. Commit: `b18fdac`.

### What changed
- `app.py`
  - Creates `catalog_store_sizes` with `CREATE TABLE IF NOT EXISTS`, exactly as in the spec. It sits in the existing startup `executescript`, after `catalog`. No `ALTER` and no backfill.
  - `GET /api/state`: every `catalog` row gets `store_sizes`, a list of `{store_id, package_size}` ordered by `store_id` (`[]` if none). Other fields and top-level keys are unchanged.
  - `PUT /api/catalog/{item_id}/store-sizes/{store_id}` upserts the override. The body is `{package_size}` with `gt=0` and `allow_inf_nan=False`, so 0, negatives, a missing field and non-numbers give 422. `Infinity` is rejected too, because `Fraction(str(inf))` would otherwise 500 in `shop`.
  - `DELETE` on the same path removes the override and returns 200 even if none exists.
  - Both routes check the item and the store first and return 404 for an unknown one, instead of a foreign-key 500. Both are under `/api/`, so the existing auth middleware covers them.
- `recipes.py`: `shop()` uses the override for `(item_id, item.store_id)` when the item has a store and a row exists. Otherwise it uses `catalog.package_size`. It keeps `Fraction(str(size))` and writes the size it used to `groceries.package_size`.
- `static/index.html`
  - `fields()` (shared by the add and edit forms) gets a "Remember this size for this store" checkbox. `data()` strips it from the payloads.
  - The add form fills "Units per package" from the override for the selected store, or the item's default if there is none. It does this after typing a known item name and when the store select changes. It only touches the size, and only for a known item.
  - Add with the box ticked and a store chosen: POST `/api/items`, reload state, then PUT the override. Edit with the box ticked: PUT `/api/items/{id}`, then PUT the override for the line's `item_id`.
  - No new CSS and no new dependencies.
- Tests
  - New `tests/test_store_package_sizes.py` (13 tests).
  - `tests/support.py`: `catalog_store_sizes` added first in the reset list.
  - `tests/test_schema_migration.py`: new table in `TABLES` and `EXPECTED`, plus a test that drops the table, restarts, and checks it comes back empty with the other tables unchanged.

### Acceptance criteria
Unit tests use `ServerCase`, which runs uvicorn on a temp-dir database. The household database was never touched.

| AC | How checked | Result |
|----|-------------|--------|
| AC1 | `test_put_creates_then_replaces_one_row` (PUT 500, then 750, one row left) | pass |
| AC2 | `test_state_lists_store_sizes_ordered_by_store` (stores 3, 1, 2 inserted, listed 1, 2, 3; `[]` for an item with no overrides; other catalog fields and the top-level keys unchanged) | pass |
| AC3 | `test_delete_removes_only_the_targeted_override` (second DELETE also returns 200) | pass |
| AC4 | `test_invalid_size_is_422_and_changes_nothing` (0, -1, missing, `"x"`) and `test_unknown_item_or_store_is_404_and_creates_nothing` (PUT and DELETE, no rows created) | pass |
| AC5 | `test_routes_need_a_session` (`token=None` gives 401 on both, and the stored override is untouched) | pass |
| AC6 | `test_without_override_uses_the_default` (quantity 3, size 250) and `test_override_for_the_items_store_is_used` (quantity 2, size 500, store 2). `test_meal_plan_shopping_uses_the_override` covers the meal-plan shopping path. | pass |
| AC7 | `test_override_for_another_store_is_ignored` and `test_item_without_a_store_always_uses_the_default` | pass |
| AC8 | `test_checkout_keeps_the_line_size_in_history` (history row has quantity 2, size 500, unit g) | pass |
| AC9 | The existing fresh-start, upgrade, idempotence and rollback tests, now including the new table in `TABLES` and `EXPECTED`, plus the drop-and-restart test. Old rows in `catalog`, `groceries`, `history` and `sessions` stay identical. | pass |
| AC10 | See "Browser run" below | partly run |
| AC11 | `python -m unittest discover -s tests -v`, run through `mise run test`: 88 tests OK. `mise run check`: passed (it includes `docker compose config`). | pass |

I also ran `node --check` on the inline script in `static/index.html`. It is not part of `mise run check`, and it passed.

Extra test: `test_deleting_a_catalog_row_cascades_to_overrides_only` (with `foreign_keys=ON`) checks that the cascade removes only override rows.

### Browser run (AC10)
I ran the app against a throwaway database in `/tmp` (removed afterwards) and loaded it in Chrome through the Chrome DevTools tool. I did **not** click with the mouse or type with a keyboard. I drove the real page code from a script: set the form fields, dispatched `change` events, and called `requestSubmit()` on the add and edit forms. The script's checks were:
1. Added `Eggs` for Walmart (size 1).
2. Added `Eggs` for Walmart with size 2 and "Remember" ticked. Then `state.catalog[0].store_sizes` was `[{store_id:2, package_size:2}]`.
3. Added `Eggs` for Harris Teeter with size 1, no remember. This sets the catalog default to 1 and the store to Harris Teeter (the existing `POST /api/items` overwrite quirk).
4. Typed `eggs` in a fresh add form. The store became Harris Teeter and the size 1. Switching the store to Walmart set the size to **2**. Switching to Sam's Club (no override) and back to Harris Teeter showed **1**, the default.
5. Edit form on a line: store Sam's Club, size 6, "Remember" ticked, Save. The override `{store_id:3, package_size:6}` was stored.
A screenshot of the Shopping tab at desktop width shows the checkbox row sitting between the fields row and the "Add grocery" button without breaking the layout. I did not check the 500px mobile layout visually. The new row reuses the existing `label` styles, with no new CSS.

### Notes for reviewers
- The `POST /api/items` quirk from the spec is still there. The add form overwrites `catalog.package_size` with the submitted size. So after adding Eggs at Walmart with size 2, the default also becomes 2 until another add changes it. That is why step 3 above was needed to see a distinct default. Out of scope per the spec.
- Migration: restart the app. Rollback: restore the pre-upgrade database copy, or `DROP TABLE catalog_store_sizes` (this loses only the overrides). Both are as in the spec. I tested migration only on copies in temp directories (the migration tests).
- Nothing in the change deletes or rewrites `catalog`, `groceries` or `history` rows.
- `git status` outside `factory/` is clean after the commit. I committed only `app.py`, `recipes.py`, `static/index.html`, `tests/support.py`, `tests/test_schema_migration.py` and `tests/test_store_package_sizes.py`.
