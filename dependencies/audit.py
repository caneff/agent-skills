#!/usr/bin/env python3
"""Pass one of dependencies: tool output in, findings rows out.

Python: `deptry` (unused, undeclared) and `pip-audit` (advisories, over the
locked or pinned set: `uv export` of `uv.lock`, else `requirements.txt`).
JavaScript: `knip` (unused, undeclared; its code half is `dead-code`'s) and
`npm audit` (advisories). Both ecosystems: a dependency more than one major
version behind (`npm outdated --json`; `uv pip list --outdated --format json`
over the project's `.venv`).

Every parser is pure: a tool's captured stdout in, `auditlib.finding` rows out,
every row `bucket: unsure`. The judgment pass (SKILL.md) assigns the bucket,
decides whether an advisory's code path is reached, and finds two dependencies
doing one job. A tool that is missing, exits abnormally or prints something
that is not its report raises `ToolFailed`: never an empty list, because a
tool that did not run says nothing about the dependencies (defect class 1).

ponytail: `deptry` and `pip-audit` are pinned in this repo's dev group and
found through `auditlib.python_tool` (its `.venv/bin`); `knip` is the
lockfile's own.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "all-audits" / "harness")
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


def _registry_major(version):
    """`version`'s major, or None when it is no registry version: npm prints
    `git` (or nothing) for a dependency the registry does not hold."""
    try:
        return _major(version)
    except (AttributeError, ValueError):
        return None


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
    is absent before `npm install`; `wanted` stands in for it. A git or
    unregistered dependency (`latest` is `git` or absent) has no gap to
    measure: it gets a row saying so, never a failed audit."""
    rows = []
    try:
        report = _load(text, "npm outdated", dict)
        if "error" in report:
            raise KeyError("error")
        for name, info in report.items():
            if not isinstance(info, dict):
                raise TypeError(f"{name}: {info!r}")
            if not ("current" in info or "wanted" in info):
                raise KeyError(f"{name}: no current or wanted")
            have = info.get("current") or info.get("wanted")
            latest = info.get("latest")
            new, old = _registry_major(latest), _registry_major(have)
            if new is None or old is None:
                rows.append(
                    _row(
                        manifest,
                        1,
                        "outdated-dependency",
                        f"dependency '{name}' has no registry version to compare "
                        f"({have} -> {latest}): its major gap is not checked",
                        have=have,
                        latest=latest,
                    )
                )
            elif new - old > 1:
                rows.append(_outdated_row(manifest, name, have, latest))
    except (KeyError, TypeError, AttributeError) as exc:
        raise ToolFailed(
            f"npm outdated output is not its JSON report ({exc!r})"
        ) from None
    return rows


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
    if not found and Path(name).is_absolute():
        raise ToolFailed(
            f"{name} is not installed; run `uv sync` in ~/.agents/skills "
            "(this audit never downloads it)"
        )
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
    return _stdout(name, done, ok)


def _stdout(name, done, ok):
    """`done`'s stdout when it exited in `ok`, else `ToolFailed` naming `name`."""
    if done.returncode not in ok:
        raise ToolFailed(
            f"{name} exited {done.returncode}: {done.stderr.strip()[:500]}"
        )
    return done.stdout


def _pinned_set(root, tmp, path):
    """The requirements file pip-audit reads: `uv.lock` exported to `tmp`,
    else the repo's `requirements.txt`. Auditing the declared set needs no
    venv; a repo with neither has no pinned set to audit, and fails."""
    if (Path(root) / "uv.lock").is_file():
        out = Path(tmp) / "requirements.txt"
        run_tool(
            "uv",
            [
                "export",
                "--frozen",
                "--no-hashes",
                "--no-emit-project",
                "--no-emit-workspace",
                "--quiet",
                "-o",
                str(out),
            ],
            root,
            ok=(0,),
            path=path,
        )
        if not out.is_file():
            raise ToolFailed("uv export wrote no requirements file")
        return str(out)
    req = Path(root) / "requirements.txt"
    if req.is_file():
        return str(req)
    raise ToolFailed(
        f"pip-audit needs a uv.lock or requirements.txt in {root} to audit the "
        "pinned set; there is neither"
    )


def _pinned(name, env_var, path):
    """`name` for `run_tool`: the skills repo's pinned copy, unless a caller
    passes its own `path` to search (a test's fake tools)."""
    return name if path is not None else auditlib.python_tool(name, env_var)


def _run_python(root, path):
    manifest = (
        "pyproject.toml"
        if (Path(root) / "pyproject.toml").is_file()
        else "requirements.txt"
    )
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "deptry.json"
        run_tool(
            _pinned("deptry", "DEPTRY_BIN", path),
            [".", "--json-output", str(out)],
            root,
            ok=(0, 1),
            path=path,
        )
        if not out.is_file():
            raise ToolFailed("deptry wrote no --json-output file")
        rows = parse_deptry(out.read_text(encoding="utf-8"))
        rows += parse_pip_audit(
            run_tool(
                _pinned("pip-audit", "PIP_AUDIT_BIN", path),
                [
                    "-r",
                    _pinned_set(root, tmp, path),
                    "--no-deps",
                    "--disable-pip",
                    "-f",
                    "json",
                    "--progress-spinner",
                    "off",
                ],
                root,
                ok=(0, 1),
                path=path,
            ),
            manifest,
        )
    venv = Path(root) / ".venv"
    if not venv.is_dir():
        # A sweep's fresh checkout has no .venv. The outdated check lists the
        # installed set, so it says it did not run instead of failing the
        # deptry and pip-audit rows already in hand.
        rows.append(
            _row(
                manifest,
                1,
                "outdated-dependency",
                "dependencies 'Python' not checked for major-version lag: "
                "no .venv to list (run `uv sync` and rerun to check)",
            )
        )
        return rows
    # --no-offline: offline (UV_OFFLINE) uv lists nothing outdated and exits
    # 0, which would read as "none behind"; unreachable, it exits 2.
    rows += parse_pip_outdated(
        run_tool(
            "uv",
            [
                "pip",
                "list",
                "--outdated",
                "--no-offline",
                "--format",
                "json",
                "--python",
                str(venv),
            ],
            root,
            ok=(0,),
            path=path,
        ),
        manifest,
    )
    return rows


def _run_js(root, path):
    """`root` holds the package.json (`run_audit` checked), so every tool
    runs there."""
    knip = auditlib.node_tool("knip", "KNIP_BIN")
    done = auditlib.run_tool(knip, ["--reporter", "json"], root, ToolFailed)
    rows = parse_knip(_stdout("knip", done, (0, 1)))
    rows += parse_npm_audit(
        run_tool("npm", ["audit", "--json"], root, ok=(0, 1), path=path)
    )
    rows += parse_npm_outdated(
        run_tool("npm", ["outdated", "--json"], root, ok=(0, 1), path=path)
    )
    return rows


def run_audit(root, path=None):
    """Every pass for the ecosystems `root` declares: Python when it holds a
    `pyproject.toml` or `requirements.txt`, JavaScript when it holds a
    `package.json`. Any tool failing fails the whole run; a repo that declares
    neither fails too, since "no dependencies audited" is not "none found"."""
    py = any((Path(root) / f).is_file() for f in ("pyproject.toml", "requirements.txt"))
    js = (Path(root) / "package.json").is_file()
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


def main(argv):
    if argv[1:2] != ["--run"] or len(argv) != 3:
        print("usage: audit.py --run <repo>", file=sys.stderr)
        sys.exit(1)
    try:
        rows = run_audit(os.path.realpath(argv[2]))
    except ToolFailed as exc:
        print(f"dependencies: {exc}", file=sys.stderr)
        sys.exit(2)
    for row in rows:
        print(json.dumps(row))


if __name__ == "__main__":
    main(sys.argv)
