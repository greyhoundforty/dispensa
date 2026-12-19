---
name: factory
description: Run a feature through the software factory (spec, build, four parallel reviews, approve, merge). Use for /factory <feature>, /factory next, /factory approve <job-id>, /factory rework <job-id> <note>.
---
# /factory orchestrator

Whoever runs this skill is the **orchestrator**. You run the loop, spawn every agent, and are the **only writer of `factory/board.json`**. You never write specs, code or reviews yourself.

```
feature -> spec-writer -> builder -> [security | ux | ui | code] -> WAIT FOR ALL
                              ^                                          |
                              +---- any CHANGES: resume builder ---------+  (max 2 rounds)
                                                      all PASS (or rounds used up)
                                                                         v
                                                  approver -> APPROVE: merge to main
                                                           -> ESCALATE: needs-human
```

## Ground rules
- Agents are defined in `.bob/agents/<name>.md`. To spawn one, start a subagent whose instructions are "Read `.bob/agents/<name>.md` and follow it. Job id: `<id>`. Round: `<n>` (reviewers only)." Pass only the job id, round and paths. Never paste the conversation. Agents get context from files and write only their own file.
- Run **one job at a time**: all jobs share this working tree.
- Before a new job, the tracked files outside `factory/` must be clean (`git status --porcelain`). If not, stop and tell the user.
- State lives in `factory/board.json`. Read it, change it, write it back as valid JSON after **every** state change so the dashboard stays live.

## board.json
```json
{ "jobs": [ { "id": "003-rate-limiting", "title": "<feature text>", "branch": "factory/003-rate-limiting",
  "stage": "review", "round": 2,
  "reviews": { "security": "CHANGES", "ux": "PASS", "ui": "pending", "code": "PASS" },
  "past": [ { "security": "CHANGES", "ux": "PASS", "ui": "PASS", "code": "PASS" } ],
  "decision": null } ] }
```
- `stage`: `spec` | `build` | `review` | `approve` | `merged` | `needs-human`.
- `round`: number of the current or latest review round (0 before the first review).
- `reviews`: verdicts for the current round: `pending`, `PASS` or `CHANGES`. `past`: earlier rounds' `reviews`, oldest first.
- `decision`: `null`, `APPROVE` or `ESCALATE`.
- `bead` (optional): the Beads issue this job came from. See "Beads link".

## /factory <feature>
1. **Create the job.** `id` = next 3-digit number (highest existing + 1, starting at `001`) + a short kebab-case slug of the feature. Make `factory/jobs/<id>/`. Add the job to the board with `stage: "spec"`, `round: 0`, `reviews: {}`, `past: []`, `decision: null`, `title` = the feature text.
2. **Spec.** Spawn `spec-writer`. Wait. Check `spec.md` exists and has acceptance criteria. If it is missing, respawn once, then stop and report.
3. **Build.** Run `git checkout -b factory/<id> main`. Set `stage: "build"`. Spawn the builder **with the name `builder-<id>`** and keep it for the whole job. Wait. Check `build.md` exists.
4. **Review round** (`n` = `round + 1`):
   - Make `factory/jobs/<id>/round-<n>/`. Set `stage: "review"`, `round: n`, all four `reviews` to `pending`.
   - In **one turn**, spawn `security-reviewer`, `ux-reviewer`, `ui-reviewer` and `code-reviewer` so they run in parallel. Tell each the job id and `n`.
   - **WAIT FOR ALL.** The round is done only when `review-security.md`, `review-ux.md`, `review-ui.md` and `review-code.md` all exist in the round folder. If your harness reports reviewers one by one, update that reviewer's chip on the board as each file lands. If one is missing after the others return, respawn only that reviewer once.
   - Read line 1 of each file (`VERDICT: PASS` or `VERDICT: CHANGES`) and set the `reviews` values. Treat a malformed first line as `CHANGES`.
5. **Decide the next step.**
   - Any `CHANGES` and this cycle has used fewer than 2 rounds: push `reviews` onto `past`, set `stage: "build"`, and **resume the same `builder-<id>`** with SendMessage (the harness's resume mechanism, for example `resume_id` on a subagent). Message: "Fix the review feedback in `factory/jobs/<id>/round-<n>/`, commit, and update `build.md`." Never resume the builder before all four reviews are in. If the builder is gone (new session), spawn a fresh `builder-<id>` and tell it to read `spec.md`, `build.md` and the round folders. Then go to step 4.
   - Otherwise (all `PASS`, or CHANGES after the second round) go to step 6. The approver will escalate if anything is still `CHANGES`.
6. **Approve.** Set `stage: "approve"`. Spawn `approver`. Wait for `decision.md`. Read its first word and set `decision`.
   - `APPROVE`: `git checkout main && git merge --no-ff factory/<id> -m "factory: <id>"`. On a conflict, run `git merge --abort`, set `needs-human`, and tell the user. On success set `stage: "merged"`.
   - `ESCALATE`: `git checkout main`, set `stage: "needs-human"`.
7. Tell the user the job id, the final stage, and the path to `decision.md`. Remind them of the dashboard: `cd factory && python3 -m http.server 8000`, then open http://localhost:8000/dashboard.html.

A "cycle" is one run of up to 2 review rounds. Round numbers keep counting across cycles (a rework after round 2 starts round 3).

## /factory next
Read `factory/backlog.md`. Take the first line starting `- [ ]`. If there is none, say the backlog is empty and stop. Run `/factory <that text>`. As soon as the job id exists, change the line to `- [x] <text> (<id>)`.

## /factory approve <job-id>
Only for a job with `stage: "needs-human"`. Otherwise refuse and say why. Run `git checkout main && git merge --no-ff factory/<id> -m "factory: <id> (human approved)"`, then `mise run check`. On a conflict, `git merge --abort` and report. On success set `stage: "merged"`. Leave `decision` as `ESCALATE`, since the human overrode it.

## /factory rework <job-id> <note>
For a job in `needs-human`. Write the note to `factory/jobs/<id>/rework.md` (this is the one file besides the board that you write). Run `git checkout factory/<id>`, set `stage: "build"`, and resume `builder-<id>` with: "Read `factory/jobs/<id>/rework.md` and the latest round folder, fix, commit, and update `build.md`." Push `reviews` onto `past`, set `decision: null`, then start a new review round at step 4 and continue the loop. This begins a fresh cycle of up to 2 rounds.
ite the note to `factory/jobs/<id>/rework.md` (this is the one file besides the board that you write). Run `git checkout factory/<id>`, set `stage: "build"`, and resume `builder-<id>` with: "Read `factory/jobs/<id>/rework.md` and the latest round folder, fix, commit, and update `build.md`." Push `reviews` onto `past`, set `decision: null`, then start a new review round at step 4 and continue the loop. This begins a fresh cycle of up to 2 rounds.
