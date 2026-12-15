//! The identity guard: install, hooks path and redispatch.

use super::*;

/// A `core.hooksPath` that cannot be used is reported with its value, its
/// scope and the command that unsets it, not as a bare permission error.
/// Returns the refusal text; `set` installs the bad value and returns its path.
fn dispatch_on_a_bad_hooks_path(set: impl Fn(&Fixture, &std::path::Path) -> std::path::PathBuf) -> (std::path::PathBuf, std::path::PathBuf, String) {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let bad_path = set(&f, &repo);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(!out.status.success(), "dispatch went ahead on an unusable hooksPath: {}", out_text(&out));
    (repo, bad_path, out_text(&out))
}

fn assert_names_the_hooks_path(bad_path: &std::path::Path, scope: &str, unset: &str, text: &str) {
    assert!(text.contains(&format!("core.hooksPath is set to {}", bad_path.display())), "{text}");
    assert!(text.contains(&format!("({scope}, ")), "{text}");
    assert!(text.contains(&format!("unset it: {unset}")), "{text}");
}

#[test]
fn dispatch_installs_the_identity_guard_and_a_worktree_commit_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch failed: {}", out_text(&out));

    let wt = repo.join(".claude/worktrees/implement-395");
    std::fs::write(wt.join("g"), "x\n").unwrap();
    let git = |args: &[&str]| std::process::Command::new("git").arg("-C").arg(&wt).args(args).output().unwrap();
    git(&["add", "g"]);
    let bad = git(&["-c", "user.email=real@gmail.com", "commit", "-qm", "x"]);
    assert!(!bad.status.success(), "a foreign email committed: {}", out_text(&bad));
    assert!(String::from_utf8_lossy(&bad.stderr).contains("commit-identity guard"), "refusal did not name itself: {}", out_text(&bad));
    let good = git(&["commit", "-qm", "x"]);
    assert!(good.status.success(), "configured identity refused: {}", out_text(&good));
}

/// A relative `core.hooksPath` resolves per worktree; when the worktree
/// cannot be pointed at the guarded dir, no worker starts (#2421, #2499).
#[test]
fn a_worktree_that_cannot_be_pointed_at_the_guarded_hooks_gets_no_worker() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    set_local_hooks_path(std::path::Path::new(".githooks"), &repo);
    // A held lock on the repo's config makes the `extensions.worktreeConfig` write fail.
    std::fs::write(repo.join(".git/config.lock"), "").unwrap();

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());

    let text = out_text(&out);
    assert!(!out.status.success(), "a worker started without the guard: {text}");
    assert!(text.contains("pointing the workspace at the guarded hooks dir"), "{text}");
    assert!(text.contains("could not lock config file"), "{text}");
    assert!(!f.calls().contains("agent start"), "{}", f.calls());
}

/// A relative `core.hooksPath` that is not husky's: the worktree still runs
/// the guard the dispatch installed under the primary's copy of that dir.
#[test]
fn a_relative_hooks_path_worktree_runs_the_guard_in_the_primary() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    set_local_hooks_path(std::path::Path::new(".githooks"), &repo);

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    refuses_a_foreign_email_commit(&repo, "395");
}

#[test]
fn a_hooks_path_that_cannot_be_created_is_reported_with_the_unset_command() {
    // /proc takes no new directories, the way /home/agent/... failed on this box.
    let (repo, bad, text) = dispatch_on_a_bad_hooks_path(|_, repo| {
        let p = std::path::PathBuf::from("/proc/lane-1327-no-hooks");
        set_local_hooks_path(&p, repo);
        p
    });
    assert!(text.contains("cannot use /proc/lane-1327-no-hooks as the hooks dir"), "{text}");
    assert_names_the_hooks_path(&bad, "local", &format!("git -C '{}' config --unset core.hooksPath", repo.display()), &text);
}

#[test]
fn a_hooks_path_git_cannot_resolve_is_reported_with_the_unset_command() {
    let (repo, bad, text) = dispatch_on_a_bad_hooks_path(|_, repo| {
        let blocker = repo.join("not-a-dir");
        std::fs::write(&blocker, "x").unwrap();
        let p = blocker.join("hooks");
        set_local_hooks_path(&p, repo);
        p
    });
    assert!(text.contains("cannot resolve the hooks dir"), "{text}");
    assert_names_the_hooks_path(&bad, "local", &format!("git -C '{}' config --unset core.hooksPath", repo.display()), &text);
}

/// The ticket's own failure: the dir exists and this user cannot write it.
/// `/proc/sys` takes no new files, so `create_dir_all` succeeds and only the
/// write probe refuses.
#[test]
fn an_existing_unwritable_hooks_path_is_reported_with_the_unset_command() {
    let (repo, bad, text) = dispatch_on_a_bad_hooks_path(|_, repo| {
        let p = std::path::PathBuf::from("/proc/sys");
        set_local_hooks_path(&p, repo);
        p
    });
    assert!(text.contains("cannot use /proc/sys as the hooks dir"), "{text}");
    assert!(!text.contains("cannot install"), "{text}");
    assert_names_the_hooks_path(&bad, "local", &format!("git -C '{}' config --unset core.hooksPath", repo.display()), &text);
}

/// The ticket never found where the bad value came from; a global one is as
/// likely as a local one, and its unset command is a different line.
#[test]
fn a_global_hooks_path_is_reported_with_the_global_unset_command() {
    let (_, bad, text) = dispatch_on_a_bad_hooks_path(|f, _| {
        let p = std::path::PathBuf::from("/proc/lane-1327-no-hooks");
        git_config(&["--file".as_ref(), f.home().join(".gitconfig").as_os_str(), "core.hooksPath".as_ref(), p.as_os_str()]);
        p
    });
    assert_names_the_hooks_path(&bad, "global", "git config --global --unset core.hooksPath", &text);
}

/// A repo already carrying the previous build's pre-commit wrapper (before
/// #2499) from an earlier dispatch must be recognised as the lane's own and
/// replaced in place, not displaced (it is still rewritten so a lost
/// executable bit is repaired, #1054). The hazard this guards (review
/// finding C2 on #1006's own diff, reproduced as a fork bomb): the pre-commit wrapper's own body
/// hard-codes the name it displaces a foreign hook to (`pre-commit.foreign`)
/// — so if a code change ever alters the wrapper's bytes without changing
/// what it actually needs to (here: an earlier draft added `"$@"` to the
/// guard's `exec` line, which pre-commit never uses), every already-
/// dispatched repo's own wrapper reads as "foreign" on the next dispatch,
/// gets displaced to `pre-commit.foreign`, and that displaced copy's body —
/// unaware it is not `pre-commit` any more — still checks for and calls
/// `pre-commit.foreign`, i.e. itself: self-reference, then recursion, then a
/// forked process for every commit.
#[test]
fn a_repo_carrying_the_previous_builds_pre_commit_wrapper_has_it_replaced_not_displaced_on_redispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-commit");
    let previous_wrapper = "#!/bin/sh\n# lane commit-identity guard wrapper (#934, hardened against a foreign hook that only appears to call the guard — #1009)\ndir=\"$(dirname \"$0\")\"\nif [ -e \"$dir/pre-commit.foreign\" ]; then\n  \"$dir/pre-commit.foreign\" \"$@\" || exit $?\nfi\nexec \"$dir/commit-identity-guard\"\n";
    std::fs::write(&hook, previous_wrapper).unwrap();
    let mut perms = std::fs::metadata(&hook).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o755);
    std::fs::set_permissions(&hook, perms).unwrap();

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    assert_ne!(
        std::fs::read_to_string(&hook).unwrap(),
        previous_wrapper,
        "the previous build's wrapper was left in place instead of replaced with this build's"
    );
    let foreign_slot = hooks_dir(&repo).join("pre-commit.foreign");
    assert!(
        !foreign_slot.exists(),
        "a wrapper this build itself installs was displaced to pre-commit.foreign — the self-recursion hazard (#1006 C2)"
    );
    refuses_a_foreign_email_commit(&repo, "395");
}

/// A wrapper whose bytes still match but whose executable bit was cleared
/// after install: git silently ignores a non-executable hook, so a
/// byte-identical wrapper must still be repaired on the next dispatch, not
/// taken as "already ours" and left inert.
#[test]
fn a_byte_identical_wrapper_that_lost_its_executable_bit_is_repaired_on_redispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    for slot in ["pre-commit", "pre-push"] {
        let hook = hooks_dir(&repo).join(slot);
        std::fs::set_permissions(&hook, std::os::unix::fs::PermissionsExt::from_mode(0o644)).unwrap();
    }

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    for slot in ["pre-commit", "pre-push"] {
        let mode = std::os::unix::fs::PermissionsExt::mode(&std::fs::metadata(hooks_dir(&repo).join(slot)).unwrap().permissions());
        assert!(mode & 0o111 != 0, "{slot} left non-executable (mode {mode:o}) by a redispatch");
    }
    assert!(!hooks_dir(&repo).join("pre-commit.foreign").exists(), "a redispatch displaced this build's own wrapper");
    refuses_a_foreign_email_commit(&repo, "396");
}

/// The pre-push wrapper of the build before #2499, in a repo already
/// dispatched, is replaced in place; displaced it would call itself on every
/// push (#1006 C2).
#[test]
fn a_repo_carrying_the_previous_builds_pre_push_wrapper_has_it_replaced_not_displaced_on_redispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let hook = hooks_dir(&repo).join("pre-push");
    let current = std::fs::read_to_string(&hook).unwrap();
    let previous = "#!/bin/sh\n# lane commit-identity guard wrapper (before #2499)\ndir=\"$(dirname \"$0\")\"\nstdin_buf=\"$(mktemp)\" || exit 1\ntrap 'rm -f \"$stdin_buf\"' EXIT\ncat >\"$stdin_buf\" || { echo \"commit-identity-guard: could not buffer the pre-push ref list; refusing the push\" >&2; exit 1; }\nif [ -e \"$dir/pre-push.foreign\" ]; then\n  \"$dir/pre-push.foreign\" \"$@\" <\"$stdin_buf\" || exit $?\nfi\n\"$dir/commit-identity-guard-pre-push\" \"$@\" <\"$stdin_buf\"\n";
    std::fs::write(&hook, previous).unwrap();

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(!hooks_dir(&repo).join("pre-push.foreign").exists(), "the previous build's wrapper was displaced onto itself");
    assert_eq!(std::fs::read_to_string(&hook).unwrap(), current, "the previous build's wrapper was not replaced");
}

/// A reworded comment changes the pre-push wrapper's bytes in every repo
/// already dispatched. Displacing that old copy to `pre-push.foreign` would
/// make it run `pre-push.foreign`, itself, on every push; the code is the
/// lane's own, so the install replaces it in place.
#[test]
fn a_pre_push_wrapper_differing_only_in_its_comment_is_replaced_not_displaced() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));

    let hook = hooks_dir(&repo).join("pre-push");
    let current = std::fs::read_to_string(&hook).unwrap();
    let mut lines: Vec<&str> = current.split('\n').collect();
    lines[1] = "# lane commit-identity guard wrapper (#934, worded as an earlier build had it)";
    std::fs::write(&hook, lines.join("\n")).unwrap();

    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(!hooks_dir(&repo).join("pre-push.foreign").exists(), "the lane's own earlier wrapper was displaced onto itself");
    assert_eq!(std::fs::read_to_string(&hook).unwrap(), current, "the earlier wrapper was not replaced with this build's");
}
