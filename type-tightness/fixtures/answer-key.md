# Answer key

`python3 type-tightness/audit.py --file type-tightness/fixtures/suppressions.<ext>`
must report exactly the lines in `answer-key.json` and no others. Every other
suppression in the fixtures is a planted *clean* case.

| File:line | Suppression | Answer | Why |
|---|---|---|---|
| py:3 | `# type: ignore` | no-code | no code, no reason (one row, the higher finding) |
| py:4 | `# type: ignore[assignment]` | no-reason | code, no reason |
| py:5 | same, `# upstream stub...` | clean | code and reason |
| py:6 | `# type: ignore  # stub is wrong` | no-code | reason present, code missing |
| py:7 | `# noqa` | no-code | bare noqa |
| py:8 | `# noqa: F401` | no-reason | code, no reason |
| py:9-11 | `# noqa: F401  re-exported`, `# noqa: F401` under a comment line | clean | same-line reason; line-above reason |
| py:12 | `# pyright: ignore[...]` | no-reason | code, no reason |
| py:13 | `# noqa` inside a string | clean | not a comment |
| py:16 | bare `@pytest.mark.skip` | no-reason | |
| py:21, 26 | `skip(reason=...)`, `xfail  # tracked in #123` | clean | reason kwarg; same-line comment |
| py:32 | `pytest.skip()` | no-reason | no message |
| sh:2 | `# shellcheck disable=SC2034` | no-reason | the line above is the shebang, not a reason |
| sh:4, 7 | disable with trailing reason; with a comment line above | clean | |
| js:1 | `/* eslint-disable */` | no-code | names no rule |
| js:2 | `eslint-disable-next-line no-console` | no-reason | |
| js:4 | same with ` -- reason` | clean | |
| js:6, 10 | `@ts-ignore` bare | no-reason | `@ts-ignore` takes no code, so only the reason rule applies |
| js:8 | `@ts-expect-error <why>` | clean | |
| js:12 | `it.skip` under a comment | clean | |
| js:13 | `it.skip` | no-reason | the line above is code, not a comment |

The answer key is hand-set from the planted cases: no external tool produces
these findings.
