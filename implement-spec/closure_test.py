"""Tests for the include-closure clumper. Two seams, both named on the
ticket: `resolve_closure(root, files)` — the set of files a change to `files`
regenerates — and `clumps(root, candidates)` — one clump per candidate, each
carrying its closure for `loop.py dispatch`'s hold, plus the mode
announcement the run's opening report carries.

Every case is a fixture repo written under pytest's `tmp_path`: a declaration
in `AGENTS.md` and a few files that include each other. Nothing here runs a
generator, because nothing in the resolver may.
"""

import os
import shutil
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import closure as C
from run_fixtures import reopen_permissions

CLOSURE = str(Path(__file__).resolve().parent / "closure.py")

DECLARED = """# Fixture repo

## Include closure

- **Directive**: `#include <path>`
- **Generator**: `make examples`
"""


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, env=env
    )


@pytest.fixture(autouse=True)
def restore_permissions(tmp_path_factory):
    """Some tests take a directory's or a file's read permission away; open
    every entry back up at teardown so pytest can remove the tree."""
    yield
    reopen_permissions(tmp_path_factory.getbasetemp())


@pytest.fixture
def repo(tmp_path_factory):
    """Factory: a fixture repo on disk, `{path: text}` plus an `AGENTS.md`, or
    no `AGENTS.md` at all when `agents` is None. Returns its root as a str."""

    def make(files, agents=DECLARED):
        root = str(tmp_path_factory.mktemp("repo"))
        git(root, "init", "-q")
        if agents is not None:
            files = {**files, "AGENTS.md": agents}
        for path, text in files.items():
            full = str(Path(root, path))
            Path(full).parent.mkdir(parents=True, exist_ok=True)
            with Path(full).open("w") as fh:
                fh.write(text)
        return root

    return make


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


SHARED = {
    "examples/_shared/line-kind.js": "// the shared snippet\n",
    "examples/skyscraper/component.js": "#include ../_shared/line-kind.js\n",
    "examples/thermo/component.js": "#include ../_shared/line-kind.js\n",
    "examples/outside/component.js": "#include ../skyscraper/component.js\n",
    "docs/notes.md": "no include here\n",
}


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
    with pytest.raises(C.ClosureError) as exc:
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


def candidate(number, *files):
    return {"number": number, "files": list(files)}


def numbers(clumping):
    return [c["tickets"] for c in clumping["clumps"]]


def test_two_candidates_sharing_an_include_are_two_clumps(repo):
    # An earlier spec run's costliest finding, as a fixture: candidate 451
    # targets the shared snippet, candidate 455 the skyscraper component,
    # and nothing in either ticket names the other's file. Their closures
    # differ, so they are two clumps, and `loop.py dispatch`'s hold keeps
    # them apart.
    root = repo(SHARED)
    got = C.clumps(
        root,
        [
            candidate(451, "examples/_shared/line-kind.js"),
            candidate(455, "examples/skyscraper/component.js"),
        ],
    )
    assert numbers(got) == [[451], [455]], got


def test_a_candidate_colliding_with_nothing_clumps_alone(repo):
    root = repo(SHARED)
    got = C.clumps(
        root,
        [
            candidate(451, "examples/_shared/line-kind.js"),
            candidate(501, "docs/notes.md"),
        ],
    )
    assert numbers(got) == [[451], [501]], got


# A real run in small. That repo declares None, so a closure is a
# candidate's own files; each of five candidates names its own file and the
# same hub (`implement/SKILL.md` there).
NONE_DECLARED = "## Include closure\n\nNone \u2014 nothing here is generated.\n"
HUB = {"hub.md": "x\n", **{f"c{n}/own.md": "x\n" for n in range(1, 6)}}


def test_one_hub_file_gives_five_candidates_five_clumps(repo):
    root = repo(HUB, agents=NONE_DECLARED)
    got = C.clumps(
        root, [candidate(n, "hub.md", f"c{n}/own.md") for n in range(5, 0, -1)]
    )
    assert numbers(got) == [[1], [2], [3], [4], [5]], got
    assert "families" not in got, got


def test_identical_closures_are_still_one_clump_each_in_every_mode(repo):
    shared = repo(SHARED)
    none = repo(HUB, agents=NONE_DECLARED)
    silent = repo({"hub.md": "x\n"}, agents=None)
    for root, file in (
        (shared, "examples/_shared/line-kind.js"),
        (none, "hub.md"),
        (silent, "hub.md"),
    ):
        got = C.clumps(root, [candidate(n, file) for n in (7, 3)])
        assert numbers(got) == [[3], [7]], (root, got)


def closure_json(root, *specs):
    """`closure.py --json`, written where `loop.py dispatch --candidates`
    would read it."""
    out = subprocess.run(
        [sys.executable, CLOSURE, "--json", root, *specs],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0, out
    path = str(Path(root, "candidates.json"))
    with Path(path).open("w") as fh:
        fh.write(out.stdout)
    return path, out


def test_the_json_output_round_trips_through_read_clumps(repo):
    import loop

    root = repo(HUB, agents=NONE_DECLARED)
    specs = [f"{n}=hub.md,c{n}/own.md" for n in (1, 2)] + ["3=c3/own.md"]
    path, out = closure_json(root, *specs)
    got = loop.read_clumps(path)
    want = C.clumps(root, [C.parse_candidate(s) for s in specs])["clumps"]
    assert got == want, (got, want)
    assert [c["tickets"] for c in got] == [[1], [2], [3]], got
    # The announcement is not dropped: it goes where the redirect does not.
    assert out.stderr.startswith("clumping: include closure"), out.stderr


# A hold request on every ticket these tests use (#2357): an overlap holds a
# clump only when a ruling asked for it.
RULED = {n: "ruled: wait" for n in range(1, 1000)}


def test_a_live_clump_holds_those_sharing_its_files_and_another_dispatches(repo):
    # `loop.py dispatch`, given a hold request, holds a clump sharing a file with a live workspace,
    # from the closure `closure.py --json` hands it. #1 is live; #2 and #3
    # share the hub with it, and #4 shares nothing. Were `closure.py` to stop
    # emitting the files, nothing would be held and #2 and #3 would dispatch.
    import loop

    root = repo(HUB, agents=NONE_DECLARED)
    path, _ = closure_json(
        root, *[f"{n}=hub.md,c{n}/own.md" for n in (1, 2, 3)], "4=c4/own.md"
    )
    listed = loop.read_clumps(path)
    live = [dict(c, workspace="/w/implement-1") for c in listed if c["tickets"] == [1]]
    rest = [c for c in listed if c["tickets"] != [1]]
    state = loop.frontier(rest, live, RULED)
    assert [c["tickets"] for c in state["dispatchable"]] == [[4]], state
    assert sorted(h["clump"]["tickets"] for h in state["held"]) == [[2], [3]], state
    assert all(h["over"] == ["hub.md"] for h in state["held"]), state
    assert [c["tickets"] for c in loop.picks(loop.frontier(rest, live, RULED), 3, RULED)[0]] == [[4]]


def test_the_hold_reads_a_closure_the_named_files_do_not_show(repo):
    # Candidate 451 names only the shared snippet; its closure reaches the
    # skyscraper component candidate 455 names. The overlap exists only in
    # the `closure` key, so this goes red if `closure.py --json` stops
    # carrying it to `loop.py`.
    import loop

    root = repo(SHARED)
    path, _ = closure_json(
        root,
        "451=examples/_shared/line-kind.js",
        "455=examples/skyscraper/component.js",
    )
    listed = loop.read_clumps(path)
    live = [
        dict(c, workspace="/w/implement-451") for c in listed if c["tickets"] == [451]
    ]
    rest = [c for c in listed if c["tickets"] != [451]]
    state = loop.frontier(rest, live, RULED)
    assert state["dispatchable"] == [], state
    assert [h["clump"]["tickets"] for h in state["held"]] == [[455]], state


def test_a_repo_declaring_nothing_keeps_each_candidate_its_own_clump(repo):
    root = repo(
        {"a/one.js": "x\n", "a/two.js": "x\n", "b/three.js": "x\n"}, agents=None
    )
    got = C.clumps(
        root,
        [
            candidate(1, "a/one.js"),
            candidate(2, "a/two.js"),
            candidate(3, "b/three.js"),
        ],
    )
    assert got["mode"] == "subtree", got
    assert numbers(got) == [[1], [2], [3]], got


def test_one_each_is_no_longer_an_option(repo):
    root = repo({"a/one.js": "x\n"}, agents=None)
    out = subprocess.run(
        [sys.executable, CLOSURE, "--json", "--one-each", root, "1=a/one.js"],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 2, out
    assert "unknown option --one-each" in out.stderr, out.stderr
    assert out.stdout == "", out.stdout


def test_the_fallback_is_announced_in_stated_words(repo):
    root = repo(SHARED, agents=None)
    got = C.clumps(root, [candidate(1, "docs/notes.md")])
    assert got["announcement"] == (
        "clumping: no closure \u2014 AGENTS.md declares no include closure, so "
        "the hold reads only the files each candidate names, and the "
        "files under a directory a candidate names; each candidate is its own "
        "clump"
    ), got


def test_a_declared_grammar_is_announced_with_its_directive_and_generator(repo):
    root = repo(SHARED)
    got = C.clumps(root, [candidate(1, "docs/notes.md")])
    assert got["mode"] == "closure", got
    assert got["announcement"] == (
        "clumping: include closure, from AGENTS.md "
        "(directive `#include <path>`, generator `make examples`); each "
        "candidate is its own clump"
    ), got


def test_a_declared_none_is_announced_as_its_own_third_answer(repo):
    # Silence and a stated None both clump each candidate on its own files
    # here; the report must still tell them apart, because silence is a gap
    # someone should close and None is the truth about the repo.
    root = repo(
        SHARED, agents="## Include closure\n\nNone \u2014 nothing is generated.\n"
    )
    got = C.clumps(root, [candidate(1, "docs/notes.md")])
    assert got["mode"] == "no-include-graph", got
    assert got["announcement"] == (
        "clumping: include closure, from AGENTS.md (declared None: this repo "
        "has no include graph, so each candidate closes over its own files); "
        "each candidate is its own clump"
    ), got


def test_the_whole_queue_is_resolved_against_one_repo_scan(repo, monkeypatch):
    # Per-candidate resolution is the expense the declaration exists to
    # avoid; a queue of ten candidates must not read the repo ten times.
    root = repo(SHARED)
    scans = []
    real = C.repo_files
    monkeypatch.setattr(C, "repo_files", lambda r: (scans.append(r), real(r))[1])
    C.clumps(root, [candidate(n, "docs/notes.md") for n in range(1, 11)])
    assert len(scans) == 1, scans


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


def test_the_command_line_prints_the_mode_and_the_clumps(repo):
    root = repo(SHARED)
    out = subprocess.run(
        [
            sys.executable,
            CLOSURE,
            root,
            "451=examples/_shared/line-kind.js",
            "455=examples/skyscraper/component.js",
            "501=docs/notes.md",
        ],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0, out
    assert "directive `#include <path>`" in out.stdout, out.stdout
    assert "clump #451  (" in out.stdout, out.stdout
    assert "clump #455  (" in out.stdout, out.stdout
    assert "clump #501  (" in out.stdout, out.stdout
    assert "family" not in out.stdout, out.stdout


def test_the_command_line_says_when_no_closure_was_resolved(repo):
    # The conservative mode's own output shape: what it prints are the files
    # the tickets named, and the line says so rather than calling them a
    # closure.
    root = repo({"a/one.js": "x\n", "b/two.js": "x\n"}, agents=None)
    out = subprocess.run(
        [sys.executable, CLOSURE, root, "1=a/one.js", "2=b/two.js"],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0, out
    assert "clumping: no closure" in out.stdout, out.stdout
    assert "named, no closure resolved" in out.stdout, out.stdout
    assert "in the closure" not in out.stdout, out.stdout


def test_a_malformed_candidate_is_one_stderr_line_not_a_traceback(repo):
    root = repo(SHARED)
    out = subprocess.run(
        [sys.executable, CLOSURE, root, "not-a-candidate"],
        capture_output=True,
        text=True,
    )
    assert out.returncode == 1, out
    assert out.stderr.startswith("closure.py: "), out.stderr
    assert "Traceback" not in out.stderr, out.stderr


def test_a_dot_slash_spelling_is_the_bare_file(repo):
    # `./a/one.js` is ordinary ticket-body and command-line spelling, and the
    # hold in `loop.py dispatch` compares paths as strings.
    root = repo({"a/one.js": "x\n"}, agents=None)
    got = C.clumps(root, [candidate(1, "./a/one.js")])
    assert got["clumps"][0]["files"] == ["a/one.js"], got


def test_an_absolute_candidate_path_is_the_file_it_names(repo):
    root = repo(SHARED)
    got = C.clumps(
        root,
        [
            candidate(451, str(Path(root, "examples/_shared/line-kind.js"))),
            candidate(455, "examples/skyscraper/component.js"),
        ],
    )
    assert numbers(got) == [[451], [455]], got


def test_a_candidate_file_outside_the_repo_is_refused_not_guessed_at(repo):
    root = repo(SHARED)
    with pytest.raises(C.ClosureError) as exc:
        C.resolve_closure(root, ["../elsewhere/x.js"])
    assert "outside the repo" in str(exc.value), exc.value


def test_a_fenced_directive_in_a_doc_is_an_example_not_an_edge(repo):
    # `references/closure.md` shows the repo's include line; so will any doc
    # explaining the grammar. A quoted example must not join that doc to the
    # snippet's closure.
    root = repo(
        {
            "_shared/line-kind.js": "x\n",
            "docs/guide.md": "example:\n\n```\n#include ../_shared/line-kind.js\n```\n",
        }
    )
    got = C.resolve_closure(root, ["_shared/line-kind.js"])
    assert got == {"_shared/line-kind.js"}, got


def test_a_triple_backtick_in_source_does_not_hide_the_directives_after_it(repo):
    # The other direction, and the expensive one: a ``` line in a source file
    # means nothing in particular, and reading it as a fence would drop a real
    # includer out of the closure.
    root = repo(
        {
            "_shared/line-kind.js": "x\n",
            "comp.js": "const doc = `\n```\n`;\n#include _shared/line-kind.js\n",
        }
    )
    got = C.resolve_closure(root, ["_shared/line-kind.js"])
    assert "comp.js" in got, got


def test_an_indented_directive_in_a_doc_is_an_example_not_an_edge(repo):
    # An indented block is a code block by the same CommonMark rule
    # `declaration_section` now applies, and the same doc explaining the
    # grammar is exactly as likely to show the include line indented as
    # fenced.
    root = repo(
        {
            "_shared/line-kind.js": "x\n",
            "docs/guide.md": "example:\n\n    #include ../_shared/line-kind.js\n",
        }
    )
    got = C.resolve_closure(root, ["_shared/line-kind.js"])
    assert got == {"_shared/line-kind.js"}, got


def test_a_directory_that_cannot_be_read_is_refused_not_skipped(repo):
    root = repo(SHARED)
    Path(root, "examples/skyscraper").chmod(0o000)
    with pytest.raises(C.ClosureError) as exc:
        C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert "cannot read" in str(exc.value), exc.value


def test_a_binary_file_is_not_scanned_for_directives(repo):
    root = repo({"_shared/line-kind.js": "x\n"})
    with Path(root, "build.bin").open("wb") as fh:
        # The directive is spelled exactly as a text file would spell it,
        # so the only thing keeping this file out of the closure is the
        # binary skip itself.
        fh.write(b"\x00\x01\n#include _shared/line-kind.js\n")
    got = C.resolve_closure(root, ["_shared/line-kind.js"])
    assert got == {"_shared/line-kind.js"}, got


def test_a_skipped_directory_holds_no_edges(repo):
    root = repo(
        {
            "_shared/line-kind.js": "x\n",
            "node_modules/dep/comp.js": "#include ../../_shared/line-kind.js\n",
        }
    )
    Path(root, "node_modules").chmod(0o000)
    got = C.resolve_closure(root, ["_shared/line-kind.js"])
    assert got == {"_shared/line-kind.js"}, got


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
    with pytest.raises(C.ClosureError) as exc:
        C.clumps(root, [candidate(1, "docs/notes.md")])
    assert "<path>" in str(exc.value), exc.value


def test_a_subtree_clump_carries_no_closure_key(repo):
    # There is no closure in this mode, and a `closure` key holding the
    # tickets' declared files would hand a consumer back the declared seams
    # this reader exists to stop trusting.
    root = repo({"a/one.js": "x\n"}, agents=None)
    got = C.clumps(root, [candidate(1, "a/one.js")])
    assert "closure" not in got["clumps"][0], got
    assert got["clumps"][0]["files"] == ["a/one.js"], got


def test_a_resolved_clump_carries_both_its_files_and_its_closure(repo):
    root = repo(SHARED)
    got = C.clumps(root, [candidate(451, "examples/_shared/line-kind.js")])
    clump = got["clumps"][0]
    assert clump["files"] == ["examples/_shared/line-kind.js"], clump
    assert "examples/thermo/component.js" in clump["closure"], clump


def test_a_directive_past_the_old_megabyte_cutoff_is_still_an_edge(repo):
    # A scan that stopped at 1 MB would report the closure as complete.
    # This repo tracks a 3.5 MB minified bundle, and a minified bundle is one
    # enormous line, so where a truncation lands has nothing to do with the
    # content. A missed edge is two workers in the same files.
    filler = "// pad\n" * 200_000  # ~1.4 MB, past the old cutoff
    root = repo(
        {
            "_shared/line-kind.js": "x\n",
            "bundle.js": filler + "#include _shared/line-kind.js\n",
        }
    )
    got = C.resolve_closure(root, ["_shared/line-kind.js"])
    assert "bundle.js" in got, sorted(got)


def test_a_file_past_the_scan_limit_fails_the_resolve(repo):
    # The limit is a memory ceiling, not a truncation point: past it the
    # closure is unresolved and says so.
    root = repo({"_shared/line-kind.js": "x\n", "huge.js": "y" * 5000})
    decl = C.declaration(root)
    with pytest.raises(C.ClosureError) as exc:
        C.include_edges(root, decl, limit=1000)
    refused = str(exc.value)
    assert "scan limit" in refused and "huge.js" in refused, refused


def test_gitignored_oversized_files_do_not_break_the_resolve(repo):
    root = repo(
        {
            **SHARED,
            ".gitignore": ".scratch/\n",
            ".scratch/copycat-rsl/b14-solutions.txt": "",
        }
    )
    huge = str(Path(root, ".scratch/copycat-rsl/b14-solutions.txt"))
    with Path(huge).open("wb") as fh:
        fh.truncate(C.SCAN_LIMIT + 1)
    got = C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert got == {
        "examples/_shared/line-kind.js",
        "examples/skyscraper/component.js",
        "examples/thermo/component.js",
    }, got

    Path(root, ".gitignore").unlink()
    with pytest.raises(C.ClosureError) as exc:
        C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    refused = str(exc.value)
    assert "scan limit" in refused, refused
    assert "b14-solutions.txt" in refused, refused


def test_tracked_and_untracked_includers_survive_ignore_rules(repo):
    root = repo(
        {
            "shared.js": "x\n",
            ".gitignore": ".scratch/\n",
            ".scratch/tracked\ncomponent.js": "#include ../shared.js\n",
            ".scratch/ignored.js": "#include ../shared.js\n",
            "untracked café.js": "#include shared.js\n",
        }
    )
    git(root, "add", "-f", "shared.js", ".scratch/tracked\ncomponent.js")
    got = C.resolve_closure(root, ["shared.js"])
    assert got == {
        "shared.js",
        ".scratch/tracked\ncomponent.js",
        "untracked café.js",
    }, got


def test_a_tracked_file_matching_ignore_rules_still_has_a_scan_limit(repo):
    root = repo({"shared.js": "x\n", ".gitignore": "huge.js\n", "huge.js": "y" * 5000})
    git(root, "add", "-f", "huge.js")
    with pytest.raises(C.ClosureError) as exc:
        C.include_edges(root, C.declaration(root), limit=1000)
    refused = str(exc.value)
    assert "scan limit" in refused and "huge.js" in refused, refused


def test_a_failed_git_listing_is_not_an_empty_closure(repo):
    root = repo(SHARED)
    with Path(root, ".git/index").open("w") as fh:
        fh.write("broken index\n")
    with pytest.raises(C.ClosureError) as exc:
        C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert "git ls-files" in str(exc.value), exc.value


@pytest.fixture
def fake_git_on_path(tmp_path_factory):
    """Factory: a directory holding a `git` that runs `script`, and nothing
    else."""

    def make(script):
        bin_dir = tmp_path_factory.mktemp("fake-git")
        path = bin_dir / "git"
        path.write_text("#!/bin/sh\n" + script + "\n")
        path.chmod(0o755)
        return str(bin_dir)

    return make


def test_a_missing_git_is_not_an_empty_closure(repo, monkeypatch):
    root = repo(SHARED)
    monkeypatch.setenv("PATH", "/nonexistent")
    with pytest.raises(C.ClosureError) as exc:
        C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert "cannot read" in str(exc.value), exc.value


def test_a_git_that_fails_silently_is_not_an_empty_closure(
    repo, fake_git_on_path, monkeypatch
):
    # Exit status alone: no stderr for the other clause to catch.
    root = repo(SHARED)
    monkeypatch.setenv("PATH", fake_git_on_path("exit 1"))
    with pytest.raises(C.ClosureError) as exc:
        C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert "git ls-files" in str(exc.value), exc.value


def test_a_git_that_warns_on_stderr_but_exits_zero_still_lists_its_files(
    repo, fake_git_on_path, monkeypatch
):
    # A config warning is stderr on a good run; the exit status decides. The
    # fake warns, then runs the real git with the flags it was given.
    root = repo(SHARED)
    real = shutil.which("git")
    monkeypatch.setenv(
        "PATH",
        fake_git_on_path(f"echo 'warning: noisy config' >&2\nexec {real} \"$@\""),
    )
    got = C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert "examples/skyscraper/component.js" in got, got


def test_the_scan_pins_git_to_the_c_locale(repo, fake_git_on_path, monkeypatch):
    # The unreadable-directory guard matches git's English warning text.
    root = repo(SHARED)
    monkeypatch.setenv(
        "PATH",
        fake_git_on_path(
            '[ "$LC_ALL" = C ] || exit 1\nexec ' + shutil.which("git") + ' "$@"'
        ),
    )
    # A refusal here (the fake exited 1) raises and fails the test.
    got = C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert "examples/skyscraper/component.js" in got, got


def test_a_callers_git_environment_does_not_redirect_the_scan(repo, monkeypatch):
    # A hook or rebase exports GIT_DIR for its own repo; the scan is of `root`.
    other = repo({"unrelated.js": "x\n"})
    root = repo(SHARED)
    monkeypatch.setenv("GIT_DIR", str(Path(other, ".git")))
    monkeypatch.setenv("GIT_WORK_TREE", other)
    got = C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert "examples/skyscraper/component.js" in got, got


def test_a_callers_git_config_environment_still_reaches_the_scan_1254(
    repo, tmp_path, monkeypatch
):
    # GIT_CONFIG_* repoints nothing, and stripping it drops settings the
    # scan needs (a `safe.directory` passed this way). An excludesFile
    # passed the same way shows it arrived.
    root = repo(SHARED)
    ignores = tmp_path / "ignores"
    ignores.write_text("component.js\n")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.excludesFile")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", str(ignores))
    got = C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert "examples/skyscraper/component.js" not in got, got


def test_an_unreadable_gitignored_directory_does_not_break_the_resolve(repo):
    root = repo({**SHARED, ".gitignore": ".scratch/\n", ".scratch/notes.txt": "x\n"})
    Path(root, ".scratch").chmod(0o000)
    got = C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert "examples/skyscraper/component.js" in got, got


def test_an_unreadable_skipped_directory_does_not_break_the_resolve_1254(repo):
    # The .gitignore case above also passes a design that filters git's
    # list afterwards with no --exclude, because git never opens an
    # ignored directory. A SKIP_DIRS directory no .gitignore names is opened
    # unless the --exclude arguments keep git out of it.
    root = repo({**SHARED, "node_modules/pkg/index.js": "x\n"})
    Path(root, "node_modules").chmod(0o000)
    got = C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert "examples/skyscraper/component.js" in got, got


def test_a_file_that_cannot_be_opened_is_not_a_file_with_no_includes(repo):
    # `None` from read_text means "not text, so no edges here". A file that
    # could not be opened is "I cannot tell" — the same posture the module
    # already takes for a directory it cannot list.
    root = repo(SHARED)
    Path(root, "examples/skyscraper/component.js").chmod(0o000)
    with pytest.raises(C.ClosureError) as exc:
        C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert "cannot read" in str(exc.value), exc.value


PY_ROOT = (
    "## Include closure\n\n- **Directive**: `python imports`\n"
    "- **Paths**: repo-root\n- **Generator**: `none`\n"
)
PY_FILE = PY_ROOT.replace("repo-root", "relative to the including file")


@pytest.fixture
def py_closure(repo):
    def resolve(files, target="codec.py", agents=PY_ROOT):
        return C.resolve_closure(repo(files, agents=agents), [target])

    return resolve


def test_the_directive_is_matched_whatever_its_case_and_spacing(repo):
    text = "## Include closure\n- **Directive**: `Python   Imports`\n"
    got = C.resolve_closure(
        repo({"codec.py": "x\n", "a.py": "import codec\n"}, agents=text), ["codec.py"]
    )
    assert got == {"codec.py", "a.py"}, got


def test_each_import_form_is_an_edge_to_the_module_file(py_closure):
    forms = {
        "a.py": "import codec\n",
        "b.py": "import codec as c\n",
        "c.py": "import os, codec\n",
        "d.py": "from codec import encode\n",
        "e.py": "def f():\n    import codec\n",
    }
    got = py_closure({"codec.py": "x = 1\n", **forms, "none.py": "import os\n"})
    assert got == {"codec.py", *forms}, got


def test_a_dotted_import_follows_the_path_and_a_package_is_init(py_closure):
    files = {
        "pkg/__init__.py": "",
        "pkg/sub.py": "x = 1\n",
        "a.py": "import pkg.sub\n",
        "b.py": "from pkg import thing\n",
        "c.py": "from pkg.sub import y\n",
    }
    assert py_closure(files, "pkg/sub.py") == {"pkg/sub.py", "a.py", "c.py"}
    assert py_closure(files, "pkg/__init__.py") == {"pkg/__init__.py", "b.py"}


def test_a_from_import_of_a_submodule_is_an_edge_to_that_file(py_closure):
    files = {
        "pkg/__init__.py": "",
        "pkg/sub.py": "x = 1\n",
        "a.py": "from pkg import sub\n",
    }
    assert py_closure(files, "pkg/sub.py") == {"pkg/sub.py", "a.py"}


def test_a_name_with_no_tracked_file_drops_out(py_closure):
    got = py_closure(
        {"codec.py": "x\n", "a.py": "import json, numpy\nimport os.path\n"}
    )
    assert got == {"codec.py"}, got


def test_a_relative_import_is_out_of_scope(py_closure):
    got = py_closure(
        {
            "codec.py": "x\n",
            "a.py": "from . import codec\n",
            "b.py": "from .codec import x\n",
        }
    )
    assert got == {"codec.py"}, got


def test_a_valid_file_with_a_parse_warning_is_read_without_noise(repo):
    root = repo(
        {"codec.py": "x\n", "a.py": 'import codec\ns = "\\d"\n'}, agents=PY_ROOT
    )
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("error")
        got = C.resolve_closure(root, ["codec.py"])
    assert got == {"codec.py", "a.py"} and not seen, (got, seen)


def test_a_python_file_that_is_not_text_fails_the_resolve_by_name(repo):
    root = repo({"codec.py": "x\n", "nul.py": "import codec\0\n"}, agents=PY_ROOT)
    with pytest.raises(C.ClosureError) as exc:
        C.resolve_closure(root, ["codec.py"])
    assert "nul.py" in str(exc.value), exc.value


def test_an_import_in_a_string_or_comment_is_not_an_edge(py_closure):
    src = '# import codec\ns = "import codec"\n'
    assert py_closure({"codec.py": "x\n", "a.py": src}) == {"codec.py"}


def test_paths_repo_root_resolves_from_the_root_not_the_includer(py_closure):
    files = {"codec.py": "x\n", "puzzles/p/build.py": "import codec\n"}
    assert py_closure(files) == {"codec.py", "puzzles/p/build.py"}
    assert py_closure(files, agents=PY_FILE) == {"codec.py"}


def test_paths_file_relative_resolves_against_the_includers_directory(py_closure):
    files = {"puzzles/p/helper.py": "x\n", "puzzles/p/build.py": "import helper\n"}
    got = py_closure(files, "puzzles/p/helper.py", agents=PY_FILE)
    assert got == {"puzzles/p/helper.py", "puzzles/p/build.py"}, got
    assert py_closure(files, "puzzles/p/helper.py") == {"puzzles/p/helper.py"}


def test_only_python_files_are_read_for_imports(py_closure):
    got = py_closure({"codec.py": "x\n", "notes.md": "import codec\n"})
    assert got == {"codec.py"}, got


def test_a_python_file_that_does_not_parse_fails_the_resolve_by_name(repo):
    root = repo({"codec.py": "x\n", "bad.py": "def (:\n"}, agents=PY_ROOT)
    with pytest.raises(C.ClosureError) as exc:
        C.resolve_closure(root, ["codec.py"])
    assert "bad.py" in str(exc.value), exc.value


def test_python_imports_give_each_clump_the_importers_of_its_target(repo):
    files = {
        "codec.py": "x\n",
        "toolkit.py": "y\n",
        "one.py": "import codec\n",
        "two.py": "from toolkit import y\n",
    }
    got = C.clumps(
        repo(files, agents=PY_ROOT),
        [candidate(1, "codec.py"), candidate(2, "toolkit.py")],
    )
    assert [c["closure"] for c in got["clumps"]] == [
        ["codec.py", "one.py"],
        ["toolkit.py", "two.py"],
    ], got


# `sys.path` inserts (#1981): a skill's script puts a sibling directory on the
# path and imports a helper from it, so the module name resolves against that
# directory and against neither the repo root nor the importing file's own.
AGENT_SKILLS = (
    "## Include closure\n\n- **Directive**: `python imports`\n"
    "- **Paths**: relative to the including file\n"
)
SKILLS_SHAPED = {
    "common/helper.py": "X = 1\n",
    "other/unrelated.py": "Y = 1\n",
    "implement/tool.py": (
        "import os, sys\n"
        "sys.path.insert(0, os.path.join(os.path.dirname("
        'os.path.abspath(__file__)), "..", "common"))\n'
        "import helper\n"
    ),
    "implement/tool_test.py": (
        "import sys\nfrom pathlib import Path\n"
        "sys.path.insert(0, str(Path(__file__).resolve().parent.parent"
        ' / "common"))\nimport helper\n'
    ),
    "implement/third.py": (
        "import os, sys\nHERE = os.path.dirname(os.path.abspath(__file__))\n"
        'sys.path.append(os.path.join(HERE, "..", "common"))\n'
        "from helper import X\n"
    ),
    "implement/bare.py": "import helper\n",
}


def test_a_helper_imported_through_a_sys_path_insert_is_in_the_closure(py_closure):
    got = py_closure(SKILLS_SHAPED, "common/helper.py", agents=AGENT_SKILLS)
    assert got == {
        "common/helper.py",
        "implement/tool.py",
        "implement/tool_test.py",
        "implement/third.py",
    }, got


def test_an_unparsable_file_under_a_fixtures_directory_is_skipped(py_closure):
    # tests/fixtures/ holds deliberately broken files (#1981); their imports
    # reach no real code, so they must not fail every resolve.
    files = {
        "codec.py": "x\n",
        "a.py": "import codec\n",
        "tests/fixtures/x/broken.py": "def f(:\n    pass\n",
    }
    assert py_closure(files) == {"codec.py", "a.py"}


def test_an_unparsable_file_elsewhere_still_fails_the_resolve(py_closure):
    with pytest.raises(C.ClosureError) as exc:
        py_closure({"codec.py": "x\n", "tools/broken.py": "def f(:\n"})
    assert "tools/broken.py" in str(exc.value), exc.value


def test_an_os_pardir_insert_is_read_as_the_parent(py_closure):
    files = {
        "common/helper.py": "X = 1\n",
        "implement/tool.py": (
            "import os, sys\nsys.path.insert(0, os.path.join("
            'os.path.dirname(__file__), os.pardir, "common"))\n'
            "import helper\n"
        ),
    }
    assert py_closure(files, "common/helper.py", agents=AGENT_SKILLS) == {
        "common/helper.py",
        "implement/tool.py",
    }


def test_a_parents_index_insert_is_read(py_closure):
    files = {
        "common/helper.py": "X = 1\n",
        "a/b/tool.py": (
            "import sys\nfrom pathlib import Path\n"
            "sys.path.insert(0, str(Path(__file__).resolve()"
            '.parents[2] / "common"))\nimport helper\n'
        ),
    }
    assert py_closure(files, "common/helper.py", agents=AGENT_SKILLS) == {
        "common/helper.py",
        "a/b/tool.py",
    }


def test_a_parsable_fixture_keeps_its_edges(py_closure):
    files = {
        "tests/fixtures/x/sample.py": "X = 1\n",
        "tests/fixtures/x/test_sample.py": "import sample\n",
    }
    assert py_closure(files, "tests/fixtures/x/sample.py", agents=AGENT_SKILLS) == {
        "tests/fixtures/x/sample.py",
        "tests/fixtures/x/test_sample.py",
    }
