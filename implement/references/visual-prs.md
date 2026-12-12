# Visual PRs

A **visual PR** is one whose diff changes what a user script shows: its DOM,
CSS, icons, dialogs, or the strings it renders. The worker reads § The worker's
shots; the controller reads § The merge-time screenshot (#1903).

## The worker's shots

**A PR that fixes a visible bug** takes a shot on the base before the one on
the PR's head (#2439). Build the base (`origin/<default>`, or `origin/spec-<p>`
on a slice) in a scratch worktree under `.scratch/`, never by reverting files
in this one. Load it in the page the script runs on (§ The merge-time
screenshot names which), and **drive the interaction the bug needs before each
shot**: the clicks, typing or state that make the bug show. An idle page shows
neither the bug nor the fix. Drive the head the same way, at the same viewport
and theme. The base shot must show the bug: one that does not means you have
not found it, so go back to the diagnosis before you shoot the head.

## The merge-time screenshot

A green suite has merged a visual regression at
least three times (a toolbar icon rendered as a solid square, a misplaced
checkbox, inconsistent dialog buttons), because no test reads the page. A
PR whose diff changes what a user script shows (its DOM, CSS, icons,
dialogs, or the strings it renders) gets a real-page screenshot before the
merge, and the merge waits for it. Load the PR's head in the page the
script runs on: the repo's own live-page harness when its `AGENTS.md`
names one, else the built script injected with `shot-scraper
--javascript`. `shot-scraper` the changed surface, then open the image and
judge it, per
`~/.agents/skills/flow/claude/VISUAL-INSPECTION.md` § Judging visual work;
a green log is not that check. **One shot per theme** (#2086): a repo whose
`AGENTS.md` declares more than one theme (a dark theme, a theme switch),
with how to switch each, gets the shot in every declared theme, each
judged on its own; a surface that reads in light can vanish in dark
(penpa-edit #496's grey coordinate labels on a canvas that stays white).
Switch the way the repo says, and confirm each image is in its theme
before naming it (a key set after the page loaded can leave a second
light shot). The status line names the themes shot (`themes shot: light,
dark`). A declared theme with no stated switch, or one whose shot fails,
is `theme not shot: <theme>: <why>` in the status line and handed to
Chris before the merge, never dropped silently. A repo that declares no
theme gets one shot and says `themes: none declared`. A regression (a
blank or solid icon, a misplaced control, a control that differs from its
siblings) blocks the merge and goes to the worker with the image's path.
A page the controller cannot load even so, because it needs a login, is
said in the status line as `screenshot not taken: <why>` and handed to
Chris before the merge, never skipped silently. A PR that changes nothing
a user sees says `no visual change` in the same line. The seam-rerun skip
(`implement/SKILL.md` § The merge step 3) never skips the screenshot.

**A bug fix** drives the interaction before this shot too, the one § The
worker's shots describes.
