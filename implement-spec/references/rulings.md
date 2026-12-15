# Holds, parks and rulings

`implement-spec/SKILL.md` sends you here before you waive or request a hold,
park a clump, escalate, rule on a worker's question or friction, or act on a
ruling that changes the spec.

## Waiving a hold

Dispatch holds a ticket for one reason by default: an open blocker. A ruling
by Chris or the parent controller may waive it, per ticket (#2364). Record it
before you dispatch; a ruling that lives only in your context is lost at a
restart:

```
python3 implement-spec/runfile.py waive <run-id> --ticket <n> --hold open-blocker --reason <text>
```

- `open-blocker`: put the `blocked` ticket into the candidates file as
  `implement-spec/SKILL.md` § The loop step 2 adds one. `implement-dispatch
  --run <run-id>` dispatches it despite its open
  blockers, and puts the reason in the worker's brief. A slice branches from
  `origin/spec-<n>`, which holds none of an unlanded blocker's work, so the
  reason has to say what to build on. A blocker that cannot be *read* still
  refuses.

There is no command to withdraw a waiver.

Never waive on your own judgment: a hold you think is wrong goes to whoever
rules.

## Holding a clump on a shared file

A shared file holds nothing by default. Chris or the parent controller may
still rule that one named ticket waits while its clump overlaps a live
workspace or an earlier pick; record it before you dispatch:

```
python3 implement-spec/runfile.py hold <run-id> --ticket <n> --reason <text>
```

A hold request on any ticket of a clump holds the clump, since it is one
worker over one set of files. It binds the clump that carries it when that
clump would go out after the other: a requested clump that widest-first picks
before an overlapping one still goes out, and the other goes past it. To
keep a clump apart from a named live worker, request the hold on the later
ticket. `loop.py dispatch` then prints
`held      #<n>  by #<holder> ...  over <paths>: <reason>` for it and picks the
next clump; with no overlap the clump dispatches. There is no command to
withdraw a hold request.

## Parking and escalation

**Three park causes, and no others.** A clump parks when:

1. a question only **Chris** can answer arises;
2. a **lane-mandated step the harness refuses** blocks it;
3. a worker **cannot get its PR to CLEAN**.

A **vanished** worker is none of the three: it is re-dispatched by
`implement-spec/references/run-file.md` § Resume, item 3.

Everything else is a **controller ruling** — the controller decides it, states
the assumption it decided under, and the run goes on. A park is a comment on
the ticket saying which of the three it is and what it is waiting on, plus a
label swap to `ready-for-human`. What each cause cost on #781, and why a
fourth one is not added quietly:
[`parking.md`](parking.md).

A park, and any friction the controller hit on the way to it, is also a line
in the friction log
(`implement-spec/SKILL.md` § The friction log), not a ticket.

A parked clump **keeps its workspace**, and its include closure stays **out of
the frontier** while it is parked: releasing either invites a second worker
into the same files, which is the collision
`implement-spec/SKILL.md` § The loop step 5 exists to
prevent. **Two consecutive parks with no landing between them stop the run** —
a run that has stopped landing has stopped working, and the next thing it
does is send the closing report
(`implement-spec/references/finish.md` § The closing report) rather than
dispatch again.

**Escalation.** The controller's escalation list lives in
[`GLOSSARY.md`](../../GLOSSARY.md)'s Controller entry. Two of its shapes are
this
run's to recognise: *the spec is silent on something the user needs*, which is
a gap and not a change to a ruling, and *a lane-mandated step the harness
refuses*, the one escalation where the controller **structurally** cannot
act.

**A bounded probe before escalating.** A controller **may commission a bounded
probe** from a worker before it escalates — a named, small, time-boxed
measurement whose shape it states, so an abstract question reaches Chris as a
table instead of three options in the dark
([`parking.md`](parking.md) § The bounded probe).

## Before a controller rules

Two clauses, each a ruling that went wrong on #781. The evidence behind each:
[`parking.md`](parking.md). A friction point met while
ruling goes to the friction log
(`implement-spec/SKILL.md` § The friction log), not to a
new ticket.

1. A ruling about **runtime behaviour** is checked against **the thing that
   ships**, not a proxy. A headless bundle, a unit harness or a build artifact
   is a proxy, and green on one is not green in the app.
2. A ruling about a **tool's behaviour** cites the **tool's source**, not its
   help text. Help text compresses; a conjunction reads as a disjunction and
   the ticket filed from it is wrong.

## After a ruled spec change

A ruling that changes what the spec says leaves slices cut from the old text on
the frontier. In this order, dispatching no further slice until the last step:

1. Keep the merged code. A slice is merged when a PR merged into `spec-<n>`
   carries its `Closes #<slice>` line (`gh pr list --repo <owner/name> --base
   spec-<n> --state merged
   --json body`); a failed
   lookup stops here. It stays open for the integration PR to close, and what
   the ruling makes wrong in it is work for the new slices.
2. Close every other open slice, its worker stopped first, with a comment
   pointing at the ruling: `gh issue close <slice> --repo <owner/name> --reason
   "not planned" --comment "Superseded by the ruled spec change: <url of the
   ruling>"`.
3. Edit the spec so its body says what was ruled.
4. Re-run `/to-tickets <n>` from the code as it stands on `origin/spec-<n>`,
   or on `origin/<default>` when the spec has none, naming the ruling: its
   step 1 slices an already-sliced spec only then.
