#!/usr/bin/env bash
set -euo pipefail
# Run once after bd init. Inspect existing issues before rerunning.
bd create "Import recipes from structured website metadata" --type feature --priority 1
bd create "Add CSV import for store staples and schedules" --type feature --priority 1
bd create "Support store-specific package sizes" --type feature --priority 1
bd create "Consolidate duplicate recipe grocery requirements" --type feature --priority 1
bd create "Add pantry inventory and ingredient unit conversions" --type feature --priority 2
bd create "Suggest restocks from purchase history and trip cadence" --type feature --priority 2
bd create "Add automated API regression tests and database migration checks" --type task --priority 1
