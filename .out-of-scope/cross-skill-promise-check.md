# A check that a skill's promise about another skill's step is kept

This repo has no test that flags a skill promising what another skill's step
will do when the target file never does it.

## Why this is out of scope

The mechanical half is already checked. A `§ <Heading>` cross-reference must
resolve to a real heading: `tests/check-section-references.py`.

The other half asks whether the prose under that heading does what the citing
skill says it does. That is reading, not matching. The one instance shows why:
`audit-instructions/SKILL.md` said a sweep lands each CHECK as its own ticket,
while `all-audits/harness/GRILLING.md` merged findings and never used the word
CHECK. A grep for the promised noun misses a paraphrase and passes a mention
that says the opposite.

That judgment is the correctness review's job, and the review of #2433 did it:
finding C1 is how the instance was found. One incident does not earn a new rule
or a new review-brief item.

Revisit if a second instance gets past review.

## Prior requests

- #2520 — "Check that a skill's promise about another skill's step is held there" (closed 2026-12-15, Chris)
