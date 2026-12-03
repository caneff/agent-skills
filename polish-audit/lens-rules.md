# Rules the lenses keep

These come from the 2026-11-21 sudokupad-scripts run (#1968, "The protocol as
it ran"). Each lens brief points here; do not restate them there. The
read-only lenses keep all of them; the two that open a browser say in their
briefs which differ.

1. **Read what is already ruled first.** The repo's `AGENTS.md`, its ignore
   file (`.audit-ignore.md`, see `~/.agents/skills/all-audits/harness/IGNORE-FILE.md`),
   the last sweep's spec issues and the open issue list
   (`gh issue list --state open --limit 200`).
2. **Edit nothing.** No file, no branch, no ticket, no label.
3. **Run nothing heavy.** No live suite, no fuzz, no build, no browser. A
   `grep`, a `git ls-files`, a `--help` is fine.
4. **Do not re-raise an ignore-file entry.** An entry that covers the finding
   means it is dropped, not restated, unless you have evidence the ruling did
   not weigh (`~/.agents/skills/all-audits/harness/IGNORE-FILE.md` § New evidence).
5. **Name the adjacent open issue.** A finding an open issue covers is not
   raised; a neighbouring one carries the issue as `extra.adjacent_issue`
   (`owner/name#n`), else `null`.
6. **Evidence is `path:line` on every side.** A finding that spans files lists
   each side in `extra.evidence`; `file` and `line` are the first side.
7. **Mark each finding.** Bucket `verified` means "verified by reading both
   sides"; bucket `suspected` means one side was not read or the claim rests
   on inference. Never `verified` on one side.
8. **A doc line that contradicts shipped code is not a finding to fix either
   way.** Report both sides to the controller as a decision for Chris
   (bucket `suspected`, category `doc-contradicts-code`).
9. **End with what was not covered**: the files, pages or surfaces the lens
   did not read, and why. The report's "not covered" line is that text.
10. **Fork-owned repos.** On penpa-edit read only the paths `.gitattributes`
    marks `merge=ours` (`python3 ~/.agents/skills/polish-audit/polish.py
    fork-paths <repo>`). This is the one home of that limit. A finding
    outside them fails the findings check when it is run with `--root
    <penpa-edit checkout>`, which the check on penpa-edit always is.
11. **Question the design before you polish it.** The general rule is
    `~/.agents/skills/all-audits/harness/AUDIT-RUN.md` § Whether it should exist.
    For a finding about what a user meets, the proposed change first asks
    whether the need for the text, the setting or the step can be removed.
    Propose better wording only when it cannot, and say in `extra.change` why
    it cannot. The worked case: the 2026-11-21 audit of sudokupad-scripts saw
    that settings were hard to find in a collapsed group, and its fix was a
    sentence saying where they are (chinstrap45/sudokupad-scripts#1071). Asking
    why they sat in that group leads to moving them where a user looks, which
    needs no sentence.

    Where an item with **no reason found** goes: a read-only lens logs it in
    bucket `suspected`, category `no-reason-found`, and the designer lens in
    bucket `opinion` with the same category. In both, `failure` says `no reason
    found` and what removal would break, and `extra.change` is the question for
    Chris. The driven lens reads no reasons and its categories are closed, so
    it logs no such row: it lists the item in its report as an open question.

## Output

One JSON object per finding in `findings.jsonl`, the shape
`~/.agents/skills/all-audits/harness/findings-schema.md` gives, with:

- `bucket`: `verified` or `suspected`.
- `file`, `line`: the first evidence side.
- `category`: the lens's own slug, from its brief.
- `summary`, `failure`: what the finding is, and the concrete mistake a user
  or maintainer makes because of it.
- `extra`: `lens` (this lens's name), `evidence` (list of `path:line`),
  `change` (the proposed change), `size` (`S`, `M` or `L`),
  `adjacent_issue`.

Rank findings by what a user meets soonest. Check the file before reporting:

```sh
python3 ~/.agents/skills/polish-audit/polish.py check findings.jsonl   # add --root <checkout> on penpa-edit (rule 10)
```
