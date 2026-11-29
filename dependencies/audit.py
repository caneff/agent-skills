#!/usr/bin/env python3
"""Pass one of dependencies: tool output in, findings rows out.

Python: `deptry` (unused, undeclared) and `pip-audit` (advisories). JavaScript:
`knip` (unused, undeclared; its code half is `dead-code`'s) and `npm audit`
(advisories). Both ecosystems: a dependency more than one major version behind
(`npm outdated --json`, `pip list --outdated --format json`).

Every parser is pure: a tool's captured stdout in, `auditlib.finding` rows out,
every row `bucket: unsure`. The judgment pass (SKILL.md) assigns the bucket,
decides whether an advisory's code path is reached, and finds two dependencies
doing one job. A tool that is missing, exits abnormally or prints something
that is not its report raises `ToolFailed`: never an empty list, because a
tool that did not run says nothing about the dependencies (defect class 1).

ponytail: `deptry` and `pip-audit` are found on PATH, not pinned by this repo
yet (the dev-group pin awaits Chris); `knip` is the lockfile's own.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "all-audits", "harness")
)
import auditlib

REACHABILITY = "not determined"


class ToolFailed(RuntimeError):
    """A tool did not produce its report. Names the tool."""


def _load(text, tool, want):
    """`text` parsed as JSON, which must be a `want` (dict or list) — else
    `ToolFailed` naming `tool`."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ToolFailed(f"{tool} output is not JSON ({exc}): {text[:200]!r}") from None
    if not isinstance(data, want):
        raise ToolFailed(f"{tool} output is not its report: {text[:200]!r}")
    return data


def _row(file, line, category, summary, **extra):
    return auditlib.finding("unsure", file, line, category, summary, **extra)


def parse_knip(text):
    """knip's dependency half: `dependencies`/`devDependencies` are unused,
    `unlisted` is undeclared. Exports, types and files are `dead-code`'s."""
    try:
        issues = _load(text, "knip", dict)["issues"]
        rows = []
        for issue in issues:
            for key in ("dependencies", "devDependencies"):
                rows.extend(
                    _row(
                        issue["file"],
                        item.get("line", 1),
                        "unused-dependency",
                        f"unused dependency '{item['name']}'",
                    )
                    for item in issue.get(key, [])
                )
            rows.extend(
                _row(
                    issue["file"],
                    item.get("line", 1),
                    "undeclared-dependency",
                    f"undeclared dependency '{item['name']}'",
                )
                for item in issue.get("unlisted", [])
            )
    except (KeyError, TypeError, AttributeError) as exc:
        raise ToolFailed(f"knip output is not its JSON report ({exc!r})") from None
    return rows


# deptry codes: DEP001 missing, DEP002 unused, DEP003 transitive (imported,
# declared only through another package). DEP004 (misplaced dev) and DEP005
# (standard library) are not this audit's.
_DEPTRY = {
    "DEP001": ("undeclared-dependency", "undeclared dependency"),
    "DEP003": ("undeclared-dependency", "undeclared (transitive-only) dependency"),
    "DEP002": ("unused-dependency", "unused dependency"),
}


def parse_deptry(text):
    """deptry's `--json-output` list: one row per DEP001/DEP002/DEP003."""
    try:
        rows = []
        for item in _load(text, "deptry", list):
            if item["error"]["code"] not in _DEPTRY:
                continue
            category, label = _DEPTRY[item["error"]["code"]]
            loc = item["location"]
            rows.append(
                _row(
                    loc["file"],
                    loc.get("line") or 1,
                    category,
                    f"{label} '{item['module']}'",
                    code=item["error"]["code"],
                )
            )
    except (KeyError, TypeError) as exc:
        raise ToolFailed(f"deptry output is not its JSON report ({exc!r})") from None
    return rows


def parse_pip_audit(text, manifest="pyproject.toml"):
    """pip-audit's `-f json`: one row per vulnerable package."""
    try:
        rows = []
        for dep in _load(text, "pip-audit", dict)["dependencies"]:
            vulns = dep.get("vulns", [])
            if not vulns:
                continue
            ids = [v["id"] for v in vulns]
            fixes = sorted({f for v in vulns for f in v.get("fix_versions", [])})
            rows.append(
                _row(
                    manifest,
                    1,
                    "vulnerable-dependency",
                    f"vulnerable dependency '{dep['name']}' {dep['version']}: "
                    + ", ".join(ids),
                    advisories=len(vulns),
                    ids=ids,
                    fix=fixes[-1] if fixes else None,
                    reachability=REACHABILITY,
                )
            )
    except (KeyError, TypeError) as exc:
        raise ToolFailed(f"pip-audit output is not its JSON report ({exc!r})") from None
    return rows


def parse_npm_audit(text, manifest="package.json"):
    """`npm audit --json` (report version 2): one row per vulnerable package,
    counting the advisories that name it directly."""
    try:
        rows = []
        for name, vuln in _load(text, "npm audit", dict)["vulnerabilities"].items():
            advisories = [v for v in vuln["via"] if isinstance(v, dict)]
            fix = vuln.get("fixAvailable")
            titles = "; ".join(a["title"] for a in advisories[:2])
            rows.append(
                _row(
                    manifest,
                    1,
                    "vulnerable-dependency",
                    f"vulnerable dependency '{name}' ({vuln['severity']}): {titles}"
                    if titles
                    else f"vulnerable dependency '{name}' ({vuln['severity']}), via another package",
                    severity=vuln["severity"],
                    advisories=len(advisories),
                    fix=fix["version"] if isinstance(fix, dict) else None,
                    direct=bool(vuln.get("isDirect")),
                    reachability=REACHABILITY,
                )
            )
    except (KeyError, TypeError) as exc:
        raise ToolFailed(f"npm audit output is not its JSON report ({exc!r})") from None
    return rows


def _major(version):
    return int(version.lstrip("v").split(".")[0])


def _outdated_row(manifest, name, have, latest):
    return _row(
        manifest,
        1,
        "outdated-dependency",
        f"dependency '{name}' is {_major(latest) - _major(have)} major versions behind: {have} -> {latest}",
        have=have,
        latest=latest,
    )


def parse_npm_outdated(text, manifest="package.json"):
    """`npm outdated --json`: a package more than one major behind. `current`
    is absent before `npm install`; `wanted` stands in for it."""
    try:
        return [
            _outdated_row(manifest, name, have, info["latest"])
            for name, info in _load(text, "npm outdated", dict).items()
            if _major(info["latest"])
            - _major(have := info.get("current") or info["wanted"])
            > 1
        ]
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ToolFailed(
            f"npm outdated output is not its JSON report ({exc!r})"
        ) from None


def parse_pip_outdated(text, manifest="pyproject.toml"):
    """`pip list --outdated --format json`: a package more than one major behind."""
    try:
        return [
            _outdated_row(manifest, p["name"], p["version"], p["latest_version"])
            for p in _load(text, "pip list --outdated", list)
            if _major(p["latest_version"]) - _major(p["version"]) > 1
        ]
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ToolFailed(
            f"pip list --outdated output is not its report ({exc!r})"
        ) from None


def run_tool(name, args, cwd, ok, path=None):
    """Run `name` (found on `path`, default PATH) and return its stdout.
    Absent from PATH, unable to start, or an exit outside `ok` raises
    `ToolFailed` naming the tool."""
    found = shutil.which(name, path=path)
    if not found:
        raise ToolFailed(
            f"{name} is not on PATH; install it (this audit never downloads it)"
        )
    try:
        done = subprocess.run(
            [found, *args], cwd=cwd, capture_output=True, text=True, check=False
        )
    except OSError as exc:
        raise ToolFailed(f"{name} at {found} could not start: {exc}") from None
    if done.returncode not in ok:
        raise ToolFailed(
            f"{name} exited {done.returncode}: {done.stderr.strip()[:500]}"
        )
    return done.stdout


def _knip_package_root(root):
    spec = importlib.util.spec_from_file_location(
        "dead_code_audit",
        os.path.join(os.path.dirname(__file__), "..", "dead-code", "audit.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        return mod._package_root(root)
    except mod.KnipFailed as exc:
        raise ToolFailed(str(exc)) from None


def _run_python(root, path):
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "deptry.json")
        run_tool("deptry", [".", "--json-output", out], root, ok=(0, 1), path=path)
        if not os.path.isfile(out):
            raise ToolFailed("deptry wrote no --json-output file")
        with open(out, encoding="utf-8") as f:
            rows = parse_deptry(f.read())
    rows += parse_pip_audit(
        run_tool(
            "pip-audit",
            ["-f", "json", "--progress-spinner", "off", "."],
            root,
            ok=(0, 1),
            path=path,
        )
    )
    return rows


def _run_js(root, path):
    project = _knip_package_root(root)
    knip = auditlib.node_tool("knip", "KNIP_BIN")
    done = auditlib.run_node_tool(knip, ["--reporter", "json"], project, ToolFailed)
    if done.returncode not in (0, 1):
        raise ToolFailed(f"knip exited {done.returncode}: {done.stderr.strip()[:500]}")
    rows = parse_knip(done.stdout)
    rows += parse_npm_audit(
        run_tool("npm", ["audit", "--json"], project, ok=(0, 1), path=path)
    )
    rows += parse_npm_outdated(
        run_tool("npm", ["outdated", "--json"], project, ok=(0, 1), path=path)
    )
    return rows


def run_audit(root, path=None):
    """Every pass for the ecosystems `root` declares: Python when it holds a
    `pyproject.toml` or `requirements.txt`, JavaScript when it holds a
    `package.json`. Any tool failing fails the whole run; a repo that declares
    neither fails too, since "no dependencies audited" is not "none found"."""
    py = any(
        os.path.isfile(os.path.join(root, f))
        for f in ("pyproject.toml", "requirements.txt")
    )
    js = os.path.isfile(os.path.join(root, "package.json"))
    if not (py or js):
        raise ToolFailed(
            f"no pyproject.toml, requirements.txt or package.json in {root}"
        )
    rows = []
    if py:
        rows += _run_python(root, path)
    if js:
        rows += _run_js(root, path)
    return rows


_PARSERS = {
    "knip": parse_knip,
    "deptry": parse_deptry,
    "pip-audit": parse_pip_audit,
    "npm-audit": parse_npm_audit,
    "npm-outdated": parse_npm_outdated,
    "pip-outdated": parse_pip_outdated,
}


def main(argv):
    try:
        if argv[1:2] == ["--run"] and len(argv) == 3:
            rows = run_audit(os.path.realpath(argv[2]))
        elif len(argv) == 3 and argv[1] in _PARSERS:
            with open(argv[2], encoding="utf-8") as f:
                rows = _PARSERS[argv[1]](f.read())
        else:
            print(
                "usage: audit.py --run <repo> | <knip|deptry|pip-audit|npm-audit|npm-outdated|pip-outdated> <captured-output-file>",
                file=sys.stderr,
            )
            sys.exit(1)
    except ToolFailed as exc:
        print(f"dependencies: {exc}", file=sys.stderr)
        sys.exit(2)
    for row in rows:
        print(json.dumps(row))


if __name__ == "__main__":
    main(sys.argv)
