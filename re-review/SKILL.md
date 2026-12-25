---
name: re-review
description: Answer the other model family's latest research note on the same findings, and save the answer as the next note. Use when Chris pastes "Read ~/.agents/skills/re-review/SKILL.md, then re-review <note path>", says "re-review" about a note, or says "start a re-review" in the session that holds an audit's findings, or runs "/re-review status" (or a bare "/re-review") to see where each loop stands.
disable-model-invocation: true
---

# Re-review

One model family answers the other's latest note. Chris carries the paste line
between the two CLIs; this skill fixes what each side does. The term is in
`GLOSSARY.md`. Not a **Second opinion** (that answers an audit, not a note).

## Rounds and handovers

A loop is a chain of notes linked by `Answers:`. A note's **round** is its
place in the loop: the first note is round 1, the note answering it round 2,
and so on. A note with a `## Ruled <date>` section (§ Rulings) ends its loop;
a note answering a ruled note is round 1 of a new loop, so count rounds from
the note after the nearest ruled one.

To count a note's round, walk back: read its own `Answers:` line, open that
note, and repeat until a note has no `Answers:` line or is the note that was
ruled. The round is the number of notes visited, counting the
note you began at and the loop's first note, but not the ruled note.

Every note's first paragraph also carries a bare line `Family: claude` or
`Family: gemini` (the model family that wrote it, no backticks), beside its
`Answers:` line. A note with no `Family:` line has an unknown family: ask
Chris which family wrote it before you go on, and never guess.

Every handover (§ Start a re-review step 3, § Finish) prints these, in order:
a line naming the round of the note handed over and the CLI the other family
runs in (`claude` for Claude Code, `agy` for Gemini), then the note's
absolute path, then the paste line carrying the same round:

```
Round 3 · paste into agy ↓
Read ~/.agents/skills/re-review/SKILL.md, then re-review <absolute note path> (round 3)
```

## Start a re-review

Triggered by "start a re-review", in the session that holds the audit's
findings. It writes the loop's first note and reviews nothing; the stop for a
note written by your own model family (§ Before you start) does not apply to
it.

1. Save the findings (from chat, a `.scratch/` report or an HTML report) as
   `docs/research/<date>-<topic>.md`, with no `Answers:` line and a `Family:`
   line. Keep every finding, its evidence and any ruling; do not summarize
   them away.
2. Commit the note. It auto-ships (`flow/claude/rules/research-notes.md`).
3. Print only the handover, round 1 (`re-review/SKILL.md` § Rounds and handovers).
   Never print the note's body (§ Finish).

## Status

Triggered by `/re-review status` or a bare `/re-review` with no path. It
reviews nothing and writes nothing. List every unruled loop in
`docs/research/`, newest first by its latest note, one line each: topic, round,
latest note, the model family that wrote it (`Family:` line, else `unknown`),
and whose turn it is. Find the loops from the repo root:

```
rg -l '^Family: ' docs/research                       # notes written under this skill
rg -l '^Answers: docs/research/' docs/research        # the answering notes
rg -l '^## Ruled [0-9]{4}-[0-9]{2}-[0-9]{2}' docs/research   # the ruled notes
```

A loop starts at a note with a `Family:` line and no `Answers:` line, or at a
note answering a ruled note. Follow `Answers:` forward as in § Before you
start to its latest note; the loop is open unless that note is ruled (a ruled
note in the middle ended its loop, and the note after it began another). Turn:
the other family when the latest note is round 1; Chris (a ruling, or another
round) when it is an answer, since he decides after every answer. Then print
the newest loop's handover (§ Rounds and handovers) for its latest note. If a
search errors (exit 2), fix it before you trust an empty list; with no open
loop, say so.

## Before you start

The note must be a file under `docs/research/`. Findings that exist only in
chat or a report: the session that holds them saves them first
(§ Start a re-review), then the loop starts from that file.

Every note in the loop opens, in its first paragraph, with a bare line
`Answers: docs/research/<note>.md` (no backticks or bold). Start at the note
you were given and follow `Answers:` forward, from the repo root of the note's
repo (`cd` there; the paste line's path is absolute):

```
rg -l '^Answers: docs/research/<note>\.md$' docs/research
```

The note found is the next; repeat until none answers. Two notes answering the
same one: take the later one and say so. If the search errors (exit 2), fix
the command before you trust an empty result. A note with no `Answers:` line
is the loop's first note, so an older note from before this skill existed may
have a newer answer with no link: check `ls -t docs/research` for a note on
the same topic, and ask Chris when unsure.

Then, in this order, before any review: say which latest note you took, which
is the note to re-review and not the one in the paste line; count its round
(§ Rounds and handovers) and compare it with the paste line's `(round <k>)`,
stopping on a mismatch to tell Chris the paste is stale, naming both rounds;
and check its `Family:` line, stopping with the same message when your own
model family wrote it. A paste line with no `(round <k>)` predates this
check: say the round you counted and go on.

## Do the re-review

Read the note, then check each claim yourself against the repo and tickets:
`file:line`, `gh issue view`, a probe. Do not take the note's own evidence as
proof. Write `docs/research/<date>-<topic>-rereview[-N].md` (`-N` for the
second round and on), opening with `Answers: docs/research/<note>.md` and
your `Family:` line, in three sections:

- **A. Factual claims** the note makes.
- **B. Decisions**, in the answered note's own numbering (a recommendation, a
  ruling, a `wontfix`).
- **C. What was missed**: findings, costs or cheaper fixes the note left out.

Each item is `AGREE` or `DISAGREE` with `file:line` evidence. A `DISAGREE`
carries an alternative, not only an objection.

## Finish

Commit the note (it auto-ships: `flow/claude/rules/research-notes.md`). Then
print only:

1. the handover of § Rounds and handovers, `<k>` being the round of the note
   you just wrote, with an optional focus sentence after the paste line;
2. after it, the AGREE and DISAGREE counts per section (A, B, C).

Never print the note's body, and write no `.scratch/` prompt file: `agy` cuts a
long message silently (`fresh-eyes/SKILL.md`). Then ask Chris whether another
round runs. That is his call after every answer. The next re-review is the
verification, so no `fresh-eyes/VERIFY.md` pass runs in the loop.

## Rulings

When Chris rules on items, write them into a `## Ruled <date>` section of the
note ruled on, and commit it. Filing tickets from the rulings is a separate
step.
