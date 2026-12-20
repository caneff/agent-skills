---
name: re-review
description: Answer the other model family's latest research note on the same findings, and save the answer as the next note. Use when Chris pastes "Read ~/.agents/skills/re-review/SKILL.md, then re-review <note path>", says "re-review" about a note, or says "start a re-review" in the session that holds an audit's findings.
disable-model-invocation: true
---

# Re-review

One model family answers the other's latest note. Chris carries the paste line
between the two CLIs; this skill fixes what each side does. The term is in
`GLOSSARY.md`. Not a **Second opinion** (that answers an audit, not a note).

## Start a re-review

Triggered by "start a re-review", in the session that holds the audit's
findings. It writes the loop's first note and reviews nothing; the "latest
note was written by your own model family" stop under § Before you start does
not apply to it.

1. Save the findings (from chat, a `.scratch/` report or an HTML report) as
   `docs/research/<date>-<topic>.md`, with no `Answers:` line. Keep every
   finding, its evidence and any ruling; do not summarize them away.
2. Commit the note (it auto-ships: `flow/claude/rules/research-notes.md`).
3. Print only the note's absolute path and one paste line for the other
   session:
   `Read ~/.agents/skills/re-review/SKILL.md, then re-review <absolute note path>`
   Never print the note's body (§ Finish).

## Before you start

The note must be a file under `docs/research/`. Findings that exist only in
chat: the session that holds them saves them as a `docs/research/` note first,
then the loop starts from that file.

Every note in the loop opens, in its first paragraph, with a bare line
`Answers: docs/research/<note>.md` (no backticks or bold). Start at the note
you were given and follow `Answers:` forward, from the repo root of the note's
repo (`cd` there; the paste line's path is absolute):

```
rg -l '^Answers: docs/research/<note>\.md$' docs/research
```

The note found is the next; repeat until none answers. Re-review that latest
note, not the one in the paste line, and say which note you took. Two notes
answering the same one: take the later one and say so. If the search errors
(exit 2), fix the command before you trust an empty result. A note with no
`Answers:` line is the loop's first note, so an older note from before this
skill existed may have a newer answer with no link: check `ls -t
docs/research` for a note on the same topic, and ask Chris when unsure. If the
latest note was written by your own model family, stop and tell Chris: the
paste line is stale.

## Do the re-review

Read the note, then check each claim yourself against the repo and tickets:
`file:line`, `gh issue view`, a probe. Do not take the note's own evidence as
proof. Write `docs/research/<date>-<topic>-rereview[-N].md` (`-N` for the
second round and on), opening with `Answers: docs/research/<note>.md`, in
three sections:

- **A. Factual claims** the note makes.
- **B. Decisions**, in the answered note's own numbering (a recommendation, a
  ruling, a `wontfix`).
- **C. What was missed**: findings, costs or cheaper fixes the note left out.

Each item is `AGREE` or `DISAGREE` with `file:line` evidence. A `DISAGREE`
carries an alternative, not only an objection.

## Finish

Commit the note (it auto-ships: `flow/claude/rules/research-notes.md`). Then
print only:

1. the note's absolute path;
2. the AGREE and DISAGREE counts per section (A, B, C);
3. one paste line for the other session:
   `Read ~/.agents/skills/re-review/SKILL.md, then re-review <absolute note path>`
   with an optional focus sentence after it.

Never print the note's body, and write no `.scratch/` prompt file: `agy` cuts a
long message silently (`fresh-eyes/SKILL.md`). Then ask Chris whether another
round runs. That is his call after every answer. The next re-review is the
verification, so no `fresh-eyes/VERIFY.md` pass runs in the loop.

## Rulings

When Chris rules on items, write them into a `## Ruled <date>` section of the
note ruled on, and commit it. Filing tickets from the rulings is a separate
step.
