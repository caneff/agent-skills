# Weekly Gemini audit

Once per Gemini weekly window, one Gemini review covers every merged PR that
skipped its pass for size, the reserve ceiling or a gate that could not
measure it (`unmeasured`) (`SKILL.md` § The Gemini pass). Each confirmed
finding is filed (step 3). The controller running it owns every step below; no
worker is involved, and nothing is posted to the merged PRs.

Run it by hand near the `gemini-weekly` reset: the reserve above 70 % exists
for this run, and `--audit` lifts that ceiling for it. The reset time is the
one the usage gate prints:

```
python3 ~/.agents/skills/implement/gemini-usage-gate.py --audit
```

## 1. Run

From the primary checkout of the audited repo, after `git fetch origin`:

```
python3 ~/.agents/skills/implement/gemini-audit.py run
```

`gemini-audit.py`'s docstring is the contract: its steps, its files and what
each exit means. This table is only what you do about each:

| Exit | What you do |
|---|---|
| 0 | Step 2. |
| 5 | Read the findings from the `.out` it names, then step 2. |
| 3 | Nothing. The audit reviewed no PR: the range since the mark is empty, and it says so. The week is recorded as audited nothing, never as reviewed clean. |
| 6, or 0 or 5 with `left out:` lines | Report each left-out ticket to Chris: its skip was never audited, and it is left out again every week until its merge commit closes it in a form the range script reads. |
| 20 | Nothing this window. Tell Chris if the cap or `agy`'s quota error, not the kill switch, stopped it: the reserve did not hold. |
| 30 | Retry once later in the window; a second 30 goes to Chris. |
| 4 | The review gave no reading. Report it to Chris with its `.out`; never relaunch silently. |
| 2 | Fix the cause it names. When it says Gemini already ran, do not relaunch: append that record's row by hand (`review_ledger.py append --type gemini-audit --record <it>`) and go on to step 2. A missing mark line is written once with `gemini-audit.py mark --sha <the newest merge already reviewed>`. |

## 2. Confirm

Each printed finding names the audited PRs whose merge touched its file.
For each finding, read the code at the range's newest merge and decide:

- **Confirmed**: the failure it describes happens, under the
  reachability bar of `SKILL.md` § Review. Find the PR that introduced
  it — the one printed, or `git log` on the lines when none was. A
  finding whose cause predates every audited PR is still confirmed; its
  ticket says so in place of an originating PR.
- **Disputed**: say why in one line. It goes in the log row, not a
  ticket.

## 3. File

Every confirmed finding goes onto a ticket in the repo the audit ran on, under
`~/.agents/skills/flow/claude/WORKFLOW.md` § Before filing a ticket, with two
exceptions. Its under-two-minutes rule does not apply, since an audit changes
no code. And an `in-progress` issue does not take a finding, since its worker
has already read it: file a new ticket instead. A finding commented onto any
other open issue waits on that issue's own schedule, and the comment carries
the `Found by` and `Originating PR` lines below. A finding that needs its own
ticket is filed through `/file-ticket`. On top of what `file-ticket`
requires, that ticket carries:

- the `ready-for-agent` label (and `bug` when it is one);
- a line `Found by the Gemini audit of <YYYY-MM-DD> (range <range>).`;
- a line `Originating PR: #<pr> (ticket #<t>).`, or the sentence saying
  it predates the audited PRs.

## 4. Close out

One auto-ship commit on `main` of this skills repo, after every confirmed
finding is on its ticket. The audit log lives only there, whatever repo the
audit ran on, so resolve its checkout first: `git -C
~/.agents/skills/implement rev-parse --show-toplevel` is `<skills checkout>`,
and the commit is made in it. The audit runs from the audited repo, so the
target is never the working directory.

1. Append the audit's row to
   `<skills checkout>/docs/research/2026-12-05-gemini-audit-log.md`:
   `audit <YYYY-MM-DD> (<repo>)` in the Audit column, the audited PRs in the
   PRs column, then the three counts — confirmed, also found by Claude (the
   PR's own review wave raised it, per its body's Decisions made), and
   disputed — and one line per confirmed finding with its ticket, new or
   commented on,
   then `not audited: ticket #<t>` for each left-out ticket.
2. Move the mark, run from the audited repo's checkout:
   `python3 ~/.agents/skills/implement/gemini-audit.py mark --sha <newest merge>`,
   the sha the `next:` line names. It writes the audit log in the
   skills checkout the script lives in.

The mark moves only here, so PRs from a run that stopped, or whose findings
were never filed, are audited again next week.

## Dry run

`--dry-run` (its docstring) spends no quota and posts nothing; copy the
real ledger in as `--ledger` to dry-run against real skips. While the kill
switch exists it stops at the gate like a real run.
