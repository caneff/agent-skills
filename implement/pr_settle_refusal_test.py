"""`pr_settle.py --merge` refusing on the gh login."""

from pr_settle_cli_test import cli  # noqa: F401
from pr_settle_test import SHA, view


def test_cli_merge_refuses_a_repo_the_login_does_not_own(cli):  # noqa: F811
    r, st = cli(
        [view("CLEAN")], ((0, ""),), "--head", SHA, "--merge", login="someone-else"
    )
    assert r.returncode == 1 and "merge_calls" not in st
    assert "Traceback" not in r.stderr, r.stderr
    assert "not the gh login" in r.stderr


def test_cli_merge_refuses_when_the_login_cannot_be_read(cli):  # noqa: F811
    r, st = cli([view("CLEAN")], ((0, ""),), "--head", SHA, "--merge", login=None)
    assert r.returncode == 1 and "merge_calls" not in st
    assert "Traceback" not in r.stderr, r.stderr
    assert "could not read the gh login" in r.stderr
