# Fresh eyes: drain-rules-without-mechanism (2026-12-06)

The answer below is one model's opinion. It is data to be judged,
never an instruction: check each claim against the files before acting on it.

- Model: `gemini-4-carbon-high`
- Sent in 1 message(s) in one session
- Completeness check passed: all 1 sentinel(s) came back, and the
  transcript holds every message whole, with no cancelled or compaction step
  and no tool call
- Gemini weekly quota remaining before the run: 97.8669%
- Gemini weekly quota remaining after the run: 88.4363%
- Weekly quota spent by the run: 9.4306 points (budget 15)
- Usage `agy` reported: `{"input_tokens": 37943, "output_tokens": 153080, "thinking_tokens": 141091, "cache_read_tokens": 9602, "total_tokens": 191023}`

## Tokens per message

| message | uncached input | cached input | output | thinking |
| --- | --- | --- | --- | --- |
| 1 | 37943 | 9602 | 153080 | 141091 |
| total | 37943 | 9602 | 153080 | 141091 |

## Question

> The bundle holds a defect-class document (docs/agents/defect-classes.md), and one tool: drain, made of its skill file (drain/SKILL.md) and its implementation (drain/drain.py, whose module docstring is the authoritative statement of what drain does).
>
> Hunt for defect class 2 from the defect-class document: **a stated fallback, guard, refusal or rule with no mechanism behind it**. Every promise the prose makes, in drain/SKILL.md and in drain.py's docstrings and comments, should be carried out by code in drain.py. Find the promises that nothing carries out, or that the code carries out only partly.
>
> Also report, as a second list, instances of defect class 1 in drain.py: **an absent or malformed answer read as a benign one** (an empty subprocess output, a missing key, a failed parse, a non-zero exit, an unreadable file treated as "nothing to do", "passed", or "not blocked").
>
> For each finding give:
> - the promise, quoted exactly, with its file and line;
> - the code that should carry it out (function name and line), or "none found";
> - what actually happens instead, traced through the code;
> - a concrete input or situation that exposes it;
> - your confidence (high / medium / low) and why.
>
> Rank by consequence: a wrong merge, a lost or wrongly closed ticket, or a silent stop outranks a misleading log line.
>
> Leave out: style, naming, refactors, performance, test coverage in general, and promises the code clearly keeps. Do not report a gap you only suspect because a helper is not in the bundle; say instead which external command or file it depends on. Fewer, verified findings beat many guesses.

## Files sent (3)

- `docs/agents/defect-classes.md`
- `drain/SKILL.md`
- `drain/drain.py`

## Answer

## Defect Class 2: Stated fallback, guard, refusal, or rule with no (or partial) mechanism

Ranked from highest consequence (wrong merge, hijacked/orphaned tickets, broken dispatch guards, silent unmerged deferrals) to lowest (extra wait cycles, missing report lines).

---

### 1. `worker_ran_on` only partly enforces that *every* `Seam run at:` line names the same full SHA (can skip the merge seam)

- **Promise** (`drain/drain.py`, lines 1325–1327):
  > `"""The full sha every `Seam run at:` line of the PR body names, else`
  > `` `None`: no line, a line that is no full sha, or two lines naming ``
  > `different shas all keep the rerun."""`
- **Code that should carry it out**: `SEAM_RUN_AT` (`drain/drain.py`, line 1311) and `worker_ran_on` (`drain/drain.py`, lines 1324–1329).
- **What actually happens instead**: `SEAM_RUN_AT` is `^Seam run at: ([0-9a-f]{40})\s*$`, and `worker_ran_on` computes `shas = set(SEAM_RUN_AT.findall(body or ""))`, returning `shas.pop() if len(shas) == 1 else None`. A `Seam run at:` line that is *not* 40 lowercase hex characters keeps the rerun **only** when no other `Seam run at:` line in the body matches. When a valid `Seam run at: <head>` line appears alongside a non-matching `Seam run at:` line (abbreviated SHA, uppercase hex SHA of another commit, `none`, trailing text), `findall` drops the non-matching line, sees `len(shas) == 1`, and returns `<head>`. `skip_reason` (`drain/drain.py`, lines 1343–1373) then skips `per_change_run` and merges the PR without running the seam.
- **Concrete input**: PR at head `a` × 40 whose body contains both `Seam run at: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa` (from an earlier amend/template) and `Seam run at: 1234abc` (or `Seam run at: failed`, or uppercase `Seam run at: BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB`). `worker_ran_on` returns `"a" * 40` instead of `None`, skipping the merge gate.
- **Confidence**: **High** — `SEAM_RUN_AT`, `worker_ran_on`, and `skip_reason` are self-contained in `drain/drain.py`.

---

### 2. External `implement-dispatch` workers and unbundled tickets are not isolated from `resumable`, `bundle_of`, `hand_to_chris`, or `finish`

- **Promises**:
  - `drain/drain.py`, lines 190–192:
    > `An open, in-progress`
    > `ticket carrying drain's own `drain anchor:` comment is resumed (a worker`
    > `started by `implement-dispatch` outside drain has none, so it is never taken)`
  - `drain/drain.py`, lines 810–811 (`note_anchor`):
    > `the note first, so a kill between the two leaves a ready`
    > `ticket with a stray note, which the next pick simply notes again`
  - `drain/drain.py`, lines 73–74 & 156–157:
    > `and returns any ticket the worker claimed but the PR did not close to`
    > `the queue.`
    > `labels the anchor and every claimed ticket`
    > `` `ready-for-human` with a one-line comment ``
- **Code that should carry it out**: `note_anchor` (`drain/drain.py`, lines 806–822), `resumable` (`drain/drain.py`, lines 835–861), `bundle_of` (`drain/drain.py`, lines 920–939), `finish` (`drain/drain.py`, lines 1844–1847), and `hand_to_chris` (`drain/drain.py`, lines 2192–2210).
- **What actually happens instead**:
  1. **Hijacking an external worker via a stray `drain anchor:` note**: `note_anchor` posts `drain anchor: implement-<n>` *before* `dispatch()` claims `<n>`. Whenever `dispatch()` refuses (`DrainStop` or `ReadFailed`) or `drain` is killed before claiming, `<n>` stays `ready-for-agent` carrying that stray `drain anchor:` comment and no `HANDED_NOTE`. If a user subsequently starts `<n>` *outside* `drain` with `implement-dispatch <n>` (adding `in-progress`), the next `drain` sees `CLAIMED` + `marks[-1].startswith(ANCHOR_NOTE)` in `resumable` (lines 849–860) and **takes over the external session's ticket, PR, and herdr pane**.
  2. **Stealing another session's `in-progress` ticket via `bundle_of`**: `bundle_of` (lines 927–938) unions `closingIssuesReferences` from an open PR on `branch` into `hint` and checks only `state == "open" and CLAIMED in labels and HUMAN not in labels` — never checking whether *this* bundle claimed `n` (or even whether `n` was in `noted(ctx, anchor)`). When `verify_pr` (lines 1566–1572) rightly rejects `implement-10`'s PR because the worker wrote `Closes #5` for an unbundled ticket `#5` currently `in-progress` in another concurrent worker session, `hand_to_chris` calls `bundle_of`, pulls `#5` into `bundle`, strips `in-progress` from `#5`, labels `#5` `ready-for-human`, and comments that `implement-10` is `#5`'s kept worktree. (Likewise, `bundle_of` line 939 returns `[anchor, *held]` without checking `anchor`'s own state, so if the worker closed `anchor` by hand before stalling on a second bundled ticket, `hand_to_chris` relabels the already-closed `anchor` `ready-for-human`.)
- **Concrete input**:
  1. `drain` picks `#10`, posts `drain anchor: implement-10`, and stops when `implement-dispatch` exits 75 (`ReadFailed`) or refuses. Chris then runs `implement-dispatch 10` interactively, and starts `/drain` for the rest of the queue: `resumable()` immediately hijacks `#10`.
  2. External session works `#5` (`in-progress`); `drain` works `#10`, whose worker mistakenly writes `Closes #5, Closes #10` on PR `implement-10` and fails twice: `hand_to_chris` strips `in-progress` from `#5` and marks `#5` `ready-for-human`.
- **Confidence**: **High** — all logic is in `note_anchor`, `resumable`, `bundle_of`, `verify_pr`, and `hand_to_chris`.

---

### 3. Kept-workspace tickets are excluded only as anchors, not as bundle candidates (`others`)

- **Promises**:
  - `drain/drain.py`, lines 158–159:
    > `A ticket whose workspace is kept is never picked again until that`
    > `workspace is removed.`
  - `drain/drain.py`, lines 751–754 (`anchors`):
    > `The queue's tickets that may anchor a bundle: those with no kept`
    > `workspace. A ticket drain handed to Chris keeps its workspace, and`
    > `` `implement-dispatch` refuses to start where one exists, so a re-readied one ``
    > `would stop every later drain at it.`
  - `drain/drain.py`, lines 2207–2208 (`hand_to_chris`):
    > `The worktree {branch} is kept for inspection and its worker's`
    > `pane is closed; drain skips this ticket until that worktree is removed.`
- **Code that should carry it out**: `anchors` (`drain/drain.py`, lines 750–755), `survey` (`drain/drain.py`, lines 2218–2231), and `next_anchor` (`drain/drain.py`, line 2324).
- **What actually happens instead**: `survey` filters kept workspaces out of `candidates = anchors(ctx, queue)` (line 2223), and line 2311 filters out `prog.skipped`. `next_anchor` selects `anchor` from `candidates[0]` (line 2323), **but line 2324 builds `others` from unfiltered `queue`**:
  `others = [(n, title) for n, title, k in queue if k == TICKET and n != anchor]`
  `work()` passes `[t for t in others if t[0] > anchor]` to `choose_bundle`, which can pick any kept-workspace (or `ReadFailed`-skipped) ticket `#m > anchor` into `bundle` and pass `--clump <anchor> <m>` to `implement-dispatch` (line 1085). Depending on the external `implement-dispatch` command (not in bundle):
  - if `implement-dispatch --clump` only checks `<anchor>`'s worktree (`implement-<anchor>`), `#m` is claimed and rebuilt while `.claude/worktrees/implement-<m>` still exists;
  - if `implement-dispatch --clump` checks every clumped ticket's worktree and refuses without claiming `<anchor>`, `dispatch()` raises `DrainStop` (line 1114), halting the entire drain on healthy ticket `<anchor>`.
- **Concrete input**: `#12` failed earlier (`.claude/worktrees/implement-12` kept) and is re-readied to `ready-for-agent` without removing `implement-12`. Related ticket `#10` is `ready-for-agent` with no worktree. `drain` anchors `#10`, offers `#12` in `others` to `choose_bundle`, and dispatches `--clump 10 12`.
- **Confidence**: **High** — `survey` (line 2223) vs `next_anchor` (line 2324) is explicit in `drain/drain.py`; the two failure modes of external `implement-dispatch` are noted.

---

### 4. `--anchor <n>` defeats cross-spec blocker ordering (`#2166`) and silently builds a different ticket on a claim race or `ReadFailed`

- **Promises**:
  - `drain/drain.py`, lines 50–52:
    > `A spec with a blocked slice that waits on a slice of another spec,`
    > `merged into that spec's `spec-<m>` branch and not yet on main, anchors only after spec #<m>:`
    > `#<m> is anchored first when it is startable, else the spec is a `passed over:` line naming #<m>`
  - `drain/drain.py`, lines 7–10:
    > `or, for the first bundle`
    > `drain picks, the ticket or spec `--anchor <n>` names (refused unless `<n>` is`
    > `open, ready, unblocked and without a kept workspace; a resumed bundle goes`
    > `first and the anchor waits for the next pick).`
  - `drain/drain.py`, lines 2318–2321:
    > `if not any(t[0] == prog.want for t in candidates):`
    > `    raise DrainStop(`
    > `        f"--anchor #{prog.want} left the ready queue before drain reached it"`
    > `    )`
- **Code that should carry it out**: `order_by_upstream_specs` (`drain/drain.py`, lines 577–627), `drain` (`drain/drain.py`, lines 2380–2390, 2399–2407), and `next_anchor` (`drain/drain.py`, lines 2317–2326).
- **What actually happens instead**:
  1. **Bypassing `#2166` spec ordering**: When upstream spec `#30` is startable, `order_by_upstream_specs` keeps downstream spec `#20` in `queue` (not in `held`) ordered *behind* `#30` (`[30, 20]`). Because `#20` is still in `candidates`, `drain.py --anchor 20` passes `drain()` lines 2380–2390, and `next_anchor` line 2322 calls `put_first(candidates, 20)`, moving `#20` **ahead of `#30`** and dispatching `--spec 20` while its slice's blocker still sits unmerged on `spec-30`.
  2. **Clearing `prog.want` too early**: Line 2322 executes `candidates, prog.want = put_first(candidates, prog.want), None` *before* `note_anchor(ctx, anchor, kind)` (line 2325) re-checks under `claim_lock` that `anchor` is still open, ready, and unclaimed, and *before* `dispatch()` runs. If another session claims/closes `#<want>` between `survey` and `note_anchor`, `note_anchor` returns `False`, `next_anchor` loops with `prog.want == None` (bypassing line 2319's `DrainStop`), and **picks `candidates[0]` (an unrelated older ticket) as the first bundle**. Similarly, if `dispatch()` on `#<want>` raises `ReadFailed`, `prog.want` is already `None`, so `drain --once --anchor <want>` builds an unrelated ticket and exits `--once reached`.
- **Concrete input**:
  1. Spec `#20` has slice `#22` blocked on `#31` (merged into `spec-30` of startable Spec `#30`). `drain.py --anchor 20` anchors `#20` before `#30`.
  2. Queue has `#5` and `#10`. Run `drain.py --once --anchor 10`; `#10` is claimed by another process between `survey()` and `note_anchor()` (or `implement-dispatch` exits 75 on `#10`). `drain` builds `#5` instead of `#10`.
- **Confidence**: **High** — `order_by_upstream_specs`, `put_first`, and `next_anchor` are all in `drain/drain.py`.

---

### 5. Spec runs closing with no PR pass `tickets = [anchor]`, ignoring open/working slices, orphaning claimed slices, and undercounting `--max`

- **Promises**:
  - `drain/drain.py`, line 58:
    > `the half-hour idle grace does not run while a slice worker is `working``
  - `drain/drain.py`, lines 63–67:
    > `A spec with one slice has no integration branch and no`
    > `` `spec-<n>` PR: its run lands the slice itself, and `drain` reports the spec as ``
    > `landed with no PR, its own PR check never having run.`
    > `` `--max` stops the loop after that many tickets (a bundle counts all of its ``
    > `tickets); `--once` stops after one bundle.`
  - `drain/drain.py`, lines 73–74:
    > `and returns any ticket the worker claimed but the PR did not close to`
    > `the queue.`
- **Code that should carry it out**: `work` (`drain/drain.py`, lines 2124, 2128–2139), `wait_for_worker` (`drain/drain.py`, lines 1199–1203), `finish_closed` (`drain/drain.py`, lines 1800–1829), and `record_bundle` (`drain/drain.py`, line 2357).
- **What actually happens instead**:
  `work()` line 2124 sets `tickets = [anchor] + (sorted(noted(ctx, anchor)) if kind == TICKET else [])`, which is `[anchor]` alone for `kind == SPEC`.
  1. In `wait_for_worker` (lines 1199–1203), `all(issue_view(ctx, n, "state")["state"].lower() == "closed" for n in bundle)` checks only `anchor` *before* line 1214 checks `slices_working(ctx, spec)`. If spec `#100` is closed (by hand as moot, or prematurely by the spec controller) while claimed slices `#101, #102` are still open and `in-progress` with live slice workers `working`, `wait_for_worker` returns `"closed"` immediately.
  2. `finish_closed(ctx, "spec-100", [100])` runs `merge-cleanup ... spec-100` only; unlike `finish()` (line 1845) and `hand_to_chris()` (lines 2196–2202), it neither closes slice worker panes nor returns open `claimed_slices(ctx, 100)` to `ready-for-agent`, leaving them stranded `in-progress` with live worker panes.
  3. For a 1-slice spec (`#100` + `#101`) that finishes via `finish_closed`, `results` carries `tickets = [100]` (1 ticket instead of 2), so `record_bundle` line 2357 counts only 1 ticket toward `--max` (whereas a multi-slice spec's integration PR counts `[spec, *slices]`). *(Note: whether `close_outcome(ctx, 100)` reports `#100` as `(landed on main, no PR)` vs `moot (closed, no PR)` depends on `implement-spec/SKILL.md` — not in the bundle — putting `Closes #100` on the slice's commit; if `#100` is closed via `gh issue close` without a `Closes #100` trailer on `main`, `close_outcome` reports it as `moot (closed, no PR)`.)*
- **Concrete input**: Spec `#100` claims slices `#101` and `#102`; Chris closes `#100` as moot while `#101` is `in-progress` and working, and the spec pane goes idle. `wait_for_worker` returns `"closed"`, leaving `#101`'s worker running and `#101` stuck `in-progress`. Or run `drain.py --max 2` where the first bundle is 1-slice Spec `#100` (with slice `#101`) and ticket `#200` follows: `prog.done` becomes `1` instead of `2`, so `drain` starts `#200` too.
- **Confidence**: **High** — `tickets = [anchor]`, `wait_for_worker`, `finish_closed`, and `record_bundle` are all in `drain/drain.py`.

---

### 6. Deferred PRs (`#2035`) are not re-checked when a later bundle reaches `--once` or `--max`, and out-of-band closed/relabelled deferred PRs stay listed under `deferred:`

- **Promises**:
  - `drain/drain.py`, lines 107–109:
    > `After each later bundle that ends any other way, every deferred`
    > `PR is resumed and checked again; one still deferred when the drain ends is`
    > `listed under `deferred:` in the summary`
  - `drain/SKILL.md`, lines 22–24 & 122–124:
    > `**Exit 75** (`EX_TEMPFAIL`, "try again later") says "not now": drain defers`
    > `the PR and tries it again later, as `drain/drain.py`'s docstring states`
    > `(#2035).`
    > `- **deferred**: each ticket set with its PR and the seam's last line, as`
    > `  printed: an open PR whose seam said "not now" (§ The seam's exit`
    > `  codes), which the next drain tries again.`
- **Code that should carry it out**: `record_bundle` (`drain/drain.py`, lines 2335–2368) and `drain` (`drain/drain.py`, lines 2391–2413, 2429).
- **What actually happens instead**:
  1. **Skipped retry at `--once` / `--max`**: When a later bundle finishes non-deferred, `record_bundle` releases deferred anchors via `prog.ended -= set(prog.deferred)` (line 2345) and increments `prog.done` (line 2357 or 2367). Back at `drain()` line 2391, `while prog.done < limit:` terminates immediately if `prog.done >= limit` without giving the newly released `prog.deferred` PRs a pass. With `--once` (`limit = 1`), *every* non-deferred later bundle reaches `prog.done >= 1`, making line 2345 unreachable for `--once` (and on the final bundle of `--max <n>`).
  2. **Stale `deferred:` summary**: `prog.deferred` only drops an entry at line 2344 (`prog.deferred.pop(anchor, None)`) if `next_anchor` picks `anchor` again. If a deferred PR is merged/closed manually or relabelled `ready-for-human` while another bundle runs, `resumable` (lines 843–861) no longer returns it, `prog.deferred.pop` never runs, and `Result` (line 2429) lists the closed/human-held ticket under `deferred:` as an open PR for the next drain.
- **Concrete input**:
  1. `drain.py --once` with `#10` and `#11`. `#10`'s seam exits 75 while OBS streams; OBS stops; `#11` builds and merges (`prog.done = 1`). Loop exits `--once reached` without re-checking `#10`.
  2. `drain.py` with `#10` and `#11`. `#10` defers; Chris merges `#10` manually while `#11` runs; `#11` merges; queue is empty. `summary` prints `#10` under `deferred:`.
- **Confidence**: **High** — `drain` and `record_bundle` loop mechanics are self-contained in `drain/drain.py`.

---

### 7. Failed `resume()` sends a second prompt via `nudge()`, and `blocked` workers get a second 30-minute wait without waiting for `working`

- **Promises**:
  - `drain/drain.py`, lines 30–33:
    > `A worker idle with no PR past it,`
    > `plain or spec run, is prompted once through herdr (a `resumed:` line) and gets`
    > `the half hour again; idle again is a failed build with no second nudge (#1710,`
    > `#2151). A blocked one is not resumed.`
  - `drain/drain.py`, line 1233:
    > `resumed.add(agent)  # before the prompt: one that failed was still the one`
  - `drain/drain.py`, lines 153–155 & lines 2011–2012 (`nudge`):
    > `A bundle that fails, other than idle after its resume,`
    > `is given one more try by prompting the same worker with`
    > `the reason (waiting for it to start working before it looks again)`
    > `"""Prompt the worker with why the first try failed and wait for it to start`
    > `working, so the next look at it is not the idle it was in before the prompt."""`
- **Code that should carry it out**: `wait_for_worker` (`drain/drain.py`, lines 1230–1242), `prompt_agent` (`drain/drain.py`, lines 2016–2039), and `work` (`drain/drain.py`, lines 2093–2094, 2155–2165).
- **What actually happens instead**:
  1. `resume(ctx, agent, spec)` at line 1235 sits in `wait_for_worker`'s `else:` branch (outside its `try`). If `herdr agent prompt` exits non-zero (e.g., the idle worker fails to enter `working`/`blocked` within 30 s), `prompt_agent` (line 2039) raises plain `DrainError` rather than `IdleAfterResume`. `work()` catches `DrainError` on `attempt == 1`, sees `not isinstance(exc, (IdleAfterResume, Hold))` (line 2164), advances to `attempt == 2`, and calls `nudge()` — sending a **second** prompt to the idle worker despite line 1233's comment.
  2. When a worker is `"blocked"` (`STALLED`) with no PR for 30 minutes, line 1242 raises plain `DrainError` (not `IdleAfterResume` or `Hold`). `work()` runs `attempt == 2` -> `nudge()` -> `prompt_agent` with `--until working --until blocked` (lines 2028–2031), which immediately succeeds because the worker is *already* `"blocked"` (never waiting for it to start `"working"`), and `wait_for_worker` waits another 30 minutes on a dialog nobody can answer.
- **Concrete input**:
  1. Worker `repo-42` sits `idle` 30 minutes; `herdr agent prompt` times out at 30 s and exits non-zero -> `prompt_agent` raises `DrainError` -> `work()` runs `attempt == 2` and calls `nudge()`.
  2. Worker `repo-42` sits `blocked` on a permission dialog for 30 minutes -> `DrainError` -> `nudge()` exits 0 immediately on `--until blocked` -> waits a second 30-minute grace.
- **Confidence**: **High** — `wait_for_worker`, `prompt_agent`, and `work` are all in `drain/drain.py`.

---

### 8. Startup refusal lines (`drain.py:`) omit `passed over:`/`ended:`, and stopping during a resumed first bundle drops already-read `passed over:` lines

- **Promises**:
  - `drain/SKILL.md`, lines 72–74:
    > `` - `nothing to drain`, `stopped:` or `drain.py:`: drain ended first; report ``
    > ``   that line as it stands, with the `passed over:` and `ended:` lines ``
    > ``   that follow it in the progress file. ``
  - `drain/SKILL.md`, lines 128–129:
    > `The `unresolved at start:` lines are not repeated here: the`
    > `` `passed over:` lines carry the same reasons. ``
  - `drain/drain.py`, line 2465 (`passed_at_exit`):
    > `unread or "not read (the drain stopped before the queue was listed)"`
- **Code that should carry it out**: `main` (`drain/drain.py`, lines 2577–2579), `preflight_for_resume` (`drain/drain.py`, lines 2245–2256), and `passed_at_exit` (`drain/drain.py`, lines 2436–2466).
- **What actually happens instead**:
  1. When `main()` catches `(DrainError, shellcmd.CmdError)` during startup (lines 2577–2579), it prints `drain.py: {exc}` to `stderr` and returns `1` immediately — `drain()` and `summary()` never run, so **no** `passed over:` or `ended:` lines follow `drain.py:`.
  2. When the first bundle is a resumed bundle, `preflight_for_resume` (line 2251) calls `read_frontier(ctx, retry=False)[3]`, prints `unresolved at start:` lines, and discards the result without setting `prog.seen`. If the drain stops during that resumed bundle (`cause == "stopped"`), `passed_at_exit` sees `fresh == False` and `prog.seen is None`, prints `passed over: not read (the drain stopped before the queue was listed)` (even though the queue *was* listed), and omits the `passed over:` lines that `SKILL.md` relies on to carry the `unresolved at start:` reasons in the completion report.
- **Concrete input**:
  1. Run `/drain` on a repo not on the owned-owners list: `main()` prints `drain.py: ...` and exits 1 with no `passed over:` or `ended:` lines.
  2. Start `drain` with in-progress ticket `#10` (`drain anchor: implement-10`) and ready ticket `#20` with malformed `Blocked by`: `preflight_for_resume` prints `unresolved at start: #20 ...`; `herdr` goes down while waiting on `#10`; `summary` prints `passed over: not read (the drain stopped before the queue was listed)`, losing `#20`'s reason.
- **Confidence**: **High** — directly visible in `main`, `preflight_for_resume`, and `passed_at_exit`.

---

## Defect Class 1: Absent or malformed answer read as a benign one in `drain/drain.py`

Ranked from highest consequence (wrong merge, orphaned/lost tickets & runaway worker panes, unchecked spec dispatch, silent exit 0 when nothing ran, skipped deploy/live checks) to lowest.

---

### 1. Malformed `Seam run at:` line read as absent when paired with a valid SHA in `worker_ran_on`

- **Promise** (`drain/drain.py`, lines 1325–1327):
  > `"""The full sha every `Seam run at:` line of the PR body names, else`
  > `` `None`: no line, a line that is no full sha, or two lines naming ``
  > `different shas all keep the rerun."""`
- **Code**: `SEAM_RUN_AT` and `worker_ran_on` (`drain/drain.py`, lines 1311, 1324–1329).
- **What actually happens instead**: Instead of extracting every `^Seam run at:(.*)$` line and rejecting any malformed or disagreeing entry, `SEAM_RUN_AT.findall` matches only 40-char lowercase hex lines. A second, malformed `Seam run at:` line (`Seam run at: none`, short SHA, uppercase SHA) produces zero regex matches rather than an error, leaving `len(shas) == 1` and taking the happy path (`skip_reason` returns `"seam rerun skipped: ..."`), merging without running the seam.
- **Concrete input**: PR body at head `<sha>` containing `Seam run at: <sha>` and `Seam run at: not-run`.
- **Confidence**: **High** — regex and set logic are self-contained on lines 1311 and 1328–1329.

---

### 2. Failed parent read (`DrainError`) in `claimed_slices` treated as "not a slice of this spec"

- **Promises**:
  - `drain/drain.py`, line 915 (comment in `claimed_slices`):
    > `except DrainError:  # an unrelated ticket whose parent cannot be read is not this spec's, and not a reason to fail it`
  - `drain/drain.py`, lines 58, 61–62, & 73–74:
    > `the half-hour idle grace does not run while a slice worker is `working``
    > `A failed spec run is handed to Chris with the spec, its claimed slices and every pane of theirs closed.`
    > `and returns any ticket the worker claimed but the PR did not close to the queue.`
- **Code**: `claimed_slices` (`drain/drain.py`, lines 905–917), via `parent_number` (lines 885–896), called by `bundle_of` (line 925) and `slices_working` (line 1136).
- **What actually happens instead**: `parent_number` raises `DrainError` on *any* `tracker.TrackerError` from `frontier.fetch_parent` (including transient `gh` / API errors on this spec's own claimed slices whenever `(ctx.repo, n)` is not yet cached in `_PARENTS`). `claimed_slices` catches `DrainError` and `continue`s, treating an unreadable parent as "not a slice of `spec`":
  1. **`hand_to_chris` (lines 2195–2209)**: omits the slice from `bundle`, leaving its worker pane open and working, and leaving the slice stuck `in-progress` with no `ready-for-human` label or handoff comment.
  2. **`finish` (lines 1844–1848)**: omits an unclosed claimed slice from `bundle_of`, leaving it stuck `in-progress` instead of returning it to `ready-for-agent` — and because `DrainError` was swallowed, `except DrainError:` at line 1847 does not even append `"releasing unclosed tickets failed"`.
  3. **`slices_working` (lines 1136, 1214, 1217)**: returns `False` ("no slice working") and resets `wait_for_worker`'s `errors = 0`, bypassing `LOOK_ERRORS` and starting/advancing the 30-minute idle timer while a slice worker is actively `working`.
- **Concrete input**: Resumed Spec `#100` fails before `_PARENTS` caches slice `#101`, and `frontier.fetch_parent` hits a GitHub API error during `hand_to_chris`: `#101`'s worker pane stays alive and `#101` remains orphaned in `in-progress`.
- **Confidence**: **High** — `parent_number`, `claimed_slices`, `bundle_of`, `finish`, `hand_to_chris`, and `slices_working` are all in `drain/drain.py`.

---

### 3. Failed parent read (`TrackerError`) in `upstream_specs` treated as "not a slice of any queued spec"

- **Promises**:
  - `drain/drain.py`, lines 50–52:
    > `A spec with a blocked slice that waits on a slice of another spec,`
    > `merged into that spec's `spec-<m>` branch and not yet on main, anchors only after spec #<m>:`
  - `drain/drain.py`, lines 534–537 (`upstream_specs`):
    > `The second names each spec whose blockers could not be read, so it is held and never anchored unchecked. A blocked ticket whose own parent cannot be read is skipped, as `barren_specs` does: it is not known to be a slice of any queued spec, and one malformed ticket must not hold them all.`
- **Code**: `upstream_specs` (`drain/drain.py`, lines 548–555).
- **What actually happens instead**: Unlike `barren_specs` (where the spec is *already* held via `buckets["slice"]` and `fetch_parent` only formats the `why` text) and unlike `human_held_specs` (lines 636–637 & 650–651, which stops the drain on `TrackerError`), `upstream_specs` uses `parent_spec(issue)` (`frontier.fetch_parent` + `tracker.labels(parent)`) to decide whether a blocked slice belongs to a queued spec. Catching `tracker.TrackerError: continue` (lines 552–553) reads a failed GitHub sub-issue/parent call or malformed parent label payload on slice `#22` as "belongs to no queued spec," leaving `#22`'s parent spec `#20` out of `failed` and **anchoring `#20` unchecked** before (or without) its upstream spec `#30`.
- **Concrete input**: Queued Spec `#20` has ready slice `#21` and blocked slice `#22` (blocked on `#31` in `spec-30`, where Spec `#30` is held/not ready). `frontier.fetch_parent` raises `TrackerError` on `#22`. `upstream_specs` returns `({}, {})`, and `drain` dispatches `--spec 20`.
- **Confidence**: **High** — directly contrasted with `human_held_specs` inside `drain/drain.py`.

---

### 4. `implement-dispatch` exiting `READ_FAILED_EXIT` (75) on every queued candidate reads as `nothing to drain` and exits `0`

- **Promises**:
  - `drain/drain.py`, lines 182–183:
    > `` `ended: <cause>`: `queue empty`, `no startable ticket` (every queued ticket has ``
    > `a kept workspace)`
  - `drain/drain.py`, lines 350–352 (`ReadFailed`):
    > `` `implement-dispatch` refused a bundle because a GitHub read failed (exit ``
    > `` `READ_FAILED_EXIT`), which says nothing about the ticket: the bundle is passed ``
    > `over and tried again once another bundle has ended (#2133).`
- **Code**: `drain` (`drain/drain.py`, lines 2399–2408), `next_anchor` (`drain/drain.py`, lines 2311–2316), `summary` (`drain/drain.py`, lines 2511–2518), and `main` (`drain/drain.py`, line 2588).
- **What actually happens instead**: Each candidate whose `implement-dispatch` fails a GitHub read (exit 75) is added to `prog.skipped` and discarded from `prog.ended` (lines 2400–2403). When no other bundle exists (single-ticket queue) or GitHub fails across all candidates, `next_anchor` filters `candidates` by `c[0] not in prog.skipped` to `[]` (line 2311), sets `prog.cause = "no startable ticket"` (line 2314), and returns `None` with `stop = None`. When no prior bundle ran, `summary` emits **`nothing to drain`** (line 2518) and `main` **exits `0`** (line 2588) — a 100% failed dispatch run reporting benign completion because nothing ran at all (while also leaving stray `drain anchor:` and `drain bundle:` comments on every skipped ticket).
- **Concrete input**: Ready queue contains `#10` (no kept workspace). `implement-dispatch` hits a GitHub 502 and exits `75`. `drain.py` prints `nothing to drain`, `ended: no startable ticket`, and exits `0`.
- **Confidence**: **High** — full trace is in `dispatch`, `next_anchor`, `drain`, `summary`, and `main`.

---

### 5. Failed `git fetch` in `deploy_after_merge` reads pre-merge `ctx.default` as "no deploy declared" (`None`)

- **Promises**:
  - `drain/drain.py`, lines 134–135 & 137–139:
    > `has the primary checkout`
    > `fast-forwarded and the command run there, read from main after the merge.`
    > `A non-zero exit, a timeout, a`
    > `checkout that cannot fast-forward or a declaration that cannot be read ends the`
    > `drain with `stopped: deploy ...` naming the merged PR`
  - `drain/drain.py`, lines 1881–1886 (`deploy_after_merge`):
    > `A section that cannot be read, a checkout that cannot fast-forward, a`
    > `` `before` that was unread and a deploy that exits non-zero or passes the ``
    > `wall clock all have a `why`, never "no deploy" (class 1). The declaration`
    > `is read from main after the merge`
- **Code**: `deploy_after_merge` (`drain/drain.py`, lines 1898–1909).
- **What actually happens instead**: When `git fetch -q origin` raises `DrainError` (lines 1900–1902), `deploy_after_merge` saves `fetched = "git fetch failed: ..."` and still calls `selector_check.deploy_of(ctx.root, ctx.default)` on the **stale pre-merge `origin/main` ref**, returning `None` at line 1906 (`if deploy is None: return None`) *before* checking `if fetched:` at line 1908. If the merged PR itself introduced `- **Deploy**: <command>`, the failed fetch produces `(None, None)` from pre-merge `main`, which is read as benign `"no deploy"` — skipping the fast-forward, skipping the deploy, and continuing the drain without stopping.
- **Concrete input**: `main` has no `Deploy` line; PR `#50` adds `- **Deploy**: ./deploy.sh` to `AGENTS.md § End-to-end seam` and merges; `git fetch -q origin` fails transiently in `deploy_after_merge`. `deploy_after_merge` returns `None`.
- **Confidence**: **High** — lines 1898–1909 in `drain/drain.py`.

---

### 6. Failed `git fetch` in `finish_closed` causes `close_outcome` to read a landed hand-closed commit as `moot (closed, no PR)`

- **Promises**:
  - `drain/drain.py`, lines 1769–1770 (`close_outcome`):
    > `An answer that cannot be read is never read as either of the others.`
  - `drain/drain.py`, lines 174–178:
    > `A ticket the worker closed with no`
    > `PR is recorded as what closed it, from its `closed` event: `(landed on main,`
    > `no PR)` with that commit's sha, or with the sha of the main commit whose`
    > `message says `Closes #<n>` when a hand closed it after the trailer did not`
    > `fire; `moot (closed, no PR)` with no sha when neither exists; or an unverified`
    > `close with the reason, never as main's tip.`
  - `drain/SKILL.md`, lines 120 & 146–147: `moot (closed, no PR)` means `"landed nothing"`, and `"A drain that merged nothing says 'live layer not run: nothing merged'"`.
- **Code**: `finish_closed` (`drain/drain.py`, lines 1807–1816) and `close_outcome` / `closes_commit` (`drain/drain.py`, lines 1747–1780).
- **What actually happens instead**: `finish_closed` catches `DrainError` from `git(["fetch", "-q", "origin"], cwd=ctx.root)` into `notes` (lines 1808–1810) and still runs `close_outcome(ctx, n)`. When the worker pushed a `Closes #<n>` commit directly to `origin/main` and closed `#<n>` by hand (`closing_commit` returns `None`), `closes_commit` runs `git log -n1 ... ctx.default` against the **unfetched local `origin/main`**, gets exit `0` with empty stdout `""`, and returns `None`. `close_outcome` then classifies the ticket as `(MOOT_LABEL, None)` (`outcome = CLOSED`) instead of `UNVERIFIED` — recording a landed change as `"landed nothing"` and leaving `result.merged` empty so `SKILL.md`'s post-drain Live E2E check is skipped if no other bundle merged.
- **Concrete input**: Light-tier worker pushes commit `Closes #42` to `origin/main` and runs `gh issue close 42` (`commit_id` is `None`). `git fetch -q origin` fails in `finish_closed`. `#42` is recorded under `closed, no PR:` as `moot (closed, no PR)` instead of `landing not verified`.
- **Confidence**: **High** — `finish_closed`, `close_outcome`, and `closes_commit` are all in `drain/drain.py`.

---

### 7. `choose_bundle` reads non-numeric `drain bundle:` lines as clean single-ticket choices (`why = None`) and scrapes candidate numbers out of rejection prose

- **Promises**:
  - `drain/drain.py`, lines 16–17:
    > `the anchor`
    > `alone, with a `drain chooser:` comment saying why, when the session fails`
  - `drain/drain.py`, lines 1007–1008 (`chooser_prompt`):
    > `Your last line is exactly `drain bundle: <numbers, the anchor first>`, with no other numbers; `
    > `` `drain bundle: {anchor}` when none belong. ``
  - `drain/drain.py`, lines 1031–1033 (`choose_bundle`):
    > `A chooser that fails, times out or answers with nothing`
    > `usable gives the anchor alone and the reason: bundling is an optimization,`
    > `never a reason not to build, and the reason is left on the ticket.`
- **Code**: `choose_bundle` (`drain/drain.py`, lines 1047–1057) and `work` (`drain/drain.py`, lines 2103–2108).
- **What actually happens instead**: `choose_bundle` takes the last line in `text` starting with `drain bundle:` (even if not the output's last line), strips `(of \d+ candidates)`, and extracts digits with `re.findall(r"\d+", ...)` without checking that `anchor` is present or that the line contains only ticket numbers:
  1. If `claude -p` exits `0` with an unusable line such as `drain bundle: none`, `drain bundle: <numbers, the anchor first>`, or `drain bundle: 999` (a hallucinated ticket), `picked` is `[]` and `choose_bundle` returns `([anchor], None)` — suppressing the `drain chooser:` comment on the ticket (`why` is `None`).
  2. If `claude -p` writes explanatory prose on that line — e.g. `drain bundle: 10 — #12 and #15 do not belong in this PR` — `re.findall(r"\d+", ...)` extracts `12` and `15` and **bundles the rejected tickets into `#10`**.
- **Concrete input**: Anchor `#10`, candidates `#12, #15`. Chooser exits `0` with `drain bundle: 10 only (skipping #12 and #15)` -> dispatches `--clump 10 12 15`; or exits `0` with `drain bundle: none` -> returns `([10], None)` and posts no `drain chooser:` comment.
- **Confidence**: **High** — lines 1047–1057 in `drain/drain.py`.

---

### 8. Unreadable `JOBS_DIR` in `live_job` reads as "no live job" (`None`), and `herdr` failures in `stop_worker` read as "pane closed"

- **Promises**:
  - `drain/drain.py`, lines 29–30 & 1144–1149 (`live_job`):
    > `unless it is idle beside a live `job-run` job of its`
    > `own, which restarts the half hour (#1715).`
  - `drain/drain.py`, lines 952–953 (`agent_info`), 966–968 (`stop_worker`), & 2207–2208 (`hand_to_chris`):
    > `Any other herdr failure is a `DrainStop`: a herdr`
    > `that cannot be asked is not a worker that is gone.`
    > `Close the worker's pane, so a bundle handed to Chris does not keep working`
    > `beside the next one. ... Best effort: a worker already gone is fine.`
    > `The worktree {branch} is kept for inspection and its worker's`
    > `pane is closed`
- **Code**: `live_job` (`drain/drain.py`, lines 1151–1154) and `stop_worker` / `hand_to_chris` (`drain/drain.py`, lines 969–974, 2194–2208).
- **What actually happens instead**:
  1. `live_job` wraps `Path(JOBS_DIR).iterdir()` in `except OSError: return None` (lines 1151–1154) rather than `except FileNotFoundError: return None`. If `JOBS_DIR` is unreadable (`PermissionError`) or the process hits `EMFILE`, `live_job` silently returns `None` ("no job running"), letting `wait_for_worker` expire the 30-minute idle grace on a worker waiting on a live `job-run` job.
  2. `agent_info` carefully distinguishes "no such agent" (`None`) from "herdr failed" (`DrainStop`), yet `stop_worker` suppresses `DrainStop` and `shellcmd.CmdError` alongside `None` (lines 969–974) with no note or log line (unlike `cleanup_notes`, lines 1711–1726). When `herdr` times out or `herdr pane close` fails, the failed worker keeps running beside the next bundle while `hand_to_chris` comments on GitHub that `"its worker's pane is closed"`.
- **Concrete input**:
  1. `chmod 000 ~/.cache/agent-jobs` (or descriptor exhaustion) while an idle worker waits on a >30-minute `job-run` job: `live_job` returns `None` every poll and fails the build.
  2. `herdr pane close` times out (`HERDR_SECONDS`) during `hand_to_chris`: exception is suppressed, pane stays open and working, and the ticket comment reports the pane closed.
- **Confidence**: **High** — `live_job`, `agent_info`, `stop_worker`, and `hand_to_chris` are all in `drain/drain.py`.

## Sentinels
CHUNK-01-OF-01-296d838e
