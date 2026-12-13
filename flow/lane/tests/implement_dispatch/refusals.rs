//! Refusals that leave nothing claimed or created.

use super::*;

#[test]
fn refuses_when_no_herdr_server_is_running() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("HERDR_RUNNING", "false")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "herdr server"), "{}", out_text(&out));
}

#[test]
fn refuses_when_claude_onboarding_is_not_complete() {
    let f = Fixture::new();
    f.reset_home(false);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "onboarding"), "{}", out_text(&out));
}

#[test]
fn refuses_a_closed_issue() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_STATE", "CLOSED")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "not an open issue"), "{}", out_text(&out));
}

#[test]
fn refuses_a_missing_issue() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_STATE", "")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "not an open issue"), "{}", out_text(&out));
}

#[test]
fn refuses_an_origin_that_names_no_github_owner_name() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("notgithub", "main");
    std::process::Command::new("git")
        .args(["-C", repo.to_str().unwrap(), "remote", "set-url", "origin", "/elsewhere/notgithub.git"])
        .status()
        .unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "owner/name"), "{}", out_text(&out));
    assert!(!f.calls().lines().any(|l| l.starts_with("gh ")), "gh was called without an owner/name: {}", f.calls());
}

#[test]
fn a_git_failure_on_the_repo_is_reported_with_gits_own_words_1254() {
    // Any non-zero `git worktree list` must not print "not a git repo": that
    // would hide a dubious-ownership or corrupt-repo failure behind it.
    let f = Fixture::new();
    f.reset_home(true);
    let not_repo = f.mkfixture("plain", "main").parent().unwrap().join("outside-any-repo");
    std::fs::create_dir_all(&not_repo).unwrap();
    let out = f.dispatch(&["--repo", not_repo.to_str().unwrap(), "395"], &default_scenario());
    let text = out_text(&out);
    assert!(!out.status.success(), "{text}");
    assert!(text.contains("worktree list --porcelain failed"), "{text}");
    assert!(text.to_lowercase().contains("not a git repository"), "git's own words are missing: {text}");
}

#[test]
fn refuses_when_flock_is_not_on_path() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    // A PATH with the fake dir and every real tool except flock.
    let noflock = f.tmp.path().join("noflock");
    std::fs::create_dir_all(&noflock).unwrap();
    for t in ["git"] {
        let p = which(t);
        std::os::unix::fs::symlink(p, noflock.join(t)).unwrap();
    }
    std::os::unix::fs::symlink(support::bin_path(), f.tmp.path().join("bin/implement-dispatch-noop")).ok();
    let out = std::process::Command::new(support::bin_path())
        .args(["--repo", repo.to_str().unwrap(), "395"])
        .env_clear()
        .env("PATH", format!("{}:{}", noflock.display(), f.tmp.path().join("bin").display()))
        .env("HOME", f.home())
        .env("CALL_LOG", f.call_log())
        .envs(default_scenario())
        .output()
        .unwrap();
    assert!(refused(&out, &f.calls(), &repo, "395", "flock is not on path"), "{}", out_text(&out));
}

#[test]
fn refuses_an_issue_not_labelled_ready_for_agent() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "bug")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "ready-for-agent"), "{}", out_text(&out));
}

#[test]
fn refuses_a_ready_for_agent_issue_that_is_also_held() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("GH_LABELS", "ready-for-agent,in-progress")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(refused(&out, &f.calls(), &repo, "395", "in-progress"), "{}", out_text(&out));
}

#[test]
fn refuses_when_herdr_agent_name_is_already_taken() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let scenario = with(&default_scenario(), &[("HERDR_AGENT_TAKEN", "1")]);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &scenario);
    assert!(
        refused(&out, &f.calls(), &repo, "395", "sudokumaker-custom-constrain-395"),
        "{}",
        out_text(&out)
    );
}

#[test]
fn refuses_when_the_workspace_path_exists() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    std::fs::create_dir_all(repo.join(".claude/worktrees/implement-395")).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "already exists"), "{}", out_text(&out));
}

#[test]
fn refuses_when_git_still_registers_a_worktree_at_the_path() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    std::process::Command::new("git")
        .args(["-C", repo.to_str().unwrap(), "worktree", "add", "-q", "--detach", ".claude/worktrees/implement-394", "main"])
        .status()
        .unwrap();
    std::fs::remove_dir_all(repo.join(".claude/worktrees/implement-394")).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "394"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "394", "already exists"), "{}", out_text(&out));
}

#[test]
fn refuses_when_the_branch_exists() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    std::process::Command::new("git").args(["-C", repo.to_str().unwrap(), "branch", "implement-396", "main"]).status().unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &default_scenario());
    assert!(!out.status.success());
    assert!(out_text(&out).contains("already exists"), "{}", out_text(&out));
    assert!(!repo.join(".claude/worktrees/implement-396").exists());
    assert!(!f.calls().contains("worktree open") && !f.calls().contains("issue edit"));
}
