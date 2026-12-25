//! Contract tests for the `merge-cleanup` binary, against scratch origins and
//! clones and the fake `gh` from `lane-fake`.

#[path = "../support/mod.rs"]
mod support;
mod agy;
mod basic;
mod caches;
mod claims;
mod cli;
mod clump;
mod dirty;
mod discard;
mod dry_run;
mod evidence;
mod fork_point;
mod ignored_dirs;
mod live;
mod moot;
mod reap;
mod reap_replan;
mod rebuild;
mod remote;
mod slice;
mod sweep;
mod tools;
mod unlock;
mod worker_run;

use support::cleanup::{spawn, which, write_executable, Cleanup, Tools};

/// Put one commit on `branch` of repo `r` that origin/main does not hold, through a scratch
/// worktree that is removed again.
fn commit_on_branch(c: &Cleanup, r: &std::path::Path, branch: &str) {
    let other = r.join(".claude/worktrees/scratch");
    c.worktree_add(r, &[s(&other), branch]);
    std::fs::write(other.join("extra"), "x\n").unwrap();
    c.git_ok(&["-C", s(&other), "add", "extra"]);
    c.git_ok(&["-C", s(&other), "commit", "-qm", "extra"]);
    c.git_ok(&["-C", s(r), "worktree", "remove", "--force", s(&other)]);
}

fn s(p: &std::path::Path) -> &str {
    p.to_str().unwrap()
}

fn deleted_records(c: &Cleanup, repo: &std::path::Path) -> Vec<String> {
    c.git_out(&["-C", s(repo), "for-each-ref", "--format=%(refname) %(objectname)", "refs/deleted/"]).lines().map(str::to_string).collect()
}

/// Swap the fixture's `<tools_dir>/git` stub for a wrapper script, so a test
/// can make one git subcommand answer differently and pass the rest through.
fn replace_git_with(c: &Cleanup, tools_dir: &str, script: String) {
    let git = c.root().join(tools_dir).join("git");
    std::fs::remove_file(&git).unwrap();
    write_executable(&git, &script);
}

/// A workspace at the lane's own path holding the merged branch.
fn lane_workspace(c: &Cleanup, rel: &str, name: &str) -> (std::path::PathBuf, std::path::PathBuf) {
    let r = c.mkfixture(rel);
    let wt = r.join(".claude/worktrees").join(name);
    c.worktree_add(&r, &[s(&wt), "caneff/merged-one"]);
    (r, wt)
}

fn blocker_lines(run: &support::cleanup::Run) -> Vec<String> {
    run.stdout.lines().filter(|l| l.starts_with("blocker: ") || l.starts_with("blockers: ")).map(str::to_string).collect()
}

/// Runs merge-cleanup on the merged branch with the debug-build failpoint
/// `MERGE_CLEANUP_AFTER_GUARDS` set to `sh -c` text run once both guards
/// have passed and before the removal.
fn mc_with_late(c: &Cleanup, r: &std::path::Path, extra: &[&str], late: &str) -> support::cleanup::Run {
    let mut args = vec!["--repo", s(r), "caneff/merged-one"];
    args.extend_from_slice(extra);
    c.mc(Tools::Full, &args, &[("MERGE_CLEANUP_AFTER_GUARDS", late)])
}

/// The sweep root: `other` holds merged branches, a stale sibling and
/// implement-9's workspace; `noremote` has a
/// branch nothing can prove merged.
fn sweep_root(c: &Cleanup) -> std::path::PathBuf {
    let root = c.root().join("src");
    let other = c.mkfixture("src/other");
    // As a host that deletes a merged head branch leaves it: the sweep never
    // plans a branch no agent cut while origin still has it.
    c.git_ok(&["-C", s(&other), "push", "-q", "origin", "--delete", "caneff/merged-one", "caneff/ff-merged"]);
    let nr = root.join("noremote");
    std::fs::create_dir_all(&nr).unwrap();
    c.git_ok(&["init", "-q", "-b", "main", s(&nr)]);
    support::identity::fixture_identity_via(&support::cleanup::output, &nr, c.tmp.path());
    std::fs::write(nr.join("f"), "x\n").unwrap();
    c.git_ok(&["-C", s(&nr), "add", "f"]);
    c.git_ok(&["-C", s(&nr), "commit", "-qm", "x"]);
    c.git_ok(&["-C", s(&nr), "branch", "caneff/untracked"]);
    let wts = other.join(".claude/worktrees");
    c.worktree_add(&other, &["--detach", s(&wts.join("agent-old")), "origin/main"]);
    c.worktree_add(&other, &[s(&wts.join("implement-9")), "caneff/merged-one"]);
    root
}

fn dirty(wt: &std::path::Path, kind: &str) {
    match kind {
        "modified" => std::fs::write(wt.join("f"), "changed\n").unwrap(),
        "untracked" => std::fs::write(wt.join("notes"), "unsaved\n").unwrap(),
        other => panic!("no such kind of dirty file: {other}"),
    }
}

/// A workspace on `caneff/open-one`, which no PR landed: `--force` skips the
/// merged check, so a removal there has no landing to discard scratch under.
fn unlanded_workspace(c: &Cleanup, rel: &str, name: &str) -> (std::path::PathBuf, std::path::PathBuf) {
    let r = c.mkfixture(rel);
    let wt = r.join(".claude/worktrees").join(name);
    c.worktree_add(&r, &[s(&wt), "caneff/open-one"]);
    (r, wt)
}

fn ignored_dirs(r: &std::path::Path, wt: &std::path::Path, names: &[&str]) {
    let exclude: String = names.iter().map(|n| format!("{n}/\n")).collect();
    std::fs::write(r.join(".git/info/exclude"), exclude).unwrap();
    for n in names {
        std::fs::create_dir_all(wt.join(n)).unwrap();
        std::fs::write(wt.join(n).join("x"), "x\n").unwrap();
    }
}

/// A repo whose `.claude/worktrees/implement-<n>` workspaces hold merged
/// `implement-<n>` branches — what the reaper is pointed at.
fn reap_repo(c: &Cleanup, rel: &str, ns: &[&str]) -> std::path::PathBuf {
    let r = c.mkfixture(rel);
    for n in ns {
        c.mk_implement_branch(&r, n);
        let b = format!("implement-{n}");
        c.worktree_add(&r, &[s(&r.join(".claude/worktrees").join(&b)), &b]);
    }
    r
}

/// A slice of spec 900 at `implement-<n>`, held by a linked worktree under the
/// repo's `.claude/worktrees/`, as a dispatched slice's workspace is.
fn slice_workspace(c: &Cleanup, rel: &str, n: &str) -> (std::path::PathBuf, std::path::PathBuf) {
    let r = c.mkfixture(rel);
    c.mk_slice_branch(&r, n, "900");
    let wt = r.join(".claude/worktrees").join(format!("implement-{n}"));
    c.worktree_add(&r, &[s(&wt), &format!("implement-{n}")]);
    (r, wt)
}

fn assert_refused(c: &Cleanup, r: &std::path::Path, wt: &std::path::Path, n: &str, run: &support::cleanup::Run) {
    assert!(!run.ok && run.stderr.contains(&format!("implement-{n} is not merged")), "{}", run.text());
    assert!(wt.exists() && c.has_branch(r, &format!("implement-{n}")), "{}", run.text());
}
