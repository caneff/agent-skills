---
name: setup-python-deep-modules
description: Wire import-linter into a Python repo so each package is a deep module — private modules reachable only from inside their package, tests included.
disable-model-invocation: true
---

# Setup Python Deep Modules

Make each package a **deep module**: its public modules are its **entry
points**, and a module whose name starts with `_` is private to the package
that holds it. One built-in
[import-linter](https://import-linter.readthedocs.io/) contract,
`private_modules`, fails the gate on any other import. For the vocabulary (deep
module, interface, seam), run the `/codebase-design` skill.

## 1. Detect

Read `pyproject.toml`, `AGENTS.md` and `CODING_STANDARDS.md`, and find:

- **Root packages**: every import package the repo ships (`src/<pkg>`).
- **Test layout**: a top-level `tests/` directory, or tests beside the code.
- **Gate**: the command `AGENTS.md`'s `## End-to-end seam` section names, else
  the repo's umbrella check (`just check`, `tests/all.sh`).
- **Existing config**: `[tool.importlinter]` in `pyproject.toml`,
  `.importlinter`, or `[importlinter]` in `setup.cfg`.

**Done when:** all four are known.

## 2. Install and configure

Add `import-linter` as a dev dependency (`uv add --dev import-linter`). If
`.importlinter` or an `[importlinter]` section in `setup.cfg` exists, migrate
its settings and contracts into `[tool.importlinter]` in `pyproject.toml` and
remove the INI file or section (`import-linter` reads INI before
`pyproject.toml` and ignores the TOML table otherwise). Merge
[`templates/importlinter.toml`](templates/importlinter.toml) into
`pyproject.toml`, naming every root package in `root_packages`. Keep `"tests"`
only when the repo has a top-level `tests/`: it needs no `__init__.py`.

Run `uv run lint-imports --no-cache`. A break here is an existing import of a
private module: show the user each one and fix it with them. Add no
`ignore_imports` entry.

The contract reads names, so an existing module becomes private only by
renaming it `_name`. A rename changes what callers can import: list the modules
that look private (undocumented, imported by nothing outside their package) and
rename those the user picks.

**Done when:** `lint-imports` exits 0 and reports the contract kept.

## 3. Add it to the gate

Add `uv run lint-imports --no-cache` to the gate command from step 1.

**Done when:** running the gate prints the contract's result.

## 4. Commit the example package

Copy [`templates/example/`](templates/example/) to `src/<pkg>/example/`: an
entry point (`__init__.py`) over a hidden implementation (`_impl.py`). Copy
[`templates/example_test.py.tmpl`](templates/example_test.py.tmpl) to
`./tests/test_example.py`, or with tests beside the code to
`src/<pkg>/example_test.py`, and fill `<pkg>`. The test sits **outside**
`example/`: a test inside a package may import its private modules, and the
contract allows it. With tests beside the code (`src/<pkg>/*_test.py`), this
guards subpackages (`src/<pkg>/<sub>/_*.py`) only; top-level `src/<pkg>/_*.py`
modules need a top-level `tests/` directory to block test imports.

Tell the user it is a template to copy or delete.

**Done when:** the example's test passes.

## 5. Prove the rules bite

A contract that has never failed proves nothing: with no `_` module in the tree
it passes and checks nothing.

1. `uv run lint-imports --no-cache` **passes**.
2. Add `from <pkg>.example import _impl` to the example's test: it **fails**,
   naming that test.
3. Move the line to a new module under `src/<pkg>/` outside `example/` (e.g.
   `src/<pkg>/outside.py`): it **fails**, naming that module.
4. Remove the line and the module: it **passes**.

**Done when:** you have seen pass, fail, fail, pass. A missing fail means
`root_packages` leaves that importer out, an INI config (`.importlinter` or
`setup.cfg`) shadows `pyproject.toml`, or the importer sits inside the private
module's own package; fix it before finishing.

## 6. Document the rules

Write two entries in `CODING_STANDARDS.md` (create it if absent, keep every
rule already there). Code review reads this file and not the linter config, so
these entries catch a diff that loosens the contract to get past it:

- **`private-modules`**: a `_` module is imported only by its parent package
  and that package's descendants. The `private_modules` contract in
  `pyproject.toml` stays, with no `ignore_imports` entry and no root package
  dropped.
- **`tests-through-entry-points`**: a test imports a package's entry points,
  never its `_` modules, and lives outside the package it tests. The contract
  catches the import from outside; review catches a test moved inside.

Then point to them from `AGENTS.md` in one line, for example: `Packages are
deep modules: read the boundary rules in CODING_STANDARDS.md before adding or
importing a module.`

**Done when:** both entries exist and `AGENTS.md` points at them.

## Not caught

- `importlib.import_module("<pkg>.example._impl")`: the import is a string.
- A `_name` taken from a public module: the contract works on modules.
- A top-level `src/<pkg>/_*.py` imported by an interleaved test in
  `src/<pkg>/*_test.py`: both share `<pkg>` as their parent package.
