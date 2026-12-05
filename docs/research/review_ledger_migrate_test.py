"""The strict reader and `migrate` (#2244): a row type the ledger does not know stops every
reader by name, and the one-time `migrate` moves the old Codex rows, byte for byte, into an
archive beside the ledger."""

import pytest
from review_ledger_support import Env

# Hand-written lines, spaced and ordered as `json.dumps` would not write them, so a row that was
# parsed and re-serialised on its way to the archive shows as a byte difference.
CODEX_LINES = [
    b'{"type":"codex-gate",   "row_id": "skills/1/codex-gate/1/a", "note": "caf\xc3\xa9"}\n',
    b'{"row_id": "skills/1/codex-second/1/b", "type": "codex-second"}\n',
    b'{"row_id": "skills/2/codex-third/1/c", "type": "codex-third"}\n',
    b'{"row_id": "skills/audit/codex-audit/1/d", "type": "codex-audit", "prs": [3]}\n',
]
MUTATION_LINE = (
    b'{"row_id": "skills/1/worker-mutation/1/m1", "type": "worker-mutation", '
    b'"origin": "append", "repo": "skills", "ticket": 1, "outcome": "red", '
    b'"findings": [], "cost": {}, "status": {"fields": '
    b'{"findings": {"status": "not-applicable"}}, "sources": [], "mappings": []}}\n'
)


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def archive_of(env):
    return env.ledger.with_name("ledger.codex-archive.jsonl")


@pytest.mark.parametrize(
    "line, named",
    [
        (b'{"row_id": "x", "type": "grok-gate"}\n', "'grok-gate'"),
        (CODEX_LINES[0], "'codex-gate'"),
        (b'{"row_id": "x"}\n', "None"),
    ],
)
def test_report_on_an_unknown_row_type_fails_and_names_it(env, line, named):
    env.ledger.write_bytes(MUTATION_LINE + line)
    r = env.run("report", "--ledger", env.ledger)
    assert r.returncode == 2, r.stdout
    assert f"unknown row type {named}" in r.stderr
    assert r.stdout == ""


def test_a_writer_refuses_an_unknown_row_type_and_leaves_the_ledger(env):
    env.ledger.write_bytes(CODEX_LINES[0])
    r = env.run(
        "append", "--repo", "skills", "--ledger", env.ledger,
        "--ticket", 5, "--type", "spec", "--skip-reason", "ablation",
    )  # fmt: skip
    assert r.returncode == 2, r.stdout
    assert "unknown row type 'codex-gate'" in r.stderr
    assert "migrate" in r.stderr
    assert env.ledger.read_bytes() == CODEX_LINES[0]


def test_migrate_moves_every_gemini_row_byte_for_byte_and_a_second_run_changes_nothing(
    env,
):
    env.ledger.write_bytes(CODEX_LINES[0] + MUTATION_LINE + b"".join(CODEX_LINES[1:]))
    r = env.run("migrate", "--ledger", env.ledger)
    assert r.returncode == 0, r.stderr
    assert "moved 4 Codex row(s)" in r.stdout
    assert env.ledger.read_bytes() == MUTATION_LINE
    assert archive_of(env).read_bytes() == b"".join(CODEX_LINES)

    stamps = [p.stat().st_mtime_ns for p in (env.ledger, archive_of(env))]
    again = env.run("migrate", "--ledger", env.ledger)
    assert again.returncode == 0, again.stderr
    assert "moved 0 Codex row(s)" in again.stdout
    assert env.ledger.read_bytes() == MUTATION_LINE
    assert archive_of(env).read_bytes() == b"".join(CODEX_LINES)
    assert [p.stat().st_mtime_ns for p in (env.ledger, archive_of(env))] == stamps
    assert env.run("report", "--ledger", env.ledger).returncode == 0


def test_migrate_adds_to_an_archive_and_does_not_repeat_a_row_it_holds(env):
    # What a run that died after writing the archive and before rewriting the ledger leaves.
    archive_of(env).write_bytes(CODEX_LINES[0])
    env.ledger.write_bytes(CODEX_LINES[0] + CODEX_LINES[1].rstrip(b"\n"))
    r = env.run("migrate", "--ledger", env.ledger)
    assert r.returncode == 0, r.stderr
    assert env.ledger.read_bytes() == b""
    assert archive_of(env).read_bytes() == CODEX_LINES[0] + CODEX_LINES[1]


@pytest.mark.parametrize("bad", [b"not json\n", b"[1]\n"])
def test_migrate_on_a_line_it_cannot_read_changes_nothing(env, bad):
    env.ledger.write_bytes(CODEX_LINES[0] + bad)
    r = env.run("migrate", "--ledger", env.ledger)
    assert r.returncode == 2, r.stdout
    assert ":2:" in r.stderr
    assert env.ledger.read_bytes() == CODEX_LINES[0] + bad
    assert not archive_of(env).exists()


def test_migrate_with_no_ledger_fails(env):
    r = env.run("migrate", "--ledger", env.ledger)
    assert r.returncode == 2, r.stdout
    assert "no ledger" in r.stderr


@pytest.mark.parametrize("rtype", ["gemini-gate", "gemini-audit"])
def test_append_accepts_the_gemini_types(env, rtype):
    ticket = [] if rtype == "gemini-audit" else ["--ticket", 5]
    r = env.run(
        "append", "--repo", "skills", "--ledger", env.ledger,
        "--type", rtype, "--skip-reason", "ablation", *ticket,
    )  # fmt: skip
    assert r.returncode == 0, r.stderr
    assert [row["type"] for row in env.rows().values()] == [rtype]


@pytest.mark.parametrize("rtype", ["codex-gate", "codex-audit", "gemini-second"])
def test_append_refuses_any_other_model_type(env, rtype):
    r = env.run(
        "append", "--repo", "skills", "--ledger", env.ledger,
        "--ticket", 5, "--type", rtype, "--skip-reason", "ablation",
    )  # fmt: skip
    assert r.returncode == 2
    assert f"invalid choice: '{rtype}'" in r.stderr
    assert not env.ledger.exists()
