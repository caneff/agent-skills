---
name: polish-audit
description: "Polish audit for the four repos that ship something people use (sudokupad-scripts, penpa-edit, twitch-rules-scroller, sudokumaker-custom-constraints). Read-only lenses run in the default sweep; the driven lens clicks through the product and runs only when asked for by name. Refuses any other repo."
disable-model-invocation: true
argument-hint: "[path] | driven [path]"
---

Audit a shipped product for polish: what a person using it reads and sees,
whether sibling parts do one job one way, and whether tooling and docs match
what they claim. It touches no code and fixes nothing.

## Run

1. **Repo gate.** Run this first, before any lens:
   ```sh
   python3 ~/.agents/skills/all-audits/harness/auditlib.py --repo-applicable polish-audit "$(realpath "${ARGUMENTS:-.}")"
   ```
   It prints `applicable` and exits 0, or prints `not applicable: <why>` and
   exits 3. On exit 3, stop there: write no findings log, report `not
   applicable: <why>` as the headline with a manifest `"not_applicable":
   "<why>"` (count 0), and say why: this audit judges what a person sees and
   uses, and only sudokupad-scripts, penpa-edit, twitch-rules-scroller and
   sudokumaker-custom-constraints ship such a product. The list is the `repos`
   field of `polish-audit` in `~/.agents/skills/all-audits/audits_data.py`,
   the same one the driver's plan reads.

2. **Pick the lenses.**
   - **Read-only lenses** read the tree and touch nothing. They run in the
     default sweep and whenever the skill is invoked without `driven`.
   - **The driven lens** clicks through the running product. It is opt-in by
     name, as `mutation-audit` is: it runs only when the argument is the word
     `driven` (`/polish-audit driven [path]`), and never in a sweep. A sweep's
     prompt says so, and the driver starts no run of it. Without `driven`, do
     not start the product, open a browser or drive any page. With it, run
     [`lens-driven.md`](lens-driven.md) alone: it drives the repo's own live
     layer at 1366x768 and reports only what it observed, or stops for a repo
     that cannot be driven unattended.

3. **Read-only lenses.** Four, one agent each, run in parallel. Each reads its
   brief in this skill's directory, and every brief points at
   [`lens-rules.md`](lens-rules.md), the one home of the rules they share
   (edit nothing, run nothing heavy, honour the ignore file, name the adjacent
   open issue, `path:line` on every side, verified or suspected):
   - [`lens-users-read.md`](lens-users-read.md): what users read.
   - [`lens-siblings.md`](lens-siblings.md): sibling units, from `SIBLINGS` in
     [`polish.py`](polish.py). Run `python3 ~/.agents/skills/polish-audit/polish.py
     lenses <repo-name>` first: a repo with no sibling entry gets this lens
     skipped, and the report says the printed reason.
   - [`lens-tooling.md`](lens-tooling.md): tooling and test layout.
   - [`lens-docs.md`](lens-docs.md): docs.

   **penpa-edit** limits every lens to the paths its `.gitattributes` marks
   `merge=ours` (`polish.py fork-paths <repo>`); the upstream grid-type classes
   are never read.

4. **Controller checks.** Before relaying a lens's report, spot-check its main
   claims with a grep or a read, and correct a finding an in-flight branch
   already fixes (a lens reads the default branch). A doc line that
   contradicts shipped code goes to Chris as a decision, never as a finding to
   fix either way.

5. **Write the deliverable** per
   [`all-audits/harness/AUDIT-RUN.md`](../all-audits/harness/AUDIT-RUN.md):
   `findings.jsonl` and `report.html`, one finding per row with its lens in
   `extra.lens`, grouped by lens in the report. Buckets: `verified` and
   `suspected` are the actionable ones (the driven lens adds `observed`).
   Check the log before rendering:
   ```sh
   python3 ~/.agents/skills/polish-audit/polish.py check findings.jsonl [--root <repo>]
   ```
   Exit 1 names each bad row; fix it, never drop it. The grilling that follows
   sends a rejection to the swept repo's `.audit-ignore.md`
   ([`IGNORE-FILE.md`](../all-audits/harness/IGNORE-FILE.md)); penpa-edit has
   none yet, and its first sweep creates it.
