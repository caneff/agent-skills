---
name: polish-audit
description: "Polish audit for the four repos that ship something people use (sudokupad-scripts, penpa-edit, twitch-rules-scroller, sudokumaker-custom-constraints). Read-only lenses run in the default sweep; the driven lens clicks every control and the designer lens uses the product as a new user, and each runs only when asked for by name. Refuses any other repo."
disable-model-invocation: true
argument-hint: "[path] | driven [path] | designer [path]"
---

Audit a shipped product for polish: what a person using it reads and sees,
whether sibling parts do one job one way, and whether tooling and docs match
what they claim. It touches no code and fixes nothing.

## Run

1. **Repo gate.** Run this first, before any lens. A leading `driven` or
   `designer` is the lens choice (step 2), not the path, so it is taken off
   before the path is resolved, and a path that does not exist stops the run
   rather than reading as the current directory:
   ```sh
   path=.; for a in $ARGUMENTS; do case $a in driven|designer) ;; *) path=$a ;; esac; done
   repo=$(realpath -e "$path") || { echo "polish-audit: no such path: $path" >&2; exit 2; }
   python3 ~/.agents/skills/all-audits/harness/auditlib.py --repo-applicable polish-audit "$repo"
   ```
   It prints `applicable` and exits 0, or prints `not applicable: <why>` and
   exits 3. On exit 3, stop there: write no findings log, report `not
   applicable: <why>` as the headline with a manifest `"not_applicable":
   "<why>"` (count 0), and say why: this audit judges what a person sees and
   uses, and only the repos in the `repos` field of `polish-audit` in
   `~/.agents/skills/all-audits/audits_data.py` ship such a product. That
   field is the one list; the driver's plan reads it too.

2. **Pick the lenses.**
   - **Read-only lenses** read the tree and touch nothing. They run in the
     default sweep and whenever the skill is invoked with no lens word.
   - **The two opt-in lenses** open the running product through the repo's own
     live layer ([`live-layer.md`](live-layer.md)), or stop for a repo that
     cannot be driven unattended. Each is opt-in by name, as `mutation-audit`
     is: it runs only when the argument is its word, it runs alone, and never
     in a sweep. A sweep's prompt says so, and the driver starts no run of
     either. With no lens word, do not start the product, open a browser or
     drive any page.
     - `/polish-audit driven [path]` runs [`lens-driven.md`](lens-driven.md):
       it activates every control at 1366x768 and reports only what it observed.
     - `/polish-audit designer [path]` runs
       [`lens-designer.md`](lens-designer.md): a senior designer uses a fresh
       install as a new user, looks at every state, and says what to change
       before it ships. One agent runs it whole, so each round knows what the
       last one saw.

3. **Read-only lenses.** Four, one agent each, run in parallel. Each reads its
   brief in this skill's directory, and every brief points at
   [`lens-rules.md`](lens-rules.md), the one home of the rules they share
   (edit nothing, run nothing heavy, honour the ignore file, name the adjacent
   open issue, `path:line` on every side, verified or suspected):
   - [`lens-users-read.md`](lens-users-read.md): what users read.
   - [`lens-siblings.md`](lens-siblings.md): sibling units, from `SIBLINGS` in
     [`sibling_lists.py`](sibling_lists.py). Run `python3 ~/.agents/skills/polish-audit/polish.py
     lenses <repo-name>` first: a repo with no sibling entry gets this lens
     skipped, and the report says the printed reason.
   - [`lens-tooling.md`](lens-tooling.md): tooling and test layout.
   - [`lens-docs.md`](lens-docs.md): docs.

   On penpa-edit every lens keeps `lens-rules.md` rule 10, the fork-owned
   paths.

4. **Controller checks.** Before relaying a lens's report, spot-check its main
   claims with a grep or a read, and correct a finding an in-flight branch
   already fixes (a lens reads the default branch). A `doc-contradicts-code`
   row (`lens-rules.md` rule 8) goes to Chris as a decision.

5. **Write the deliverable** per
   [`all-audits/harness/AUDIT-RUN.md`](../all-audits/harness/AUDIT-RUN.md):
   `findings.jsonl` and `report.html`, one finding per row with its lens in
   `extra.lens`, grouped by lens in the report (the
   designer lens's report is rendered from the log, one row per finding:
   `lens-designer.md` § Output). Buckets: `verified` and
   `suspected` are the actionable ones (the driven lens adds `observed`, the
   designer lens `opinion`, grouped by round).
   Check the log before rendering:
   ```sh
   python3 ~/.agents/skills/polish-audit/polish.py check findings.jsonl
   ```
   On penpa-edit add `--root <penpa-edit checkout>`: that is what holds the
   read-only rows to the fork-owned paths, and the check skips it without the
   flag. Exit 1 names each bad row; fix it, never drop it. Exit 2 is a bad
   call (a misspelt flag, a root with no `merge=ours` line). The grilling that
   follows sends a rejection to the swept repo's `.audit-ignore.md`
   ([`IGNORE-FILE.md`](../all-audits/harness/IGNORE-FILE.md)), creating the
   file in a repo that has none.

6. **Then picture what Chris picks**, before anything is filed:
   `all-audits/harness/VISUAL-PICKS.md` § Picture the visual picks. A designer
   run's findings are nearly all visual, so this step always follows its report.
