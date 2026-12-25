
use super::*;

/// What the gate found that the stages past the claim read.
pub(super) struct Facts {
    pub(super) default: String,
    pub(super) tier: &'static str,
    pub(super) waived_lines: Vec<String>,
    pub(super) waived_note: String,
}

pub(super) struct Gate {
    pub(super) base: Base,
    pub(super) facts: Facts,
}

pub(super) fn check(args: &Args, request: &Request, site: &Site, tickets: &[Ticket], bodies: &[(String, Option<String>)]) -> Result<Gate, ExitCode> {
    let Request { ns, .. } = request;
    let Site { listing, primary, slug, branch, wt } = site;
    fetch_origin(&primary)?;
    let registered_worktree = listing.all().iter().any(|w| Path::new(&w.path) == wt);
    let branch_exists = quiet_ok_bounded("git", &["-C", &primary, "show-ref", "-q", "--verify", &format!("refs/heads/{branch}")], git_query_timeout())
        .map_err(die)?;
    if wt.exists() || registered_worktree {
        return Err(die_ticket(format!("{} already exists", wt.display())));
    }
    if branch_exists {
        return Err(die_ticket(format!("branch {branch} already exists")));
    }
    let default = git_origin::default_branch_timeout(Path::new(&primary), git_query_timeout()).map_err(die)?;
    if !remote_branch_exists(&primary, &default).map_err(die)? {
        return Err(die(format!("no origin/{default} to branch from")));
    }
    // The live count is what stops a burst of dispatches: a worker shows in its
    // run file only after this run prints the prompt.
    let (_lock, why) = check_caps(&primary, &default).map_err(die)?;
    if let Some(why) = why {
        return Err(die_at_cap(why));
    }
    // Settled before the claim, so a refusal here leaves nothing claimed.
    let base = slice_base(&primary, &slug, &ns).map_err(die_refusal)?;
    let landed = match &base {
        Base::Slice { spec } => landed_on(&slug, spec).map_err(die_read_failed)?,
        _ => Vec::new(),
    };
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
                return Err(die_ticket(format!("#{t} is blocked by open {}", each.join(", "))));
            };
            waived_lines.push(format!("waived: #{t} dispatched past open {} ({reason})", each.join(", ")));
            waived_note.push_str(&format!(" -- Waived: #{t} is dispatched ahead of open {} by ruling: {reason}. Do not park on it.", each.join(", ")));
        }
    }
    // A clump is always heavy: light tier lands with no PR, and the merged PR's
    // closingIssuesReferences is the only record of which tickets a landing
    // closed, so a light clump would leave every ticket but the branch's own
    // claimed. A slice merges into its spec's integration branch by PR, so it is
    // never light.
    let tier = if tickets.len() == 1 && tickets[0].documentation && !matches!(base, Base::Slice { .. }) { "light" } else { "heavy" };

    Ok(Gate { base, facts: Facts { default, tier, waived_lines, waived_note } })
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
