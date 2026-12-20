# Hook friction review, 2026-11-20 to 2026-12-20

Measured by a read-only subagent; extractor and replay data were in the session scratchpad and are not kept. Rulings at the end.

## How this was measured

- **Blocks:** every PreToolUse refusal in `~/.claude/projects/**/*.jsonl`, matched with `harness_cost.py`'s own `REFUSAL` regex and `normalize()` (imported, not copied). 1,495 refusals, the same per-reason counts as `docs/research/2026-12-20-hook-friction-30d.md`. Extractor and data: `/tmp/claude-1000/s/099995639544/scratchpad/hf/` (`extract.py`, `refusals.jsonl`).
- **Still blocks today:** every refused command was replayed through today's hook with its original cwd (`replay.py`, `replay.jsonl`). A reason whose old blocks now pass was fixed during the window.
- **Forward rate:** flag-masked-exit has denied only since #2628 landed (2026-12-15), so its 30-day count understates it. Its estimates use blocks since 2026-12-15 × 5.2 (30 / 5.75 days). The git and footgun guards use the observed 30-day count of commands that still block.
- **Fires (Part 2):** `attachment` records of type `hook_success` / `hook_additional_context` / `hook_blocking_error`, one per tool-use id per hook, matched on each hook's own output text (the record names only `PreToolUse:Bash`, never the script). Script: `hf/fires2.py`.

## Findings

1. **The two biggest reasons in the research doc are not live in the same way.** `rg` with no path (323 blocks) stopped on 2026-12-12, when #2377's `rg` function shipped: 0 blocks since, and all 323 old commands pass today. Push after a `cd` (330) is live: 308 still block, and all 297 whose target resolves went to an owned repo (203 `caneff`, 94 `chinstrap45`). Not one of them was a caught mistake.
2. **flag-masked-exit is now the largest source, at about 3,100 blocks per 30 days forward** (598 in 5.75 days). 97.5% of them (583 of 598) are foreground calls. The incidents in `flow/claude/SHELL-SAFETY.md` § Reading a gate exit status (spec-1730, spec-2010) were background tasks, whose completion notice carries only the exit code.
3. **A parse gap in flag-masked-exit, which I hit twice while doing this review.** The job-wake mod inserts `--agent '<id>'` after `job-run` in a subagent's call. `named_gate` (`flow/claude/hooks/flag-masked-exit.sh:74`) reads only the word after `job-run` (`w1`), so `--help` and `--stop` lose their exemption in every subagent. A probe from a file confirms it: `job-run --help 2>&1 | head` passes, and `job-run --agent 'a1' --help 2>&1 | head` is denied. `--list`, the new read (#3087), is never exempt.
4. **`job-run --status` is 138 of the 598 masked-exit blocks.** It prints `rc=` in its one line (`finished hf-fires3 rc=0 cause=exit ...`), so a trailing command or a `head` after it hides nothing the agent cannot read.
5. **An `updatedInput` rewrite is not a free fix in auto mode.** Each rewrite of mine by the job-wake mod drew "a hook changed this call's input after auto mode reviewed it", which costs the same retry turn as a block. So "have the hook rewrite the command" saves no turns.
6. **No zero-fire hook is cut-eligible.** The three with no fires (`warn-ci-download.sh` 0, `name-slice-ask.sh` 1, `restart_reprompt.py` 0) are each ruled: #2053 and #2397 were ruled keep today, and #2901 is 4 days old.
7. **Out of scope, seen in passing:** `/home/caneff/src/fleet-rail/hooks/record.sh` (Notification, async) failed on all 5,489 of its runs with `jq: Argument list too long` (line 144). `~/.claude/hooks/herdr-agent-state.sh` is still registered on SessionStart after #2912 deleted the herdr pane path today.

## Batch R — routine (each is a parse-gap fix, with no ruling involved)

Estimated blocks saved per 30 days, if all six land: about 425.

**R1. Read literal top-level `cd`s in order, for push, forced worktree removal and `gh pr create`.** Saves about 336 blocks per 30 days (push 303, worktree removal about 18, PR create about 15).
- Code: `lead_dir` (`flow/claude/hooks/block-dangerous-git.sh:175-208`) accepts one leading `cd <abs> &&` (`lead_cd_re`, :161). Any other cd makes `runs_cd` (:149-156) refuse. `push_target` (`git-guard-push-lib.sh:48-55`) and `judge_removal` (`git-guard-destroyers-lib.sh:139`) both go through it. The rule came from #1900 and #1978, and #2847 fixed a quoted `cd`.
- Shapes of the 308 that still block (`hf/pushshape.py`):
  - 138: one leading `cd <abs>;` or `cd <abs>` followed by a newline, where `&&` would have passed.
  - 114: a cd after other commands (`tail <file>; cd /abs && git add -A && git commit ... && git push`).
  - 49: a leading `cd <abs> &&` plus a later cd.
  - 2: a leading `cd ;` plus a later cd.
  - 5: other.
- Samples (all (ii), a parse gap):
  - `cd ~/src/research-queue-wt-sf-domain-language; f=docs/...; sed -i ...; git commit ...; git push`
  - `cd /home/caneff/.agents/skills/.claude/worktrees/agent-a8476e…; mkdir -p ~/.cache/agent-reviews/skills; SHA=$(git rev-parse HEAD); cat > …pr-body-2870.md <<E … git push`
  - `cd /home/caneff/.agents/skills/.claude/worktrees/implement-2926; git push -q -u origin implement-2926 2>&1 | tail -5; git status --porcelain`
  - `cd /home/caneff/.agents/skills/.claude/worktrees/implement-2325` (newline) `cat > …pr-body-2325.md <<'EOF' …` (later push)
  - `cat …/tasks/ba4s9ervz.output | tail -5; cd /home/caneff/src/twitch-rules-scroller/.claude/worktrees/agent-afcc… && git add -A && git commit … && git push`
  - `cd ~/src/grid-hunts/.claude/worktrees/isofill-decision-log && git push -q origin HEAD:main; echo "push rc=$?"; git fetch -q origin; …; cd ~/src/grid-hunts && …`
  - `cd /home/caneff/src/visual-teach && git fetch -q origin && git worktree remove … ; git push -q origin --delete add-seam-section …`
  - `"/mnt/c/…/chrome.exe" … & disown; cd /home/caneff/.agents/skills && echo "- Decision…" >> … && git commit … && git push`
  - Worktree removal: `cd /home/caneff/src/twitch-rules-scroller && merge-cleanup implement-1716 … ; for w in merge-1846 merge-1854; do git worktree remove --force .scratch/$w …`, which is a `.scratch/` target the guard allows once it can read the directory.
- What the guard should parse: walk the top-level statement list in order. A statement that is exactly `cd <literal absolute or ~/ path>` (bare or in one pair of quotes, no expansion, no `..`), followed by `&&`, `;` or a newline, sets the directory for the statements after it. Accept `;` and a newline only when the path resolves to an existing directory at hook time, so a failed cd cannot leave git in another checkout. Each push, removal or `gh pr create` segment is judged in the directory current at its position. Keep refusing a cd inside a subshell, `if`/loop/function body, after `||`, behind `pushd`, or with any expansion.

**R2. Resolve `-C $VAR` and `--repo $VAR` from a literal assignment earlier in the same call.** Saves about 20 blocks per 30 days (push 12, PR create 8).
- Code: `git_target` (`block-dangerous-git.sh:227-243`) realpaths the `-C` word as text, so `$W` "does not resolve". `git-guard-ownership-lib.sh:346` sets `PR_WHY="a shell expansion in the repo it names"`.
- Samples, all (ii): 11 of the 12 push blocks are `W=/abs/path; … git -C $W push …` (`-C $W` ×8, `$R` ×2, `$M`, `$p`, `$wt`). One is a relative `-C gt`, a real unresolvable path that should stay refused.
- What the guard should parse: a top-level `NAME=<literal absolute path or owner/name>` (no expansion) before the segment, with no reassignment between, substituted for `$NAME` / `${NAME}`. Anything else stays refused.

**R3. flag-masked-exit: read `job-run`'s subcommand past `--agent <id>`, and exempt `--list`.** Saves about 57 blocks per 30 days (11 still blocking since 12-15, × 5.2), plus subagent `--help`/`--stop` blocks the replay cannot see, because transcripts record the command before the mod rewrites it.
- Code: `flag-masked-exit.sh:74`, `job-run) [[ "$w1" =~ ^(--help|-h|--can-cap|--memory-status|--stop)$ ]] || printf '%s' "$x"`.
- Samples:
  - `job-run --help 2>&1 | grep -iE 'stop|kill|cancel' | head -5` (ii)
  - `job-run --help > …/jr.txt 2>&1; grep -n -i "list\|status" …` (ii; my own call was denied in this shape)
  - `job-run --list 2>/dev/null | head -20` (ii)
  - `job-run --agent 'a1' --stop x; echo done` (ii, probe)
  - 39 top-level `--help` blocks from before the `--help` exemption now pass.
- Fix: skip `--agent <word>` (and `--agent=<word>`) before reading `w1`, and add `--list` to the exempt set.

**R4. Forced worktree removal: judge "handed to a shell" for the removal's own segment, not the whole command.** Saves about 7 blocks per 30 days.
- Code: `check_worktree_remove` (`git-guard-destroyers-lib.sh:171-174`) refuses when `cmd_handed=1` anywhere in the command. `shell_handed` (`block-dangerous-git.sh:100-106`) sets that flag for any `python3 -c`, `| sh` or `bash <<`.
- Samples (6 of 7 are (ii)):
  - `… git worktree remove --force .scratch/rfh/m-2523 && echo removed; herdr agent list | python3 -c '…'`. The `python3 -c` is a separate pipeline.
  - `… git worktree remove --force /home/caneff/src/sudokupad-scripts/.scratch/merge-1754 && echo wt-removed; herdr agent list 2>/dev/null | python3 -c "…"`
  - `… (cd $S && python3 -c "…") ; git worktree remove --force $S`
  - `cat > …/gate1870.sh <<'EOF' … git worktree remove --force $W … EOF` writes a script to a file and does not run it.
  - One case ran the removal inside a heredoc that a shell executes. It is (i) and should stay refused.
- Fix: refuse as handed only when the removal sits inside the handed text: a `-c` body, a heredoc fed to a shell, or an `xargs`/`find -exec` argument.

**R5. Backtick check: treat backticks inside `$'...'` as literal.** Saves about 5 blocks per 30 days (4 of 19 observed).
- Code: `block-footguns.py:231-241` and `backtick_bodies` (:107). The tokenizer does not read `$'...'`, where bash never substitutes a backtick.
- Samples (ii):
  - `bash $W $C --id W1 --file setup-pre-commit/SKILL.md --old $'npm run typecheck\n```\n\n**Adapt**' --new $'…'` (witness-check mutation text holding a code fence)
  - `bash $WC $C --id W1 --file docs/ui/pin-presets.js --old $',\n …'`
  - `… --file .claude/skills/digest/SKILL.md --old $'   ```bash\n   cd …'`
- The other 15 are (i): backticks in an unquoted heredoc or a double-quoted string, which bash would run. Those stay refused (see Kept).

**R6. refresh-landed: trigger on a `git push` command, not on the substring `push`.** Saves no blocks, but cuts background `landed/generate.py` runs.
- Code: `flow/claude/hooks/refresh-landed.sh`, `case "$cmd" in *push*)`, which also matches `git stash push`, `pushd` and any text that mentions push. 5,394 Bash calls in the window held the substring. How many were real pushes was not measured.
- Fix: reuse the git guard's `push_re`. No ruling found: the hook dates from #623 (2026-09-07), and its last change is #2056.

## Batch C — needs a ruling

**C1. flag-masked-exit, a gate run piped or followed by a trailing command (`pytest | tail`, `npm test | tail`, `cargo test | tail`, a `job-run` run piped).**
- Volume: 402 still-blocking blocks since 12-15, 331 pipes and 71 trailing commands, about 2,090 per 30 days forward.
- Code: `analyse()` (`flag-masked-exit.sh:102-185`), the pipe check at :168-171 and the trailing check at :173-180.
- Ruling: #2628, Chris on 2026-12-15, "block, and `set -o pipefail` and `PIPESTATUS` stay allowed". The warning had been ignored; penpa-edit spec-711 nearly opened a PR on a red seam.
- Samples:
  - `cd …/implement-2901; timeout 300 uv run --locked pytest -q flow/claude/hooks/restart_reprompt_test.py 2>&1 | tail -5` (iii)
  - `cd …/implement-2974 && time uv run --locked pytest landed/generate_test.py -q 2>&1 | tail -3` (iii)
  - `cd …/agent-a1d779… && python3 -m pytest drain-board -q 2>&1 | tail -8; node --test drain-board/page.test.mjs 2>&1 | tail -8; find …` (iii)
  - `… python3 - <<'EOF' … EOF` then `grep …; cd $W && timeout 600 python3 -m pytest -q -x … 2>&1 | tail -5` (iii)
  - `cd …/solve-check && time uv run pytest -q -rs … 2>&1 | tail -15` (iii)
  - `cd …/implement-1693 && time (TESTS_JOBS=2 npm run test:live:files -- … 2>&1 | tail -12)` (iii)
  - `cd …/implement-7; timeout 580 just check 2>&1 | tail -25` (iii)
  - `cd …/implement-2919/flow/lane && … timeout 500 cargo test -j1 --test resolve_controller 2>&1 | tail -30` (iii)
  - `… npm test 2>&1 | tail -8` as the last line of a multi-line call (iii)
  - My own `job-run … > /dev/null; echo started`, run in the background (i): the completion notice would have reported `echo`'s 0.
- Of the 314 gate pipes classified, 115 end the call, 190 have more commands after them, and 9 feed an `&&`. The pipe stays the agents' default: (iii) for nearly all of them, and (i) where the status is what gets read.
- Options:
  - (a) Keep as is. Saves 0.
  - (b) Make `pipefail` the default. Add `set -o pipefail` to the `BASH_ENV` script (`flow/bin/wsl-interop-repoint.sh`, which already holds the `rg` function), and have the hook pass pipes when `BASH_ENV` sets it, the way `footgun_rg.function_defined` checks for `rg`. Saves about 1,720 per 30 days. Cost: a producer killed by SIGPIPE (`big-output | head`) now exits 141 and shows as a failed call everywhere. That rate is unmeasured.
  - (c) Deny in background calls only and warn in the foreground. Saves about 2,040 per 30 days. Cost: this reverses #2628 for the foreground, and spec-711's fg/bg is unknown.
  - (d) Rewrite the call through `updatedInput`. Saves 0 in auto mode (Finding 5).
- Recommendation: (b), piloted. Add pipefail to `BASH_ENV`, count tool results with exit code 141 for three days, then relax the pipe check. The 71 trailing-command blocks stay blocked either way.

**C2. flag-masked-exit, `job-run --status`.**
- Volume: 138 blocks since 12-15, about 720 per 30 days. 97 have a trailing command, 20 pipe into `tail`, 17 into `head`, 3 into `grep` and 1 into `cut`.
- Code: `flag-masked-exit.sh:72-74`, where the comment says "`--status` and `--wait` exit with the job's code, so they stay gates". The lead's brief to this review states the same rule ("never pipe job-run --status or --wait into head/tail/grep").
- Samples:
  - `job-run --status seam-2988; tail -3 ~/.cache/agent-jobs/seam-2988/progress` (ii)
  - `cd …/agent-a906…; job-run --status seam-2877; wc -c …/seam.log` (ii)
  - `job-run --status seam-260; cat …/seam-260/progress | grep -E 'FAIL|passed'` (ii)
  - `cd …/agent-aa95…; job-run --status seam-2987; tail -4 …/progress; git rev-parse HEAD; git status --porcelain` (ii)
  - `cd /home/caneff/src/twitch-rules-scroller && job-run --status drain-twitch-rules-scroller 2>&1 | head -3; git status --porcelain` (ii)
  - `systemctl --user show -p DefaultOOMPolicy …; job-run --status board 2>&1 | head -3` (ii)
  - `job-run --status seam-1765; cd …/.scratch/merge-1765 && rm node_modules && …` (ii)
  - `for j in …; do job-run --status drain-$j > $S/q 2>&1; echo "$j: $(head -c 90 $S/q)"; done` (ii)
- Each sample reads the printed `rc=`, so none lost a result.
- Options:
  - (a) Keep. Saves 0.
  - (b) Exempt `--status` from the trailing-command check and from `head`/`tail`. Saves about 700 per 30 days. `--wait` stays a gate.
  - (c) Exempt `--status` fully. Saves about 720 per 30 days. Cost: a `grep` or `cut` can drop the `rc=` line.
- Recommendation: (b), after confirming `--status` prints its `rc=` on line 1 for a failed and a running job too (checked only on a finished one).

**C3. wrap-background-jobs: a background `witness-check.sh` is denied.**
- Volume: 29 in 30 days, 17 since 12-15, about 90 per 30 days.
- Code: `flow/claude/hooks/wrap-background-jobs.sh:75-84`.
- Ruling: #1921 (a diff-reviewer waited forever on a background witness run whose notice never came) and #1929.
- Samples, all background, (iii) (the runs are long, so agents background them):
  - `cd …/implement-697 && git commit -qam "…" && timeout 590 bash ~/.agents/skills/multi-axis-code-review/witness-check.sh --worktree . --id live-preview …`
  - `cd …/agent-a984… && bash ~/.agents/skills/multi-axis-code-review/witness-check.sh --worktree …`
  - `cd …/agent-ad0d…; for m in "m9-no-ignore|…" …; do … witness-check.sh …; done`
  - `cd …/agent-a265… && bash …/witness-check.sh --list .scratch/mutations3.json --worktree . --repo penpa-edit`
  - `cd …/spec-2992; python3 - <<'E' … E` (then witness-check)
  - `cd …/solve-check-2 && cat > .scratch/dm.json <<'EOF' … EOF` then `bash …/witness-check.sh --dispose .scratch/dm.json … | tail -1`
- Since #1929, #3001 denies every background call by a diff-reviewer, and every other background call is wrapped in `job-run` with a job-wake prompt.
- Options:
  - (a) Keep. Saves 0.
  - (b) Delete the witness-specific deny, leaving #3001's diff-reviewer deny. Saves about 90 per 30 days.
  - (c) Probe first: one background witness-check from a worker under the wrapper, and confirm the wake arrives.
- Recommendation: (c), then (b) if the wake arrives.

**C4. wrap-background-jobs: a poll loop is denied.**
- Volume: 22 in 30 days, 7 since 12-15, about 40 per 30 days.
- Code: `wrap-background-jobs.sh:126-139`, through `job-run --check`. Rule: #1705, and flow/RULES.md's no-poll rule.
- Samples:
  - `until gh pr checks 402 --repo chinstrap45/penpa-edit … | grep -qE '^test\s+(pass|fail)'; do sleep 30; done` (i; `pr_settle.py` or `gh pr checks --watch -i 60` exists)
  - `until s=$(gh pr checks 812 …) && …; do sleep …; done` (i)
  - `until awk '{exit !($1 < 4)}' /proc/loadavg; do sleep 20; done; uptime` (i; `job-run` admission handles load)
  - `end=$((SECONDS+900)); until awk '{exit !($1<28)}' /proc/loadavg || …; do sleep 30; done` (i)
  - `until grep -qE "suites passed" .scratch/seam.log; do sleep 5; done; tail -8 .scratch/seam.log` (i; the seam should run under `job-run`)
  - `job-run --name agy-reviews-wait … -- bash -c 'until [ -s $d/agy-3001.md ] && …; do sleep …; done'` (iii; there is no non-polling wait for a file)
  - `job-run --name await-box-skills-2773 … -- bash -c 'while kill -0 3892631 … ; do sleep 60; done'` (iii; there is no wait for a foreign PID)
- Options:
  - (a) Keep. Saves 0.
  - (b) Add a non-polling wait (an inotify file wait, or a PID wait) as the safe form. Saves about 10 per 30 days.
  - (c) Delete. This contradicts flow/RULES.md.
- Recommendation: (a). Most are real breaches of the no-poll rule.

**C5. block-dangerous-git: `git stash` in a linked worktree.**
- Volume: 21 plus 3 ("cannot tell which checkout") in 30 days, 4 since 12-15, about 24 per 30 days.
- Code: `git-guard-destroyers-lib.sh:268-291`. Ruling: #1529.
- Samples, mostly (i):
  - `cd …/penpa-edit/.claude/worktrees/implement-545 && git stash push -q -m t545 && node --test live/pins.live.mjs …; git stash pop -q && git status --short` (i: a pop takes whatever entry is on top)
  - `cd …/implement-2304 && sed -i … && git stash -q 2>/dev/null; git stash pop -q; uv run --locked ruff format …` (i)
  - `cd …/sudokupad-scripts/.claude/worktrees/implement-1065 && timeout 300 node --test … | grep -E "✔|✖"; git stash p…` (i)
  - `git status --porcelain; git stash push -m probe-3067-hook-cwd` (i)
  - `cd …/agent-addc… && … uv run --locked pytest -q … > $S/j.log 2>&1; echo $?; tail -3 $S/j.log; gi…` (stash later in the call; i)
- Options:
  - (a) Keep. Saves 0.
  - (b) A safe-form helper for the usual intent ("run the test without my change"): `git worktree add --detach .scratch/base HEAD`. Saves about 10 per 30 days.
- Recommendation: (a). The block catches the exact hazard #1529 names.

**C6. block-dangerous-git: `git branch -D`.**
- Volume: 20 in 30 days, 2 since 12-15, about 12 per 30 days.
- Code: `git-guard-destroyers-lib.sh:8-16`, `:88-93` and `:107-117`, plus `git-guard-read.py`'s `destroys()` for `-D` behind `-C`. No incident ticket found (`gh search issues --repo caneff/agent-skills "branch -D"`); #2859 closed the flag gaps.
- Samples:
  - `cd /home/caneff/src/sudokupad-scripts && for n in 982 985 986; do git worktree remove .claude/worktrees/implement-$n && git branch -D implement-$n; …` (iii; the WIP was on `origin/implement-<n>`, so nothing was lost)
  - `cd …/penpa-edit && git merge-base --is-ancestor spec-373 origin/spec-373 && … git branch -d spec-373 || git branch -D spec-373` (iii; the agent proved containment first)
  - `cd …/twitch-rules-scroller && git branch wip-1494 ca55fe5e && git push -q origin wip-1494 && git worktree remove … && git branch -D i…` (iii; pushed first)
  - `cd …/sudokumaker-custom-constraints/.claude/worktrees/implement-996 && git checkout -q implement-996 && git branch -D probe-tmp -q` (i; a local-only branch)
  - `cd ~/.agents/skills && … git worktree remove .scratch/fix-backtick && git branch -D fix-backtick-dq-subst` (iii; a squash-merged branch that `-d` refuses)
  - `cd /home/caneff/src/sudokupad-scripts && [ -z "$(git -C … status --porcelain)" ] && [ -z "$(git log --oneline origin/spec-1074..spec-1074)" ] && … git bran…` (iii)
- Options:
  - (a) Keep. Saves 0.
  - (b) Allow `-D` when the branch tip is reachable from a remote-tracking ref, so no commit is lost. Saves about 8-10 per 30 days.
  - (c) Point agents at `merge-cleanup` in the hint. Saves an unknown number.
- Recommendation: (b). It loosens a destroyer, which is why it needs a ruling.

**C7. warn-cwd-drift: the same warning on every call.**
- Volume: 1,437 warnings in 52 sessions, about 28 per session. These are context injections, not blocks.
- Code: `flow/claude/hooks/warn-cwd-drift.sh:52`. Ruling: #1626.
- Options:
  - (a) Keep.
  - (b) Warn once per (session, cwd) pair, with a teach-lib style record.
- Recommendation: (b). Saves about 1,380 injections per 30 days, and a session that drifts still gets warned once per new place.

**C8. restart_reprompt.py: no fires.**
- Volume: no `~/.local/state/restart-reprompt/` exists, and the hook writes there whenever it prompts a session or finds one cut off. 25 `SessionStart:resume` runs were recorded.
- Code: `flow/claude/hooks/restart_reprompt.py:205`, which returns unless `HERDR_ENV=1`. Ruling: #2901, added 2026-12-16. #2912 deleted the herdr worker-pane path today. `herdr` is still installed, and `herdr-agent-state.sh` is still registered.
- Options:
  - (a) Keep until a herdr restart has happened.
  - (b) Cut, if no top-level session runs in a herdr pane any more.
- Recommendation: answer one fact first: do your own sessions still run in herdr panes? If yes, (a). If no, (b), and drop `herdr-agent-state.sh` with it.

## Kept unchanged (no question)

| item | 30-day count | why kept |
|---|---|---|
| block-footguns: bare `rg` | 323 blocks, 0 since 2026-12-12 | already fixed by #2377. Every old command passes today. The research doc's "top reason" line is stale. |
| block-footguns: backtick in an unquoted heredoc or a double-quoted string | 15 of 19 | (i): bash would run them (`rg -n "```|slice\(-"`, and `python3 - <<EOF` bodies holding backticks). The `$'...'` remainder is R5. |
| block-dangerous-git: discard under `.` | 9 | under 10, a destroyer |
| `git reset --hard` / `reset --hard` / `git clean -f` | 6 / 3 / 5 | under 10, destroyers. #2953 already passes dry-run cleans. |
| permission-skipping flag, `pkill -f`, unpaced `gh` watch, hook bypass, foreign merge, worker `gh pr create` | 3, 3, 1, 5, 4, 2 | under 10, each a ruled guard |
| teach-merge.sh | 1,450 calls, 1,231 sessions | fires about once per session, as designed |
| teach-filing.sh | 369 section, 830 duplicate searches | fires |
| teach-process-kill.sh | 427 calls, 270 sessions | fires |
| teach-visual.sh | 109 calls, 75 sessions | fires |
| teach-reset.sh | 219 compactions (silent) | re-arms the teach hooks after each compaction |
| fast-forward-primary.sh | 1,428 notes, 176 fast-forwards | fires |
| subagent-stop-hold.sh | 134 SubagentStop holds | fires |
| dirty-sha-stop.sh | 12 Stop holds | ruled keep today (#2715) |
| name-slice-ask.sh | 1 ask named | ruled keep today (#2397) |
| warn-ci-download.sh | 0 warnings (no PostToolUse Edit/Write record with its text) | ruled keep today (#2053) |

How each fire was matched: the teach hooks by `Reference text from …<doc> § <heading>` (and teach-filing's search lines too), `warn-cwd-drift: that call left`, `fast-forward-primary: ` (and `fast-forwarded` for the real ones), `(warn-ci-download; the edit stands)` or `warn-ci-download: `, and `Asked by … matches the ask rule`. Stop and SubagentStop holds were counted from `hook_blocking_error.command`. teach-reset was counted from `compact_boundary` records, and refresh-landed from Bash commands holding `push`.

## Not verified

- The forward rates assume the 12-15 to 12-20 mix holds.
- The SIGPIPE cost in C1 (b) is unmeasured.
- Whether `--status` prints `rc=` on its first line for failed and running jobs is unchecked (C2).
- Whether a background witness-check's wake arrives is unprobed (C3).
- How many of refresh-landed's 5,394 triggers were real pushes is unmeasured.
- Subagent `--help`/`--stop` blocks hidden by the mod's rewrite were not counted (R3).

## Ruled 2026-12-20 by Chris

- R1–R6: take, one ticket.
- C1: (b), piloted — `set -o pipefail` in the `BASH_ENV` script, count exit-141 tool results for three days, then relax the pipe check. Trailing-command blocks stay.
- C2: (b) — exempt `--status` from the trailing-command, `head` and `tail` checks; `--wait` stays a gate. Probe (2026-12-20): `--status` prints the state on line 1 (`finished <name> rc=1 cause=exit …` for a failed job, exit 0; `alive <name> pid=…` for a running one, exit 10). It never exits with the job's code, so the comment at `flow/claude/hooks/flag-masked-exit.sh` ("`--status` and `--wait` exit with the job's code") is wrong for `--status` and is corrected in the same change.
- C3: (c) then (b) — probe one background `witness-check.sh` under `job-run`; delete the witness-specific deny if its wake arrives.
- C4: (a) keep. C5: (a) keep.
- C6: (b) — allow `git branch -D` when the branch tip is reachable from a remote-tracking ref.
- C7: delete `warn-cwd-drift.sh` and its registration. Claude Code now resets a `cd` that leaves the working directories ("Shell cwd was reset to …") and announces one that stays inside them ("Primary working directory: … (was …)"), so the hook repeats the harness's notice.
- C8: keep `restart_reprompt.py` and `herdr-agent-state.sh`; Chris's top-level sessions still run in herdr panes.
