//! Running the merge-cleanup binary against a [`Cleanup`] fixture — plain,
//! piped or on a terminal — and reading what it showed.

use super::{output, spawn, which, Cleanup, Tools};
use std::path::Path;
use std::process::{Command, Output, Stdio};

impl Cleanup {
    fn command(&self, tools: Tools, args: &[&str], env: &[(&str, &str)]) -> Command {
        let dir = match tools {
            Tools::Full => "full",
            Tools::NoGh => "nogh",
            Tools::NoHerdr => "noherdr",
        };
        let mut cmd = Command::new(env!("CARGO_BIN_EXE_merge-cleanup"));
        cmd.args(args)
            .env_clear()
            .env("PATH", self.root().join(dir))
            .env("HOME", self.home())
            .env("CALL_LOG", self.call_log())
            .env("GH_PR_HEADS", self.pr_heads())
            .env("GH_PR_CLOSES", self.pr_closes())
            .env("HERDR_AGENTS", self.root().join("agents.json"))
            .env("HERDR_WORKSPACES", self.root().join("workspaces.json"));
        for (k, v) in env {
            cmd.env(k, v);
        }
        cmd
    }

    pub fn mc(&self, tools: Tools, args: &[&str], env: &[(&str, &str)]) -> Run {
        let out = output(&mut self.command(tools, args, env)).unwrap();
        Run::from(out)
    }

    /// The same, from `cwd` — what a run started inside a workspace, rather
    /// than pointed at a repo with --repo, sees.
    pub fn mc_in(&self, tools: Tools, cwd: &Path, args: &[&str], env: &[(&str, &str)]) -> Run {
        let out = output(self.command(tools, args, env).current_dir(cwd)).unwrap();
        Run::from(out)
    }

    /// Runs merge-cleanup with its stdout read one line then closed, the way
    /// `| head -n1` or quitting `less` early leaves it — the broken-pipe
    /// case. Returns the exit code (`None` if killed by a signal) and
    /// stderr.
    pub fn mc_broken_pipe(&self, tools: Tools, args: &[&str]) -> (Option<i32>, String) {
        use std::io::Read;
        let mut child =
            spawn(self.command(tools, args, &[]).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped())).unwrap();
        let mut stdout = child.stdout.take().unwrap();
        let mut byte = [0u8; 1];
        while stdout.read(&mut byte).unwrap() != 0 && byte[0] != b'\n' {}
        drop(stdout);
        let mut stderr = String::new();
        child.stderr.take().unwrap().read_to_string(&mut stderr).unwrap();
        let status = child.wait().unwrap();
        (status.code(), stderr)
    }

    pub fn mc_piped(&self, tools: Tools, args: &[&str], input: &str) -> Run {
        use std::io::Write;
        let mut child =
            spawn(self.command(tools, args, &[]).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped())).unwrap();
        child.stdin.take().unwrap().write_all(input.as_bytes()).unwrap();
        Run::from(child.wait_with_output().unwrap())
    }
}

/// A run whose stdin is a real terminal (a pty from util-linux `script`),
/// with stdout piped through `cat` into a file — the `| tee` / `| less`
/// shape.
pub struct TtyRun {
    pub ok: bool,
    /// What the terminal showed: stderr, and the typed answer's echo.
    pub terminal: String,
    pub stdout: String,
}

impl Cleanup {
    pub fn mc_tty(&self, tools: Tools, args: &[&str], typed: &str) -> TtyRun {
        let cmd = self.command(tools, args, &[]);
        let quote = |s: &str| format!("'{}'", s.replace('\'', "'\\''"));
        let mut line = String::from("set -o pipefail; env -i");
        for (k, v) in cmd.get_envs() {
            line.push_str(&format!(" {}={}", k.to_string_lossy(), quote(&v.unwrap_or_default().to_string_lossy())));
        }
        line.push(' ');
        line.push_str(&quote(&cmd.get_program().to_string_lossy()));
        for a in cmd.get_args() {
            line.push(' ');
            line.push_str(&quote(&a.to_string_lossy()));
        }
        let piped = self.root().join("tty-stdout.txt");
        line.push_str(&format!(" | cat > {}", quote(&piped.display().to_string())));
        let out = self.tty_command(&line, typed);
        TtyRun {
            ok: out.status.success(),
            terminal: String::from_utf8_lossy(&out.stdout).replace('\r', ""),
            stdout: std::fs::read_to_string(&piped).unwrap_or_default(),
        }
    }

    fn tty_command(&self, line: &str, typed: &str) -> Output {
        use std::io::Write;
        let mut child = spawn(
            Command::new("script")
                .args(["-qec", line, "/dev/null"])
                .env("SHELL", which("bash"))
                .stdin(Stdio::piped())
                .stdout(Stdio::piped())
                .stderr(Stdio::piped()),
        )
        .unwrap();
        // The answer arrives after the prompt is up, as a person's would.
        std::thread::sleep(std::time::Duration::from_millis(1500));
        child.stdin.take().unwrap().write_all(typed.as_bytes()).unwrap();
        child.wait_with_output().unwrap()
    }
}

pub struct Run {
    pub ok: bool,
    pub stdout: String,
    pub stderr: String,
}

impl Run {
    fn from(out: Output) -> Self {
        Run {
            ok: out.status.success(),
            stdout: String::from_utf8_lossy(&out.stdout).into_owned(),
            stderr: String::from_utf8_lossy(&out.stderr).into_owned(),
        }
    }
    /// stdout then stderr, as `2>&1` would show them.
    pub fn text(&self) -> String {
        format!("{}{}", self.stdout, self.stderr)
    }
    pub fn has(&self, s: &str) -> bool {
        self.text().contains(s)
    }
    /// The indented lines under the "stale, not removed:" header.
    pub fn stale(&self) -> Vec<String> {
        let mut out = Vec::new();
        let mut on = false;
        for l in self.stdout.lines() {
            if l.starts_with("stale, not removed:") {
                on = true;
            } else if on && l.starts_with("  ") {
                out.push(l.trim_start().to_string());
            } else {
                on = false;
            }
        }
        out
    }
    pub fn line_of(&self, s: &str) -> Option<usize> {
        self.stdout.lines().position(|l| l.contains(s))
    }
}
