//! A repo whose `core.hooksPath` is husky's relative `.husky/_` (#2499).

use super::*;
use std::path::{Path, PathBuf};

/// husky 9's generated dir: `h` picks the user's script by `basename "$0"`
/// and looks for it one directory up, the stubs source `h`.
fn generate_husky_dir(root: &Path) {
    let dir = root.join(".husky/_");
    std::fs::create_dir_all(&dir).unwrap();
    let h = "#!/usr/bin/env sh\nn=$(basename \"$0\")\ns=$(dirname \"$(dirname \"$0\")\")/$n\n[ ! -f \"$s\" ] && exit 0\nsh -e \"$s\" \"$@\"\nexit $?\n";
    let stub = "#!/usr/bin/env sh\n. \"$(dirname \"$0\")/h\"\n";
    for (name, text) in [("h", h), ("pre-commit", stub), ("pre-push", stub)] {
        let p = dir.join(name);
        std::fs::write(&p, text).unwrap();
        std::fs::set_permissions(&p, std::os::unix::fs::PermissionsExt::from_mode(0o755)).unwrap();
    }
}

/// A fixture repo in husky's layout, its user `.husky/pre-commit` committed to
/// origin; returns the repo and the marker file that script appends to.
fn husky_repo(f: &Fixture) -> (PathBuf, PathBuf) {
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let marker = f.home().join("husky-marker");
    let git = |args: &[&str]| git_out(&repo, args);
    git(&["reset", "-q", "--hard", "origin/main"]);
    std::fs::create_dir_all(repo.join(".husky")).unwrap();
    std::fs::write(repo.join(".husky/pre-commit"), format!("echo \"$PWD\" >> '{}'\n", marker.display())).unwrap();
    std::fs::write(repo.join(".gitignore"), ".husky/_/\n.claude/worktrees/\n").unwrap();
    std::fs::write(repo.join(".husky/pre-push"), format!("echo \"$PWD\" >> '{}-push'\n", marker.display())).unwrap();
    git(&["add", ".husky/pre-commit", ".husky/pre-push", ".gitignore"]);
    git(&["commit", "-qm", "husky"]);
    git(&["push", "-q", "origin", "main"]);
    generate_husky_dir(&repo);
    set_local_hooks_path(Path::new(".husky/_"), &repo);
    (repo, marker)
}

fn commit_in(dir: &Path, file: &str, extra: &[&str]) -> std::process::Output {
    std::fs::write(dir.join(file), "x\n").unwrap();
    let git = |args: &[&str]| std::process::Command::new("git").arg("-C").arg(dir).args(extra).args(args).output().unwrap();
    git(&["add", file]);
    git(&["commit", "-qm", "x"])
}

fn ran_in(marker: &Path, dir: &Path) -> bool {
    std::fs::read_to_string(marker).unwrap_or_default().lines().any(|l| Path::new(l) == dir.canonicalize().unwrap())
}

#[test]
fn a_husky_worktree_runs_the_users_hook_and_both_halves_of_the_guard() {
    let f = Fixture::new();
    f.reset_home(true);
    let (repo, marker) = husky_repo(&f);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch refused a husky repo: {}", out_text(&out));
    let wt = repo.join(".claude/worktrees/implement-395");

    let bad = commit_in(&wt, "g", &["-c", "user.email=real@gmail.com"]);
    assert!(!bad.status.success(), "a foreign email committed: {}", out_text(&bad));
    assert!(String::from_utf8_lossy(&bad.stderr).contains("commit-identity guard"), "{}", out_text(&bad));

    // Simulates `npm install` regenerating the worktree's own `.husky/_`; the
    // marker is emptied so only a run after it counts.
    generate_husky_dir(&wt);
    std::fs::remove_file(&marker).unwrap();
    let bad = commit_in(&wt, "g", &["-c", "user.email=real@gmail.com"]);
    assert!(!bad.status.success(), "a foreign email committed after regeneration: {}", out_text(&bad));
    assert!(String::from_utf8_lossy(&bad.stderr).contains("commit-identity guard"), "{}", out_text(&bad));
    std::fs::remove_file(&marker).unwrap_or_default();
    let good = commit_in(&wt, "g", &[]);
    assert!(good.status.success(), "{}", out_text(&good));
    assert!(ran_in(&marker, &wt), "the user's .husky/pre-commit did not run in the worktree: {:?}", std::fs::read_to_string(&marker));

    let ok = std::process::Command::new("git").arg("-C").arg(&wt).args(["push", "origin", "HEAD:refs/heads/ok"]).output().unwrap();
    assert!(ok.status.success(), "{}", out_text(&ok));
    assert!(ran_in(&PathBuf::from(format!("{}-push", marker.display())), &wt), "the user's .husky/pre-push did not run in the worktree");

    let git = |args: &[&str]| std::process::Command::new("git").arg("-C").arg(&wt).args(args).output().unwrap();
    git(&["checkout", "-qb", "replay", "HEAD~1"]);
    let sha = String::from_utf8(git(&["rev-parse", "implement-395"]).stdout).unwrap().trim().to_string();
    assert!(git(&["-c", "user.email=real@gmail.com", "cherry-pick", &sha]).status.success());
    let push = git(&["push", "origin", "HEAD:refs/heads/replay"]);
    assert!(!push.status.success(), "a foreign-email commit was pushed: {}", out_text(&push));
    assert!(String::from_utf8_lossy(&push.stderr).contains("commit-identity guard (pre-push)"), "{}", out_text(&push));
}

#[test]
fn the_primary_checkout_still_runs_the_users_hook_after_a_dispatch() {
    let f = Fixture::new();
    f.reset_home(true);
    let (repo, marker) = husky_repo(&f);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let good = commit_in(&repo, "p", &[]);
    assert!(good.status.success(), "{}", out_text(&good));
    assert!(ran_in(&marker, &repo), "the user's .husky/pre-commit was skipped in the primary: {:?}", std::fs::read_to_string(&marker));
}
