//! A test-only fake standing in for `gh`, invoked through a PATH entry named
//! `gh` that points at this same binary: it picks its role from argv[0]. Every
//! call is appended to `$CALL_LOG` as `<role> <args...>`. A subcommand missing
//! from the typed allowlist is refused before any scenario logic: a stub once
//! accepted a subcommand that does not exist and hid a command that fails on
//! the real machine. The `git` role proxies the real binary (`REAL_GIT`);
//! `GIT_HANG`/`GH_HANG` hang a call whose args contain the given substring.
//! Never installed: see install.sh.

mod allow;
mod barrier;
mod gh;
mod gh_pr;
mod proc;

use std::env;
use std::fs::OpenOptions;
use std::io::Write;
use std::path::Path;
use std::process::ExitCode;

use allow::gh_allowed;
use gh::run_gh;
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
        "git" => true,
        _ => {
            eprintln!("lane-fake: invoked as unknown role '{role}' (expected gh or git)");
            return ExitCode::FAILURE;
        }
    };
    if !allowed {
        eprintln!("lane-fake: {role} has no subcommand '{}'", args.join(" "));
        return ExitCode::FAILURE;
    }

    match role.as_str() {
        "gh" => run_gh(&args),
        "git" => run_git(&args),
        _ => unreachable!(),
    }
}
