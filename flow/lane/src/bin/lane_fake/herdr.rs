//! The `herdr` role.

use std::env;
use std::path::Path;
use std::process::ExitCode;
use crate::env_flag;

/// Prints the file an env var names; nothing when it is unset or unreadable.
fn cat_env_file(var: &str) {
    if let Some(body) = env::var(var).ok().and_then(|p| std::fs::read_to_string(p).ok()) {
        print!("{body}");
    }
}

pub(crate) fn run_herdr(args: &[String]) -> ExitCode {
    let a0 = args.first().map(String::as_str).unwrap_or("");
    let a1 = args.get(1).map(String::as_str).unwrap_or("");
    if env_flag("HERDR_FAIL") {
        return ExitCode::FAILURE;
    }
    match (a0, a1) {
        ("agent", "list") if env_flag("HERDR_LIST_FAIL") => return ExitCode::FAILURE,
        ("agent", "list") => cat_env_file("HERDR_AGENTS"),
        ("workspace", "list") => cat_env_file("HERDR_WORKSPACES"),
        ("pane", "close") => {
            if args.get(2).is_some_and(|p| env::var("HERDR_PANE_CLOSE_FAIL").is_ok_and(|f| &f == p)) {
                return ExitCode::FAILURE;
            }
        }
        ("status", _) => {
            let running = if env::var("HERDR_RUNNING").as_deref() == Ok("true") { "true" } else { "false" };
            println!("{{\"server\":{{\"running\":{running}}}}}");
        }
        ("worktree", "open") => {
            if env_flag("HERDR_NO_ROOT_PANE") {
                println!("{{\"result\":{{\"workspace\":{{\"workspace_id\":\"w8\"}}}}}}");
            } else {
                println!(
                    "{{\"result\":{{\"workspace\":{{\"workspace_id\":\"w7\"}},\"root_pane\":{{\"pane_id\":\"w7:p1\"}}}}}}"
                );
            }
        }
        ("agent", "get") => {
            if env_flag("HERDR_AGENT_TAKEN") {
                println!("{{\"result\":{{\"agent\":{{\"name\":\"taken\"}}}}}}");
            } else {
                println!("{{\"error\":{{\"code\":\"agent_not_found\",\"message\":\"not found\"}}}}");
                return ExitCode::FAILURE;
            }
        }
        ("pane", "list") => {
            println!("{{\"result\":{{\"panes\":[{{\"pane_id\":\"w8:p3\"}}]}}}}");
        }
        // The pane's text: the last prompt sent, as a pane that took the brief
        // shows it; HERDR_READ_EMPTY is a pane the brief never reached,
        // HERDR_READ_FAIL a read that fails (printing the text too, so a
        // caller that ignores the exit status still sees the brief). Real
        // herdr refuses the scrollback sources of a working agent, which
        // every agent the dispatcher reads is, so only `visible` answers.
        ("agent", "read") => {
            let source = args.windows(2).find(|w| w[0] == "--source").map(|w| w[1].as_str()).unwrap_or("recent");
            if source != "visible" {
                println!("{{\"error\":{{\"code\":\"agent_not_idle\",\"message\":\"agent is working\"}}}}");
                return ExitCode::FAILURE;
            }
            let shown = if env_flag("HERDR_READ_EMPTY") {
                String::new()
            } else {
                env::var("CALL_LOG").ok().and_then(|log| std::fs::read_to_string(format!("{log}.prompt")).ok()).unwrap_or_default()
            };
            print!("{shown}");
            if env_flag("HERDR_READ_FAIL") {
                eprintln!("herdr: read failed");
                return ExitCode::FAILURE;
            }
        }
        // `HERDR_STALL_RESEND_OK`: the Enter the dispatcher resends is what
        // submits a typed brief, so only after one does the agent work.
        ("agent", "send-keys") => {
            if let Ok(log) = env::var("CALL_LOG") {
                let _ = std::fs::write(format!("{log}.entered"), "");
            }
        }
        ("agent", "wait") => {
            if herdr_stalled() {
                println!("{{\"error\":{{\"code\":\"agent_wait_timeout\",\"message\":\"never reached working\"}}}}");
                return ExitCode::FAILURE;
            }
        }
        ("agent", "prompt") => {
            if let (Ok(log), Some(text)) = (env::var("CALL_LOG"), args.get(3)) {
                let _ = std::fs::write(format!("{log}.prompt"), text);
            }
            if herdr_stalled() {
                println!(
                    "{{\"error\":{{\"code\":\"agent_prompt_stalled\",\"message\":\"no activity observed\"}},\"id\":\"cli:agent:prompt\"}}"
                );
                return ExitCode::FAILURE;
            }
        }
        _ => {}
    }
    ExitCode::SUCCESS
}

/// Whether the brief is still stuck unsubmitted: `HERDR_STALL`, cleared by an
/// Enter resend when `HERDR_STALL_RESEND_OK` is set too.
fn herdr_stalled() -> bool {
    if !env_flag("HERDR_STALL") {
        return false;
    }
    let entered = env::var("CALL_LOG").is_ok_and(|log| Path::new(&format!("{log}.entered")).exists());
    !(env_flag("HERDR_STALL_RESEND_OK") && entered)
}
