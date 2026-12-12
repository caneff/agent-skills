# Visual PRs

A **visual PR** is one whose diff changes what a user script shows: its DOM,
CSS, icons, dialogs, or the strings it renders. The worker reads § The worker's
shots and § Shots on the PR; the controller reads § The merge-time screenshot
(#1903).

## The worker's shots

Every visual PR gets a **before** shot (the base) and an **after** shot (the
PR's head) of each changed surface, one per declared theme as § The merge-time
screenshot counts them. A surface the base does not have gets no before shot,
said in the PR body.

**A PR that fixes a visible bug** takes a shot on the base before the one on
the PR's head (#2439). Build the base (`origin/<default>`, or `origin/spec-<p>`
on a slice) in a scratch worktree under `.scratch/`, never by reverting files
in this one. Load it in the page the script runs on (§ The merge-time
screenshot names which), and **drive the interaction the bug needs before each
shot**: the clicks, typing or state that make the bug show. An idle page shows
neither the bug nor the fix. Drive the head the same way, at the same viewport
and theme. The base shot must show the bug: one that does not means you have
not found it, so go back to the diagnosis before you shoot the head.

## Shots on the PR

The PR keeps its own evidence, hosted in its own repo and nowhere else
(#2440): `gh` uploads no image to a PR body, and no outside image host is
used. A shot is committed, linked by that commit's sha, and removed in the next
commit, so the squash merge never carries it to the default branch. The link
keeps serving after the merge and the branch's deletion
(`docs/research/2026-12-12-sha-pinned-pr-shot-links.md`).

**A shot linked from a public repo's PR is public, and stays so.** Look at each
image before you commit it: a signed-in name, a token, a private tab or
someone's chat keeps it out.

On a repo that is not Chris's (`implement/SKILL.md` § Someone else's repo),
commit none. Keep the files in `~/.cache/agent-reviews/<repo>/pr-shots-<n>/`,
outside the workspace, write `shots not taken: not Chris's repo, files at
<that path>` in the body's Shots section, and send the controller that line.

Do this after the fix round and the merge of the base, and before the
`implement/SKILL.md` § Review step 3 suite run, so that run covers the tip you
report:

```
mkdir -p pr-shots/<n>    # <n> the lowest ticket; files: before-<surface>-<theme>.png, after-…
git add pr-shots/<n> && git commit -m "pr-shots: add for #<n>"
git rev-parse HEAD       # <shots sha>, the one every link names
git rm -r -q pr-shots/<n> && git commit -m "pr-shots: remove for #<n>" -m "Closes #<n>"
```

The second commit is the branch's last, so it carries one `Closes #<n>` line
per ticket. Never rebase or amend past `<shots sha>`: a commit that leaves the
PR's history takes its images with it. Shots retaken after a later fix get the
same two commits and the new sha in the body.

The PR body's **Shots** section holds, per surface and theme, the interaction
driven and the two images:

```
![before](https://github.com/<owner>/<repo>/blob/<shots sha>/pr-shots/<n>/before-<surface>-<theme>.png?raw=true)
![after](https://github.com/<owner>/<repo>/blob/<shots sha>/pr-shots/<n>/after-<surface>-<theme>.png?raw=true)
```

A shot you cannot take (a page behind a login) is a `shots not taken: <why>`
line in that section, never silence.

## The merge-time screenshot

A green suite has merged a visual regression at least three times (a toolbar
icon rendered as a solid square, a misplaced checkbox, inconsistent dialog
buttons), because no test reads the page. A visual PR gets a real-page
screenshot before the merge, and the merge waits for it. Load the PR's head in
the page the script runs on: the repo's own live-page harness when its
`AGENTS.md` names one, else the built script injected with
`shot-scraper --javascript`. `shot-scraper` the changed surface, then open the
image and judge it, per
`~/.agents/skills/flow/claude/VISUAL-INSPECTION.md` § Judging visual work;
a green log is not that check. **One shot per theme** (#2086): a repo whose
`AGENTS.md` declares more than one theme (a dark theme, a theme
switch), with how to switch each, gets the shot in every declared theme, each
judged on its own; a surface that reads in light can vanish in dark (penpa-edit
#496's grey coordinate labels on a canvas that stays white). Switch the way the
repo says, and confirm each image is in its theme before naming it (a key set
after the page loaded can leave a second light shot). The status line names the
themes shot (`themes shot: light, dark`). A declared theme with no stated
switch, or one whose shot fails, is `theme not shot: <theme>: <why>` in the
status line and handed to Chris before the merge, never dropped silently. A
repo that declares no theme gets one shot and says `themes: none declared`. A
regression (a blank or solid icon, a misplaced control, a control that differs
from its siblings) blocks the merge and goes to the worker with the image's
path. A page the controller cannot load even so, because it needs a login, is
said in the status line as `screenshot not taken: <why>` and handed to Chris
before the merge, never skipped silently. A PR that changes nothing a user sees
says `no visual change` in the same line. The seam-rerun skip
(`implement/SKILL.md` § The merge step 3) never skips the screenshot.

**A bug fix** drives the interaction before this shot too, as
§ The worker's shots describes.

**Read the PR body's Shots section too** (§ Shots on the PR), where a worker's
PR has one to give. Open each image from the commit it names, since a link in
the body is not yet a picture:
`gh api 'repos/<owner>/<repo>/contents/<path>?ref=<sha>' -H 'Accept: application/vnd.github.raw'`.
A visual PR with neither images nor a `shots not taken:` line, one whose image
does not open, or a bug fix whose before image does not show the bug, goes back
to the worker.
