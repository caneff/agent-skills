"""Tests for error-handling's JavaScript pass, against the real pinned ESLint."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parent.parent / "all-audits" / "harness")
)
from audit_copy import copy_audit

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SCRIPT = str(HERE / "js_audit.py")


@pytest.fixture(scope="session", autouse=True)
def node_tools():
    """The pinned ESLint, installed once from the lockfile; never fetched by
    the audit itself."""
    subprocess.run(
        [
            sys.executable,
            str(REPO / "common" / "scratch_run.py"),
            "install",
            str(REPO),
            "900",
        ],
        check=True,
    )


def _run(root, script=SCRIPT, **env):
    clean = {k: v for k, v in os.environ.items() if k != "ESLINT_BIN"}
    return subprocess.run(
        [sys.executable, script, str(root)],
        capture_output=True,
        text=True,
        env=dict(clean, **env),
    )


def _rows(root):
    r = _run(root)
    assert r.returncode == 0, r.stderr
    return [json.loads(line) for line in r.stdout.splitlines()]


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True)


def _repo(tmp_path, files):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    _git(root, "add", "-A")
    return root


def test_the_fixture_matches_the_answer_key(tmp_path):
    root = _repo(
        tmp_path, {"sample.mjs": (HERE / "fixtures" / "sample.mjs").read_text()}
    )
    key = (HERE / "fixtures" / "answer-key.md").read_text().split("## JavaScript")[1]
    expected = [
        (int(cells[1]), cells[2].strip("` "))
        for cells in ([c.strip() for c in line.split("|")] for line in key.splitlines())
        if len(cells) > 3 and cells[1].isdigit()
    ]
    assert [(r["line"], r["category"]) for r in _rows(root)] == expected


@pytest.mark.parametrize(
    ("source", "shape"),
    [
        ("try { a() } catch {}", "empty-catch"),
        ("try { a() } catch (e) {}", "empty-catch"),
        ("try { a() } catch (e) { /* ignore */ }", "empty-catch"),
        ("p().catch(() => {})", "empty-promise-catch"),
        ("p().catch(async (e) => {})", "empty-promise-catch"),
        ("p().catch(function () {})", "empty-promise-catch"),
        ("p()?.catch(() => {})", "empty-promise-catch"),
        ("p().catch(() => undefined)", "empty-promise-catch"),
        ("p().catch(() => null)", "empty-promise-catch"),
        ("p().catch(() => void 0)", "empty-promise-catch"),
        ("p().catch(() => { return })", "empty-promise-catch"),
        ("p().catch(() => { return null })", "empty-promise-catch"),
        ("p().catch(function () { return undefined })", "empty-promise-catch"),
        ("try { a() } catch (e) { console.log(e) }", "log-only-catch"),
        ("try { a() } catch (e) { console.debug(e) }", "log-only-catch"),
    ],
)
def test_each_swallowing_shape_is_a_finding(tmp_path, source, shape):
    rows = _rows(_repo(tmp_path, {"a.js": f"// x\n{source}\n"}))
    assert [(r["file"], r["line"], r["category"]) for r in rows] == [("a.js", 2, shape)]
    assert rows[0]["summary"] == f"{shape.replace('-', ' ')} at a.js:2"
    assert rows[0]["bucket"] == "fix"


@pytest.mark.parametrize(
    "source",
    [
        "try { a() } catch (e) { throw wrap(e) }",
        "try { a() } catch (e) { handle(e) }",
        "try { a() } catch (e) { console.error(e) }",
        "try { a() } catch (e) { console.log(e); handle(e) }",
        "try { a() } finally {}",
        "if (a) {}",
        "p().catch(handle)",
        "p().catch((e) => handle(e))",
        "p().catch(() => 0)",
        "p().catch(() => false)",
        "p().catch(() => fallback)",
        "p().catch(() => void report())",
        "p().catch(() => { return fallback })",
        "p().then(() => {})",
        'router.catch("/missing", () => {})',
        "try { a() } catch {} // eslint-disable-line no-empty -- optional",
        "// eslint-disable-next-line -- optional\ntry { a() } catch {}",
        "/* eslint-disable-next-line no-empty, no-console -- optional */\ntry { a() } catch {}",
    ],
)
def test_a_handled_or_explained_site_is_not_a_finding(tmp_path, source):
    assert _rows(_repo(tmp_path, {"a.js": f"{source}\n"})) == []


@pytest.mark.parametrize(
    ("source", "said"),
    [
        (
            "// eslint-disable-next-line no-empty\ntry { a() } catch {}",
            "states no reason",
        ),
        (
            "// eslint-disable-next-line no-empty -- \ntry { a() } catch {}",
            "states no reason",
        ),
        (
            "// eslint-disable-next-line no-console -- why\ntry { a() } catch {}",
            "empty catch",
        ),
        ("// eslint-disable-line no-empty -- why\ntry { a() } catch {}", "empty catch"),
        (
            'f("eslint-disable-line no-empty -- why"); try { a() } catch {}',
            "empty catch",
        ),
    ],
)
def test_a_disable_without_a_reason_for_this_site_is_still_a_finding(
    tmp_path, source, said
):
    rows = _rows(_repo(tmp_path, {"a.js": f"{source}\n"}))
    assert [r["category"] for r in rows] == ["empty-catch"]
    assert said in rows[0]["summary"], rows


def test_every_javascript_suffix_is_read_and_untracked_files_are_not(tmp_path):
    bad = "try { a() } catch {}\n"
    root = _repo(tmp_path, {f"a{s}": bad for s in (".js", ".mjs", ".cjs", ".jsx")})
    (root / "b.js").write_text(bad)
    assert [(r["file"], r["category"]) for r in _rows(root)] == [
        (f"a{s}", "empty-catch") for s in (".cjs", ".js", ".jsx", ".mjs")
    ]


def test_jsx_syntax_is_judged(tmp_path):
    source = "const A = () => <p>x</p>;\ntry { a() } catch {}\n"
    root = _repo(tmp_path, {"a.jsx": source, "b.js": source})
    assert [(r["file"], r["line"], r["category"]) for r in _rows(root)] == [
        ("a.jsx", 2, "empty-catch"),
        ("b.js", 2, "empty-catch"),
    ]


def test_the_swept_repo_eslint_config_is_neither_read_nor_written(tmp_path):
    """A config that would throw if loaded, and a config comment that would
    switch the rule off: neither changes the answer."""
    root = _repo(
        tmp_path,
        {
            "eslint.config.mjs": 'throw new Error("config read");\n',
            "a.js": "/* eslint no-restricted-syntax: off */\ntry { a() } catch {}\n",
        },
    )
    before = sorted(p.name for p in root.iterdir())
    assert [(r["file"], r["line"]) for r in _rows(root)] == [("a.js", 2)]
    assert sorted(p.name for p in root.iterdir()) == before


def test_a_file_eslint_cannot_parse_is_a_row_not_silence(tmp_path):
    root = _repo(tmp_path, {"bad.js": "const = ;\n", "ok.js": "a();\n"})
    rows = _rows(root)
    assert [(r["file"], r["line"], r["category"], r["bucket"]) for r in rows] == [
        ("bad.js", 1, "unparsed", "unsure")
    ]
    assert "Parsing error" in rows[0]["failure"], rows


def test_a_repo_with_no_javascript_has_no_rows_and_needs_no_eslint(tmp_path):
    r = _run(_repo(tmp_path, {"a.py": "pass\n"}), ESLINT_BIN=str(tmp_path / "gone"))
    assert (r.returncode, r.stdout) == (0, ""), r.stderr


@pytest.mark.parametrize(
    ("body", "said"),
    [
        ("echo boom >&2; exit 2", "ESLint exited 2: boom"),
        ("echo nonsense", "not its JSON"),
        ("echo '[]'", "reported 0 of 1 files"),
    ],
)
def test_an_eslint_that_fails_is_never_no_findings(tmp_path, body, said):
    stub = tmp_path / "eslint"
    stub.write_text(f"#!/bin/sh\n{body}\n")
    stub.chmod(0o755)
    r = _run(_repo(tmp_path, {"a.js": "a();\n"}), ESLINT_BIN=str(stub))
    assert (r.returncode, r.stdout) == (1, ""), (r.returncode, r.stdout, r.stderr)
    assert said in r.stderr, r.stderr


def test_an_eslint_that_is_not_installed_names_npm_ci(tmp_path):
    skills = tmp_path / "skills"
    script = copy_audit(skills, "error-handling/js_audit.py")
    root = _repo(tmp_path, {"a.js": "a();\n"})
    r = _run(root, script=script)
    assert (r.returncode, r.stdout) == (1, ""), (r.returncode, r.stdout, r.stderr)
    assert "eslint is not installed" in r.stderr, r.stderr
    assert f"`npm ci` in {skills}" in r.stderr, r.stderr


def test_several_sites_on_one_line_are_counted(tmp_path):
    rows = _rows(_repo(tmp_path, {"min.js": "try{a()}catch{}try{b()}catch{}x();\n"}))
    assert [(r["line"], r["category"], r["extra"]["sites"]) for r in rows] == [
        (1, "empty-catch", 2)
    ]
    assert rows[0]["summary"] == "empty catch at min.js:1 (2 sites)"


@pytest.mark.parametrize(
    "sloppy", ["if (x) return;", "with (o) {}", "var n = 017;", "var await = 1;"]
)
def test_a_classic_script_is_judged_not_unparsed(tmp_path, sloppy):
    """A `.js` file that is no strict module is read again as a script."""
    root = _repo(tmp_path, {"sub/old.js": f"{sloppy}\ntry {{ a() }} catch {{}}\n"})
    assert [(r["file"], r["line"], r["category"]) for r in _rows(root)] == [
        ("sub/old.js", 2, "empty-catch")
    ]


def test_a_tracked_file_missing_from_the_tree_holds_no_code(tmp_path):
    root = _repo(tmp_path, {"gone.js": "a();\n", "a.js": "try { a() } catch {}\n"})
    (root / "gone.js").unlink()
    assert [r["file"] for r in _rows(root)] == ["a.js"]
