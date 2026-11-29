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
import subprocess
import sys
import tempfile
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


class TscFailed(RuntimeError):
    """tsc did not produce a report. Never an empty findings list: a compiler
    that did not run says nothing about the code (defect class 1)."""


_JS_SUFFIXES = (".js", ".mjs", ".cjs", ".jsx")
_TSC_LINE = re.compile(r"^(?P<file>.+)\((?P<line>\d+),\d+\): error TS(?P<code>\d+): (?P<msg>.*)$")
_IMPLICIT = re.compile(r"^(?:Parameter|Binding element) '(?P<name>[^']+)' implicitly has an 'any' type")
_JSDOC_TAG = re.compile(r"@(?:param|returns?|type|typedef|template|satisfies|callback|property|prop|this)\s*\{")
_JSDOC_BLOCK = re.compile(r"/\*\*.*?\*/", re.S)
_FUNC_HEAD = re.compile(r"\bfunction\b|=>|=\s*(?:async\s*)?\(")
_EXPORTED = re.compile(r"\s*(?:export\b|(?:module\.)?exports\b)")


def default_tsc_bin():
    """`TSC_BIN` when set, else the tsc the repo's lockfile installs."""
    return os.environ.get("TSC_BIN") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "node_modules", ".bin", "tsc")


def _braced(text, start):
    """The text of the balanced `{...}` opening at `text[start]`, else None."""
    depth = 0
    for i in range(start, len(text)):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            return text[start + 1:i]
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
                rows.append(auditlib.finding(
                    "unsure", file, line, "explicit-any", f"JSDoc type {{{body.strip()}}} names `any`",
                ))
    return rows


def _exported(lines, line):
    """True when the function whose parameter sits on 1-based `line` is
    exported: its head line, the nearest at or above that reads `function`,
    `=>` or `= (`, starts with `export` or `exports`. Methods of an exported
    class are not seen."""
    for j in range(line - 1, max(line - 12, -1), -1):
        if _FUNC_HEAD.search(lines[j]):
            return bool(_EXPORTED.match(lines[j]))
    return False


def parse_tsc(output, texts):
    """Rows for the implicit-any parameters of exported functions in tsc's
    `--pretty false` output; `texts` maps file -> source. Pure. Other
    diagnostics are not this audit's. Output with no diagnostic line at all
    raises `TscFailed`: tsc exits 1 only after reporting something."""
    parsed = [m for m in map(_TSC_LINE.match, output.splitlines()) if m]
    if not parsed:
        raise TscFailed(f"tsc exited 1 with no diagnostic line: {output[:200]!r}")
    rows = []
    for m in parsed:
        implicit = _IMPLICIT.match(m["msg"])
        if m["code"] in ("7006", "7031") and implicit and m["file"] in texts:
            line = int(m["line"])
            if _exported(texts[m["file"]].splitlines(), line):
                rows.append(auditlib.finding(
                    "unsure", m["file"], line, "implicit-any",
                    f"exported function parameter '{implicit['name']}' is implicitly `any`",
                ))
    return rows


def scan_js(root, tsc_bin=None):
    """Rows for the JavaScript under `root`: explicit `any` in JSDoc, implicit
    any on exported functions (the pinned tsc, check-JS, no emit, a throwaway
    config outside the repo), or one `no-jsdoc-types` summary when no JSDoc
    type exists anywhere. Raises `TscFailed` when tsc is missing or broken."""
    texts = {}
    for rel in auditlib.tracked_source(root):
        if rel.endswith(_JS_SUFFIXES) and "fixtures" not in rel.split("/")[:-1]:
            with open(os.path.join(root, rel), encoding="utf-8") as f:
                texts[rel] = f.read()
    if not texts:
        return []
    tsc_bin = tsc_bin or default_tsc_bin()
    config = {
        "compilerOptions": {
            "allowJs": True, "checkJs": True, "noEmit": True, "noImplicitAny": True, "skipLibCheck": True,
            "target": "esnext", "module": "esnext", "moduleResolution": "bundler", "jsx": "preserve",
            "pretty": False, "types": [],
        },
        "files": [os.path.abspath(os.path.join(root, rel)) for rel in texts],
    }
    with tempfile.TemporaryDirectory() as tmp:
        cfg = os.path.join(tmp, "tsconfig.json")
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump(config, f)
        try:
            done = subprocess.run([tsc_bin, "-p", cfg], cwd=root, capture_output=True, text=True, check=False)
        except OSError as exc:
            raise TscFailed(f"tsc is not installed ({exc}); run `npm ci` in the skills repo root") from None
    if done.returncode not in (0, 1):
        raise TscFailed(f"tsc exited {done.returncode}: {(done.stderr or done.stdout).strip()[:500]}")
    implicit = parse_tsc(done.stdout, texts) if done.returncode == 1 else []
    if not any(_JSDOC_TAG.search(b.group()) for t in texts.values() for b in _JSDOC_BLOCK.finditer(t)):
        if not implicit:
            return []
        return [auditlib.finding(
            "tighten", ".", 1, "no-jsdoc-types",
            f"no JSDoc types anywhere: {len(implicit)} exported function parameters are implicitly `any`",
            "no JSDoc type exists in the JavaScript, so a caller passing the wrong argument gets no error from the checker",
            parameters=len(implicit),
        )]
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
        rows = scan_text(open(path, encoding="utf-8").read(), lang, os.path.basename(path), bats=path.endswith(".bats"))
    elif len(argv) == 2:
        rows = scan_repo(argv[1])
    else:
        print("usage: audit.py <repo> | audit.py --file <path> | audit.py --js <repo>", file=sys.stderr)
        return 2
    for row in rows:
        print(json.dumps(row))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
