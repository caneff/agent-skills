//! A husky repo: `core.hooksPath` is the relative `.husky/_` (#3228).

use super::*;

const HUSKY_H: &str = "#!/usr/bin/env sh\nn=$(basename \"$0\")\ns=$(dirname \"$(dirname \"$0\")\")/$n\n[ ! -f \"$s\" ] && exit 0\nsh -e \"$s\" \"$@\"\n";
const HUSKY_STUB: &str = "#!/usr/bin/env sh\n. \"$(dirname \"$0\")/h\"\n";

/// A fixture repo laid out the way husky leaves one: the hook script tracked
/// under `.husky/`, the generated stubs untracked under `.husky/_/`, and
/// `core.hooksPath` the relative `.husky/_`.
fn husky_repo(f: &Fixture) -> std::path::PathBuf {
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    std::fs::create_dir_all(repo.join(".husky/_")).unwrap();
    std::fs::write(repo.join(".husky/pre-commit"), "pwd > \"$(pwd)/husky-ran\"\n").unwrap();
    std::fs::write(repo.join(".husky/_/h"), HUSKY_H).unwrap();
    for slot in ["pre-commit", "pre-push"] {
        let p = repo.join(".husky/_").join(slot);
        std::fs::write(&p, HUSKY_STUB).unwrap();
        std::fs::set_permissions(&p, std::os::unix::fs::PermissionsExt::from_mode(0o755)).unwrap();
    }
    std::fs::write(repo.join(".husky/_/.gitignore"), "*\n").unwrap();
    git_out(&repo, &["add", ".husky/pre-commit"]);
    git_out(&repo, &["commit", "-qm", "husky"]);
    git_out(&repo, &["push", "-q", "origin", "main"]);
    git_out(&repo, &["fetch", "-q", "origin"]);
    set_local_hooks_path(std::path::Path::new(".husky/_"), &repo);
    repo
}

fn hooks_path(repo: &std::path::Path) -> String {
    git_out(repo, &["config", "--get", "core.hooksPath"])
}

#[test]
fn a_husky_repo_dispatches_and_a_worktree_commit_runs_the_guard_and_the_repos_own_hook() {
    let f = Fixture::new();
    let repo = husky_repo(&f);
    let out = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch refused a husky repo: {}", out_text(&out));
    assert_eq!(hooks_path(&repo), repo.join(".husky/_").to_str().unwrap());

    let wt = repo.join(".claude/worktrees/implement-395");
    refuses_a_foreign_email_commit(&repo, "395");
    let ran = std::fs::read_to_string(wt.join("husky-ran")).expect(".husky/pre-commit did not run");
    assert_eq!(std::path::Path::new(ran.trim()).canonicalize().unwrap(), wt.canonicalize().unwrap());
}

#[test]
fn a_push_under_a_wrong_identity_from_a_husky_worktree_is_refused() {
    let f = Fixture::new();
    let repo = husky_repo(&f);
    let out = f.dispatch_in_worktree(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let wt = repo.join(".claude/worktrees/implement-395");
    let git = |args: &[&str]| std::process::Command::new("git").arg("-C").arg(&wt).args(args).output().unwrap();
    std::fs::write(wt.join("g"), "x\n").unwrap();
    git(&["add", "g"]);
    let skip = git(&["-c", "user.email=real@gmail.com", "commit", "-qm", "x", "--no-verify"]);
    assert!(skip.status.success(), "{}", out_text(&skip));
    let bad = git(&["push", "origin", "HEAD:refs/heads/x"]);
    assert!(!bad.status.success(), "a foreign-email commit was pushed: {}", out_text(&bad));
    assert!(String::from_utf8_lossy(&bad.stderr).contains("commit-identity guard (pre-push)"), "{}", out_text(&bad));
}

#[test]
fn a_second_dispatch_corrects_the_relative_value_husky_set_again() {
    let f = Fixture::new();
    let repo = husky_repo(&f);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    set_local_hooks_path(std::path::Path::new(".husky/_"), &repo);
    assert_eq!(hooks_path(&repo), ".husky/_");
    let again = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &default_scenario());
    assert!(again.status.success(), "{}", out_text(&again));
    assert_eq!(hooks_path(&repo), repo.join(".husky/_").to_str().unwrap());
}

#[test]
fn a_relative_path_to_a_missing_directory_is_still_refused_and_not_created() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    set_local_hooks_path(std::path::Path::new(".husky/_"), &repo);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "core.hooksPath is relative (.husky/_)"), "{}", out_text(&out));
    assert!(!repo.join(".husky").exists(), "dispatch created the missing hooks dir");
    assert_eq!(hooks_path(&repo), ".husky/_");
}

#[test]
fn a_relative_path_naming_the_primary_itself_or_a_file_is_refused() {
    for (value, file) in [(".", false), ("afile", true)] {
        let f = Fixture::new();
        f.reset_home(true);
        let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
        if file {
            std::fs::write(repo.join("afile"), "x").unwrap();
        }
        set_local_hooks_path(std::path::Path::new(value), &repo);
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
        assert!(refused(&out, &f.calls(), &repo, "395", &format!("core.hooksPath is relative ({value})")), "{value}: {}", out_text(&out));
        assert_eq!(hooks_path(&repo), value);
    }
}

#[test]
fn a_rewrite_git_does_not_read_back_is_refused() {
    let f = Fixture::new();
    let repo = husky_repo(&f);
    // An include after `[core]` sets the relative value again and wins.
    let inc = repo.join(".git/again");
    std::fs::write(&inc, "[core]\n\thooksPath = .husky/_\n").unwrap();
    let cfg = repo.join(".git/config");
    let mut text = std::fs::read_to_string(&cfg).unwrap();
    text.push_str(&format!("[include]\n\tpath = {}\n", inc.display()));
    std::fs::write(&cfg, text).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "git still reads"), "{}", out_text(&out));
}

#[test]
fn a_relative_path_that_leaves_the_primary_is_refused() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    set_local_hooks_path(std::path::Path::new(".."), &repo);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "core.hooksPath is relative (..)"), "{}", out_text(&out));
}
