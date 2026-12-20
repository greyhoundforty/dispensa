# Build notes: 001-api-regression-tests

## Round 0

Branch `factory/001-api-regression-tests` confirmed with `git branch --show-current`.

### What changed
Only `tests/` and `mise.toml` changed. `app.py`, `recipes.py` and `static/` are untouched.

- `tests/support.py`: harness. `AppServer` runs `python -m uvicorn app:app` as a subprocess on an ephemeral free port. It sets `PANTRY_DB` to a file in a fresh temp dir and `PANTRY_PASSWORD=test`, removes any inherited `PANTRY_*` variables, waits up to 20 s for readiness, and kills the process in cleanup. `assert_disposable()` refuses any DB path that is not inside a temp directory the harness created itself, or that is inside the repo. `ServerCase` starts one server per class and resets the data tables to a fresh install before each test (3 seed stores, the rest empty).
- `tests/test_auth.py`, `test_catalog_api.py` (state, items, stores, checkout), `test_recipes.py` (recipes and recipe shopping), `test_meal_plans.py` (plans and week shopping), `test_schema_migration.py` (schema, migration, idempotence, rollback).
- `mise.toml`: new task `test` (`python -m unittest discover -s tests`). `check` now depends on `test`; the suite takes about 12 s, under the 30 s limit.

Commits (the commit history here was written by the maintainer's git identity while I worked, not by me):
- `fe0f52e` Exercise the household API and SQLite upgrades with 73 isolated regression tests (tests plus `mise.toml`)
- `eecb58f` Restrict regression databases to test-owned directories and catch missed API and schema regressions (hardening: `assert_disposable` tightened, primary keys added to the schema map, extra checks)

I made no commits myself. Final tree is clean at `eecb58f`. `factory/` was not committed.

### Acceptance criteria
Command for all: `python -m unittest discover -s tests -v` from the repo root.

- **AC1**: exit 0, `Ran 74 tests in ~12s`, `OK`. No skips (`grep -ci skip` over the verbose output returned 0).
- **AC2**: `test_auth.AuthTests` (18 routes without cookie, including `/api/logout` and an unknown `/api/*` path, return 401; unknown cookie 401; wrong password 401 with no cookie; correct password 200 with `HttpOnly` `pantry_session` (also `SameSite=strict`, no `Secure`); logout kills only that session and the old cookie gets 401) and `EmptyPasswordTests` (server started with `PANTRY_PASSWORD=''`: `/api/state` 401, login with `''` and `test` rejected, a forged session row in the DB still gets 401). Passed.
- **AC3**: `StateTests.test_fresh_database_state`, with no reset, checks the five keys, the three seeds with cadence 7, 14, 30, and the other lists empty. Passed.
- **AC4**: `ItemTests`. Covers create (catalog and groceries rows), case-insensitive reuse (1 catalog row, 2 groceries rows), 422 for quantity or package_size 0 and negative and for an empty name, PUT of quantity and done, and DELETE leaving the catalog row. Passed.
- **AC5**: `StoreTests`. Covers add, duplicate name returns 500 with stores unchanged, 422 for cadence 0 and 366, malformed and impossible `next_trip` and an empty name, boundaries 1 and 365 accepted, and PUT updates. Passed.
- **AC6**: `CheckoutTests`. Covers done items moving to history with today's date, not-done and other-store items staying, `count`, `next_trip` = today + cadence, id `0` handling store-less items with all store rows unchanged, and no-op cases. Passed.
- **AC7**: `RecipeTests`. Covers create, read via `/api/recipes` and `/api/state`, update, delete, 422 cases (no ingredients, servings 0, bad URL, quantity 0, empty name or unit), 404 for update, delete and shop, new ingredient creating a catalog item with category `Other`, 409 on unit mismatch (no partial save), and 422 for an unknown `item_id`. Passed.
- **AC8**: `RecipeShoppingTests`. A recipe for 2 with flour 300 g (package 250) shopped for 4 gives quantity 3 (`ceil(600/250)`). `count` is 2 distinct items. Two ingredients sharing one `item_id` give one line (`ceil(800/250)` = 4). Passed.
- **AC9**: `MealPlanTests`. Covers set, replace (1 row), 422 for invalid slot and date, 404 for an unknown recipe, GET returning only D to D+6 (days D-1 and D+7 excluded), DELETE clearing one slot, and recipe delete cascading to meal-plan rows. Passed.
- **AC10**: `MealPlanShoppingTests`. Servings scaled per meal, days outside D to D+6 ignored, `count` returned, and an empty week returns `{"count": 0}` and adds nothing. Passed.
- **AC11**: `SchemaTests.test_first_start_creates_exactly_the_expected_schema` compares the exact table set and, per table, columns with NOT NULL, unique column sets, primary keys and foreign keys (including `ON DELETE CASCADE`) against the `EXPECTED` map in the test file. Passed.
- **AC12**: `MigrationTests`. Builds a DB with only the five original tables and known rows (including a NULL-heavy history row, non-ASCII text and a stored session). After start, `catalog`, `groceries`, `history` and `sessions` rows (value and SQLite type) are identical, the old store rows are unchanged (Walmart keeps cadence 3), the original DDL is unchanged, only the two missing seed stores are added, and a recipe can be created and planned. The pre-existing session cookie still works. Passed.
- **AC13**: `IdempotenceAndRollbackTests`. Second start leaves every table byte-identical on both a fresh and a migrated DB, with no duplicated seeds. Restoring the pre-start copy gives the five old tables with old rows, and the app starts on it again with the old rows intact. Passed.
- **AC14**:
  - `git status --porcelain` after the run: empty, with no `data/` directory created. This was checked before I wrote this file. `factory/jobs/001-api-regression-tests/build.md` is the only addition now. `PYTHONDONTWRITEBYTECODE=1` is set for the server subprocesses.
  - `pgrep -fl uvicorn` after the run: nothing left running.
  - `mise run check` exits 0 (runs `test`, then `compileall`, `node --check static/recipes.js` and `docker compose config --quiet`). Docker was available, and `docker compose config --quiet` also exited 0 on its own.
  - Note: `git status` was empty because `.bob/` and `factory/` were already committed in `c775216`.

Extra verification: I temporarily mutated the app to confirm the tests can fail, then reverted it (`git status` clean, `app.py` and `recipes.py` unchanged). Changing `ceil` to `int` failed 4 shopping tests, and removing `ON DELETE CASCADE` failed the cascade and schema tests. Changing `if rows and id` to `if rows` in checkout still passed. That is an equivalent mutant, since an `UPDATE ... WHERE id=0` matches no row.

No browser or Docker-runtime tests were run (out of scope).

### Quirks pinned, for a later job (not fixed here)
1. `PUT` and `DELETE /api/items/{id}` return `{"ok": true}` for an unknown id (pinned in `test_quirk_put_and_delete_of_missing_id_return_ok`).
2. A duplicate store name on `POST /api/stores` returns an unhandled 500 (pinned).
3. Sessions have no expiry. They persist across restarts, and the migration test relies on the old session still working. There is no direct test of non-expiry, since it cannot be shown without a clock.
4. Checked by hand, not pinned in the suite: `POST /api/items` with a whitespace-only name returns 200 and creates a catalog item named `''` (the `min_length` check runs before the strip). `POST /api/items` with an unknown `store_id` returns 500 (foreign key error). `PUT /api/stores/{id}` with an unknown id returns `{"ok": true}`.
5. `POST /api/recipes` with an ingredient name that already exists in the catalog under a different unit returns 409 (pinned in `test_unit_mismatch_by_name_is_409`). That is consistent with the rule, but it means a recipe cannot introduce an ingredient in a new unit.

### Data and rollback
No schema change and no household data touched. The suite never reads or writes `data/pantry.db`, the Docker volume or `.env`. Rollback for this job: delete `tests/` and revert the `mise.toml` edit (the `test` task and `depends = ["test"]` on `check`).
