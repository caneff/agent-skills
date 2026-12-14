//! A test-only fake standing in for `gh` and `herdr`, invoked through PATH
//! entries named `gh` and `herdr` that point at this same binary — it picks
//! its role from argv[0]. Every call is appended to `$CALL_LOG` (when set)
//! as `<role> <args...>`, then checked against a typed allowlist of real
//! subcommands (from `gh --help` and herdr 0.9.0's `--help`) before any
//! scenario logic runs: a subcommand missing from that list is refused,
//! the lesson of a stub that accepted `herdr agent stop`, which does not
//! exist, hid a command that fails on the real machine. Scenario behavior
//! is driven by env vars, matching the bash stubs it replaces: GH_STATE,
//! GH_LABELS, HERDR_RUNNING, HERDR_NO_ROOT_PANE, HERDR_AGENT_TAKEN,
//! HERDR_STALL for implement-dispatch; GH_PR_HEADS, HERDR_AGENTS,
//! HERDR_WORKSPACES, HERDR_LIST_FAIL (only `agent list` fails), HERDR_FAIL, HERDR_PANE_CLOSE_FAIL, GH_ASSIGNEES,
//! GH_ISSUE_EDIT_FAIL, GH_PR_CLOSES, GH_PR_CLOSES_FAIL for merge-cleanup;
//! GH_PR_STATUS for controller-restore's `--json number,state` PR lookup;
//! GH_SUBISSUES_<n>, GH_PARENT_<n>, GH_NEEDS_INFO_LIST(_FAIL) and the `git`
//! role's GIT_BEFORE_PUSH for a spec's integration branch. A third role, `git`, is a passthrough proxy
//! to the real binary (`REAL_GIT`, an absolute path) rather than a
//! scenario stub, since replicating real git is not this fake's job;
//! `GIT_HANG`/`GH_HANG` make it or `gh` hang forever on a call whose args
//! contain the given substring, standing in for a hung subprocess so a
//! test can prove an OS-level bound actually fires. Never installed — see
//! install.sh.

mod allow;
mod barrier;
mod gh;
mod gh_pr;
mod herdr;
mod proc;

use std::env;
use std::fs::OpenOptions;
use std::io::Write;
use std::path::Path;
use std::process::ExitCode;

use allow::{gh_allowed, herdr_allowed};
use gh::run_gh;
use herdr::run_herdr;
use proc::run_git;

fn role_of(arg0: &str) -> String {
    Path::new(arg0).file_name().and_then(|f| f.to_str()).unwrap_or(arg0).to_string()
}

fn log(role: &str, args: &[String]) {
    let Ok(path) = env::var("CALL_LOG") else { return };
    let line = if args.is_empty() { role.to_string() } else { format!("{role} {}", args.join(" ")) };
    if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(path) {
        let _ = writeln!(f, "{line}");
    }
}

fn env_flag(name: &str) -> bool {
    env::var(name).is_ok_and(|v| !v.is_empty())
}

fn main() -> ExitCode {
    let mut argv = env::args();
    let arg0 = argv.next().unwrap_or_default();
    let args: Vec<String> = argv.collect();
    let role = role_of(&arg0);
    log(&role, &args);

    let allowed = match role.as_str() {
        "gh" => gh_allowed(&args),
        "herdr" => herdr_allowed(&args),
        // A passthrough proxy to the real git (the hang tests use it): its
        // subcommand surface is git's own, not ours to allowlist.
        "git" => true,
        _ => {
            eprintln!("lane-fake: invoked as unknown role '{role}' (expected gh, herdr or git)");
            return ExitCode::FAILURE;
        }
    };
    if !allowed {
        eprintln!("lane-fake: {role} has no subcommand '{}'", args.join(" "));
        return ExitCode::FAILURE;
    }

    match role.as_str() {
        "gh" => run_gh(&args),
        "herdr" => run_herdr(&args),
        "git" => run_git(&args),
        _ => unreachable!(),
    }
}
