"""End-to-end test for spec #2011: dead-code and type-tightness read
JavaScript, and every suppression needs a reason.

Each landed slice's public entry, driven the way a sweep reaches it:

- the sweep plans dead-code and type-tightness on a JavaScript-only repo, and
  still plans them on a Python-only one; docstring-coverage stays Python; no
  audit carries `python_only` (#2072);
- dead-code's CLI reports knip's unused files and exports on the JS fixture,
  and a missing knip is a failed audit, not an empty one (#2074);
- type-tightness's CLI reports the compiler's loose JS types on the typed
  fixture, and a missing tsc is a failed audit, not an empty one (#2075);
- type-tightness's repo scan flags a suppression with no reason in Python,
  shell and JS, and passes one that states its reason (#2076).

#2073 (error-handling judges shell) is not in this spec's integration PR, by
Chris's ruling of 2026-11-29: it waits on spec-2010's shellcheck pin.

What a green run does NOT cover (the seam is blind to it): whether a model
follows dead-code's and type-tightness's SKILL.md judgment passes on a real JS
repo (the hand runs attached to #2074 and #2075 are that check), and the
`.audit-ignore.md` path, which reaches an audit only through the driver's
prompt to `claude`.
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _env(**extra):
    return {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, **extra}


def _cli(rel, *args, **env):
    return subprocess.run([sys.executable, str(ROOT / rel), *args], capture_output=True,
                          text=True, env=_env(**env), timeout=300)


def _rows(proc):
    assert proc.returncode == 0, proc.stderr
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


def _git_repo(path, files):
    path.mkdir()
    for name, text in files.items():
        (path / name).write_text(text)
    for cmd in (["init", "-q"], ["add", "."]):
        subprocess.run(["git", "-C", str(path), *cmd], check=True, env=_env())
    return str(path)


def _driver():
    sys.path.insert(0, str(ROOT / "all-audits"))
    spec = importlib.util.spec_from_file_location("driver_e2e_2011", ROOT / "all-audits" / "driver.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _tools():
    if not (ROOT / "node_modules" / ".bin" / "knip").exists():
        subprocess.run(["npm", "ci", "--silent", "--ignore-scripts"], cwd=ROOT, check=True)


def test_the_sweep_plans_the_widened_audits_by_the_repo_s_languages(tmp_path):
    driver = _driver()
    from audits_data import AUDITS
    assert not any("python_only" in a for a in AUDITS)
    cache = tmp_path / "cache"
    cache.mkdir()
    js = _git_repo(tmp_path / "js", {"app.js": "export const a = 1;\n"})
    py = _git_repo(tmp_path / "py", {"app.py": "A = 1\n"})
    js_plan = driver.plan_sweep(js, list(driver.AUDIT_NAMES), force=True, base=str(cache))
    py_plan = driver.plan_sweep(py, list(driver.AUDIT_NAMES), force=True, base=str(cache))
    for name in ("dead-code", "type-tightness"):
        assert name in js_plan.to_run and name not in js_plan.not_applicable, name
        assert name in py_plan.to_run, name
    assert js_plan.not_applicable.get("docstring-coverage") == "JavaScript"
    assert "docstring-coverage" in py_plan.to_run


def test_dead_code_reports_unused_javascript_and_fails_loud_without_knip(tmp_path):
    _tools()
    fixture = ROOT / "dead-code" / "fixtures" / "js"
    rows = _rows(_cli("dead-code/audit.py", "--knip", str(fixture)))
    got = sorted((r["file"], r["category"], r["summary"].split("'")[1]) for r in rows)
    want = sorted(tuple(x) for x in json.loads((fixture / "answer-key.json").read_text())["mechanical"])
    assert got == want
    missing = _cli("dead-code/audit.py", "--knip", str(fixture), KNIP_BIN=str(tmp_path / "none"))
    assert missing.returncode != 0 and missing.stdout == ""
    assert "knip is not installed" in missing.stderr, missing.stderr


def test_type_tightness_reports_loose_javascript_and_fails_loud_without_tsc(tmp_path):
    _tools()
    fixture = ROOT / "type-tightness" / "fixtures" / "js-typed"
    rows = _rows(_cli("type-tightness/audit.py", "--js", str(fixture)))
    got = sorted((r["file"], r["line"], r["category"]) + ((r["summary"].split("'")[1],)
                 if r["category"] == "implicit-any" else ()) for r in rows)
    want = sorted(tuple(x) for x in json.loads((fixture / "answer-key.json").read_text())["mechanical"])
    assert got == want
    missing = _cli("type-tightness/audit.py", "--js", str(fixture), TSC_BIN=str(tmp_path / "none"))
    assert missing.returncode != 0 and missing.stdout == ""
    assert "tsc is not installed" in missing.stderr, missing.stderr


def test_every_suppression_without_a_reason_is_a_finding_in_each_language(tmp_path):
    repo = _git_repo(tmp_path / "repo", {
        "a.py": "import os  # noqa: F401\nimport re  # noqa: F401  # re-exported for callers\n",
        "b.sh": "#!/bin/bash\n# shellcheck disable=SC2086\necho $1\n"
                "# shellcheck disable=SC2086  # word splitting wanted: flags list\necho $2\n",
        "c.js": "// eslint-disable-next-line no-console\nconsole.log(1);\n"
                "// eslint-disable-next-line no-console -- the CLI's one output line\nconsole.log(2);\n",
    })
    flagged = sorted((r["file"], r["line"]) for r in _rows(_cli("type-tightness/audit.py", repo)))
    assert flagged == [("a.py", 1), ("b.sh", 2), ("c.js", 1)], flagged
