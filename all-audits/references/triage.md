# Triage — `/all-audits triage <issue>`

Opens a saved audit by its audit record's issue number, walks the user through
deciding on each problem, files what they accept, and closes the record.

1. **Load.** Run `driver.py load <issue> [repo-name]`. It finds the stored
   sweep whose `audit-record.json` names that issue, rebuilds its collection
   and `index.html` as it was swept (failed and unchanged audits keep their
   notes, and no `claude` runs), and prints `stored: <dir>`, `repo:
   <owner/name>`, `checkout: <local path>` and `index: <path>`. Give the
   repo name only when the verb says two repos share the number. A non-zero
   exit (no stored sweep, or a sweep whose collection is gone) is reported
   verbatim with its path, and the triage stops: do not re-sweep, and do not
   work from the issue body alone.
2. **Grill.** Continue straight into [`harness/GRILLING.md`](../harness/GRILLING.md)
   over the stored collection: the batch-mode offer, the per-finding grill,
   rejections written to the audited repo's `.audit-ignore.md`, and one spec per
   area after one confirmation. The audited repo is the record's, not the current
   directory: `.audit-ignore.md` goes in the `checkout:` path, specs are filed
   with `--repo <owner/name>`.
3. **Land the ignore file, then close the record.** Run
   `../harness/GRILLING.md` § Land the ignore file; if it stops, close nothing.
   Otherwise comment on audit record `<issue>` listing the specs the
   grill filed (links), or saying none were filed, then close it:
   `gh issue comment <issue> --repo <owner/name> --body-file …` and
   `gh issue close <issue> --repo <owner/name>`.
   Closing is what lets `multi` sweep that repo again. It frees the stored
   sweep for deletion only once every spec filed from it is closed too: the
   driver keeps the sweep while any open issue's body has a `Sweep run:` line
   naming it (every spec carries one), and keeps it, printing why, when the
   listing fails. If the grill stopped before the
   confirmation, close nothing: the record stays open and `triage pending`.
