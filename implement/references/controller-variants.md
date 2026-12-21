## Controller variants

Every brief says `--controller subagent`, on `claude` and on `agy`; its `--run`
id says who reads you. This file is where a question, a job record and "PR up"
go; the rest of `implement/SKILL.md` applies.

**A `--run` id that starts `drain-` is a `drain`'s, and you have no
controller**: the host session that spawned you rules on nothing. Where this
paragraph and the next differ, this one holds. Send nothing: no question, no
job notice, and the "PR up" report is your final message and no further. The
run ends when the PR is up (heavy tier) or the ticket has landed (light tier)
and you go idle, and `drain` waits for exactly that. A question you would have
put to a controller you decide yourself when a revert undoes the choice: take
the option you would recommend, list it under Decisions made, and finish
through the PR. A bug that does not reproduce or is already fixed is a PR too,
holding the test or the research note that shows it. A step that was denied,
needs Chris's go-ahead or cannot run now stays undone, never reached another
way. When the ticket asks for that step (an acceptance criterion, a gate Chris
looks at), put no PR up, even when drain's prompt asks for one: it merges a PR
unattended and the ticket closes with the step undone. Commit what you have,
say in one line what blocks it, and go idle; `drain` reads that as a failed
build, after one resume prompt (`drain/CONTRACT.md`), and hands it to Chris.
When the ticket does not ask for it, name it under Decisions made and put the
PR up. The `SubagentStop` hook (`subagent-stop-hold.py`) sends a heavy worker
back once when it stops with nothing running, no open PR and a ticket open
(#2220). `drain` reads `Seam run at:`, or `Seam deferred at:` when the run
exited 75, from the PR body (`pr.md` § The PR), since the "PR up" report
reaches no one. A slice that ran no suite (a repo whose CI runs the seam,
`slice.md` § A slice) carries neither.

**With any other `--run` id your controller is whoever spawned you, and takes
no message** (`implement-dispatch --subagent`, #2381, #2905: you are a
background subagent of the session that typed `/implement <n>`, and your
workspace is the worktree you started in, on the branch the brief's first step
switches to). Resolve nothing and send nothing: no `SendMessage`, no job
notice. To ask, end your turn with the question as your final message; the
controller resumes you with the answer. When the work is done your final
message is the "PR up" block (`pr.md` § The PR). On `agy` (`invoke_subagent`
with `TypeName: "self"`, `Workspace: "share"`, `Model: <model>`), also call
`send_message` with `Recipient` set to the caller's `conversationId` for every
question and for the final `"PR up"` block before ending your turn — text
outside `send_message` is not delivered to the caller. The brief carries `--run
<run-id>`, so before your suite run you declare it under that run with
`runfile.py job` (`implement/SKILL.md` § Control), and `--done` after it. If
`runfile.py` refuses, end your turn with the refusal and the job's core count,
and launch when the controller resumes you.

**Whoever spawned a subagent worker forwards its stray reports** (#3001). A
reviewer or other nested subagent the worker started reports to the spawner,
not the worker, when it stopped once with a background shell of its own still
live (`docs/research/2026-12-16-nested-agent-report-routing.md`). A report
from an agent you did not start yourself that names a worker's ticket is that
worker's: `SendMessage` it whole to the worker's agent id matching that ticket (on
`agy`, `send_message` with `Recipient: <conversationId>`)
(`python3 ~/.agents/skills/implement-spec/runfile.py resume` lists every
unsettled worker with its tickets and agent id; for one run, `runfile.py show
<run-id>` lists only that run's). When the subagent worker itself gets that
early empty or `is waiting on its own background work` notice while the report
file is still absent, it does not declare `NO REPORT RECEIVED`: once any other
axes finish, it ends its turn with a final line starting `Blocked:` (for
example, `Blocked: waiting for stray <axis> review report to be forwarded.`) so
`subagent-stop-hold.py` lets it pause until the spawner resumes it with the
forwarded report.
