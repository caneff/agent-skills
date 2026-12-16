"""The Drain button's endpoint against the fixture world and a fake `job-run` that records
its argv: the token and Origin checks, the exact line per repo, and a refusal passed on."""

import re
import urllib.error
import urllib.request

import pytest
from board_api_test import get, world  # noqa: F401  (fixtures)

RECORDING_JOB_RUN = """#!/usr/bin/env python3
import os, sys
if sys.argv[1] == "--status":
    print("unknown")
    sys.exit(0)
d = os.environ["FAKE_STATUS_DIR"]
open(os.path.join(d, "calls"), "a").write(" ".join(sys.argv[1:]) + "\\n")
refusal = os.path.join(d, "refusal")
if os.path.exists(refusal):
    print(open(refusal).read().strip())
    sys.exit(1)
"""


@pytest.fixture
def recorder(world, tmp_path):  # noqa: F811
    path = tmp_path / "bin" / "job-run"
    path.write_text(RECORDING_JOB_RUN)
    calls = tmp_path / "status" / "calls"
    refusal = tmp_path / "status" / "refusal"

    class Recorder:
        def lines(self):
            return calls.read_text().splitlines() if calls.exists() else []

        def refuse(self, text):
            refusal.write_text(text)

    return Recorder()


def post(get, repo, token="from-page", origin="same", headers=None):  # noqa: F811
    port = get.port
    if token == "from-page":
        page = urllib.request.urlopen(f"http://127.0.0.1:{port}/").read().decode()
        token = re.search(r'name="board-token" content="([^"]+)"', page).group(1)
    sent = {"Content-Type": "application/json"}
    if token is not None:
        sent["X-Board-Token"] = token
    if origin == "same":
        origin = f"http://127.0.0.1:{port}"
    if origin is not None:
        sent["Origin"] = origin
    sent.update(headers or {})
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/drain",
        data=f'{{"repo": "{repo}"}}'.encode(),
        headers=sent,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode()


def test_the_page_carries_a_token_and_never_the_placeholder(world, get):  # noqa: F811
    page = urllib.request.urlopen(f"http://127.0.0.1:{get.port}/").read().decode()
    assert "__BOARD_TOKEN__" not in page
    assert re.search(r'name="board-token" content="[\w-]{20,}"', page)


def test_a_post_without_the_token_or_with_a_wrong_one_starts_nothing(world, get, recorder):  # noqa: F811
    for token in (None, "wrong"):
        code, _ = post(get, world.repos["alpha"], token=token)
        assert code == 403
    assert recorder.lines() == []


def test_a_post_with_a_foreign_or_missing_origin_starts_nothing(world, get, recorder):  # noqa: F811
    for origin in ("http://evil.example", None):
        code, _ = post(get, world.repos["alpha"], origin=origin)
        assert code == 403
    assert recorder.lines() == []


def test_a_repo_that_is_not_listed_starts_nothing(world, get, recorder):  # noqa: F811
    code, _ = post(get, "/etc")
    assert code == 404
    assert recorder.lines() == []


def test_drain_runs_the_exact_job_run_line_named_for_the_checkout_directory(world, get, recorder):  # noqa: F811
    for name in ("alpha", "beta"):
        code, _ = post(get, world.repos[name])
        assert code == 200
    assert recorder.lines() == [
        f"--name drain-{n} --timeout 0 --memory 8G -- drain --repo {world.repos[n]}"
        for n in ("alpha", "beta")
    ]


def test_a_job_run_refusal_reaches_the_page_verbatim(world, get, recorder):  # noqa: F811
    recorder.refuse("job-run: drain-alpha is already alive")
    code, text = post(get, world.repos["alpha"])
    assert (code, text) == (409, "job-run: drain-alpha is already alive")
