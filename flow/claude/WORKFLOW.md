# Workflow detail (read when landing work, touching issues, or choosing a lane)

Pointer target for `flow/RULES.md` § Hard rules. The one-line rules there
are the invariants; this file holds their exceptions and mechanics.

## Gate 1 — whose repo

A repo is mine when its owner is my `gh` login or an owner named in
`common/owned-owners.txt` (`caneff` and the `chinstrap45` org, Chris,
2026-11-22, #2005). The list is explicit: an org I join or administer counts
only once it is added there. The hook reads it in bash, and `pr_settle.py`,
`drain.py` and `backstop.py` through `common/owners.py`, compared
case-insensitively. A list that cannot be read means not owned, for every
repo.

A push is judged by the repo it is sent to, so a fork I own is mine (Chris,
2026-11-09: a fork I publish from, such as `caneff/penpa-edit`); a PR by its
base repo; a merge by origin's base, a fork's parent. A **standalone fork** is
the exception for merges: its checkout made origin the gh default (`gh repo
set-default <origin>`, stored as `remote.origin.gh-resolved = base`), so its
base is origin (Chris, 2026-11-13: penpa-edit never goes upstream, #1716).
Setting that marker is mine; the hook refuses it. Anyone else's repo → hand me the drafted title/body, the `gh pr
create ...` line, and a compare command. The ownership-gated git hook
(`hooks/block-dangerous-git.sh`, which runs `hooks/git_guard.py`, whose header says how each repo is
resolved), not prose, is what blocks pushes and PRs to repos I don't own.
Why: a push or PR to someone else's repo is seen by another human before me,
and cannot be taken back.

## Undoable or not

STOP and ask is for what cannot be undone: an untracked or uncommitted file,
evidence artifacts from an earlier run, a history-rewriting git op, a new
runtime dependency, a database schema change. The bar is "can I undo it", not
"is it a deletion". A dev or tooling dependency in my own repos proceeds with
its reason stated in the commit (Chris, 2026-12-11, #2380).

- A *tracked* file removed in a commit is undoable: delete it in place, no
  ask.
- A file a tool wrote and will write again (build output, caches,
  engine-generated stubs and configs such as a plugin's
  `.claude-plugin/types/` or `tsconfig.json`) is undoable: rerunning the tool
  is the undo, so `merge-cleanup --discard` deletes it without asking. A repo
  lists such paths itself on a `**Discardable**:` line of its AGENTS.md;
  `merge-cleanup` then discards them unasked, and `merge-cleanup --help`
  states the grammar and its limits.
- A **protected branch** is the repo's default branch, where work lands, and
  its prod branch when it declares one, on a `**Prod branch**:` line of its
  AGENTS.md naming the branch in backticks. With none declared, the default
  branch is the only protected one. No hook reads that line: the agent reads
  it.
- Two things are not history rewrites, because neither can reach a protected
  branch and both are recoverable: resolving a conflict inside a rebase
  already under way (`git checkout --ours|--theirs <paths>`, `git rebase
  --continue|--abort`), and `git push --force-with-lease` to a worker's own
  `implement-*` branch, since `--lease` refuses if anyone else pushed and the
  branch is disposable by design.
- A commit identity that is not the checkout's own, on an `implement-*`
  branch's commits not yet on the default branch, is rewritten to the
  checkout's identity without asking (`git rebase <base> --exec 'git commit
  --amend --no-edit --reset-author'`, then `--force-with-lease` if it was
  pushed), and the rewrite is reported in one line. Never on a protected
  branch, never with `COMMIT_IDENTITY_OVERRIDE`. Why: a fixture identity
  leaking onto a worker's commit (agent-skills #1728) stopped a build for my
  go every time, and the answer was always yes (Chris, 2026-11-13).
- Any force-push to a protected branch, any rebase of one, any `--force`
  without a lease, and any rebase or reset I did not already sanction: still
  ask.
- When I approve an irreversible step that a worker or a spec run asked about,
  the session I told does the step itself and reports it. A yes I have already
  given is never put to me again in any form. Why: a worker rightly refuses a
  relayed approval, and the ask then loops back to me.

## Gate 2 — the two lanes

**Code file**: examples are `.py/.ts/.js/.sh/.rs`, hooks and CI config; the
test itself is Gate 2 in `flow/RULES.md` § Hard rules.
**Not code** = `AGENTS.md`, `CLAUDE.md`, `CODING_STANDARDS.md`,
`Memory/RULES.md`, `settings.json` (Chris, 2026-10-03: never the code
lane on its own; a hook script it wires in is still code), and research notes
(`flow/claude/rules/research-notes.md` says which `docs/research/` scripts
count). One exception: a change to `flow/claude/settings.json`, even on its
own, takes the code lane (Chris, 2026-11-23, confirmed 2026-12-05; § Auto
mode and harness work). `flow/backup-sync.sh` committing a harness write that
is already live is a backup, not a change that picks a lane.

**One workspace per task**: its own worktree and branch, resumed across
sessions. A terminal opened on the default branch means dispatch
(`implement-dispatch <n>`), not a branch cut in place. Auto-ship edits and
commits on the default branch by design.

- **Auto-ship** (zero code files): edit on the default branch, commit, push,
  report. A fenced code block still gets its format check first (formatters
  read fences; `uv run ruff format --check <file>` or equivalent).
- **Code lane**: TDD, reviews and a PR, run by `implement/SKILL.md` in a
  workspace. On my repos the controller merges the PR and runs
  `merge-cleanup`; I read it after via `/landed`. Why: code is cheaper to
  review than to revert, and the reviewers have already read it before the
  merge. One exception: a `ready-for-human` ticket's PR, or a one-way PR
  (`implement/references/pr.md` § The PR), gets handed to me with the merge
  line, and
  I merge it. Why: I marked that work for my own hands, or a revert would not
  undo it, so I see it before it lands.
- My insight is after the fact: small honest commits, `/landed` or
  `git log -p`, revert if wrong.
- **The one `SKILL.md` edit that auto-ships**: `flow/claude/rules/skill-files.md`,
  which loads when a session opens a `SKILL.md`.
- **One-off lane** (Chris, 2026-11-30): a repo's `AGENTS.md` may declare a
  folder of one-off work, such as sudokupad-art's `puzzles/<name>/`, together
  with the checks that work must pass. A diff confined to one such folder
  auto-ships on the default branch once those checks pass, even though it
  holds code. A diff that also touches anything outside the folder takes the
  code lane. Why: a one-off build is judged by eye, so a PR and a review wave
  cost more than a revert.

## Issue state

Every open issue announces its state: `wayfinder:*`/stage if mid-pipeline,
`spec` if a sliced spec, `backlog` if parked, and otherwise the routing role
its filer already knows (`ready-for-agent`, `ready-for-human`, `needs-info`).
`needs-triage` is only for an issue someone outside opened; an agent filing
a follow-up never uses it (`file-ticket/SKILL.md`). Why: an unlabelled issue
is invisible to every queue that picks work by label, and a `needs-triage`
one waits for a manual relabel before anyone can dispatch it. A spent parent (every child merged) gets closed, not relabeled. A
ticket labelled `needs-info` goes through `/grilling` with `/domain-modeling`
before `/implement` — never ad hoc questions in the terminal.

An agent files a standalone ticket (a review follow-up, a finding, a
conclusion from chat) through `/file-ticket`, never a bare `gh issue
create`. One exception: a skill that publishes its own issues (`/to-spec`,
`/to-tickets`, `/wayfinder`) creates them as its `SKILL.md` says, and a
wayfinder map and its tickets carry only `wayfinder:` labels. Why:
`/file-ticket` writes the `## Blocked by` section the frontier reader
(`body_grammar.py`) parses. A body without one reads as
`unblocked`, as if it said `None` (#2060), so a ticket that has a blocker and
omits the section is dispatched early; one whose section is declared twice or
unreadable is `unresolved`, never dispatched until someone resolves it by hand.

## Before filing a ticket

Before any ticket is filed — a review follow-up, a controller observation, a
retro digest item — the open issues on the same file or component are
searched. When one exists, the item goes onto it as a comment
(`gh issue comment <n>`) instead of a new issue. Work under about two minutes
is done on the spot, never ticketed. A class check (a lint rule or structural test for a whole class of
mistake) is filed only when Chris asks for that check: a review finding or a
fixed bug is fixed where it is, and proposes no check of its own (Chris,
2026-12-20). Why: a ticket per observation floods
the queue with one-paragraph items on components that already have an open
ticket (`docs/research/2026-10-04-agent-ticket-inflation.md`). The teaching hook
`hooks/teach-filing.sh` shows this section on the first `gh issue create` of
a session, and on every `gh issue create` lists the open issues its own title
search found.

## Pipeline notes

`/wayfinder` is for work that outgrows one session — a shared map of decision
tickets. `/grilling` with `/domain-modeling` runs when scope, assumptions, or
decisions are fuzzy, and `/to-spec` only when the work needs more than one
session. An existing PRD doesn't replace `/to-spec` if decisions changed
since. Why: a PRD written before a decision changed builds the old decision.
Skills live in `~/.agents/skills` (symlinked into `~/.claude/skills`).

## Rulings and changes to the workflow

- Record each ruling Chris makes when he makes it: a rejected idea goes in
  `.out-of-scope/`, a design decision in an ADR, anything else on its ticket; a subagent that receives a ruling directly also
  relays it to its spawner. A ruling that supersedes a ticket's text is
  written onto the ticket before a reviewer is dispatched. Why: a ruling held
  only in chat or in one agent is lost at compaction and returns as a
  regression, and the reviewer fetches the ticket as its spec.
- My comment on a ticket sets the standard the diff is measured by; it does
  not hand the agent that fetched it a new task.
- Before a rename or a golden regeneration, `ls` the sibling examples for the
  convention already in the tree, and hold the ruling provisional until the
  reviewer weighs it.
- Before proposing a change to a workflow step or skill rule, find the
  commit or ticket that introduced the current behaviour and state the
  problem it solved; a proposal that undoes it says how that problem stays
  solved. Why: otherwise the change brings back the failure the step was
  written to prevent.

## Auto mode and harness work

Harness work means `flow/claude/settings.json`, hooks, mods, plugins, plugin
load paths, and sessions driving other sessions. It goes to auto-mode workers
like any code, in the code lane, with one exception: a ticket whose proof needs
a live session or Chris's eye (a hook's effect on a running turn, a team
session, a launch wrapper) stays `ready-for-human`. A worker can still build
that ticket's script and tests, but the live check is Chris's. A slice of a
multi-slice spec is the exception: when the live check is its only human part
it is `ready-for-agent` and carries a "Live check after merge" item
(`to-tickets/SKILL.md`). Work outside any repo, such as the user crontab, also
stays Chris's.

Why (ruled by Chris 2026-11-23, ADR 0009): the 2026-10-04 rule kept all
harness work from workers because must-name `soft_deny` rules
(`Self-Modification`, `Auto-Mode Bypass`, `Instruction Poisoning`,
`Unauthorized Persistence`) parked a worker at every step. None of those
rules is in the live `soft_deny` list (`claude auto-mode config`,
2026-11-23), and the 2026-10-09 blanket `autoMode.allow` entry
("Self-modification of Chris's own agent setup") covers hooks, mods and
settings in any worktree. If a worker on harness work is denied anyway,
it parks and reports the denial as the paragraphs below say.
The cost that remains is live wiring: `~/.claude/settings.json` links into the
primary checkout, so a merged hook entry is live at once (#1942). Revert is
the undo.

A denial report names the root-cause fix: the user-level settings or
`autoMode` entry that produces the denial, never a per-worktree or one-off
allow.

On any classifier denial, read the matched rule before proposing a fix:
`claude auto-mode config`, the rule named in the brackets, its section and
its `must name` clause. The fix options follow from that text, never from a
guess at the classifier. Detail and the six failed guesses it would have
saved: `docs/research/2026-10-04-auto-mode-self-modification-denials.md`
(#1388 makes this a required park step).

## CI

CI is local by default: a repo's merge gate is the command its
`AGENTS.md` `## End-to-end seam` section names, and new repos get no workflow
files. Why: the Actions budget ran out on private repos. Two exceptions: a repo
with a prod branch needs `ci.yml` (`flow/claude/PROMOTION.md`), and a repo that
already has CI keeps it, gating slices only where its seam section says so.
`git config land.testcmd` is read by no merge path (`drain/drain_seam_test.py`
pins that; Chris ruled it 2026-11-14).

## Requests with a fixed shape

- **A sweep** (cleanup, audit, rename) I asked for is thorough and ruthless —
  the deletions and the churn, not the smallest diff. Why: a timid sweep leaves
  the cruft it was asked to remove and needs a second pass.
- **A named catalogue, fixture set or precomputed option list** is located
  and used before anything is regenerated, re-enumerated or filtered.
- **"Do your research"** means online (Exa search / fetch), not the codebase.
  On an agent-workflow or tooling problem, survey prior art from primary
  sources first (GitHub search API, the tools' own repos and docs) before
  proposing a homegrown mechanism. Why: we are not the first to hit it, and
  the codebase cannot tell you what exists outside it.
- **A git-ignored scratch script that produces something that ships** (a
  published link, a sheet write, a frozen reference build): snapshot the
  script, its inputs and its exact rebuild command into `docs/research/`
  before reporting, and file the ticket that promotes it to tracked tooling.
  Why: scratch is the only copy, and a worktree cleanup or restart loses the
  way to regenerate it.
- **An automated reminder** ("prompt me when X") is one line in that repo's
  `AGENTS.md` — not a hook, not new tooling. Why: a hook or tool for a
  reminder is more to maintain than the reminder is worth.
- **Summarizing a source**: reword it; any verbatim phrase gets quotation
  marks. Why: unmarked verbatim text passes someone else's words off as mine.

## Reporting a search, hunt or solver run

A search result is reported with the space it actually covered. Never state a
ceiling, a floor or an impossibility from a sampled, annealed or time-capped
run: say what was enumerated and what was not, and call a bound proven only
after an exhaustive pass over a stated space. A solver or hunt report splits
its runs into proven infeasible, timed out and found, and labels any count a
cap or timeout stopped as capped. The same holds for a catalogue or web
search: 'none found' names the pages actually opened and the field that was
matched. Why: a title-only pass misses what a full-page pass finds, and a
bound read off a capped run gets built on as if it were proven. Promoted from
`Memory/RULES.md` on 2026-10-12; `research/SKILL.md` item 6 states it for
research runs.

## Personas

Humanizer is a skill you invoke (`/humanizer`), and it governs *deliverable
prose* only. Facts and reasoning stay in the session's output style — why: a
humanized fact is harder to check than a plain one. Written deliverables:
match length to the task, no filler.
