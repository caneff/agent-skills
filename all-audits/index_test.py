"""Tests for the sweep driver: index."""

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).absolute().parent / "harness"))
import audit_run
import index
import pagelib
import pytest
import sweep
from driver_testlib import (
    DRIVER,
    _fake_openers,
    _index_repo,
    _init_git_repo,
    _mkdirs,
    _pages_opened,
    _run_index,
    _seed_run_dir,
    _sweep_with_fake_claude,
)


def test_index_rerun_replaces_assets_without_nesting(tmp_path):
    tmp = str(tmp_path)
    Path(tmp, "collection", "dead-code", "assets", "base").mkdir(parents=True)
    with Path(tmp, "collection", "dead-code", "assets", "base", "base.css").open(
        "w"
    ) as f:
        f.write("body{}")

    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr
    assert Path(tmp, "collection", "assets", "base", "base.css").is_file()

    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr
    assert Path(tmp, "collection", "assets", "base", "base.css").is_file()
    assert not Path(tmp, "collection", "assets", "assets").is_dir(), (
        "assets/assets nesting"
    )


def test_index_over_an_empty_collection_still_links_to_real_assets(tmp_path):
    """Assets come from pagelib.copy_assets, not hoisted out of the first
    report folder — so an index whose audits all skipped still links to
    files that exist."""
    tmp = str(tmp_path)
    Path(tmp, "collection").mkdir(parents=True)

    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr

    index = str(Path(tmp, "collection", "index.html"))
    text = Path(index).read_text()
    assert 'href="assets/base/base.css"' in text
    for linked in (
        "assets/base/base.css",
        "assets/base/base.js",
        "assets/components/callout/callout.css",
        "assets/components/table/table.css",
    ):  # vt-table-wrap's CSS
        assert Path(tmp, "collection", linked).is_file(), linked


def test_index_over_an_old_run_dir_does_not_prune_it(tmp_path):
    """`index --out <run older than the TTL>` must index that run, not
    delete it — pruning happens after `--out` is resolved and skips the
    resolved dir."""
    cache_dir = str(tmp_path)
    base = str(Path(cache_dir, "all-audits"))
    old_run = str(Path(base, "run-20200101-000000"))
    report = str(Path(old_run, "collection", "dead-code", "report.html"))
    Path(report).parent.mkdir(parents=True)
    Path(report).write_text("<html>old report</html>")
    os.utime(old_run, (0, 0))

    r = subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "index",
            _index_repo(old_run),
            "--out",
            old_run,
        ],
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "XDG_CACHE_HOME": cache_dir,
            "AUDITS_NO_OPEN": "1",
            "AUDITS_NO_SYNTH": "1",
        },
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert Path(report).is_file(), "the run being indexed was pruned"
    assert "dead-code" in Path(old_run, "collection", "index.html").read_text()


def test_mutation_subindex_and_single_main_row(tmp_path):
    tmp = str(tmp_path)
    for name in ("dead-code", "test-audit"):
        d = str(Path(tmp, "collection", name))
        Path(d).mkdir(parents=True)
        Path(d, "report.html").write_text(f"<html>{name}</html>")

    for module, killed, survived, nocov in (
        ("solver.py", 8, 2, 0),
        ("oracle.py", 5, 1, 2),
    ):
        d = str(Path(tmp, "collection", module))
        Path(d).mkdir(parents=True)
        Path(d, "report.html").write_text("<html>report</html>")
        row = {
            "bucket": "rewrite",
            "file": module,
            "line": 1,
            "category": "surviving-mutant",
            "summary": "s",
            "failure": "",
            "extra": {
                "mutant": "x",
                "killed": False,
                "survived": True,
                "killed_count": killed,
                "survived_count": survived,
                "no_coverage_count": nocov,
            },
        }
        Path(d, "findings.jsonl").write_text(json.dumps(row) + "\n")

    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr

    index_text = Path(tmp, "collection", "index.html").read_text()
    assert index_text.count("<td>mutation</td>") == 1
    assert 'href="mutation/index.html"' in index_text
    assert 'href="solver.py/report.html"' not in index_text

    sub = Path(tmp, "collection", "mutation", "index.html").read_text()
    assert "solver.py" in sub and "oracle.py" in sub
    assert 'href="../solver.py/report.html"' in sub
    assert 'href="../oracle.py/report.html"' in sub
    assert "8/10" in sub  # solver: killed 8, total 8+2+0
    assert "5/8" in sub  # oracle: killed 5, total 5+1+2


def test_a_corrupt_mutation_log_line_shows_in_the_module_row_not_as_a_tally(tmp_path):
    tmp = str(tmp_path)
    d = str(Path(tmp, "collection", "solver.py"))
    Path(d).mkdir(parents=True)
    Path(d, "report.html").write_text("<html>x</html>")
    row = {"extra": {"killed_count": 8, "survived_count": 2, "no_coverage_count": 0}}
    Path(d, "findings.jsonl").write_text("{not json\n" + json.dumps(row) + "\n")

    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr
    sub = Path(tmp, "collection", "mutation", "index.html").read_text()
    assert "CORRUPT: findings.jsonl line 1" in sub and "8/10" not in sub


def test_no_mutation_reports_no_row(tmp_path):
    tmp = str(tmp_path)
    for name in ("dead-code", "test-audit"):
        d = str(Path(tmp, "collection", name))
        Path(d).mkdir(parents=True)
        Path(d, "report.html").write_text("<html>x</html>")

    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr
    index_text = Path(tmp, "collection", "index.html").read_text()
    assert "<td>mutation</td>" not in index_text
    assert not Path(tmp, "collection", "mutation").exists()


def test_no_test_modules_section(tmp_path):
    tmp = str(tmp_path)
    d = str(Path(tmp, "collection", "solver.py"))
    Path(d).mkdir(parents=True)
    Path(d, "report.html").write_text("<html>x</html>")
    row = {
        "bucket": "rewrite",
        "file": "solver.py",
        "line": 1,
        "category": "surviving-mutant",
        "summary": "s",
        "failure": "",
        "extra": {
            "mutant": "x",
            "killed": False,
            "survived": True,
            "killed_count": 8,
            "survived_count": 2,
            "no_coverage_count": 3,
        },
    }
    Path(d, "findings.jsonl").write_text(json.dumps(row) + "\n")
    Path(tmp, "collection", "mutation-no-tests.json").write_text(
        json.dumps({"no_tests": ["widget.py", "gadget.py"], "total": 6})
    )

    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr

    index_text = Path(tmp, "collection", "index.html").read_text()
    assert "with no tests" in index_text and "2 with no tests" in index_text

    sub = Path(tmp, "collection", "mutation", "index.html").read_text()
    assert "2 of 6 source modules have no tests" in sub
    assert "widget.py" in sub and "gadget.py" in sub
    # solver.py's row: killed/total, weak (survived) and no-coverage counts, in that order
    assert "<td>solver.py</td><td>8/13</td><td>2</td><td>3</td>" in sub


def test_index_from_manifests_missing_manifest_is_a_failure_row(tmp_path):
    """The driver reads each audit's manifest, never a transcript. A
    fixture log containing an unrelated .html path must not land in the
    index — the audit that never wrote a manifest renders as a named
    failure row instead of silently reusing a stray path from its log."""
    tmp, cache_dir, bin_dir = _mkdirs(tmp_path, "tmp", "cache_dir", "bin_dir")
    # A stray .html path in duplication's log — must never be mistaken
    # for its report now that the driver reads manifests, not logs.
    r = _sweep_with_fake_claude(tmp, cache_dir, bin_dir, "dead-code,duplication")
    assert r.returncode != 0, (
        "an audit that wrote no manifest must fail the sweep (#1278)"
    )
    assert "[dead-code] done" in r.stdout, r.stdout
    assert "[duplication] done" not in r.stdout, (
        "no manifest must never print done (#1278)"
    )
    assert "[duplication] FAILED: no manifest" in r.stdout, r.stdout

    # duplication's fake process printed a stray .html path to its own
    # log (see fake_claude_fixture.sh) and wrote no manifest — a
    # log-grepping collector would wrongly pick that path up.
    dup_log = Path(tmp, "out", "logs", "duplication.log").read_text()
    assert "unrelated-1234" in dup_log, (
        "fixture setup: the stray path must land in duplication's own log"
    )

    index_text = Path(tmp, "out", "collection", "index.html").read_text()
    assert "dead-code/report.html" in index_text, (
        "the manifest-backed report must be linked"
    )
    assert "unrelated-1234" not in index_text, (
        "the driver must never pick up a stray path from a log"
    )
    assert "no manifest" in index_text, (
        "duplication (no manifest written) must render as a named failure"
    )


def test_collect_copies_both_report_kinds_and_returns_the_index(tmp_path):
    """The collect step assembles the collection from what is already on
    disk — a manifest for what ran, the cache dir for what was reused —
    and renders. Also needs only a tmp dir and no fake `claude`."""
    tmp, srcdir = _mkdirs(tmp_path, "tmp", "srcdir")
    run = _seed_run_dir(tmp)
    ran = str(Path(srcdir, "ran"))
    Path(ran).mkdir(parents=True)
    Path(ran, "report.html").write_text("<html>dead-code</html>")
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

    cached = str(Path(srcdir, "cached"))
    Path(cached).mkdir(parents=True)
    Path(cached, "report.html").write_text("<html>domain-drift</html>")

    plan = sweep.Plan(
        to_run=["dead-code", "duplication"],
        reused={"domain-drift": cached},
        skip_note={"domain-drift": "unchanged since abcd1234"},
    )
    page = index.collect(run, "/some/repo", plan, base=str(Path(tmp, "cache")))

    assert page == str(Path(run.collection, "index.html"))
    assert Path(run.collection, "dead-code", "report.html").is_file()
    assert Path(run.collection, "domain-drift", "report.html").is_file()
    text = Path(page).read_text()
    assert 'href="dead-code/report.html"' in text
    assert 'href="domain-drift/report.html"' in text
    assert "unchanged since abcd1234" in text
    assert "no manifest" in text, (
        "duplication ran and wrote no manifest — a named failure row"
    )


def test_index_only_rebuild_spawns_nothing_and_needs_no_run_branch(tmp_path):
    """`index --out DIR` calls the collect step over an existing
    collection. Nothing is spawned — the PATH here holds no `claude` and no
    `git` — and no logs/ or manifests/ content is read."""
    tmp, empty_bin = _mkdirs(tmp_path, "tmp", "empty_bin")
    d = str(Path(tmp, "collection", "dead-code"))
    Path(d).mkdir(parents=True)
    Path(d, "report.html").write_text("<html>x</html>")

    r = subprocess.run(
        [
            sys.executable,
            str(DRIVER),
            "index",
            _index_repo(tmp),
            "--out",
            tmp,
        ],
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "PATH": empty_bin,
            "AUDITS_NO_OPEN": "1",
            "AUDITS_NO_SYNTH": "1",
        },
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert (
        'href="dead-code/report.html"'
        in Path(tmp, "collection", "index.html").read_text()
    )
    assert not any(Path(tmp, "manifests").iterdir())
    assert not any(Path(tmp, "logs").iterdir())


def test_a_page_that_cannot_open_does_not_fail_the_sweep(tmp_path, monkeypatch, capsys):
    page = tmp_path / "index.html"
    page.write_text("x")
    monkeypatch.setenv("AUDITS_NO_OPEN", "0")
    asked = []

    def refuse(path):
        asked.append(path)
        raise RuntimeError("no window here")

    monkeypatch.setattr(pagelib, "open_report", refuse)
    index.open_index(str(page))
    assert asked == [str(page)]
    assert "no window here" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("cwd", "pages"), [(".claude/worktrees/implement-7", 0), ("checkout", 1)]
)
def test_a_driver_run_opens_its_page_only_outside_a_workspace(tmp_path, cwd, pages):
    """#2729, through the driver: AUDITS_NO_OPEN unset, as a worker had it."""
    opened, env = _fake_openers(str(tmp_path))
    env = {**os.environ, **env, "AUDITS_NO_SYNTH": "1"}
    env["PATH"] = f"{tmp_path}{os.pathsep}{env['PATH']}"
    env["CLAUDE_CODE_ENTRYPOINT"] = "cli"
    del env["AUDITS_NO_OPEN"]
    where = tmp_path / cwd
    where.mkdir(parents=True)
    out = str(tmp_path / "out")
    r = subprocess.run(
        [sys.executable, str(DRIVER), "index", "--out", out, _index_repo(out)],
        capture_output=True,
        text=True,
        cwd=where,
        env=env,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert len(_pages_opened(opened)) == pages


def test_a_corrupt_mutation_log_is_not_counted_as_measured_on_the_main_index(tmp_path):
    """The sub-index shows the module CORRUPT; the main index must agree: not
    measured, and its tally's survivors not added."""
    tmp = str(tmp_path)
    for module, text in (("solver.py", "{not json\n"), ("oracle.py", "")):
        d = str(Path(tmp, "collection", module))
        Path(d).mkdir(parents=True)
        Path(d, "report.html").write_text("<html>x</html>")
        row = {
            "extra": {"killed_count": 8, "survived_count": 2, "no_coverage_count": 1}
        }
        Path(d, "findings.jsonl").write_text(text + json.dumps(row) + "\n")
    r = _run_index(tmp)
    assert r.returncode == 0, r.stdout + r.stderr
    index = Path(tmp, "collection", "index.html").read_text()
    assert "1 modules measured, 3 total survivors, 1 CORRUPT" in index, index


@pytest.mark.parametrize(
    ("package_json", "gap"),
    [(False, "JS pass not run: no package.json"), (True, None)],
)
def test_sweep_states_a_js_pass_that_did_not_run(tmp_path, package_json, gap):
    """A sweep of a repo with JavaScript and no package.json must not read
    like one whose JavaScript pass came back clean, in the manifest or on the
    index line."""
    repo, cache_dir, bin_dir = _mkdirs(tmp_path, "repo", "cache", "bin")
    _init_git_repo(repo)
    Path(repo, "a.js").write_text("export const a = 1;\n")
    if package_json:
        Path(repo, "package.json").write_text("{}")
    knip = Path(bin_dir, "knip")
    knip.write_text("#!/bin/sh\necho '{\"issues\": []}'\n")
    knip.chmod(0o755)
    r = _sweep_with_fake_claude(
        repo,
        cache_dir,
        bin_dir,
        "dead-code",
        FAKE_CLAUDE_KNIP_SCOPE=repo,
        KNIP_BIN=str(knip),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    manifest = audit_run.read_manifest(str(Path(repo, "out", "manifests")), "dead-code")
    assert manifest.get("gap") == gap
    report = Path(repo, "out", "collection", "dead-code", "report.html").read_text()
    assert ("JS pass not run: no package.json" in report) == (gap is not None)
    page = Path(repo, "out", "collection", "index.html").read_text()
    row = page.split("<tr><td>dead-code</td>", 1)[1].split("</tr>", 1)[0]
    assert ("JS pass not run: no package.json" in row) == (gap is not None), row


def test_a_failed_claude_synthesis_files_no_error_text_and_says_why(monkeypatch):
    import types

    import index

    def failed(cmd, cwd=None, env=None):
        return types.SimpleNamespace(returncode=3, stdout="Error: boom\n", stderr="")

    monkeypatch.setattr(index, "_run", failed)
    monkeypatch.setattr(index, "claude_env", lambda: {})
    assert index.claude_synthesis("p") == ("", "No synthesis: claude exited 3")
    monkeypatch.setattr(
        index,
        "_run",
        lambda *a, **k: types.SimpleNamespace(returncode=0, stdout=" ok \n"),
    )
    assert index.claude_synthesis("p") == ("ok", "")
    monkeypatch.setattr(
        index,
        "_run",
        lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="  \n"),
    )
    assert index.claude_synthesis("p") == (
        "",
        "No synthesis: claude printed nothing",
    )
