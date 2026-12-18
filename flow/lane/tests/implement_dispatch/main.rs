//! Contract tests for the `implement-dispatch` binary, against a scratch
//! origin/clone and the fake `gh`/`herdr` from `lane-fake`.

#[path = "../support/mod.rs"]
mod support;
mod agy;
mod blockers;
mod branch_only;
mod caps;
mod claim_lock;
mod claim_release;
mod clump;
mod controller;
mod exploration;
mod failed_read;
mod git_timeouts;
mod hooks;
mod hooks_foreign;
mod hooks_husky;
mod hooks_push;
mod integration;
mod needs_info;
mod node_install;
mod pre_commit;
mod refusals;
mod resume;
mod session;
mod spec_mode;
mod spec_run_cap;
mod subagent;
mod tier_and_run;
mod workspace;

use support::{default_scenario, out_text, with, Fixture};

fn refused(out: &std::process::Output, calls: &str, repo: &std::path::Path, n: &str, want: &str) -> bool {
    let text = out_text(out).to_lowercase();
    !out.status.success()
        && text.contains(&want.to_lowercase())
        && !calls.contains("worktree open")
        && !calls.contains("issue edit")
        && !std::path::Path::new(&format!("{}/.git/refs/heads/implement-{n}", repo.display())).exists()
        && !std::path::Path::new(&format!("{}/.git/refs/heads/spec-{n}", repo.display())).exists()
}

/// The mods folder every worker is started with: `--plugin-dir` on the
/// agent's own command line, because `herdr agent start` has no env channel.
fn mods(f: &Fixture) -> String {
    format!("{}/.agents/skills/flow/mods", f.home().display())
}

fn which(name: &str) -> std::path::PathBuf {
    let path = std::env::var("PATH").unwrap();
    std::env::split_paths(&path).map(|d| d.join(name)).find(|p| p.is_file()).unwrap()
}

const SLUG: &str = "caneff/sudokumaker-custom-constraints";

fn prompt_line(f: &Fixture) -> String {
    f.calls().lines().find(|l| l.starts_with("herdr agent prompt")).unwrap_or_default().to_string()
}

fn hooks_dir(repo: &std::path::Path) -> std::path::PathBuf {
    repo.join(".git/hooks")
}

fn git_config(args: &[&std::ffi::OsStr]) {
    let out = std::process::Command::new("git").arg("config").args(args).output().unwrap();
    assert!(out.status.success(), "{}", out_text(&out));
}

fn set_local_hooks_path(path: &std::path::Path, repo: &std::path::Path) {
    git_config(&[std::ffi::OsStr::new("--file"), repo.join(".git/config").as_os_str(), "core.hooksPath".as_ref(), path.as_os_str()]);
}

/// Commits a foreign-email change in the dispatched worktree for ticket `n`
/// and asserts the guard still refuses it while a correctly-configured
/// commit still succeeds — the end-to-end proof that whatever foreign hook
/// was in place before dispatch, the guard runs regardless.
fn refuses_a_foreign_email_commit(repo: &std::path::Path, n: &str) {
    let wt = repo.join(".claude/worktrees").join(format!("implement-{n}"));
    std::fs::write(wt.join("g"), "x\n").unwrap();
    let git = |args: &[&str]| std::process::Command::new("git").arg("-C").arg(&wt).args(args).output().unwrap();
    git(&["add", "g"]);
    let bad = git(&["-c", "user.email=real@gmail.com", "commit", "-qm", "x"]);
    assert!(!bad.status.success(), "a foreign email committed: {}", out_text(&bad));
    assert!(
        String::from_utf8_lossy(&bad.stderr).contains("commit-identity guard"),
        "refused for a reason other than the guard: {}",
        out_text(&bad)
    );
    let good = git(&["commit", "-qm", "x"]);
    assert!(good.status.success(), "configured identity refused: {}", out_text(&good));
}

fn seed_run_file(f: &Fixture, dir: Option<&std::path::Path>, id: &str) {
    let dir = dir.map(std::path::Path::to_path_buf).unwrap_or_else(|| f.home().join(".cache/spec-run"));
    std::fs::create_dir_all(&dir).unwrap();
    std::fs::write(dir.join(format!("{id}.json")), "{}").unwrap();
}

fn git_out(dir: &std::path::Path, args: &[&str]) -> String {
    let out = std::process::Command::new("git").arg("-C").arg(dir).args(args).output().unwrap();
    String::from_utf8(out.stdout).unwrap().trim().to_string()
}

fn origin_of(f: &Fixture, name: &str) -> std::path::PathBuf {
    f.tmp.path().join("github.com/caneff").join(format!("{name}.git"))
}

/// Pushes `branch` to origin one commit past origin/main, standing in for an
/// integration branch slices have already landed on; returns its sha.
fn push_integration_branch(repo: &std::path::Path, branch: &str) -> String {
    let run = |args: &[&str]| assert!(std::process::Command::new("git").arg("-C").arg(repo).args(args).status().unwrap().success(), "git {args:?}");
    run(&["checkout", "-q", "-b", "landed-slice", "origin/main"]);
    std::fs::write(repo.join("slice"), "landed\n").unwrap();
    run(&["add", "slice"]);
    run(&["commit", "-qm", "a landed slice"]);
    run(&["push", "-q", "origin", &format!("landed-slice:refs/heads/{branch}")]);
    let sha = git_out(repo, &["rev-parse", "HEAD"]);
    run(&["checkout", "-q", "main"]);
    run(&["branch", "-q", "-D", "landed-slice"]);
    sha
}

const SPEC: &str = "spec,ready-for-agent";

fn spec_agents(k: usize) -> String {
    let rows: Vec<String> = (0..k).map(|i| format!(r#"{{"name":"repo-spec-{}","agent_status":"working"}}"#, 900 + i)).collect();
    format!("[{}]", rows.join(","))
}

fn spec_scenario() -> Vec<(&'static str, &'static str)> {
    with(&default_scenario(), &[("GH_LABELS", "spec,ready-for-agent"), ("GH_SUBISSUES", "2")])
}

/// A kept spec workspace as a stopped drain leaves it: the `spec-395` branch
/// checked out under `.claude/worktrees`, the herdr pane gone.
fn keep_spec_workspace(repo: &std::path::Path) -> std::path::PathBuf {
    let wt = repo.join(".claude/worktrees/spec-395");
    let st = std::process::Command::new("git")
        .args(["-C", repo.to_str().unwrap(), "worktree", "add", "-q", "-b", "spec-395", wt.to_str().unwrap(), "main"])
        .status()
        .unwrap();
    assert!(st.success());
    wt
}

/// The worker prompt `--subagent` prints: the report's last line.
fn printed_prompt(out: &std::process::Output) -> String {
    support::stdout(out).lines().last().unwrap_or("").to_string()
}

/// Commits `docs/agents/dispatch.md` on origin/main, the tree dispatch reads.
fn declare_cap(repo: &std::path::Path, text: &str) {
    let git = |a: &[&str]| assert!(std::process::Command::new("git").arg("-C").arg(repo).args(a).status().unwrap().success(), "git {a:?}");
    git(&["fetch", "-q", "origin"]);
    git(&["reset", "-q", "--hard", "origin/main"]);
    std::fs::create_dir_all(repo.join("docs/agents")).unwrap();
    std::fs::write(repo.join("docs/agents/dispatch.md"), text).unwrap();
    git(&["add", "docs/agents/dispatch.md"]);
    git(&["commit", "-qm", "cap"]);
    git(&["push", "-q", "origin", "main"]);
}
