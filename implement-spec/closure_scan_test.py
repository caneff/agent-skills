"""Tests for the repo scan under the closure: which files `repo_scan` reads
for include edges, which lines of them count, and when it refuses.
"""
# ruff: noqa: F811  (a test parameter naming an imported fixture)

import shutil
from pathlib import Path

import closure as C
import pytest
import repo_scan
from closure_testlib import (  # noqa: F401  (fixtures are requested by name)
    SHARED,
    git,
    repo,
    restore_permissions,
)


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
    with pytest.raises(repo_scan.ClosureError) as exc:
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
    with pytest.raises(repo_scan.ClosureError) as exc:
        repo_scan.include_edges(root, decl, limit=1000)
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
        fh.truncate(repo_scan.SCAN_LIMIT + 1)
    got = C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert got == {
        "examples/_shared/line-kind.js",
        "examples/skyscraper/component.js",
        "examples/thermo/component.js",
    }, got

    Path(root, ".gitignore").unlink()
    with pytest.raises(repo_scan.ClosureError) as exc:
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
    with pytest.raises(repo_scan.ClosureError) as exc:
        repo_scan.include_edges(root, C.declaration(root), limit=1000)
    refused = str(exc.value)
    assert "scan limit" in refused and "huge.js" in refused, refused


def test_a_failed_git_listing_is_not_an_empty_closure(repo):
    root = repo(SHARED)
    with Path(root, ".git/index").open("w") as fh:
        fh.write("broken index\n")
    with pytest.raises(repo_scan.ClosureError) as exc:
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
    with pytest.raises(repo_scan.ClosureError) as exc:
        C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert "cannot read" in str(exc.value), exc.value


def test_a_git_that_fails_silently_is_not_an_empty_closure(
    repo, fake_git_on_path, monkeypatch
):
    # Exit status alone: no stderr for the other clause to catch.
    root = repo(SHARED)
    monkeypatch.setenv("PATH", fake_git_on_path("exit 1"))
    with pytest.raises(repo_scan.ClosureError) as exc:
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
    with pytest.raises(repo_scan.ClosureError) as exc:
        C.resolve_closure(root, ["examples/_shared/line-kind.js"])
    assert "cannot read" in str(exc.value), exc.value
