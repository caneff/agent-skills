//! The command line: `HELP`, `Args`, `Mode` and `parse_args`.

/// Slot budget a `--spec` dispatch briefs when `--slots` is omitted; the same
/// default as `DEFAULT_SLOTS` in implement-spec/runfile.py.
pub(crate) const DEFAULT_SPEC_SLOTS: u32 = 5;

pub(crate) const HELP: &str = include_str!("help.txt");

pub(crate) struct Args {
    pub(crate) repo: Option<String>,
    pub(crate) backend: Option<String>,
    pub(crate) model: Option<String>,
    pub(crate) controller: Option<String>,
    /// The run this dispatch belongs to, put in the brief as `--run
    /// <id>` so the worker knows a run file is under it.
    pub(crate) run: Option<String>,
    /// The clump: every ticket named on the command line, in the order
    /// typed. Spec mode's one ticket arrives here too.
    pub(crate) ns: Vec<String>,
    pub(crate) spec: bool,
    pub(crate) slots: Option<String>,
    /// `--clump`: the caller means several numbers to be one worker's work.
    pub(crate) clump: bool,
    /// `--resume`: start a fresh spec-run controller in the spec's kept
    /// workspace, claiming and creating nothing (#2131).
    pub(crate) resume: bool,
    /// `--await-slot`: wait until the caps have room, dispatching nothing.
    pub(crate) await_slot: bool,
    /// `--subagent`: claim a slice and print its prompt for the controller to
    /// start itself, making no workspace and no pane.
    pub(crate) subagent: bool,
    /// `--branch-only`: run a spec's integration-branch step and nothing else.
    pub(crate) branch_only: bool,
}

/// Which CLI runs the worker: Claude Code (`claude`) or Antigravity (`agy`).
#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum Backend {
    Claude,
    Agy,
}

/// Which run the worker is briefed for: a plain `/implement` ticket, or a
/// `/implement-spec` run over a spec issue with its slot count.
#[derive(Clone, Copy)]
pub(crate) enum Mode {
    Plain,
    Spec { slots: u32 },
}

impl Mode {
    pub(crate) fn default_model(self, backend: Backend) -> &'static str {
        match (backend, self) {
            (Backend::Agy, _) => "flash",
            (Backend::Claude, Mode::Plain) => "sonnet",
            (Backend::Claude, Mode::Spec { .. }) => "opus",
        }
    }

    pub(crate) fn branch_prefix(self) -> &'static str {
        match self {
            Mode::Plain => "implement",
            Mode::Spec { .. } => "spec",
        }
    }
}

pub(crate) enum Parsed {
    Help,
    Args(Args),
    Err(String),
}

pub(crate) fn is_number(s: &str) -> bool {
    !s.is_empty() && s.chars().all(|c| c.is_ascii_digit())
}

pub(crate) fn parse_args(argv: Vec<String>) -> Parsed {
    let mut repo = None;
    let mut backend = None;
    let mut model = None;
    let mut controller = None;
    let mut run = None;
    let mut ns: Vec<String> = Vec::new();
    let mut spec = false;
    let mut slots = None;
    let mut clump = false;
    let mut resume = false;
    let mut await_slot = false;
    let mut subagent = false;
    let mut branch_only = false;
    let mut it = argv.into_iter();
    while let Some(a) = it.next() {
        match a.as_str() {
            "--repo" => match it.next() {
                Some(v) => repo = Some(v),
                None => return Parsed::Err("--repo needs a value".into()),
            },
            "--backend" => match it.next() {
                Some(v) => backend = Some(v),
                None => return Parsed::Err("--backend needs a value".into()),
            },
            "--model" => match it.next() {
                Some(v) => model = Some(v),
                None => return Parsed::Err("--model needs a value".into()),
            },
            "--controller" => match it.next() {
                Some(v) => controller = Some(v),
                None => return Parsed::Err("--controller needs a value".into()),
            },
            "--run" => match it.next() {
                Some(v) => run = Some(v),
                None => return Parsed::Err("--run needs a value".into()),
            },
            "--spec" => match it.next() {
                Some(_) if !ns.is_empty() => return Parsed::Err("one ticket at a time".into()),
                Some(v) => {
                    spec = true;
                    ns.push(v);
                }
                None => return Parsed::Err("--spec needs a value".into()),
            },
            "--slots" => match it.next() {
                Some(v) => slots = Some(v),
                None => return Parsed::Err("--slots needs a value".into()),
            },
            "--clump" => clump = true,
            "--resume" => resume = true,
            "--await-slot" => await_slot = true,
            "--subagent" => subagent = true,
            "--branch-only" => branch_only = true,
            "-h" | "--help" => return Parsed::Help,
            s if s.starts_with('-') => return Parsed::Err(format!("unknown flag: {s}")),
            _ => {
                // A clump is several tickets in plain mode; a spec run is
                // one run over one spec issue, and never a clump.
                if spec {
                    return Parsed::Err("one ticket at a time".into());
                }
                ns.push(a);
            }
        }
    }
    Parsed::Args(Args { repo, backend, model, controller, run, ns, spec, slots, clump, resume, await_slot, subagent, branch_only })
}
