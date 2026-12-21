VERDICT: PASS

Reviewed `git diff main...factory/004-recipe-url-import` at commit `83be010` (round 1 fix on top of `1d6c7ff`). The diff touches 5 files: `README.md`, `recipes.py`, `static/recipes.js`, `tests/support.py` and `tests/test_recipe_import.py`. Nothing under `factory/`, no `.env` or database, no schema change, no new dependency, no expense fields. I re-ran `mise run check` myself: 127 tests OK in 34 s, then `compileall`, `node --check static/recipes.js` and `docker compose config` pass.

## Round 1 blocker: fixed

The 5-second limit now covers connect, TLS handshake, status line, headers and body. I did not rely on the new regression test alone. I wrote my own probe (`/tmp/drip_probe.py`, outside the repo). It starts raw-socket servers on 127.0.0.1 only and calls `recipes.import_recipe` directly, with `PANTRY_ALLOW_PRIVATE_URLS=1` set in the probe process. It touched no internet, Docker, household database or `.env`.

| Case | Result | Time |
|---|---|---|
| Normal page | OK | 0.0 s |
| Status line, then one header per second for 40 s (the round 1 repro, was 30.1 s) | 504 | 5.01 s |
| Status line dripped one byte per 0.8 s | 504 | 5.0 s |
| Server accepts and reads the request, then sends nothing | 504 | 5.0 s |
| Server accepts and never reads | 504 | 5.0 s |
| One 60-byte header line dripped one byte per 0.5 s | 504 | 5.0 s |
| Good headers, then body drip (`Content-Length` absent) | 504 | 5.0 s |
| Chunked body drip | 504 | 5.0 s |
| Hop 1 waits 3 s then redirects, hop 2 drips headers (the deadline is shared across hops) | 504 | 5.0 s |
| HTTPS, TCP accepted but no TLS bytes sent | 504 | 5.0 s |
| HTTPS, trusted self-signed cert, header drip | 504 | 5.01 s |
| HTTPS, trusted self-signed cert, body drip | 504 | 5.0 s |
| HTTPS, trusted self-signed cert, normal page | OK | 0.01 s |

No Timer threads were left alive after the cases.

## Timer and `aborted` logic

I traced the races and also stress-tested them.

- **Abort before the socket exists** (`recipes.py:172-175`, `183-187`): `abort()` sets `aborted` before it reads `live`. `connect()` assigns `live` before it checks `aborted`. So one of two things happens: the timer sees the socket and shuts it down, or `connect()` sees `aborted` and raises `TimeoutError`. Either way the request ends. During `dial` itself, the connect timeout is the time left (`recipes.py:137-141`), so it stops at the same moment.
- **Cut connection read as end of headers** (`recipes.py:259`): a shut-down socket makes `http.client` see a clean EOF, so `getresponse()` can return normally. The `conn.aborted` checks after `getresponse()` (`recipes.py:259`) and after `read_page` (`recipes.py:270`) turn that into 504. The chunked drip case shows the body path.
- **Redirects** (`recipes.py:261-263`): `finally` cancels the timer and closes the connection before the next hop starts a new one. Each timer is set for the time left, so there is no stale timer from a previous hop. `abort()` on a closed socket raises `OSError`, which is swallowed (`recipes.py:162-165`).
- **Success racing the deadline**: if the timer fires after a complete body but before the check at line 270, the user gets 504 for a page that did arrive. That only happens at the exact 5 s boundary and is harmless.
- **Stress test**: I set `FETCH_TIMEOUT` to 0.15 s and ran 480 fetches through 8 threads against a server that answers within ±30 ms of the deadline. I did this for HTTP and for HTTPS (trusted self-signed cert). The results were 86 OK and 394 504 for HTTP, and 53 OK and 427 504 for HTTPS. No other status or exception type occurred, and no thread was left alive.

## Notes (minor, do not block)

1. **One narrow race still gives a 500 instead of a 504** (`recipes.py:162`, `recipes.py:186-189`). `SSLSocket.shutdown()` sets `_sslobj = None`. If the timer fires between the `if self.aborted` check at line 186 and `do_handshake()` at line 189, `do_handshake()` raises `AttributeError: 'NoneType' object has no attribute 'do_handshake'`. That is not an `OSError`, so it reaches the user as an unhandled 500. I reproduced it by forcing `abort()` into that window. The window is a few microseconds, only on HTTPS, and only for a request that is at the 5 s limit during connect, so I rate it as unlikely and not a security issue. The fix is one line. In `Abortable.abort`, use `socket.socket.shutdown(self.live, socket.SHUT_RDWR)`. That shuts down the file descriptor without touching `_sslobj`. I checked this: with that change the forced race gives 504 in 0.01 s. Do it if you are in the file again, no new round needed.
2. `socket.getaddrinfo` still has no timeout (`recipes.py:245`). It is documented in `build.md` as a known limit of the standard library, which is acceptable.
3. `build.md` Round 1 claims match what I saw: the deadline covers connect, headers and body, and the HTTPS pinned-IP and certificate check still works after the handshake change (I confirmed it with my own cert, as in round 1).
4. The new test `test_times_out_sites_that_drip_headers` (`tests/test_recipe_import.py:261`) checks the right thing (504, under 7 s). It adds about 5 s to the suite. That is fine and matches the other timeout tests.
5. Round 1 notes carried over: gzip answers from a server that ignores `Accept-Encoding: identity` end up as 422 "No schema.org Recipe metadata found". A 409 on save when the catalog already has the name with another unit is existing editor behaviour. Neither needs a change.

## Checked and fine

- AC1–AC9 are covered by named tests, and all pass. AC8 now covers header drips as well. AC11 passes.
- AC10: the round 1 JS changes are small and match `factory/repo.md` (2-space indent, sentence case, `esc()` on user text). The friendly "no recipe" message only replaces text for details containing `schema.org`, so the API response still matches AC4. `api()` throws `Error(detail)` and `run()` shows `e.message` in the open dialog's alert, which fits the new `.catch` and `finally` code. I did not re-run the browser check. `build.md` says it was not re-run after the wording change and relies on `node --check`.
- Hard rules: single-account auth unchanged, no schema change, so no migration needed (rollback is a revert), no expense tracking, the test-only toggle is not set in `compose.yaml` or the Dockerfile.
- My probes left no files in the repo (`git status` shows only the orchestrator's `factory/` changes), and no server or process is still running.
