# Build notes: 004-recipe-url-import

## Round 0

Branch `factory/004-recipe-url-import`, commit `1d6c7ff`.

### What changed
- `recipes.py`: `POST /api/recipes/import` (`{"url": ...}`) plus the fetch, guard, JSON-LD extraction and ingredient parsing code. It is standard library only and has no new dependencies. I kept it in `recipes.py` so the Dockerfile `COPY` line and `mise` compile list stay unchanged.
  - Fetching uses `http.client`, not `urllib.request`, so the connection goes to the validated IP and not to the hostname again. That closes the DNS-rebinding gap. HTTPS still verifies the certificate against the hostname.
  - For every hop, the scheme is checked (http/https only) and the host is resolved with `getaddrinfo`. Every returned address must pass `is_global` and not be multicast, with IPv4-mapped IPv6 unwrapped. The check is skipped only when `PANTRY_ALLOW_PRIVATE_URLS=1`.
  - Limits: at most 3 redirects, and every hop is re-validated. There is one 5 s deadline for the whole fetch (corrected in round 1: in round 0 it only covered body reads, not connect or headers). The body is capped at 1 MiB. `Accept-Encoding: identity` is sent, so there is no decompression bomb. Only HTML, XHTML, JSON and ld+json content types are accepted.
  - Status codes: 422 for a blocked address, bad scheme, too many redirects, oversize page, wrong content type or no Recipe. 504 for a timeout. 502 for DNS failure, connection errors and non-200 answers from the site.
  - Extraction reads `<script type="application/ld+json">` blocks with `html.parser`, or the whole body for JSON content types. It searches lists, `@graph` and nested values for `@type` Recipe (also inside a type array). Invalid JSON blocks and RecursionError from deeply nested JSON are skipped, and the response is 422 "No schema.org Recipe metadata found".
  - Fields: name, servings (first integer of `recipeYield`/`yield`, default 2), `source_url` (the submitted URL), and instructions (string, string list, HowToStep or HowToSection, joined with newlines, HTML stripped and unescaped). Each ingredient string is parsed into quantity, unit and name. Fractions, unicode fractions and ranges are handled, and common units are normalised to cup, tbsp, tsp, g and so on. If there is no quantity, the result is 1 item.
  - The endpoint writes nothing to the database.
- `static/recipes.js`: an "Import from URL" button in the Recipes tab opens a URL form in the existing dialog. The Import button shows "Importing…" and is disabled while the request runs. On success `editRecipe(undefined, draft)` opens the standard editor prefilled. Errors show in the dialog's alert. `editRecipe` now takes an optional draft, adds a blank ingredient row when the draft has none, and only calls `showModal()` if the dialog is not already open.
- `tests/support.py`: `AppServer` and `ServerCase` accept extra server environment variables (`ENV`). The harness strips `PANTRY_*` from the environment, so the toggle has to be passed this way.
- `tests/test_recipe_import.py` (new): 29 tests. Fixture servers listen on 127.0.0.1 only. The address-guard tests use a patched `socket.getaddrinfo` and `recipes.dial`, so no outbound traffic is possible.
- `README.md`: the feature table row and the recipe behavior paragraph are updated.
- No schema change. Migration: none. Rollback: revert the commit.

### Acceptance criteria
Command: `mise run check` (runs `python -m unittest discover -s tests`, then compileall, `node --check static/recipes.js` and `docker compose config --quiet`). Result: 126 tests OK, check passes. Tests use disposable databases only (the harness refuses any other path).

- AC1: `test_imports_recipe_fields` passes. It checks name, servings 4, `source_url` equal to the submitted URL, joined steps, and ingredients as `{name, quantity, unit, item_id: null}`.
- AC2: `test_import_saves_nothing_until_the_user_saves` passes. After import, `SELECT count(*) FROM recipes` is 0, `GET /api/recipes` is `[]`, catalog is empty and state is unchanged. Saving the draft with `POST /api/recipes` then works.
- AC3: `test_top_level_recipe_and_default_servings`, `test_multiple_types`, `test_graph`, `test_json_array_of_documents`, `test_instruction_formats` (string, list, HowToStep, HowToSection, HTML) and `test_json_content_type` pass.
- AC4: `test_missing_metadata` passes. It covers no JSON-LD, a non-Recipe type, invalid JSON and 200,000 nested brackets. All return 422 `{"detail": "No schema.org Recipe metadata found"}`.
- AC5: `test_rejects_other_schemes` passes. It covers file, ftp, javascript, a schemeless host, `http://` and a missing url field, all 422.
- AC6: `RecipeImportGuardTests.test_blocks_private_addresses_without_connecting` passes, with the toggle unset. It covers the fixture on 127.0.0.1, localhost, 10.0.0.1, 192.168.1.1, 172.16.0.1, 169.254.169.254, 0.0.0.0, `[::1]`, `[::ffff:127.0.0.1]`, 224.0.0.1 and decimal-IP 2130706433. All return 422 and the fixture server records zero hits. `AddressGuardTests` also covers a name resolving to a private address and a mixed public and private answer.
- AC7: `test_follows_up_to_three_redirects`, `test_rejects_a_fourth_redirect`, `test_rejects_redirect_loops`, and `AddressGuardTests.test_redirect_to_a_private_address_is_aborted` pass. The last one starts at a "public" name, redirects to private, loopback, link-local and loopback-name targets, gets 422 each time, and dials only once, to the validated public IP.
- AC8: `test_rejects_large_pages` (declared length and streamed, 2 MiB), `test_accepts_page_just_under_the_limit`, `test_times_out_slow_sites` (server sleeps 7 s, response 502/504 in under 7 s), `test_times_out_slow_dripping_sites` (504) and `test_rejects_other_content_types` (png, text/plain, pdf, 422) pass.
- AC9: `test_requires_login` passes. No cookie or a bad cookie returns 401 and the fixture server sees no request.
- AC10: I ran the UI in Chrome via DevTools against a disposable server (`/tmp` database, `PANTRY_ALLOW_PRIVATE_URLS=1`, a local `http.server` fixture), scripted through `evaluate_script`.
  - Clicking "Import from URL" opened the URL dialog.
  - Submitting showed "Importing…" with the button disabled.
  - The editor then opened as "New recipe" with title "Fluffy Pancakes", servings 4, the source URL, steps "Mix.\nFry." and ingredients flour 2 cup and sugar 1.5 tbsp.
  - Cancel closed the dialog, and the server still had 0 recipes.
  - Re-importing and clicking Save created one recipe through `POST /api/recipes`.
  - A 404 page showed "The website answered with status 404" in the dialog, and the Import button was re-enabled.
  - I checked this with DOM script calls and one screenshot, not by hand-clicking in a full manual session. `test_imported_draft_saves_after_edit` covers the save step on the server side.
- AC11: `mise run check` passes (see above).

### Notes for reviewers
- `test_times_out_slow_sites` and `test_times_out_slow_dripping_sites` take about 5 s each. The whole suite takes about 30 s.
- The test-only toggle `PANTRY_ALLOW_PRIVATE_URLS` is read on each request and is not set in `compose.yaml` or the Dockerfile.
- Not done: no real HTTPS fetch was exercised, since tests may not reach the internet. The `SecurePageConnection` path (pinned IP with `server_hostname` set to the host) is untested at runtime.
- The household database, the Docker app and its volume were not touched.

## Round 1

Commit `83be010` on `factory/004-recipe-url-import`. Review input: `review-code.md` (CHANGES), `review-security.md`, `review-ux.md` and `review-ui.md` (PASS).

### What changed
- `recipes.py`: one 5 s deadline now covers the whole hop (connect, TLS handshake, status line, headers and body).
  - `fetch_page` starts a daemon `threading.Timer` before `conn.request`. At the deadline it calls `conn.abort()`, which shuts the socket down so any blocked read returns at once. The timer is cancelled in `finally`.
  - `http.client` reads an aborted connection as the end of the headers, or as a short body. So `fetch_page` checks `conn.aborted` after `getresponse()` and after `read_page` and raises a timeout. Any `OSError` or `http.client` error is also mapped to 504 when `conn.aborted` or `time.monotonic() >= deadline`. Other errors stay 502.
  - `dial(ips, port, deadline)` gives each address only the time left, and raises a timeout when none remains. This also fixes the "several unreachable addresses" note.
  - `SecurePageConnection` wraps the socket with `do_handshake_on_connect=False` and then runs the handshake itself, so the timer can interrupt a drip-fed TLS handshake. The connection classes keep a `live` reference to the socket, because `http.client` drops `conn.sock` once a response ends the connection.
  - Known limit: `socket.getaddrinfo` has no timeout and runs before the timer starts, so a slow DNS resolver is not cut off. The standard library offers no way to bound it, and I did not build one. The deadline is checked after resolving, so a slow lookup still gives 504 when the time is gone.
- `tests/test_recipe_import.py`: new `test_times_out_sites_that_drip_headers`. The fixture sends the status line and then one header every 0.5 s for 14 iterations. It expects 504 in under 7 s. The `AddressGuardTests.dial` stub now takes `deadline`.
- `static/recipes.js` (UX notes 3, 4 and 6, all tiny):
  - The "No schema.org Recipe metadata found" detail is shown as "That page doesn't have a recipe we can read. Add the recipe by hand with New recipe." The API response stays as AC4 requires.
  - A successful import shows "Imported from the web. Check the amounts and units, then save." in the editor's alert line.
  - The dialog's alert is cleared when the form is submitted again.
  - Skipped: notes 1, 2 and 5 (bigger or optional).

### Review items
- review-code blocker (timeout not enforced during connect and headers): fixed. The regression test passes (504 in about 5 s). I did not re-run the old 30 s reproduction against the old code.
- review-code note on `dial`: fixed (above).
- review-code note on `getaddrinfo`: documented as a known limit (above).
- review-code notes on gzip and the 409 on save: no change, as the reviewer said.
- review-ux notes 3, 4, 6: done. Notes 1, 2, 5: skipped as optional.

### Checks
- `mise run check`: 127 tests OK (126 before, plus the header-drip test), `compileall`, `node --check static/recipes.js` and `docker compose config --quiet` pass.
- HTTPS: I ran a local TLS server on 127.0.0.1 with a throwaway self-signed certificate (in `/tmp`). A fetch with the default context failed with 502 and a fetch with a context that trusts the certificate returned the recipe, so the pinned-IP, certificate-verifying path still works after the handshake change.
- The JS wording changes were checked with `node --check` only. I did not re-run the browser check.
- Nothing touched Docker, the household database or `.env`, and no test reached the internet.
