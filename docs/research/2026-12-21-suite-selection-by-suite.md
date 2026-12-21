# Suite selection by suite, not by directory (#3135)

What `tests/all.sh --changed` widened on, what replaced it, and the check that
the narrower selection still covers what each suite reads. It follows
`2026-11-18-suite-selection-edges.md`, whose edge rules mostly still hold.

## What widened it

The edges were already between files, but the selection was not: one file in a
directory reaching the change ran every suite of that directory. Two things made
almost every change reach 25 directories or so:

1. **Directory granularity.** Of a mean 331 suites selected per narrowed PR (the 47
   that were not Markdown-only), only 205 were in the reverse closure or under a
   changed directory.
2. **Chaining through test files.** A few sources reach a whole directory
   (`.. / "implement"`, `.. / "common"`), its test files included, and those test
   files reach still other directories. The four that carried most of it were
   `all-audits/harness/pagelib.py`, `implement/seam_listing_test.py`,
   `common/tracker_write_test.py` and `implement-spec/pr_check.py`: dropping the
   out-edges of any one of them took about a third of the suites out of the mean
   closure. Not chaining through a suite that was reached only as part of a
   directory took the mean from 205 to 162.

## Replay

The last 60 squash-merged PRs on `origin/main` at 7901856d: each one's changed paths
went through `tests/all.sh --list --files` in that tree (before) and in this change's
tree (after), 407 suites each. Nothing was run. `tests/replay_selection.py`, which the
ticket names, was deleted by #3085, so a scratch script did the same.

| | Before | After |
| --- | --- | --- |
| Mean suites, the 49 narrowed PRs | 321.8 | 164.0 |
| Mean suites, all 60 PRs | 337.4 | 208.5 |
| PRs that run the full seam | 11 | 11 |
| #3131 (`common`, `drain`, `implement`, `implement-spec`) | 360 | 244 |

Two of the 49 are Markdown-only. For the other 47, 142 of the mean 170 suites are the
floor this change leaves alone: every suite under a changed top-level directory, `tests/`
(67) and the repo-wide suites. The 11 full runs are root files, `tests/all.sh` and
extensionless files such as `flow/bin/job-run`.

## What it could miss

**Against what each suite opens.** Every suite was run once under an `LD_PRELOAD` shim
that logs each file opened, leaving out opens by git, uv, cp, rsync and tar. That gives
26,848 (suite, file, program) records. For each file, "changing only this file selects
this suite" was checked under both rules. The shim does not see a file a suite only lists
or stats, one opened by a static binary, or one opened by a child whose environment the
suite replaces.

| | Old rules | New rules |
| --- | --- | --- |
| Records not selected | 122 | 109 |

Of the 109, 105 are `tests/shellcheck.test.sh` opening Markdown to look for a shebang.
The other four are `tests/testing-guidance-agree.test.sh`, a prose reader with no
`prose-check` mark. Both were missed before too. The first draft of the narrower rules
missed far more, so the finder gained these edges, each of which the directory rule had
been hiding:

- an import of a module that is not beside the importer (`drain/` finds `common/`
  through a `sys.path` line in another file), and `from common import x`;
- Python written inside a shell suite;
- a test to the `conftest.py` files above it;
- `"$repo_root"/dir/...` and `parents[2] / "dir"` paths;
- a file named anywhere under its own top-level directory;
- a `.test.mjs` or crate suite to the `tests/lane-*.sh` it is started through.

`flow/settings-rules.test.sh` globs every `SKILL.md`, which no edge can show, so it
is now marked repo-wide (0.5 s).

The `parents[2]` form is one the shim could not see: review found
`flow/ccstatusline-table/helpers/gemini_usage_test.py` dropped for a change to
`implement/gemini-usage-gate.py`, which it runs with a replaced environment. So every
(file, suite) pair the old rules selected and the new ones do not was then searched for
the file's name in the suite's text. That gave 106 hits. The 20 or so that could have
been loads were opened: each was a comment, an asserted message or a fixture path. The
rest read from the list as another file of the same name, such as a suite's own
`audit.py`.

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
