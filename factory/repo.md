# Repo context (every agent reads this first)

**Dispensa / Pantry**: a self-hosted household grocery list, recipe library and meal planner. Read `README.md` for features and `AGENTS.md` for project rules.

## Stack
- Backend: Python 3.12, FastAPI + Pydantic, SQLite via `sqlite3` (`app.py`, `recipes.py`). Run locally: `uvicorn app:app --port 8099`.
- Frontend: no build step. Vanilla JS and inline CSS in `static/index.html` and `static/recipes.js`. Installable web app (`manifest.json`, `sw.js`).
- Auth: one household password (`PANTRY_PASSWORD`), session cookie `pantry_session`, every `/api/*` route except `/api/login` is protected by the middleware in `app.py`.
- Data: SQLite at `PANTRY_DB` (default `data/pantry.db`), schema created with `CREATE TABLE IF NOT EXISTS` at import time. There is no migration tool.

## Test command
- `mise run check` is the only project check. It runs `compileall` on the Python files, `node --check static/recipes.js` and `docker compose config`. It is a syntax check, not a regression suite.
- There are no unit tests. Prove acceptance criteria by running the app against a **disposable** database:
  `PANTRY_DB=$(mktemp -d)/t.db PANTRY_PASSWORD=test uvicorn app:app --port 8099 &`, then `curl -c jar -b jar` (log in at `/api/login` first). Stop the server when done.
- Do not claim a browser or Docker test passed unless you actually ran it.

## Conventions
- Match the file you edit. `app.py` is terse with 1-space indents. `recipes.py` is regular PEP 8 with typed Pydantic models. Prefer the `recipes.py` style for new code.
- Frontend: 2-space indent in JS. Escape user text with `esc()`. UI copy is sentence case. Reuse the existing CSS (green `#315c49`, `system-ui`, mobile breakpoint at 500px) instead of adding new styles.
- Keep changes small. No new dependencies, frameworks or build steps unless the spec requires it.

## Hard rules (from AGENTS.md)
- Single-account authentication stays as it is.
- Never touch the household database, the Docker volume or `.env`. Never run `docker compose down -v`.
- Never introduce expense tracking.
- Database changes must be tested on a disposable copy, and the spec/build notes must document migration and rollback steps.
- Never commit `.env`, databases, backups or secrets.
- Do not use `bd` or markdown TODO lists for factory work. Factory state lives in `factory/`.

## Git
- One job = one branch `factory/<job-id>`, checked out in this working tree by the orchestrator.
- Builders commit with explicit paths (`git add app.py static/...`). Never `git add -A` or `git add .`, and never commit anything under `factory/`.
