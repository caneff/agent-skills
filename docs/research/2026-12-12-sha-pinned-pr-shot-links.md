# Do sha-pinned image links survive a squash merge and branch deletion?

Yes (#2440's first task, checked 2026-12-12 on `caneff/agent-skills`, a public
repo). No `pr-shots` branch is needed.

| PR | Pre-squash commit (not on `main`) | File | `blob/<sha>/<path>?raw=true` |
| --- | --- | --- | --- |
| #2236, head branch deleted | `d42aba2fd57faaa11bc4ca6da5fe1b3e289e340a` | `docs/research/2026-12-03-2232-visual-picks/630-before-after.png` | 200, `image/png` |
| #6, merged 2026-07-12, head branch deleted | `e417efc595268a17c7c4e75e39786463f411be1f` | `setup-sandcastle/templates/.sandcastle/review-verdict.mts` | 200 |

Why it holds: `git ls-remote origin refs/pull/<n>/head` still lists a ref for
each, and the commit is in that ref's history, so it stays reachable. That also
covers a shot a later commit on the same branch removed. It does not cover a
commit a rebase or force-push dropped from the PR.

Not checked:

- A private repo: the `github.com/.../blob/...?raw=true` form should render for
  a viewer with access, but no private PR body was opened in a browser.
- GitHub documents no retention promise for `refs/pull/*`; the evidence is what
  it does today.
