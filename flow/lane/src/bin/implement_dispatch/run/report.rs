
use super::*;

/// Prints the worker's prompt and creates nothing: the session's `Agent` call
/// makes the worktree and the prompt's first step makes the branch.
pub(super) fn subagent(dispatch: &Dispatch, claim: &Claim) -> Result<(), ExitCode> {
    let Dispatch { args, request, site, tickets, base, facts } = dispatch;
    let Request { ns, model, backend, .. } = *request;
    let Site { primary, branch, .. } = *site;
    let controller = "subagent";
    let Facts { tier, waived_lines, waived_note, default, .. } = *facts;
    let chris_merges = tickets.iter().any(|t| t.chris_merges);
    let (what, from) = match base {
        Base::Slice { spec } => {
            claim.step("recording the slice's base", record_base(&primary, &branch, spec), None)?;
            (format!("slice of #{spec} on spec-{spec}"), format!("spec-{spec}"))
        }
        _ => ("plain".to_string(), default.clone()),
    };
    // Claude Code makes the subagent's worktree under .claude/worktrees too.
    if *backend == Backend::Claude {
        if let Err(why) = ensure_workspaces_ignored(&primary, "agent") {
            return Err(claim.fail("ignoring the workspace path", &why));
        }
    }
    let brief = plain_brief(&args, &ns, &tickets, tier, controller, &base, waived_note);
    let notes = ticket_notes(&tickets);
    let merger = if chris_merges { ", Chris merges" } else { "" };
    safe_println!(
        "prepared {} ({model}, {tier} tier{notes}{merger}, run {}, {what}, subagent)",
        numbered(&ns),
        args.run.as_deref().unwrap_or_default()
    );
    safe_println!("branch:   {branch} (not created; the subagent switches to it)");
    for line in waived_lines {
        safe_println!("{line}");
    }
    safe_println!("worker prompt:");
    let scratch = scratch_note(&ns[0]);
    let review_note = match (backend, base) {
        (Backend::Agy, Base::Slice { .. }) | (Backend::Claude, _) => String::new(),
        (Backend::Agy, _) => review_model_note(),
    };
    safe_println!("{brief}{scratch}{review_note} -- First step, before anything else: git switch -c {branch} origin/{from}");
    Ok(())
}
