//! `--branch-only`.

use super::*;

// #2363: `--spec <n> --branch-only` is the integration-branch step on its own,
// for a run started by typing `/implement-spec`.
const BRANCH_REPO: &str = "sudokumaker-custom-constraints";

/// A `--branch-only` run over spec #395 with `extra` over the multi-slice
/// spec scenario.
fn branch_only(f: &Fixture, repo: &std::path::Path, extra: &[(&str, &str)]) -> std::process::Output {
    let base = with(&default_scenario(), &[("GH_LABELS", SPEC), ("GH_SUBISSUES_395", "3")]);
    f.dispatch(&["--repo", repo.to_str().unwrap(), "--spec", "395", "--branch-only"], &with(&base, extra))
}

/// The head of `spec-395` on origin, empty when origin has none.
fn origin_spec_head(f: &Fixture) -> String {
    git_out(&origin_of(f, BRANCH_REPO), &["rev-parse", "--verify", "-q", "refs/heads/spec-395"])
}

fn assert_started_nothing(f: &Fixture, repo: &std::path::Path) {
    let calls = f.calls();
    assert!(!calls.lines().any(|l| l.starts_with("herdr ") || l.starts_with("gh issue edit")), "started or claimed something:\n{calls}");
    assert!(!repo.join(".claude/worktrees/spec-395").exists(), "a worktree was made");
    assert_eq!(git_out(repo, &["branch", "--list", "spec-395"]), "", "a local branch was made");
}

/// A `--branch-only` run that must refuse, naming `want`, leaving origin with
/// no spec-395.
fn branch_only_refuses(extra: &[(&str, &str)], want: &str) {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture(BRANCH_REPO, "main");
    let out = branch_only(&f, &repo, extra);
    let text = out_text(&out);
    assert!(!out.status.success() && text.contains(want), "{want}: {text}");
    assert!(!text.contains("integration branch:"), "a refusal reads as success: {text}");
    assert_eq!(origin_spec_head(&f), "");
    assert_started_nothing(&f, &repo);
}

#[test]
fn branch_only_creates_the_integration_branch_at_origin_defaults_head_2363() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture(BRANCH_REPO, "main");
    let out = branch_only(&f, &repo, &[]);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(origin_spec_head(&f), git_out(&origin_of(&f, BRANCH_REPO), &["rev-parse", "refs/heads/main"]));
    assert_eq!(support::stdout(&out).trim(), "integration branch: spec-395 (created)");
    assert_started_nothing(&f, &repo);
}

#[test]
fn branch_only_reuses_a_branch_ahead_of_the_default_without_moving_it_2363() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture(BRANCH_REPO, "main");
    let landed = push_integration_branch(&repo, "spec-395");
    // A run already claimed the spec: the step still answers.
    let out = branch_only(&f, &repo, &[("GH_LABELS", "spec,in-progress")]);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(origin_spec_head(&f), landed, "the integration branch moved");
    assert_eq!(support::stdout(&out).trim(), "integration branch: spec-395 (reused)");
    assert_started_nothing(&f, &repo);
}

#[test]
fn branch_only_on_a_one_slice_spec_creates_no_integration_branch_2363() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture(BRANCH_REPO, "main");
    let out = branch_only(&f, &repo, &[("GH_SUBISSUES_395", "1")]);
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(origin_spec_head(&f), "");
    assert_eq!(support::stdout(&out).trim(), "integration branch: none (1 slice)");
}

#[test]
fn branch_only_refuses_a_closed_issue_2363() {
    branch_only_refuses(&[("GH_STATE", "CLOSED")], "#395 is not an open issue");
}

#[test]
fn branch_only_refuses_an_issue_without_the_spec_label_2363() {
    branch_only_refuses(&[("GH_LABELS", "ready-for-agent")], "#395 is not labelled spec");
}

#[test]
fn branch_only_refuses_a_spec_with_no_slices_2363() {
    branch_only_refuses(&[("GH_SUBISSUES_395", "0")], "#395 has no sub-issues");
}

#[test]
fn branch_only_exits_non_zero_on_a_failed_push_2363() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture(BRANCH_REPO, "main");
    let hook = origin_of(&f, BRANCH_REPO).join("hooks/pre-receive");
    std::fs::write(&hook, "#!/bin/sh\necho the origin says no >&2\nexit 1\n").unwrap();
    std::fs::set_permissions(&hook, std::os::unix::fs::PermissionsExt::from_mode(0o755)).unwrap();
    let out = branch_only(&f, &repo, &[]);
    let text = out_text(&out);
    assert!(!out.status.success(), "{text}");
    assert!(text.contains("pushing the integration branch failed") && text.contains("the origin says no"), "{text}");
    assert!(!text.contains("(created)"), "{text}");
    assert_eq!(origin_spec_head(&f), "");
}

#[test]
fn branch_only_takes_only_a_spec_and_a_repo_2363() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture(BRANCH_REPO, "main");
    let r = repo.to_str().unwrap();
    for args in [
        vec!["--repo", r, "--branch-only", "395"],
        vec!["--repo", r, "--spec", "395", "--branch-only", "--slots", "3"],
        vec!["--repo", r, "--spec", "395", "--branch-only", "--resume"],
        vec!["--repo", r, "--spec", "395", "--branch-only", "--model", "opus"],
        vec!["--repo", r, "--spec", "395", "--branch-only", "--await-slot"],
        vec!["--repo", r, "--spec", "395", "--branch-only", "--controller", "c"],
        vec!["--repo", r, "--spec", "395", "--branch-only", "--run", "r1"],
        vec!["--repo", r, "--spec", "395", "--branch-only", "--clump"],
        vec!["--repo", r, "--spec", "395", "--branch-only", "--subagent"],
        vec!["--repo", r, "--spec", "39x", "--branch-only"],
        vec!["--repo", r, "--spec", "", "--branch-only"],
    ] {
        let out = f.dispatch(&args, &default_scenario());
        assert!(!out.status.success() && out_text(&out).contains("--branch-only takes only"), "{args:?}: {}", out_text(&out));
    }
}

#[test]
fn help_names_the_branch_only_step_2363() {
    let f = Fixture::new();
    let out = f.dispatch(&["--help"], &default_scenario());
    assert!(out_text(&out).contains("--spec <n> --branch-only"), "{}", out_text(&out));
}
