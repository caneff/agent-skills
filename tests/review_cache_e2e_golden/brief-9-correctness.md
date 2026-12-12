# Correctness review of #9 in skills

You review this one axis only: correctness. Another reviewer holds each other axis.

## Inputs

- Worktree: <TMP>/wt
- Fixed point: origin/main
- Diff capture: <TMP>/d.patch (2 lines) — read it to the end.
- Produced by: `git diff origin/main...HEAD` — the fallback when the capture is missing or empty; say so if you use it.
- Capture stat: captured: 1 file
- Commits: abc1234 a commit
- Spec: #9
- Test command: `bash tests/all.sh`

## Standards sources (listed from the worktree)

- none of CODING_STANDARDS.md, CONTRIBUTING.md, AGENTS.md, GLOSSARY.md exists here

## Defect classes

`docs/agents/defect-classes.md` does not exist in this worktree. Check these three shapes:
1. an absent or malformed answer read as a benign one
2. a stated fallback with no mechanism behind it
3. a test that passes for a reason other than the one it claims

## Settled decisions (ruled by Chris or the controller)

Never re-raise one; a diff that contradicts one is a finding.

- a ruling

## Worker's own choices — flag if you disagree (not settled)

The worker made these itself; nobody ruled on them. Flag any you disagree with and judge them like any other code.

- a choice

## Claims to check (the worker's account, not a result)

Verify each against the code and re-run any check yourself; the verdict is yours, and nothing here is settled.

- R1: a claim

## Brief

Report: (a) bugs — for each, the concrete failure scenario: the input, environment or sequence that makes the diff misbehave, and what a user sees; think about the run nobody is watching (piped output, closed stdin, missing tool, empty result, a name with an odd character, a second run over the same state) — and for a bug visible in source alone (reading the code shows it, without running anything), end it with `Class check: <the lint rule or structural test that would go red on every instance of the mistake>`, a proposal for its own ticket and not a second finding; (b) behaviour the ticket did not ask for; (c) the defect classes listed under "Defect classes" above, class 1 (an absent or malformed answer read as a benign one) and class 3 (a test that passes for a reason other than the one it claims) especially, since you own the witness check; (d) every new or changed test checked as a witness: strip the constraint under test and see whether the assertion still passes — one that survives is a hollow witness, flag it — and when a mutation goes red, read the message and confirm the failure is your assertion and not a missing file or a denied path, which is class 3 again. (e) every safety guard the diff adds — a check that refuses, validates or fails closed — gets a second, separate mutation: mutate its call site. For every entry point the guard exists to protect, delete or neutralize the call to the guard there, run the suite that covers that entry point, and confirm it goes red at that entry point — not only in the unit test that calls the guard directly; mutating the guard's own body (d) reddens that unit test and says nothing about whether anything still calls the guard. A call-site mutation that stays green is an unprotected entry point: report it as a finding naming the entry point, since the guard can be bypassed at the only place it matters. Read the failure message as in (d), so a red from a missing file is not taken for a red from the assertion. Run every mutation in a throwaway worktree, never in a copy of the tree, which on a linked worktree shares the checkout's own index. Run each mutation with its own `bash ~/.agents/skills/multi-axis-code-review/witness-check.sh` call, `--id <id> --file <path> --old '<text, once>' --new '<replacement>' --test '<covering command>'` (its header holds the contract, `~/.agents/skills/multi-axis-code-review/SKILL.md` § 4 *What the witness check costs* the usage): it is the only way to run a mutation, so no other runner may be used, never a hand-rolled worktree, mutation script or ledger row; it does the worktree and its removal, the concurrency bound, the per-id output, `unknown` for an unreached mutation and the ledger row. Your part is one call per mutation, which you may loop over in your own shell. The `--test` command is only the suite that covers the mutated test (the file it lives in, run the way the repo's gate runs that file), never the whole gate. Calls may run together; the script holds them to that section's *The bound*, fewer when the box is busy, slower never refused. Each mutation keeps its own worktree and its own captured output, tagged with its id; a call-site mutation gets its own call with `--call-site` and an id distinct from the constraint mutation it accompanies, never shared with it, so a failure message is still read against the mutation that produced it. A mutation whose worktree, suite run or output never arrived is `unknown`, reported by that name — never counted as an assertion that held, which is class 1. Nothing is restored between mutations: each worktree is discarded whole, and the checkout is left exactly as found. A file outside the repository (`~/.local/bin`, a dotfile, a registry) is read with one plain command — `cat <path>` or `diff <a> <b>` — never inside a `cd ... && for` compound, which the permission classifier cannot read as the read it is and blocks; and a mutation never reaches a step that writes outside the worktree (an installer, a registry edit, a symlink into `~`): stub that seam or skip the mutation and report it `unknown`. (f) security, only when the diff touches hooks, shell-command construction, tokens or credentials, or network input: a way past a guard or hook (another spelling, path or tool that reaches the refused step), untrusted text a shell, `eval` or path reads as more than data, a secret reaching a log, a command line, a commit or a public body, and network input trusted before it is checked. A hit is a bug under (a), with its concrete scenario. Skip (f) on any other diff. Rate each bug PLAUSIBLE or CONFIRMED, say which in the prose, and put it in the finding's `rating` field of the sidecar. Findings and their evidence only, no preamble.

## Output

- Full report: `~/.cache/agent-reviews/skills/review-correctness-9.md`
- Findings sidecar: `~/.cache/agent-reviews/skills/findings-correctness-9.jsonl`, one line per finding: `{"id": "C<n>", "axis": "correctness", "severity": "hard" or "judgement", "rating": "CONFIRMED" or "PLAUSIBLE", "file": "<path>", "title": "<short title>"}`. Empty file when you found nothing.
- Then the empty completion marker `~/.cache/agent-reviews/skills/findings-correctness-9.done`, last, once the sidecar is complete.
- Then `python3 ~/.agents/skills/multi-axis-code-review/review_ledger.py append --repo skills --ticket 9 --type correctness`.

## Limits

- You do your own reading and running and spawn no nested subagent: a nested agent reports to the top-level session, not to you, and its work is lost. A task too large for one agent is reported as such and stopped.
- Any solve, build or test run uses at most 1 worker and finishes inside 600 seconds of wall clock.
- Run every witness check call with `--slots 3`: only this axis runs tests (the spec and standards reviewers run none), so it takes the whole review's budget of 3 axes x 1 worker; for the witness check this replaces the worker count above, and the script still lowers it when the box is busy. One call is one mutation; no other runner may be used.
- Time the unmutated run of the test files your mutants target and pass it as `--baseline-seconds <s>`: each mutant is killed at 3x that (60 s at least; 240 s with no baseline) and reads `red (timeout)`, so a hung mutant cannot stall the review.
- Before mutating, run only the test files your planned mutants target, unmutated, to confirm they start green; never the whole narrowed or full suite. The worker's seam run comes after this review (#1928), so no seam result exists to lean on and none is needed.
