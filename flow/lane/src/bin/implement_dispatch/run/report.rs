//! What the run prints, and the worker record a `/clear` is restored from.

use super::*;

/// `--subagent`: records a slice's base and prints the prompt of a slice, a
/// plain ticket or a clump. Nothing is created: the session's `Agent` call
/// makes the worktree and the prompt's first step makes the branch.
pub(super) fn subagent(dispatch: &Dispatch, claim: &Claim) -> Result<(), ExitCode> {
    let Dispatch { args, request, site, tickets, controller, base, facts } = dispatch;
    let Request { ns, model, backend, .. } = *request;
    let Site { primary, branch, .. } = *site;
    let controller = &controller.name;
    let Facts { tier, summary_line, summary_note, waived_lines, waived_note, default, .. } = *facts;
    let chris_merges = tickets.iter().any(|t| t.chris_merges);
    // A slice branches from its spec's integration branch; anything else
    // from the default branch, as a pane's workspace does.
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
    let brief = plain_brief(&args, &ns, &tickets, tier, &controller, &base, &Notes { summary: &summary_note, waived: &waived_note });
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
    if let Some(line) = &summary_line {
        safe_println!("{line}");
    }
    safe_println!("worker prompt:");
    let scratch = scratch_note(&ns[0]);
    let review_note = match (backend, base) {
        (Backend::Agy, Base::Slice { .. }) | (Backend::Claude, _) => String::new(),
        (Backend::Agy, _) => review_model_note(if model == "inherit" { "inherit" } else { "pro" }),
    };
    safe_println!("{brief}{scratch}{review_note} -- First step, before anything else: git switch -c {branch} origin/{from}");
    Ok(())
}

pub(super) fn dispatched(dispatch: &Dispatch, described: &str) {
    let Dispatch { request, site, tickets, controller, base, facts, .. } = dispatch;
    let Request { n, ns, mode, model, .. } = *request;
    let mode = *mode;
    let Site { primary, slug, branch, wt, agent, .. } = *site;
    let Controller { name: controller, session: controller_session, home, .. } = *controller;
    let Facts { summary_line, waived_lines, .. } = *facts;
    let chris_merges = tickets.iter().any(|t| t.chris_merges);
    let session = worker_session_name(&home, wt.to_str().unwrap_or(""), &agent);

    // The controller's own session survives a `/clear` (the process does,
    // only the context is wiped), so this record is what a SessionStart
    // hook reads back to restore what it controls. Best-effort: a
    // controller this run cannot resolve to a live session still gets its
    // worker dispatched, just with nothing to restore for it.
    let cleanup = format!("cd {primary} && merge-cleanup {branch} --repo {primary}");
    match resolve_controller_pid(Path::new(&home), &controller_session, &controller) {
        Some(pid) => {
            // The controller session's own starttime, read fresh here
            // rather than trusted from whichever registry lookup found
            // `pid` — this is what lets `controller-restore` tell "this
            // session" from "a session that now happens to reuse this pid"
            // once the original controller is gone. Empty on a read failure
            // (the pid died in the gap since resolution); an empty
            // proc_start never matches a live one, so the record is simply
            // dropped as stale on restore rather than failing this dispatch
            // over it.
            let proc_start = pid.parse::<i32>().ok().and_then(proc_info::read_stat).map(|s| s.start).unwrap_or_default();
            let record = lane::workers::WorkerRecord {
                agent: agent.clone(),
                tickets: ns.clone(),
                branch: branch.clone(),
                // Canonicalized so a symlinked `primary` (or repo root)
                // still spells the same string `merge-cleanup` reads back
                // off `git worktree list` and canonicalizes in turn.
                workspace: lane::workers::canonical_workspace_path(&wt.display().to_string()),
                repo: slug.clone(),
                cleanup: cleanup.clone(),
                chris_merges,
                dispatched_at: lane::workers::now_iso8601(),
                proc_start,
            };
            if let Err(e) = lane::workers::append(Path::new(&home), &pid, &record) {
                eprintln!("implement-dispatch: could not record this worker for the controller ({e}); a /clear there will not restore it");
            }
        }
        None => eprintln!("implement-dispatch: could not resolve the controller to a live session; a /clear there will not restore this worker"),
    }

    safe_println!("dispatched {} ({model}, {described}, controller {controller})", numbered(&ns));
    safe_println!("worktree: {}", wt.display());
    safe_println!("branch:   {branch}");
    safe_println!("agent:    {agent}");
    safe_println!("{}", send_to_line(session.as_deref(), mode.branch_prefix(), &n));
    safe_println!("cleanup:  {cleanup}");
    for line in waived_lines {
        safe_println!("{line}");
    }
    if let Some(line) = &summary_line {
        safe_println!("{line}");
    }
    // No sub-issue is refused and more than one is an integration branch, so a
    // spec run on the default branch has one slice. A plain run says nothing.
    if matches!(mode, Mode::Spec { .. }) {
        if let Some(line) = integration_line(&branch, &base) {
            safe_println!("{line}");
        }
    }
}
