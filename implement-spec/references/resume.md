# Resuming a run

`implement-spec/SKILL.md` § The loop step 1: take this path, never
`runfile.py start`, when the run's file exists.

Run `runfile.py resume`, and then **one message per live, unsettled worker**
— its `re-announce` lines and only those, which you send yourself. For
each line run `resolve-controller <agent>` (the line's **herdr agent
name**, the durable key and not an address) and `SendMessage` to the
session name it prints:

```
Your controller is now <controller> — before every send, resolve that name with `resolve-controller` and send your questions and finish notice to what it prints. Run <run-id>, clump <tickets>, workspace <workspace>.
```

`<controller>` is the `controller` field `resume` prints, your **herdr
agent name** and never your session name, which the next restart
invalidates (#923). Write it bare: the worker's alert hook reads the
name after `Your controller is now ` as a run of letters, digits, `-`
and `_`, so backticks or quotes around it hide the re-pointing.
Resolve immediately before each send and never write a resolved
address into the run file. A worker whose name does not resolve, or
whose send fails, is **not reached**: send it nothing more, name it in
your report, go on to the next line, and reconcile or re-dispatch
it by hand as a vanished one. A landed or closed clump's worker gets no
message however its agent looks; a vanished one gets none either, and is
reconciled or re-dispatched by hand.
