---
name: python-testing-patterns
description: Python testing patterns and test-quality review using pytest. Use when writing, modifying, refactoring, or reviewing Python tests; before adding assertions, apply a critical-eye pass for behavior ownership, duplicate coverage, brittle string matching, overbroad fixture use, and unit-vs-integration boundaries.
---

# Python Testing Patterns

Comprehensive guide to implementing robust testing strategies in Python using pytest, fixtures, mocking, parameterization, and property-based testing.

## The ruling: pytest everywhere

Every Python test in a repo Chris owns is a pytest test, and pytest is a
declared dev dependency of that repo. Write plain `assert`, fixtures and
`parametrize`; mock with the `mocker` fixture from pytest-mock. Never write a
`unittest.TestCase` class, a `unittest.mock` import or a script that asserts
at import. Ruled in `~/.agents/skills/docs/adr/0007-pytest-everywhere.md`.

## Test Quality Gate

Before adding or keeping a test, ask:

- What behavior does this test prove?
- Which module owns that behavior?
- Could this fail because an upstream or downstream layer changed?
- Is this exact string or object comparison testing public contract or incidental formatting?
- Does this duplicate another test at a higher or lower layer?
- Can this be a direct unit test instead of full workflow setup?
- Are shared fixtures hiding business examples that should be local to the test?
- Are we checking all fields because they matter, or because object comparison was easy?
- Would a helper reduce noise without hiding behavior?

Prefer:

- one test per owned behavior
- direct inputs to the target function
- small local builders for domain objects
- parametrization for the same behavior matrix
- exact text checks only where the formatter or composer owns wording
- expected-value-driving data local to the test; shared fixtures for mechanics, builders, and cleanup, not hidden business examples

Delete or rewrite:

- tests that only prove a dependency or library default
- tests that repeat full workflow coverage in a unit file
- tests whose name says one behavior but assertions check unrelated fields
- tests that inspect private implementation unless no public behavior exposes the contract

## Rules of ours

- A repo's declared test layout wins over the generic `tests/` tree and
  `test_*.py` config. Chris's Python repos interleave `src/<pkg>/*_test.py`
  next to the code (`setup-python-repo/templates/AGENTS.md`).
- Every replaced function, class or object is a mock and comes from `mocker`.
  `monkeypatch` sets values and process state only: env vars, attributes and
  constants, dict items, `sys.path`, the working directory.
