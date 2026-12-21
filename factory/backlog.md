# Backlog

Queue for `/factory next`. It runs the first unchecked line and then marks it `[x]` with the job id.
One feature per line, written as you would type it after `/factory`. A trailing `(dispensa-xxx)` is the Beads issue the line came from; `/factory` claims it when the job starts and closes it when the job is merged.

Order: tests first (they help every later job), then the P1 features, then the P2 features. Restocking comes last because it builds on inventory and store package sizes.

- [x] Add automated API regression tests and database migration checks (dispensa-o6p) (001-api-regression-tests)
- [x] Support store-specific package sizes (dispensa-9kd) (002-store-package-sizes)
- [x] Consolidate duplicate recipe grocery requirements (dispensa-2kf) (003-consolidate-recipe-groceries)
- [x] Import recipes from structured website metadata (dispensa-lsg) (004-recipe-url-import)
- [ ] Add CSV import for store staples and schedules (dispensa-wtl)
- [ ] Add pantry inventory and ingredient unit conversions (dispensa-0de)
- [ ] Suggest restocks from purchase history and trip cadence (dispensa-9su)
