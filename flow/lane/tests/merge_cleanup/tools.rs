//! Tests: installing the locked toolsets.

use super::*;

/// A skills-repo fixture with both lockfiles, a lane build already recorded at
/// the tip (so the lane rebuild's early return is the path every run takes),
/// and fake `uv` and `npm` that log their arguments and make their tree.
fn mk_tools_repo(c: &Cleanup, rel: &str) -> std::path::PathBuf {
    let r = c.mk_lane_repo(rel, false);
    std::fs::write(r.join("uv.lock"), "uv-1\n").unwrap();
    std::fs::write(r.join("package-lock.json"), "npm-1\n").unwrap();
    let state = c.home().join(".local/state/lane");
    std::fs::create_dir_all(&state).unwrap();
    std::fs::write(state.join("build-sha"), format!("{}\n", c.rev(&r, "origin/main"))).unwrap();
    for (tool, tree) in [("uv", ".venv"), ("npm", "node_modules")] {
        write_executable(
            &c.root().join("full").join(tool),
            &format!("#!/bin/sh\necho \"{tool} $*\" >> \"$HOME/tools.log\"\nif [ -e \"$HOME/{tool}-slow\" ]; then /bin/sleep 2; fi\nif [ -e \"$HOME/{tool}-fails\" ]; then echo '{tool}: registry unreachable' >&2; exit 1; fi\nmkdir -p {tree}\n"),
        );
    }
    r
}

/// Runs one forced cleanup of a fresh branch in `r`, returning the run and
/// what the fake tools were asked for during it.
fn tools_run(c: &Cleanup, r: &std::path::Path, extra: &[&str]) -> (support::cleanup::Run, Vec<String>) {
    let log = c.home().join("tools.log");
    let _ = std::fs::remove_file(&log);
    c.git_ok(&["-C", s(r), "branch", "-f", "caneff/again", "main"]);
    let mut args = vec!["--repo", s(r), "caneff/again", "--force"];
    args.extend_from_slice(extra);
    let run = c.mc(Tools::Full, &args, &[]);
    let mut asked: Vec<String> = std::fs::read_to_string(&log).unwrap_or_default().lines().map(str::to_string).collect();
    asked.sort();
    (run, asked)
}

#[test]
fn a_first_cleanup_installs_both_locked_toolsets_and_the_next_installs_neither() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t1");
    let (run, asked) = tools_run(&c, &r, &[]);
    assert!(run.ok, "{}", run.text());
    assert_eq!(asked, ["npm ci", "uv sync --locked"], "{}", run.text());
    let (run, asked) = tools_run(&c, &r, &[]);
    assert!(run.ok && asked.is_empty(), "{asked:?}\n{}", run.text());
}

#[test]
fn each_changed_lockfile_runs_only_its_own_install() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t2");
    tools_run(&c, &r, &[]);
    std::fs::write(r.join("uv.lock"), "uv-2\n").unwrap();
    let (run, asked) = tools_run(&c, &r, &[]);
    assert_eq!(asked, ["uv sync --locked"], "{}", run.text());
    assert!(run.stdout.contains("uv.lock changed since the last install: running uv sync --locked in"), "{}", run.text());
    std::fs::write(r.join("package-lock.json"), "npm-2\n").unwrap();
    let (run, asked) = tools_run(&c, &r, &[]);
    assert_eq!(asked, ["npm ci"], "{}", run.text());
}

/// The lockfile arrives by a plain pull before the run starts, so this run's
/// own pull moves nothing.
#[test]
fn a_lockfile_that_landed_before_the_run_still_installs() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t3");
    tools_run(&c, &r, &[]);
    let other = c.root().join("t3-other");
    c.git_ok(&["clone", "-q", s(&c.root().join("t3.origin.git")), s(&other)]);
    support::identity::fixture_identity_via(&support::cleanup::output, &other, c.tmp.path());
    std::fs::write(other.join("uv.lock"), "uv-landed\n").unwrap();
    c.git_ok(&["-C", s(&other), "add", "uv.lock"]);
    c.git_ok(&["-C", s(&other), "commit", "-qm", "lock"]);
    c.git_ok(&["-C", s(&other), "push", "-q", "origin", "main"]);
    std::fs::remove_file(r.join("uv.lock")).unwrap();
    c.git_ok(&["-C", s(&r), "pull", "-q", "--ff-only"]);
    let head = c.rev(&r, "main");
    std::fs::write(c.home().join(".local/state/lane/build-sha"), format!("{head}\n")).unwrap();
    let (run, asked) = tools_run(&c, &r, &[]);
    assert_eq!(c.rev(&r, "main"), head, "this run's pull moved HEAD");
    assert_eq!(asked, ["uv sync --locked"], "{}", run.text());
}

#[test]
fn a_missing_tree_is_installed_whatever_was_recorded() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t4");
    tools_run(&c, &r, &[]);
    std::fs::remove_dir_all(r.join("node_modules")).unwrap();
    let (run, asked) = tools_run(&c, &r, &[]);
    assert_eq!(asked, ["npm ci"], "{}", run.text());
    assert!(run.stdout.contains("node_modules records no install of package-lock.json: running npm ci in"), "{}", run.text());
    std::fs::remove_dir_all(r.join(".venv")).unwrap();
    let (run, asked) = tools_run(&c, &r, &[]);
    assert_eq!(asked, ["uv sync --locked"], "{}", run.text());
}

/// `common/scratch_run.py` fills the same tree for a worktree that shares it,
/// holding a lock on the checkout's directory.
#[test]
fn an_install_waits_for_the_lock_a_worktrees_install_holds() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t9");
    let log = c.home().join("tools.log");
    let held = std::fs::File::open(&r).unwrap();
    held.lock().unwrap();
    c.git_ok(&["-C", s(&r), "branch", "-f", "caneff/again", "main"]);
    std::thread::scope(|scope| {
        scope.spawn(|| {
            std::thread::sleep(std::time::Duration::from_secs(2));
            let early = std::fs::read_to_string(&log).unwrap_or_default();
            std::fs::write(&log, format!("{early}released\n")).unwrap();
            drop(held);
        });
        let run = c.mc(Tools::Full, &["--repo", s(&r), "caneff/again", "--force"], &[]);
        assert!(run.ok, "{}", run.text());
    });
    assert_eq!(std::fs::read_to_string(&log).unwrap(), "released\nuv sync --locked\nnpm ci\n");
}

#[test]
fn a_failing_install_is_reported_leaves_no_record_and_is_retried() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t5");
    tools_run(&c, &r, &[]);
    std::fs::write(r.join("uv.lock"), "uv-2\n").unwrap();
    std::fs::write(c.home().join("uv-fails"), "").unwrap();
    let (run, asked) = tools_run(&c, &r, &["--quiet"]);
    assert!(run.ok, "{}", run.text());
    assert_eq!(asked, ["uv sync --locked"], "{}", run.text());
    assert!(run.stderr.contains("uv: registry unreachable"), "{}", run.text());
    assert!(run.stderr.contains("merge-cleanup: uv sync --locked failed"), "{}", run.text());
    // The same lockfile again: a failed run that recorded it would skip this.
    std::fs::remove_file(c.home().join("uv-fails")).unwrap();
    let (run, asked) = tools_run(&c, &r, &["--quiet"]);
    assert_eq!(asked, ["uv sync --locked"], "{}", run.text());
    assert!(run.stdout.contains("running uv sync --locked in"), "{}", run.text());
}

#[test]
fn a_failed_install_leaves_no_older_record_reading_as_current() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t8");
    tools_run(&c, &r, &[]);
    std::fs::write(r.join("uv.lock"), "uv-2\n").unwrap();
    std::fs::write(c.home().join("uv-fails"), "").unwrap();
    tools_run(&c, &r, &[]);
    // Back to the lockfile that last installed: the failed run left the tree
    // in an unknown state.
    std::fs::write(r.join("uv.lock"), "uv-1\n").unwrap();
    std::fs::remove_file(c.home().join("uv-fails")).unwrap();
    let (run, asked) = tools_run(&c, &r, &[]);
    assert_eq!(asked, ["uv sync --locked"], "{}", run.text());
}

#[test]
fn another_repo_and_a_dry_run_install_nothing() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t6");
    let (run, asked) = tools_run(&c, &r, &["--dry-run"]);
    assert!(run.ok && asked.is_empty(), "{asked:?}\n{}", run.text());
    std::fs::remove_file(r.join("flow/lane-install.sh")).unwrap();
    let (run, asked) = tools_run(&c, &r, &[]);
    assert!(run.ok && asked.is_empty(), "{asked:?}\n{}", run.text());
}

#[test]
fn two_cleanups_at_once_install_into_the_tree_one_at_a_time() {
    let c = Cleanup::new();
    let r = mk_tools_repo(&c, "t7");
    std::fs::remove_file(r.join("package-lock.json")).unwrap();
    c.git_ok(&["-C", s(&r), "merge", "-q", "--ff-only", "origin/main"]);
    // Slow enough that an unlocked second run starts its own install before
    // the first has recorded.
    std::fs::write(c.home().join("uv-slow"), "").unwrap();
    for b in ["caneff/a", "caneff/b"] {
        c.git_ok(&["-C", s(&r), "branch", b, "main"]);
    }
    let runs: Vec<_> = std::thread::scope(|scope| {
        let handles: Vec<_> = ["caneff/a", "caneff/b"].map(|b| scope.spawn(|| c.mc(Tools::Full, &["--repo", s(&r), b, "--force"], &[]))).into_iter().collect();
        handles.into_iter().map(|h| h.join().unwrap()).collect()
    });
    for run in &runs {
        assert!(run.ok, "{}", run.text());
    }
    assert_eq!(std::fs::read_to_string(c.home().join("tools.log")).unwrap(), "uv sync --locked\n");
    let waited = runs.iter().filter(|r| r.stdout.contains("waiting for another run's install")).count();
    assert_eq!(waited, 1, "{}\n{}", runs[0].text(), runs[1].text());
}
