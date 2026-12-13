"""The second opinion end to end: an agy second opinion in audit sweeps
(from spec #2476).

The spec's acceptance criteria, driven through the entry points a person
reaches (`driver.py sweep`, `multi`, `load` and `index`, each a subprocess) with
a fake `claude` and a fake `agy` first on PATH, under a temporary HOME holding a
fake agy token file. A thin wrapper in front of each fake picks that audit's
findings log and failure, so one sweep carries a different case per audit:

- flag off: the claude argv and prompt are the literal ones of backend_test, and
  no agy starts, writes a file or shows on the index;
- flag on: one agy start per planned audit; each row links both reports; a
  shared, a Claude-only and an agy-only finding land in their lists; an audit
  with no findings log reads "not compared: no findings log"; a failing agy
  audit shows its named reason and the sweep exits 0; a failing Claude audit
  still exits 1;
- logged out: no agy starts and each row says why;
- a gated audit rerun at the same sha starts neither backend;
- `multi --second-opinion`, then `load` and `index` on the stored sweep: the
  same agy statuses and links, and no process started.

What a green run does NOT cover (the seam, `bash tests/all.sh`, is blind to it):
- a real `agy`: the fake answers the shapes the code expects, so a changed
  flag, output or login file is caught only by running the real thing;
- whether a model follows GRILLING.md or FINDING-BACKENDS.md, or an audit's
  prose under the no-subagent line;
- a real agy child near its print timeout on a large repo, and the checkout it
  leaves behind (the launch is unsandboxed);
- the harness behaviours around a run (#925).
"""

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "common"))
import agy_half
import agy_session
import second_opinion
from backend_test import CLAUDE_PROMPT, HARNESS
from driver_test import (
    _init_git_repo,
    _load,
    _mkdirs,
    _multi,
    _multi_fixture,
    _run_index,
    _sweep_with_fake_claude,
)

AUDITS = HERE
ONLY = "dead-code,mechanism-audit,orphan-files"

WRAPPER = """#!/usr/bin/env bash
# Pick this audit's findings log and failure, then run the shared fake.
side={side}
prompt="${{*: -1}}"
if [ "$side" = agy ]; then
  args=("$@")
  for i in "${{!args[@]}}"; do [ "${{args[$i]}}" != -p ] || prompt="${{args[$((i + 1))]}}"; done
fi
audit="$(printf '%s' "$prompt" | head -1 | grep -oP '^/\\K[a-z-]+' || true)"
d="$PER_AUDIT"
[ ! -f "$d/$side-$audit.jsonl" ] || export FAKE_{up}_FINDINGS_FILE="$d/$side-$audit.jsonl"
[ ! -f "$d/$side-$audit.exit" ] || export FAKE_{up}_EXIT="$(cat "$d/$side-$audit.exit")"
exec "{fixture}" "$@"
"""


def _row(file, line=10):
    return {"file": file, "line": line, "category": "c", "bucket": "cut"}


def _write_rows(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def _bin(tmp_path):
    """A bin dir whose `claude` and `agy` are the wrappers over the fakes."""
    bin_dir = tmp_path / "bin_dir"
    bin_dir.mkdir()
    for side in ("claude", "agy"):
        script = bin_dir / side
        script.write_text(
            WRAPPER.format(
                side=side,
                up=side.upper(),
                fixture=AUDITS / f"fake_{side}_fixture.sh",
            )
        )
        script.chmod(0o755)
    return str(bin_dir)


def _per_audit(tmp_path):
    """dead-code: one shared, one Claude-only, one agy-only finding. The other
    two audits write no findings log; orphan-files' agy run exits 3."""
    d = tmp_path / "per_audit"
    d.mkdir(exist_ok=True)
    _write_rows(d / "claude-dead-code.jsonl", [_row("shared.py"), _row("claude.py")])
    _write_rows(d / "agy-dead-code.jsonl", [_row("shared.py", 11), _row("agy.py")])
    (d / "agy-orphan-files.exit").write_text("3")
    return str(d)


def _home(tmp_path, token=True):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    if token:
        path = home / agy_session.TOKEN
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"token": {"refresh_token": "t"}}))
    return str(home)


def _lines(path):
    return Path(path).read_text().splitlines() if Path(path).exists() else []


def _sweep(tmp_path, only=ONLY, flag=True, token=True, **env):
    """One sweep of an empty directory; returns (result, out dir, logs)."""
    tmp, cache_dir = _mkdirs(tmp_path, "tmp", "cache_dir")
    logs = {k: str(tmp_path / k) for k in ("claude", "agy", "cprompts")}
    r = _sweep_with_fake_claude(
        tmp,
        cache_dir,
        _bin(tmp_path),
        only,
        ("--second-opinion",) if flag else (),
        HOME=_home(tmp_path, token),
        PER_AUDIT=_per_audit(tmp_path),
        FAKE_CLAUDE_FLAGS=logs["claude"],
        FAKE_CLAUDE_PROMPTS=logs["cprompts"],
        FAKE_AGY_STARTS=logs["agy"],
        **env,
    )
    return r, Path(tmp, "out"), logs


def _index(out):
    return Path(out, "collection", "index.html").read_text()


def _outcomes(out):
    return json.loads(Path(out, "collection", "agy", "outcomes.json").read_text())


def _norm(path, base):
    """A start log with its sweep's directory masked and its starts sorted."""
    text = Path(path).read_text().replace(str(base), "REPO")
    return sorted(t.strip() for t in text.split("\n/"))


def test_flag_off_sends_claude_the_same_commands_and_starts_no_agy(tmp_path):
    r, out, logs = _sweep(tmp_path, only="dead-code", flag=False)
    assert r.returncode == 0, r.stdout + r.stderr
    assert _lines(logs["agy"]) == []
    assert not Path(out, "collection", "agy").exists()
    assert "Second opinion" not in _index(out)
    # The argv and the whole prompt, stated literally (not against a flagged
    # sweep's, which a line added to every prompt would match too).
    assert _lines(logs["claude"]) == ["-p --permission-mode auto"]
    manifest = Path(out, "manifests", "dead-code", "manifest.json")
    assert Path(logs["cprompts"]).read_text() == CLAUDE_PROMPT.format(
        repo=tmp_path / "tmp", harness=HARNESS, manifest=manifest
    )


def test_each_audit_row_links_both_reports_and_lists_the_disagreement(tmp_path):
    r, out, logs = _sweep(tmp_path)
    assert r.returncode == 0, "an agy failure must not fail the sweep: " + r.stdout
    assert len(_lines(logs["agy"])) == 3, "one agy start per planned audit"
    text = _index(out)
    for name in ("dead-code", "mechanism-audit"):
        assert f'href="{name}/report.html"' in text
        assert f'href="agy/{name}/report.html"' in text
    assert "<p>Both (1)</p><ul><li>shared.py:10 c</li></ul>" in text
    assert "<p>Claude only (1)</p><ul><li>claude.py:10 c</li></ul>" in text
    assert "<p>agy only (1)</p><ul><li>agy.py:10 c</li></ul>" in text
    assert second_opinion.NOT_COMPARED in text, "mechanism-audit has no findings log"
    failed = _outcomes(out)["orphan-files"]
    assert failed["status"] == agy_half.FAILED and "exited 3" in failed["reason"]
    assert "exited 3" in text
    assert 'href="agy/orphan-files/report.html"' not in text
    assert Path(out, "collection", "orphan-files", "report.html").is_file()


def test_a_failing_claude_audit_still_fails_the_sweep(tmp_path):
    r, out, _ = _sweep(tmp_path, only="dead-code,duplication")
    assert r.returncode == 1, r.stdout + r.stderr
    assert "[duplication] FAILED: no manifest" in r.stdout
    assert 'href="agy/dead-code/report.html"' in _index(out)


def test_logged_out_starts_no_agy_and_each_row_says_why(tmp_path):
    r, out, logs = _sweep(tmp_path, token=False)
    assert r.returncode == 0, r.stdout + r.stderr
    assert _lines(logs["agy"]) == []
    outcomes = _outcomes(out)
    assert set(outcomes) == set(ONLY.split(","))
    reasons = {o["reason"] for o in outcomes.values()}
    assert len(reasons) == 1 and all(
        o["status"] != agy_half.DONE for o in outcomes.values()
    )
    assert reasons.pop() in _index(out)
    assert not Path(out, "collection", "agy", "dead-code").exists()


def test_a_gated_audit_rerun_at_the_same_sha_starts_neither_backend(tmp_path):
    tmp, cache_dir = _mkdirs(tmp_path, "tmp", "cache_dir")
    bin_dir = _bin(tmp_path)
    _init_git_repo(tmp)
    Path(tmp, ".git", "info", "exclude").write_text("out\ndata\n")
    claude, agy = str(tmp_path / "claude"), str(tmp_path / "agy")

    def run():
        for f in (claude, agy):
            Path(f).write_text("")
        r = _sweep_with_fake_claude(
            tmp, cache_dir, bin_dir, "domain-drift", ("--second-opinion",),
            HOME=_home(tmp_path), PER_AUDIT=_per_audit(tmp_path),
            FAKE_CLAUDE_STARTS=claude, FAKE_AGY_STARTS=agy,
        )  # fmt: skip
        assert r.returncode == 0, r.stdout + r.stderr

    run()
    assert len(_lines(claude)) == 1 and len(_lines(agy)) == 1
    run()
    assert _lines(claude) == [] and _lines(agy) == []
    out = Path(tmp, "out")
    assert _outcomes(out)["domain-drift"]["status"] == agy_half.REUSED
    assert 'href="agy/domain-drift/report.html"' in _index(out)


def test_multi_then_load_and_index_show_the_stored_second_opinion(tmp_path):
    tmp = str(tmp_path)
    (alpha,), env = _multi_fixture(tmp, ["alpha"])
    env_bin = Path(tmp, "bin")
    (env_bin / "agy").symlink_to(AUDITS / "fake_agy_fixture.sh")
    findings = tmp_path / "findings"
    _write_rows(findings, [_row("shared.py"), _row("only.py")])
    starts = str(tmp_path / "agy_starts")
    env = {
        **env,
        "HOME": _home(tmp_path),
        "FAKE_GH_BODIES": str(tmp_path / "bodies.log"),
        "FAKE_GH_ISSUE_URL": "https://github.com/caneff/alpha/issues/42",
        "FAKE_AGY_STARTS": starts,
        "FAKE_AGY_FINDINGS_FILE": str(findings),
        "FAKE_CLAUDE_FINDINGS_FILE": str(findings),
    }
    r = _multi([alpha], env, "--second-opinion")
    assert r.returncode == 0, r.stdout + r.stderr
    (stored,) = Path(tmp, "data", "all-audits", "alpha").iterdir()
    index = stored / "collection" / "index.html"

    def body():  # without the title, which names the checkout it was built for
        return re.sub(r"<h1>.*?</h1>", "", index.read_text())

    swept = body()
    assert 'href="agy/dead-code/report.html"' in swept and "Both (2)" in swept
    assert len(_lines(starts)) == 1

    index.unlink()
    assert _load(env, "42").returncode == 0
    assert body() == swept
    index.unlink()
    assert _run_index(str(stored)).returncode == 0
    assert body() == swept
    assert len(_lines(starts)) == 1, "load and index started no agy"
