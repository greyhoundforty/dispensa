VERDICT: PASS

Scope reviewed: the builder's `tests/` and `mise.toml` (commits `fe0f52e`, `eecb58f`). I did not review `.bob/` or `factory/` from `c775216`, as instructed.

## Evidence I gathered myself
- `python -m unittest discover -s tests -v`: `Ran 74 tests in 12.08s`, `OK`, no skips. This meets AC1 (at least 25 tests).
- `mise run check`: exit 0. It ran `test` first (74 OK, 11.7s), then `compileall`, `node --check` and `docker compose config --quiet`. Docker was available here, so the whole check passed.
- After both runs, `pgrep -fl uvicorn` showed no server left behind. No `data/` directory exists. `git status --porcelain` shows only `factory/` bookkeeping (`board.json`, `build.md`, this round folder), which is not the builder's code. `tests/__pycache__` is gitignored.
- The two builder commits touch only `tests/` and `mise.toml`. `app.py`, `recipes.py` and `static/` are untouched. No `.env`, database or `factory/` file is committed by the builder.
- No new dependencies. The suite uses only `unittest`, `subprocess`, `urllib`, `sqlite3`, `tempfile`, `json`, `re` and `pathlib`.

## Acceptance criteria
- AC1: met. See above.
- AC2: met. `AuthTests` covers every route without a cookie. It also reads `/openapi.json` to pick up routes that are added later. It covers a wrong password (401, no cookie), an `HttpOnly` cookie on login, and logout (the old cookie gets 401). `EmptyPasswordTests` covers the empty-password server.
- AC3: met. `StateTests` runs with `RESET = False`, so it sees a truly fresh database.
- AC4 to AC10: met. Each criterion has a matching test, and the build notes name it. The edge cases are well covered: exact-multiple rounding, shared `item_id` rounding once, 409 saving nothing, week boundaries D-1 and D+7, cascade delete, and empty week.
- AC11: met. The `EXPECTED` map covers columns, NOT NULL, primary keys, unique sets and foreign keys, including `ON DELETE CASCADE`.
- AC12: met. The old DB has only the 5 original tables. The test compares value and SQLite type per row, and compares the original DDL. It checks that the old session still works and that a recipe can be created and planned.
- AC13: met. Idempotence is checked on a fresh DB and on a migrated DB. The rollback test restores the pre-start copy and starts the app on it again.
- AC14: met. See above. `build.md` says Docker was available and that `docker compose config` ran.

## Risk check: data loss (the spec says to check this first)
No finding. In `tests/support.py`:
- `AppServer.__init__`, `start()`, `sql()` and the helpers in `test_schema_migration.py` all call `assert_disposable()`. It requires the DB's parent to be a temp directory that `disposable_directory()` created and that is still live, and it rejects any path under the repo.
- `PANTRY_*` and `UVICORN_*` variables are removed from the child environment, so the default `data/pantry.db` cannot be picked up. `PANTRY_DB` and `PANTRY_PASSWORD=test` are set explicitly.
- Two tests pin the guard itself: a DB inside the repo and a DB in a foreign temp dir are both refused.
- I did not run the suite with `PANTRY_DB` pointing at a real database. The guard is enforced in code, so it needs no manual step.

## Risk check: auth and flakiness
- The tests add no test-only route, default password or middleware change. The only password committed is `test`.
- The server binds with `--port 0` and the harness reads the real port from the uvicorn log. This avoids collisions with a dev server on 8099. The 20 s readiness timeout and `terminate()` then `kill()` cleanup run through `addClassCleanup` and `addCleanup`.

## Findings
None. There are no blockers.

## Notes (minor, no change required for PASS)
1. `tests/test_catalog_api.py:6`: `TODAY = str(date.today())` is computed at import. If a run straddles midnight, `test_fresh_database_state` (line 21) and `test_done_items_move_to_history` (line 157) compare against a stale date. The risk is tiny. If you want to remove it, compute the date inside each test.
2. `tests/test_catalog_api.py:164`: `date.today()` in the test and the server's own `date.today()` assume the same timezone and day. That holds here, because the server is a subprocess of the same user. It carries the same midnight caveat as note 1.
3. `tests/test_schema_migration.py:134-135`: there is a stray double blank line inside `SchemaTests`, and the class holds the two guard tests next to the schema tests. This is cosmetic only.
4. `mise.toml`: `check` now depends on `test`, which adds about 12 s to every check. The spec allows this because the suite is under 30 s. Re-evaluate if the suite grows past that limit.
5. The mutation check in `build.md` (changing `ceil` to `int`, removing `ON DELETE CASCADE`) is useful evidence. The one mutant that still passed (`if rows and id` to `if rows`) is correctly explained as equivalent.
6. The quirks are pinned and listed in the build notes for a later job: the 200 for a missing item id, the 500 for a duplicate store name, sessions that never expire, the whitespace-only item name, the 500 for an unknown `store_id`, and the 200 for a missing store id. The suite pins current behavior and does not fix it, as the spec asks.
