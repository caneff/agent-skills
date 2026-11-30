# Lens: what users read

Read `lens-rules.md` first; its rules bind this lens. `extra.lens` is
`users-read`.

Read: the README, every page of the site, each published file's metadata
header (a userscript's `==UserScript==` block, a page's `<head>`), and the
visible strings in the code (dialog labels, tooltips, notices, error text).

Look for these, one category slug each:

- `described-several-ways`: one thing named or explained in more than one way.
- `text-vs-code`: text that no longer matches what the code does.
- `mixed-wording`: mixed spelling, capitalisation or terms for one thing.
- `missing-metadata`: a page or file with no favicon, description or link
  preview where its siblings have one.
- `link-kind-mismatch`: links that go to different kinds of places for
  sibling items (one to a repo, one to a page, one to nothing).
- `unused-css`: a rule no markup or script reaches.
- `accessibility-basic`: a control with no label, an image with no alt text,
  text below readable contrast, a control a keyboard cannot reach (read from
  the markup; the driven lens observes it).
