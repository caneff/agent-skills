//! What the command line asks for, checked before anything is read.

use super::*;

pub(super) struct Request {
    /// The lowest ticket: it names the branch.
    pub(super) n: String,
    pub(super) ns: Vec<String>,
    pub(super) backend: Backend,
    pub(super) model: String,
}

pub(super) fn read(args: &Args) -> Result<Request, ExitCode> {
    if args.ns.is_empty() {
        return Err(die("name one issue number"));
    }
    // Parsed, not just digit-checked, and then rendered back: an issue
    // number is the number, so `007` and `7` are one ticket. Compared as
    // text they are two, and the clump would claim and brief the same issue
    // twice — the outcome the repeat check below exists to prevent — while
    // `007` also named the branch, the workspace and the agent.
    let mut numbers: Vec<u64> = Vec::new();
    for n in &args.ns {
        match n.parse::<u64>() {
            Ok(v) if n.chars().all(|c| c.is_ascii_digit()) => numbers.push(v),
            _ => return Err(die("name one issue number")),
        }
    }
    // Ascending, so the lowest names the branch, the workspace and the
    // agent however the clump was typed.
    numbers.sort_unstable();
    if let Some(dup) = numbers.windows(2).find(|w| w[0] == w[1]) {
        return Err(die(format!("#{} is named twice", dup[0])));
    }
    let ns: Vec<String> = numbers.iter().map(u64::to_string).collect();
    let n = ns[0].clone();
    // Several numbers are one worker, one branch and one PR: a choice the
    // caller makes out loud, never one a stray second number makes for it.
    if args.clump && ns.len() < 2 {
        return Err(die("--clump names several issues; this names one"));
    }
    if !args.clump && ns.len() > 1 {
        return Err(die(format!(
            "{} issues named without --clump: several numbers are one worker and one PR; pass --clump to mean that, or dispatch them one at a time",
            ns.len()
        )));
    }
    let backend = match args.backend.as_deref() {
        Some("claude") => Backend::Claude,
        Some("agy") => Backend::Agy,
        Some(other) => return Err(die(format!("--backend must be claude or agy, not '{other}'"))),
        None => match env::var("ANTIGRAVITY_AGENT") {
            Ok(v) if !v.is_empty() => Backend::Agy,
            _ => Backend::Claude,
        },
    };
    // Pane mode is gone (#2912): the dispatching session starts the worker
    // itself, so --subagent is the one way to dispatch and names that.
    if args.spec {
        return Err(die("--spec only goes with --branch-only or --await-slot: a spec run is started by the session that types /implement-spec"));
    }
    if !args.subagent {
        return Err(die("pass --subagent: the pane path is gone, and the dispatching session starts the worker itself from the prompt this prints"));
    }
    if args.run.is_none() {
        return Err(die("--subagent needs --run <run-id>: the subagent records its parallel jobs in that run file"));
    }
    if let Some(id) = &args.run {
        if !valid_run_id(id) {
            return Err(die(format!("not a run id: {id:?} (letters, digits, dash, dot, underscore, starting with a letter or digit)")));
        }
        // A well-formed id naming no run would tell the worker a run file
        // is under it when none is, and its job declaration would be lost.
        let file = run_file_path(id);
        if !file.is_file() {
            return Err(die(format!("no run file for --run {id}: {} is not a file", file.display())));
        }
    }
    let model = args.model.clone().unwrap_or_else(|| Mode::Plain.default_model(backend).to_string());
    match backend {
        Backend::Claude => {
            if model != "sonnet" && model != "opus" {
                return Err(die(format!("--model must be sonnet or opus, not '{model}'")));
            }
        }
        Backend::Agy => {
            if !matches!(model.as_str(), "flash" | "pro" | "inherit") {
                return Err(die(format!("--model for --backend agy must be flash|pro|inherit, not '{model}'")));
            }
        }
    }
    if !runner::on_path("flock") {
        return Err(die("flock is not on PATH"));
    }
    Ok(Request { n, ns, backend, model })
}
