# One run of the visual-pick step (#2232), 2026-12-03

The check for `all-audits/harness/GRILLING.md` § Picture the visual picks.

- **Finding:** chinstrap45/penpa-edit#630, a long title overlaps the top bar's
  controls.
- **Throwaway copy:** a clone of penpa-edit at `687ab5aa` in a session
  temporary directory, deleted after the pictures.
- **Live layer:** the repo's `live/page.mjs` (`openSolvePage`, `setTheme`).
  Both shots: 1100x720, the title `Long rules (lorem ipsum)` by `Placeholder`,
  a two-deep trial, themes light and dark.
- **Mock:** the heading's width stops short of the first control and the title
  ends in an ellipsis. The ticket also names wrapping and a line of its own.
- **Measured:** before, the heading ends at x=449 and Undo starts at x=324;
  after, the heading ends at x=312.
- **What the picture shows:** the ellipsis clears the overlap, and leaves only
  "Long rules (…" of the title.
- **Ruling:** none taken in this run.

![#630 before and after, light and dark](630-before-after.png)
