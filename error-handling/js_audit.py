#!/usr/bin/env python3
"""Pass one of error-handling for JavaScript: swallowed errors, through the
pinned ESLint.

`js_audit.py <root>` prints one findings row per line of JSON for every
JavaScript file git tracks under `root`. The shapes, and how a disable
comment suppresses one, are SKILL.md's (§ JavaScript). ESLint runs with config
lookup off, inline config off and its one rule on the command line, so the
swept repo's ESLint config is neither read nor written. `ESLINT_BIN` names
another ESLint for the tests; nothing is ever fetched (#2214).

An ESLint that cannot run, or whose output is not a report on every file it
was handed, raises `AuditFailed` and the CLI exits non-zero with no rows on
stdout: a failed audit is never an empty findings list (defect class 1). A
file ESLint cannot parse was not judged, so it is a row of its own."""

import json
import re
import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "all-audits" / "harness")
)
import auditlib

PREFIX = "error-handling"
RULE = "no-restricted-syntax"
# The rules a disable comment may name to suppress a finding here: the one the
# finding comes from, and `no-empty`, the core name for an empty block.
_SUPPRESSORS = frozenset({RULE, "no-empty"})

_CATCH_BODY = "CatchClause > BlockStatement.body"
_PROMISE_CATCH = 'CallExpression[callee.property.name="catch"][arguments.length=1]'
_HANDLER = (
    f"{_PROMISE_CATCH} > :matches(ArrowFunctionExpression, FunctionExpression)"
    ".arguments"
)


def _valueless(at):
    """A selector part matching a node at `at` that is `undefined`, `null` or
    `void <literal>`. `name` and `raw` are tested for presence first: esquery
    reads a missing attribute as the string "undefined" and the child of an
    absent node as "null"."""
    return (
        f':matches([{at}name][{at}name="undefined"], [{at}raw][{at}raw="null"], '
        f'[{at}operator="void"][{at}argument.type="Literal"])'
    )


# category -> the esquery selectors that find it. The selector's message is
# its category, which is how a report is read back.
SHAPES = {
    "empty-catch": [f"{_CATCH_BODY}[body.length=0]"],
    "empty-promise-catch": [
        f"{_HANDLER}[body.body.length=0]",
        f"{_PROMISE_CATCH} > ArrowFunctionExpression.arguments > {_valueless('')}.body",
        f'{_HANDLER}[body.body.length=1][body.body.0.type="ReturnStatement"]'
        ":not([body.body.0.argument.type])",
        f"{_HANDLER}[body.body.length=1]"
        f'[body.body.0.type="ReturnStatement"]{_valueless("body.body.0.argument.")}',
    ],
    "log-only-catch": [
        f"{_CATCH_BODY}[body.length=1]"
        "[body.0.expression.callee.object.name='console']"
        "[body.0.expression.callee.property.name=/^(log|debug)$/]"
    ],
}
_RULE_ARG = f"{RULE}: " + json.dumps(
    [
        "error",
        *(
            {"selector": selector, "message": category}
            for category, selectors in SHAPES.items()
            for selector in selectors
        ),
    ]
)
_DIRECTIVE = re.compile(r"eslint-disable-(?P<kind>next-line|line)\b(?P<body>.*)")


class AuditFailed(RuntimeError):
    """The audit could not run, so it has no findings to report."""


def _disable(lines, line):
    """What the disable comments say about a finding on 1-based `line`:
    "reason" when one that covers it states a reason (`-- <why>`), "bare" when
    one covers it with none, else None. A comment covers the finding when it is
    `eslint-disable-line` on that line or `eslint-disable-next-line` on the
    line above, and names no rule or one of `_SUPPRESSORS`."""
    found = None
    for n, kind in ((line, "line"), (line - 1, "next-line")):
        if not 0 < n <= len(lines):
            continue
        text = lines[n - 1]
        start = auditlib.js_comment_start(text)
        if start is None:
            continue
        for m in _DIRECTIVE.finditer(text, start):
            if m["kind"] != kind:
                continue
            names, _, why = m["body"].split("*/")[0].partition(" --")
            rules = {name.strip() for name in names.split(",")} - {""}
            if rules and not rules & _SUPPRESSORS:
                continue
            if why.strip(" -"):
                return "reason"
            found = "bare"
    return found


def read_report(report_text, root):
    """ESLint's `--format json` report as {`root`-relative file: messages}."""
    try:
        results = {
            Path(r["filePath"]).relative_to(root).as_posix(): r["messages"]
            for r in json.loads(report_text)
        }
    except (ValueError, KeyError, TypeError) as exc:
        raise AuditFailed(
            f"ESLint's output is not its JSON report ({exc}): {report_text[:200]!r}"
        ) from None
    return results


def findings(results, texts):
    """`read_report`'s messages to findings rows. `texts` maps each file
    handed to ESLint to its source. One row per (file, line, shape),
    `extra.sites` counting the sites it stands for (a minified file puts many
    on one line). Pure."""
    judged = results.keys() & texts.keys()
    if len(judged) != len(texts):
        raise AuditFailed(f"ESLint reported {len(judged)} of {len(texts)} files")
    rows, sites = {}, {}
    for file in judged:
        lines = texts[file].split("\n")
        for m in results[file]:
            line = m.get("line", 1)
            if m["ruleId"] is None:
                rows[file, line, "unparsed"] = auditlib.finding(
                    "unsure",
                    file,
                    line,
                    "unparsed",
                    f"unparsed at {file}:{line}: ESLint did not judge this file",
                    m["message"],
                    codes=[],
                )
                continue
            category = m["message"]
            if m["ruleId"] != RULE or category not in SHAPES:
                continue
            disable = _disable(lines, line)
            if disable == "reason":
                continue
            count = sites[file, line, category] = (
                sites.get((file, line, category), 0) + 1
            )
            summary = f"{category.replace('-', ' ')} at {file}:{line}"
            if count > 1:
                summary += f" ({count} sites)"
            if disable == "bare":
                summary += ", disabled by a comment that states no reason"
            rows[file, line, category] = auditlib.finding(
                "fix", file, line, category, summary, codes=[RULE], sites=count
            )
    return [rows[key] for key in sorted(rows)]


_ESLINT_ARGS = (
    "--no-config-lookup",
    "--no-inline-config",
    # Without it ESLint skips a `.jsx` file as matching no config.
    "--ext",
    ".jsx",
    "--parser-options",
    "ecmaFeatures:{jsx:true}",
    "--rule",
    _RULE_ARG,
    "--format",
    "json",
)


def _lint(args, root, stdin=None):
    """One ESLint run in `root` over `args`, read as `read_report` does."""
    done = auditlib.run_tool(
        auditlib.node_tool("eslint", "ESLINT_BIN"),
        [*_ESLINT_ARGS, *args],
        root,
        AuditFailed,
        stdin=stdin,
    )
    return read_report(auditlib.require_report("ESLint", done, AuditFailed), root)


def _as_script(rel, text, root):
    """The messages for `rel` read as a classic script, or None when it does
    not parse that way either. ESLint reads a `.js` file as a strict module
    and has no flag for the source type, so the text goes in on stdin under a
    `.cjs` name."""
    name = f"{rel}.cjs"
    messages = _lint(["--stdin", "--stdin-filename", f"./{name}"], root, text).get(name)
    if messages is None:
        raise AuditFailed(f"ESLint reported nothing for {rel} read as a script")
    return None if any(m.get("fatal") for m in messages) else messages


def audit(root):
    suffixes = auditlib.LANGUAGES["JavaScript"]
    texts = {}
    for rel in auditlib.tracked_source(root):
        path = Path(root, rel)
        # A tracked path that is no regular file (deleted from the tree, a
        # broken link) holds no code; a file that cannot be read is a failure.
        if rel.endswith(suffixes) and path.is_file():
            try:
                texts[rel] = path.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                raise AuditFailed(f"cannot read {rel}: {exc}") from None
    if not texts:
        return []
    results = _lint(["--", *(f"./{rel}" for rel in texts)], root)
    for rel, messages in results.items():
        if rel.endswith(".js") and any(m.get("fatal") for m in messages):
            script = _as_script(rel, texts[rel], root)
            results[rel] = messages if script is None else script
    return findings(results, texts)


def main(argv):
    if len(argv) != 2:
        sys.exit("usage: js_audit.py <root>")
    try:
        rows = audit(str(Path(argv[1]).resolve()))
    except RuntimeError as exc:  # AuditFailed, or git refusing to list
        sys.exit(f"{PREFIX}: JavaScript pass failed: {exc}")
    for row in rows:
        print(json.dumps(row))


if __name__ == "__main__":
    main(sys.argv)
