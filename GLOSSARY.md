# Agent skills

The skills, rules, and lane mechanics Chris's agents run under. One context; the terms below are the ones the `/implement` lane and its dispatch contract turn on.

## Language

**Dispatcher**:
The session on the primary checkout's default branch that runs `implement-dispatch` to claim a ticket, then starts the worker as a background subagent with the prompt it printed; it stays that worker's controller, and after a restart `claude --resume` and `runfile.py resume` re-attach it to every unsettled worker.
_Avoid_: coordinator, driver, parent session

**Worker**:
A background subagent (`claude` or `agy`, chosen by **Backend**) of its controller session that builds one ticket or clump inside its **Workspace**, from dispatch until the ticket lands on the default branch. Every worker is one (ADR 0011); it reports by returning to its controller and is recorded in a **Run file**.
_Avoid_: agent (ambiguous), task, builder

**Protected branch**:
A repo's default branch, and its prod branch when its `AGENTS.md` declares
one: rewriting either is a history rewrite (`flow/claude/WORKFLOW.md` §
Undoable or not).

**Workspace**:
The isolation worktree Claude Code makes for a worker, `<repo>/.claude/worktrees/agent-<id>`, holding exactly one worker; its branch, `implement-<n>`, is made by the worker's first step.
_Avoid_: pane, worktree (when the subagent is meant too)

**Brief**:
The single prefilled prompt a worker receives at start, `/implement <n>... --tier light|heavy --controller subagent --run <run-id>` — every ticket of the clump, lowest first — plus `--chris-merges` when one of them is a `ready-for-human` ticket; the skill supplies everything else.
_Avoid_: prompt, instructions, task description

**Controller**:
The session a worker reports to: the one that started it as a background subagent. The worker's brief names it as `subagent` and its report arrives as the worker's own return value, so no address is looked up and none ages out with a restart. It rules on the worker's questions, merges the worker's PR and runs `merge-cleanup` on a repo Chris owns (a `ready-for-human` ticket's merge, and a one-way PR's, goes to Chris instead), and escalates to Chris only six things: a spec-ruling change, a new dependency, an irreversible deletion, a repo Chris does not own, a spec gap (the spec is silent on something the user needs), and a lane-mandated step the harness refuses. The last is the one escalation where the controller structurally cannot act.
Everything else it rules on itself, against `implement-spec/references/rulings.md` § Before a controller rules.
_Avoid_: coordinator, driver, parent session, owner

**Run**:
One controller session driving N workers, each a subagent in its own workspace prepared by `implement-dispatch`, until its queue is empty or it stops. A spec run (`/implement-spec`) is the only kind; `drain` works unrelated tickets serially and is no run.
_Avoid_: burn (retired), batch, session

**Slot**:
One live worker a run may hold. `--slots` caps a run's slots; the dispatch caps bound the sum across every run on the machine, counted from the run files' unsettled clumps (a repo's worker cap) or the live agents that are not idle or done (the session cap, whichever count is larger).
_Avoid_: builder, lane, parallelism

**Family**:
Retired with the grouping code (spec #1634, ruling 1): `closure.py` no longer computes connected components. Prose that says "family" means the clumps that share one hot file.
_Avoid_: component (the graph term), cluster

**Clump**:
One slice's slot in a run: `closure.py` makes each candidate its own clump in every mode. One worker, one workspace, one PR; a ticket-list clump from an older run file may still hold several tickets.
_Avoid_: batch, group, cluster

**Anchor**:
The oldest unblocked `ready-for-agent` ticket or clear spec parent (or the one `--anchor` names), which `drain` (`drain/drain.py`) builds first. A one-turn session adds the other ready tickets it would naturally fix in the same PR, and `drain` starts the bundle through `implement-dispatch`.
_Avoid_: seed, lead ticket

**Bundle**:
The anchor plus the tickets the agent chose to fix with it, at most `--bundle-max` (8): one agent, one worktree, one PR that closes every one, one review wave. A one-turn session chooses it after reading the queue; `drain` groups nothing by directory or closure. A spec parent is a bundle of its own: the spec and all its slices, built by one spec run. Unlike a clump, which is one slice's slot in a spec run.
_Avoid_: clump (a spec run's term), batch

**Tier**:
How much process a ticket's build gets, set at dispatch by its `documentation` label: light (label present; the worker pushes to the default branch, no PR, no reviewer) or heavy (no label; TDD, one review wave and the fix round, PR). A worker may raise light to heavy, never the reverse.
_Avoid_: lane (that is auto-ship vs code), mode, level

**Front end**:
Where Chris watches and works with sessions: `herdr`. Not where dispatch happens. The drain board is a second, read-mostly view of drains and queues, not a front end for workers.
_Avoid_: dashboard, viewer, rail

**Drain board**:
The local page (`drain-board/`, opened by `/drain-board`) that lists every active repo with its ready and triage counts, its drain and what that drain handed to Chris. It reads drain's own record (job folder and progress file), never worker panes.
A repo is one row with one **status**: `running`, `stalled` (its stated deadline passed, or no line for 30 minutes when it stated none), `failed`, `queued` (waiting in Drain all for memory), `finished`, `idle` (no drain in three days) or `unknown` (job-run did not answer; it may be running, so Drain stays hidden). The server decides the status; the page only draws it.
_Avoid_: dashboard

**Wake**:
A worker's report reaching an idle controller as the controller's next turn, as the worker's own return value. A controller inside a tool call is not woken; the report waits for the call to return.
_Avoid_: notification, ping, callback

**Live-session guard**:
The refusal in `merge-cleanup` to remove a workspace while the run file shows its worker still working (a clump unsettled, no "PR up" recorded), or a run file cannot be read.
_Avoid_: safety check, lock

**Reap**:
`merge-cleanup --reap`: tearing down every workspace of one repo whose ticket landed and whose worker is gone, without anyone naming a branch. A lost controller's leftovers, not a merge's tail.
_Avoid_: sweep (that is every repo under a root), clean up, garbage collect

**Integration branch**:
`spec-<n>`, the branch a spec run with more than one slice builds its spec on: cut from `origin/<default>` by `implement-dispatch --spec <n> --branch-only` when the session starts the spec run. Its slices branch from it and merge into it with no review wave; the default branch is merged in, never rebased; one review and one fix round run on it; one integration PR takes it to the default branch, closing every slice and the spec (ADR 0006).
_Avoid_: feature branch, spec branch, staging branch

**Closing test**:
The one end-to-end test a spec's closing check adds in the target repo (for example `spec_<n>_closing.test.*`). It runs once and its passing run is recorded on the spec; it does not stay as a spec-numbered file. The generated closing-check section (`_after_it_passes` in `implement-spec/closing_ticket.py`) says what becomes of its checks.
_Avoid_: spec test, seam test, acceptance test

**Run file**:
One JSON file per run at `~/.cache/spec-run/<run-id>.json` holding that run's whole state: run id, slot budget, controller, and per clump its tickets, workspace, subagent id and squash sha. What a resumed controller reads instead of its own context.
_Avoid_: progress file, state file, log

**Sweep**:
One pass of `all-audits/driver.py` over one repo: the audits it plans and runs, collected under one run folder with an `index.html`. A `multi` pass is one sweep per repo, each from a fresh worktree of that repo's default branch, read from its `origin/HEAD` (`all-audits/SKILL.md` § Multi-repo). The glossary reserves **Run** for a spec run, so a sweep is never called a run.
_Avoid_: run, scan, batch

**Stored sweep**:
A finished sweep copied to `~/.local/share/all-audits/<repo>/<sweep-id>/` (its `collection/` and `logs/`), outside the cache that prunes run folders after three days. The only form of a sweep that outlives the cache.
_Avoid_: archive, saved run, cached sweep

**Multi-repo index**:
The one page a `multi` pass writes, at `~/.local/share/all-audits/multi/<sweep-id>/index.html`, linking every repo's stored sweep and audit record. When it is written and opened: `all-audits/SKILL.md` § Multi-repo.
_Avoid_: progress page, run page, summary page

**Audit record**:
The GitHub issue a `multi` sweep opens in the swept repo, labelled with its triage label, holding every finding and every fact about the sweep as text (body, then ordered comments past GitHub's length limit). One per repo per sweep, and only when the sweep found something or an audit failed. Its stored sweep keeps the issue number in `audit-record.json`; closing it, which `/all-audits triage` does, frees that stored sweep for deletion.
_Avoid_: report (one audit's HTML), manifest (one audit run's answer), finding (one row inside a record)

**Mechanism**:
The code, hook, test, scheduled job, or reliably triggered skill step that carries out a stated rule. A skill step counts only when something invokes that skill on the rule's occasion (a slash command the flow runs, a calling skill, a hook); a rule whose only carrier is someone remembering has none.
_Avoid_: enforcement, backing, guard (a guard is one kind of mechanism)

**Backend**:
Which CLI runs the work: `claude` or `agy`, picked by `--backend` or by the caller (`all-audits`, `implement-dispatch`, `drain`). A second opinion is not a backend of a sweep: it runs beside Claude's.
_Avoid_: engine, provider

**Host session**:
The one per-repo interactive session (`<repo-short>-host` on `claude`, `<repo-short>-host-agy` on `agy`) that hosts `drain`'s background subagent **Worker**s for its **Backend**.
_Avoid_: host pane, drain host, wrapper session

**Second opinion**:
Every selected audit run a second time on `agy` by `driver.py sweep --second-opinion`, in a pool of its own, its report and status shown beside Claude's on the sweep index. It never fails the sweep: the failed list, the exit status and the sweep numbers read Claude alone. Where it runs and what it spends: `all-audits/SKILL.md` § Run.
_Avoid_: agy sweep, shadow run, backup audit

**Re-review**:
One model family's answer to the other family's latest note on the same findings (an audit, its verification, or an earlier re-review), kept in `docs/research/` and organized by that note's claims, decisions and omissions. Chris decides each further round. Unlike a **Second opinion**, it answers a note, not an audit.
_Avoid_: rebuttal, back-and-forth, cross-check
