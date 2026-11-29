# orphan-files, run once by hand on this repo (#2077)

`python3 orphan-files/audit.py --run .` at `60f7f5fb`, then the judgment pass
of `orphan-files/SKILL.md` read by hand on the rows. 99 mechanical rows, all
`unsure`: 73 `unreferenced-file`, 22 `env-read-never-set`, 4
`config-set-never-read`. Exit 0.

## Judgment

| Group | Rows | Bucket | Why |
|---|---|---|---|
| `docs/research/*` (44), `docs/adr/*` (6), `docs/agents/process-redesign.md` | 51 | reached | Dated records and ADRs read by people, not named by files. `docs/research/2026-09-14-wispr-*probe.py` (2 scripts) are the exception: no workflow, doc or test runs them, so `orphan`, candidates for deletion. |
| `tests/fixtures/*` (19) | 19 | reached | A suite names the folder (`tests/exit-status.test.sh`, `tests/pytest-runner.test.sh`), not each file. The index misses folder names; this is the glob case. |
| `type-tightness/fixtures/js-untyped/plain.js` | 1 | reached | `type-tightness/audit_test.py` names `js-untyped` as a folder. |
| `visual-teach/assets/prism/prism-{bash,sql}.min.js` | 2 | unsure | Vendored language packs; `components/code` loads prism by name, not these two. Not verified. |
| `env-read-never-set` in `*_test.py` (`FAKE_*`, `FAIL_RUN_LIST`, `HYG_FIX`, `MOVE_MAIN_ON_MERGE`, `B_URL`, `Y_URL`) | 11 | reached | The tests set them through a subprocess `env=` dict the index does not read, or (`orphan-files/audit_test.py`) the variable sits in fixture text. |
| `drain/drain.py` `DRAIN_*`, `all-audits/driver.py` `MUTATION_MAX`, `tests/spec_1730_e2e_test.py` `HERDR_MODE` | 6 | reached | Every read has a default. |
| `BACKSTOP_DIR`, `CODEX_USAGE_GATE`, `SPEC_RUN_SWEEP_BUDGET`, `CRAP_*` (4) | 8 | unsure | Read with no default; set by the caller's environment or an `env` dict. Not traced. |
| `flow/claude/settings.json` `ENABLE_TOOL_SEARCH`, `ANTHROPIC_CUSTOM_MODEL_OPTION*` | 4 | reached | Claude Code reads them; nothing in the repo needs to. |

## What this showed about the audit

- Pass one ran on a 1000-file repo in a few seconds and found the real orphans
  (the two `wispr` probes) among noise a judgment pass clears.
- The index has two blind spots the key did not cover: a folder named by a
  suite (19 rows) and an env var set through a subprocess `env=` dict. Both
  are `reached` here; SKILL.md names the first (a test that parametrizes
  over a folder). Not fixed in pass one: a folder-name reference counting as
  naming its files would hide real orphans in that folder.
