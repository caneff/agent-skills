//! What the command line asks for, checked before anything is read.

use super::*;

pub(super) struct Request {
    /// The lowest ticket: it names the branch, the workspace and the agent.
    pub(super) n: String,
    pub(super) ns: Vec<String>,
    pub(super) mode: Mode,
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
    if args.clump && args.spec {
        return Err(die("--clump only goes with a plain dispatch, not --spec"));
    }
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
    if backend == Backend::Agy {
        if args.spec {
            return Err(die("--backend agy does not support --spec"));
        }
        if !args.subagent {
            return Err(die(
                "--backend agy requires --subagent (pane mode is not supported on agy; run drain --backend agy --anchor <n> --once to offload a ticket from a Claude session)",
            ));
        }
    }
    if args.resume && !args.spec {
        return Err(die("--resume only goes with --spec"));
    }
    if args.subagent {
        if args.spec {
            return Err(die("--subagent only goes with a plain dispatch, not --spec"));
        }
        if args.run.is_none() {
            return Err(die("--subagent needs --run <run-id>: the subagent records its parallel jobs in that run file"));
        }
        if args.controller.is_some() {
            return Err(die("--subagent takes no --controller: a subagent reports through its return value"));
        }
    }
    let mode = match (&args.slots, args.spec) {
        (None, false) => Mode::Plain,
        (None, true) => Mode::Spec { slots: DEFAULT_SPEC_SLOTS },
        (Some(_), false) => return Err(die("--slots only goes with --spec")),
        (Some(k), true) => match k.parse::<u32>() {
            Ok(slots) if slots > 0 => Mode::Spec { slots },
            _ => return Err(die(format!("--slots must be a positive integer, not '{k}'"))),
        },
    };
    if let Some(id) = &args.run {
        // A spec run keeps its own run file and passes its own id to the
        // slices it dispatches; its dispatcher's id would reach no one there.
        if let Mode::Spec { .. } = mode {
            return Err(die("--run only goes with a plain dispatch; a spec run keeps its own run file"));
        }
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
    let model = args.model.clone().unwrap_or_else(|| mode.default_model(backend).to_string());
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
    Ok(Request { n, ns, mode, backend, model })
}
