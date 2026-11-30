---
name: polish-audit
description: "Polish audit for the four repos that ship something people use (sudokupad-scripts, penpa-edit, twitch-rules-scroller, sudokumaker-custom-constraints). Read-only lenses run in the default sweep; the driven lens clicks through the product and runs only when asked for by name. Refuses any other repo."
disable-model-invocation: true
argument-hint: "[path] | driven [path]"
---

Audit a shipped product for polish. This skill is a skeleton: it carries the
repo gate and the lens rules, and the lenses themselves land in later tickets
of spec #1968. It touches no code and fixes nothing.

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
     not start the product, open a browser or drive any page.

3. **Lenses.** None yet; each arrives in its own ticket under #1968.
