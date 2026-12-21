# Dispensa

**Shop. Cook. Plan.**

Dispensa (Italian for pantry) is a self-hosted household grocery manager, recipe library and meal planner designed around shopping at multiple stores. Inspired by KitchenOwl, it focuses on what to buy, where to buy it, when to shop and how much to purchase. Expense tracking is intentionally out of scope.

**Status:** v0.2.0 development prototype, previously named Pantry.  
**Target repository:** https://github.com/greyhoundforty/dispensa (public; creation not yet verified).

## Features

| Capability | Status |
| --- | --- |
| Master grocery list, Where tags and per-store filters | Available |
| Custom stores, preferred store and remembered item defaults | Available |
| Shopping cadence, next trip dates and aisle ordering | Available |
| Package counts and sizes, checkout and purchase history | Available |
| Recipe library, manual editing, search and serving scaling | Available |
| Recipe ingredient mapping and shopping list generation | Available |
| Weekly breakfast, lunch and dinner planning | Available |
| Single household password and persistent SQLite | Available |
| Installable web app | Initial manifest support; no offline writes |
| Recipe import from a web address (schema.org JSON-LD), reviewed before saving | Available |
| Per-store package catalog | Planned |
| Consolidating repeated recipe additions into one open grocery line | Available |
| Pantry inventory, unit conversions and smart restocking | Planned |

Default stores are Harris Teeter (7 days), Walmart (14 days) and Sam’s Club (30 days). These are editable defaults, not confirmed household schedules. Monthly currently means 30 days, not a calendar-month recurrence. Initial trip dates are today; checkout advances the next trip relative to today. Aisle order is customizable by store. No sample groceries are inserted.

## Quick start

Prerequisites: Docker with Compose, Git, mise, Beads (`bd`) and GitHub CLI (`gh`) for development. On the current development machine these tools are already installed.

For a **new installation only**, create a local environment file and set a long, unique household password:

```sh
cp .env.example .env
# Edit .env before starting.
docker compose up --build -d
```

Open http://127.0.0.1:8000. API documentation is at http://127.0.0.1:8000/docs.

For an existing Pantry installation, keep the existing `.env`, `compose.yaml`, project directory and volume. Do not overwrite them with fresh-install defaults.

## Architecture

- Backend: Python, FastAPI, Pydantic and direct SQLite access.
- Frontend: responsive vanilla HTML, CSS and JavaScript; no Node build step.
- Deployment: Docker Compose, bound to loopback by default.
- Authentication: one shared household password and server-side session tokens. Individual accounts are deliberately deferred.
- Development: mise for tool versions and tasks; Beads for dependency-aware work tracking; Git and GitHub for source control.

```text
dispensa/                 # Repository name; existing local directory may remain pantry
├── app.py                # API, authentication, groceries, stores, history
├── recipes.py            # Recipes and meal planning API
├── static/
│   ├── index.html        # Main interface
│   ├── recipes.js        # Recipe and meal planner UI
│   ├── manifest.json
│   ├── icon.svg
│   └── sw.js
├── requirements.txt
├── Dockerfile
├── compose.yaml
├── .env.example
├── .gitignore
├── mise.toml             # Developer tooling overlay
├── AGENTS.md             # Coding agent instructions
├── DEV-WORKFLOW.md
├── seed-beads.sh
├── .beads/               # After Beads initialization
└── README.md
```

SQLite tables: `stores`, `catalog`, `groceries`, `history`, `sessions`, `recipes`, `meal_plans`. New recipe tables are created automatically on startup; a versioned migration framework is not yet implemented.

## Development workflow

Merge the previously supplied developer tooling overlay into the existing source tree if it has not already been applied. Append its ignore rules rather than replacing existing ones. Review `mise.toml`, then:

```sh
mise trust
mise install
mise run setup
```

The supplied configuration uses Python 3.12, Node 22 and the latest Beads release. Pin Beads to a tested version after verifying the local setup. If the mise GitHub backend cannot install Beads, use the existing local `bd` installation and adjust the tool entry accordingly.

| Command | Purpose |
| --- | --- |
| `mise run setup` | Install Python dependencies in the local virtual environment |
| `mise run up` | Build and start the application |
| `mise run down` | Stop containers without deleting data |
| `mise run logs` | Follow service logs |
| `mise run check` | Python compilation, recipe JavaScript syntax and Compose configuration checks |
| `mise run backup` | Stop service briefly, copy SQLite database, restart service |
| `mise run issues` | List ready Beads work |

The check task is not a full regression suite. Docker builds, browser behavior and migrations must be tested separately.

### Beads and Codex

Initialize Git only if needed (`git init -b main`). If Beads is not already initialized, run `bd init --prefix dispensa` and follow the installed version's prompts. Run `bd prime` to load the workflow. Run `bash seed-beads.sh` only once if the backlog has not already been populated. Preserve existing issue IDs if Beads is already initialized.

For each development task:

1. Run `bd ready` and `bd show <id>` to select and inspect work.
2. Claim the issue using `bd update <id> --status in_progress`.
3. Implement a small, focused change; record dependencies and follow-up issues.
4. Run `mise run check` and relevant regression tests against disposable data.
5. Close the issue only after verification (`bd close <id>`), then commit code and appropriate Beads records following `bd prime` guidance.

Open the existing project directory in Codex and have it read `AGENTS.md`, this README and `DEV-WORKFLOW.md` before modifying the application. The initial handoff task is to inspect the local state, establish the public repository, complete branding and verify the baseline. Do not assume any previous ZIP matches uncommitted local changes.

## Public GitHub repository

The intended repository is `greyhoundforty/dispensa`, public, with `main` as the default branch. Verify the authenticated account with `gh api user --jq .login` and inspect `git status`, `git remote -v` and `gh repo view greyhoundforty/dispensa` before creating anything. If the repository already exists, inspect it and reconcile the remote rather than recreating it.

Before staging, ensure `.gitignore` excludes `.env`, `.env.*` (except `.env.example`), `*.db`, `*.db-*`, `*.sqlite*`, `data/`, `backups/`, `.venv/`, `__pycache__/`, `.pytest_cache/`, `node_modules/` and `.DS_Store`. Review Beads records for private household information. Ignore rules do not remove previously tracked secrets; inspect existing history as well as staged changes before publishing.

After reviewing and staging only intended source files, commit the baseline. If the repository does not exist and no `origin` remote is configured:

```sh
gh repo create greyhoundforty/dispensa --public --source=. --remote=origin \
  --description 'Self-hosted grocery management, recipes and meal planning' --push
```

Verify the remote, visibility and branch after creation. Do not publish passwords, session tokens, database files, backups or actual household shopping data. A public repository does not by itself grant an open-source license; license selection is pending.

## Data preservation and upgrades

**Branding is separate from infrastructure.** Keep the existing Compose project identity, `pantry` service, `pantry_data` volume, `/data/pantry.db` database path and `PANTRY_*` environment variables until an explicit migration is designed and tested. Changing the project directory or Compose project name can cause Docker to attach a different volume.

Before upgrading, verify the current project and mounted volume with `docker compose ls` and `docker inspect` on the existing container. Back up using `mise run backup` (brief downtime), or stop the service and copy the database:

```sh
mkdir -p backups
docker compose stop pantry
docker compose cp pantry:/data/pantry.db "backups/pantry-$(date +%Y%m%d-%H%M%S).db"
docker compose start pantry
```

Verify the backup exists and is readable before proceeding. Keep it outside version control. For a v0.1 to v0.2 upgrade, copy the updated `app.py`, `recipes.py`, `Dockerfile`, `static/index.html` and `static/recipes.js` into the existing project, preserving local configuration. Rebuild from the same directory with `docker compose up --build -d`. Check existing groceries, stores and history after launch. Never run `docker compose down -v` against the household deployment. Test schema changes and restore procedures on a disposable copy first.

### Migration and rollback

On startup v0.2 adds `recipes` and `meal_plans` if absent. Existing tables remain intact. To roll back, restore the prior application files and Dockerfile, keep the same Compose configuration, directory and volume, then run `docker compose up --build -d pantry`. The prior version ignores both added tables. Leave them in place to retain recipes and plans for a later upgrade. Generated shopping entries remain ordinary groceries. Restoring a pre-upgrade backup instead would discard subsequent household changes.

## Recipe and shopping behavior

Recipes store ingredients, instructions, serving counts and an optional source URL. Ingredient quantities scale with servings and map to the grocery catalog. Preferred store and package size determine the shopping entry. For example, a recipe requiring four eggs can produce one 24-count package entry if that is the configured catalog package. The current calculation assumes no existing pantry inventory. Units must match; automatic conversion is not implemented. Adding a recipe or a week to shopping adds its packages to the oldest open line with the same item, store, package size and unit, and starts a new line otherwise; lines already ticked as bought are never merged into. Packages are rounded up for each addition before they are added, so two small needs of the same item can buy more than one combined need would; edit the quantity if that is too much. Repeating an addition adds the need again. Weekly meal planning aggregates ingredient requirements. **Import from URL** reads schema.org Recipe JSON-LD from a web page and opens the editor prefilled; nothing is saved until you choose Save. The server refuses non-HTTP addresses and addresses that resolve to private, loopback or link-local networks (checked again on every redirect, at most 3), waits at most 5 seconds and reads at most 1 MB. Only tests set `PANTRY_ALLOW_PRIVATE_URLS=1` to fetch from local fixture servers.

In **Recipes**, choose **New recipe**. Select a catalog item for each ingredient or leave it on automatic matching. Saving creates missing names under Other with a one-unit package and no preferred store. To set a different package size or store, add that name through Shopping with the desired defaults. Use **View** to scale a recipe without changing its saved servings. In **Meal plan**, choose a slot in the Monday–Sunday week and set its servings. **Add week to shopping** combines quantities by catalog item before rounding up to whole packages. Deleting a recipe also removes its planned meals.

## Roadmap

| Priority | Work |
| --- | --- |
| P1 | Complete Dispensa branding, repository setup and CI |
| P1 | Automated API regression tests, migration and backup checks |
| P1 | Import recipes from structured website metadata with review before saving |
| P1 | CSV import for store staples, package sizes and schedules |
| P1 | Store-specific package sizes and alternative stores |
| P1 | Consolidate duplicate grocery requirements safely |
| P2 | Pantry inventory and compatible unit conversions |
| P2 | Smart restocking using purchase history, inventory and upcoming trips |
| P2 | Calendar-aware trip cadence and improved mobile/offline shopping |

Smart restocking should start with explainable purchase-frequency estimates and user-approved suggestions. Inventory and package modeling should precede automatic restocking. No paid APIs are required for the core roadmap. Preserve the single-account model and exclude expense tracking.

## Security and known limitations

The app is an early development prototype, not security-audited or intended for direct public Internet exposure. Keep the loopback binding. For access from other household devices, configure a trusted HTTPS reverse proxy and explicitly pass `PANTRY_SECURE_COOKIE=1` into the container environment (the current Compose file does not pass it automatically). All users sharing the password have equal access. PWA installation depends on browser support and a secure context; offline synchronization is not implemented. The history view returns the latest 200 purchases. Formal migrations, full automated tests and CI are pending.

This README describes the supplied v0.2 source and developer tooling, not a verified live deployment. The repository creation, branding changes in application code, local tooling execution and CI setup still need to be verified in Codex.
