"""Tests for the include-closure resolver: how `AGENTS.md`'s declaration is
read, and `resolve_closure(root, files)`, the set of files a change to `files`
regenerates.
"""
# ruff: noqa: F811  (a test parameter naming an imported fixture)

import subprocess
import sys
from pathlib import Path

import closure as C
import pytest
import repo_scan
from closure_testlib import (  # noqa: F401  (fixtures are requested by name)
    CLOSURE,
    DECLARED,
    SHARED,
    candidate,
    repo,
    restore_permissions,
)


def test_the_declaration_is_read_from_agents_md(repo):
    decl = C.declaration(repo({}))
    assert decl.directive == "#include <path>", decl
    assert decl.generator == "make examples", decl


@pytest.mark.parametrize("space", [" ", ""], ids=["space", "no-space"])
def test_a_colon_inside_the_emphasis_is_not_part_of_the_value(space):
    text = (
        f"## Include closure\n\n- **Directive:**{space}`#include <path>`\n"
        f"- **Generator:**{space}`make examples`\n"
    )
    got = C.parse_declaration(text)
    assert got.directive == "#include <path>", got
    assert got.generator == "make examples", got


def test_a_bold_value_keeps_its_own_markers():
    text = "## Include closure\n- **Directive**:**#include <path>**\n"
    assert C.parse_declaration(text).directive == "**#include <path>**"


def test_the_closure_is_every_file_that_includes_the_target(repo):
    root = repo(SHARED)
    got = C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert got == {
        "examples/_shared/line-kind.js",
        "examples/skyscraper/component.js",
        "examples/thermo/component.js",
    }, got


def test_a_transitive_includer_is_not_in_the_closure(repo):
    # One hop, stated: `outside` includes `skyscraper`, which includes the
    # shared snippet. Walking the second hop flattens the graph into most of
    # the repo and stops separating any two candidates.
    root = repo(SHARED)
    got = C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert "examples/outside/component.js" not in got, got


def test_a_file_included_by_nothing_closes_over_itself(repo):
    root = repo(SHARED)
    got = C.resolve_closure(root, ["docs/notes.md"])
    assert got == {"docs/notes.md"}, got


def test_the_closure_does_not_follow_forward_includes(repo):
    # Changing a component that includes the shared snippet does not
    # regenerate the snippet, nor the snippet's other includers.
    root = repo(SHARED)
    got = C.resolve_closure(root, ["examples/skyscraper/component.js"])
    assert got == {
        "examples/skyscraper/component.js",
        "examples/outside/component.js",
    }, got


def test_a_declared_none_closes_each_candidate_over_its_own_files(repo):
    root = repo(
        {"a/one.md": "#include ../b/two.md\n", "b/two.md": "x\n"},
        agents="## Include closure\n\nNone \u2014 nothing here is generated.\n",
    )
    got = C.resolve_closure(root, ["b/two.md"])
    assert got == {"b/two.md"}, got


def test_a_repo_that_declares_nothing_cannot_resolve_a_closure(repo):
    root = repo(SHARED, agents="# Fixture\n\nNo section here.\n")
    with pytest.raises(repo_scan.ClosureError) as exc:
        C.resolve_closure(root, ["docs/notes.md"])
    assert "declares no include closure" in str(exc.value), exc.value


def test_a_directive_may_name_a_path_between_literals(repo):
    root = repo(
        {
            "page.html": '{% include "parts/head.html" %}\n',
            "parts/head.html": "<head>\n",
        },
        agents="## Include closure\n\n"
        '- **Directive**: `{% include "<path>" %}`\n'
        "- **Paths**: repo-root\n"
        "- **Generator**: `make site`\n",
    )
    got = C.resolve_closure(root, ["parts/head.html"])
    assert got == {"parts/head.html", "page.html"}, got


def test_no_code_path_runs_the_declared_generator(repo):
    root = repo(SHARED)
    marker = str(Path(root, "generator-ran"))
    with Path(root, "AGENTS.md").open("w") as fh:
        fh.write(DECLARED.replace("make examples", f"touch {marker}"))
    got = C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert "examples/skyscraper/component.js" in got, got
    C.clumps(root, [candidate(451, "examples/_shared/line-kind.js")])
    subprocess.run(
        [sys.executable, CLOSURE, root, "1=examples/_shared/line-kind.js"],
        capture_output=True,
        check=True,
    )
    assert not Path(marker).exists(), "the declared generator ran"


def test_a_fenced_declaration_is_quoted_never_declared(repo):
    # The fence rule, reused rather than reimplemented: a doc that shows the
    # grammar inside a fence has declared nothing, and this repo's own
    # references/closure.md quotes exactly such a block.
    agents = (
        "# Fixture\n\n```\n## Include closure\n\n"
        "- **Directive**: `#include <path>`\n```\n"
    )
    root = repo(SHARED, agents=agents)
    got = C.clumps(root, [candidate(1, "docs/notes.md")])
    assert got["mode"] == "subtree", got


def test_an_indented_quotation_is_not_a_declaration():
    # The risk of the bounded fence opener: `unfenced()` now opens a fence
    # only at CommonMark's <=3-space bound, so a 4-space-indented example is
    # no longer hidden by an (incorrect) fence match. `declaration_section`
    # reads raw `unfenced()` with no `_QUOTED` filter of its own, so without
    # this it reads the quoted example as this doc's real declaration.
    text = (
        "## Include closure\n\n- a doc quotes another repo's block:\n\n"
        "    ```\n"
        "    - **Directive**: `#include <path>`\n"
        "    - **Generator**: `make x`\n"
        "    ```\n"
    )
    assert C.parse_declaration(text) is None, C.parse_declaration(text)


@pytest.mark.parametrize(
    "section", ["", "we generate some things, probably\n"], ids=["empty", "prose"]
)
def test_a_section_that_states_nothing_readable_is_silence(repo, section):
    # An empty section, or prose naming no directive and not saying None,
    # has declared nothing — and silence is the no-declaration fallback.
    root = repo(SHARED, agents="## Include closure\n\n" + section)
    got = C.clumps(root, [candidate(1, "docs/notes.md")])
    assert got["mode"] == "subtree", (section, got)


def test_none_must_be_a_statement_not_the_first_word_of_prose(repo):
    # "None of the docs are generated, but examples/ are" declares nothing
    # this grammar can read; reading it as a stated None clumps every
    # candidate alone and puts two workers in the same files.
    root = repo(
        SHARED,
        agents="## Include closure\n\n"
        "None of the docs are generated, but examples/ are.\n",
    )
    got = C.clumps(root, [candidate(1, "docs/notes.md")])
    assert got["mode"] == "subtree", got


def test_repo_root_paths_are_read_from_the_root_not_the_includer(repo):
    # The two readings must disagree for this to witness anything, so the
    # includer sits in a subdirectory: file-relative would look for
    # `pages/parts/head.html`, which does not exist.
    root = repo(
        {
            "pages/index.html": '{% include "parts/head.html" %}\n',
            "parts/head.html": "<head>\n",
        },
        agents="## Include closure\n\n"
        '- **Directive**: `{% include "<path>" %}`\n'
        "- **Paths**: repo-root\n"
        "- **Generator**: `make site`\n",
    )
    got = C.resolve_closure(root, ["parts/head.html"])
    assert got == {"parts/head.html", "pages/index.html"}, got


def test_a_directive_whose_literals_are_regex_metacharacters_is_matched_literally(repo):
    root = repo(
        {
            "comp.js": "{{ include(shared/line-kind.js) }}\n",
            "shared/line-kind.js": "x\n",
        },
        agents="## Include closure\n\n"
        "- **Directive**: `{{ include(<path>) }}`\n"
        "- **Paths**: repo-root\n"
        "- **Generator**: `make examples`\n",
    )
    got = C.resolve_closure(root, ["shared/line-kind.js"])
    assert got == {"shared/line-kind.js", "comp.js"}, got


def test_a_directive_with_no_path_slot_is_refused_by_name(repo):
    root = repo(
        SHARED,
        agents="## Include closure\n\n"
        "- **Directive**: `#include`\n"
        "- **Generator**: `make examples`\n",
    )
    with pytest.raises(repo_scan.ClosureError) as exc:
        C.clumps(root, [candidate(1, "docs/notes.md")])
    assert "<path>" in str(exc.value), exc.value


def test_a_candidate_file_outside_the_repo_is_refused_not_guessed_at(repo):
    root = repo(SHARED)
    with pytest.raises(repo_scan.ClosureError) as exc:
        C.resolve_closure(root, ["../elsewhere/x.js"])
    assert "outside the repo" in str(exc.value), exc.value
