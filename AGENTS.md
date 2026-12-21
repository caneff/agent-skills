## Agent skills

### Issue tracker

Issues tracked in GitHub Issues via the `gh` CLI; external PRs are not a triage surface. See `docs/agents/issue-tracker.md`.

### Triage labels

Six canonical roles, all mapped to their default label strings (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `backlog`, `wontfix`). See `docs/agents/triage-labels.md`.

### Include closure

- **Directive**: `python imports`
- **Paths**: relative to the including file
- **Generator**: none — nothing here is generated; the closure is the importers a change reaches.

Grammar, and the `sys.path` inserts it reads: `implement-spec/references/closure.md`.

### Skill frontmatter

`disable-model-invocation: true` means **not auto-invocable**: the skill runs
when someone types its command, never off model inference. It is the norm
here, not an exception — most `SKILL.md` files carry it — so it says nothing
about whether a skill is live.

A **parked** skill is marked two ways and only these two: a `Parked: ` prefix
on its `description:`, and a `> **Parked**` banner under the frontmatter
saying what is retired and what will revive it. Both are prose. Unparking
removes both and touches no frontmatter key.

Anything claiming to detect parked state matches exactly the parked files and
no live skill; that property is the test. Treating the frontmatter key as a
marker would flag most live skills.

### Recurring defect classes

Three shapes have each been caught more than four times here since
2026-09-14, every one in code written to prevent the thing it failed at.
Check for them by name — a worker before reporting done, a review axis as
part of its brief:

1. **An absent or malformed answer read as a benign one.** Could this
   success have been produced by the thing not running at all?
2. **A stated fallback with no mechanism behind it.** A rule is not shipped
   until something can carry it out.
3. **A test that passes for a reason other than the one it claims.** When a
   mutation goes red, read the message and confirm it is your assertion.

The shapes, the checks and every instance: `docs/agents/defect-classes.md`.

### Section references

A `§ <Heading>` cross-reference in Markdown is checked by
`tests/check-section-references.py`. The grammar: `docs/agents/section-references.md`.

### `agy` headless CLI

Before fetching Antigravity's headless docs, or writing code that starts `agy`, read
`docs/research/agy-headless-cli-reference.md`.

### Domain docs

Single-context: one `GLOSSARY.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`.

## End-to-end seam

- **Seam**: `bash tests/all.sh`
- **Narrowed**: `bash tests/all.sh --changed origin/main` — the suites under every top-level directory the diff touches, everything under `tests/` (but a Markdown-only diff in directories with no suites keeps only the `# all.sh: prose-check` suites), the single suites elsewhere that reach a changed file by the edges `tests/suite-edges.py` finds, and every suite marked `# all.sh: repo-wide`; `tests/all.sh`'s header states when it widens to the full seam
- **Blind to**: anything a human reads rather than a test asserts: whether a model follows a skill's prose, whether a present `SKILL.md` instruction is also unambiguous, and the harness behaviours around them (a hook denying a step, a worker spinning on no-op tool calls, a pane closing before a question is answered, #925)
- **Deploy**: `python3 tests/ratchet_ticket.py`, which keeps the standing ratchet ticket open (`docs/agents/ratchet.md`)

The gate runs the repo's shell and Python suites. The grammar and its reader: `implement-spec/references/closing-ticket.md`.
