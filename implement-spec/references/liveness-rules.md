# The liveness rules: ranked sources and job records

`implement-spec/SKILL.md` § The loop steps 8 and 9 send you here, as do its Run
state and Liveness sections: read this when a controller waits,
wakes with nothing to do or handles a worker's parallel job.

## Liveness

How a controller knows its workers are alive, in rank order. Every worker is a
subagent (ADR 0011), so there is no pane to probe.

1. **The wake is primary.** A worker's return reaches an idle controller as its
   next turn (#778). Nothing replaces it, and nothing below is read as a report
   that has not arrived.
2. **The `SubagentStop` hold is a backstop.** A worker that stops mid-lane, with
   no open PR and a ticket open, is sent back once by
   `flow/claude/hooks/subagent-stop-hold.py`. It never parks a clump, holds a
   slot or calls a worker stalled on its own.
3. **The run file is the record.** After a compaction or `claude --resume`,
   `runfile.py resume <run-id>` lists every unsettled worker with its agent id,
   and `SendMessage` to each id continues it from its last commit. A clump
   whose agent cannot be reached is reconciled by hand as a vanished worker
   (`run-file.md`; `rulings.md` § Parking and escalation). The record of a
   "PR up" is the run file's `pr_up` (`run-file.md` § The PR-up record).

**A worker declares its job size.** A worker that launches a parallel job
writes its own record, naming the job's **core count**, before it launches,
and `--done` when it ends
(`implement/SKILL.md` § Control, #1339). `runfile.py clump` records `none`
when it registers the clump, because a worker starts with nothing out and a
record that waited for its "PR up" idled every free slot for the hour before
it (#1311). That default would charge a later job nothing, so a worker
declares a job past one core before it launches it. Writing the record
itself removes the controller's turn from the send-to-record interval
(#1339); a tick that has already loaded the run file when the write lands
still dispatches on what it read, and the next tick holds the slots. The
worker's
`job: <k> cores` message is a notice. The controller's own `runfile.py job` is
the fallback, for a worker whose write was refused (its clump not yet
registered, or the lock timed out) and who is waiting on the reply: record the
job on arrival of that message, reply, and the worker launches. A clump with
**no** record at all (a file from before jobs existed) is still refused:
silence is not zero. Whoever writes it, the record is on the clump
— `runfile.py job <run-id> --clump <n> --cores <k>`, or `--none`, or
`--done` once the job has finished — and `loop.py dispatch --run <run-id>`
reads the charge from **that record**, never from its own argv or
`--in-flight`: a declaration that lived in one command line is a hold a
restart cannot recover, and a resumed controller then
dispatches into a slot the job is still using.

The charge is arithmetic, so "heavy" needs no threshold: a slot is one core's
worth of machine until a worker says otherwise, and the cores past the job's
own slot come off the free ones — a 2-core job holds one further slot, an
8-core job holds seven, which on a run of three slots is every slot there is.
A live clump with **no record at all** is not charged zero; the dispatch
refuses it by name and says which worker to record. The line the reader
prints — which clump declared what, and what is left — goes in the
controller's **status line** while any declaration is outstanding; so does
the `peak:` line `loop.py dispatch` prints on every dispatch tick.
