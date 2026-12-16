# Lens: siblings

Read `lens-rules.md` first; its rules bind this lens. `extra.lens` is
`siblings`.

The sibling units are listed per repo in `SIBLINGS` in `sibling_lists.py`; run
`python3 ~/.agents/skills/polish-audit/polish.py lenses <repo-name>`. A repo
with no entry has this lens skipped: report the skip with the printed reason
and write no finding. The files of a listed repo are the output of
`python3 ~/.agents/skills/polish-audit/polish.py siblings <repo-name>
<repo-root>`, which has applied the entry's `exclude` globs; a non-zero exit is
reported to the controller, never expanded by hand. On penpa-edit, cut that
list to the fork-owned paths yourself (`lens-rules.md` rule 10): the command
does not. An entry's `read` says what was read to decide its set; a set that
looks wrong is a finding on the entry, reported to the controller.

First, a short profile of each unit: part order, shared modules embedded,
startup, exports, storage-key style, class and id prefixes, how settings are
declared, how errors are reported. The profiles are the working notes; only
differences become findings.

Look for these, one category slug each:

- `same-job-differently`: one sibling does the same job as another by a
  different route, with no stated reason in either.
- `duplicated-helper`: a helper two siblings each wrote for themselves.
- `shared-folder-shape`: the shared-code folder's shape: tiny modules,
  one-consumer modules, load-order dependencies nothing checks.
- `name-two-meanings`: one name that means two things across siblings.
