//! A command runner that reports a failed command's output, standing in for
//! the bash idiom `out=$(cmd 2>&1) || fail "$what" "$out"`. stdout and stderr
//! are captured separately (no pty) and concatenated stdout-then-stderr: every
//! caller here writes to exactly one of the two on any given run, so order
//! never matters in practice.
//! The runs with no bound are here; `bounded` kills a child past its
//! timeout, and `query` reads an answer from such a run.

mod bounded;
mod query;

use std::path::Path;
use std::process::{Command, Stdio};

pub use bounded::{run_in_timeout, run_timeout};
pub use query::{
    quiet_code_bounded, quiet_ok_bounded, quiet_ok_timeout, quiet_stdout_bounded, quiet_stdout_timeout, status_bounded,
    stdout_bounded,
};

/// `var` in milliseconds, or `default_ms` when it is unset or not a number:
/// a run's time bounds, which a test shortens through the variable.
pub fn env_ms_or(var: &str, default_ms: u64) -> std::time::Duration {
    std::time::Duration::from_millis(std::env::var(var).ok().and_then(|v| v.parse().ok()).unwrap_or(default_ms))
}

pub struct CommandOutput {
    pub success: bool,
    pub combined: String,
}

pub fn run(program: &str, args: &[&str]) -> std::io::Result<CommandOutput> {
    run_in(None, program, args)
}

pub fn run_in(dir: Option<&Path>, program: &str, args: &[&str]) -> std::io::Result<CommandOutput> {
    let out = command_in(dir, program, args).output()?;
    Ok(CommandOutput { success: out.status.success(), combined: combine(&out.stdout, &out.stderr) })
}

/// The variables git reads ahead of any `-C` or path argument; the same list
/// as `common/shellcmd.py` `GIT_REDIRECT_VARS`; change both together.
pub const GIT_REDIRECT_VARS: [&str; 6] =
    ["GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"];

/// A `Command` for `program` with the git-redirecting variables removed, so a
/// caller's `GIT_DIR` cannot point the child at another repo. Every git or gh child the
/// helpers here spawn starts here.
pub fn command(program: &str) -> Command {
    let mut cmd = Command::new(program);
    for v in GIT_REDIRECT_VARS {
        cmd.env_remove(v);
    }
    cmd
}

/// The one command [`run_in`] and [`run_in_timeout`] both run: `program`
/// with `args`, stdin closed, in `dir` when one is given.
fn command_in(dir: Option<&Path>, program: &str, args: &[&str]) -> Command {
    let mut cmd = command(program);
    cmd.args(args).stdin(Stdio::null());
    if let Some(d) = dir {
        cmd.current_dir(d);
    }
    cmd
}

/// stdout then stderr, trailing newlines trimmed: the `combined` both
/// runners report.
fn combine(stdout: &[u8], stderr: &[u8]) -> String {
    let mut combined = String::from_utf8_lossy(stdout).into_owned();
    combined.push_str(&String::from_utf8_lossy(stderr));
    trim_trailing_newlines(&mut combined);
    combined
}

fn trim_trailing_newlines(s: &mut String) {
    // Strip trailing newlines the way shell `$(...)` does, so callers that
    // parse or compare the captured text see the same string.
    while s.ends_with('\n') {
        s.pop();
    }
}

/// stdout only, discarded on failure, trailing newlines stripped. For calls
/// that ignore stderr and treat the result as absent on a nonzero exit.
pub fn quiet_stdout(program: &str, args: &[&str]) -> Option<String> {
    let out = command(program).args(args).stdin(Stdio::null()).stderr(Stdio::null()).output().ok()?;
    if !out.status.success() {
        return None;
    }
    let mut s = String::from_utf8_lossy(&out.stdout).into_owned();
    trim_trailing_newlines(&mut s);
    Some(s)
}

/// Only whether it succeeded, with stdout and stderr discarded: for
/// existence-style checks such as `git show-ref -q --verify ...`.
pub fn quiet_ok(program: &str, args: &[&str]) -> bool {
    command(program)
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

/// `command -v <name>`: an executable file of that name on PATH.
pub fn on_path(name: &str) -> bool {
    use std::os::unix::fs::PermissionsExt;
    let Some(path) = std::env::var_os("PATH") else { return false };
    std::env::split_paths(&path).any(|dir| {
        std::fs::metadata(dir.join(name)).map(|m| m.is_file() && m.permissions().mode() & 0o111 != 0).unwrap_or(false)
    })
}

/// Stdout and stderr passed through to this process's own, for the steps
/// whose git output the operator should see. A command that cannot be
/// spawned counts as failed.
pub fn status(program: &str, args: &[&str]) -> bool {
    command(program).args(args).status().map(|s| s.success()).unwrap_or(false)
}

/// Only whether it succeeded: stdout passed through, stderr discarded.
pub fn quiet_stderr_ok(program: &str, args: &[&str]) -> bool {
    command(program).args(args).stderr(Stdio::null()).status().map(|s| s.success()).unwrap_or(false)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_shared_command_builder_scrubs_too() {
        let cmd = command_in(None, "git", &[]);
        for v in GIT_REDIRECT_VARS {
            assert_eq!(cmd.get_envs().find(|(k, _)| *k == v), Some((std::ffi::OsStr::new(v), None)), "{v}");
        }
    }

    #[test]
    fn command_scrubs_every_git_redirect_variable() {
        let cmd = command("git");
        for v in GIT_REDIRECT_VARS {
            let entry = cmd.get_envs().find(|(k, _)| *k == v);
            assert_eq!(entry, Some((std::ffi::OsStr::new(v), None)), "{v} is not removed");
        }
    }

    #[test]
    fn captures_stdout_on_success() {
        let out = run("printf", &["%s", "hello"]).unwrap();
        assert!(out.success);
        assert_eq!(out.combined, "hello");
    }

    #[test]
    fn captures_stderr_on_failure() {
        let out = run("sh", &["-c", "echo boom >&2; exit 1"]).unwrap();
        assert!(!out.success);
        assert_eq!(out.combined.trim(), "boom");
    }
}
