# agy cross-repo cruft findings, checked (2026-12-15)

agy (Antigravity) swept the puzzle and stream repos and reported four kinds of
cruft. This note records its findings, what a check of each repo confirmed, and
Chris's rulings. Follow-up tickets are listed at the end.

## agy's findings, reworded

1. **Test-selection layers.** Four repos pick which tests run instead of running
   them all: grid-hunts (Pants used only for selection), sudokupad-scripts (about
   40 lines of `AGENTS.md` plus the 512-line `live/README.md` on when checks
   run), penpa-edit (an expected-file gate comparing commit author dates) and the
   stream rig (a live gate for scene switch, crops and the sync script). agy's
   fix: run the full parallel suite on every PR and delete the selection layers.
2. **Rulings kept as inline "(Chris, date)" prose**, which turns `AGENTS.md` and
   `GLOSSARY.md` into history logs. The stream rig has 2 ADRs and dozens of
   rulings; grid-hunts' glossary still describes the archived gridfind.
3. **Stale premises.** penpa-edit's upstream has not moved since early June, so
   the nightly upstream merge has never had anything to merge. grid-hunts' hunt
   protocol no longer matches how hunts are run: about 215 untested scripts sit
   in `docs/research/`, and two U-Bahn results were withdrawn.
   `twitch-rules-scroller` is now a whole stream rig.
4. **Duplicated tools.** HAR replay is built in both sudokupad-scripts and
   sudokupad-render; Penpa link building exists as 3 scratch scripts; clue
   encodings are written in both grid-hunts and sudoku-kit.

## What a check confirmed

| Claim | Evidence |
|---|---|
| grid-hunts selects with Pants | `pants.toml`, `docs/pants.md`; `.github/workflows/ci.yml` installs Pants for "the narrowed run's selection" |
| sudokupad-scripts live docs | `live/README.md` is 512 lines; `AGENTS.md` is 126 lines in total (the 40-line count was not checked) |
| penpa-edit expected-file gate | `.github/scripts/expected-gate.mjs` exists, run by `ci.yml` on every PR |
| penpa-edit upstream dormant | `upstream/master` tip is 2026-06-02 `34e3fe97` "typo fix in line", already an ancestor of `HEAD` |
| grid-hunts glossary names gridfind | `GLOSSARY.md` "finder rule": promoted to "a gridfind layer"; gridfind was archived 2026-10-12 |
| untested scripts in grid-hunts research | 213 `.py` files under `docs/research/` |
| U-Bahn results withdrawn | `docs/research/2026-12-05-ubahn-parity-mirror/README.md`, "Exact hunts of 2026-12-08 and 2026-12-09: withdrawn" |
| stream rig ADRs vs rulings | `docs/adr/` holds 0001 and 0002; "Chris" appears on 25 lines of `AGENTS.md` and 15 of `GLOSSARY.md` (1,098 lines together) |
| HAR replay twice | `sudokupad-scripts/live/cache.mjs` (Playwright `routeFromHAR`) and `sudokupad-render/src/sudokupad_render/har_store.js` |

Not checked: the 3 Penpa link scratch scripts, and the clue encodings
duplicated between grid-hunts and sudoku-kit.

## Corrections to agy's findings

- **CI is local here.** `flow/claude/WORKFLOW.md` § CI: a repo's merge gate is
  the command under `## End-to-end seam` in its `AGENTS.md`, not GitHub Actions,
  because the Actions budget ran out. "The full suite on every PR" therefore
  means making the seam command run the full suite, not adding workflow runs.
- **The premise has not been measured.** Each selection layer was presumably
  added because the full suite was slow or flaky under load (the stream rig's
  open #1765, "Tests outside the diff fail under box load at merge time", is one
  sign). Each repo's ticket times a full parallel run first.
- **The stream rig's live gate is not like the others.** `live-switch-gate.mjs`
  drives real OBS on Chris's screen, so running it on every PR costs his
  machine, not just minutes.
- **penpa-edit's expected-file gate is not a selection layer.** It is an
  approval gate: a PR may change a recording's expected file only when its
  ticket listed that recording first. It does not serve the upstream merge.
  penpa-edit's selection layer is `npm run test:live:changed` in its seam. The
  upstream-only piece is `.github/scripts/expected-unchanged.mjs`.

## Rulings (Chris, 2026-12-15)

1. Save this note and file one ticket per repo.
2. Delete penpa-edit's upstream merge machinery.
3. sudokupad-render's `har_store.js` becomes the one HAR replay; the
   sudokupad-scripts live checks import it, a cross-repo dependency Chris
   approved.

## Tickets

- chinstrap45/penpa-edit#815: delete the nightly upstream-merge machinery (ruling 2)
- chinstrap45/penpa-edit#816: time the full live suite; drop `test:live:changed` if it fits
- chinstrap45/sudokupad-scripts#1679: full live suite in the seam; rulings to ADRs
- chinstrap45/sudokupad-scripts#1680: import HAR replay from sudokupad-render (ruling 3)
- caneff/twitch-rules-scroller#1781: test selection, rulings to ADRs, repo name
- caneff/grid-hunts: comments on #211 (Pants selection), #213 (research scripts) and #1 (hunt protocol, stale gridfind glossary entry) instead of new tickets
