VERDICT: PASS

Scope: `tests/` and `mise.toml` on `factory/001-api-regression-tests` (`git diff main...factory/001-api-regression-tests`). Files from maintainer commit c775216 (`.bob/`, `factory/`) were not reviewed, as instructed.

## Checks

- **Household database safety (checked first): OK.**
  - `tests/support.py:40-43` `assert_disposable()` accepts a path only if its parent is a live directory made by `disposable_directory()` (`tempfile.TemporaryDirectory(prefix='pantry-test-')`, resolved). It also rejects anything under the repo. `AppServer.__init__` and `start()` call it. The `sql()` helper and the `schema_of`, `dump` and `make_old_db` helpers in `test_schema_migration.py` call it before `sqlite3.connect`.
  - `support.py:71-73` removes inherited `PANTRY_*` and `UVICORN_*` variables, then sets `PANTRY_DB` to the temp path. The app's default (`app.py:10`, `data/pantry.db`) is therefore never reached.
  - `test_schema_migration.py:131-139` tests that a repo path and a temp dir the harness did not create are both refused.
  - No test code reads or writes `data/`, `.env` or the Docker volume. `grep` over `tests/` finds no reference to `.env`, `data/` or `pantry.db`. `ls data` shows no `data/` directory was created.
  - The destructive statements are limited to `DELETE FROM <table>` in `ServerCase.setUp` (`support.py:163-164`). The table names are a hard-coded tuple, and the statements run only on the temp DB. The only `shutil` use is `copy2` between temp files (`test_schema_migration.py:229,236`). There is no `rmtree`, `unlink` or `os.remove`.
- **Auth: OK.** No change to `app.py`, `recipes.py` or `static/`. No test-only route or default password was added. The only password literal is the throwaway `test` (`support.py:22`, `test_auth.py`). The empty-password case uses `''`. The suite pins the middleware behavior and does not bypass it.
- **Injection: OK.** The only dynamic SQL is the f-string with constant table names (`support.py:164`) and `PRAGMA ...({t})` on names read from the temp DB's own `sqlite_master` (`test_schema_migration.py:68-71,91`). Everything else uses `?` parameters. There is no HTML output.
- **Input validation / schema changes: N/A.** No new API fields and no schema change. The suite only reads the schema.
- **Secrets or databases in the commit: OK.** The branch diff outside `.bob/` and `factory/` is `mise.toml` and six `tests/*.py` files. `git ls-files` shows no `.db`, `.env`, `.pyc` or `__pycache__` entries. The `tests/__pycache__/` that exists on disk is gitignored and untracked.
- **Process and network exposure: OK.** The server binds `127.0.0.1` on an OS-assigned port (`--port 0`), the request opener bypasses proxies, and `stop()` terminates and then kills the process. `mise.toml` only adds `test` and `depends = ["test"]` on `check`, which runs no new shell beyond `python -m unittest`.

## Findings

None.

## Notes (minor, non-blocking)

- `tests/support.py:42`: `assert_disposable` trusts the in-process `_test_dirs` set. That is the right design here. Keep every new test going through `disposable_directory()`, and never construct `AppServer` with a path built any other way.
- `tests/support.py:22` and `test_auth.py`: the throwaway password `test` is committed. This is allowed by the spec and is only ever used against temp databases.
- The auth tests pin `SameSite=strict` and no `Secure` flag (`build.md` AC2). That records current behavior. If a later job turns on `PANTRY_SECURE_COOKIE`, this test will need an update.
- The quirks listed in `build.md` (no session expiry, missing-id `PUT`/`DELETE` returning `ok`, duplicate store name returning 500, whitespace-only item name accepted) are app behavior. They are correctly out of scope here, so they are worth a follow-up job.
