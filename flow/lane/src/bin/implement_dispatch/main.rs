//! What the dispatcher runs for the `/implement` lane: claim a ticket and
//! print the prompt the dispatching session hands to a background subagent,
//! then stop. It never waits on the worker. The contract is the `--help`
//! text, `help.txt`.

mod args;
mod base;
mod brief;
mod caps;
mod claim;
mod fail;
mod guard;
mod run;
mod timeouts;

use lane::runner::{
    self, quiet_ok_bounded, quiet_ok_timeout, quiet_stdout_bounded, run_timeout, stdout_bounded,
    CommandOutput,
};
use lane::ticket_body::{bare_refs, declared_blockers, heading_text, visible_lines, Declared};
use lane::{exploration, git_origin, safe_print, safe_println, worktree};
use serde_json::Value;
use std::env;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::time::Duration;
use args::*;
use base::*;
use brief::*;
use caps::*;
use claim::*;
use fail::*;
use guard::*;
use timeouts::*;

fn main() -> ExitCode {
    match run::run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(code) => code,
    }
}
