# Driving the product: the repo's own live layer

The lenses that open a browser ([`lens-driven.md`](lens-driven.md),
[`lens-designer.md`](lens-designer.md)) drive the product through what this
file names, and through nothing else.

Add no second browser harness: no new dependency, no page opened outside the
repo's helpers. Read the repo's `AGENTS.md` for how its live layer opens the
shipped product, and use that. A throwaway script that only calls those
helpers is using the layer; it lives in the run's output folder, never in the
repo.

| Repo | Live layer to use | A fresh install (designer) | The repo's own states (designer) |
| --- | --- | --- | --- |
| sudokupad-scripts | `live/` helpers or `npm run look` (`live/README.md`); never a hand-rolled page | `openWith` (`live/session.mjs`) with the script's file name, `mode: 'document-idle'` and no settings planted. Not `npm run look`, and not a script's own fixtures: both run setup steps (`ready` in `live/scripts.mjs`) a new user never does. Pictures with `pictureOf` (that repo's `live/README.md` has the picture options), except a state it resets first, such as a selection, a hover or an open note: that one with the harness page's own `screenshot()`. A puzzle of your own (rules, a size) comes from `puzzleData` and `puzzleIdFor` (`live/puzzles.mjs`), not `openPuzzleId`, which turns tools on. The homepage is `site/index.html`, opened as `live/site-slideshow.live.mjs` does; the Logic Masters scripts run on the synthetic pages of `live/logic-masters-*/` | before Start Puzzle; each SudokuPad tool selected; a puzzle with no rules and one with long rules; SudokuPad's settings open; the solved dialog; a reload with work saved |
| penpa-edit | `live/*.live.mjs` helpers (`useBrowser`, `settle`) over the solve page | `openPenpa` (`live/page.mjs`) with `solve: true`, `served: true` and `welcome: true`, no cookies or storage; drop `welcome` for a later visit. Its comment says what each option does. A loading state is photographed from its `setup`, and a link that may never finish loading needs a `ready` of its own (`() => document.readyState === 'complete'`). The homepage is the README and the site's bare address | the first visit and a later one; no puzzle in the link; each card closed, moved and pinned; a wrong answer; solved; a reload with work saved |
| sudokumaker-custom-constraints | the recorded-app probes (`SM_LIVE=1`, `app-solve.mjs`), in the local session | `withApp` and `openLink` (`examples/_shared/app-session.mjs`) on the example's shipped link, with `pinSettings: false`: by default `openLink` changes the solver's settings first | the constraint just added with nothing set; its settings open; a setting it refuses; a board that breaks it; a solve running |
| twitch-rules-scroller | not verified: see below | not verified | not verified |

sudokupad-scripts' `openSitePage` and `openFresh`
(chinstrap45/sudokupad-scripts#1533) have not landed yet: until they do, compose
a fresh install and the homepage from `openWith` as its row says. Once they
land, its row names them instead.

**Cannot be driven unattended.** When the product needs a login, a live rig or
a person (twitch-rules-scroller needs OBS; whether it can run without OBS is
not verified), do not guess and do not touch the live rig. Report
`cannot drive <repo>: <why>` as the headline, write a findings log with no
rows, and stop for that repo. That is a result, not a failure.
