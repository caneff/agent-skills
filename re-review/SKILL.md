---
name: re-review
description: Answer the other model family's latest research note on the same findings, and save the answer as the next note. Use when Chris pastes "Read ~/.agents/skills/re-review/SKILL.md, then re-review <note path>", or says "re-review" about a note.
disable-model-invocation: true
---

# Re-review

One model family answers the other's latest note. Chris carries the paste line
between the two CLIs; this skill fixes what each side does. The term is in
`GLOSSARY.md`. Not a **Second opinion** (that answers an audit, not a note).

## Before you start

The note must be a file under `docs/research/`. Findings that exist only in
chat: the session that holds them saves them as a `docs/research/` note first,
then the loop starts from that file.

Every note in the loop opens, in its first paragraph, with
`Answers: docs/research/<note>.md`. Start at the note you were given and
follow `Answers:` forward: a note whose `Answers:` line names the current one
is the next, so the latest note is the one nothing answers. Find the next with
`rg -l '^Answers: docs/research/<name>' docs/research`. Re-review that latest
note, not the one in the paste line. A note with no `Answers:` line is the
loop's first note.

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
