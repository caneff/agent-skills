# Lens: driven (opt-in)

Runs only when the argument is `driven`. It is the one lens that opens a
browser, so `lens-rules.md` rules 2 and 3 are lifted for it and no others:
edit nothing in the repo, and run only what the steps below name. `extra.lens`
is `driven`; every finding's bucket is `observed`.

## Drive through the repo's own live layer

Add no second browser harness: no new Playwright script, no new dependency, no
ad-hoc page. Read the repo's `AGENTS.md` for how its live layer opens the
shipped product, and use that.

| Repo | Live layer to use |
| --- | --- |
| sudokupad-scripts | `live/` helpers or `npm run look` (`live/README.md`); never a hand-rolled page |
| penpa-edit | `live/*.live.mjs` helpers (`useBrowser`, `settle`) over the solve page |
| sudokumaker-custom-constraints | the recorded-app probes (`SM_LIVE=1`, `app-solve.mjs`), in the local session |
| twitch-rules-scroller | not verified: see below |

**Cannot be driven unattended.** When the product needs a login, a live rig or
a person (twitch-rules-scroller needs OBS; whether it can run without OBS is
not verified), do not guess and do not touch the live rig. Report
`cannot drive <repo>: <why>` as the headline, write a findings log with no
rows, and stop for that repo. That is a result, not a failure.

## Procedure

1. Load the shipped page or script at a **1366x768** viewport.
2. **Enumerate** the controls the product adds: buttons, links, inputs,
   toggles, menu items, anything with a click or key handler. Record the list
   (selector, visible label) before touching any of them. A control found
   later is added to the list and activated too.
3. **Activate each** by click, then by keyboard (Tab to it, Enter or Space).
   After each, compare what changed: the DOM, state the product exposes, a
   dialog or a toast.
4. Between activations, reset to a fresh load when a control changes state
   the next one depends on.

## What to record

One category slug each:

- `dead-control`: activating it changes nothing observable.
- `overlap`: two visible elements' boxes intersect where neither contains the
  other by design.
- `off-viewport`: a control or part of one lies outside 1366x768 and cannot be
  scrolled to.
- `console-error`: an error or uncaught exception logged during an activation.
- `slow-response`: the visible response took longer than **500 ms**. State the
  threshold and the measured time.
- `keyboard-unreachable`: Tab never reaches the control, or Enter/Space on it
  does nothing a click does.
- `focus-trap`: Tab or Shift+Tab cannot leave an element or a dialog, and
  Escape does not release it.

## Every finding reports only what was observed

- `extra.did`: the exact action ("clicked Undo at 1366x768 after drawing one
  line").
- `extra.saw`: the exact result: the console line verbatim, the measured time,
  the two boxes, or "no DOM or state change".
- `extra.evidence`: one screenshot path (a string) under the run's output
  folder, when the finding is visual; a console line is `saw` itself.
- `file` and `line`: the shipped file the product loads for the control (the
  userscript, or the page's entry file) and line 1. The lens reads no code, so
  it never searches the source for a finer line; the findings schema requires
  both fields, and this is what fills them.

Never infer. "Probably dead" and "might overlap" are not findings; a control
whose effect the harness could not observe goes in the "not covered" line.
End with what was not covered: controls not reached, states not set up, and
why.
