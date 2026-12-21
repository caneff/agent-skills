# The visual check

Read when the target repo declares a `Visual` command. Part of [`CONTRACT.md`](CONTRACT.md).

A repo that declares a `Visual` command and `Visual paths` in its end-to-end seam section (#2087; grammar in
`implement-spec/references/closing-ticket.md`, read from current main, never the PR's tree)
gets a visual check after the seam is green and before the merge, on a PR whose diff touches
one of those paths. `drain` runs the command on current main and on the PR merged into it, each
in a scratch worktree, and pairs the images by file name: a repo's command renders each
surface in every theme it declares, so a pair is one surface in one theme. One headless
`claude -p` call (the chooser's mechanism and mode; `visual.py` has the prompt and the
reading) gets each pair's two paths, the closed tickets' text and the PR's "What changed",
and answers a verdict per pair. Every pair `pass` merges. Anything else hands the PR to Chris
at once, with no retry and nothing sent to the worker: the `handed to Chris:` reason carries
the judge's lines and the directories holding the base and head images
(`<log dir>/visual/<branch>/{base,head}`, the same file names in each). A pair the judge left
unanswered or answered unreadably, a surface only one side rendered, a command that failed or
wrote no image, a judge that failed or timed out, a declaration that cannot be read, a ticket
that cannot be read and verdicts that cannot be posted are all handed over the same way, never
merged. The verdicts go on the PR as one `visual check:` comment and into the progress file as
`visual #<n>: <name>: <verdict>; ...`. A repo with no `Visual` line, or a PR touching no visual
path, merges as before and says `visual #<n>: no visual check declared` or `no visual path
touched`. Main is not re-read after the check, so a merge onto a main that moved since was
judged against the older one.
`implement/references/visual-prs.md` § The merge-time screenshot, is
the interactive
lanes' version, which a controller judges by eye.
