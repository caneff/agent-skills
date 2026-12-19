//! What is settled after the fetch and before the claim: caps, base,
//! blockers and tier.

use super::*;

/// What the gate found that the stages past the claim read.
pub(super) struct Facts {
    pub(super) default: String,
    pub(super) tier: &'static str,
    pub(super) summary_line: Option<String>,
    pub(super) summary_note: String,
    pub(super) waived_lines: Vec<String>,
    pub(super) waived_note: String,
}

pub(super) struct Gate {
    /// Held until `herdr agent start` has run.
    pub(super) slot: Option<Slot>,
    pub(super) base: Base,
    pub(super) facts: Facts,
}

pub(super) fn check(args: &Args, request: &Request, site: &Site, tickets: &[Ticket], bodies: &[(String, Option<String>)]) -> Result<Gate, ExitCode> {
    let Request { n, ns, mode, .. } = request;
    let mode = *mode;
    let Site { listing, primary, slug, branch, wt, agent } = site;
    fetch_origin(&primary)?;
    let registered_worktree = listing.all().iter().any(|w| Path::new(&w.path) == wt);
    let branch_exists = quiet_ok_bounded("git", &["-C", &primary, "show-ref", "-q", "--verify", &format!("refs/heads/{branch}")], git_query_timeout())
        .map_err(die)?;
    if args.resume {
        // The mirror of a fresh dispatch: the kept workspace and its branch
        // must both be there, or there is nothing to resume in.
        if !wt.is_dir() || !registered_worktree || !branch_exists {
            return Err(die(format!("no kept workspace to resume: {} (registered: {registered_worktree}) and branch {branch} (exists: {branch_exists}) must both exist", wt.display())));
        }
    } else {
        if wt.exists() || registered_worktree {
            return Err(die(format!("{} already exists", wt.display())));
        }
        if branch_exists {
            return Err(die(format!("branch {branch} already exists")));
        }
    }
    let default = git_origin::default_branch_timeout(Path::new(&primary), git_query_timeout()).map_err(die)?;
    if !remote_branch_exists(&primary, &default).map_err(die)? {
        return Err(die(format!("no origin/{default} to branch from")));
    }
    // A burst of dispatches all pass a per-dispatch load check before any
    // session starts; the live count is what stops the burst (#1904, #2152).
    // The slot is held until `herdr agent start` has run, so the next count,
    // from any repo, includes this dispatch.
    let slot = {
        let (_lock, why) = check_caps(&primary, &default, mode).map_err(die)?;
        if let Some(why) = why {
            return Err(die_at_cap(why));
        }
        if args.subagent { None } else { Some(take_slot(&agent).map_err(die)?) }
    };
    // Where the workspace branches from, settled before the claim so a
    // refusal here still leaves nothing claimed.
    let base = match mode {
        Mode::Spec { .. } => {
            let slices = required_slice_count(&slug, &n).map_err(die)?;
            // The run never dispatches a needs-info slice, and its integration
            // PR would close it unbuilt (#2333). A resume is past this gate:
            // refusing it would stop the drain that resumes it.
            if !args.resume {
                let held = needs_info_slices(&slug, &n, slices).map_err(die_read_failed)?;
                if !held.is_empty() {
                    let each: Vec<String> = held.iter().map(|s| format!("#{s}")).collect();
                    return Err(die(format!("#{n} has open slices labelled needs-info: {}", each.join(", "))));
                }
            }
            integration_base(&primary, &branch, slices).map_err(die)?
        }
        Mode::Plain => slice_base(&primary, &slug, &ns).map_err(die)?,
    };
    // The harness makes a subagent's worktree after this run, so there is
    // nothing to check yet: refuse the one config that would give it other
    // hooks than the primary's.
    if args.subagent {
        if let Some(value) = relative_hooks_path(&primary) {
            return Err(die(format!(
                "core.hooksPath is relative ({value}), so a subagent's worktree would not run the commit-identity guard; dispatch without --subagent"
            )));
        }
    }
    // Blockers, now that the base is known: on a slice, a blocker that landed
    // on the integration branch is met though its issue stays open.
    let landed = match &base {
        Base::Slice { spec } => landed_on(&slug, spec).map_err(die_read_failed)?,
        _ => Vec::new(),
    };
    // A one-slice spec has no integration branch to name it, so a spec run's
    // dispatch (--run) asks for the parent.
    let summary_spec = match (&base, mode) {
        (Base::Slice { spec }, _) => Ok(Some(spec.clone())),
        (_, Mode::Plain) if args.run.is_some() => parent_of(&slug, &n),
        _ => Ok(None),
    };
    let (summary_line, summary_note) = exploration::lines(&slug, summary_spec, gh_query_timeout());
    // What a waiver let past: the report's line and the brief's note.
    let (mut waived_lines, mut waived_note) = (Vec::new(), String::new());
    for (t, body) in bodies {
        let blockers = open_blockers(&slug, t, body.as_deref(), &ns, &landed).map_err(die_refusal)?;
        if !blockers.is_empty() {
            let each: Vec<String> = blockers.iter().map(|b| if b.contains('#') { b.clone() } else { format!("#{b}") }).collect();
            let waiver = match &args.run {
                Some(id) => open_blocker_waiver(id, t).map_err(die)?,
                None => None,
            };
            let Some(reason) = waiver else {
                return Err(die(format!("#{t} is blocked by open {}", each.join(", "))));
            };
            waived_lines.push(format!("waived: #{t} dispatched past open {} ({reason})", each.join(", ")));
            waived_note.push_str(&format!(" -- Waived: #{t} is dispatched ahead of open {} by ruling: {reason}. Do not park on it.", each.join(", ")));
        }
    }
    // The clump lands as one diff. Light is the docs-only tier, so one
    // ticket that is not docs-only makes the whole diff code — the same
    // reading as a worker raising light to heavy the moment its diff turns
    // out to hold code.
    // A clump is always heavy, whatever its labels say. Light tier pushes
    // straight to the default branch with no PR, and the merged PR's
    // closingIssuesReferences is the only authoritative record of which
    // tickets a landing closed — so a light clump lands with nothing for
    // merge-cleanup to read, and every ticket but the branch's own keeps its
    // claim. That is the state this rule exists to end, so the tier that
    // cannot carry a clump does not get one. The cost is real and small: a
    // docs-only clump gets a PR it would not have had alone. One ticket is
    // unchanged — its documentation label still decides its tier. A slice
    // of a spec is never light either, whatever its label says: light tier
    // lands with no PR, the wrong shape for a slice, which merges into its
    // spec's integration branch by PR.
    let tier = if tickets.len() == 1 && tickets[0].documentation && !matches!(base, Base::Slice { .. }) { "light" } else { "heavy" };

    Ok(Gate { slot, base, facts: Facts { default, tier, summary_line, summary_note, waived_lines, waived_note } })
}

const CLAUDE_GATE_READ: &str = "\
import importlib.util, sys, time
spec = importlib.util.spec_from_file_location('claude_usage_gate', sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
until = mod.lifted_until(time.time())
print(f'{mod.BLOCK_PERCENT}')
print('' if until is None else f'{until}')
";

/// On `--backend agy`, check Gemini weekly quota via `gemini-usage-gate.py
/// --percent` against `claude-usage-gate.py`'s `BLOCK_PERCENT` and lift file
/// before claiming anything. An `unknown` or unreadable reading refuses too.
pub(super) fn check_gemini_quota() -> Result<(), ExitCode> {
    let home = env::var("HOME").unwrap_or_default();
    let gemini_gate = format!("{home}/.agents/skills/implement/gemini-usage-gate.py");
    let claude_gate = format!("{home}/.agents/skills/multi-axis-code-review/claude-usage-gate.py");
    let out = run_timeout("python3", &[&gemini_gate, "--percent"], gemini_gate_timeout())
        .map_err(|e| die(format!("gemini quota gate could not run ({gemini_gate}): {e}")))?;
    if !out.success {
        let why = out.combined.trim();
        let detail = if why.is_empty() { "unknown" } else { why };
        return Err(die(format!("gemini quota gate refused: {detail}")));
    }
    let mut parts = out.combined.split_whitespace();
    let pct: f64 = parts
        .next()
        .and_then(|s| s.parse().ok())
        .filter(|p: &f64| p.is_finite() && *p >= 0.0)
        .ok_or_else(|| die(format!("gemini quota gate gave an unreadable reading: {:?}", out.combined.trim())))?;
    let reset: u64 = parts
        .next()
        .and_then(|s| s.parse().ok())
        .ok_or_else(|| die(format!("gemini quota gate gave an unreadable reset time: {:?}", out.combined.trim())))?;

    let gate_info = stdout_bounded("python3", &["-c", CLAUDE_GATE_READ, &claude_gate], git_query_timeout())
        .map_err(|e| die(format!("could not read BLOCK_PERCENT from {claude_gate}: {e}")))?;
    let mut lines = gate_info.lines();
    let block_percent: f64 = lines
        .next()
        .and_then(|s| s.trim().parse().ok())
        .filter(|p: &f64| p.is_finite() && *p > 0.0)
        .ok_or_else(|| die(format!("unreadable BLOCK_PERCENT from {claude_gate}: {gate_info:?}")))?;
    let lifted = lines.next().is_some_and(|s| !s.trim().is_empty());

    if pct >= block_percent && !lifted {
        return Err(die(format!(
            "gemini weekly usage is {pct}% (at or above {block_percent}%, reset {reset}); refusing without claiming"
        )));
    }
    Ok(())
}
