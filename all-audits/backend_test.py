"""The audit backend (#2477): a sweep starts exactly the `claude` argv and
prompt it started before `run_one` took a backend."""

from pathlib import Path

from driver_testlib import _mkdirs, _sweep_with_fake_claude

HARNESS = Path(__file__).resolve().parent / "harness"

# The whole prompt a Claude audit gets, stated literally (#2477): a line
# added to, or dropped from, every prompt turns this red.
CLAUDE_PROMPT = (
    "/dead-code {repo}\n"
    "Audit the ENTIRE repository at {repo} \u2014 every source file, not a git diff or"
    " recent-changes review. Override any branch-diff or hot-spot default the skill has."
    " Exclude vendored, generated, and dependency trees (node_modules, .venv, dist, vendor,"
    " build output, lockfiles), any .git/ tree, any .scratch/ tree (earlier reports), and any"
    " worktrees/ tree \u2014 audit only the project's own tracked source. Being there is no"
    " reason to keep something: before you pass over a thing or propose polishing it, read"
    " and follow \u00a7 Whether it should exist of {harness}/AUDIT-RUN.md. Do NOT open the"
    " report: skip every step the skill has that opens it. You are one run inside an"
    " all-audits driver, and the driver opens only the final index \u2014 a page per report"
    " would bury it. Just write the report.\n"
    "After writing the report, write a manifest to {manifest} \u2014 a JSON object with"
    ' "report_path" (the report\'s absolute path), "count" (how many actionable findings),'
    ' and "headline" (the one-line verdict). This is how the sweep finds your report; it'
    " does not scan your output.\n\n"
)


def test_sweep_starts_exactly_todays_claude_argv_and_prompt(tmp_path):
    swept, cache_dir, bin_dir = _mkdirs(tmp_path, "swept", "cache_dir", "bin_dir")
    flags, prompts = Path(tmp_path, "flags"), Path(tmp_path, "prompts")
    r = _sweep_with_fake_claude(
        swept,
        cache_dir,
        bin_dir,
        "dead-code",
        AUDITS_NO_SYNTH="1",
        FAKE_CLAUDE_FLAGS=str(flags),
        FAKE_CLAUDE_PROMPTS=str(prompts),
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert flags.read_text().splitlines() == ["-p --permission-mode auto"]
    assert prompts.read_text() == CLAUDE_PROMPT.format(
        repo=swept,
        harness=HARNESS,
        manifest=Path(swept, "out/manifests/dead-code/manifest.json"),
    )


def test_scan_mutation_skips_the_second_opinion_folder_even_with_a_findings_log(
    tmp_path,
):
    import index

    for name in ("solver.py", "agy"):
        d = Path(tmp_path, name)
        d.mkdir()
        (d / "findings.jsonl").write_text("")
    assert index.scan_mutation(str(tmp_path)).modules == ["solver.py"]
