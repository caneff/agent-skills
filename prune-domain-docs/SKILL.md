---
name: prune-domain-docs
description: Hand-run grill that prunes a repo's GLOSSARY.md and ADRs; the user rules on every cut.
disable-model-invocation: true
---

Call the Skill tool twice, for "grilling" and "domain-modeling".

Then grill the user through this repo's glossary (`GLOSSARY.md`, or every one
`GLOSSARY-MAP.md` points at) and every `docs/adr/` directory. The user rules on
every cut: each proposed cut, rewrite or new entry is a grilling question, and
your recommended answer is the change. Edit nothing until the last round is
answered, then apply all the rulings as one change. That order replaces
domain-modeling's inline glossary update.

## Glossary

Read every entry and check it against the current code. Propose:

- **Cut implementation detail**: paths, flags, numbers, and lists that another
  file owns.
- **Cut general programming terms** (the test is in
  `domain-modeling/GLOSSARY-FORMAT.md` § Rules).
- **Cut stale facts and retired terms.**
- **Collapse** a recurring phrase into its one term.
- **Define** a word that recurs undefined.
- **Break a tie** between two candidate terms by counting uses in the code;
  recommend the one the code uses, and show both counts.

Detail removed from an entry moves to the file that owns it. Where no file
holds it yet, the question for that cut says which file takes it, or that it is
dropped.

## ADRs

Read each ADR against the current code before judging it. Propose:

- **Delete** one that fails the three-part bar
  (`domain-modeling/SKILL.md` § Offer ADRs sparingly).
- **Replace** one the code has moved past, by the rule in
  `domain-modeling/ADR-FORMAT.md` § When a decision changes.
- **Reword** a survivor to glossary terms. Run this after the glossary rulings,
  so it uses the terms that survived them.

## Citations

In the same change, repoint every file that cites a changed or removed
glossary entry or a deleted or replaced ADR. Search tracked and hidden files
for the term, the ADR's number and its filename. A dated record, such as
`docs/research/`, keeps what it said.

## Done

Done when every glossary entry and every ADR has been read, each proposed
change has a ruling, and a search finds no live citation of anything removed.
Report what was cut, what was kept against your recommendation, and where
moved detail went.
