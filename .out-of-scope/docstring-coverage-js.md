# `docstring-coverage` for JavaScript

The `docstring-coverage` audit judges Python only. On a JavaScript repo it reports `not applicable`, while `error-handling`, `dead-code`, `type-tightness` and `mutation-audit` do read JS.

## Why this is out of scope

Chris's JS repos (penpa-edit, sudokupad-scripts, twitch-rules-scroller) are userscripts and Node scripts, where JSDoc is uncommon. A docstring pass there would mostly report every function as missing one: a long list with no defect behind it. None of the evidence on #2040 was a JS problem that a missing docstring caused; its evidence was the mutation step failing on JS modules, which #2208 fixes on its own.

The #2011 spec already kept `docstring-coverage` Python-only when it widened three other audits to shell and JS. Chris confirmed that on 2026-12-02 during triage.

## Prior requests

- #2040 — "Extend docstring-coverage and mutation-audit to JS" (the mutation half moved to #2208)
