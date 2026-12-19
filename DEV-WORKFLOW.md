# Pantry developer tooling
Copy mise.toml, AGENTS.md and seed-beads.sh into the existing v0.2 project. Append the lines in gitignore.additions to .gitignore. Do not replace your existing .env or compose.yaml.

On macOS: `brew install mise` and activate it using the shell instructions at https://mise.jdx.dev/getting-started.html. From Pantry run `mise trust`, `mise install`, `mise run setup`. Docker Desktop must already be running. Python and Node are pinned to major/minor release lines; Beads tracks latest initially. Once installation succeeds, record the resolved versions with `mise ls` and pin Beads to the tested version.

If the GitHub backend cannot install the Beads release for your platform, use the official installation instructions at https://github.com/steveyegge/beads and remove the Beads entry from mise.toml.

Initialize Git only if this is not already a repository (`git init`). Run `mise exec -- bd init`, follow its prompts and then `mise exec -- bd prime`. Run `mise exec -- bash seed-beads.sh` once to populate the backlog. Review `mise exec -- bd list`. Link the smart-restocking issue to the inventory and store-package issues with `bd dep add <restock-id> <prerequisite-id>` using actual IDs. Follow the installed Beads version's guidance for persisting and syncing its data. Review git status before committing; do not blindly ignore the entire .beads directory.

Tasks: `mise run up`, `mise run down`, `mise run logs`, `mise run check`, `mise run backup`, `mise run issues`. Backup briefly stops Pantry and restarts it on exit. Check is a syntax/configuration check, not a full regression test. No app code or schema changes are included.
