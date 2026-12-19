## The merge-time screenshot gate

**Visual PRs** (#1903). A PR whose diff changes what a user script shows
gets a real-page screenshot before the merge, in every declared theme, and
the merge waits for it: follow the file
[`visual-prs.md`](visual-prs.md) § The merge-time screenshot.
The skip rule of `merge-seam.md` never skips it.
