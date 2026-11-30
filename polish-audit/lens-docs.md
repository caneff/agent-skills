# Lens: docs

Read `lens-rules.md` first; its rules bind this lens. `extra.lens` is
`docs`.

Read: the agent docs (`AGENTS.md`, `CLAUDE.md`), the glossary, the research
folder against its own placement rule, and the ignore file itself.

Look for these, one category slug each:

- `stale-ignore-entry`: an ignore-file entry naming code that is gone, or two
  entries that restate one ruling.
- `dead-reference`: a link, path, section or issue the doc names that does
  not resolve.
- `rule-stated-twice`: one rule in two places, so an edit to one leaves the
  other.
- `doc-contradicts-code`: a doc line that contradicts shipped code. Rule 8 of
  `lens-rules.md` applies: both sides go to the controller as a decision for
  Chris.
- `misplaced-research`: a file in the research folder its own placement rule
  says belongs elsewhere.
- `always-on-movable`: a line in an always-on doc that could sit behind a
  pointer without a reader missing it.
