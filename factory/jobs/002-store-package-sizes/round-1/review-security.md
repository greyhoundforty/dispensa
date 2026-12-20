VERDICT: PASS

## Summary

All new routes are under `/api/` and covered by the existing `auth` middleware. SQL uses `?` parameters throughout. Pydantic field bounds block 0, negatives, and non-numeric input. The new table is additive; no existing rows are touched. No secrets or databases were committed.

## Checklist

### Auth
- `PUT /api/catalog/{item_id}/store-sizes/{store_id}` and `DELETE /api/catalog/{item_id}/store-sizes/{store_id}` are both under the `/api/` prefix, so the middleware in `app.py` protects them. AC5 is verified by `test_routes_need_a_session`.
- No change to the session cookie, the `PANTRY_PASSWORD` check, or the `/api/login` exemption.

### Injection
- `app.py`: all four new SQL statements (`INSERT INTO catalog_store_sizes … ON CONFLICT … DO UPDATE`, `DELETE FROM catalog_store_sizes WHERE …`, `SELECT 1 FROM catalog WHERE id=?`, `SELECT 1 FROM stores WHERE id=?`) use `?` parameters. No string concatenation.
- `recipes.py`: the new `SELECT package_size FROM catalog_store_sizes WHERE item_id=? AND store_id=?` uses `?` parameters.
- `static/index.html`: `sizeFor()` reads only numeric fields (`store_id`, `package_size`) from the already-trusted `state` object; no unescaped user text is injected into HTML. Item names in the add and edit forms continue to pass through `esc()` as before.

### Input validation
- `StoreSize` (app.py) declares `package_size: float = Field(gt=0, allow_inf_nan=False)`. This rejects 0, negatives, missing fields, non-numeric values, and `Infinity`/`NaN`. Pydantic returns 422 for all of them (AC4).
- Path parameters `item_id` and `store_id` are typed `int`, so non-integer path segments are rejected by FastAPI before reaching the handler.

### Data safety
- `CREATE TABLE IF NOT EXISTS catalog_store_sizes` is the only schema change; no `ALTER` on existing tables.
- `ON DELETE CASCADE` on both foreign keys removes only override rows when a `catalog` or `stores` row is deleted. It does not touch `groceries` or `history`.
- Nothing in the diff deletes or rewrites rows in `catalog`, `groceries`, or `history`.
- Migration is a plain app restart; rollback is a database restore or `DROP TABLE catalog_store_sizes`. Both are documented in the spec and build notes.

### Secrets / committed files
- Committed files: `app.py`, `recipes.py`, `static/index.html`, `tests/support.py`, `tests/test_schema_migration.py`, `tests/test_store_package_sizes.py`. No `.env`, no database files, no backups.

## Notes

- `static/index.html` (shopping function): `sizeFor()` returns a numeric value (`package_size`) inserted directly into an `<input value="…">` via template literal. Numeric values carry no XSS risk, so no `esc()` call is needed here. This is consistent with how the existing code handles `g.quantity` and `g.package_size`.
- The `DELETE` route calls `known()` before attempting the delete, so an unknown `item_id` or `store_id` on DELETE returns 404 rather than a silent no-op or a foreign-key 500. This is correct and matches AC4.
