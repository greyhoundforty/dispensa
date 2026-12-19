# 001-api-regression-tests: API regression tests and migration checks

## Goal
Give the maintainer a single command that proves the existing API still behaves as it does today, and that starting the app against an older database never loses data. Today `mise run check` is only a syntax check.

## Scope
**In**
- A test suite in `tests/` using only the standard library (`unittest`, `subprocess`, `urllib`, `sqlite3`, `tempfile`). No new dependencies (`httpx`/`pytest` are not installed, so FastAPI `TestClient` is out).
- Each test class starts `uvicorn app:app` on a free port as a subprocess with `PANTRY_DB` in a fresh temp dir and `PANTRY_PASSWORD=test`, and stops it afterwards. The suite must never read or write `data/pantry.db`, the Docker volume or `.env`.
- Tests pin **current** behavior of: auth, `/api/state`, items, stores, checkout, recipes, meal plans, shopping from recipes and plans.
- Schema and startup-migration checks (see AC11 to AC13).
- A `mise` task `test` running the suite (`python -m unittest discover -s tests`). Add it to `check` only if the suite runs in under 30 seconds.

**Out**
- Any change to `app.py`, `recipes.py` or `static/`. If a test exposes a bug, record it in the build notes and pin the current behavior. Do not fix it in this job.
- Browser, Docker and frontend tests.
- A migration tool, new tables or new columns.
- Expense tracking. Changes to the single-account auth.

## Acceptance criteria
Command for all: `python -m unittest discover -s tests -v` (run from the repo root).

- AC1: The command exits 0 and reports at least 25 tests, none skipped.
- AC2: Auth. Any `/api/*` route other than `/api/login` returns 401 without a cookie. A wrong password at `/api/login` returns 401. The correct password returns 200 and sets an `HttpOnly` `pantry_session` cookie. After `/api/logout`, the old cookie gets 401 again. A server started with an empty `PANTRY_PASSWORD` returns 401 on `/api/state` and rejects login.
- AC3: `GET /api/state` on a fresh database returns the keys `recipes`, `stores`, `catalog`, `groceries` and `history`, with the 3 seeded stores (Harris Teeter 7, Walmart 14, Sam’s Club 30 days) and the others empty.
- AC4: Items. `POST /api/items` creates a catalog row and a groceries row. Posting the same name in a different case reuses the catalog row (still 1 row) and adds a second groceries row. `quantity` or `package_size` of 0 or negative returns 422. An empty name returns 422. `PUT` changes quantity and `done`. `DELETE` removes only the groceries row and leaves the catalog row.
- AC5: Stores. `POST /api/stores` adds a store. A duplicate name returns a server error without changing the stored data. `cadence` 0 or 366 returns 422. A malformed `next_trip` returns 422. `PUT` updates the fields.
- AC6: Checkout. Items marked `done` for a store move to `history` with `purchased_at` set to today, and are removed from `groceries`. Not-done items stay. The response `count` matches. The store's `next_trip` becomes today plus its `cadence` days. Checkout with id `0` handles items with no store and leaves every store's `next_trip` unchanged.
- AC7: Recipes. Create, read (`GET /api/recipes` and `/api/state`), update and delete work. Validation: no ingredients, `servings` 0, a non-URL `source_url` and quantity 0 each return 422. Unknown recipe id returns 404 on update, delete and shop. A new ingredient with no `item_id` creates a catalog item with category `Other`. An ingredient whose unit differs from its catalog item's unit returns 409. An unknown `item_id` returns 422.
- AC8: `POST /api/recipes/{id}/shop` with `servings` double the recipe's adds groceries lines whose `quantity` is `ceil(scaled amount / package_size)`. The response `count` is the number of distinct items. Two ingredients that share one `item_id` produce one groceries line.
- AC9: Meal plans. `PUT /api/meal-plans/{day}/{slot}` sets a slot. A second `PUT` to the same slot replaces it (still 1 row). An invalid slot (e.g. `brunch`) and an invalid date return 422. An unknown recipe returns 404. `GET /api/meal-plans?start=D` returns only days D to D+6. `DELETE` clears the slot. Deleting a recipe also removes its meal-plan rows (cascade).
- AC10: `POST /api/meal-plans/shop?start=D` adds groceries lines for the planned meals in D to D+6 only, scaled by each meal's servings, and returns the `count`. An empty week returns `{"count": 0}` and adds nothing.
- AC11: Schema. After first start on an empty file, `sqlite3` shows exactly these tables: `stores`, `catalog`, `groceries`, `history`, `sessions`, `recipes`, `meal_plans`. Their column names and `NOT NULL`/`UNIQUE` constraints match an expected map written into the test file.
- AC12: Migration from an older database. The test builds a temp DB that has only the original tables (no `recipes`, no `meal_plans`) and contains known rows in `stores`, `catalog`, `groceries` and `history`. After the app starts on it, all old rows are byte-for-byte unchanged, and `recipes` and `meal_plans` now exist and work (a recipe can be created and planned).
- AC13: Idempotence and rollback. Starting the app twice on the same DB leaves the row counts unchanged, with no duplicated seed stores. The test restores the pre-start copy of the file, which is the documented rollback, and the app starts again on it with the old rows intact.
- AC14: Hygiene. After the run, `git status --porcelain` shows only the new files in `tests/` and `mise.toml` (and nothing under `data/`), no server process is left on the test ports, and `mise run check` still passes (`docker compose config` needs Docker, so say so in the notes if it was not run).

## Data and migration
No schema change. The suite only reads the schema. Migration is the existing `CREATE TABLE IF NOT EXISTS` at import time, and AC12 and AC13 test it. Rollback for this job is to delete `tests/` and revert the `mise.toml` edit. The household database is never touched.

## Risks
- **Data loss:** a test that picks up the default `PANTRY_DB` would hit `data/pantry.db`. The harness must set `PANTRY_DB` to a temp path every time, and fail loudly if it resolves to anywhere else. Reviewers should check this first.
- **Auth:** tests must not weaken or bypass the middleware, for example by adding a test-only route or a default password. Do not commit any password other than the throwaway `test`.
- **Import-time side effects:** `app.py` creates the DB directory and tables on import, so tests must use a subprocess per database, not an in-process import.
- **Flakiness:** fixed port 8099 can collide with a dev server. Use an ephemeral free port, wait for readiness with a timeout, and always kill the server in `tearDownClass`.
- **Known quirks to pin, not fix:** `PUT` and `DELETE /api/items/{id}` return `ok` for a missing id. A duplicate store name surfaces as an unhandled 500. Sessions are never expired. Flag these in the build notes for a later job.
