"""The code-patterns lens: Python source read, not run."""

import ast
import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "all-audits" / "harness")
)
import auditlib
from perf_base import (
    DurationsFailed,
    lens_not_run,
)

READ_NOT_TIMED = "read, not timed"


SPAWN = {
    "subprocess.run",
    "subprocess.Popen",
    "subprocess.call",
    "subprocess.check_call",
    "subprocess.check_output",
    "os.system",
    "os.popen",
}
NETWORK_PREFIXES = ("requests.", "httpx.", "aiohttp.", "urllib3.")
NETWORK = {"urllib.request.urlopen", "urlopen", "urllib.request.urlretrieve"}
PARSERS = {
    "json.load",
    "json.loads",
    "yaml.safe_load",
    "yaml.load",
    "tomllib.load",
    "tomllib.loads",
    "ast.parse",
    "ET.parse",
    "ElementTree.parse",
}
GROWERS = {"append", "extend", "add", "insert", "update"}
COMPS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
SKIPPED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        return ".".join([node.id, *reversed(parts)])
    return ""


def _names(node):
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _inside(nodes):
    """Every node under `nodes`, not descending into a def, class or lambda."""
    stack = list(nodes)
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, SKIPPED):
            stack.extend(ast.iter_child_nodes(node))


def _variant_names(loop_targets, body):
    """Names whose value can change per iteration: the loop target and every
    name bound from one, to a fixed point."""
    variant = set(loop_targets)
    changed = True
    while changed:
        changed = False
        for node in _inside(body):
            pairs = []
            if isinstance(node, ast.Assign):
                pairs = [(t, node.value) for t in node.targets]
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)) and node.value:
                pairs = [(node.target, node.value)]
            elif isinstance(node, ast.With):
                pairs = [
                    (i.optional_vars, i.context_expr)
                    for i in node.items
                    if i.optional_vars
                ]
            elif isinstance(node, ast.For):
                pairs = [(node.target, node.iter)]
            for target, source in pairs:
                if _names(source) & variant and not _names(target) <= variant:
                    variant |= _names(target)
                    changed = True
    return variant


def _loops(tree):
    """`(loop node, targets, body nodes, iter exprs)` for each for, while and
    comprehension in `tree`."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.For, ast.AsyncFor)):
            yield node, _names(node.target), node.body + node.orelse
        elif isinstance(node, ast.While):
            # No loop target: whatever the body rebinds is what changes per pass.
            body = node.body + node.orelse
            stored = {
                n.id
                for n in _inside(body)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
            }
            yield node, stored, body
        elif isinstance(node, COMPS):
            targets = set().union(*(_names(g.target) for g in node.generators))
            parts = [node.elt] if hasattr(node, "elt") else [node.key, node.value]
            for g in node.generators:
                parts.extend(g.ifs)
            yield node, targets, parts


def _pattern(path, node, category, summary):
    return auditlib.finding(
        "unsure",
        path,
        node.lineno,
        category,
        summary,
        basis=READ_NOT_TIMED,
    )


def _file_pattern_rows(path, tree):
    rows, seen = [], set()
    loops = sorted(_loops(tree), key=lambda item: -item[0].lineno)  # innermost first
    for loop, targets, body in loops:
        variant = _variant_names(targets, body)
        for call in (n for n in _inside(body) if isinstance(n, ast.Call)):
            if id(call) in seen:
                continue
            name = _dotted(call.func)
            category = None
            if name in SPAWN:
                category, what = "spawn-in-loop", "starts a process"
            elif name in NETWORK or name.startswith(NETWORK_PREFIXES):
                category, what = "network-in-loop", "makes a network call"
            elif name in PARSERS:
                invariant = not any(_names(a) & variant for a in call.args)
                if invariant:
                    category, what = "repeated-parse", "parses the same input"
            if category:
                seen.add(id(call))
                rows.append(
                    _pattern(
                        path,
                        call,
                        category,
                        f"`{name}` {what} on every pass of the loop at line {loop.lineno}",
                    )
                )
        rows.extend(_quadratic(path, loop, body))
    return rows


def _quadratic(path, loop, body):
    rows = []
    if isinstance(loop, COMPS):
        first = {}
        for g in loop.generators:
            src = ast.unparse(g.iter)
            if src in first:
                rows.append(
                    _pattern(
                        path,
                        loop,
                        "quadratic-loop",
                        f"comprehension loops over `{src}` inside a loop over `{src}`",
                    )
                )
            first.setdefault(src, g)
        return rows
    if not isinstance(loop, (ast.For, ast.AsyncFor)):
        return rows
    outer = ast.unparse(loop.iter)
    grown = {
        _dotted(n.func.value)
        for n in _inside(body)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr in GROWERS
    }
    for inner in (n for n in _inside(body) if isinstance(n, ast.For)):
        src = ast.unparse(inner.iter)
        if src == outer:
            rows.append(
                _pattern(
                    path,
                    inner,
                    "quadratic-loop",
                    f"loop over `{src}` inside a loop over `{src}`",
                )
            )
        elif src in grown:
            rows.append(
                _pattern(
                    path,
                    inner,
                    "quadratic-loop",
                    f"loop over `{src}` inside a loop that grows `{src}`",
                )
            )
    return rows


def pattern_rows(root):
    """Code-pattern rows over every non-test Python file under `root`, or one
    `lens-not-run` row when `root` tracks no Python. A file that cannot be
    parsed or read raises `DurationsFailed`: it is a file the lens did not
    read."""
    tracked = auditlib.tracked_source(root)
    if not any(rel.endswith(".py") for rel in tracked):
        return [
            lens_not_run(
                "code patterns", "no Python source; the lens reads Python only"
            )
        ]
    rows = []
    for rel in tracked:
        if not rel.endswith(".py") or auditlib.is_test_or_fixture(rel):
            continue
        try:
            with (Path(root) / rel).open(encoding="utf-8") as f:
                tree = ast.parse(f.read(), rel)
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            raise DurationsFailed(f"{rel} could not be read: {exc}") from None
        rows.extend(_file_pattern_rows(rel, tree))
    return sorted(rows, key=lambda r: (r["file"], r["line"], r["category"]))
