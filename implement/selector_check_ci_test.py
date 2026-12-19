"""`selector_check.py ci`: whether a repo declares that its CI runs the seam."""

from selector_check_testlib import declared, run_script, two_revs, with_ci


def test_ci_subcommand_exits_0_declared_and_1_not_declared_with_why(tmp_path):
    root = two_revs(tmp_path, declared(), with_ci())
    ok = run_script("ci", "--root", str(root), "--rev", "HEAD", home=root.parent)
    no = run_script("ci", "--root", str(root), "--rev", "HEAD~1", home=root.parent)
    assert (ok.returncode, ok.stdout.strip()) == (0, "declared")
    assert no.returncode == 1 and "no `CI` line" in no.stderr
    assert "Traceback" not in no.stderr, no.stderr


def test_ci_subcommand_with_no_agents_file_is_not_declared(tmp_path):
    r = run_script("ci", "--root", str(tmp_path), home=tmp_path)
    assert r.returncode == 1 and "no AGENTS.md" in r.stderr
    assert "Traceback" not in r.stderr, r.stderr
