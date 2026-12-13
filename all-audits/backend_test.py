"""The audit backend (#2477): a sweep starts exactly the `claude` argv and
prompt it started before `run_one` took a backend."""

from pathlib import Path

from driver_test import _mkdirs, _sweep_with_fake_claude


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
    assert prompts.read_text().startswith(f"/dead-code {swept}\n"), prompts.read_text()[
        :120
    ]
