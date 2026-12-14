# HTML Report Harness — the shell, and where the body goes

Every audit that renders a visual-teach HTML report — a full card-per-finding
audit (e.g. `ponytail-audit`, `thermo-nuclear-code-quality-review`,
`improve-codebase-architecture`) or any audit writing `findings.jsonl` for a
grouped summary via [`findings-schema.md`](findings-schema.md) — renders the
same document. One module owns it, so no skill describes the `<head>`, the
`<main>` wrapper, or asset copying again.

## The renderer — `pagelib.py`

- `page(title, kicker, h1, lede, body, *, prefix="", extra_css="")` returns the
  whole document: doctype, the head linking `base/base.css`,
  `components/callout/callout.css` and `base/base.js`, and a `<main>` holding
  kicker / h1 / lede / your body HTML. `prefix` reaches `assets/` from a page
  in a subfolder; `extra_css` is the page's own `<style>`.
- `copy_assets(dest, components=("callout",))` copies visual-teach's
  `base/` and each named component into `dest/assets/`, replacing what is
  there — call it once beside the page you wrote, so the relative links
  resolve.

A report that highlights code or draws a Mermaid diagram needs two files
`copy_assets` does not carry: copy `prism/prism-core.min.js`,
`prism-clike.min.js` and one grammar per language beside the page, and
`mermaid.js` + `mermaid.min.js` together when a card uses a diagram. Load
Prism grammars **before** `base.js` / `code.js`, and add the `mermaid.js`
bridge last.

**Check the diagrams render.** Mermaid fails at parse time in the browser, so
only a render sees a bad label. The all-audits driver runs the check on
every report it collects and shows a failed block in the sweep index. To check
by hand, run `python3 pagelib.py check-mermaid <report.html>` (or call
`pagelib.check_mermaid(path)`): it renders the page with `shot-scraper` and
exits 1, naming each block that shows "Syntax error" or never rendered;
2 when the check could not run; 3 when the page has no `vt-mermaid` block, so nothing was checked.
A label holding `()`, `[]`, `{}`, `|` or `:` must be in double quotes.

> **Never add `type="module"`** to `base.js`, `code.js`, or the `mermaid.js`
> tag. They are plain scripts; `type="module"` makes the browser load them
> under CORS rules, which `file://` blocks — the toggle, copy buttons, and
> Prism then silently die.

The report is an HTML page plus the `assets/` folder `copy_assets` writes
beside it, in `<report-dir>`: the git-ignored folder under `.scratch/` that
[`AUDIT-RUN.md`](AUDIT-RUN.md#write-the-findings-log-and-render-the-summary--the-default-deliverable)
says how to make. The page is `<report-dir>/report.html`. It opens offline,
carries a working light/dark mode, and loads no external host. Once it is
written, **open it and hand off the path**:
`python3 ~/.agents/skills/all-audits/harness/pagelib.py open <path>`, then
tell the user the absolute path. On WSL it opens the personal Chrome profile
(`flow/claude/VISUAL-INSPECTION.md` § Showing me a file). A non-zero exit
means nothing was opened. A run from a workspace under `.claude/worktrees/`
or in a headless session opens nothing and exits 2: hand off the path and say
it was not opened (`AUDITS_NO_OPEN=0` opens it).

**Inside a sweep, write the manifest.** When the prompt names a manifest
path, `driver.py` finds your report there — a JSON object naming
`report_path`, not a stdout scan. See
[`AUDIT-RUN.md`](AUDIT-RUN.md#the-manifest)'s "The manifest" section for
the exact shape.

## Beyond this doc

This harness stops at the shell. For header/verdict shape, badge vocabulary,
card anatomy, diagram patterns, and tone — read the skill's own
`HTML-REPORT.md`:

- [`ponytail-audit/HTML-REPORT.md`](../../ponytail-audit/HTML-REPORT.md)
- [`thermo-nuclear-code-quality-review/HTML-REPORT.md`](../../thermo-nuclear-code-quality-review/HTML-REPORT.md)
- [`improve-codebase-architecture/HTML-REPORT.md`](../../improve-codebase-architecture/HTML-REPORT.md)

For the grouped-summary shape used by any audit writing `findings.jsonl`, see
[`findings-schema.md`](findings-schema.md).
