//! The pre-push guard.

use super::*;

/// The pre-commit guard never fires on a replayed commit: a cherry-pick or
/// rebase can rewrite a commit's email with exit 0. This is the end-to-end
/// proof that the pre-push half installed alongside it catches what
/// pre-commit cannot: cherry-pick a commit under a foreign committer email
/// (never touching `git commit` at all), then push it.
#[test]
fn dispatch_installs_the_pre_push_guard_and_a_replayed_foreign_email_commit_is_refused_at_push() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch failed: {}", out_text(&out));

    let wt = repo.join(".claude/worktrees/implement-395");
    let git = |args: &[&str]| std::process::Command::new("git").arg("-C").arg(&wt).args(args).output().unwrap();

    std::fs::write(wt.join("g"), "x\n").unwrap();
    git(&["add", "g"]);
    assert!(git(&["commit", "-qm", "x"]).status.success());
    let sha = String::from_utf8(git(&["rev-parse", "HEAD"]).stdout).unwrap().trim().to_string();

    git(&["checkout", "-qb", "replay", "HEAD~1"]);
    let cp = git(&["-c", "user.email=real@gmail.com", "cherry-pick", &sha]);
    assert!(cp.status.success(), "cherry-pick itself failed: {}", out_text(&cp));
    assert!(
        !String::from_utf8_lossy(&cp.stderr).contains("commit-identity guard"),
        "pre-commit ran on a cherry-pick, invalidating this test's premise: {}",
        out_text(&cp)
    );

    let bad = git(&["push", "origin", "HEAD:refs/heads/replay"]);
    assert!(!bad.status.success(), "a replayed foreign-email commit was pushed: {}", out_text(&bad));
    assert!(
        String::from_utf8_lossy(&bad.stderr).contains("commit-identity guard (pre-push)"),
        "refusal did not name itself: {}",
        out_text(&bad)
    );

    assert!(git(&["commit", "-q", "--amend", "--reset-author", "--no-edit"]).status.success());
    let good = git(&["push", "origin", "HEAD:refs/heads/replay"]);
    assert!(good.status.success(), "the fixed-up identity was still refused: {}", out_text(&good));
}

/// The buffered wrapper's `mktemp` file must not leak: `exec`ing the guard as
/// the wrapper's last step would replace the shell image and skip the `trap
/// ... EXIT` cleaning the buffer up, so every successful push would leave
/// one file behind in `$TMPDIR`. Runs several pushes through a `$TMPDIR` of
/// its own and asserts it holds no stray files once they're done.
#[test]
fn a_successful_push_leaves_no_stray_stdin_buffer_file_behind() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch failed: {}", out_text(&out));

    let scratch_tmpdir = f.tmp.path().join("push-tmpdir");
    std::fs::create_dir_all(&scratch_tmpdir).unwrap();

    let wt = repo.join(".claude/worktrees/implement-395");
    let git = |args: &[&str]| {
        std::process::Command::new("git").arg("-C").arg(&wt).args(args).env("TMPDIR", &scratch_tmpdir).output().unwrap()
    };
    for i in 0..3 {
        std::fs::write(wt.join(format!("g{i}")), "x\n").unwrap();
        git(&["add", &format!("g{i}")]);
        assert!(git(&["commit", "-qm", &format!("x{i}")]).status.success());
        let push = git(&["push", "origin", &format!("HEAD:refs/heads/push{i}")]);
        assert!(push.status.success(), "push {i} failed: {}", out_text(&push));
    }

    let leftover: Vec<_> = std::fs::read_dir(&scratch_tmpdir).unwrap().filter_map(|e| e.ok()).map(|e| e.file_name()).collect();
    assert!(leftover.is_empty(), "the pre-push wrapper's stdin buffer leaked: {leftover:?}");
}

/// The wrapper's buffering `cat >"$stdin_buf"` must honour its own exit
/// status: a copy that fails partway (disk full, an I/O error) after
/// writing one or more complete ref lines hands both the foreign hook and
/// the guard a truncated-but-nonempty ref list, and the guard passes the
/// cut-off ref unchecked (an empty list is a pass, so the wrapper's refusal
/// is the only net). Simulated here with a stub `cat` ahead on PATH that
/// writes one line then exits 1 — the wrapper must refuse before either the
/// foreign hook or the guard ever runs, which a marker file from each
/// proves.
#[test]
fn a_failed_stdin_buffer_copy_refuses_before_either_hook_runs() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let foreign_ran = f.tmp.path().join("foreign-ran");
    let guard_ran = f.tmp.path().join("guard-ran");
    let hook = hooks_dir(&repo).join("pre-push");
    let foreign = format!("#!/bin/sh\n: >{}\nexit 0\n", foreign_ran.display());
    std::fs::write(&hook, &foreign).unwrap();

    let out = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch failed: {}", out_text(&out));

    // A guard-ran marker is written by wrapping the installed guard binary
    // itself, since the guard script's own content isn't ours to edit for a
    // test — a thin stub ahead on PATH under the guard's own name would not
    // be reached (the wrapper execs it by absolute path). Instead: rename
    // the installed guard aside and put a marker-writing stand-in at its
    // exact path, since that's the one thing the failed copy must never
    // reach regardless of how it's implemented.
    let guard_path = hooks_dir(&repo).join("commit-identity-guard-pre-push");
    std::fs::write(&guard_path, format!("#!/bin/sh\n: >{}\nexit 0\n", guard_ran.display())).unwrap();
    let mut perms = std::fs::metadata(&guard_path).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o755);
    std::fs::set_permissions(&guard_path, perms).unwrap();

    let stub_bin = f.tmp.path().join("stub-bin");
    std::fs::create_dir_all(&stub_bin).unwrap();
    let stub_cat = stub_bin.join("cat");
    std::fs::write(&stub_cat, "#!/bin/sh\necho refs/heads/main\nexit 1\n").unwrap();
    let mut perms = std::fs::metadata(&stub_cat).unwrap().permissions();
    std::os::unix::fs::PermissionsExt::set_mode(&mut perms, 0o755);
    std::fs::set_permissions(&stub_cat, perms).unwrap();
    let real_path = std::env::var("PATH").unwrap_or_default();
    let stubbed_path = format!("{}:{real_path}", stub_bin.display());

    let wt = repo.join(".claude/worktrees/implement-395");
    std::fs::write(wt.join("g"), "x\n").unwrap();
    std::process::Command::new("git").arg("-C").arg(&wt).args(["add", "g"]).output().unwrap();
    assert!(std::process::Command::new("git").arg("-C").arg(&wt).args(["commit", "-qm", "x"]).output().unwrap().status.success());
    let push = std::process::Command::new("git")
        .arg("-C")
        .arg(&wt)
        .args(["push", "origin", "HEAD:refs/heads/stub"])
        .env("PATH", &stubbed_path)
        .output()
        .unwrap();
    assert!(!push.status.success(), "a push whose stdin buffer copy failed was not refused: {}", out_text(&push));
    assert!(
        String::from_utf8_lossy(&push.stderr).contains("could not buffer the pre-push ref list"),
        "refused for a reason other than the failed copy: {}",
        out_text(&push)
    );
    assert!(!foreign_ran.exists(), "the foreign hook ran despite the buffering copy having failed");
    assert!(!guard_ran.exists(), "the guard ran despite the buffering copy having failed");
}

/// `COMMIT_IDENTITY_OVERRIDE` is the one legitimate way past the guard, same
/// escape as the pre-commit half, and it must reach the push side too.
#[test]
fn the_pre_push_guard_override_escape_lets_a_foreign_email_push_through() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch failed: {}", out_text(&out));

    let wt = repo.join(".claude/worktrees/implement-395");
    let git = |args: &[&str]| std::process::Command::new("git").arg("-C").arg(&wt).args(args).output().unwrap();
    std::fs::write(wt.join("g"), "x\n").unwrap();
    git(&["add", "g"]);
    assert!(git(&["commit", "-qm", "x"]).status.success());
    let sha = String::from_utf8(git(&["rev-parse", "HEAD"]).stdout).unwrap().trim().to_string();
    git(&["checkout", "-qb", "replay", "HEAD~1"]);
    assert!(git(&["-c", "user.email=real@gmail.com", "cherry-pick", &sha]).status.success());

    let push = std::process::Command::new("git")
        .arg("-C")
        .arg(&wt)
        .args(["push", "origin", "HEAD:refs/heads/replay"])
        .env("COMMIT_IDENTITY_OVERRIDE", "release bot")
        .output()
        .unwrap();
    assert!(push.status.success(), "override did not let the push through: {}", out_text(&push));
    assert!(String::from_utf8_lossy(&push.stderr).contains("release bot"), "override did not name its reason: {}", out_text(&push));
}

/// Whatever real pre-push hook a repo already had (tests, a size check) is
/// preserved and still runs, same guarantee as for the pre-commit slot —
/// and, unlike a foreign hook that merely `exit 0`s without touching
/// stdin, this one actually reads and discards the ref list the way a real
/// pre-push hook typically does (a `while read` loop over stdin, same shape
/// as `git`'s own `pre-push.sample`). A foreign hook that drains stdin
/// before the guard gets a turn starves the guard's own `while read` and
/// lets it exit 0 having checked nothing — this is the regression test for
/// the stdin-buffering fix that closes that hole, run through a real
/// dispatch-installed wrapper rather than the guard script called directly.
#[test]
fn a_foreign_pre_push_hook_is_preserved_and_the_guard_still_refuses_a_replayed_commit() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let hook = hooks_dir(&repo).join("pre-push");
    let foreign = "#!/bin/sh\nwhile read -r a b c d; do :; done\nexit 0\n";
    std::fs::write(&hook, foreign).unwrap();
    let out = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch refused over a foreign pre-push hook: {}", out_text(&out));

    let moved_aside = hooks_dir(&repo).join("pre-push.foreign");
    assert_eq!(std::fs::read_to_string(&moved_aside).unwrap(), foreign, "the foreign pre-push hook was not preserved");

    let wt = repo.join(".claude/worktrees/implement-395");
    let git = |args: &[&str]| std::process::Command::new("git").arg("-C").arg(&wt).args(args).output().unwrap();
    std::fs::write(wt.join("g"), "x\n").unwrap();
    git(&["add", "g"]);
    assert!(git(&["commit", "-qm", "x"]).status.success());
    let sha = String::from_utf8(git(&["rev-parse", "HEAD"]).stdout).unwrap().trim().to_string();
    git(&["checkout", "-qb", "replay", "HEAD~1"]);
    assert!(git(&["-c", "user.email=real@gmail.com", "cherry-pick", &sha]).status.success());
    let bad = git(&["push", "origin", "HEAD:refs/heads/replay"]);
    assert!(!bad.status.success(), "a replayed foreign-email commit was pushed over a taken-over foreign hook: {}", out_text(&bad));
    let bad_err = String::from_utf8_lossy(&bad.stderr);
    assert!(bad_err.contains("commit-identity guard (pre-push)"), "{bad_err}");
    // Names the actual mismatched email, not just the empty-push note
    // ("no ref updates on stdin") — proves the guard actually enumerated the
    // pushed commit through the stdin-draining foreign hook, rather than
    // merely refusing everything a foreign hook happens to consume stdin
    // from (which would be an availability bug of its own, not a fix).
    assert!(bad_err.contains("real@gmail.com"), "refused for a reason other than the mismatched email: {bad_err}");

    // A correctly-configured push through the same stdin-draining foreign
    // hook must still succeed — the buffering fix, not just a blanket
    // "stdin exhausted, refuse" fallback.
    git(&["checkout", "-q", "implement-395"]);
    git(&["branch", "-qD", "replay"]);
    std::fs::write(wt.join("h"), "y\n").unwrap();
    git(&["add", "h"]);
    assert!(git(&["commit", "-qm", "y"]).status.success());
    let good = git(&["push", "origin", "HEAD:refs/heads/good"]);
    assert!(good.status.success(), "a correctly-configured push was refused through a stdin-draining foreign hook: {}", out_text(&good));
}
