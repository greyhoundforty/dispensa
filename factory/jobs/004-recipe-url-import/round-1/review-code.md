VERDICT: CHANGES

Reviewed `git diff main...factory/004-recipe-url-import` (commit `1d6c7ff`; 5 files, nothing under `factory/`, no `.env` or database, no schema change, no new dependency, no expense fields). I re-ran `mise run check` myself: 126 tests OK, `compileall`, `node --check` and `docker compose config` pass. I also probed the fetch code directly against local throwaway servers on 127.0.0.1 only (no internet, no household database, no Docker).

## Blockers

1. **The 5-second limit is not enforced while the response headers are being read** (`recipes.py:225`, `conn.getresponse()`; connection timeout set at `recipes.py:219`)
   - AC8 says a request that takes longer than 5 seconds must time out with 504/502. The spec's DoS risk asks reviewers to verify the 5-second limit.
   - `build.md` says "one 5 s deadline for the whole fetch ... so slow-drip responses are also cut off". That is only true for the body, which `read_page` re-arms against `deadline` on every read. `http.client` reads the status line and headers using the socket's fixed timeout, and that timeout restarts on each `recv`. A server that sends one header line per second never trips it.
   - I reproduced this. A local server sent `HTTP/1.1 200 OK` and then one `X-A<n>: b` header per second. `import_recipe` returned 504 after **30.1 s**, not about 5 s, and only because the server stopped sending headers. A hostile or broken site that keeps dripping header bytes (http.client allows up to 100 header lines of 64 KB each) holds the request thread for far longer. The tests only cover a server that sleeps with no bytes (`test_times_out_slow_sites`) and a body drip (`test_times_out_slow_dripping_sites`), so this gap isn't caught.
   - Fix: enforce the single deadline for the whole hop, including connect and headers. One simple way is a `threading.Timer(left, ...)` that closes or shuts down the connection socket at `deadline`. Start it before `conn.request`, cancel it in `finally`, and map the resulting `OSError` or `http.client` error to 504 when `time.monotonic() >= deadline`. A subclass that reads headers against the deadline also works.
   - Add a regression test next to `test_times_out_slow_dripping_sites` (`tests/test_recipe_import.py:247`). It should have the fixture write the status line and then one header per 0.5 s for about 14 iterations. Expect 504 in under 7 s.
   - Update the `build.md` claim once this is fixed.

## Notes (minor, `PASS`-level once the blocker is fixed)

- `recipes.py:132-141` (`dial`): each address gets the full remaining timeout, so a name with several unreachable addresses can use more than the 5 s deadline. The deadline fix above should cover this too. If you use a Timer, it does.
- `recipes.py:173`: `socket.getaddrinfo` has no timeout and is outside the deadline. This is a known limit of the standard library, so just mention it in `build.md` instead of building something for it.
- `recipes.py:234`: `Accept-Encoding: identity` is sent, but a server that ignores it and returns gzip gives binary text and ends up as "No schema.org Recipe metadata found". That is acceptable. I don't suggest adding decompression.
- Saving an imported draft can return 409 ("Use g for flour. Unit conversion is unavailable.") when the catalog already has that ingredient name in a different unit. This is existing editor behaviour, and the spec puts catalog matching out of scope. The error shows in the dialog's alert, so nothing to change.
- `README.md` and `static/recipes.js` changes are small and match the surrounding code. `editRecipe`'s optional `draft` argument and the `if (!editor.open)` guard are the minimum needed.

## Checked and fine

- AC1–AC7 and AC9 are covered by named tests that I read, and they pass. AC2 checks the database count, the catalog and the saved state. AC6 asserts zero fixture hits. The mixed public/private answer, IPv4-mapped IPv6, decimal-IP and redirect-to-private cases are covered (`recipes.py:162-181`, `is_public` and `resolve`).
- The connection goes to the validated IP, never to the hostname, which closes DNS rebinding. HTTPS: I started a local TLS server with a throwaway self-signed certificate. A fetch with the default context failed with 502, and a fetch with a context that trusted the certificate returned the recipe. So `SecurePageConnection` (pinned IP, `server_hostname` set) works and verifies certificates. `build.md` lists this as untested, and it now has a manual check.
- Chunked responses, hostile HTML (1 MB of `<`, unterminated comments, an unterminated script block, `<![CDATA[` and `<!`) and 200,000-deep JSON all return 422 in under 1 s with no 500.
- Edge cases: empty or missing `recipeIngredient`, a missing name, a servings value of 0 or text (clamped to 1–100000, default 2), ingredients with no amount (1 item), fractions, unicode fractions and ranges. The returned shape is a valid `POST /api/recipes` body, except an empty name or empty ingredient list that the user must fix in the editor (the editor adds a blank row).
- Style: new `recipes.py` code is PEP 8 as `factory/repo.md` asks. The JS is 2-space with `esc()` used on user text, and UI copy is sentence case. The endpoint is under `/api/`, so the session middleware protects it.
- `tests/support.py` change (`env` passthrough, `ENV = {}`) is minimal and backwards compatible. The `PANTRY_ALLOW_PRIVATE_URLS` toggle is not set in `compose.yaml` or the Dockerfile.
- AC10: I did not re-run the Chrome check. The evidence in `build.md` is specific (dialog states, error text, 0 recipes after Cancel) and the code matches it. It says plainly that it was scripted, not hand-clicked.
