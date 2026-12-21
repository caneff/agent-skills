# Suite selection by suite, not by directory (#3135)

What `tests/all.sh --changed` widened on, what replaced it, and the check that
the narrower selection still covers what each suite reads. It follows
`2026-11-18-suite-selection-edges.md`, whose edge rules mostly still hold.

## What widened it

The edges were already between files, but the selection was not: one file in a
directory reaching the change ran every suite of that directory. Two things made
almost every change reach 25 directories or so:

1. **Directory granularity.** Of a mean 331 suites selected per narrowed PR (the 47
   that were not Markdown-only), only 205 were in the reverse closure or under a changed directory.
2. **Chaining through test files.** A few sources reach a whole directory
   (`.. / "implement"`, `.. / "common"`), its test files included, and those test
   files reach still other directories. The four that carried most of it were
   `all-audits/harness/pagelib.py`, `implement/seam_listing_test.py`,
   `common/tracker_write_test.py` and `implement-spec/pr_check.py`: dropping the
   out-edges of any one of them took about a third of the suites out of the mean
   closure. Not chaining through a suite that was reached only as part of a
   directory took the mean from 205 to 162.

## Replay

The last 60 squash-merged PRs on `origin/main` at 7901856d, each one's changed paths put
through `select()` on that tree (407 suites; nothing was run). `tests/replay_selection.py`,
which the ticket names, was deleted by #3085, so this was a scratch script of the
same method.

| | Before | After |
| --- | --- | --- |
| Mean suites, the 49 narrowed PRs | 321.9 | 164.0 |
| Mean suites, all 60 PRs | 337.5 | 208.5 |
| PRs that run the full seam | 11 | 11 |
| #3131 (`common`, `drain`, `implement`, `implement-spec`) | 360 | 244 |

After the change most of what a narrowed run selects is its own directories: every
suite under a changed top-level directory, `tests/` (67) and the repo-wide suites.
Those alone are a mean of about 140. The 11 full runs are root files, `tests/all.sh`
and extensionless files such as `flow/bin/job-run`; this change leaves them.

## What it could miss

**Against what each suite opens.** Every suite was run once under an `LD_PRELOAD`
shim that logs each file opened, leaving out opens by git, uv, cp, rsync and tar.
That gives 26,848 (suite, tracked file) pairs. For each file, "changing only this
file selects this suite" was checked under both rules. It does not see a file a
suite only lists or stats, or one opened by a static binary or under a cleared
environment.

| | Old rules | New rules |
| --- | --- | --- |
| Pairs not selected | 122 | 110 |

Nearly all of 110 is `tests/shellcheck.test.sh` opening Markdown to look for a
shebang; four are `tests/testing-guidance-agree.test.sh`, a prose reader with no
`prose-check` mark, missed before too. The first draft of the narrower rules missed 546 with half the suites
traced, so the finder gained these edges, each of which the directory rule had
been hiding:

- an import of a module that is not beside the importer (`drain/` finds `common/`
  through a `sys.path` line in another file), and `from common import x`;
- Python written inside a shell suite;
- a test to the `conftest.py` files above it;
- `"$repo_root"/dir/...` paths;
- a file named anywhere under its own top-level directory;
- a `.test.mjs` or crate suite to the `tests/lane-*.sh` it is started through.

`flow/settings-rules.test.sh` globs every `SKILL.md`, which no edge can show, so it
is now marked repo-wide (0.5 s).

One pair the old rules caught is lost: `multi-axis-code-review/sha-list.test.sh`
runs a shell block it extracts from `references/capture.md`, and that block reaches
`common/shellcmd.py`. `multi-axis-code-review/`'s other suites still run for it.

**Against real failures.** The records in `~/.cache/test-runs/runs.jsonl` (50 runs)
and the seam logs under `~/.cache/agent-jobs/` were read for a suite that failed
outside the changed directories and `tests/`:

| Failure | New rules |
| --- | --- |
| `common/tracker_write_test.py`, run of 2026-12-21 05:39Z. The run record names no diff; #3126 (`flow`, `implement-spec`) is the PR its time and suite count fit | selected |
| `all-audits/harness/pagelib_test.py`, #2396 (`flow`) | a browser page-load timeout, not the change |
| `flow/claude/hooks/name-slice-ask.test.sh`, #2403 (`common`, `drain`, `implement`) | already red on `main` (#2488) from a settings edit, not the change |

So no failure found in that history was caused by the change under test and would
have been missed. The logs are not complete: run records keep the last 50, and a
rerun overwrites its job's log.
