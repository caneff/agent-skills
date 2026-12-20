# Resuming a run

`implement-spec/SKILL.md` § The loop step 1: take this path, never
`runfile.py start`, when the run's file exists.

Run `claude --resume` in the controller's tab if the session is gone, then
`runfile.py resume`. It lists every unsettled worker, each a subagent with its
agent id: `SendMessage` to each id continues it from its last commit
(the resume bullet of `implement-spec/references/subagent-slice.md`). A worker
carries `--controller subagent` and resolves no address, so nothing is
re-announced and nothing is written into the run file. A worker `SendMessage`
cannot reach is **not reached**: send it nothing more, name it in your report,
go on to the next line, and reconcile or re-dispatch it by hand as a vanished
one. A landed or closed clump's worker gets no message however its agent
looks; a vanished one gets none either, and is reconciled or re-dispatched by
hand.
