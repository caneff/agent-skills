//! Sends the brief and confirms it reached the pane.

use super::*;

/// Returns the report's description of what was dispatched.
pub(super) fn deliver(dispatch: &Dispatch, claim_set: &[Ticket], claim: &Claim, pane: &str) -> Result<String, ExitCode> {
    let Dispatch { args, request, site, tickets, controller, base, facts } = dispatch;
    let Request { n, ns, mode, .. } = *request;
    let mode = *mode;
    let Site { slug, wt, agent, .. } = *site;
    let controller = &controller.name;
    let Facts { tier, summary_note, waived_note, .. } = *facts;
    let chris_merges = tickets.iter().any(|t| t.chris_merges);
    let (brief, described) = match mode {
        Mode::Plain => {
            let merger = if chris_merges { ", Chris merges" } else { "" };
            let strip_note = ticket_notes(&tickets);
            let run_note = args.run.as_ref().map_or_else(String::new, |id| format!(", run {id}"));
            let base_desc = match &base {
                Base::Slice { spec } => format!(", slice of #{spec} on spec-{spec}"),
                _ => String::new(),
            };
            (
                plain_brief(&args, &ns, &tickets, tier, &controller, &base, &Notes { summary: &summary_note, waived: &waived_note }),
                format!("{tier} tier{strip_note}{merger}{run_note}{base_desc}"),
            )
        }
        Mode::Spec { slots } if args.resume => (
            format!("/implement-spec {n} --slots {slots} --controller \"{controller}\"{RESUME_NOTE}"),
            format!("spec, {slots} slots, resumed in its kept workspace"),
        ),
        Mode::Spec { slots } => (format!("/implement-spec {n} --slots {slots} --controller \"{controller}\""), format!("spec, {slots} slots")),
    };
    let prompted = run_timeout("herdr", &["agent", "prompt", &agent, &brief, "--wait", "--until", "working", "--timeout", "120000"], HERDR_PROMPT_TIMEOUT);
    // A stalled prompt leaves the brief typed and unsubmitted (#1980): resend
    // Enter once and wait for the agent to work. Still not working, the
    // claim is released, the pane closed and the workspace kept.
    let stalled = matches!(&prompted, Ok(o) if !o.success && o.combined.contains("agent_prompt_stalled"));
    if stalled {
        let stall_text = prompted.as_ref().map(|o| o.combined.clone()).unwrap_or_default();
        let resent = matches!(run_timeout("herdr", &["agent", "send-keys", &agent, "Enter"], HERDR_QUERY_TIMEOUT), Ok(o) if o.success);
        let working = matches!(
            run_timeout("herdr", &["agent", "wait", &agent, "--until", "working", "--timeout", STALL_RESEND_WAIT_MS], STALL_RESEND_WAIT_TIMEOUT),
            Ok(o) if o.success
        );
        if !working {
            let to_release: Vec<&Ticket> = claim_set.iter().collect();
            let released = release_claimed(&to_release, &slug);
            let closed = matches!(run_timeout("herdr", &["pane", "close", &pane], HERDR_MUTATION_TIMEOUT), Ok(o) if o.success);
            eprintln!("implement-dispatch: herdr agent prompt failed: {}", stall_text.trim());
            eprintln!(
                "the brief stayed unsubmitted ({}); {}; {}",
                if resent { "Enter was resent" } else { "resending Enter failed" },
                if args.resume { "the claim is kept: the spec stays in-progress" } else if released { "the claim is released" } else { "the claim could NOT be released, see above" },
                if closed { format!("pane {pane} closed") } else { format!("pane {pane} NOT closed: herdr pane close {pane}") },
            );
            if wt.exists() {
                eprintln!("workspace left in place at {}", wt.display());
            }
            return Err(ExitCode::FAILURE);
        }
    } else {
        claim.step("herdr agent prompt", prompted, None)?;
    }

    // `--until working` says the agent started doing something, not that
    // the brief is the thing it is doing: read the pane back for the line.
    // `visible`: herdr refuses the scrollback sources of a working agent.
    let slash = match mode {
        Mode::Plain => format!("/implement {n}"),
        Mode::Spec { .. } => format!("/implement-spec {n}"),
    };
    let tries = 5;
    let mut seen = false;
    let mut unread: Option<String> = None;
    for i in 0..tries {
        if i > 0 {
            std::thread::sleep(env_ms_or("LANE_BRIEF_POLL_MS", 1000));
        }
        unread = match run_timeout("herdr", &["agent", "read", &agent, "--source", "visible", "--lines", "200"], HERDR_QUERY_TIMEOUT) {
            Ok(o) if o.success && o.combined.contains(&slash) => {
                seen = true;
                break;
            }
            Ok(o) if o.success => None,
            Ok(o) => Some(o.combined),
            Err(e) => Some(e.to_string()),
        };
    }
    if !seen {
        // Not `claim.fail`: the agent is already `working`, so the worker
        // may be live with the brief. Release lines here would unclaim a
        // running worker (friction log 2026-11-13).
        let why = match &unread {
            Some(e) => format!("could not read {agent}'s pane after {tries} tries ({})", e.trim()),
            None => format!("the brief did not arrive: no `{slash}` line in {agent}'s pane after {tries} reads"),
        };
        eprintln!("implement-dispatch: confirming the brief failed: {why}");
        eprintln!("the worker may be running with its tickets claimed: read the pane (herdr agent read {agent} --source visible) before releasing anything");
        if wt.exists() {
            eprintln!("workspace left in place at {}", wt.display());
        }
        return Err(ExitCode::FAILURE);
    }
    Ok(described)
}
