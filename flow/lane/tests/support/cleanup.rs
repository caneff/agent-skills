//! Fixture for the merge-cleanup integration tests: scratch origins and
//! clones under a temp dir, a temp HOME, and PATHs holding the fake
//! `gh` plus only the real tools the binary shells out to — so the
//! gh-absent branch is reachable and nothing live is touched.

mod run;
// Not every test binary that includes this fixture names them.
#[allow(unused_imports)]
pub use run::{Run, TtyRun};

use std::os::unix::fs::symlink;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};

/// Held while this process forks and while it has a script open for writing.
/// A forked child keeps every inherited fd until its own `exec`, so a fork
/// that lands inside a script's write window leaves that script "text file
/// busy" to the next `exec` of it — merge-cleanup then read its fake `git` as
/// failed (#1385). `Command::spawn` returns only after the child's `exec`, so
/// a write that holds this lock sees no child still holding a stale fd, and a
/// fork cannot start while a script is open for writing.
static EXEC_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());

/// Start `cmd`, returning once its `exec` has succeeded or failed. Every
/// process this suite starts goes through here, never `Command::output` or
/// `Command::spawn` directly.
pub fn spawn(cmd: &mut Command) -> std::io::Result<std::process::Child> {
    let _held = EXEC_LOCK.lock().unwrap_or_else(|e| e.into_inner());
    cmd.spawn()
}

pub fn output(cmd: &mut Command) -> std::io::Result<Output> {
    spawn(cmd.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped()))?.wait_with_output()
}

/// Write an executable script at `path`, with no fork in flight.
pub fn write_executable(path: &Path, body: &str) {
    use std::os::unix::fs::PermissionsExt;
    let _held = EXEC_LOCK.lock().unwrap_or_else(|e| e.into_inner());
    std::fs::write(path, body).unwrap();
    std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o755)).unwrap();
}

#[derive(Clone, Copy)]
pub enum Tools {
    Full,
    NoGh,
}

pub struct Cleanup {
    pub tmp: tempfile::TempDir,
}

pub fn which(name: &str) -> PathBuf {
    let path = std::env::var_os("PATH").unwrap_or_default();
    std::env::split_paths(&path)
        .map(|d| d.join(name))
        .find(|p| p.is_file())
        .unwrap_or_else(|| panic!("{name} is not on PATH"))
}

impl Cleanup {
    pub fn new() -> Self {
        let tmp = tempfile::tempdir().unwrap();
        let c = Cleanup { tmp };
        std::fs::create_dir_all(c.home()).unwrap();
        std::fs::create_dir_all(c.pr_heads()).unwrap();
        std::fs::create_dir_all(c.pr_closes()).unwrap();
        let fake = PathBuf::from(env!("CARGO_BIN_EXE_lane-fake"));
        for (dir, stubs) in [("full", &["gh"][..]), ("nogh", &[][..])] {
            let d = c.root().join(dir);
            std::fs::create_dir_all(&d).unwrap();
            for t in ["git", "bash", "sh", "cat", "env", "mkdir", "dirname", "python3"] {
                symlink(which(t), d.join(t)).unwrap();
            }
            for s in stubs {
                symlink(&fake, d.join(s)).unwrap();
            }
        }
        c
    }

    /// The temp dir with symlinks resolved, so paths compare equal to the
    /// ones git reports.
    pub fn root(&self) -> PathBuf {
        self.tmp.path().canonicalize().unwrap()
    }
    pub fn home(&self) -> PathBuf {
        self.root().join("home")
    }
    pub fn pr_heads(&self) -> PathBuf {
        self.root().join("gh-pr-heads")
    }
    pub fn pr_closes(&self) -> PathBuf {
        self.root().join("gh-pr-closes")
    }
    pub fn call_log(&self) -> PathBuf {
        self.root().join("calls.log")
    }
    pub fn calls(&self) -> String {
        std::fs::read_to_string(self.call_log()).unwrap_or_default()
    }
    pub fn clear_calls(&self) {
        std::fs::write(self.call_log(), "").unwrap();
    }

    /// A run file of `repo` holding one unsettled subagent clump in `wt` with
    /// no "PR up": what the removal guard reads as a worker still working.
    /// The clump is ticket `ticket`, in run `live-<ticket>`.
    pub fn live_worker(&self, repo: &Path, wt: &Path, ticket: u32) {
        let dir = self.home().join(".cache/spec-run");
        std::fs::create_dir_all(&dir).unwrap();
        let clump = format!(
            r#"{{"tickets":[{ticket}],"workspace":"{}","agent":"live","kind":"subagent","job":{{"state":"none","cores":0}},"pr_up":null,"landed":null,"closed":null}}"#,
            wt.display()
        );
        let run = format!(
            r#"{{"run_id":"live-{ticket}","slots":1,"controller":"x","repo":"{}","clumps":[{clump}],"waivers":[],"holds":[]}}"#,
            repo.display()
        );
        std::fs::write(dir.join(format!("live-{ticket}.json")), run).unwrap();
    }

    pub fn git(&self, args: &[&str]) -> Output {
        let mut cmd = Command::new("git");
        cmd.args(args)
            .env("HOME", self.home())
            .env_remove("GIT_DIR")
            .env_remove("GIT_WORK_TREE")
            .env_remove("GIT_INDEX_FILE");
        output(&mut cmd).unwrap()
    }
    pub fn git_ok(&self, args: &[&str]) {
        let out = self.git(args);
        assert!(out.status.success(), "git {args:?}: {}", String::from_utf8_lossy(&out.stderr));
    }
    pub fn git_out(&self, args: &[&str]) -> String {
        String::from_utf8_lossy(&self.git(args).stdout).trim().to_string()
    }
    pub fn has_branch(&self, repo: &Path, b: &str) -> bool {
        self.git(&["-C", repo.to_str().unwrap(), "show-ref", "-q", "--verify", &format!("refs/heads/{b}")]).status.success()
    }
    pub fn rev(&self, repo: &Path, r: &str) -> String {
        self.git_out(&["-C", repo.to_str().unwrap(), "rev-parse", r])
    }
    pub fn worktree_add(&self, repo: &Path, args: &[&str]) {
        let mut a = vec!["-C", repo.to_str().unwrap(), "worktree", "add", "-q"];
        a.extend_from_slice(args);
        self.git_ok(&a);
    }

    fn commit_line(&self, d: &str, line: &str, msg: &str) {
        let f = Path::new(d).join("f");
        let mut body = std::fs::read_to_string(&f).unwrap_or_default();
        body.push_str(line);
        body.push('\n');
        std::fs::write(&f, body).unwrap();
        self.git_ok(&["-C", d, "commit", "-qam", msg]);
    }

    fn clone_origin(&self, rel: &str) -> PathBuf {
        let dir = self.root().join(rel);
        std::fs::create_dir_all(dir.parent().unwrap()).unwrap();
        let d = dir.to_str().unwrap();
        let origin = format!("{d}.origin.git");
        self.git_ok(&["init", "-q", "-b", "main", "--bare", &origin]);
        self.git_ok(&["clone", "-q", &origin, d]);
        self.git_ok(&["-C", d, "checkout", "-q", "-b", "main"]);
        // The lane reads only GitHub origins, so origin's URL goes through a
        // symlink named like one; fetch and push still reach the bare repo.
        let slug = rel.replace('/', "-");
        let link = self.root().join(format!("github.com/caneff/{slug}.git"));
        std::fs::create_dir_all(link.parent().unwrap()).unwrap();
        std::os::unix::fs::symlink(&origin, &link).unwrap();
        self.git_ok(&["-C", d, "remote", "set-url", "origin", link.to_str().unwrap()]);
        super::identity::fixture_identity_via(&output, &dir, self.tmp.path());
        dir
    }

    /// A scratch origin plus a clone where caneff/merged-one is
    /// squash-merged (a merged PR at its tip), caneff/merged-then-more had
    /// a PR merged then kept going, caneff/ff-merged is a real
    /// fast-forward merge, caneff/local-only was never pushed,
    /// caneff/open-one is open — and origin/main sits one commit ahead of
    /// the local main, so the fast-forward has work.
    pub fn mkfixture(&self, rel: &str) -> PathBuf {
        let dir = self.clone_origin(rel);
        let d = dir.to_str().unwrap();
        std::fs::write(dir.join("f"), "one\n").unwrap();
        self.git_ok(&["-C", d, "add", "f"]);
        self.git_ok(&["-C", d, "commit", "-qm", "one"]);
        self.git_ok(&["-C", d, "push", "-q", "-u", "origin", "main"]);
        for b in ["caneff/merged-one", "caneff/open-one"] {
            self.git_ok(&["-C", d, "checkout", "-q", "-b", b, "main"]);
            self.commit_line(d, b, b);
            self.git_ok(&["-C", d, "push", "-q", "-u", "origin", b]);
        }
        self.git_ok(&["-C", d, "checkout", "-q", "main"]);
        self.record_pr_head(&dir, "caneff/merged-one", "caneff/merged-one");
        self.git_ok(&["-C", d, "checkout", "-q", "-b", "caneff/merged-then-more", "main"]);
        self.commit_line(d, "landed", "landed via a PR");
        self.record_pr_head(&dir, "caneff/merged-then-more", "HEAD");
        self.commit_line(d, "unlanded", "kept going after the PR");
        self.git_ok(&["-C", d, "push", "-q", "-u", "origin", "caneff/merged-then-more"]);
        self.git_ok(&["-C", d, "checkout", "-q", "main"]);
        self.git_ok(&["-C", d, "checkout", "-q", "-b", "caneff/ff-merged", "main"]);
        self.commit_line(d, "ff", "ff");
        self.git_ok(&["-C", d, "push", "-q", "-u", "origin", "caneff/ff-merged"]);
        self.git_ok(&["-C", d, "checkout", "-q", "main"]);
        self.git_ok(&["-C", d, "merge", "-q", "--ff-only", "caneff/ff-merged"]);
        self.git_ok(&["-C", d, "checkout", "-q", "-b", "caneff/local-only", "main"]);
        self.commit_line(d, "local", "local");
        self.git_ok(&["-C", d, "checkout", "-q", "main"]);
        self.commit_line(d, "squashed", "squash of caneff/merged-one");
        self.git_ok(&["-C", d, "push", "-q", "origin", "main"]);
        self.git_ok(&["-C", d, "reset", "-q", "--hard", "HEAD~1"]);
        dir
    }

    /// Records the tickets merged PR `pr` closes: a bare number for one in
    /// the same repo, `<owner>/<name>#<number>` for one elsewhere. Keyed by
    /// PR number, since a branch name can carry several merged PRs and only
    /// the one matching the landing says what that landing closed.
    pub fn record_pr_closes(&self, pr: &str, tickets: &[&str]) {
        std::fs::write(self.pr_closes().join(pr), tickets.join("\n")).unwrap();
    }

    /// Records several merged PRs on one branch name, each with the rev its
    /// head was at — the branch-name-reuse fixture.
    pub fn record_pr_heads(&self, repo: &Path, branch: &str, prs: &[(&str, &str)]) {
        let lines: Vec<String> = prs.iter().map(|(n, rev)| format!("{n} {}", self.rev(repo, rev))).collect();
        std::fs::write(self.pr_heads().join(branch.replace('/', "__")), lines.join("\n")).unwrap();
    }

    pub fn record_pr_head(&self, repo: &Path, branch: &str, rev: &str) {
        std::fs::write(self.pr_heads().join(branch.replace('/', "__")), self.rev(repo, rev)).unwrap();
    }

    /// A merged `implement-<n>` branch in `repo`, for the ticket-clearing
    /// tests: pushed, its tip recorded as a merged PR's head, main left
    /// checked out.
    pub fn mk_implement_branch(&self, repo: &Path, n: &str) {
        self.mk_merged_branch(repo, &format!("implement-{n}"));
    }

    /// A merged integration branch `spec-<p>`, as the spec's own PR into main
    /// leaves it.
    pub fn mk_integration_branch(&self, repo: &Path, p: &str) {
        self.mk_merged_branch(repo, &format!("spec-{p}"));
    }

    fn mk_merged_branch(&self, repo: &Path, b: &str) {
        let d = repo.to_str().unwrap();
        let b = b.to_string();
        self.git_ok(&["-C", d, "checkout", "-q", "-b", &b, "main"]);
        self.commit_line(d, &b, &b);
        self.git_ok(&["-C", d, "push", "-q", "-u", "origin", &b]);
        self.git_ok(&["-C", d, "checkout", "-q", "main"]);
        self.record_pr_head(repo, &b, &b);
    }

    /// A slice of spec `p`, as `implement-dispatch` leaves one: `spec-<p>`
    /// pushed off main, `implement-<n>` cut from it with one commit and
    /// pushed, and `branch.implement-<n>.base` set to `spec-<p>`. Nothing
    /// is merged: each test lands it where its case needs.
    pub fn mk_slice_branch(&self, repo: &Path, n: &str, p: &str) {
        let d = repo.to_str().unwrap();
        let (spec, b) = (format!("spec-{p}"), format!("implement-{n}"));
        self.git_ok(&["-C", d, "branch", &spec, "main"]);
        self.git_ok(&["-C", d, "push", "-q", "origin", &spec]);
        self.git_ok(&["-C", d, "checkout", "-q", "-b", &b, &spec]);
        self.commit_line(d, &b, &b);
        self.git_ok(&["-C", d, "push", "-q", "-u", "origin", &b]);
        self.git_ok(&["-C", d, "checkout", "-q", "main"]);
        self.git_ok(&["-C", d, "config", &format!("branch.{b}.base"), &spec]);
    }

    /// Squash-merges `branch` into `base` on origin, and records merged PR 7
    /// at `branch`'s tip with `base` as the branch it merged into.
    pub fn squash_into(&self, repo: &Path, branch: &str, base: &str) {
        let d = repo.to_str().unwrap();
        let work = self.root().join(format!("squash-{}", branch.replace('/', "__")));
        let w = work.to_str().unwrap();
        self.git_ok(&["-C", d, "worktree", "add", "-q", "--detach", w, &format!("origin/{base}")]);
        self.git_ok(&["-C", w, "merge", "-q", "--squash", branch]);
        self.git_ok(&["-C", w, "commit", "-qm", &format!("squash of {branch} (#7)")]);
        self.git_ok(&["-C", w, "push", "-q", "origin", &format!("HEAD:{base}")]);
        self.git_ok(&["-C", d, "worktree", "remove", "--force", w]);
        let tip = self.rev(repo, branch);
        std::fs::write(self.pr_heads().join(branch.replace('/', "__")), format!("7 {tip} {base}")).unwrap();
    }

    /// caneff/trivial is merged into main, and origin/main is one commit
    /// ahead that touches flow/lane or not.
    pub fn mk_lane_repo(&self, rel: &str, touch_lane: bool) -> PathBuf {
        let dir = self.clone_origin(rel);
        let d = dir.to_str().unwrap();
        std::fs::create_dir_all(dir.join("flow/lane")).unwrap();
        std::fs::write(
            dir.join("flow/lane-install.sh"),
            "#!/usr/bin/env bash\nset -euo pipefail\nif [ -n \"${LANE_INSTALL_FAIL:-}\" ]; then\n  echo \"compile error: boom\" >&2\n  exit 1\nfi\necho ran >> \"$LANE_INSTALL_LOG\"\necho NEW > \"$LANE_INSTALLED_BIN\"\nhere=\"$(cd \"$(dirname \"${BASH_SOURCE[0]}\")\" && pwd)\"\nstate_dir=\"$HOME/.local/state/lane\"\nmkdir -p \"$state_dir\"\ngit -C \"$here/..\" rev-parse HEAD > \"$state_dir/build-sha\"\n",
        )
        .unwrap();
        std::fs::write(dir.join("flow/lane/main.rs"), "fn1\n").unwrap();
        self.git_ok(&["-C", d, "add", "-A"]);
        self.git_ok(&["-C", d, "commit", "-qm", "base"]);
        self.git_ok(&["-C", d, "checkout", "-q", "-b", "caneff/trivial", "main"]);
        std::fs::write(dir.join("trivial"), "x\n").unwrap();
        self.git_ok(&["-C", d, "add", "trivial"]);
        self.git_ok(&["-C", d, "commit", "-qam", "trivial"]);
        self.git_ok(&["-C", d, "checkout", "-q", "main"]);
        self.git_ok(&["-C", d, "merge", "-q", "--ff-only", "caneff/trivial"]);
        self.git_ok(&["-C", d, "push", "-q", "-u", "origin", "main"]);
        if touch_lane {
            std::fs::write(dir.join("flow/lane/main.rs"), "fn1\nfn2\n").unwrap();
        } else {
            std::fs::write(dir.join("unrelated"), "other\n").unwrap();
        }
        self.git_ok(&["-C", d, "add", "-A"]);
        self.git_ok(&["-C", d, "commit", "-qam", "further change"]);
        self.git_ok(&["-C", d, "push", "-q", "origin", "main"]);
        self.git_ok(&["-C", d, "reset", "-q", "--hard", "HEAD~1"]);
        dir
    }
}
