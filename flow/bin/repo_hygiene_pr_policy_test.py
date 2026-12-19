"""The PR creation policy section of flow/bin/repo-hygiene (#2627), against the
stub `gh` of repo_hygiene_test.py."""

import pytest
from repo_hygiene_test import section, world

__all__ = ["world"]  # the fixture, imported for pytest to find


def public_repo(name, policy="collaborators_only", **over):
    """One row of `GET /users/{owner}/repos`, which lists public repos only."""
    row = {
        "full_name": f"caneff/{name}",
        "archived": False,
        "has_pull_requests": True,
        "pull_request_creation_policy": policy,
    }
    return {**row, **over}


def test_public_repo_open_to_stranger_prs_is_listed_with_the_command_that_closes_it(
    world,
):
    world.gh(
        repos=[
            [public_repo("closed"), public_repo("open-one", "all")],
            [public_repo("on-page-two", "all")],
        ]
    )
    r = world.run()
    assert r.returncode == 0, r.stderr
    body = section(r.stdout, "PR creation policy")
    assert "caneff/open-one" in body and "caneff/on-page-two" in body
    assert "caneff/closed" not in body
    assert (
        "! gh api -X PATCH repos/caneff/open-one"
        " -f pull_request_creation_policy=collaborators_only"
    ) in body


def test_repo_that_takes_no_prs_needs_no_policy(world):
    world.gh(
        repos=[
            [
                public_repo("old", "all", archived=True),
                public_repo("no-prs", "all", has_pull_requests=False),
            ]
        ]
    )
    assert section(world.run().stdout, "PR creation policy").strip() == "none"


def test_answer_without_the_policy_field_did_not_run_never_none(world):
    row = public_repo("demo")
    del row["pull_request_creation_policy"]
    world.gh(repos=[[row]])
    r = world.run()
    assert r.returncode == 3
    body = section(r.stdout, "PR creation policy")
    assert body.startswith("did not run:") and "caneff/demo" in body


@pytest.mark.parametrize(
    "answer", ["", "{}", "[]", "[{}]", '[{"message": "Not Found"}]']
)
def test_unreadable_repo_list_did_not_run_never_none(world, answer):
    (world.fix / "repos.json").write_text(answer)
    r = world.run()
    assert r.returncode == 3
    assert section(r.stdout, "PR creation policy").startswith("did not run:")


def test_repo_row_missing_a_field_names_the_field(world):
    row = public_repo("demo")
    del row["archived"]
    world.gh(repos=[[row]])
    r = world.run()
    assert r.returncode == 3
    body = section(r.stdout, "PR creation policy")
    assert body.startswith("did not run:") and "'archived'" in body
