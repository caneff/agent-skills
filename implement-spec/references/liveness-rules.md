# The liveness rules: ranked sources and job records

`implement-spec/SKILL.md` § The loop steps 8 and 9 send you here, as do its Run
state and Liveness sections: read this when a controller waits,
wakes with nothing to do, reads a stop alert or handles a worker's parallel job.

## Liveness

How a controller knows its workers are alive, in rank order. The measurements
behind the ranking, and what each source costs when it is read the other way:
[`liveness.md`](liveness.md).

1. **The wake is primary.** A worker's `SendMessage` reaches an idle
   controller as its next turn, about a second after the send (#778). Nothing
   replaces it, and nothing below is read as a report that has not arrived.
2. **The stop alert is a hint.** It means *read this pane*, and never that a
   worker is stuck: it fires on benign causes too, which the
   reference names. So a
   controller reads the pane the alert names and rules from what that pane
   says; it never parks a clump, holds a slot or calls a worker stalled on
   the alert alone.
3. **The backstop is a bounded sweep.** `python3 implement-spec/loop.py sweep
   --run <run-id>` probes each live slot once through `herdr
   agent get` — no retry, no wait, one call per slot and none for a landed
   clump. Run it when the controller wakes for any reason and has **nothing
   else to do**. It is **never a timer** and never a blocking call: the wake
   is the primary path, and a controller sitting in a blocking call while
   workers are out cannot hear any of them.

   Bounded is **one deadline for the whole sweep**, not one per probe — a
   per-probe bound composes, and five hung panes at ten seconds each is
   fifty seconds deaf, which is the same deafness by another route. Each
   probe gets what is left of it, and a slot the deadline did not reach is
   `unswept`: nobody asked, it is read on the next wake, and it is never
   confused with a pane that answered.

   A **vanished** pane — herdr has no agent by that name — is the sweep's own
   verdict, distinct from an `idle` one, and it is the only failure nothing
   else in the lane can find (#778). What the sweep cannot see is the
   opposite shape: a pane that is present and busy reads `working` whatever
   it is busy with, so a worker spinning on no-op calls passes every signal
   the sweep has (#925). The sweep answers whether there is still a pane and
   what herdr says it is doing — never whether the work is progressing.

   A finished pane — `done`, or `idle` once someone has focused it — on an
   unsettled clump with no "PR up" on record is **`stalled`**, distinct from
   `idle`. Its turn ended with no "PR up", so it either stopped mid-lane or
   is waiting on your answer to a question; the line says to read the pane,
   and the pane says which. A pane that shows no question is a worker
   that stopped mid-lane: send it one `continue` message naming the step it
   was on, and say so in the status line. A clump that reads `stalled` again
   with no new commit on its branch since that message parks (cause 3's
   shape: it will not reach CLEAN on its own). One exception (#2088): a
   live background shell under the pane's session makes it
   **`waiting on a job`**, and the line names the job. That is a healthy worker
   waiting for its wake. The run
   file's `running` job record stands in only when the process probe could
   not run; a record the probe contradicts reads `stalled`. The record is
   the run file's `pr_up` (`run-file.md` § The PR-up record); with
   it, the sweep prints herdr's own word.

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
