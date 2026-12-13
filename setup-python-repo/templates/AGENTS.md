# <pkg> — agent guide

<one line: what this project is>

## Commands

- **Full gate — run before calling any task done:** `just check`
- Test: `uv run pytest`
- Type check: `uv run ty check`
- Lint + format: `just fmt`

## End-to-end seam

- **Seam**: `just check`
- **Blind to**: anything a person sees using the program that no test asserts

## Data sources

What you can read to diagnose a failure, and the command for each:

- Logs: `<command>`
- Running page: `<command>`
- Database: `<command>`
- Tracker: `gh issue list`

## Where things are

- Coding + testing standards → [`CODING_STANDARDS.md`](CODING_STANDARDS.md)
- Domain / context → `GLOSSARY.md` (see `docs/agents/` for consumer rules)
- Source: `src/<pkg>/`; tests are interleaved as `*_test.py` next to the code

## Conventions (summary — full rules in CODING_STANDARDS.md)

- Package manager is **uv**. Never `pip`, `pip-tools`, `poetry`, or `conda`.
- Type checker is **ty**, linter/formatter is **ruff** — both gate `just check`.
- Test files use the **`*_test.py`** suffix, never `test_*.py`.
