//! Who the worker reports to, and the pane preconditions its name depends on.

use super::*;

pub(super) struct Controller {
    pub(super) name: String,
    /// Empty unless the session lookup found the controller.
    pub(super) session: String,
    pub(super) home: String,
    pub(super) claude_json_path: String,
}

pub(super) fn resolve(args: &Args, site: &Site) -> Result<Controller, ExitCode> {
    let agent = &site.agent;
    let home = env::var("HOME").unwrap_or_default();
    // An empty --controller counts as absent, not as a literal empty name,
    // so it still falls through to the session lookup.
    // A subagent resolves no controller: `subagent` is the word its contract
    // reads, so the session lookup below is never run for it.
    let controller_flag = if args.subagent { Some("subagent") } else { args.controller.as_deref().filter(|c| !c.is_empty()) };
    let mut controller_session = String::new();
    let controller = match controller_flag {
        Some(c) => c.to_string(),
        None => {
            let self_pid = std::process::id() as i32;
            let start_ancestor = proc_info::parent_pid(self_pid).unwrap_or(0);
            match sessions::find_controller_session(Path::new(&home), start_ancestor) {
                Some((id, c)) => {
                    controller_session = id;
                    c
                }
                None => {
                    return Err(die(
                        "no controller: no live ancestor session has a ~/.claude/sessions/<pid>.json name; pass --controller",
                    ));
                }
            }
        }
    };
    if controller.contains('"') || controller.contains('\n') {
        return Err(die(format!("controller name cannot hold a double quote or newline: {controller}")));
    }

    let claude_json_path = format!("{home}/.claude.json");
    // A subagent has no pane, so nothing below that only a pane needs binds it.
    if !args.subagent {
        pane_preconditions(&claude_json_path, agent)?;
    }
    // A derived controller is briefed by its herdr agent name when it has one:
    // a restart renames the session, not the agent, and the worker resolves the
    // name to a session at send time (`resolve-controller`). A controller
    // that is no named herdr agent keeps its session name, which the same
    // resolver still accepts while a live session bears it.
    // A derived controller record with no sessionId cannot be looked up, and a
    // missing field is registry skew, not proof the controller has no herdr
    // agent: refuse rather than brief the restart-volatile session name.
    if controller_flag.is_none() && controller_session.is_empty() {
        return Err(die(format!(
            "the controller's ~/.claude/sessions record ({controller}) has no sessionId, so its herdr agent name cannot be found; pass --controller <herdr agent name>"
        )));
    }
    let controller = if controller_flag.is_none() {
        // A listing that failed is not "no agents": briefing the session name
        // then would write the address a restart ages, silently.
        match herdr::agent_name_of_session(&controller_session) {
            Err(AgentNameError::ListFailed) => {
                return Err(die("herdr agent list failed or timed out, so the controller's herdr agent name is unknown; pass --controller"));
            }
            Err(AgentNameError::Unparseable) => {
                return Err(die("herdr agent list gave output of an unexpected shape; pass --controller"));
            }
            Ok(Some(n)) if n.contains('"') || n.contains('\n') => {
                return Err(die(format!("controller herdr agent name cannot hold a double quote or newline: {n}")));
            }
            Ok(Some(n)) => n,
            Ok(None) => controller,
        }
    } else {
        controller
    };

    Ok(Controller { name: controller, session: controller_session, home, claude_json_path })
}
