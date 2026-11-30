"""End-to-end test for spec #1968: the polish audit.

The spec's acceptance criteria, driven through the entry points a person and a
sweep reach, on throwaway repos whose `origin` names a github repo:

- where it runs: the driver plans `polish-audit` on each of the four repos it
  names and reports every other repo "not applicable"; the skill's own first
  step (`auditlib.py --repo-applicable`) answers the same by exit code;
- the default sweep: `polish-audit` is in it, and the prompt it is started with
  never asks for the driven lens;
- the lenses: every one of the four repos now plans all four read-only lenses
  (each has a sibling entry), and any other repo skips the siblings lens with a
  reason;
- the report form: a findings file holding one row per lens, the driven one
  observed, passes `polish.py check`; a row with no lens fails it, and on a
  fork-owned repo a row outside the `merge=ours` paths fails it.

What a green run does NOT cover (the seam, `bash tests/all.sh`, is blind to it):
- whether a model follows the lens briefs on a real repo: the read-only lenses
  were run once by hand on penpa-edit (#2083) and the driven lens on
  sudokupad-scripts (#2085), with their findings on those tickets;
- the driven lens against a live page: nothing here opens a browser;
- the harness behaviours around a sweep (#925).
"""

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "all-audits"))
import driver  # noqa: E402

AUDITLIB = os.path.join(ROOT, "all-audits", "harness", "auditlib.py")
POLISH = os.path.join(ROOT, "polish-audit", "polish.py")
FOUR = (
    "sudokupad-scripts",
    "penpa-edit",
    "twitch-rules-scroller",
    "sudokumaker-custom-constraints",
)


def _git(*args):
    subprocess.run(["git", *args], check=True, env=driver.scrubbed_env())


def _repo(tmp_path, remote):
    path = str(tmp_path / f"wt-{remote}")
    os.makedirs(path)
    _git("-C", path, "init", "-q")
    with open(os.path.join(path, "app.js"), "w") as f:
        f.write("x\n")
    _git("-C", path, "add", "app.js")
    _git("-C", path, "remote", "add", "origin", f"https://github.com/caneff/{remote}.git")
    return path


def _run(*argv):
    return subprocess.run([sys.executable, *argv], capture_output=True, text=True)


def test_polish_audit_runs_on_the_four_repos_and_nowhere_else(tmp_path):
    cache = str(tmp_path / "cache")
    os.makedirs(cache)
    for name in (*FOUR, "agent-skills"):
        repo = _repo(tmp_path, name)
        plan = driver.plan_sweep(repo, ["polish-audit"], force=True, base=cache)
        gate = _run(AUDITLIB, "--repo-applicable", "polish-audit", repo)
        if name in FOUR:
            assert plan.to_run == ["polish-audit"], (name, plan)
            assert (gate.returncode, gate.stdout) == (0, "applicable\n"), gate
        else:
            assert name in plan.not_applicable["polish-audit"], plan
            assert gate.returncode == 3, gate
            assert gate.stdout.startswith(f"not applicable: repo {name}"), gate


def test_the_default_sweep_holds_polish_audit_and_never_its_driven_lens(tmp_path):
    from audits_data import SHORT_SET

    assert "polish-audit" in driver.AUDIT_NAMES
    assert "polish-audit" not in SHORT_SET
    prompt = driver.audit_prompt("polish-audit", _repo(tmp_path, "penpa-edit"))
    assert prompt.startswith("/polish-audit "), prompt
    assert "/polish-audit driven" not in prompt, prompt


def test_each_of_the_four_repos_plans_every_read_only_lens(tmp_path):
    for name in FOUR:
        out = _run(POLISH, "lenses", name)
        assert out.returncode == 0, out
        assert "skip" not in out.stdout, (name, out.stdout)
        assert len(out.stdout.splitlines()) == 4, out.stdout
    other = _run(POLISH, "lenses", "agent-skills")
    assert "siblings" in other.stdout and "skip" in other.stdout, other.stdout


def _row(lens, file="docs/ui/a.js", **over):
    row = {
        "bucket": "verified",
        "file": file,
        "line": 3,
        "category": "text-vs-code",
        "summary": "s",
        "failure": "f",
        "extra": {
            "lens": lens,
            "evidence": [f"{file}:3", "AGENTS.md:1"],
            "change": "c",
            "size": "S",
            "adjacent_issue": None,
        },
    }
    row.update(over)
    return row


def _write(tmp_path, rows):
    path = tmp_path / "findings.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return str(path)


def test_a_findings_file_with_every_lens_passes_the_check(tmp_path):
    driven = _row("driven", bucket="observed", category="dead-control")
    driven["extra"].update(did="clicked Undo", saw="no change", evidence=[])
    rows = [_row(lens) for lens in ("users-read", "siblings", "tooling", "docs")]
    good = _run(POLISH, "check", _write(tmp_path, [*rows, driven]))
    assert good.returncode == 0, good.stdout

    lensless = _row("docs")
    del lensless["extra"]["lens"]
    bad = _run(POLISH, "check", _write(tmp_path, [lensless]))
    assert bad.returncode == 1 and "lens" in bad.stdout, bad.stdout

    fork = tmp_path / "fork"
    fork.mkdir()
    (fork / ".gitattributes").write_text("docs/ui/** merge=ours\n")
    upstream = _row("docs", file="docs/js/class_p.js")
    out = _run(POLISH, "check", _write(tmp_path, [upstream]), "--root", str(fork))
    assert out.returncode == 1 and "class_p.js" in out.stdout, out.stdout
