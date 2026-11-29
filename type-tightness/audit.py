#!/usr/bin/env python3
"""Pass one of type-tightness's suppression rule: find every switched-off
check and say whether it states a reason and names a rule code.

One rule for `# type: ignore`, `# pyright: ignore`, `# ty: ignore`, `# noqa`,
`# shellcheck disable=`, `eslint-disable*`, `@ts-ignore`, `@ts-expect-error`
and test `skip`/`xfail` markers: a reason on the same line or the line above,
or it is a finding (`suppression-no-reason`). A suppression that can name a
rule code and names none is a separate, higher finding
(`suppression-no-code`, `extra.severity: "high"`). `@ts-ignore`,
`@ts-expect-error`, `# mypy: ignore-errors` and the test markers take no code
in their syntax, so only the reason rule applies to them.

`scan_text` is pure (text and language in, rows out). `scan_repo` reads the
files git tracks. It never judges whether a reason is a good one: a present
reason is a present reason (SKILL.md § The one test). The repo's
`.audit-ignore.md` reaches the audit through the driver's prompt, so the
SKILL.md's judgment pass drops the findings it covers; this file reads no
ignore file.
"""
import io
import json
import os
import re
import sys
import tokenize

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "all-audits", "harness"))
import auditlib  # noqa: E402

_SUFFIX_LANG = {
    ".py": "py",
    ".sh": "sh", ".bash": "sh", ".bats": "sh",
    **{s: "js" for s in (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".mts", ".cts")},
}

_CODES = r"[A-Za-z][A-Za-z0-9_-]*\d[A-Za-z0-9_-]*"
# (name, regex, takes_code). A regex's `codes` group is the code list (None or
# blank when absent); `rest` is the text after the directive.
_PY_COMMENT = [
    ("noqa", re.compile(rf"#\s*noqa\b(?::\s*(?P<codes>{_CODES}(?:[\s,]+{_CODES})*))?(?P<rest>.*)", re.I), True),
    ("type: ignore", re.compile(r"#\s*(?:type|pyright|ty):\s*ignore\b(?:\[(?P<codes>[^\]]*)\])?(?P<rest>.*)"), True),
    ("mypy: ignore-errors", re.compile(r"#\s*mypy:\s*ignore-errors\b(?P<rest>.*)"), False),
]
_SH_COMMENT = [
    ("shellcheck disable", re.compile(r"#\s*shellcheck\s+disable=(?P<codes>[\w,-]*)(?P<rest>.*)"), True),
]
_JS_COMMENT = [
    ("eslint-disable", re.compile(r"eslint-disable(?:-next-line|-line)?\b(?P<body>.*)"), True),
    ("@ts-ignore", re.compile(r"@ts-ignore\b(?P<rest>.*)"), False),
    ("@ts-expect-error", re.compile(r"@ts-expect-error\b(?P<rest>.*)"), False),
]
_PY_MARKER = re.compile(
    r"(?:pytest\.mark\.(?:skip|skipif|xfail)|unittest\.(?:skip|skipIf|skipUnless|expectedFailure)"
    r"|pytest\.(?:skip|xfail))\b(?P<args>.*)"
)
_JS_MARKER = re.compile(r"(?:\b(?:it|test|describe)\.skip\(|\b(?:xit|xtest|xdescribe)\()(?P<args>.*)")
_BATS_SKIP = re.compile(r"^\s*skip\b(?P<args>.*)")
_COMMENT_LINE = re.compile(r"^\s*(?:#|//|/\*|\*)")
_ANY_DIRECTIVE = re.compile(
    r"noqa|type:\s*ignore|pyright:\s*ignore|ty:\s*ignore|mypy:\s*ignore|shellcheck\s+disable|"
    r"eslint-disable|@ts-ignore|@ts-expect-error",
    re.I,
)


def _has_text(s):
    return bool(re.sub(r"[\s#/*\-:.,;]+", "", s.replace("*/", "")))


def _comment_above(lines, i):
    """True when line i-1 is a comment with prose and no directive of its own."""
    if i == 0:
        return False
    prev = lines[i - 1]
    return not prev.startswith("#!") and bool(_COMMENT_LINE.match(prev)) and not _ANY_DIRECTIVE.search(prev) and _has_text(prev)


def _py_comments(text):
    """line -> (column, comment text), by tokenize so a `# noqa` inside a
    string literal is not a comment. A file tokenize rejects raises."""
    out = {}
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.COMMENT:
            out[tok.start[0]] = tok.string
    return out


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
        "justify", file, line, category,
        f"{name} at {file}:{line} {gap}",
        f"`{name}` switches a check off and {gap}, so a deliberate silence cannot be told from a forgotten one",
        suppression=name, severity=severity, has_reason=has_reason, has_code=has_code,
    )


def scan_text(text, lang, file="<text>", bats=False):
    """Rows for every suppression in `text`, a `lang` ("py", "sh" or "js")
    source. Pure: no filesystem."""
    lines = text.splitlines()
    comments = _py_comments(text) if lang == "py" else {}
    rows = []
    for i, line in enumerate(lines):
        n = i + 1
        above = _comment_above(lines, i)
        if lang == "py":
            comment = comments.get(n)
            for name, rx, takes_code in _PY_COMMENT:
                m = rx.search(comment) if comment else None
                if m:
                    codes = (m.groupdict().get("codes") or "").strip()
                    rows.append(_row(file, n, name, takes_code, bool(codes), _has_text(m["rest"]) or above))
            code_part = line if comment is None else line[: line.index(comment)]
            m = _PY_MARKER.search(code_part)
            if m and not code_part.lstrip().startswith("#"):
                args = m["args"]
                kw = re.search(r"reason\s*=\s*[rbfu]?(['\"])(?=.)", args)
                positional = re.match(r"\s*\(\s*[rbfu]?(['\"])(?=.)", args) and m[0].startswith(
                    ("pytest.skip", "unittest.skip(")
                )
                reason = bool(kw or positional) or _has_text(comment or "") or above
                rows.append(_row(file, n, "skip/xfail", False, False, reason))
        elif lang == "sh":
            for name, rx, takes_code in _SH_COMMENT:
                m = rx.search(line)
                if m:
                    rows.append(_row(file, n, name, takes_code, bool(m["codes"]), _has_text(m["rest"]) or above))
            if bats:
                m = _BATS_SKIP.match(line)
                if m:
                    rows.append(_row(file, n, "skip", False, False, _has_text(m["args"]) or above))
        else:
            for name, rx, takes_code in _JS_COMMENT:
                m = rx.search(line)
                if not m:
                    continue
                before = line[: m.start()]
                if not ("//" in before or "/*" in before or before.lstrip().startswith("*")):
                    continue
                if name == "eslint-disable":
                    body = m["body"].replace("*/", "")
                    left, _, why = body.partition(" -- ")
                    rows.append(_row(file, n, name, True, bool(left.strip()), _has_text(why) or above))
                else:
                    rows.append(_row(file, n, name, False, False, _has_text(m["rest"]) or above))
            m = _JS_MARKER.search(line)
            if m:
                trailing = line[line.index("//"):] if "//" in line else ""
                rows.append(_row(file, n, "skip", False, False, _has_text(trailing) or above))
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


def main(argv):
    if len(argv) == 3 and argv[1] == "--file":
        path = argv[2]
        lang = _SUFFIX_LANG.get(os.path.splitext(path)[1])
        if lang is None:
            print(f"audit.py: no suppression syntax known for {path}", file=sys.stderr)
            return 2
        rows = scan_text(open(path, encoding="utf-8").read(), lang, os.path.basename(path), bats=path.endswith(".bats"))
    elif len(argv) == 2:
        rows = scan_repo(argv[1])
    else:
        print("usage: audit.py <repo> | audit.py --file <path>", file=sys.stderr)
        return 2
    for row in rows:
        print(json.dumps(row))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
