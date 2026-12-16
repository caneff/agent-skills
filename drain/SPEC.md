# A spec parent

The contract's spec-parent rule, read when a spec anchors a bundle or a stopped drain left one
in progress (`drain/CONTRACT.md`).

A **spec parent** is a bundle of its own (#1477). The frontier's `spec` bucket holds the parents
`implement-dispatch --spec` accepts (`ready-for-agent`, not claimed, not blocked), so only they
anchor: a spec without the ready label, or one a session already runs, leaves its slices
unbuilt, as a slice never is built as a lone ticket. `drain` hands it to the host session with
no chooser, since the spec's slices are its bundle: it runs `implement-dispatch --spec <n>
--branch-only` (the integration branch), claims the spec under the claim lock, makes its
`spec-<n>` workspace, and types the host session `/implement-spec <n> --slots 5 --controller
"drain"`, after `implement-dispatch --await-slot --spec <n>` returns, so the spec-run and box
caps hold as for a dispatched run (#2152). This is a stopgap (#2865, ruling 4). A spec with no
unblocked slice on the frontier (none at all, or every one blocked, a blocker in another repo
included) never anchors: it is a `passed over:` line naming its blocked slices and their
blockers, since its run would open with nothing to build and end idle with no PR (#1974). So
does a spec with any open slice labelled `ready-for-human` or `needs-info`, blocked or not and
with or without `ready-for-agent` (`--anchor` on it included). A `ready-for-human` slice's PR
needs Chris's merge and `drain` has no controller session to hand it to, so the run would idle
and be handed to Chris as a failed build (#2006). A `needs-info` slice is never dispatched, so
the run's integration PR would close it unbuilt (#2333). Either is a `passed over: #<spec> slice
#<n> is <label>` line (`slices #<n>, #<m> are <label>` for several, the two labels joined by `;
`). Waiting on Chris would hold the serial queue on a person. A spec with a blocked slice that
waits on a slice of another spec, merged into that spec's `spec-<m>` branch and not yet on main,
anchors only after spec #<m>:
#<m> is anchored first when it is startable, else the spec is a `passed over:` line naming #<m>
and its branch, since nothing else lands that blocker (#2166). When nothing else is startable, a
`waiting:` line names each spec whose slices are ready but which `drain` cannot start. The spec
run is the worker: the host session, workspace and branch `spec-<n>`, and it drives its slices
itself (`implement-spec/SKILL.md`). Its stop is the integration PR up and the host session idle,
and the wait differs in two ways: the half-hour idle grace does not run while a slice worker is
`working` or idle beside live work in its workspace, the one resume also prompts each idle slice
worker with no PR (#2350), the wall clock is twelve hours (`SPEC_WALL_CLOCK_SECONDS`), and the
PR must close the spec and may close any number of its slices (a ticket whose parent is the
spec), with no `--bundle-max` cap, since the spec's size is its own. A failed spec run is handed
to Chris with the spec, its claimed slices and every pane of the slices closed; the host session
stays up. A spec with one slice has no integration branch and no `spec-<n>` PR: its run lands
the slice itself, and `drain` reports the spec as landed with no PR, its own PR check never
having run. A spec run is waited on with the slices it claims, and a spec closed with no PR is
recorded with them, each counted toward `--max`; a slice still claimed when its spec closes is a
failed build, handed to Chris with its pane closed (#2302). `--anchor` on a spec that waits on
an upstream spec is refused, and a wanted anchor whose dispatch exits 75 or is lost stops the
drain rather than building another ticket (#2301).

A drain that stops mid-spec (a failed GitHub call, herdr down, a kill) leaves the spec
`in-progress` with its `drain anchor:` note and its `spec-<n>` workspace and run file
kept, and no pane; the next drain takes it up first (#2131). A resumed spec whose
kept workspace has no run (the host session gone or idle, no slice working, no PR) is not a gone
worker: drain types the host session (started first when it is gone) the spec run's brief with
`-- Resumed run:` on its end, which tells the run to reopen its run file (`runfile.py resume`), and
waits for it as for any run. That hand-over is the one try the resume gets: if it fails, it stops
the drain (the bundle stays resumable, and counts toward no handoff), and a restarted run that then
ends with no PR is handed over as any failed build is.
