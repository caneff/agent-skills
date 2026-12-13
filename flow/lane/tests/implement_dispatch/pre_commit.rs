//! A repo's `.pre-commit-config.yaml` runs from the foreign slot (#1641).

use super::*;

#[test]
fn a_repo_with_a_pre_commit_config_runs_its_hooks_from_the_foreign_slot_and_the_guard_still_runs() {
    let f = Fixture::new();
    let repo = dispatch_with_config(&f);
    let (path, code, log) = stub_pre_commit(&f);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "dispatch refused over a pre-commit config: {}", out_text(&out));
    assert!(hooks_dir(&repo).join("pre-commit.foreign").exists() && hooks_dir(&repo).join("pre-push.foreign").exists());

    let wt = repo.join(".claude/worktrees/implement-395");
    std::fs::write(wt.join("g"), "x\n").unwrap();
    git_in(&wt, &path, &["add", "g"]);

    // A failing pre-commit hook blocks the commit.
    std::fs::write(&code, "1").unwrap();
    let blocked = git_in(&wt, &path, &["commit", "-qm", "x"]);
    assert!(!blocked.status.success(), "a failing pre-commit hook did not block the commit: {}", out_text(&blocked));
    assert!(String::from_utf8_lossy(&blocked.stderr).contains("stub pre-commit: a hook failed"), "{}", out_text(&blocked));

    // A passing one does not stand in for the guard: a foreign email is still refused.
    std::fs::write(&code, "0").unwrap();
    let bad = git_in(&wt, &path, &["-c", "user.email=real@gmail.com", "commit", "-qm", "x"]);
    assert!(!bad.status.success(), "{}", out_text(&bad));
    assert!(String::from_utf8_lossy(&bad.stderr).contains("commit-identity guard"), "refused for another reason: {}", out_text(&bad));
    let good = git_in(&wt, &path, &["commit", "-qm", "x"]);
    assert!(good.status.success(), "{}", out_text(&good));

    // The stage reaches pre-commit as an argument, and the push slot runs it
    // with the ref list git put on stdin.
    let push = git_in(&wt, &path, &["push", "origin", "HEAD:refs/heads/good"]);
    assert!(push.status.success(), "{}", out_text(&push));
    let log = std::fs::read_to_string(&log).unwrap();
    assert!(log.contains("--hook-type=pre-commit"), "{log}");
    assert!(log.contains("--hook-type=pre-push -- origin"), "pre-push did not get git's remote argument: {log}");
    assert!(log.contains("refs/heads/good"), "pre-push did not get the ref list: {log}");
    std::fs::write(&code, "1").unwrap();
    let blocked_push = git_in(&wt, &path, &["push", "origin", "HEAD:refs/heads/good2"]);
    assert!(!blocked_push.status.success(), "a failing pre-push hook did not block the push: {}", out_text(&blocked_push));
}

#[test]
fn without_pre_commit_on_path_the_foreign_hook_fails_and_names_the_tool() {
    let f = Fixture::new();
    let repo = dispatch_with_config(&f);
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    // A PATH with every system tool but `pre-commit`, so the result holds on a
    // box that has it installed.
    let bin = f.tmp.path().join("no-pc-bin");
    std::fs::create_dir_all(&bin).unwrap();
    for dir in ["/usr/bin", "/bin"] {
        for e in std::fs::read_dir(dir).into_iter().flatten().flatten() {
            let name = e.file_name();
            if name != "pre-commit" && !bin.join(&name).exists() {
                let _ = std::os::unix::fs::symlink(e.path(), bin.join(&name));
            }
        }
    }
    let path = bin.display().to_string();
    let wt = repo.join(".claude/worktrees/implement-395");
    std::fs::write(wt.join("g"), "x\n").unwrap();
    git_in(&wt, &path, &["add", "g"]);
    let blocked = git_in(&wt, &path, &["commit", "-qm", "x"]);
    assert!(!blocked.status.success(), "the commit passed with no pre-commit to run its hooks: {}", out_text(&blocked));
    assert!(String::from_utf8_lossy(&blocked.stderr).contains("'pre-commit' tool is not on PATH"), "{}", out_text(&blocked));
}

#[test]
fn pre_commits_own_script_in_a_slot_is_refused_with_the_fix_named() {
    for slot in ["pre-commit", "pre-push"] {
        let f = Fixture::new();
        let repo = dispatch_with_config(&f);
        let hook = hooks_dir(&repo).join(slot);
        std::fs::write(&hook, PRE_COMMIT_OWN_SCRIPT).unwrap();
        let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
        assert!(refused(&out, &f.calls(), &repo, "395", "pre-commit uninstall"), "{slot}: {}", out_text(&out));
        assert!(out_text(&out).contains("re-run"), "{slot}: the refusal does not say to re-run: {}", out_text(&out));
        assert_eq!(std::fs::read_to_string(&hook).unwrap(), PRE_COMMIT_OWN_SCRIPT, "{slot}: the refused install touched the slot");
    }
}

#[test]
fn guard_wrappers_moved_to_legacy_by_pre_commit_install_are_refused_with_the_fix_named() {
    // The state after a dispatch, then `pre-commit install`: pre-commit's
    // script owns the slot and the lane's wrapper sits at `<slot>.legacy`. The
    // slot here holds an unrelated hook, so only the `.legacy` check can refuse.
    let f = Fixture::new();
    let repo = dispatch_with_config(&f);
    let dir = hooks_dir(&repo);
    std::fs::write(dir.join("pre-commit.legacy"), "#!/bin/sh\n# lane commit-identity guard wrapper (#934)\nexec commit-identity-guard\n").unwrap();
    std::fs::write(dir.join("pre-commit"), "#!/bin/sh\nexit 0\n").unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "pre-commit uninstall"), "{}", out_text(&out));
}

/// What `pre-commit install` leaves behind in a repo the lane dispatched before
/// #1641: its generated script at `<slot>.foreign`. `pre-commit uninstall`
/// cannot clear it, so the install supersedes it instead of refusing.
#[test]
fn pre_commits_script_left_at_the_foreign_name_is_replaced_by_the_runner() {
    let f = Fixture::new();
    let repo = dispatch_with_config(&f);
    let foreign = hooks_dir(&repo).join("pre-commit.foreign");
    std::fs::write(&foreign, PRE_COMMIT_OWN_SCRIPT).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(std::fs::read_to_string(&foreign).unwrap().contains("hook-impl"), "the foreign name still holds pre-commit's script");
}

/// A repo dispatched by an earlier build has its older lane wrapper in the
/// slot or at the foreign name; it is the lane's own, never "a hook of its own".
#[test]
fn an_earlier_lane_wrapper_in_the_slot_or_foreign_name_does_not_block_the_runner() {
    let f = Fixture::new();
    let repo = dispatch_with_config(&f);
    let dir = hooks_dir(&repo);
    std::fs::write(dir.join("pre-commit.foreign"), STALE_LANE_WRAPPER).unwrap();
    std::fs::write(dir.join("pre-commit"), STALE_LANE_WRAPPER).unwrap();
    std::fs::write(dir.join("pre-push"), STALE_LANE_WRAPPER).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    for slot in ["pre-commit", "pre-push"] {
        assert!(std::fs::read_to_string(dir.join(format!("{slot}.foreign"))).unwrap().contains("hook-impl"), "{slot}.foreign is not the runner");
    }
    let (path, _, _) = stub_pre_commit(&f);
    let wt = repo.join(".claude/worktrees/implement-395");
    std::fs::write(wt.join("g"), "x\n").unwrap();
    git_in(&wt, &path, &["add", "g"]);
    let bad = git_in(&wt, &path, &["-c", "user.email=real@gmail.com", "commit", "-qm", "x"]);
    assert!(String::from_utf8_lossy(&bad.stderr).contains("commit-identity guard"), "{}", out_text(&bad));
}

#[test]
fn a_users_own_hook_in_a_slot_of_a_repo_with_a_config_is_refused_and_nothing_is_half_installed() {
    let f = Fixture::new();
    let repo = dispatch_with_config(&f);
    let dir = hooks_dir(&repo);
    let mine = "#!/bin/sh\nexit 0\n";
    std::fs::write(dir.join("pre-push"), mine).unwrap();
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(refused(&out, &f.calls(), &repo, "395", "pre-push"), "{}", out_text(&out));
    assert!(out_text(&out).contains("already holds a hook of its own"), "{}", out_text(&out));
    assert_eq!(std::fs::read_to_string(dir.join("pre-push")).unwrap(), mine, "the user's hook was touched");
    assert!(!dir.join("pre-commit.foreign").exists(), "pre-commit was installed before pre-push refused");
}

#[test]
fn a_second_dispatch_into_a_repo_with_a_config_is_unchanged_and_a_dropped_config_removes_the_runner() {
    let f = Fixture::new();
    let repo = dispatch_with_config(&f);
    let first = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(first.status.success(), "{}", out_text(&first));
    let dir = hooks_dir(&repo);
    let before = (std::fs::read(dir.join("pre-commit")).unwrap(), std::fs::read(dir.join("pre-commit.foreign")).unwrap());
    let second = f.dispatch(&["--repo", repo.to_str().unwrap(), "396"], &default_scenario());
    assert!(second.status.success(), "a repeat dispatch refused: {}", out_text(&second));
    assert_eq!(before, (std::fs::read(dir.join("pre-commit")).unwrap(), std::fs::read(dir.join("pre-commit.foreign")).unwrap()));
    std::fs::remove_file(repo.join(".pre-commit-config.yaml")).unwrap();
    let third = f.dispatch(&["--repo", repo.to_str().unwrap(), "397"], &default_scenario());
    assert!(third.status.success(), "{}", out_text(&third));
    assert!(!dir.join("pre-commit.foreign").exists() && !dir.join("pre-push.foreign").exists(), "the runner outlived the config");
}

/// The primary checkout sits on an older branch without the config, while the
/// base a worktree is cut from has it: the runner is still installed.
#[test]
fn a_config_only_on_origin_main_still_gets_the_runner() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let git = |args: &[&str]| assert!(std::process::Command::new("git").arg("-C").arg(&repo).args(args).status().unwrap().success(), "{args:?}");
    git(&["reset", "-q", "--hard", "origin/main"]);
    std::fs::write(repo.join(".pre-commit-config.yaml"), PRE_COMMIT_CONFIG).unwrap();
    git(&["add", ".pre-commit-config.yaml"]);
    git(&["commit", "-qm", "config"]);
    git(&["push", "-q", "origin", "main"]);
    git(&["reset", "-q", "--hard", "HEAD~1"]);
    assert!(!repo.join(".pre-commit-config.yaml").exists());
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(hooks_dir(&repo).join("pre-commit.foreign").exists(), "no runner for a config that is on origin/main");
}

#[test]
fn a_repo_without_a_pre_commit_config_gets_no_pre_commit_runner() {
    let f = Fixture::new();
    f.reset_home(true);
    let repo = f.mkfixture("sudokumaker-custom-constraints", "main");
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    assert!(!hooks_dir(&repo).join("pre-commit.foreign").exists(), "a repo with no config got a foreign hook");
    assert!(!hooks_dir(&repo).join("pre-push.foreign").exists());
}

/// The same flow against the real pre-commit (through `uvx`, which needs the
/// network), since the stub above only proves what the runner passes it. Run
/// with `cargo test -- --ignored real_pre_commit`.
#[test]
#[ignore = "needs uvx and the network"]
fn real_pre_commit_runs_a_failing_hook_on_commit_and_push_with_no_migration_mode_error() {
    let f = Fixture::new();
    let repo = dispatch_with_config(&f);
    let local = "repos:\n  - repo: local\n    hooks:\n      - id: always-fails\n        name: always-fails\n        entry: 'sh -c \"echo REAL-HOOK-RAN >&2; exit 1\"'\n        language: system\n        pass_filenames: false\n        always_run: true\n        stages: [pre-commit, pre-push]\n";
    // Tracked on origin, as a real repo's config is: the worktree is cut from it.
    let git = |args: &[&str]| assert!(std::process::Command::new("git").arg("-C").arg(&repo).args(args).status().unwrap().success(), "{args:?}");
    git(&["reset", "-q", "--hard", "origin/main"]);
    std::fs::write(repo.join(".pre-commit-config.yaml"), local).unwrap();
    git(&["add", ".pre-commit-config.yaml"]);
    git(&["commit", "-qm", "config"]);
    git(&["push", "-q", "origin", "main"]);
    let shim = f.tmp.path().join("real-pc");
    std::fs::create_dir_all(&shim).unwrap();
    std::fs::write(shim.join("pre-commit"), "#!/bin/sh\nexec uvx pre-commit \"$@\"\n").unwrap();
    std::fs::set_permissions(shim.join("pre-commit"), std::os::unix::fs::PermissionsExt::from_mode(0o755)).unwrap();
    let path = format!("{}:{}:{}", shim.display(), std::env::var("HOME").map(|h| format!("{h}/.local/bin")).unwrap(), std::env::var("PATH").unwrap());
    let out = f.dispatch(&["--repo", repo.to_str().unwrap(), "395"], &default_scenario());
    assert!(out.status.success(), "{}", out_text(&out));
    let wt = repo.join(".claude/worktrees/implement-395");
    std::fs::write(wt.join("g"), "x\n").unwrap();
    git_in(&wt, &path, &["add", "g"]);
    let blocked = git_in(&wt, &path, &["commit", "-qm", "x"]);
    assert!(!blocked.status.success() && out_text(&blocked).contains("REAL-HOOK-RAN"), "{}", out_text(&blocked));
    // pre-commit's pre-push stage only runs for commits the remote lacks.
    assert!(git_in(&wt, &path, &["commit", "-qm", "x", "--no-verify"]).status.success());
    let blocked_push = git_in(&wt, &path, &["push", "origin", "HEAD:refs/heads/p"]);
    let err = out_text(&blocked_push);
    assert!(!blocked_push.status.success() && err.contains("REAL-HOOK-RAN") && !err.contains("migration mode"), "{err}");
}
