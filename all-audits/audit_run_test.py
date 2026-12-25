"""Tests for the sweep driver: audit run."""

import dataclasses
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).absolute().parent / "harness"))
import agy_half
import audit_run
import audits_data
import index
import pagelib
import procs
import sweep
from driver_testlib import _mkdirs, _seed_run_dir


def test_collect_from_manifest_mutation_style(tmp_path):
    """Mutation mode finds its report the same way the sweep does —
    through a manifest, never by grepping a log for a stray .html path."""
    manifests_dir, collection, reportdir = _mkdirs(
        tmp_path, "manifests_dir", "collection", "reportdir"
    )
    report = str(Path(reportdir, "report.html"))
    with Path(report).open("w") as f:
        f.write("<html>module report</html>")
    manifest = audit_run.manifest_path_for(manifests_dir, "solver_py")
    Path(manifest).parent.mkdir(parents=True, exist_ok=True)
    with Path(manifest).open("w") as f:
        json.dump({"report_path": report, "count": 1, "headline": "one finding"}, f)

    reason = audit_run.collect_from_manifest(
        manifests_dir, "solver_py", collection, "solver_py"
    )
    assert reason is None, reason
    assert Path(collection, "solver_py", "report.html").is_file()


def test_collect_from_manifest_no_manifest_or_missing_report(tmp_path):
    manifests_dir, collection = _mkdirs(tmp_path, "manifests_dir", "collection")
    assert (
        audit_run.collect_from_manifest(manifests_dir, "missing", collection, "missing")
        == "no manifest"
    )

    manifest = audit_run.manifest_path_for(manifests_dir, "ghost")
    Path(manifest).parent.mkdir(parents=True, exist_ok=True)
    with Path(manifest).open("w") as f:
        json.dump(
            {"report_path": "/no/such/report.html", "count": 0, "headline": "x"}, f
        )
    reason = audit_run.collect_from_manifest(
        manifests_dir, "ghost", collection, "ghost"
    )
    assert reason == "manifest names a missing report: /no/such/report.html"


def test_audit_prompt_whole_repo_override_and_ignore_file(tmp_path):
    prompt = audit_run.audit_prompt("dead-code", "/some/repo")
    assert prompt.startswith("/dead-code /some/repo")
    assert "ENTIRE repository" in prompt
    assert "not a git diff" in prompt
    assert "rejected" not in prompt

    tmp = str(tmp_path)
    with Path(tmp, ".audit-ignore.md").open("w") as f:
        f.write("### god object in solver.py\n- adr: docs/adr/0009-solver-shape.md\n")
    with_file = audit_run.audit_prompt("dead-code", tmp)
    assert "ENTIRE repository" in with_file
    assert "god object in solver.py" in with_file
    assert "0009-solver-shape.md" in with_file


def test_every_sweep_audit_prompt_points_at_the_existence_rule():
    harness = Path(audit_run.__file__).resolve().parent / "harness"
    rule_file = harness / "AUDIT-RUN.md"
    pointer = f"§ Whether it should exist of {rule_file}"
    without = [
        name
        for name in audits_data.AUDIT_NAMES
        if pointer not in audit_run.audit_prompt(name, "/some/repo")
    ]
    assert without == []
    assert "\n## Whether it should exist\n" in rule_file.read_text(encoding="utf-8")


def test_audit_prompt_ignore_block_names_the_new_evidence_exception(tmp_path):
    Path(tmp_path, ".audit-ignore.md").write_text("### dialog keys\n")
    prompt = audit_run.audit_prompt("dead-code", str(tmp_path))
    ignore_doc = (
        Path(audit_run.__file__).resolve().parent / "harness" / "IGNORE-FILE.md"
    )
    assert f"§ New evidence of {ignore_doc}" in prompt
    assert "\n## New evidence\n" in ignore_doc.read_text(encoding="utf-8")


def _collect_one_report(tmp_path, report_html):
    """Collect one `dead-code` report through its manifest; returns the index text."""
    tmp, srcdir = _mkdirs(tmp_path, "tmp", "srcdir")
    run = _seed_run_dir(tmp)
    ran = str(Path(srcdir, "ran"))
    Path(ran).mkdir(parents=True)
    Path(ran, "report.html").write_text(report_html)
    manifest = audit_run.manifest_path_for(run.manifests, "dead-code")
    Path(manifest).parent.mkdir(parents=True)
    Path(manifest).write_text(
        json.dumps(
            {
                "report_path": str(Path(ran, "report.html")),
                "count": 1,
                "headline": "h",
            }
        )
    )
    page = index.collect(
        run,
        "/some/repo",
        sweep.Plan(to_run=["dead-code"]),
    )
    assert Path(run.collection, "dead-code", "report.html").is_file(), "still collected"
    return Path(page).read_text()


MERMAID_REPORT = '<html><div class="vt-mermaid">flowchart LR\n A --> B</div></html>'


def test_a_report_with_a_broken_mermaid_block_shows_the_failure_in_the_index(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        pagelib, "check_mermaid", lambda path: {"total": 3, "failed": [1]}
    )
    text = _collect_one_report(tmp_path, MERMAID_REPORT)
    assert "DIAGRAM CHECK FAILED" in text and "block 2 of 3" in text


def test_a_report_with_no_mermaid_blocks_shows_no_diagram_status(tmp_path, monkeypatch):
    monkeypatch.setattr(
        pagelib, "check_mermaid", lambda path: {"total": 0, "failed": []}
    )
    text = _collect_one_report(tmp_path, MERMAID_REPORT)
    assert "DIAGRAM CHECK" not in text.upper() and "diagram check" not in text
    # A page with no `vt-mermaid` text is never even rendered.
    monkeypatch.setattr(
        pagelib,
        "check_mermaid",
        lambda path: pytest.fail("rendered a diagram-free report"),
    )
    (tmp_path / "b").mkdir()
    assert (
        "DIAGRAM CHECK"
        not in _collect_one_report(tmp_path / "b", "<html>dead-code</html>").upper()
    )


def test_a_clean_mermaid_report_shows_no_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(
        pagelib, "check_mermaid", lambda path: {"total": 2, "failed": []}
    )
    assert "FAILED" not in _collect_one_report(tmp_path, MERMAID_REPORT)


def test_a_diagram_check_that_cannot_run_is_could_not_run_never_a_pass(
    tmp_path, monkeypatch
):
    def boom(path):
        raise RuntimeError("shot-scraper is not installed")

    monkeypatch.setattr(pagelib, "check_mermaid", boom)
    text = _collect_one_report(tmp_path, MERMAID_REPORT)
    assert (
        "diagram check could not run" in text
        and "shot-scraper is not installed" in text
    )


def test_a_hung_renderer_is_could_not_run_and_the_report_is_still_collected(
    tmp_path, monkeypatch
):
    def hang(path):
        raise subprocess.TimeoutExpired("shot-scraper", 80)

    monkeypatch.setattr(pagelib, "check_mermaid", hang)
    assert "diagram check could not run" in _collect_one_report(
        tmp_path, MERMAID_REPORT
    )


def test_the_could_not_run_reason_is_html_escaped_in_the_index(tmp_path, monkeypatch):
    def boom(path):
        raise RuntimeError("shot-scraper failed (1): <script>x</script>")

    monkeypatch.setattr(pagelib, "check_mermaid", boom)
    text = _collect_one_report(tmp_path, MERMAID_REPORT)
    assert "&lt;script&gt;x&lt;/script&gt;" in text and "<script>x</script>" not in text


def test_sweep_prompt_excludes_the_scratch_tree_that_holds_earlier_reports():
    assert "any .scratch/ tree" in audit_run.audit_prompt("dead-code", "/some/repo")


def test_sweep_prompt_carries_the_shared_no_open_instruction():
    assert audit_run.NO_OPEN_INSTRUCTION in audit_run.audit_prompt(
        "dead-code", "/some/repo"
    )


# One case per `Backend` hook, each with the answer that can witness its guard.
PRE_START_HOOKS = {
    # `run_one` asks this only for a missing manifest, so the guard is
    # `run_one`'s: a hook that always answers witnesses it. agy's own says
    # nothing on an empty log.
    "why_no_manifest": lambda log_path: "denied: mcp",
    # `run_one` asks this after every run, so the guard is the hook's own.
    "also_wrong": agy_half.backend("1").also_wrong,
}


def test_every_backend_hook_has_a_pre_start_case():
    hooks = {f.name for f in dataclasses.fields(procs.Backend)} - {"name", "launch"}
    assert set(PRE_START_HOOKS) == hooks


@pytest.mark.parametrize("hook", PRE_START_HOOKS)
def test_a_reason_from_before_the_child_started_is_the_whole_outcome(tmp_path, hook):
    """#2731: `run_one` creates the log before `launch`, so a hook that reads
    the log of a child that never ran can append a false clause (#2637)."""
    outlogs, manifests = _mkdirs(tmp_path, "outlogs", "manifests")
    reason = "`agy` was not started"
    backend = procs.Backend(
        "agy", lambda prompt, repo, log: reason, **{hook: PRE_START_HOOKS[hook]}
    )

    got = audit_run.run_one(
        "dead-code", str(tmp_path), outlogs, manifests, backend=backend
    )

    assert got == reason


@pytest.mark.parametrize(
    ("written", "gap"),
    [
        ("part A not run", "part A not run"),
        ("", "a part did not run (gap.txt is empty)"),
    ],
)
def test_stamp_gap_states_the_gap_in_the_manifest_and_once_in_the_report(
    tmp_path, written, gap
):
    manifests, report_dir = _mkdirs(tmp_path, "manifests", "report")
    report = Path(report_dir, "report.html")
    report.write_text("<html><body>rows</body></html>")
    Path(report_dir, "gap.txt").write_text(written)
    manifest = Path(audit_run.manifest_path_for(manifests, "dead-code"))
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({"report_path": str(report)}))
    audit_run.stamp_gap(manifests, "dead-code")
    audit_run.stamp_gap(manifests, "dead-code")
    assert json.loads(manifest.read_text())["gap"] == gap
    text = report.read_text()
    assert text.count(gap) == 1 and text.endswith("</div>\n</body></html>"), text


def test_a_manifest_path_survives_the_round_trip_the_resume_makes():
    """The resume reads the path back out of the prompt: a space in it must not cut it."""
    path = "/tmp/an out dir/manifests/dead-code/manifest.json"
    prompt = audit_run.manifest_instruction(path)
    assert agy_half._MANIFEST_PATH.search(prompt).group(1) == path
