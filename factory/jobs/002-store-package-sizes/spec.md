# 002-store-package-sizes: Support store-specific package sizes

## Goal
The same item often comes in different package sizes at different stores (milk is 1 L at Harris Teeter, 2 L at Sam's Club). A household can record a package size per store for an item. Shopping from a recipe or meal plan then rounds up to whole packages of the size that the item's store actually sells.

## Scope
**In**
- New per-item, per-store package size override. The existing `catalog.package_size` stays as the default for stores without an override.
- API to set, clear and read overrides.
- Recipe shopping (`recipes.shop`) uses the override for the catalog item's own `store_id`.
- Minimal UI in `static/index.html`: the grocery add and edit forms can remember the size for the selected store, and the add form fills the size from an override.
- Tests (see end).

**Out**
- Per-store units. The unit stays on the catalog item, and recipe unit matching is unchanged.
- Any price, cost or expense field.
- Changing what `POST /api/items` writes to `catalog`. It still ignores overrides and the client-supplied size still wins.
- Rewriting existing `groceries` or `history` rows.
- Auth changes, new dependencies, a migration tool.

## Acceptance criteria
Item `Flour` has default size 250 g and `store_id` 2, and the app runs on a disposable database.

- **AC1** `PUT /api/catalog/{item_id}/store-sizes/{store_id}` with `{"package_size": 500}` returns 200 `{"ok": true}`. A second PUT with 750 replaces the first and leaves one row (upsert).
- **AC2** `GET /api/state`: every `catalog` row has `store_sizes`, a list of `{store_id, package_size}` ordered by `store_id`. It is `[]` for an item with no overrides. Existing catalog fields and the top-level state keys are unchanged.
- **AC3** `DELETE /api/catalog/{item_id}/store-sizes/{store_id}` returns 200 `{"ok": true}`, removes that override and leaves other stores' overrides. Deleting an override that does not exist also returns 200.
- **AC4** Invalid input changes nothing. `package_size` of 0, a negative number, a missing field or a non-numeric value gives 422. An unknown `item_id` or `store_id` gives 404, not 500, on both PUT and DELETE.
- **AC5** Without a valid session cookie both new routes return 401.
- **AC6** With an override of 500 for store 2, a recipe needing 600 g of Flour (`POST /api/recipes/{id}/shop`) creates one groceries line with `quantity` 2, `package_size` 500, `store_id` 2. Without the override the same recipe gives quantity 3 and size 250.
- **AC7** An override for a store other than the item's `store_id` does not change shopping results. An item with `store_id` NULL always uses the default.
- **AC8** Checkout (`POST /api/checkout/{id}`) is unchanged. The history row keeps the line's `package_size` and `unit`.
- **AC9** Fresh install and upgrade: starting the app on an empty database and on the old five-table database used by `tests/test_schema_migration.py` creates `catalog_store_sizes`. Every existing row in the old tables is byte-for-byte unchanged, and a second start changes nothing.
- **AC10** UI, one manual step: on Shopping, choose store Walmart, type an existing item, set "Units per package" to 2, tick "Remember this size for this store" and click Add grocery. Add the same item again for Walmart. "Units per package" autofills to 2. Choosing another store without an override shows the item's default. A browser run is not proven by the unit tests, so the builder must say whether it was run.
- **AC11** `python -m unittest discover -s tests -v` (`mise run test`) passes. `mise run check` passes.

## Data and migration
Additive schema change, created at import time in `app.py` next to the other tables with `CREATE TABLE IF NOT EXISTS`:

```
catalog_store_sizes(
  item_id INTEGER NOT NULL REFERENCES catalog(id) ON DELETE CASCADE,
  store_id INTEGER NOT NULL REFERENCES stores(id) ON DELETE CASCADE,
  package_size REAL NOT NULL,
  PRIMARY KEY(item_id, store_id))
```

- No `ALTER` on existing tables, no data backfill. An empty table means behavior is identical to today.
- Migration: restart the app. Test it on a copy, never on `data/pantry.db` or the Docker volume.
- Rollback: stop the app and restore the pre-upgrade copy of the database (`mise run backup` before upgrading). The old code ignores the extra table, so `DROP TABLE catalog_store_sizes` is a safe alternative that loses only the overrides.

## Risks
- **Auth**: the new routes must sit under `/api/` so the existing middleware protects them. Add no public route.
- **Data loss**: the table is only added to, so the risk is low. Reviewers should check that nothing deletes or rewrites `catalog`, `groceries` or `history` rows, and that CASCADE only removes override rows.
- **Foreign keys**: connections run with `PRAGMA foreign_keys=ON`. An unknown id would raise a 500 unless it is checked first (AC4).
- **Quirk**: `POST /api/items` still overwrites `catalog.package_size` and `catalog.store_id` with the last values submitted. Overrides are not touched, so the default can drift. This is accepted and out of scope.
- **Rounding**: `shop` uses `Fraction(str(size))`. Keep that exact arithmetic for the override size.
- **UI**: escape names with `esc()`, keep the 500px mobile layout, and add no new CSS or build step.

## Tests to add or change
New `tests/test_store_package_sizes.py` (uses `ServerCase` from `tests/support.py`; insert catalog rows with `self.sql` as `RecipeShoppingTests` does):
- AC1 and AC2: PUT creates and replaces an override, and `store_sizes` in state is ordered. An item with no overrides gives `[]`.
- AC3: DELETE removes only the targeted override, and a repeat DELETE returns 200.
- AC4: `subTest` for 0, -1, missing and `"x"` giving 422. An unknown item and an unknown store give 404 on PUT and DELETE. No row is created.
- AC5: both routes return 401 with `token=None`.
- AC6 and AC7: shopping uses the override (quantity 2, size 500). It ignores an override for another store and for an item with a NULL store. Without any override it gives quantity 3 and size 250.
- AC8: after shopping, mark the line done and check out. The history row has size 500.

Change existing tests:
- `tests/support.py`: add `catalog_store_sizes` to the first position of the table list reset in `ServerCase.setUp`. The helper `sql()` runs without foreign keys, so stale overrides would otherwise leak across tests.
- `tests/test_schema_migration.py`: add `catalog_store_sizes` to `TABLES` and an `EXPECTED` entry. Primary key `('item_id', 'store_id')`, columns `item_id`, `store_id` and `package_size` all NOT NULL, unique `{('item_id','store_id')}`, and foreign keys `('item_id','catalog','id','CASCADE')` and `('store_id','stores','id','CASCADE')`. This covers AC9 through the existing fresh-start, upgrade, idempotence and rollback tests. Add one test that drops the new table and restarts. The app recreates it empty and the other tables are unchanged.
