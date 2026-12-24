"""Tests for the sweep driver: sweep record ignore."""

import json
from pathlib import Path

import audit_run
import audits_data
import fixture_identity
import ignore_match
import index
import pytest
import sweep
from driver_testlib import (
    _bodies,
    _finding,
    _findings_file,
    _git_out,
    _init_git_repo,
    _mkdirs,
    _multi,
    _multi_fixture,
    _record_env,
)


def _stored_log(tmp, name, audit):
    root = str(Path(tmp, "data", "all-audits", name))
    return Path(
        root,
        sorted(p.name for p in Path(root).iterdir())[-1],
        "logs",
        audit + ".log",
    ).read_text()


def test_record_counts_what_the_ignore_file_suppressed(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    Path(a, ".audit-ignore.md").write_text("- src/mod1.py: rejected\n")
    _git_out(a, "add", ".audit-ignore.md")
    _git_out(a, *fixture_identity.c_args(), "commit", "-q", "-m", "ignore")
    _git_out(a, "push", "-q", "origin", "main")
    r = _multi([a], env, **_record_env(tmp, [_finding(1)], FAKE_CLAUDE_SUPPRESSED="7"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Suppressed by .audit-ignore.md: 7" in _bodies(env)
    assert 'Also put "suppressed" in the manifest' in _stored_log(
        tmp, "alpha", "dead-code"
    )


def test_no_suppressed_count_is_asked_for_without_an_ignore_file(tmp_path):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi([a], env, **_record_env(tmp, [_finding(1)]))
    assert r.returncode == 0, r.stdout + r.stderr
    log = _stored_log(tmp, "alpha", "dead-code")
    assert "prompt=" in log and '"suppressed"' not in log, log[:400]


def _sweep_with_ignore(tmp, ignore, rows, only="dead-code", expect=0, **extra):
    """One `multi` sweep of a repo whose `.audit-ignore.md` is `ignore`, its
    dead-code audit writing `rows`; returns (completed process, env)."""
    (a,), env = _multi_fixture(tmp, ["alpha"])
    Path(a, ".audit-ignore.md").write_text(ignore)
    _git_out(a, "add", ".audit-ignore.md")
    _git_out(a, *fixture_identity.c_args(), "commit", "-q", "-m", "ignore")
    _git_out(a, "push", "-q", "origin", "main")
    r = _multi([a], env, "--only", only, **_record_env(tmp, rows, **extra))
    assert r.returncode == expect, r.stdout + r.stderr
    return r, env


def _stored_rows(tmp, name, audit="dead-code"):
    """The rows of alpha's stored `audit` log called `name`."""
    root = Path(tmp, "data", "all-audits", "alpha")
    path = next(root.iterdir()) / "collection" / audit / name
    return [json.loads(line) for line in path.read_text().splitlines()]


_WHY_ROWS = [
    _finding(1, category="inferable-why"),
    _finding(2, category="restatement"),
    _finding(3, bucket="keep", category="why"),
]


_WHY_ENTRY = "### cut reason comments as inferable-why\n- reason: they say why\n"


def test_a_match_line_drops_only_its_audit_and_category_from_log_and_record(tmp_path):
    tmp = str(tmp_path)
    ignore = (
        _WHY_ENTRY
        + "- match: comment-audit inferable-why\n"
        + "- match: comment-audit why\n"  # keep rows are never dropped
        + "- match: duplication restatement\n"  # another audit's category
    )
    r, env = _sweep_with_ignore(tmp, ignore, _WHY_ROWS, only="comment-audit")
    body = _bodies(env)
    assert "unused helper number 1" not in body, body
    assert "unused helper number 2" in body and "unused helper number 3" in body
    assert "## Findings (2)" in body
    assert "Dropped by .audit-ignore.md match lines: 1" in body
    assert [
        row["line"] for row in _stored_rows(tmp, "findings.jsonl", "comment-audit")
    ] == [12, 13]
    (dropped,) = _stored_rows(tmp, "findings.ignored.jsonl", "comment-audit")
    assert dropped["entry"] == "cut reason comments as inferable-why"
    assert dropped["row"] == _WHY_ROWS[0]
    assert "[comment-audit] dropped 1 finding(s)" in r.stdout, r.stdout


def test_a_path_glob_limits_the_drop_to_matching_files(tmp_path):
    tmp = str(tmp_path)
    rows = [
        _finding(1, file="live/a.mjs"),
        _finding(2, file="live/deep/b.mjs"),
        _finding(3, file="lib/c.mjs"),
    ]
    _sweep_with_ignore(
        tmp, "### live helpers\n- match: dead-code unused live/*\n", rows
    )
    assert [r["file"] for r in _stored_rows(tmp, "findings.jsonl")] == ["lib/c.mjs"]


@pytest.mark.parametrize(
    "line",
    [
        "- match: dead-code",
        "- match: dead-code unused live/* trailing",
        "- match: no-such-audit unused",
        "- match dead-code unused",
        "- Match: dead-code unused",
        "  * matches: dead-code unused",
        "1. match: dead-code unused",
        "2) match dead-code unused",
        "> - match: dead-code unused",
    ],
)
def test_a_malformed_match_line_is_reported_and_drops_nothing(tmp_path, line):
    tmp = str(tmp_path)
    r, env = _sweep_with_ignore(tmp, f"### broken\n{line}\n", [_finding(1)])
    body = _bodies(env)
    assert "unused helper number 1" in body
    assert "match line(s) in .audit-ignore.md that drop nothing" in body, body
    assert f"line 2: `{line.strip()}`" in body, body
    assert "drops nothing" in r.stdout and line.strip() in r.stdout, r.stdout


def test_a_malformed_match_line_files_a_record_even_with_no_findings(tmp_path):
    tmp = str(tmp_path)
    _, env = _sweep_with_ignore(tmp, "### broken\n- match: dead-code\n", [])
    assert "match line(s) in .audit-ignore.md that drop nothing" in _bodies(env)


def test_an_ignore_file_with_no_match_line_gives_the_same_record_and_log(tmp_path):
    tmp = str(tmp_path)
    ignore = "### rejected\n- reason: the match is intended\n- match the house style\n"
    r, env = _sweep_with_ignore(tmp, ignore, _WHY_ROWS)
    body = _bodies(env)
    assert "## Findings (3)" in body
    assert "match line" not in body, body
    assert "dropped" not in r.stdout, r.stdout
    assert _stored_rows(tmp, "findings.jsonl") == _WHY_ROWS
    assert not list(Path(tmp, "data").rglob("findings.ignored.jsonl"))


def test_a_match_that_drops_nothing_is_silent(tmp_path):
    tmp = str(tmp_path)
    r, env = _sweep_with_ignore(tmp, "### x\n- match: dead-code banner\n", _WHY_ROWS)
    assert "match line" not in _bodies(env)
    assert "dropped" not in r.stdout and "drops nothing" not in r.stdout, r.stdout


def test_a_corrupt_log_line_survives_a_drop(tmp_path):
    tmp = str(tmp_path)
    ignore = "### x\n- match: dead-code unused\n"
    _, env = _sweep_with_ignore(tmp, ignore, [_finding(1), "{not json"])
    assert "{not json" in _bodies(env)
    assert "unused helper number 1" not in _bodies(env)


def test_a_report_collected_under_a_match_line_is_filtered(tmp_path):
    """A `match` line drops its rows from the collected report."""
    (repo,) = _mkdirs(tmp_path, "repo")
    _init_git_repo(repo)
    Path(repo, ".audit-ignore.md").write_text("### x\n- match: domain-drift unused\n")
    run = sweep.RunDir.create(str(Path(tmp_path, "run")))
    report = Path(tmp_path, "report")
    report.mkdir()
    (report / "report.html").write_text("<html>r</html>")
    _findings_file(str(report), [_finding(1)])
    manifest = Path(audit_run.manifest_path_for(run.manifests, "domain-drift"))
    manifest.parent.mkdir(parents=True)
    manifest.write_text(
        json.dumps({"report_path": str(report / "report.html"), "count": 1})
    )
    log = Path(run.collection, "domain-drift", "findings.jsonl")

    matches = ignore_match.load(repo, audits_data.AUDIT_NAMES).matches
    plan = sweep.Plan(to_run=["domain-drift"])
    index.collect(run, repo, plan, matches=matches)
    assert log.read_text() == ""


@pytest.mark.parametrize(
    "ignore",
    [
        "### x\n```\n- match: dead-code unused\n```\n",
        "### x\n~~~\n- match: dead-code unused\n",  # never closed
    ],
)
def test_a_match_line_inside_a_code_fence_is_reported_and_drops_nothing(
    tmp_path, ignore
):
    _, env = _sweep_with_ignore(str(tmp_path), ignore, [_finding(1)])
    body = _bodies(env)
    assert "unused helper number 1" in body
    assert "line 3: `- match: dead-code unused` (inside a code fence)" in body, body


@pytest.mark.parametrize(
    "ignore",
    [
        "### x\n````\n```\n- match: dead-code unused\n````\n",  # a shorter run
        "### x\n```\n~~~\n- match: dead-code unused\n```\n",  # another character
        "### x\n```\n```python\n- match: dead-code unused\n```\n",  # an info string
    ],
)
def test_a_fence_closes_only_on_its_own_character_and_a_run_as_long(tmp_path, ignore):
    _, env = _sweep_with_ignore(str(tmp_path), ignore, [_finding(1)])
    body = _bodies(env)
    assert "unused helper number 1" in body
    assert "line 4: `- match: dead-code unused` (inside a code fence)" in body, body


def test_a_heading_inside_a_fence_does_not_rename_the_entry(tmp_path):
    Path(tmp_path, ".audit-ignore.md").write_text(
        "### real\n```\n# not a heading\n```\n- match: dead-code unused\n"
    )
    (match,) = ignore_match.load(str(tmp_path), audits_data.AUDIT_NAMES).matches
    assert match.entry == "real"


@pytest.mark.parametrize(
    "audit,bucket",
    [
        ("comment-audit", "load-bearing"),
        ("mechanism-audit", "carried"),
        ("dead-code", "dynamic"),
        ("error-handling", "justified"),
        ("docstring-coverage", "skip"),
        ("orphan-files", "reached"),
        ("duplication", "keep"),
        ("audit-instructions", "KEEP"),
    ],
)
def test_a_bucket_an_audit_keeps_is_never_dropped(tmp_path, audit, bucket):
    log = Path(tmp_path, audit, "findings.jsonl")
    log.parent.mkdir()
    rows = [_finding(1, bucket=bucket), _finding(2, bucket="unsure")]
    _findings_file(str(log.parent), rows)
    match = ignore_match.Match(audit, "unused", None, "x")
    assert ignore_match.apply(str(tmp_path), audit, [match]) == 1
    assert [json.loads(line) for line in log.read_text().splitlines()] == rows[:1]


def test_a_failed_audits_drops_are_not_counted_beside_findings_it_left_out(tmp_path):
    r = _sweep_with_ignore(
        str(tmp_path),
        "### x\n- match: dead-code unused\n",
        [_finding(1)],
        expect=1,
        FAKE_CLAUDE_EXIT_DEAD_CODE="1",
    )
    body = _bodies(r[1])
    assert "dead-code failed" in body
    assert "Dropped by" not in body, body


def test_a_dropped_crap_row_is_not_in_the_record_numbers(tmp_path):
    tmp = str(tmp_path)
    rows = [
        _finding(
            n,
            bucket="hotspot",
            category=category,
            summary=f"fn{n} scores CRAP 40",
            extra={"crap": 40},
        )
        for n, category in ((1, "low-coverage"), (2, "high-complexity"))
    ]
    ignore = "### x\n- match: crap-audit low-coverage\n"
    _, env = _sweep_with_ignore(tmp, ignore, rows, only="crap-audit")
    body = _bodies(env)
    assert "fn2" in body and "fn1" not in body, body


def test_record_carries_the_synthesis_as_is_and_a_malformed_finding_line_is_kept(
    tmp_path,
):
    tmp = str(tmp_path)
    (a,), env = _multi_fixture(tmp, ["alpha"])
    r = _multi(
        [a], env, **_record_env(tmp, [_finding(1), "{not json"], AUDITS_NO_SYNTH="0")
    )
    assert r.returncode == 0, r.stdout + r.stderr
    body = _bodies(env)
    assert "## Synthesis" in body and "ceiling=" in body.split("## Synthesis", 1)[1]
    assert (
        "line 2: {not json" in body
    )  # the corrupt line is named by its number, not skipped
