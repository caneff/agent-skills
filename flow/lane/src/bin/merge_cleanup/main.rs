//! The tail the controller runs after squash-merging a worker's PR: tear
//! the workspace down, delete the branch local and remote, fast-forward the
//! primary checkout. The contract is the `--help` text, `help.txt`.

mod args;
mod branch;
mod claims;
mod keep;
mod merged;
mod occupancy;
mod reap;
mod runs;
mod sweep;
mod tidy;

use lane::git_origin::{default_branch, origin_slug};
use lane::herdr::{self, Agent};
use lane::runner::{on_path, quiet_code_bounded, quiet_ok, quiet_stderr_ok, quiet_stdout, status_bounded};
use lane::sessions::{self, in_tree};
use lane::worktree::{self, Worktrees};
use lane::worktree_files::{CACHE_DIRS, DirtyKind, WorktreeFiles, collapse_nested_worktrees, first_names, names_shown};
use lane::{safe_print, safe_println};
use std::env;
use std::io::IsTerminal;
use std::path::Path;
use std::process::ExitCode;
use std::time::Duration;
use args::*;
use branch::*;
use keep::*;
use merged::*;
use tidy::*;

fn die(msg: impl AsRef<str>) -> ExitCode {
    eprintln!("merge-cleanup: {}", msg.as_ref());
    ExitCode::FAILURE
}

/// `--quiet`: set once in `main`, read by `skip`, which the free functions
/// call as well as `Cleanup`.
static QUIET: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

fn quiet() -> bool {
    QUIET.load(std::sync::atomic::Ordering::Relaxed)
}

fn skip(what: &str, why: &str) {
    if !quiet() {
        safe_println!("skipped {what} ({why})");
    }
}

fn head_of(path: &str) -> Option<String> {
    quiet_stdout("git", &["-C", path, "rev-parse", "--abbrev-ref", "HEAD"])
}

struct Cleanup {
    dry: bool,
    force: bool,
    discard: bool,
    /// `--unlock-agent`: the subagent whose worktree lock this run may lift.
    unlock_agent: Option<String>,
    keep_e2e: bool,
    home: String,
    /// Worktrees this run passed the guard for, dry runs included.
    removal_targets: Vec<String>,
    /// Worktrees this run removed; their herdr workspaces close at exit.
    removed_worktrees: Vec<String>,
    /// Set by `clear_ticket_if_closed` when its `gh issue edit` fails,
    /// after the git cleanup it ran alongside already succeeded. Kept
    /// separate from `cleanup_branch`'s own bool, which callers read as
    /// "the branch and worktree are gone" — folding this into it made a
    /// fully cleaned branch look like a survivor, both in the sweep table
    /// and in the single-branch `report_stale` gate. `cleanup_branch` resets
    /// this itself at the start of every call, so a caller doing more than
    /// one branch reads it right after each call with no reset of its own.
    /// Step 8 sets it too when the worker's run-file clump cannot be settled
    /// (a claim the run file holds), and says so on stderr naming the clump;
    /// its own flag would need the sweep's table to read it (#2583).
    claim_clear_failed: bool,
    /// Same shape as `claim_clear_failed`, for a denied or failed `git push
    /// origin --delete`. The local branch and worktree are still gone by
    /// the time this can be true, so it does not make `cleanup_branch`
    /// return false either — it only fails the exit code and, via
    /// `clear_ticket_if_closed`'s wording, stops that function from calling
    /// git cleanup complete when it wasn't.
    remote_delete_failed: bool,
}

impl Cleanup {
    /// On a dry run, say what would run; otherwise announce it and run it
    /// with its output passed through.
    fn step(&self, what: &str, program: &str, args: &[&str]) -> bool {
        if self.dry {
            safe_println!("would {what}: {program} {}", args.join(" "));
            return true;
        }
        safe_println!("{what}");
        run_status(program, args)
    }

    /// `step` for bookkeeping nobody acts on — pruning, the fast-forward:
    /// under `--quiet` it runs without a word.
    fn chatter_step(&self, what: &str, program: &str, args: &[&str]) -> bool {
        if quiet() && !self.dry {
            return run_status(program, args);
        }
        self.step(what, program, args)
    }
}

/// `var` in milliseconds, or `default_ms` when it is unset or not a number:
/// a run's time bounds, which a test shortens through the variable.
fn env_ms_or(var: &str, default_ms: u64) -> Duration {
    Duration::from_millis(env::var(var).ok().and_then(|v| v.parse().ok()).unwrap_or(default_ms))
}

/// This process's working directory, symlinks resolved. Empty when there is
/// none to read — a cwd that has itself been deleted — which `in_tree` then
/// matches nothing against.
fn cwd_path() -> String {
    env::current_dir().and_then(|p| p.canonicalize()).map(|p| p.display().to_string()).unwrap_or_default()
}

/// A path with its symlinks resolved, or as given when it cannot be. Both
/// sides of the cwd comparison go through this: git reports a worktree by
/// the path it was added under, which a repo reached through a symlink
/// spells differently from the cwd's resolved form.
fn resolved(p: &str) -> String {
    resolved_under(p).unwrap_or_else(|| p.to_string())
}

/// A path resolved for a containment test: symlinks followed, and a
/// directory that is already gone resolved through its parent — git still
/// registers a workspace whose folder was deleted, and that one is still a
/// candidate. `None` when not even the parent resolves, which is a path
/// this run cannot prove is inside anything.
fn resolved_under(p: &str) -> Option<String> {
    if let Ok(r) = std::fs::canonicalize(p) {
        return Some(r.display().to_string());
    }
    let path = Path::new(p);
    let parent = std::fs::canonicalize(path.parent()?).ok()?;
    Some(parent.join(path.file_name()?).display().to_string())
}

fn agy_worktrees_root(home: &str) -> String {
    format!("{home}/.gemini/antigravity-cli/worktrees")
}

fn main() -> ExitCode {
    let a = match parse_args(env::args().skip(1)) {
        Parsed::Help => {
            safe_print!("{}", help_text());
            return ExitCode::SUCCESS;
        }
        Parsed::Err(e) => return die(e),
        Parsed::Args(a) => a,
    };
    QUIET.store(a.quiet, std::sync::atomic::Ordering::Relaxed);
    let mut c = Cleanup {
        dry: a.dry,
        force: a.force,
        discard: a.discard,
        keep_e2e: a.keep_e2e,
        unlock_agent: a.unlock_agent.clone(),
        home: env::var("HOME").unwrap_or_default(),
        removal_targets: Vec::new(),
        removed_worktrees: Vec::new(),
        claim_clear_failed: false,
        remote_delete_failed: false,
    };

    if a.sweep {
        // One reach per run: --sweep walks every repo under a root, --reap
        // one repo's own workspaces, and a line asking for both has not said
        // which.
        if a.reap {
            return die("--reap and --sweep are different forms");
        }
        if !a.branch.is_empty() || !a.pr.is_empty() {
            return die("--sweep takes no branch or PR");
        }
        if a.discard {
            return die("--discard takes one branch, not --sweep");
        }
        if a.keep_e2e {
            return die("--keep-e2e-artifacts takes one branch, not --sweep");
        }
        if a.unlock_agent.is_some() {
            return die("--unlock-agent takes one branch, not --sweep");
        }
        let root = if a.root.is_empty() { format!("{}/src", c.home) } else { a.root.clone() };
        if !Path::new(&root).is_dir() {
            return die(format!("no such root: {root}"));
        }
        return c.sweep(&root, a.yes);
    }

    let repo = if a.repo.is_empty() { env::current_dir().map(|p| p.display().to_string()).unwrap_or_default() } else { a.repo.clone() };
    if !quiet_ok("git", &["-C", &repo, "rev-parse", "--git-dir"]) {
        return die(format!("not a git repo: {repo}"));
    }

    if a.reap {
        if !a.branch.is_empty() || !a.pr.is_empty() {
            return die("--reap takes no branch or PR");
        }
        // The reaper has no override and never gains one: these two are the
        // ways the single-branch form skips a guard, and a run that acts on
        // workspaces nobody named must not be able to reach either.
        if a.discard {
            return die("--discard takes one branch, not --reap");
        }
        if a.keep_e2e {
            return die("--keep-e2e-artifacts takes one branch, not --reap");
        }
        if a.unlock_agent.is_some() {
            return die("--unlock-agent takes one branch, not --reap");
        }
        if a.force {
            return die("--force takes one branch, not --reap");
        }
        // --root is --sweep's reach. Silently ignored here, it would read as
        // a reaper pointed somewhere it never looks.
        if !a.root.is_empty() {
            return die("--root takes --sweep, not --reap");
        }
        return c.reap(&repo, a.yes);
    }

    let mut branch = a.branch.clone();
    if branch.is_empty() && !a.pr.is_empty() {
        let Some(slug) = origin_slug(Path::new(&repo)) else {
            return die(format!("no origin remote in {repo}"));
        };
        let pr = &a.pr;
        let out = std::process::Command::new("gh")
            .args(["pr", "view", pr, "--repo", &slug, "--json", "headRefName", "-q", ".headRefName"])
            .stderr(std::process::Stdio::inherit())
            .output();
        match out {
            Ok(o) if o.status.success() => branch = String::from_utf8_lossy(&o.stdout).trim_end_matches('\n').to_string(),
            _ => return die(format!("could not read PR #{pr}")),
        }
        if branch.is_empty() {
            return die(format!("PR #{pr} has no head branch"));
        }
        if !quiet() {
            safe_println!("PR #{pr} is {branch}");
        }
    }
    if branch.is_empty() {
        return die("name a branch, a PR number or URL, or pass --sweep");
    }
    // The one listing this cleanup reads: the dry run's blockers and every
    // step after them ask it, rather than each listing for itself.
    let listing = worktree::list(&repo);
    if a.dry {
        c.report_blockers(&repo, listing.as_ref(), &branch);
    }
    let ok = match &listing {
        Ok(listing) => c.cleanup_branch(&repo, &branch, listing),
        // A listing git cannot produce stops the run: with no primary to
        // anchor on, nothing knows which checkout holds what.
        Err(e) => {
            eprintln!("merge-cleanup: {e}");
            false
        }
    };
    if let (true, Ok(listing)) = (ok, &listing) {
        // report_stale is about this repo's other worktrees, not whether
        // the ticket's claim or its remote branch got cleared — it still
        // runs when git cleanup succeeded, even if claim_clear_failed or
        // remote_delete_failed will fail the exit.
        c.report_stale(&[(&repo, listing)]);
    }
    c.close_removed_herdr_workspaces();
    if ok && !c.claim_clear_failed && !c.remote_delete_failed { ExitCode::SUCCESS } else { ExitCode::FAILURE }
}
