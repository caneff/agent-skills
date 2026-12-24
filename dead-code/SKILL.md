---
name: dead-code
description: Find code nobody calls — dead functions, classes, unreachable branches, stray imports, and in JavaScript unused files and exports — and sort real dead code from code that only looks unused.
disable-model-invocation: true
argument-hint: "[path]"
---

Run vulture over the target (and knip over a JavaScript one), then sort each
hit into truly-dead vs reached-by-a-mechanism-vulture-can't-see. Vulture's
static analysis only sees direct calls in the code it reads — it cannot see a
`console_scripts` entrypoint, a pytest fixture injected by parameter name, a
plugin registered by decorator, or any other name-based dynamic dispatch.
Reporting every vulture hit as dead would tell you to delete load-bearing
code; the judgment pass here is what makes the report safe to act on.

**Two passes.** `audit.py` in this skill's directory is pass one — mechanical:
run vulture, parse its stable text-output format into findings rows. It never
judges dead vs dynamic; every row it emits starts `bucket: unsure`. The
judgment pass below reads those rows and reassigns the real bucket.

## Buckets & categories

- **`dead`** — no mechanism reaches it. Delete it.
- **`dynamic`** — vulture flagged it, but something outside static call analysis
  reaches it: an entrypoint (`if __name__ == "__main__"`, a `console_scripts`
  entry point, a CLI command function), a test fixture (`@pytest.fixture`,
  `setUp`/`tearDown`, a fixture referenced only by name in a test's
  parameter list), a dunder/protocol method (`__enter__`, `__eq__`,
  `__getattr__`) invoked implicitly by the language, or a plugin/handler
  registered by decorator or string lookup (`@app.route(...)`,
  `getattr(self, f"handle_{kind}")`).
- **`unsure`** — vulture flagged it, and it isn't a clean fit for either bucket
  above: a name that *could* be reached
  by something outside the repo (a public library export with unknown
  external callers) but shows no concrete dynamic-dispatch evidence in this
  codebase. Default here when the judgment call isn't clean — false "dead"
  costs more than a false "unsure."

`category` is the mechanical kind vulture reported, slugged:
`unused-function`, `unused-import`, `unused-class`, `unused-method`,
`unused-variable`, `unused-attribute`, `unused-property`. `extra.confidence`
carries vulture's percentage (60% is its default floor; imports report at
90%, unused variables/attributes lower). Confidence is vulture's own signal
about how sure *it* is the name is unused, not the triage bucket — a 60%
`unused function` that turns out to be a `console_scripts` entrypoint is
still `dynamic`, not `unsure`, once the entrypoint evidence is concrete.

Two more categories are not "unused" findings, and both start `unsure`:
`unreachable-code` (vulture's `unreachable code after 'return'`,
`unsatisfiable 'if' condition`, `redundant if-condition` and
`unreachable 'else' block` lines: code no path reaches, judged as dead code
is), and `unreadable-file` (a file vulture could not parse, so nothing in it
was checked; its summary says so). A deliberately broken fixture is an
`unreadable-file` row you bucket `dynamic`, the bucket that is not
actionable, saying in `failure` that the file is a fixture: it is not dead
code, and no one is asked to act on it. These rows never stop the audit, and vulture's exit code
(it can be 3 with one broken file among good ones) is no guide to whether the
run worked.

## Run

0. **Python and JavaScript only.** First run
   `python3 ~/.agents/skills/all-audits/harness/auditlib.py --applicable <scope> --languages Python,JavaScript`
   and follow ~/.agents/skills/all-audits/SKILL.md § Not applicable: exit 3
   means this audit stops there and reports `not applicable: <language>`;
   exit 0, go on.

1. **Scope tight.** Audit `$ARGUMENTS` if given; with no argument, scope
   defaults per `~/.agents/skills/all-audits/SKILL.md`'s Scope section. Skip
   vendored, generated, and dependency trees (`node_modules`, `dist`, `.venv`,
   `vendor`, build output, lockfiles) and any `.git/`, `.scratch/` or `worktrees/` tree.

2. **Pass one — run vulture, parse it.** The `report-dir` line below prints
   `<report-dir>`, the one report folder of this run: the JavaScript pass and
   step 4 both use it, and you never run `report-dir` a second time (a gap
   recorded in one folder is lost beside a report in another).
   ```sh
   mkdir -p .scratch/dead-code
   python3 ~/.agents/skills/all-audits/harness/pagelib.py report-dir dead-code <scope folder>
   test -x ~/.agents/skills/.venv/bin/vulture || { echo "vulture missing: run uv sync in ~/.agents/skills" >&2; exit 1; }
   ~/.agents/skills/.venv/bin/vulture <scope> \
     --exclude "*/node_modules/*,*/.venv/*,*/dist/*,*/vendor/*,*/.git/*,*/build/*,*/worktrees/*,*/.scratch/*" \
     > .scratch/dead-code/vulture-out.txt 2>&1
   python3 ~/.agents/skills/dead-code/audit.py .scratch/dead-code/vulture-out.txt
   ```
   `audit.py`'s `parse_vulture(text) -> list[dict]` is the tested seam
   (`~/.agents/skills/dead-code/fixtures/` + `answer-key.md` back it, mirroring
   `~/.agents/skills/test-audit/fixtures/`) — pure, no subprocess inside it, fed vulture's
   captured text, stdout and stderr together (vulture prints a file it cannot
   read on stderr). `main()` wraps it: reads a file argument or stdin, prints
   one JSON row per hit. This is a candidate list, not a verdict — every row
   still needs the judgment pass.

   **JavaScript.** When the scope holds JavaScript, pass one is knip, the
   tool `package.json` and `package-lock.json` at the skills repo root pin
   (`knip` and `typescript`; already installed there, a missing one is reported
   per `~/.agents/skills/all-audits/SKILL.md` § Pinned tools; never `npx`, which downloads at run time):
   ```sh
   python3 ~/.agents/skills/dead-code/audit.py --knip <scope> --report-dir <report-dir> > .scratch/dead-code/knip-rows.jsonl
   ```
   It prints the same JSON rows, `unused-file`, `unused-export` or
   `unused-type`, every one `unsure`. knip reads its project from the nearest
   `package.json` at or above the scope, and only rows inside the scope are
   kept. knip's dependency findings are the `dependencies` audit's (#2012) and
   are not emitted.

   **Exit 3 is a stated gap, not a failure:** there is no `package.json` to
   read, and `audit.py` wrote `JS pass not run: no package.json` to
   `gap.txt` in the report folder. Finish on the Python rows, and put that
   sentence, as is, in a `vt-callout` in the report and in the manifest's
   `headline`; never report the JavaScript clean. Do not add a `package.json`
   or a `knip.json` to the audited repo to get past it. **Any other non-zero
   exit is a failed audit:** knip missing or crashed prints the cause and no
   rows, and the audit reports failed, never "no findings".

3. **Pass two — judge every row.** For each row, read the flagged symbol
   in context: its definition, its decorators, whether it's named or shaped
   like an entrypoint, whether the module it lives in is a plugin/handler
   registry. Reassign `bucket` per the rules above, and rewrite `summary` /
   `failure` to say *why* — "reached via `@app.route` decorator registration
   at line N" for a `dynamic`, "no caller, no decorator, no entrypoint shape"
   for a `dead`. For JavaScript, the mechanisms knip cannot see: a userscript
   metadata entry point (`// ==UserScript==` header, `@require`, `@resource`),
   a file loaded by a `<script src>` tag in an HTML file, a name reached by
   string (`window[name]`, `obj["handler_" + kind]`, `import(path)` built at
   run time) — those are `dynamic`; an unused file or export with none of
   them is `dead`.

4. **Write the findings log and render the summary — the default
   deliverable**, in step 2's `<report-dir>`. See
   `~/.agents/skills/all-audits/harness/AUDIT-RUN.md` for the shared
   write-and-deliver step (the report folder, `findings.jsonl` +
   `report.html`, opening, and the final print). This audit touches no
   code — deleting dead code is a separate, opt-in step the user asks for by
   name. This skill's own bucket names and metabar:

   - **Log** — one JSONL line per vulture hit. `bucket` is `dead` / `dynamic`
     / `unsure`. `category` is the vulture kind, slugged (see above).
     `extra.confidence` carries vulture's percentage.
   - **Summary** — the verdict, the `D dead · U unsure` metabar, the
     actionable findings grouped by bucket then category with counts; `dynamic`
     is not actionable (`findings-schema.md`, *Actionable only*).
     No per-hit cards. Call out the `dynamic` finds in a `vt-callout` — the
     ones a naive vulture-only read would have wrongly told the user to
     delete.

## Verify against the fixture

JavaScript: `fixtures/js/` holds a dead export (`lib.js:deadExport`), a dead
file (`orphan.js`) and a file reached only by a `<script>` tag (`page.js`).
`fixtures/js/answer-key.md` has knip's captured output and the verdicts;
`audit_test.py` runs the real knip over it and checks the mechanical rows.

`~/.agents/skills/dead-code/fixtures/sample.py` carries four dead symbols (an unused import,
an uncalled function, an uncalled class, and its uncalled method) and two
dynamically-reached ones (a `main()` entrypoint, a `@pytest.fixture`).
`~/.agents/skills/dead-code/fixtures/answer-key.md` has the captured vulture output and the
expected bucket for each. Running this skill over `~/.agents/skills/dead-code/fixtures/`
should reproduce that table.
