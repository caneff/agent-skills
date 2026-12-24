# Agent skills

The skills, rules, and lane mechanics Chris's agents run under. One context; the terms below are the ones the `/implement` lane and its dispatch contract turn on.

## Language

**Dispatcher**:
The session on the primary checkout's default branch that claims a ticket with `implement-dispatch` and starts its **Worker** as a background subagent. On a plain `/implement` it then stays that worker's **Controller**.
_Avoid_: coordinator, driver, parent session

**Worker**:
A background subagent of its **Controller** that builds one **Clump** in its **Workspace**, from dispatch until it lands, and reports by returning to its controller. Its CLI is its **Backend**.
_Avoid_: agent (ambiguous), task, builder

**Protected branch**:
A repo's default branch, and its prod branch when its `AGENTS.md` declares
one: rewriting either is a history rewrite (`flow/claude/WORKFLOW.md` §
Undoable or not).

**Workspace**:
The worktree Claude Code makes for one **Worker**, holding only that worker.
_Avoid_: pane, worktree (when the subagent is meant too)

**Brief**:
The single prefilled prompt a **Worker** receives at start: every ticket of its **Clump**, lowest first, its **Tier** and its **Run**, plus `--chris-merges` when one is `ready-for-human`. The skill supplies everything else.
_Avoid_: prompt, instructions, task description

**Controller**:
The session that rules on a worker's questions and merges its PR: the one that typed `/implement` and started the worker as a background subagent. `drain`'s **Host session** also starts workers and is not one: it rules on nothing and merges nothing, and `drain` reads the PR itself. The worker's brief names it as `subagent` and its report arrives as the worker's own return value, so no address is looked up and none ages out with a restart. It merges the worker's PR and runs `merge-cleanup` on a repo Chris owns (a `ready-for-human` ticket's merge, and a one-way PR's, goes to Chris instead). What it escalates to Chris and what it rules on itself: `implement-spec/references/rulings.md` § Before a controller rules.
_Avoid_: coordinator, driver, parent session, owner

**Run**:
Workers driven until the queue is empty or it stops: one `drain` of a repo's queue, a bundle at a time, or one controller's `/implement` dispatch. A **spec run** is a `drain` working one spec, `drain --repo <checkout> --anchor <n>`: its slices one at a time, then its finish.
_Avoid_: burn (retired), batch, session

**Slot**:
One live worker a run may hold. The dispatch caps bound the sum across every run on the machine, counted from the run files' unsettled clumps (a repo's worker cap) or the live agents that are not idle or done (the session cap, whichever count is larger).
_Avoid_: builder, lane, parallelism

**Clump**:
One **Worker**'s unit of work: one or more tickets built in one **Workspace** and closed by one PR, recorded as one entry of a **Run file**.
_Avoid_: batch, group, cluster

**Slice**:
One sub-issue of a spec, sized by `/to-tickets` for one **Worker**. A spec with more than one slice builds them on its **Integration branch**.
_Avoid_: sub-ticket, subtask

**Anchor**:
The oldest unblocked `ready-for-agent` ticket or clear spec parent, or the one `--anchor` names, that `drain` builds next.
_Avoid_: seed, lead ticket

**Bundle**:
The **Anchor** plus the ready tickets chosen to build with it: one **Worker**, one **Workspace**, one PR that closes every one, one review wave. A headless session picks them after reading the queue; `drain` groups nothing by directory or closure. Each **Slice** of a spec is a bundle of one, and so is the spec's finish.
_Avoid_: batch

**Tier**:
How much process a ticket's build gets, set at dispatch by its `documentation` label: light (label present; the worker pushes to the default branch, no PR, no reviewer) or heavy (no label; TDD, one review wave and the fix round, PR). A worker may raise light to heavy, never the reverse.
_Avoid_: lane (that is auto-ship vs code), mode, level

**Drain board**:
The local page that lists every active repo with its ready and triage counts, its drain, and what that drain handed to Chris: one row and one status per repo, decided by the server. It reads `drain`'s own record, never a worker.
_Avoid_: dashboard

**Wake**:
A worker's report reaching an idle controller as the controller's next turn, as the worker's own return value. A controller inside a tool call is not woken; the report waits for the call to return.
_Avoid_: notification, ping, callback

**PR up**:
A **Worker**'s final report, `PR up: <pr url>` and its fields, saying its PR is open and its review and fix round are done.

**Live-session guard**:
The refusal in `merge-cleanup` to remove a workspace while the run file shows its worker still working (a clump unsettled, no **PR up** recorded), or a run file cannot be read.
_Avoid_: safety check, lock

**Reap**:
`merge-cleanup --reap`: tearing down every workspace of one repo whose ticket landed and whose worker is gone, without anyone naming a branch. A lost controller's leftovers, not a merge's tail.
_Avoid_: sweep (that is every repo under a root), clean up, garbage collect

**Integration branch**:
`spec-<n>`, the branch a spec run with more than one slice builds its spec on: cut from `origin/<default>` when `drain` starts the spec run. Its slices branch from it and merge into it with no review wave; the default branch is merged in, never rebased; one review and one fix round run on it; one integration PR takes it to the default branch, closing every slice and the spec (ADR 0006).
_Avoid_: feature branch, spec branch, staging branch

**Closing test**:
The one end-to-end test a spec's closing check adds in the target repo. It runs once and its passing run is recorded on the spec; it does not stay as a spec-numbered file.
_Avoid_: spec test, seam test, acceptance test

**Run file**:
One JSON file holding a **Run**'s whole state (`drain` keeps one per **Bundle**): who controls it, and per **Clump** its tickets, **Workspace**, subagent and landing. What a resumed **Controller** reads instead of its own context.
_Avoid_: progress file, state file, log

**Sweep**:
One pass of the audit driver over one repo: the audits it plans and runs, collected under one run folder with an index page. Never called a **Run**.
_Avoid_: run, scan, batch

**Stored sweep**:
A finished **Sweep** copied outside the cache that prunes run folders: the only form of a sweep that outlives it.
_Avoid_: archive, saved run, cached sweep

**Multi-repo index**:
The one page a `multi` pass writes, linking every repo's **Stored sweep** and **Audit record**.
_Avoid_: progress page, run page, summary page

**Audit record**:
The GitHub issue a `multi` sweep opens in the swept repo, labelled with its triage label, holding every finding and every fact about the sweep as text (body, then ordered comments past GitHub's length limit). One per repo per sweep, and only when the sweep found something or an audit failed. Its stored sweep records the issue number; closing it, which `/all-audits triage` does, frees that stored sweep for deletion.
_Avoid_: report (one audit's HTML), manifest (one audit run's answer), finding (one row inside a record)

**Mechanism**:
The code, hook, test, scheduled job, or reliably triggered skill step that carries out a stated rule. A skill step counts only when something invokes that skill on the rule's occasion (a slash command the flow runs, a calling skill, a hook); a rule whose only carrier is someone remembering has none.
_Avoid_: enforcement, backing, guard (a guard is one kind of mechanism)

**Backend**:
Which CLI runs the work: `claude` or `agy`. A **Second opinion** is not a backend of a sweep: it runs beside Claude's.
_Avoid_: engine, provider

**Host session**:
The one interactive session per repo and **Backend** that hosts `drain`'s background **Worker**s.
_Avoid_: host pane, drain host, wrapper session

**Stop hold**:
The record `drain --stop` leaves for one repo, or for all: while it is there no `drain` starts on it, until `drain --resume` lifts it on Chris's word. `drain/CONTRACT.md` § A held stop.
_Avoid_: pause, drain hold (the drain board's rate-limit pause), merge hold

**Second opinion**:
Every selected audit run a second time on `agy`, its report and status shown beside Claude's on the sweep index. It never fails the **Sweep**: the failed list, the exit status and the sweep numbers read Claude alone.
_Avoid_: agy sweep, shadow run, backup audit

**Re-review**:
One model family's answer to the other family's latest note on the same findings (an audit, its verification, or an earlier re-review), kept in `docs/research/` and organized by that note's claims, decisions and omissions. Chris decides each further round. Unlike a **Second opinion**, it answers a note, not an audit.
_Avoid_: rebuttal, back-and-forth, cross-check
