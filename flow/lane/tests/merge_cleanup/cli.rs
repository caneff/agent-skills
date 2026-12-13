//! Tests: `--help`, argument refusals and a run without herdr.

use super::*;

#[test]
fn help_prints_the_header_and_exits_zero() {
    let c = Cleanup::new();
    let run = c.mc(Tools::Full, &["--help"], &[]);
    assert!(run.ok);
    assert!(run.stdout.starts_with("The tail the controller runs after squash-merging a worker's PR"), "{}", run.stdout);
    assert!(run.stdout.contains("  merge-cleanup --sweep [--root <dir>] [--yes] [--dry-run]\n"), "{}", run.stdout);
    assert!(run.stdout.contains("`git branch <branch> refs/deleted/<branch>@<short sha>` restores."), "{}", run.stdout);
    assert!(run.stdout.contains("  merge-cleanup [--repo <path>] <branch|PR number|PR URL> [--force] [--discard] [--keep-e2e-artifacts] [--unlock-agent <id>] [--dry-run] [--quiet]\n"), "{}", run.stdout);
    assert!(run.stdout.contains("--discard removes it anyway"), "{}", run.stdout);
    assert!(run.stdout.contains(".scratch/ is evidence only until the branch lands"), "{}", run.stdout);
    assert!(run.stdout.contains("printed as cache file(s), distinct\nfrom the ignored file(s) count above"), "{}", run.stdout);
}

#[test]
fn help_states_the_cache_exemption_as_a_conjunction() {
    // The help names one way in, not two: `is_cache` needs both a name in
    // CACHE_DIRS and — when that component is not the entry — a `*`
    // .gitignore on it.
    let c = Cleanup::new();
    let run = c.mc(Tools::Full, &["--help"], &[]);
    assert!(run.ok);
    let flat = run.stdout.split_whitespace().collect::<Vec<_>>().join(" ");
    assert!(!flat.contains("or inside one whose own .gitignore is `*`"), "{flat}");
    // The name list is built from CACHE_DIRS, so this pins the sentence to
    // the const: a name added or dropped there changes it and reddens this.
    assert!(!flat.contains("{cache_names}"), "{flat}");
    let sentence = "named node_modules, __pycache__, target, .venv, .pytest_cache, .ruff_cache, .mypy_cache, .hypothesis or .pants.d and,";
    assert!(flat.contains(sentence), "{flat}");
    assert!(flat.contains("Both are required"), "{flat}");
    assert!(flat.contains("a `*` .gitignore alone makes nothing a cache"), "{flat}");
}

#[test]
fn a_star_gitignore_alone_does_not_make_an_ignored_directory_a_cache() {
    // The rule the help states: a directory not named in CACHE_DIRS that
    // ignores itself wholly is still work.
    let c = Cleanup::new();
    let (r, wt) = lane_workspace(&c, "r31", "implement-31");
    std::fs::create_dir_all(wt.join("build")).unwrap();
    std::fs::write(wt.join("build/.gitignore"), "*\n").unwrap();
    std::fs::write(wt.join("build/out.bin"), "evidence\n").unwrap();
    let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/merged-one"], &[]);
    assert!(!run.ok && run.stderr.contains("ignored file(s) would be lost"), "{}", run.text());
    assert!(wt.join("build/out.bin").is_file(), "{}", run.text());
}

#[test]
fn argument_refusals_exit_one_with_their_message() {
    let c = Cleanup::new();
    let r = c.mkfixture("r1");
    let cases: &[(&[&str], &str)] = &[
        (&["--bogus"], "merge-cleanup: unknown flag: --bogus"),
        (&["--repo", s(&r), "a", "b"], "merge-cleanup: one branch at a time"),
        (&["--repo", s(&r)], "merge-cleanup: name a branch, a PR number or URL, or pass --sweep"),
        (&["--repo", "/nonexistent-repo", "x"], "merge-cleanup: not a git repo: /nonexistent-repo"),
        (&["--sweep", "x"], "merge-cleanup: --sweep takes no branch or PR"),
        (&["--sweep", "--root", "/nonexistent-root"], "merge-cleanup: no such root: /nonexistent-root"),
    ];
    for (args, want) in cases {
        let run = c.mc(Tools::Full, args, &[]);
        assert!(!run.ok && run.stderr.trim_end() == *want, "{args:?}: {}", run.text());
    }
}
