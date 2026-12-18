## Dispatch

```
implement-dispatch [--backend claude|agy] <n> [--model sonnet|opus|flash|pro|inherit] [--run <run-id>]
implement-dispatch [--backend claude|agy] --clump <n> <n>... [--model sonnet|opus|flash|pro|inherit] [--run <run-id>]
implement-dispatch --spec <n> [--slots <k>] [--model sonnet|opus]
```

`--slots` defaults to 5 and goes into the spec run's brief either way.
A spec run's controller always passes `--run <run-id>` on a plain dispatch of
a slice, and it goes into the brief: that is how the worker knows a run file
is under it, where `implement/SKILL.md` § Control's job record goes. A
dispatch outside any run
passes none. `--spec` refuses the flag,
since the spec run keeps its own run file.

Several numbers need `--clump`; without it the dispatch is refused, so a
stray second number never makes a clump. The other refusals (an open blocker,
the cap on live implement sessions or spec runs, a repo's declared worker cap)
and the brief read-back are in `implement-dispatch --help`. A refusal that
exits 69 is at a cap and only waiting clears it:
`implement-dispatch --repo <checkout> --await-slot` (`--spec <n>` added for a
spec dispatch) returns when there is room, or exits 69 after 30 minutes full.

`sonnet` for an ordinary ticket, `opus` for a subtle seam — `--spec` mode
defaults to `opus` instead. On `--backend agy` (auto-selected when
`ANTIGRAVITY_AGENT` is non-empty), `--model` takes `flash`, `pro`, or `inherit`
(default `flash`; `sonnet` and `opus` are refused), checks
`gemini-usage-gate.py --percent`, and requires `--subagent` (pane mode and
`--spec` are refused). Plain mode refuses an issue labelled `spec`,
naming `--spec <n> --slots <k>` as the way to dispatch it; that hands the
issue to an `/implement-spec` run instead of a worker. For
`/implement next`, resolve the lowest-numbered open `ready-for-agent` issue
first and pass that number:

```
gh issue list --repo <owner/name> --label ready-for-agent --state open \
  --limit 200 --json number --jq 'min_by(.number).number'
```

**The worker is a background subagent of this session** (#2905). Run, in
order:

1. **Run file.** Start one of your own for this dispatch, outside any spec
   run: `python3 ~/.agents/skills/implement-spec/runfile.py start
   <run-id> --repo <primary checkout>`, with a run id of your choosing
   (`plain-<n>` for the lowest ticket named). It is where the worker's
   record, job declaration and "PR up" live.
2. **Prep.** Run the dispatch line above with `--subagent --run <run-id>`
   added. It refuses and claims as it always does, creates no worktree,
   branch or pane, and prints the worker's prompt as the last line of its
   report, under `worker prompt:`. The brief carries `--controller subagent`.
3. **Start.**
   - **Claude:** Make the `Agent` call with `isolation: "worktree"` and
     `run_in_background: true`, passing the model the prep's first line names
     and the prompt verbatim. Its first step creates branch `implement-<n>`.
   - **`agy`:** Call `invoke_subagent` with `TypeName: "self"`,
     `Workspace: "share"`, `Model: <model>` (matching the model named in
     `prepared ...`, e.g. `flash`, `pro`, or `inherit`), a distinct `Role`
     (e.g., `Worker <n>`), and `Prompt` set to the `worker prompt:` line
     verbatim (which carries `review_launch.py --review-model pro|inherit` for
     non-slice `agy` runs). Its first step switches from its initial
     `subagent-*` branch to `implement-<n>`.
4. **Register.**
   - **Claude:** Read the new worktree off `git worktree list`
     (`.claude/worktrees/agent-<agent id>`), then `runfile.py clump <run-id>
     --tickets <tickets> --agent <agent id> --workspace <that worktree>`.
   - **`agy`:** `invoke_subagent` returns `conversationId` and
     `workspaceUris[0]` under `~/.gemini/antigravity-cli/worktrees/`. Its
     basename (`subagent-...`, verified in `refs/heads/`) is the initial
     `subagent-*` branch; register with:
     `runfile.py clump <run-id> --tickets <tickets> --agent <conversationId>
     --workspace <workspaceUris[0]> --backend agy --subagent-branch <subagent-* branch>`.

The worker reports by returning (or via `send_message` on `agy`), so end the
turn; its return wakes you. Answers, findings and a stray report follow the
`subagent` paragraphs of `controller-variants.md` (`send_message` with
`Recipient: <conversationId>` on `agy`, never `resolve-controller`), and the
merge follows `merge.md`; a returned Claude subagent's cleanup line carries
`--unlock-agent <agent id>`, while `merge-cleanup` cleans unlocked `agy`
`share` worktrees and the recorded `subagent-*` branch without `--unlock-agent`.
`pr_tail.py` records `runfile.py pr-up` directly on exit 0 (covering `agy` and
`SubagentHandback` alike), alongside Claude's `SubagentStop` hook
(`flow/claude/hooks/subagent-stop-hold.py`), which is what lets
`merge-cleanup` remove the worktree. `drain` hands its plain bundles to the
repo's host session the same way (`drain/CONTRACT.md`). A pane dispatch, with
neither flag, still prints a `send to (SendMessage):` line, never the
`agent:` line's herdr name.
On a `ready-for-human` ticket the report says "Chris merges"
(`implement/SKILL.md` § The brief):
the claim keeps that label alongside `in-progress`, so `merge.md` § The merge:
it still
reads it off the live labels after the claim.
Its refusals are the whole claim rule (`implement-dispatch --help` lists
them); a refusal is the answer, relayed as it stands. Relay its report and end
the dispatch. You stay that worker's **controller**
(`implement/SKILL.md` § Control) until its
ticket lands, and on a repo Chris owns you merge its PR (read
`merge.md` § The merge
when its "PR up" arrives).
