
pub(crate) const HELP: &str = include_str!("help.txt");

pub(crate) struct Args {
    pub(crate) repo: Option<String>,
    pub(crate) backend: Option<String>,
    pub(crate) model: Option<String>,
    pub(crate) run: Option<String>,
    pub(crate) ns: Vec<String>,
    pub(crate) spec: bool,
    pub(crate) clump: bool,
    pub(crate) await_slot: bool,
    pub(crate) subagent: bool,
    pub(crate) branch_only: bool,
}

/// Which CLI runs the worker: Claude Code (`claude`) or Antigravity (`agy`).
#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum Backend {
    Claude,
    Agy,
}

impl Backend {
    pub(crate) fn default_model(self) -> &'static str {
        match self {
            Backend::Agy => "pro",
            Backend::Claude => "sonnet",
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
    let mut run = None;
    let mut ns: Vec<String> = Vec::new();
    let mut spec = false;
    let mut clump = false;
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
            "--clump" => clump = true,
            "--await-slot" => await_slot = true,
            "--subagent" => subagent = true,
            "--branch-only" => branch_only = true,
            "-h" | "--help" => return Parsed::Help,
            s if s.starts_with('-') => return Parsed::Err(format!("unknown flag: {s}")),
            _ => {
                if spec {
                    return Parsed::Err("one ticket at a time".into());
                }
                ns.push(a);
            }
        }
    }
    Parsed::Args(Args { repo, backend, model, run, ns, spec, clump, await_slot, subagent, branch_only })
}
