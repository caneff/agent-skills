//! Shared test support. This file is the implement-dispatch fixture: a
//! scratch origin plus a clone under a temp dir, and the fake `gh`/`herdr`
//! from `lane-fake` on a scratch PATH. `cleanup` is the merge-cleanup fixture.
#![allow(dead_code)]

pub mod cleanup;
pub mod identity;

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};

pub fn bin_path() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_implement-dispatch"))
}
fn fake_path() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_lane-fake"))
}

/// The real `git` binary's absolute path, resolved from the harness's
/// unmodified PATH: `Fixture::path_env` prepends the fake dir, so the `git`
/// role in `lane-fake` cannot resolve "git" by name without re-entering
/// itself.
fn real_git_path() -> PathBuf {
    let path = std::env::var("PATH").unwrap_or_default();
    std::env::split_paths(&path)
        .map(|dir| dir.join("git"))
        .find(|p| p.is_file())
        .expect("git not found on PATH")
}

pub struct Fixture {
    pub tmp: tempfile::TempDir,
}

impl Fixture {
    pub fn new() -> Self {
        let tmp = tempfile::tempdir().unwrap();
        std::fs::create_dir_all(tmp.path().join("home")).unwrap();
        std::fs::create_dir_all(tmp.path().join("bin")).unwrap();
        let fake = fake_path();
        std::os::unix::fs::symlink(&fake, tmp.path().join("bin/gh")).unwrap();
        // The one agent counter (`agents.py live`): `live.out` holds its
        // count (default 1); `live.fail` makes it fail, as an unreadable
        // `ps` or herdr does.
        let counter = tmp.path().join("home/.agents/skills/implement-spec/agents.py");
        std::fs::create_dir_all(counter.parent().unwrap()).unwrap();
        let root = tmp.path().display();
        std::fs::write(
            &counter,
            format!("import os, sys\nif os.path.exists('{root}/live.fail'):\n    print('herdr agent list failed', file=sys.stderr)\n    sys.exit(1)\nprint(open('{root}/live.out').read().strip() if os.path.exists('{root}/live.out') else 1)\n"),
        )
        .unwrap();
        // `git` itself is NOT faked here: every other test file that builds
        // its own Command from `path_env()` never sets REAL_GIT, and a shadowed
        // "git" with nothing to delegate to recurses into itself. Only
        // `dispatch_with_git_hang` below adds it, on a PATH of its own —
        // `real_git_path` is resolved there too (#849 standards gate, S6),
        // not here, since no other method needs it.
        Fixture { tmp }
    }

    pub fn home(&self) -> PathBuf {
        self.tmp.path().join("home")
    }
    pub fn call_log(&self) -> PathBuf {
        self.tmp.path().join("calls.log")
    }
    /// Fresh ~/.claude.json with one other project, and an empty call log.
    pub fn reset_home(&self, onboarding: bool) {
        std::fs::write(
            self.home().join(".claude.json"),
            format!(r#"{{"hasCompletedOnboarding":{onboarding},"projects":{{"/elsewhere":{{"hasTrustDialogAccepted":false}}}}}}"#),
        )
        .unwrap();
        std::fs::write(&self.call_log(), "").unwrap();
    }

    /// A scratch origin under github.com/caneff/<name>.git plus a clone whose
    /// local HEAD lags one commit behind origin/<branch> and has no
    /// origin/HEAD — the base must be origin/<default>, not local HEAD.
    pub fn mkfixture(&self, name: &str, branch: &str) -> PathBuf {
        let origin = self.tmp.path().join("github.com/caneff").join(format!("{name}.git"));
        std::fs::create_dir_all(origin.parent().unwrap()).unwrap();
        run_ok("git", &["init", "-q", "-b", branch, "--bare", origin.to_str().unwrap()], None);
        let dir = self.tmp.path().join(name);
        run_ok("git", &["clone", "-q", origin.to_str().unwrap(), dir.to_str().unwrap()], None);
        run_ok("git", &["-C", dir.to_str().unwrap(), "checkout", "-q", "-b", branch], None);
        identity::fixture_identity(&dir, self.tmp.path());
        std::fs::write(dir.join("f"), "one\n").unwrap();
        run_ok("git", &["-C", dir.to_str().unwrap(), "add", "f"], None);
        run_ok("git", &["-C", dir.to_str().unwrap(), "commit", "-qm", "one"], None);
        std::fs::write(dir.join("f"), "one\ntwo\n").unwrap();
        run_ok("git", &["-C", dir.to_str().unwrap(), "commit", "-qam", "two"], None);
        run_ok("git", &["-C", dir.to_str().unwrap(), "push", "-q", "-u", "origin", branch], None);
        run_ok("git", &["-C", dir.to_str().unwrap(), "reset", "-q", "--hard", "HEAD~1"], None);
        dir
    }

    /// What a worktree's Node install needs (#1624): the real shared
    /// `common/` linked where the lane looks for it, and an `npm` stub on
    /// the fake PATH that logs its call to `$NPM_LOG` and makes
    /// `node_modules` in its cwd (or prints a line and fails when
    /// `$NPM_RED` is set). Returns the log's path.
    pub fn stub_npm(&self) -> PathBuf {
        let skills = self.home().join(".agents/skills");
        std::fs::create_dir_all(&skills).unwrap();
        std::os::unix::fs::symlink(concat!(env!("CARGO_MANIFEST_DIR"), "/../../common"), skills.join("common")).unwrap();
        let npm = self.tmp.path().join("bin/npm");
        std::fs::write(
            &npm,
            "#!/bin/sh\necho \"npm $* in $(pwd)\" >> \"$NPM_LOG\"\ntest -n \"$NPM_RED\" && { echo 'npm ERR! registry unreachable'; exit 1; }\nmkdir node_modules\n",
        )
        .unwrap();
        std::fs::set_permissions(&npm, std::os::unix::fs::PermissionsExt::from_mode(0o755)).unwrap();
        self.tmp.path().join("npm.log")
    }

    /// Commits `package-lock.json` to the fixture's origin branch, so a
    /// worktree cut from `origin/<branch>` has one at its root.
    pub fn push_lockfile(&self, repo: &Path, branch: &str) {
        let dir = repo.to_str().unwrap();
        // The clone lags origin by one commit, so the lockfile goes on
        // origin's tip from a detached head, and the clone returns to its
        // own branch untouched.
        run_ok("git", &["-C", dir, "checkout", "-q", "--detach", &format!("origin/{branch}")], None);
        std::fs::write(repo.join("package-lock.json"), "{}\n").unwrap();
        run_ok("git", &["-C", dir, "add", "package-lock.json"], None);
        run_ok("git", &["-C", dir, "commit", "-qm", "lock"], None);
        run_ok("git", &["-C", dir, "push", "-q", "origin", &format!("HEAD:{branch}")], None);
        run_ok("git", &["-C", dir, "checkout", "-q", branch], None);
    }

    pub fn path_env(&self) -> String {
        let real = std::env::var("PATH").unwrap_or_default();
        format!("{}:{}", self.tmp.path().join("bin").display(), real)
    }

    /// A plain dispatch of the tests below names only `--repo` and its
    /// tickets; the one mode the binary has (`--subagent`, which needs a run
    /// file) is added here, and run file `run-1` is seeded when none exists.
    /// Anything that names its own mode (`--subagent`, `--spec`,
    /// `--await-slot`, `--help`) or its own `--run` goes through untouched.
    fn mode_args(&self, args: &[&str]) -> Vec<String> {
        let own = args.iter().any(|a| matches!(*a, "--subagent" | "--spec" | "--await-slot" | "--branch-only" | "--help" | "-h"));
        let mut out: Vec<String> = args.iter().map(|a| a.to_string()).collect();
        if !own {
            out.insert(0, "--subagent".into());
            if !args.contains(&"--run") {
                let dir = self.home().join(".cache/spec-run");
                std::fs::create_dir_all(&dir).unwrap();
                let file = dir.join("run-1.json");
                if !file.exists() {
                    std::fs::write(file, "{}").unwrap();
                }
                out.splice(1..1, ["--run".to_string(), "run-1".to_string()]);
            }
        }
        out
    }

    /// `dispatch`, then what the dispatching session does next: the worker's
    /// workspace and branch `implement-<n>` for the lowest ticket named, made
    /// off origin/main under `<repo>/.claude/worktrees/` (the subagent's own
    /// worktree is `agent-<id>`; where it sits does not matter to the guard
    /// tests that commit in it).
    pub fn dispatch_in_worktree(&self, args: &[&str], scenario: &[(&str, &str)]) -> Output {
        let out = self.dispatch(args, scenario);
        if out.status.success() {
            let repo = args.iter().position(|a| *a == "--repo").map(|i| args[i + 1]).unwrap();
            let n = args.iter().filter(|a| a.chars().all(|c| c.is_ascii_digit()) && !a.is_empty()).min_by_key(|a| a.parse::<u64>().unwrap()).unwrap();
            let wt = Path::new(repo).join(".claude/worktrees").join(format!("implement-{n}"));
            run_ok("git", &["-C", repo, "worktree", "add", "-q", "-b", &format!("implement-{n}"), wt.to_str().unwrap(), "origin/main"], None);
        }
        out
    }

    pub fn dispatch(&self, args: &[&str], scenario: &[(&str, &str)]) -> Output {
        let mut cmd = Command::new(bin_path());
        cmd.args(self.mode_args(args));
        cmd.env_clear();
        cmd.env("PATH", self.path_env());
        cmd.env("HOME", self.home());
        cmd.env("CALL_LOG", self.call_log());
        for (k, v) in scenario {
            cmd.env(k, v);
        }
        cmd.output().unwrap()
    }

    /// `dispatch`, with `git` itself faked: a passthrough proxy to the real
    /// binary (`real_git_path`) placed on its own PATH entry ahead of
    /// `path_env()`'s, except that a call whose args contain `hang` never
    /// returns — standing in for a hung `git` subprocess so a test can prove
    /// an OS-level bound actually fires rather than assuming it. Kept off
    /// the plain `dispatch`'s PATH entirely: every other test's `git` calls
    /// hit the real binary directly, exactly as before this method existed.
    pub fn dispatch_with_git_hang(&self, args: &[&str], scenario: &[(&str, &str)], hang: &str) -> Output {
        let git_bin = self.tmp.path().join("git-bin");
        std::fs::create_dir_all(&git_bin).unwrap();
        std::os::unix::fs::symlink(fake_path(), git_bin.join("git")).unwrap();
        let mut cmd = Command::new(bin_path());
        cmd.args(self.mode_args(args));
        cmd.env_clear();
        cmd.env("PATH", format!("{}:{}", git_bin.display(), self.path_env()));
        cmd.env("HOME", self.home());
        cmd.env("CALL_LOG", self.call_log());
        cmd.env("REAL_GIT", real_git_path());
        cmd.env("GIT_HANG", hang);
        for (k, v) in scenario {
            cmd.env(k, v);
        }
        cmd.output().unwrap()
    }

    pub fn calls(&self) -> String {
        std::fs::read_to_string(self.call_log()).unwrap_or_default()
    }

    /// Runs implement-dispatch with its stdout closed before the process
    /// gets to write anything — the limit of `| head -n1` closing early.
    /// Dropping the read end right after spawn reliably beats dispatch's first
    /// `println!`: all its real work (git, the fake gh/herdr) happens before
    /// it. Returns the exit code (`None` if killed by a signal) and stderr.
    pub fn dispatch_broken_pipe(&self, args: &[&str], scenario: &[(&str, &str)]) -> (Option<i32>, String) {
        use std::io::Read;
        let mut cmd = Command::new(bin_path());
        cmd.args(self.mode_args(args));
        cmd.env_clear();
        cmd.env("PATH", self.path_env());
        cmd.env("HOME", self.home());
        cmd.env("CALL_LOG", self.call_log());
        for (k, v) in scenario {
            cmd.env(k, v);
        }
        let mut child = cmd
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::piped())
            .stderr(std::process::Stdio::piped())
            .spawn()
            .unwrap();
        drop(child.stdout.take().unwrap());
        let mut stderr = String::new();
        child.stderr.take().unwrap().read_to_string(&mut stderr).unwrap();
        let status = child.wait().unwrap();
        (status.code(), stderr)
    }

}

fn run_ok(program: &str, args: &[&str], cwd: Option<&Path>) {
    let mut cmd = Command::new(program);
    cmd.args(args);
    if let Some(c) = cwd {
        cmd.current_dir(c);
    }
    let status = cmd.status().unwrap();
    assert!(status.success(), "{program} {:?} failed", args);
}

/// A binary's stdout alone, trimmed: what a test compares a printed answer
/// against.
pub fn stdout(out: &Output) -> String {
    String::from_utf8_lossy(&out.stdout).trim().to_string()
}

pub fn out_text(out: &Output) -> String {
    let mut s = String::from_utf8_lossy(&out.stdout).into_owned();
    s.push_str(&String::from_utf8_lossy(&out.stderr));
    s
}

pub fn default_scenario() -> Vec<(&'static str, &'static str)> {
    vec![("GH_STATE", "OPEN"), ("GH_LABELS", "enhancement,ready-for-agent"), ("HERDR_RUNNING", "true"), ("GH_SUBISSUES", "1")]
}

pub fn with<'a>(base: &[(&'a str, &'a str)], extra: &[(&'a str, &'a str)]) -> Vec<(&'a str, &'a str)> {
    let mut m: HashMap<&str, &str> = base.iter().cloned().collect();
    for (k, v) in extra {
        m.insert(k, v);
    }
    m.into_iter().collect()
}
