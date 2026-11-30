# Lens: tooling and test layout

Read `lens-rules.md` first; its rules bind this lens. `extra.lens` is
`tooling`.

Read: package scripts, the root tools, the workflows, test helpers and shared
harness modules, suite names. For each helper or shared harness module count
its importers with `rg`; the count goes in `summary`.

Look for these, one category slug each:

- `single-importer-helper`: a helper or harness module with one importer, or
  none.
- `suite-name`: a suite whose name does not say what it covers, or two
  suites named alike.
- `meta-test-gap`: a convention the docs state (naming, placement, a header
  every file carries) that no meta-test checks.
- `doc-names-nothing`: a command or path the docs name that does not exist
  (check every one against the tree and the package scripts), or one that
  exists and no doc names.
- `workflow-drift`: a workflow step that runs something the package scripts
  or docs describe differently.
