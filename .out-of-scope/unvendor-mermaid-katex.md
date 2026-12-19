# Taking the vendored mermaid and KaTeX bundles out of git

`visual-teach/assets/` keeps its committed copies of `mermaid.min.js`,
`katex.min.js`, `katex.min.css` and the KaTeX fonts.

## Why this is out of scope

A Gemini fresh-eyes review on 2026-12-15 counted 4.3 MB of third-party bundles
in git. Measured the same day:

- **The history cost is small.** Each file has one version, ever. Together
  they take about 1.3 MB of agent-skills' 23 MB pack. The 4.3 MB is their
  uncompressed size.
- **They are required.** Pages open as `file://` and must render offline.
  `assets/mermaid.js` loads the copy beside it and falls back to the CDN
  (`02d96de4`, and visual-teach 446da48). visual-teach ADR 0001 copies assets
  into each workspace.

The real disk cost is elsewhere: copies in worktrees, `.scratch/` and
visual-teach's gitignored `.adoption-harness/` (6.0 GB). That is a cleanup
matter, not a reason to drop the tracked copies.

Revisit if offline rendering stops being required.

## Prior requests

- #2893 — "Reevaluate committing 4.3 MB of vendored mermaid/katex bundles in git" (closed 2026-12-15, Chris)
