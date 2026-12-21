# 004-recipe-url-import: Import recipes from structured website metadata

## Goal
Users can paste a web URL into Dispensa to import a recipe's title, servings, ingredients, instructions, and source URL from schema.org JSON-LD metadata. The imported data prefills the existing recipe editor for manual review and editing before saving; nothing is saved automatically.

## Scope
**In**
- An authenticated API endpoint `POST /api/recipes/import` taking `{"url": "..."}` that fetches the webpage and extracts schema.org `Recipe` JSON-LD metadata.
- Extraction of recipe `name`, `servings` (from `recipeYield`/`yield`, default 2), `source_url`, `instructions` (from text string or `HowToStep`/`HowToSection` list), and `ingredients` (parsed from `recipeIngredient` strings into name, quantity, unit).
- SSRF and network guardrails: allowed schemes (`http`, `https` only), DNS resolution with private/loopback/link-local/multicast IP address blocking, per-hop redirect IP re-validation (maximum 3 redirects), 5-second fetch timeout, 1 MB maximum response size, and HTML/JSON Content-Type check.
- Standard library implementation only (`urllib.request`, `urllib.parse`, `html.parser`, `ipaddress`, `socket`, `json`, `re`); no new dependencies in `requirements.txt`.
- A test-only toggle (`PANTRY_ALLOW_PRIVATE_URLS=1` environment variable, disabled by default) allowing the test suite to fetch test fixtures from local test servers without reaching external networks.
- A UI action in `static/recipes.js` ("Import from URL") that prompts for a URL, calls the import endpoint, and opens the standard recipe editor with the parsed fields prefilled for user review.
- API regression tests in `tests/test_recipes.py` using local fixture HTTP servers.

**Out**
- Automatic saving without user confirmation.
- Ingredient-to-catalog matching beyond standard catalog name/unit reuse in the existing editor.
- Recipe images, author, prep/cook times, ratings, or nutrition data.
- Any expense, price, or cost fields.
- Background jobs, asynchronous worker queues, or bulk/batch URL imports.
- Microdata or RDFa parsers (schema.org JSON-LD covers modern recipe sites).

## Acceptance criteria
Disposable database with `ServerCase`. Tests use local fixture servers; no outbound internet traffic is permitted.

- **AC1** `POST /api/recipes/import` with `{"url": "http://127.0.0.1:<port>/pancakes.html"}` (under `PANTRY_ALLOW_PRIVATE_URLS=1`) returns 200 with JSON: `name` ("Fluffy Pancakes"), `servings` (4), `source_url` ("http://127.0.0.1:<port>/pancakes.html"), `instructions` containing the parsed steps, and `ingredients` as a list of `{name, quantity, unit, item_id: null}`.
- **AC2** Calling `POST /api/recipes/import` does not modify the database. Subsequent `GET /api/recipes` and `SELECT count(*) FROM recipes` return 0 recipes until the user explicitly saves via `POST /api/recipes`.
- **AC3** Handles various schema.org JSON-LD formats: top-level `{"@type": "Recipe"}`, `{"@type": ["Recipe", "NewsArticle"]}`, and graph structures `{"@graph": [...]}`. Multi-step instructions formatted as strings, string arrays, or `{"@type": "HowToStep", "text": "..."}` objects are joined with newlines.
- **AC4** If no schema.org `Recipe` metadata is found, the endpoint returns 422 with a descriptive error message (`{"detail": "No schema.org Recipe metadata found"}`).
- **AC5** SSRF guard rejects non-HTTP schemes: `{"url": "file:///etc/passwd"}`, `{"url": "ftp://example.com"}`, `{"url": "javascript:alert(1)"}` return 422.
- **AC6** SSRF guard blocks private/loopback IPs by default (`PANTRY_ALLOW_PRIVATE_URLS` unset): `http://127.0.0.1`, `http://localhost`, `http://10.0.0.1`, `http://192.168.1.1`, `http://172.16.0.1`, and link-local `http://169.254.169.254` return 422 without making a network connection.
- **AC7** Redirects are limited to at most 3 hops. If any redirect hop targets a private or loopback IP address, the request is immediately aborted and returns 422.
- **AC8** Network safety limits enforced: response bodies larger than 1 MB are truncated or aborted with 422, requests taking longer than 5 seconds time out with 504/502, and non-HTML/non-JSON content types return 422.
- **AC9** Unauthenticated `POST /api/recipes/import` returns 401 without a valid `pantry_session` cookie.
- **AC10** UI flow: Clicking "Import from URL" in the Recipes tab opens a URL prompt. Submitting a valid URL calls the import API, displays loading state, and opens the recipe editor dialog with all fields (`title`, `servings`, `source`, `ingredients`, `steps`) populated. Clicking "Cancel" discards the draft; clicking "Save" calls `POST /api/recipes` and persists the recipe.
- **AC11** `mise run test` (`python -m unittest discover -s tests -v`) passes and `mise run check` passes with no errors.

## Data and migration
No schema change. The imported recipe uses the existing `recipes` table columns (`name`, `servings`, `instructions`, `source_url`, `ingredients`). Rollback is a code revert.

## Risks
- **SSRF / Internal network scanning**: Household deployments sit on LANs with smart devices, routers, and internal services. Reviewers must verify that DNS resolution is performed before connecting, every IP returned by `socket.getaddrinfo` is checked with `ipaddress.ip_address(ip).is_global`, and redirects repeat the full IP check for every hop.
- **Resource exhaustion (DoS)**: Slow or infinite streaming from remote hosts could tie up the single-worker server. Reviewers must verify the strict 5-second socket timeout and 1 MB read cap.
- **Malformed or hostile HTML/JSON**: Websites may serve invalid JSON or deeply nested structures. Parsing must safely catch `json.JSONDecodeError` and HTML parse errors, returning 422 instead of unhandled 500 exceptions.
- **Auth**: `POST /api/recipes/import` must reside under `/api/` so the session middleware in `app.py` blocks unauthenticated calls.

## Tests to add
In `tests/test_recipes.py` (or `tests/test_recipe_import.py`):
- `RecipeImportTests` (subclass of `ServerCase`):
  - Uses a lightweight local `http.server.HTTPServer` background thread to serve mock recipe HTML fixtures.
  - Tests successful recipe import with prefilled fields (AC1).
  - Verifies zero database side effects (AC2).
  - Tests variations of JSON-LD: `@graph`, multi-type, nested `HowToStep` instructions, string ingredient lists (AC3).
  - Tests missing recipe metadata returns 422 (AC4).
  - Tests non-HTTP schemes return 422 (AC5).
  - Tests SSRF blocking against loopback and private IPs with default settings (AC6).
  - Tests redirect limits and redirect to private IP blocking (AC7).
  - Tests response size truncation and timeout handling (AC8).
  - Tests 401 on unauthenticated import (AC9).
