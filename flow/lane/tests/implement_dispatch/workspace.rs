//! The workspace, its exclude line, trust key and the herdr calls.

use super::*;

#[test]
fn creates_the_workspace_and_branch_off_origin_default_with_no_origin_head() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let head_ref = std::process::Command::new("git")
        .args(["-C", repo.to_str().unwrap(), "symbolic-ref", "-q", "refs/remotes/origin/HEAD"])
        .output()
        .unwrap();
    assert!(!head_ref.status.success(), "fixture unexpectedly has origin/HEAD");

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch failed: {}", out_text(&out));

    let wt = repo.join(".claude/worktrees/implement-395");
    let branch = String::from_utf8(
        std::process::Command::new("git").args(["-C", wt.to_str().unwrap(), "branch", "--show-current"]).output().unwrap().stdout,
    )
    .unwrap();
    assert_eq!(branch.trim(), "implement-395");
    let wt_head =
        String::from_utf8(std::process::Command::new("git").args(["-C", wt.to_str().unwrap(), "rev-parse", "HEAD"]).output().unwrap().stdout).unwrap();
    let origin_main = String::from_utf8(
        std::process::Command::new("git").args(["-C", repo.to_str().unwrap(), "rev-parse", "origin/main"]).output().unwrap().stdout,
    )
    .unwrap();
    assert_eq!(wt_head, origin_main);
}

#[test]
fn dispatch_keeps_its_worktree_out_of_git_status_1630() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    assert_eq!(git_out(&repo, &["status", "--porcelain"]), "", "fixture is not clean");
    std::fs::create_dir_all(repo.join(".claude/worktrees/probe")).unwrap();
    std::fs::write(repo.join(".claude/worktrees/probe/f"), "x").unwrap();
    assert!(git_out(&repo, &["status", "--porcelain"]).contains(".claude"), "fixture already ignores the path");
    std::fs::remove_dir_all(repo.join(".claude")).unwrap();

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch failed: {}", out_text(&out));

    assert_eq!(git_out(&repo, &["status", "--porcelain"]), "", "the workspace shows in git status");
    let exclude = std::fs::read_to_string(repo.join(".git/info/exclude")).unwrap();
    assert_eq!(exclude.lines().filter(|l| *l == "/.claude/worktrees/").count(), 1, "exclude: {exclude}");
}

#[test]
fn dispatch_leaves_the_exclude_alone_when_the_path_is_already_ignored_1630() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let git = |a: &[&str]| {
        assert!(std::process::Command::new("git").arg("-C").arg(&repo).args(a).status().unwrap().success());
    };
    std::fs::write(repo.join(".gitignore"), ".claude/\n").unwrap();
    git(&["add", ".gitignore"]);
    git(&["commit", "-qm", "ignore"]);
    let before = std::fs::read_to_string(repo.join(".git/info/exclude")).unwrap_or_default();

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch failed: {}", out_text(&out));

    let after = std::fs::read_to_string(repo.join(".git/info/exclude")).unwrap_or_default();
    assert_eq!(before, after);
}

#[test]
fn dispatch_refuses_twice_when_a_gitignore_negation_defeats_the_exclude_1630() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    std::fs::write(repo.join(".gitignore"), "!/.claude/worktrees/\n").unwrap();
    let r = repo.to_str().unwrap();
    for n in ["395", "396"] {
        let out = f.dispatch(&["--repo", r, n], &default_scenario());
        assert!(!out.status.success(), "dispatch #{n} went ahead: {}", out_text(&out));
        assert!(out_text(&out).contains("still does not ignore"), "{}", out_text(&out));
        assert!(!repo.join(format!(".claude/worktrees/implement-{n}")).exists());
    }
    let exclude = std::fs::read_to_string(repo.join(".git/info/exclude")).unwrap();
    assert_eq!(exclude.lines().filter(|l| *l == "/.claude/worktrees/").count(), 1, "exclude: {exclude}");
}

#[test]
fn dispatch_excludes_a_symlinked_claude_dir_from_git_status_1630() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let real_claude = repo.parent().unwrap().join("real-claude");
    std::fs::create_dir_all(real_claude.join("worktrees")).unwrap();
    std::os::unix::fs::symlink(&real_claude, repo.join(".claude")).unwrap();
    assert!(git_out(&repo, &["status", "--porcelain"]).contains(".claude"), "precondition: the symlink shows");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "415"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert_eq!(git_out(&repo, &["status", "--porcelain"]), "");
}

#[test]
fn writes_the_trust_key_for_exactly_the_new_path() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = repo.join(".claude/worktrees/implement-395");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    let raw = std::fs::read_to_string(f.home().join(".claude.json")).unwrap();
    let v: serde_json::Value = serde_json::from_str(&raw).unwrap();
    let projects = v.get("projects").unwrap().as_object().unwrap();
    let mut keys: Vec<&str> = projects.keys().map(String::as_str).collect();
    keys.sort();
    let mut expected = vec!["/elsewhere", wt.to_str().unwrap()];
    expected.sort();
    assert_eq!(keys, expected);
    assert_eq!(projects[wt.to_str().unwrap()]["hasTrustDialogAccepted"], true);
    assert_eq!(projects["/elsewhere"]["hasTrustDialogAccepted"], false);
    assert_eq!(v["hasCompletedOnboarding"], true);
}

#[test]
fn calls_open_start_prompt_in_order_with_the_truncated_agent_name() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = repo.join(".claude/worktrees/implement-395");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    let calls = f.calls();
    let herdr_calls: Vec<&str> = calls
        .lines()
        .filter(|l| l.starts_with("herdr worktree open") || l.starts_with("herdr agent start") || l.starts_with("herdr agent prompt") || l.starts_with("herdr agent read"))
        .collect();
    let name = "sudokumaker-custom-constrain-395";
    let expected = vec![
        format!(
            "herdr worktree open --cwd {} --path {} --label implement-395 --no-focus --trust-repository",
            repo.display(),
            wt.display()
        ),
        format!("herdr agent start {name} --kind claude --pane w7:p1 -- --model sonnet --plugin-dir {}", mods(&f)),
        format!("herdr agent prompt {name} /implement 395 --tier heavy --controller \"skills-ctl\" --wait --until working --timeout 120000"),
        format!("herdr agent read {name} --source visible --lines 200"),
    ];
    assert_eq!(herdr_calls, expected, "herdr calls wrong:\n{herdr_calls:?}");
}

#[test]
fn every_gh_call_names_the_repo_from_origin_and_claims_the_ticket() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let calls = f.calls();
    for line in calls.lines().filter(|l| l.starts_with("gh ")) {
        // `gh api` names the repo in its path, not a `--repo` flag.
        assert!(
            line.contains("--repo caneff/sudokumaker-custom-constraints") || line.starts_with("gh api --paginate repos/caneff/sudokumaker-custom-constraints/"),
            "a gh call relied on the cwd: {line}"
        );
    }
    assert!(
        calls.contains("gh issue edit 395 --repo caneff/sudokumaker-custom-constraints --remove-label ready-for-agent --add-label in-progress --add-assignee @me"),
        "ticket not claimed: {calls}"
    );
}

#[test]
fn the_report_names_path_branch_agent_and_the_cleanup_line() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let wt = repo.join(".claude/worktrees/implement-395");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let text = out_text(&out);
    assert!(text.contains(&format!("worktree: {}", wt.display())), "{text}");
    assert!(text.contains("branch:   implement-395"), "{text}");
    assert!(text.contains("agent:    sudokumaker-custom-constrain-395"), "{text}");
    assert!(text.contains(&format!("cd {} && merge-cleanup implement-395 --repo {}", repo.display(), repo.display())), "{text}");
}
