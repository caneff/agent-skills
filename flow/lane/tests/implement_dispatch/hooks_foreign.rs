//! A foreign hook already in a slot.

use super::*;

/// A foreign hook that neither names the guard nor calls it: a text-match
/// ownership check would have refused dispatch entirely over this one.
/// Taking ownership means dispatch proceeds and the guard runs anyway.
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

/// A hook that echoes the guard's name on a non-comment line without ever
/// invoking it — exactly what a text-match check would accept as proof the
/// guard ran.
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

/// A hook that does call the guard, then swallows its exit code with `||
/// true` — a text match sees the call and never notices the suppression.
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

/// A foreign hook with no executable bit — git would never have run it at
/// all, and a text-match acceptance path would never check for this either.
/// Taking ownership forces it, and the final `pre-commit`, executable.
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

/// Ownership is taken once: the foreign hook is moved aside under a stable
/// name on the first dispatch, and a second dispatch — the wrapper already
/// in place — leaves both files alone.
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

/// A stale version of the lane's own wrapper — the same comment a real
/// wrapper carries, but not byte-identical to the wrapper text this build
/// installs, exactly as a wrapper written by an earlier build of the lane
/// would read. Ownership is byte-identity only, so this is foreign like any
/// other hook: displaced to `pre-commit.foreign` and run by the fresh
/// wrapper before the guard — harmless, since its own body is the older
/// two-line form (`exec .../commit-identity-guard`), not self-referential.
/// The guard still runs and still refuses a foreign-email commit.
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

/// A foreign hook that carries the exact comment phrase a real lane wrapper
/// uses — "lane commit-identity guard wrapper" — without being byte-identical
/// to the current wrapper, and without actually invoking the guard: the
/// spoof a marker-based (or any other source-text) ownership check would
/// fall for, skipping the takeover entirely and leaving the guard never
/// installed. Byte-identity means this is foreign like any other hook.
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

/// The same spoof, but with no executable bit — the exec-bit path
/// intersecting the marker spoof. Must still end up guarded.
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

/// `pre-commit.foreign` already holds a hook from an earlier takeover; a
/// second, different hook has since been installed as `pre-commit` (husky, a
/// setup script, a hand edit). Overwriting the slot would destroy the first
/// preserved hook with no record — refuse instead.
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

/// A displaced shell hook past the kernel's one-argument limit (128 KiB) still
/// runs, and the guard after it: the wrapper sources the hook, never passes
/// its text on a command line (#2499).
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
