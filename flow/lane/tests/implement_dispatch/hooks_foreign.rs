
use super::*;

#[test]
fn a_foreign_hook_with_no_guard_reference_is_taken_over_and_still_refuses_a_foreign_email_commit() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    std::fs::write(&hook, "#!/bin/sh\nexit 0\n").unwrap();
    let out = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch refused over a foreign hook: {}", out_text(&out));
    refuses_a_foreign_email_commit(&repo, "395");
}

#[test]
fn a_spoofed_hook_that_only_echoes_the_guards_name_still_refuses_a_foreign_email_commit() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    std::fs::write(&hook, "#!/bin/sh\necho commit-identity-guard\nexit 0\n").unwrap();
    let out = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    refuses_a_foreign_email_commit(&repo, "395");
}

#[test]
fn a_hook_that_calls_the_guard_then_swallows_its_failure_still_refuses() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    std::fs::write(&hook, "#!/bin/sh\n\"$(dirname \"$0\")/commit-identity-guard\" || true\n").unwrap();
    let out = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    refuses_a_foreign_email_commit(&repo, "395");
}

#[test]
fn a_non_executable_foreign_hook_is_taken_over_and_still_refuses_a_foreign_email_commit() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    std::fs::write(&hook, "#!/bin/sh\nexit 0\n").unwrap();
    let mut perms = std::fs::metadata(&hook).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o644);
    std::fs::set_permissions(&hook, perms).unwrap();
    let out = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let installed = std::fs::metadata(&hook).unwrap().permissions();
    assert!(std::os::unix::fs::PermissionsExt::mode(&installed) & 0o111 != 0, "installed pre-commit is not executable");
    refuses_a_foreign_email_commit(&repo, "395");
}

#[test]
fn a_foreign_hook_is_moved_aside_once_then_left_alone_on_a_second_dispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    let foreign_text = "#!/bin/sh\necho foreign-check\n\"$(dirname \"$0\")/commit-identity-guard\" || exit 1\n";
    std::fs::write(&hook, foreign_text).unwrap();
    let out1 = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out1.status.success(), "{}", out_text(&out1));
    let moved_aside = hooks_dir(&repo).join("pre-commit.foreign");
    assert_eq!(std::fs::read_to_string(&moved_aside).unwrap(), foreign_text);
    let wrapper_after_first = std::fs::read_to_string(&hook).unwrap();
    assert_ne!(wrapper_after_first, foreign_text, "the foreign hook was left in place as pre-commit instead of moved aside");

    let out2 = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "396"], &default_scenario());
    assert!(out2.status.success(), "{}", out_text(&out2));
    assert_eq!(std::fs::read_to_string(&hook).unwrap(), wrapper_after_first, "wrapper rewritten on a second dispatch");
    assert_eq!(std::fs::read_to_string(&moved_aside).unwrap(), foreign_text, "moved-aside hook touched on a second dispatch");
}

/// This two-line wrapper is neither the current build's nor the last one's, so
/// it is displaced like any foreign hook. That is safe: its body never runs
/// `pre-commit.foreign`, so it cannot call itself.
#[test]
fn a_stale_lane_wrapper_with_different_bytes_is_displaced_like_any_foreign_hook_and_the_guard_still_runs() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    let stale = "#!/bin/sh\n# lane commit-identity guard wrapper (#934)\nexec \"$(dirname \"$0\")/commit-identity-guard\"\n";
    std::fs::write(&hook, stale).unwrap();
    let mut perms = std::fs::metadata(&hook).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o755);
    std::fs::set_permissions(&hook, perms).unwrap();

    let out = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    let moved_aside = hooks_dir(&repo).join("pre-commit.foreign");
    assert_eq!(std::fs::read_to_string(&moved_aside).unwrap(), stale, "a stale lane wrapper was not displaced");
    assert_ne!(std::fs::read_to_string(&hook).unwrap(), stale, "the stale wrapper was left in place instead of replaced");
    refuses_a_foreign_email_commit(&repo, "395");
}

/// The phrase a real wrapper carries, with no call to the guard: an ownership
/// check that matched the phrase would leave the guard uninstalled.
#[test]
fn a_hook_that_spoofs_the_wrapper_comment_is_still_taken_over_and_the_guard_still_runs() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    let spoofed = "#!/bin/sh\n# lane commit-identity guard wrapper — nothing else here\nexit 0\n";
    std::fs::write(&hook, spoofed).unwrap();
    let mut perms = std::fs::metadata(&hook).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o755);
    std::fs::set_permissions(&hook, perms).unwrap();

    let out = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    let moved_aside = hooks_dir(&repo).join("pre-commit.foreign");
    assert_eq!(std::fs::read_to_string(&moved_aside).unwrap(), spoofed, "a marker-spoofing hook was not taken over");
    refuses_a_foreign_email_commit(&repo, "395");
}

#[test]
fn a_non_executable_hook_that_spoofs_the_wrapper_comment_is_still_taken_over_and_the_guard_still_runs() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    let spoofed = "#!/bin/sh\n# lane commit-identity guard wrapper — nothing else here\nexit 0\n";
    std::fs::write(&hook, spoofed).unwrap();
    let mut perms = std::fs::metadata(&hook).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o644);
    std::fs::set_permissions(&hook, perms).unwrap();

    let out = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    let moved_aside = hooks_dir(&repo).join("pre-commit.foreign");
    assert_eq!(std::fs::read_to_string(&moved_aside).unwrap(), spoofed, "a non-executable marker-spoofing hook was not taken over");
    let installed = std::fs::metadata(&hook).unwrap().permissions();
    assert!(std::os::unix::fs::PermissionsExt::mode(&installed) & 0o111 != 0, "installed pre-commit is not executable");
    refuses_a_foreign_email_commit(&repo, "395");
}

#[test]
fn a_pre_commit_foreign_already_holding_a_different_hook_refuses_dispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    let foreign_slot = hooks_dir(&repo).join("pre-commit.foreign");
    std::fs::write(&foreign_slot, "#!/bin/sh\necho old-foreign\nexit 0\n").unwrap();
    std::fs::write(&hook, "#!/bin/sh\necho new-foreign\nexit 0\n").unwrap();
    let out = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(!out.status.success(), "dispatch went ahead over a foreign-slot collision");
    assert!(out_text(&out).contains("pre-commit.foreign"), "{}", out_text(&out));
    assert_eq!(std::fs::read_to_string(&foreign_slot).unwrap(), "#!/bin/sh\necho old-foreign\nexit 0\n", "existing foreign hook clobbered");
    assert!(!repo.join(".claude/worktrees/implement-395").exists());
}

/// 200,000 bytes is past the kernel's 128 KiB limit for one argument: the
/// wrapper must source the hook, never pass its text on a command line.
#[test]
fn a_displaced_shell_hook_over_the_argument_limit_still_runs_and_the_guard_still_refuses() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    std::fs::write(&hook, format!("#!/bin/sh\n# {}\nexit 0\n", "x".repeat(200_000))).unwrap();
    std::fs::set_permissions(&hook, std::os::unix::fs::PermissionsExt::from_mode(0o755)).unwrap();
    let out = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    refuses_a_foreign_email_commit(&repo, "395");
}
