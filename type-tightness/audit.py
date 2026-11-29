#!/usr/bin/env python3
"""type-tightness's mechanical passes: every suppression (`audit.py <repo>`,
`--file <path>`) and JavaScript's loose types through the pinned tsc
(`--js <repo>`). The rule each pass applies, and what the judgment pass does
with the rows, is SKILL.md's (§ Triage into buckets & categories, § Run).

`scan_text` is pure (text and language in, rows out). It never judges whether
a reason is a good one: a present reason is a present reason. This file reads
no ignore file; the repo's `.audit-ignore.md` reaches the audit through the
driver's prompt.
"""

import ast
import io
import json
import os
import re
import sys
import tempfile
import tokenize
from pathlib import Path

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "all-audits", "harness")
)
import auditlib

_L = auditlib.LANGUAGES
_SUFFIX_LANG = {
    **dict.fromkeys(_L["Python"], "py"),
    **dict.fromkeys(_L["Shell"], "sh"),
    **dict.fromkeys(_L["JavaScript"] + _L["TypeScript"], "js"),
}

_CODES = r"[A-Za-z][A-Za-z0-9_-]*\d[A-Za-z0-9_-]*"
# (name, regex, takes_code). A regex's `codes` group is the code list (None or
# blank when absent); `rest` is the text after the directive.
_PY_COMMENT = [
    (
        "noqa",
        re.compile(
            rf"#\s*noqa\b(?::\s*(?P<codes>{_CODES}(?:[\s,]+{_CODES})*))?(?P<rest>.*)",
            re.I,
        ),
        True,
    ),
    (
        "type: ignore",
        re.compile(
            r"#\s*(?:type|pyright|ty):\s*ignore\b(?:\[(?P<codes>[^\]]*)\])?(?P<rest>.*)"
        ),
        True,
    ),
    (
        "mypy: ignore-errors",
        re.compile(r"#\s*mypy:\s*ignore-errors\b(?P<rest>.*)"),
        False,
    ),
]
_SH_COMMENT = [
    (
        "shellcheck disable",
        re.compile(r"#\s*shellcheck\s+disable=(?P<codes>[\w,-]*)(?P<rest>.*)"),
        True,
    ),
]
_JS_COMMENT = [
    (
        "eslint-disable",
        re.compile(r"eslint-disable(?:-next-line|-line)?\b(?P<body>.*)"),
        True,
    ),
    ("@ts-ignore", re.compile(r"@ts-ignore\b(?P<rest>.*)"), False),
    ("@ts-expect-error", re.compile(r"@ts-expect-error\b(?P<rest>.*)"), False),
]
_PY_MARKER = re.compile(
    r"(?P<name>pytest\.mark\.(?:skipif|skip|xfail)|unittest\.(?:skipIf|skipUnless|skip|expectedFailure)"
    r"|pytest\.(?:skip|xfail))\b"
)
# Markers whose reason may be the first positional argument, and those whose
# reason is the second (the first is the condition).
_PY_REASON_ARG = {
    "pytest.skip": 0,
    "pytest.xfail": 0,
    "unittest.skip": 0,
    "pytest.mark.skip": 0,
    "unittest.skipIf": 1,
    "unittest.skipUnless": 1,
}
_JS_MARKER = re.compile(
    r"(?:\b(?:it|test|describe)\.skip\(|\b(?:xit|xtest|xdescribe)\()"
)
_BATS_SKIP = re.compile(r"^\s*skip\b(?P<args>.*)")
_COMMENT_LINE = re.compile(r"^\s*(?:#|//|/\*|\*)")
_DIRECTIVES = [rx for _, rx, _ in _PY_COMMENT + _SH_COMMENT + _JS_COMMENT]


def _has_text(s):
    return bool(re.sub(r"[\s#/*\-:.,;]+", "", s.replace("*/", "")))


def _is_directive(s):
    return any(rx.search(s) for rx in _DIRECTIVES)


def _reason(rest):
    """True when `rest`, the comment text after a directive, holds prose that
    is not itself another directive: `# type: ignore[x]  # noqa: E501` gives
    neither directive a reason."""
    return any(
        _has_text(seg) and not _is_directive("#" + seg)
        for seg in re.split(r"#|//", rest)
    )


def _comment_above(lines, i):
    """True when line i-1 is a comment with prose and no directive of its own."""
    if i == 0:
        return False
    prev = lines[i - 1]
    return (
        not prev.startswith("#!")
        and bool(_COMMENT_LINE.match(prev))
        and not _is_directive(prev)
        and _has_text(prev)
    )


def _py_comments(text):
    """line -> comment text, by tokenize so a `# noqa` inside a string literal
    is not a comment. A file tokenize rejects raises."""
    return {
        tok.start[0]: tok.string
        for tok in tokenize.generate_tokens(io.StringIO(text).readline)
        if tok.type == tokenize.COMMENT
    }


def _js_comment_start(line):
    """The index where `line`'s `//` or `/*` comment starts, outside any
    string or template literal, else None."""
    quote = None
    i = 0
    while i < len(line):
        c = line[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = None
        elif c in "'\"`":
            quote = c
        elif line.startswith(("//", "/*"), i):
            return i
        i += 1
    return None


def _row(file, line, name, has_code_slot, has_code, has_reason):
    if has_code_slot and not has_code:
        severity, category = "high", "suppression-no-code"
        gap = "names no rule code" + ("" if has_reason else " and states no reason")
    elif not has_reason:
        severity, category = "normal", "suppression-no-reason"
        gap = "states no reason"
    else:
        return None
    return auditlib.finding(
        "justify",
        file,
        line,
        category,
        f"{name} at {file}:{line} {gap}",
        f"`{name}` switches a check off and {gap}, so a deliberate silence cannot be told from a forgotten one",
        suppression=name,
        severity=severity,
        has_reason=has_reason,
        has_code=has_code,
    )


def _marker_call(lines, i, col):
    """The marker call starting at `lines[i][col]`, through its closing
    parenthesis even when a formatter wrapped it, else the marker alone."""
    text, j = lines[i][col:], i
    while text.count("(") > text.count(")") and j + 1 < len(lines) and j - i < 20:
        j += 1
        text += "\n" + lines[j]
    depth = 0
    for k, c in enumerate(text):
        depth += {"(": 1, ")": -1}.get(c, 0)
        if c == ")" and depth == 0:
            return text[: k + 1]
    return text.split("(", 1)[0]


def _marker_reason(name, call):
    """True when the marker call states a reason: a `reason=`/`msg=` keyword,
    or the positional argument `_PY_REASON_ARG` names, holding a non-empty
    string or a name (a reason kept in a variable is still a reason)."""
    try:
        node = ast.parse(call.strip(), mode="eval").body
    except SyntaxError:
        return False
    if not isinstance(node, ast.Call):
        return False

    def stated(v):
        return not isinstance(v, ast.Constant) or (
            isinstance(v.value, str) and bool(v.value.strip())
        )

    if any(kw.arg in ("reason", "msg") and stated(kw.value) for kw in node.keywords):
        return True
    pos = _PY_REASON_ARG.get(name)
    return pos is not None and len(node.args) > pos and stated(node.args[pos])


def _scan_py(lines, comments, file):
    for i, line in enumerate(lines):
        n, above = i + 1, _comment_above(lines, i)
        comment = comments.get(n)
        for name, rx, takes_code in _PY_COMMENT:
            m = rx.search(comment) if comment else None
            if m:
                codes = (m.groupdict().get("codes") or "").strip()
                yield _row(
                    file, n, name, takes_code, bool(codes), _reason(m["rest"]) or above
                )
        code_part = line if comment is None else line[: line.index(comment)]
        m = _PY_MARKER.search(code_part)
        if m and not code_part.lstrip().startswith("#"):
            call = _marker_call(lines, i, m.start())
            reason = _marker_reason(m["name"], call) or _reason(comment or "") or above
            yield _row(file, n, "skip/xfail", False, False, reason)


def _scan_sh(lines, file, bats):
    for i, line in enumerate(lines):
        n, above = i + 1, _comment_above(lines, i)
        for name, rx, takes_code in _SH_COMMENT:
            m = rx.search(line)
            if m:
                yield _row(
                    file,
                    n,
                    name,
                    takes_code,
                    bool(m["codes"]),
                    _reason(m["rest"]) or above,
                )
        m = _BATS_SKIP.match(line) if bats else None
        if m:
            yield _row(file, n, "skip", False, False, _has_text(m["args"]) or above)


def _scan_js(lines, file):
    for i, line in enumerate(lines):
        n, above = i + 1, _comment_above(lines, i)
        start = _js_comment_start(line)
        continuation = line.lstrip().startswith("*")
        for name, rx, _ in _JS_COMMENT:
            m = rx.search(line)
            if not m or not (continuation or (start is not None and start < m.start())):
                continue
            if name == "eslint-disable":
                left, _, why = m["body"].replace("*/", "").partition(" -- ")
                yield _row(
                    file, n, name, True, bool(left.strip()), _has_text(why) or above
                )
            else:
                yield _row(file, n, name, False, False, _reason(m["rest"]) or above)
        if _JS_MARKER.search(line[:start] if start is not None else line):
            trailing = line[start:] if start is not None else ""
            yield _row(file, n, "skip", False, False, _reason(trailing) or above)


def scan_text(text, lang, file="<text>", bats=False):
    """Rows for every suppression in `text`, a `lang` ("py", "sh" or "js")
    source. Pure: no filesystem."""
    lines = text.splitlines()
    if lang == "py":
        rows = _scan_py(lines, _py_comments(text), file)
    elif lang == "sh":
        rows = _scan_sh(lines, file, bats)
    else:
        rows = _scan_js(lines, file)
    return [r for r in rows if r]


def scan_repo(root):
    """Rows for every tracked source file under `root`. Raises when git
    cannot list the files: an unreadable repo is a failed audit, never an
    empty findings list. `fixtures/` trees are skipped."""
    rows = []
    for rel in auditlib.tracked_source(root):
        lang = _SUFFIX_LANG.get(os.path.splitext(rel)[1])
        if lang is None or "fixtures" in rel.split("/")[:-1]:
            continue
        with open(os.path.join(root, rel), encoding="utf-8") as f:
            rows += scan_text(f.read(), lang, rel, bats=rel.endswith(".bats"))
    return rows


class TscFailed(RuntimeError):
    """tsc did not produce a report. Never an empty findings list: a compiler
    that did not run says nothing about the code (defect class 1)."""


_JS_SUFFIXES = _L["JavaScript"]
_TSC_LINE = re.compile(
    r"^(?P<file>.+)\((?P<line>\d+),\d+\): error TS(?P<code>\d+): (?P<msg>.*)$"
)
_IMPLICIT = re.compile(
    r"^(?:Parameter|Binding element) '(?P<name>[^']+)' implicitly has an 'any' type"
)
_JSDOC_TAG = re.compile(
    r"@(?:param|returns?|type|typedef|template|satisfies|callback|property|prop|this)\s*\{"
)
_JSDOC_BLOCK = re.compile(r"/\*\*.*?\*/", re.S)
_FUNC_HEAD = re.compile(r"\bfunction\b|=>|=\s*(?:async\s*)?\(")
_EXPORTED = re.compile(r"\s*(?:export\b|(?:module\.)?exports\b)")
_IDENT = r"[A-Za-z_$][\w$]*"
_HEAD_NAME = re.compile(
    rf"\bfunction\s*\*?\s*(?P<f>{_IDENT})|\b(?:const|let|var)\s+(?P<v>{_IDENT})\s*="
)
_EXPORT_LIST = re.compile(r"\bexport\s*\{(?P<items>[^}]*)\}")
_EXPORT_DEFAULT = re.compile(rf"\bexport\s+default\s+(?P<name>{_IDENT})\s*;?\s*$", re.M)
_CJS_OBJECT = re.compile(r"\bmodule\.exports\s*=\s*\{(?P<items>[^}]*)\}")
_CJS_NAME = re.compile(
    rf"\b(?:module\.)?exports(?:\.{_IDENT})?\s*=\s*(?P<name>{_IDENT})\s*;?\s*$", re.M
)


def _braced(text, start):
    """The text of the balanced `{...}` opening at `text[start]`, else None."""
    depth = 0
    for i in range(start, len(text)):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            return text[start + 1 : i]
    return None


def explicit_any_rows(text, file):
    """One row per JSDoc tag whose `{type}` names `any`. The compiler accepts
    these, so no tool reports them: this reads the JSDoc blocks."""
    rows = []
    for block in _JSDOC_BLOCK.finditer(text):
        for tag in _JSDOC_TAG.finditer(block.group()):
            at = block.start() + tag.end() - 1
            body = _braced(text, at)
            if body is not None and re.search(r"\bany\b", body):
                line = text.count("\n", 0, at) + 1
                rows.append(
                    auditlib.finding(
                        "unsure",
                        file,
                        line,
                        "explicit-any",
                        f"JSDoc type {{{body.strip()}}} names `any`",
                    )
                )
    return rows


def _exported_names(text):
    """Names a module exports apart from on their own declaration line:
    `export { a, b as c }`, `export default f`, `module.exports = { a, b: c }`
    and `module.exports = f` / `exports.x = f`. Each gives the local name."""
    names = set()
    for m in _EXPORT_LIST.finditer(text):
        names |= {item.split(" as ")[0].strip() for item in m["items"].split(",")}
    for m in _CJS_OBJECT.finditer(text):
        names |= {item.split(":")[-1].strip() for item in m["items"].split(",")}
    names |= {
        m["name"] for rx in (_EXPORT_DEFAULT, _CJS_NAME) for m in rx.finditer(text)
    }
    return names - {""}


def _exported(lines, line, names):
    """True when the function whose parameter sits on 1-based `line` is
    exported: its head line, the nearest at or above that reads `function`,
    `=>` or `= (`, starts with `export` or `exports`, or declares a name in
    `names` (`_exported_names`). Methods of an exported class are not seen."""
    for j in range(line - 1, max(line - 40, -1), -1):
        if _FUNC_HEAD.search(lines[j]):
            if _EXPORTED.match(lines[j]):
                return True
            m = _HEAD_NAME.search(lines[j])
            return bool(m) and (m["f"] or m["v"]) in names
    return False


def parse_tsc(output, texts, root="."):
    """Rows for the implicit-any parameters of exported functions in tsc's
    `--pretty false` output; `texts` maps `root`-relative file -> source, and
    tsc's paths, relative to the directory it ran in, are resolved against
    `root` (real paths both, so a scope reached through a symlink matches).
    Pure but for that path resolution. Other diagnostics, and files outside
    `texts`, are not this audit's. Output with no diagnostic line at all
    raises `TscFailed`: tsc exits 1 only after reporting something."""
    parsed = [m for m in map(_TSC_LINE.match, output.splitlines()) if m]
    if not parsed:
        raise TscFailed(f"tsc exited 1 with no diagnostic line: {output[:200]!r}")
    rows, names = [], {}
    for m in parsed:
        implicit = _IMPLICIT.match(m["msg"])
        file = os.path.relpath(
            os.path.realpath(os.path.join(root, m["file"])), os.path.realpath(root)
        ).replace(os.sep, "/")
        if m["code"] in ("7006", "7031") and implicit and file in texts:
            line = int(m["line"])
            if file not in names:
                names[file] = _exported_names(texts[file])
            if _exported(texts[file].splitlines(), line, names[file]):
                rows.append(
                    auditlib.finding(
                        "unsure",
                        file,
                        line,
                        "implicit-any",
                        f"exported function parameter '{implicit['name']}' is implicitly `any`",
                    )
                )
    return rows


def scan_js(root, tsc_bin=None):
    """Rows for the JavaScript under `root`: explicit `any` in JSDoc, implicit
    any on exported functions (the pinned tsc, check-JS, no emit, a throwaway
    config outside the repo), or one `no-jsdoc-types` summary when no JSDoc
    type exists anywhere. Raises `TscFailed` when tsc is missing or broken."""
    root = os.path.realpath(root)
    texts = {}
    for rel in auditlib.tracked_source(root):
        if rel.endswith(_JS_SUFFIXES) and "fixtures" not in rel.split("/")[:-1]:
            with open(os.path.join(root, rel), encoding="utf-8") as f:
                texts[rel] = f.read()
    if not texts:
        return []
    tsc_bin = tsc_bin or auditlib.node_tool("tsc", "TSC_BIN")
    config = {
        "compilerOptions": {
            "allowJs": True,
            "checkJs": True,
            "noEmit": True,
            "noImplicitAny": True,
            "skipLibCheck": True,
            "target": "esnext",
            "module": "esnext",
            "moduleResolution": "bundler",
            "jsx": "preserve",
            "pretty": False,
            "types": [],
        },
        "files": [os.path.abspath(os.path.join(root, rel)) for rel in texts],
    }
    with tempfile.TemporaryDirectory() as tmp:
        cfg = os.path.join(tmp, "tsconfig.json")
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump(config, f)
        done = auditlib.run_node_tool(tsc_bin, ["-p", cfg], root, TscFailed)
    if done.returncode not in (0, 1):
        raise TscFailed(
            f"tsc exited {done.returncode}: {(done.stderr or done.stdout).strip()[:500]}"
        )
    implicit = parse_tsc(done.stdout, texts, root) if done.returncode == 1 else []
    if not any(
        _JSDOC_TAG.search(b.group())
        for t in texts.values()
        for b in _JSDOC_BLOCK.finditer(t)
    ):
        if not implicit:
            return []
        return [
            auditlib.finding(
                "tighten",
                ".",
                1,
                "no-jsdoc-types",
                f"no JSDoc types anywhere: {len(implicit)} exported function parameters are implicitly `any`",
                "no JSDoc type exists in the JavaScript, so a caller passing the wrong argument gets no error from the checker",
                parameters=len(implicit),
            )
        ]
    rows = [r for rel, t in texts.items() for r in explicit_any_rows(t, rel)]
    return rows + implicit


def main(argv):
    if len(argv) == 3 and argv[1] == "--js":
        try:
            rows = scan_js(argv[2])
        except TscFailed as exc:
            print(f"type-tightness: {exc}", file=sys.stderr)
            return 2
        for row in rows:
            print(json.dumps(row))
        return 0
    if len(argv) == 3 and argv[1] == "--file":
        path = argv[2]
        lang = _SUFFIX_LANG.get(os.path.splitext(path)[1])
        if lang is None:
            print(f"audit.py: no suppression syntax known for {path}", file=sys.stderr)
            return 2
        rows = scan_text(
            Path(path).read_text(encoding="utf-8"),
            lang,
            os.path.basename(path),
            bats=path.endswith(".bats"),
        )
    elif len(argv) == 2:
        rows = scan_repo(argv[1])
    else:
        print(
            "usage: audit.py <repo> | audit.py --file <path> | audit.py --js <repo>",
            file=sys.stderr,
        )
        return 2
    for row in rows:
        print(json.dumps(row))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
