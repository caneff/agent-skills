# Holds and rulings

Read before you waive a hold, rule on a worker's question, or act on a ruling
that changes a spec.

## Waiving a hold

A ruling by Chris may send a ticket out past its open blocker (#2364), never
your own judgment. Record it before you dispatch:

```
python3 ~/.agents/skills/implement-spec/runfile.py waive <run-id> --ticket <n> --hold open-blocker --reason <text>
```

`implement-dispatch --run <run-id>` then dispatches the ticket and puts the
reason in the worker's brief. The branch holds none of the blocker's work, so
the reason has to say what to build on. A blocker that cannot be *read* still
refuses, and no command withdraws a waiver.

## Before a controller rules

A controller escalates only six things to Chris, and rules on everything else
itself:

- a spec-ruling change;
- a new dependency;
- an irreversible deletion;
- a repo Chris does not own;
- a spec gap: the spec is silent on something the user needs;
- a lane-mandated step the harness refuses, the one case where the controller
  cannot act at all.

Two checks before it rules:

1. A ruling about **runtime behaviour** is checked against **the thing that
   ships**. A headless bundle, a unit harness or a build artifact is a proxy,
   and green on one is not green in the app (#367).
2. A ruling about a **tool's behaviour** cites the **tool's source**, not its
   help text, which compresses: a conjunction reads as a disjunction (#875).

An abstract question can go to Chris as a table: commission one small,
time-boxed measurement from a worker first.

## After a ruled spec change

A ruling that changes what the spec says leaves slices cut from the old text on
the frontier. Stop the drain working the spec, then in this order:

1. Keep the merged code. A slice is merged when a PR merged into `spec-<n>`
   carries its `Closes #<slice>` line (`gh pr list --repo <owner/name> --base
   spec-<n> --state merged --json body`); a failed lookup stops here. It stays
   open for the integration PR to close, and what the ruling makes wrong in it
   is work for the new slices.
2. Close every other open slice, its worker stopped first, with a comment
   pointing at the ruling: `gh issue close <slice> --repo <owner/name> --reason
   "not planned" --comment "Superseded by the ruled spec change: <url of the
   ruling>"`.
3. Edit the spec so its body says what was ruled.
4. Re-run `/to-tickets <n>` from the code as it stands on `origin/spec-<n>`,
   or on `origin/<default>` when the spec has none, naming the ruling: its
   step 1 slices an already-sliced spec only then.
