//! What the dispatcher runs for the `/implement` lane: turn a ticket
//! number into a worker running in its own workspace inside herdr,
//! report, and stop. It never waits on the worker. The contract is
//! `--help` below.

use lane::herdr::{AgentNameError, HERDR_QUERY_TIMEOUT};
use lane::runner::{
    self, quiet_ok_bounded, quiet_ok_timeout, quiet_stdout_bounded, quiet_stdout_timeout, run_in_timeout, run_timeout, stdout_bounded,
    CommandOutput,
};
use lane::{git_origin, herdr, proc_info, safe_print, safe_println, sessions, worktree};
use serde_json::Value;
use std::env;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::time::Duration;

/// Slot budget a `--spec` dispatch briefs when `--slots` is omitted; the same
/// default as `DEFAULT_SLOTS` in implement-spec/runfile.py.
const DEFAULT_SPEC_SLOTS: u32 = 5;

/// OS-level bound for the two herdr calls that mutate state (`worktree
/// open`, `agent start`) rather than just read it — looser than
/// `HERDR_QUERY_TIMEOUT` because registering a workspace or spawning a
/// claude process on a loaded box can legitimately take longer than a
/// status query, and killing one mid-mutation risks a half-registered
/// agent that the next retry then trips over (`herdr agent <n> already
/// exists`) instead of cleanly retrying.
const HERDR_MUTATION_TIMEOUT: Duration = Duration::from_secs(30);
/// OS-level bound for `herdr agent prompt --wait --timeout 120000`: herdr's
/// own `--timeout` is an internal flag it enforces itself, not an OS-level
/// bound on the subprocess — this is the backstop for herdr's own wait
/// logic hanging past the deadline it was told to keep.
const HERDR_PROMPT_TIMEOUT: Duration = Duration::from_secs(130);
/// How long the stalled-prompt path waits, after resending Enter, for the
/// agent to start working (herdr's own `--timeout`), and the OS-level backstop
/// on that subprocess.
const STALL_RESEND_WAIT_MS: &str = "30000";
const STALL_RESEND_WAIT_TIMEOUT: Duration = Duration::from_secs(40);
/// Per-call bound inside `poll_worker_session_name`'s loop: short enough
/// that one hung `herdr agent list` call can't eat the whole
/// `SESSION_POLL_DEADLINE` by itself, since the loop's own elapsed check
/// only runs between calls, not during one.
const HERDR_POLL_CALL_TIMEOUT: Duration = Duration::from_secs(2);

const HELP: &str = r#"What the dispatcher runs for the /implement lane: turn a ticket number into a
worker running in its own workspace inside herdr, report, and stop. It never
waits on the worker.

  implement-dispatch [--repo <path>] [--model sonnet|opus] [--controller <name>]
                     [--run <run-id>] <issue number>
  implement-dispatch [--repo <path>] [--model sonnet|opus] [--controller <name>]
                     [--run <run-id>] --clump <issue number> <issue number>...
  implement-dispatch [--repo <path>] [--model sonnet|opus] [--controller <name>]
                     --spec <n> [--slots <k>] [--resume]
  implement-dispatch [--repo <path>] [--model sonnet|opus] --subagent --run <run-id>
                     <issue number> | --clump <issue number> <issue number>...
  implement-dispatch [--repo <path>] --await-slot [--spec <n>]
  implement-dispatch [--repo <path>] --spec <n> --branch-only

Plain mode: the brief is `/implement <n>... --tier light|heavy --controller
"<name>"`, light when one issue is named and it carries the documentation
label and its body names no code path (a SKILL.md, or a code or config file
by extension — otherwise the label is stripped at claim and the report says
so; an unreadable body goes heavy and keeps the label), heavy otherwise;
a clump is always heavy, because light tier lands without a PR and a merged
PR's closingIssuesReferences is the only record merge-cleanup can clear a
clump's claims from. A slice of a spec is heavy too, whatever its label: it
merges by PR into its spec's integration branch. A ready-for-human issue
among them puts --chris-merges in the brief: the worker builds the clump and
Chris merges its PR. --model defaults to sonnet.

--run <run-id> puts `--run <run-id>` in the brief. A spec run's controller
always passes its run id, so the worker knows a run file
is under it, where it records a parallel job. A brief with no --run is a
worker with no run file under it. The id
follows implement-spec/runfile.py's grammar and must name a run file that exists,
<id>.json under $SPEC_RUN_CACHE_DIR or else ~/.cache/spec-run, as runfile.py
reads it; either failing is refused before the claim. Spec mode
refuses --run, since a spec run keeps its own run file.

Subagent mode (--subagent): prepares a slice for a spec run's controller to
start itself, as a background subagent. It refuses and claims as plain mode
does, records git config branch.implement-<n>.base as spec-<p> (the worktree
sandbox refuses the worker's own write), creates no worktree, branch or pane,
and prints the slice prompt as the last line of its report: the plain brief
with `--controller subagent`, `--run <run-id>`, the slice note, and the first
step `git switch -c implement-<n> origin/spec-<p>`. No herdr agent is started,
so the subagent counts toward none of the caps below, though a dispatch at a
cap is still refused; and no fork point is recorded, so merge-cleanup reads it
from the branch's reflog. It takes only slices, needs --run, and refuses
--controller and --spec.

Several issue numbers are one clump: one worker, one workspace, one branch
and one PR that closes all of them. They need --clump, so a stray second
number is refused rather than silently making a clump; --clump with one
number, or with --spec, is refused too. Branch and workspace are implement-<n>
for the lowest number named, whatever order they are typed in, and the brief
carries the whole list, lowest first. The same number twice is refused.

Spec mode (--spec): the brief is `/implement-spec <n> --slots <k> --controller
"<name>"`, a run over a spec issue. Branch and workspace are spec-<n>,
the herdr agent is <repo>-spec-<n>, and --model defaults to opus. --slots is a
positive integer, 5 when omitted, and refused without --spec.

Integration branch: a spec with more than one slice (its sub-issues, open or
closed) has spec-<n> pushed to origin off origin/<default> as its integration
branch; an origin/spec-<n> already there is reused unmoved and the spec run's
workspace starts from it. A one-slice spec gets none. A slice count that
cannot be read refuses.

--branch-only (with --spec) runs that integration-branch step alone, for a spec
run started by typing /implement-spec: it claims nothing, starts no session,
worktree or pane, and prints one line, `integration branch: spec-<n> (created)`,
`(reused)` or `none (1 slice)`. It refuses an issue that is not open and
labelled spec, one with no sub-issue, and a failed push, and takes no other
argument but --repo.

A plain dispatch whose tickets' spec parent <p> (the sub-issue parent link)
has origin/spec-<p> is a slice: its workspace branches from origin/spec-<p>,
git config branch.implement-<n>.base reads spec-<p>, and the brief names
spec-<p> as its PR base and merge-in base, names the per-change command
selector_check.py prints as its run, as for any ticket, and says it runs no
review wave. Every dispatch that creates a branch records the sha it
branched from as git config branch.implement-<n>.forkpoint, which
merge-cleanup reads (#1464). A clump split between bases, or a parent that
cannot be read while some origin/spec-* exists, refuses. Every other ticket
branches from origin/<default> with no base recorded, as before.

A slice's brief also links the spec run's exploration summary (a one-slice
spec's too, found by the ticket's parent when --run is given): the newest
comment on spec #<p>, by an owner, member or collaborator and not minimized,
holding the `<!-- exploration-summary <sha> -->` line that
implement-spec/contradictions.py --comment writes. The brief stamps it "as of
commit <sha>" and says the code wins over it. The report says which was
found: its url, `none on #<p>`, or `not read from #<p> (why)`; neither of the
last two refuses the dispatch.

The controller is --controller, else the herdr agent name of the Claude
session running this (the nearest ancestor process whose
~/.claude/sessions/<pid>.json is live, its procStart matching; its sessionId
looked up in herdr agent list), else that session's name when its agent has
none. The worker resolves the brief's name to a live session name with
resolve-controller before every send. Names can hold spaces, hence the quotes.
resolve-controller, run in a worker's workspace, answers first with the
controller session dispatch recorded for that workspace (when it bears the
name asked for), so a worker agent that shares the controller's name is never
printed in its place.

The report's `send to (SendMessage): <name>` line is the address a controller
passes to SendMessage: the worker's Claude session name, never its herdr agent
name. The lookup is retried for up to 5 s (herdr's read-after-write lag); a
miss after that prints `send to (SendMessage): not registered yet; ListAgents
shows it as implement-<n>-…` (`spec-<n>-…` for a spec run), and the dispatch
still succeeds.

The claim swaps ready-for-agent for in-progress on every ticket in the clump.
A ready-for-human ticket keeps ready-for-human and adds in-progress beside it,
so the live labels still show Chris-merges after the claim, and a second
dispatch still refuses on the held in-progress label. Release on a failed
claim undoes only what the claim did: in-progress off, the ready label back on
for ready-for-agent, and the assignee removed. A claim that fails partway
through a clump releases the tickets it had already claimed, so nothing is
left half-claimed. A claim edit that errors (an HTTP 502, a timeout) may still
have applied: the ticket is read back and, when its claim is on, released too.

A refusal whose cause is a failed read of the named tickets or their blockers
(a timeout or a transport error, never an answer about the ticket) exits 75, `EX_TEMPFAIL`, and names the
failure; a refusal at a cap exits 69 (below); every other refusal exits 1. A
ticket's body read is tried 3 times before it refuses, so one slow read passes
(#2133).

--resume (with --spec) starts a fresh spec-run controller in a spec's kept
workspace: the spec must be labelled in-progress and spec, its `spec-<n>`
workspace and branch must both exist, and the herdr agent must not. Nothing is
claimed, created or released, so a failure leaves the spec in-progress; the
brief ends with a note telling the run to reopen its run file with
`runfile.py resume`. A drain that stopped mid-spec closed the pane and kept
the workspace, and this is how the next drain picks the run back up (#2131).

Dispatches of one repository serialize on a lock held from the first ticket
read to the last claim edit (~/.implement-dispatch-claim-<owner>__<name>.lock,
an OS flock: a run that dies drops it, so no stale lock wedges dispatch). A
dispatch that cannot get it in 90s refuses, printing the holder's pid and
tickets. Each ticket is read again just before its edit, and one taken since
the first read refuses the run and releases only what this run claimed. The
lock is under $HOME, so it serializes dispatches sharing a HOME; a hand claim
or a run under another HOME is caught only by that re-read, which narrows the
window and does not close it.

A ticket with an open blocker is refused: GitHub's own blocked-by edges (every
page), and each #<n> in the ticket's `Blocked by` (the heading or the inline
form, read as implement-spec/frontier.py reads them). A blocker that is
another ticket of the clump, or that landed on the slice's integration branch,
is not one. A blocker that cannot be read, a blocker in another repo, and a
ticket declaring its blockers twice refuse; so does a body that cannot be
read, except on a documentation-labelled ticket, which keeps its
heavy-and-label-kept reading and is checked on GitHub's edges alone.

With --run, an `open-blocker` waiver on a ticket in that run file (`runfile.py
waive`, a controller's ruling) dispatches it despite its open blockers: the
report prints a `waived:` line naming them and the reason, and the brief tells
the worker the reason and not to park on them. It waives only blockers that were read: a
failed read still refuses, and so does a run file whose waivers cannot be read.

A worktree whose root holds a package-lock.json gets `npm ci` right after it is
created (`common/scratch_run.py install`). A failed install fails the dispatch
non-zero with npm's last lines and the command to re-run, leaving the
workspace in place and printing each ticket's release command; a repo with no
lockfile runs no install.

After the brief is sent, the pane is read back (`herdr agent read --source
visible`, up to 5 reads, LANE_BRIEF_POLL_MS apart, 1000 by default) for the
`/implement <n>` or `/implement-spec <n>` line. A pane that never shows it, or
cannot be read, fails the dispatch non-zero but prints no release command: the
worker is already working and may hold the brief, so the tickets stay claimed.
A prompt that stalls (`agent_prompt_stalled`: the brief typed, unsubmitted) gets
Enter resent once and a 30 s wait for the agent to work; if it still is not
working, every claim is released, the pane closed, the workspace kept, and the
exit is non-zero naming the stall.

Every mode refuses when 28 implement sessions are live: herdr agents named
`<repo>-spec-<n>` (spec runs) or `<repo>-<n>` (workers, slices included) that
are not done, plus the dispatches still starting, of any repo
(IMPLEMENT_SESSION_CAP overrides the 28, for tests).
Spec mode refuses when 8 or more spec runs are live, too. A dispatch holds its
slot, a locked file under ~/.implement-dispatch-slots/, until its agent has
started, so dispatches of every repo under one HOME count each other. An agent
list that fails refuses.

A repo declares a worker cap in docs/agents/dispatch.md, read from
origin/<default>: one bullet starting `- **Dispatch cap**` whose text says
`at most <k> workers`. Plain mode refuses when that many of the repo's workers
are live; spec runs do not count, and any other limit the bullet states is the
controller's own to count. A bullet with no such number, or a second bullet,
refuses.

A refusal that only waiting clears (any of the three caps) exits 69,
`EX_UNAVAILABLE`. `implement-dispatch [--repo <path>] --await-slot [--spec <n>]`
dispatches nothing: it returns once the caps that bind a worker have room, or
with --spec those that bind a spec run, counting every 30 s. Still full after
30 minutes, it exits 69 naming the cap; it fails at once when it cannot count.
It takes no other argument.

Refuses, with nothing claimed or created, when any named issue is not open and
labelled exactly one of ready-for-agent and ready-for-human, it carries a held
label (in-progress, needs-info), the same number is named twice, several are
named without --clump, --clump names one or goes with --spec, it has an open
blocker, a cap above is reached, spec mode
names an issue without the spec label or with ready-for-human, with an open
slice (a sub-issue, or a ticket whose body parent line names it) labelled
needs-info (--resume does not check it) or names more
than one, or carries --run, plain mode names one with the spec label, --run
names no run id, no controller is named or
found, the herdr server is not running, claude onboarding is incomplete, the
herdr agent name is taken, or the workspace path or branch already exists.
After the workspace exists, any herdr failure exits non-zero with herdr's own
error and leaves the workspace in place for inspection. There is no
bare-claude fallback.
"#;

fn die(msg: impl AsRef<str>) -> ExitCode {
    eprintln!("implement-dispatch: {}", msg.as_ref());
    ExitCode::FAILURE
}

/// The exit status of a refusal whose cause is a GitHub read that failed (a
/// timeout, a transport error), sysexits.h's `EX_TEMPFAIL`: the ticket was
/// never judged, so a caller may try it again later. Every other refusal is an
/// answer and exits 1. `drain` reads this status, never the message (#2133).
const READ_FAILED_EXIT: u8 = 75;

fn die_read_failed(msg: impl AsRef<str>) -> ExitCode {
    eprintln!("implement-dispatch: {}", msg.as_ref());
    ExitCode::from(READ_FAILED_EXIT)
}

/// Why a blocker check refused: an answer about the ticket, or a read that
/// failed and said nothing about it.
struct Refusal {
    msg: String,
    read_failed: bool,
}

impl Refusal {
    fn answer(msg: impl Into<String>) -> Self {
        Refusal { msg: msg.into(), read_failed: false }
    }
    fn read(msg: impl Into<String>) -> Self {
        Refusal { msg: msg.into(), read_failed: true }
    }
}

fn die_refusal(r: Refusal) -> ExitCode {
    if r.read_failed { die_read_failed(r.msg) } else { die(r.msg) }
}

/// How many times a ticket's body is read before a failed read refuses.
const READ_TRIES: u32 = 3;

/// Issue `n`'s body, tried `READ_TRIES` times with a pause between (a slow
/// GitHub read passes on the second try, #2133). The error names the last
/// failure, its stderr or the bound that fired. `LANE_READ_RETRY_PAUSE_MS`
/// shortens the pause for tests.
fn body_retrying(slug: &str, n: &str) -> Result<String, String> {
    let mut last = String::new();
    for i in 0..READ_TRIES {
        if i > 0 {
            std::thread::sleep(env_ms_or("LANE_READ_RETRY_PAUSE_MS", 2000));
        }
        match lane::issue_state::body_checked(slug, n, gh_query_timeout()) {
            Ok(body) => return Ok(body),
            Err(e) => last = e,
        }
    }
    Err(format!("{} (after {READ_TRIES} tries)", last.trim()))
}

/// What a clump's worker is told beyond `/implement`'s own text. One
/// line, because the brief is one herdr prompt. The per-ticket `Closes #n`
/// wording lives in `implement/SKILL.md` and is not repeated here.
const CLUMP_NOTE: &str = " -- Clump: a blocker that is another ticket of this clump is ignored, so build them in dependency order and do not park; \
per-ticket shas do not survive the squash merge, so pin nothing to a sha of yours; \
the PR-up report is one report for the clump, not one per ticket.";

/// What a resumed spec run's controller is told beyond `/implement-spec`'s own
/// text: its run file is kept, and the run is reopened, not started (#2131).
const RESUME_NOTE: &str = " -- Resumed run: its workspace and run file are kept; implement-spec/SKILL.md § Open the run says how to reopen it.";

struct Args {
    repo: Option<String>,
    model: Option<String>,
    controller: Option<String>,
    /// The run this dispatch belongs to, put in the brief as `--run
    /// <id>` so the worker knows a run file is under it.
    run: Option<String>,
    /// The clump: every ticket named on the command line, in the order
    /// typed. Spec mode's one ticket arrives here too.
    ns: Vec<String>,
    spec: bool,
    slots: Option<String>,
    /// `--clump`: the caller means several numbers to be one worker's work.
    clump: bool,
    /// `--resume`: start a fresh spec-run controller in the spec's kept
    /// workspace, claiming and creating nothing (#2131).
    resume: bool,
    /// `--await-slot`: wait until the caps have room, dispatching nothing.
    await_slot: bool,
    /// `--subagent`: claim a slice and print its prompt for the controller to
    /// start itself, making no workspace and no pane.
    subagent: bool,
    /// `--branch-only`: run a spec's integration-branch step and nothing else.
    branch_only: bool,
}

/// Which run the worker is briefed for: a plain `/implement` ticket, or a
/// `/implement-spec` run over a spec issue with its slot count.
#[derive(Clone, Copy)]
enum Mode {
    Plain,
    Spec { slots: u32 },
}

impl Mode {
    fn default_model(self) -> &'static str {
        match self {
            Mode::Plain => "sonnet",
            Mode::Spec { .. } => "opus",
        }
    }

    fn branch_prefix(self) -> &'static str {
        match self {
            Mode::Plain => "implement",
            Mode::Spec { .. } => "spec",
        }
    }
}

enum Parsed {
    Help,
    Args(Args),
    Err(String),
}

fn is_number(s: &str) -> bool {
    !s.is_empty() && s.chars().all(|c| c.is_ascii_digit())
}

fn parse_args(argv: Vec<String>) -> Parsed {
    let mut repo = None;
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
    Parsed::Args(Args { repo, model, controller, run, ns, spec, slots, clump, resume, await_slot, subagent, branch_only })
}

/// Handles the hidden `--seed-trust <claude.json path> <workspace path>`
/// form: the critical section run under `flock`, standing in for the bash
/// subshell `{ ... } 9>"$lock"`. Sets `.projects[$wt].hasTrustDialogAccepted`
/// to true, preserving everything else in the file and its permissions —
/// bash's `mktemp` starts a replacement file at 0600, so the replacement
/// here matches the original file's mode instead of leaving `fs::write`'s
/// default, which would otherwise widen a 0600 `~/.claude.json` to 0644.
/// `LANE_SEED_TRUST_DELAY_MS`, set only by the concurrency test, holds the
/// critical section open long enough to prove two overlapping dispatches
/// actually serialize on the lock rather than through luck.
fn seed_trust(claude_json: &str, wt: &str) -> ExitCode {
    let fail = || {
        safe_println!("jq could not rewrite {claude_json}");
        ExitCode::FAILURE
    };
    let Ok(raw) = std::fs::read_to_string(claude_json) else { return fail() };
    let mode = std::fs::metadata(claude_json).ok().map(|m| m.permissions().mode());
    let Ok(mut value) = serde_json::from_str::<Value>(&raw) else { return fail() };
    if let Ok(ms) = env::var("LANE_SEED_TRUST_DELAY_MS") {
        if let Ok(ms) = ms.parse() {
            std::thread::sleep(std::time::Duration::from_millis(ms));
        }
    }
    let Some(obj) = value.as_object_mut() else { return fail() };
    let projects = obj.entry("projects").or_insert_with(|| Value::Object(Default::default()));
    let Some(projects) = projects.as_object_mut() else { return fail() };
    let entry = projects.entry(wt.to_string()).or_insert_with(|| Value::Object(Default::default()));
    let Some(entry) = entry.as_object_mut() else { return fail() };
    entry.insert("hasTrustDialogAccepted".to_string(), Value::Bool(true));

    let Ok(rendered) = serde_json::to_string_pretty(&value) else { return fail() };
    let tmp = format!(
        "{claude_json}.tmp-{}-{}",
        std::process::id(),
        std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0)
    );
    if lane::atomic::replace(Path::new(claude_json), Path::new(&tmp), rendered.as_bytes(), mode, |_| {}).is_err() {
        return fail();
    }
    ExitCode::SUCCESS
}

/// How long a dispatch waits for another dispatch of the same repository to
/// finish claiming before it refuses. `LANE_CLAIM_LOCK_WAIT_MS` shortens it
/// for the test that holds the lock.
fn claim_lock_wait() -> std::time::Duration {
    let ms = env::var("LANE_CLAIM_LOCK_WAIT_MS").ok().and_then(|v| v.parse().ok()).unwrap_or(90_000);
    std::time::Duration::from_millis(ms)
}

/// OS-level bound for the `git fetch` inside the claim lock: unlike the
/// plain git calls around it — rev-parse, worktree list, branch checks, all
/// local and fast — fetch hits the network, and a stalled remote pinned the
/// claim lock for this run's whole life, refusing every other dispatch of
/// the repo past the lock wait. `LANE_FETCH_TIMEOUT_MS` shortens it for
/// tests.
fn fetch_timeout() -> std::time::Duration {
    let ms = env::var("LANE_FETCH_TIMEOUT_MS").ok().and_then(|v| v.parse().ok()).unwrap_or(120_000);
    std::time::Duration::from_millis(ms)
}

/// Env-overridden bound, shared by the `git`/`gh` timeout functions below —
/// same pattern as `fetch_timeout`/`claim_lock_wait`, so a test can shorten
/// any of them without waiting out a real-world default.
fn env_ms_or(var: &str, default_ms: u64) -> std::time::Duration {
    let ms = env::var(var).ok().and_then(|v| v.parse().ok()).unwrap_or(default_ms);
    std::time::Duration::from_millis(ms)
}

/// OS-level bound for a local, read-only `git` call (`show-ref`,
/// `symbolic-ref`, `worktree list`, `remote get-url`, `rev-parse
/// --git-path`) — all fast against a healthy repo, so this is generous
/// headroom against a loaded box, not a query's expected latency.
/// `LANE_GIT_QUERY_TIMEOUT_MS` shortens it for tests.
fn git_query_timeout() -> std::time::Duration {
    env_ms_or("LANE_GIT_QUERY_TIMEOUT_MS", 10_000)
}

/// Whether git ignores `path` in the checkout at `primary`. `check-ignore`
/// exits 0 (ignored) or 1 with no output (not ignored); anything else is git
/// failing, reported in git's own words.
fn path_is_ignored(primary: &str, path: &str) -> Result<bool, String> {
    let out = run_timeout("git", &["-C", primary, "check-ignore", "--", path], git_query_timeout())
        .map_err(|e| format!("git check-ignore {path} in {primary} could not run: {e}"))?;
    if out.success {
        Ok(true)
    } else if out.combined.trim().is_empty() {
        Ok(false)
    } else {
        Err(format!("git check-ignore {path} in {primary} failed: {}", out.combined.trim()))
    }
}

/// The report's notes on how the claim treated each ticket's label: a
/// documentation label stripped because the body names code, and a body that
/// could not be read, dispatched heavy. Empty when neither applies.
fn ticket_notes(tickets: &[Ticket]) -> String {
    let stripped: Vec<String> =
        tickets.iter().filter_map(|t| t.stripped_for.as_ref().map(|p| format!("#{} names {p}", t.n))).collect();
    let mut note = if stripped.is_empty() { String::new() } else { format!(", documentation label stripped: {}", stripped.join("; ")) };
    let unread: Vec<String> = tickets.iter().filter(|t| t.body_unreadable).map(|t| format!("#{}", t.n)).collect();
    if !unread.is_empty() {
        note.push_str(&format!(", body unreadable, dispatched heavy: {}", unread.join(" ")));
    }
    note
}

/// Keeps `.claude/worktrees/` out of `git status` in the primary checkout.
/// When git does not already ignore the workspace path, appends
/// `/.claude/worktrees/` to the repo's `info/exclude`: no commit in the target
/// repo, and it holds while another session edits `main`. A path already
/// ignored, by the repo's `.gitignore` or a global one, leaves the file alone.
/// A symlinked `.claude` is the untracked entry `git status` shows, and git
/// will not answer for paths beyond it, so that case checks and excludes
/// `/.claude` itself. Fails, rather than carrying on, when the path is still
/// not ignored after the write: a later `.gitignore` negation outranks
/// `info/exclude`, and a second dispatch finds the line already there.
fn ensure_workspaces_ignored(primary: &str, branch: &str) -> Result<(), String> {
    let symlinked = std::fs::symlink_metadata(Path::new(primary).join(".claude"))
        .map(|m| m.file_type().is_symlink())
        .unwrap_or(false);
    let (path, line) = if symlinked {
        (".claude".to_string(), "/.claude")
    } else {
        (format!(".claude/worktrees/{branch}"), "/.claude/worktrees/")
    };
    if path_is_ignored(primary, &path)? {
        return Ok(());
    }
    let rel = stdout_bounded("git", &["-C", primary, "rev-parse", "--git-path", "info/exclude"], git_query_timeout())?;
    let exclude = Path::new(primary).join(rel.trim());
    let old = match std::fs::read_to_string(&exclude) {
        Ok(t) => t,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => String::new(),
        Err(e) => return Err(format!("could not read {}: {e}", exclude.display())),
    };
    if !old.lines().any(|l| l == line) {
        if let Some(dir) = exclude.parent() {
            std::fs::create_dir_all(dir).map_err(|e| format!("could not create {}: {e}", dir.display()))?;
        }
        let sep = if old.is_empty() || old.ends_with('\n') { "" } else { "\n" };
        std::fs::write(&exclude, format!("{old}{sep}{line}\n")).map_err(|e| format!("could not write {}: {e}", exclude.display()))?;
    }
    if path_is_ignored(primary, &path)? {
        Ok(())
    } else {
        Err(format!("{} lists {line} but git still does not ignore {path}", exclude.display()))
    }
}

/// OS-level bound for a `git` call that mutates the repo (`worktree add`) —
/// looser than `git_query_timeout`, on the same reasoning as
/// `HERDR_MUTATION_TIMEOUT` above: killing one mid-mutation risks a
/// half-registered worktree the next retry then trips over.
/// `LANE_GIT_MUTATION_TIMEOUT_MS` shortens it for tests.
fn git_mutation_timeout() -> std::time::Duration {
    env_ms_or("LANE_GIT_MUTATION_TIMEOUT_MS", 30_000)
}

/// The bound on `npm ci` in a new worktree, passed to `scratch_run.py install`
/// so the script's own failure (npm's tail, the re-run line) is what a slow
/// install reports. `LANE_NODE_INSTALL_TIMEOUT_MS` shortens it for tests.
fn node_install_timeout() -> std::time::Duration {
    env_ms_or("LANE_NODE_INSTALL_TIMEOUT_MS", 900_000)
}

/// OS-level bound for a `gh` read (`issue view`) — a GitHub API round trip,
/// so looser than a local git query. `LANE_GH_QUERY_TIMEOUT_MS` shortens it
/// for tests.
fn gh_query_timeout() -> std::time::Duration {
    env_ms_or("LANE_GH_QUERY_TIMEOUT_MS", 15_000)
}

/// OS-level bound for a `gh` mutation (`issue edit`, the claim and its
/// release) — same reasoning as `gh_query_timeout`.
/// `LANE_GH_MUTATION_TIMEOUT_MS` shortens it for tests.
fn gh_mutation_timeout() -> std::time::Duration {
    env_ms_or("LANE_GH_MUTATION_TIMEOUT_MS", 15_000)
}

/// The per-repository claim lock: held from the first read of a clump's
/// tickets to the last claim edit, so two dispatches naming one ticket
/// serialize and the second reads the first's claim. An OS `flock` on the
/// file, so a run that dies — killed, crashed — drops it and never leaves a
/// lock behind to wedge later dispatches; the file's text is only the note
/// a refused run prints to say who holds it.
struct ClaimLock {
    _file: std::fs::File,
}

impl ClaimLock {
    fn acquire(path: &str, note: &str) -> Result<ClaimLock, String> {
        use std::io::Write;
        let file = std::fs::OpenOptions::new()
            .create(true)
            .truncate(false)
            .read(true)
            .write(true)
            .open(path)
            .map_err(|e| format!("cannot open the claim lock {path}: {e}"))?;
        let deadline = std::time::Instant::now() + claim_lock_wait();
        loop {
            match file.try_lock() {
                Ok(()) => break,
                Err(std::fs::TryLockError::WouldBlock) if std::time::Instant::now() < deadline => {
                    std::thread::sleep(std::time::Duration::from_millis(50));
                }
                Err(std::fs::TryLockError::WouldBlock) => {
                    let holder = std::fs::read_to_string(path).unwrap_or_default();
                    let holder = if holder.trim().is_empty() { "holder's note not written" } else { holder.trim() };
                    return Err(format!("another dispatch holds the claim lock {path} ({holder}); it releases when that run exits"));
                }
                Err(std::fs::TryLockError::Error(e)) => return Err(format!("cannot lock {path}: {e}")),
            }
        }
        let mut f = &file;
        let _ = file.set_len(0);
        let _ = writeln!(f, "{note}");
        Ok(ClaimLock { _file: file })
    }
}

const IDENTITY_GUARD: &str = include_str!("../../hooks/commit-identity-guard.sh");
const GUARD_NAME: &str = "commit-identity-guard";
/// The stable name a displaced foreign `pre-commit` is moved to — the one
/// source for this name; the wrapper text below is built from it rather than
/// hard-coding a second copy, so the two can never drift apart.
const PRE_COMMIT_FOREIGN: &str = "pre-commit.foreign";

/// The pre-push half of the guard: the pre-commit guard above only
/// fires on `git commit`, so a rebase or cherry-pick that replays a commit
/// under a different identity — exactly what the lane's mandated
/// rebase-onto-default before every push can do — never goes through
/// `git commit` at all, and slips past it. This re-checks every commit about
/// to be pushed, on the same checkout-configured-email rule and the same
/// `COMMIT_IDENTITY_OVERRIDE` escape.
// Note: the installed wrapper text in `hook_wrapper` still says the
// guard's "zero-ref refusal" backs up the buffering copy. That refusal is gone
// (an empty ref list passes); the wrapper's own failed-copy exit is the net. The
// text is left as is because `is_ours` matches it byte for byte.
const PUSH_GUARD: &str = include_str!("../../hooks/commit-identity-guard-pre-push.sh");
const PUSH_GUARD_NAME: &str = "commit-identity-guard-pre-push";
const PRE_PUSH_FOREIGN: &str = "pre-push.foreign";

/// One hook slot the lane owns: its wrapper, the foreign hook moved aside, and
/// the guard the wrapper runs. `buffer_stdin` is true only for pre-push, whose
/// ref list arrives on stdin; see `hook_wrapper`.
struct HookSlot {
    slot: &'static str,
    foreign_name: &'static str,
    guard_name: &'static str,
    guard_content: &'static str,
    buffer_stdin: bool,
}

const HOOK_SLOTS: [HookSlot; 2] = [
    HookSlot { slot: "pre-commit", foreign_name: PRE_COMMIT_FOREIGN, guard_name: GUARD_NAME, guard_content: IDENTITY_GUARD, buffer_stdin: false },
    HookSlot { slot: "pre-push", foreign_name: PRE_PUSH_FOREIGN, guard_name: PUSH_GUARD_NAME, guard_content: PUSH_GUARD, buffer_stdin: true },
];

/// What the lane installs as a hook slot (`pre-commit`, `pre-push`). Never a
/// substring or a text match on the *foreign* hook it replaces (a hook that
/// only echoed the guard's name, called it on an unreachable branch, or
/// suppressed its exit with `|| true` all read as "invokes the guard" under
/// a substring check). The wrapper runs whatever it displaced first —
/// preserving that hook's own behavior — then always runs the guard itself,
/// outside the displaced hook's own text, so nothing in that text can
/// suppress the guard's exit code. Ownership of the slot is byte-identity
/// with this exact text — never a marker or any other text match on the
/// *current* file either: a marker-based check reopens that very hole,
/// since a foreign hook that merely carries the marker phrase in a comment
/// would then read as "ours" and skip the takeover — the guard installs
/// nowhere and never runs. A stale prior version of this text (from an
/// earlier build of the lane) is therefore foreign too and gets displaced
/// like any other hook; running it via the wrapper is harmless, since the
/// earlier pre-commit wrapper's only body was `exec
/// ".../commit-identity-guard"`. Both hook slots share this one wrapper
/// shape — the guard name and the foreign-displacement name are its only
/// per-slot parameters, plus `buffer_stdin` for pre-push. A `pre-push`
/// hook's ref list arrives on stdin, not in `"$@"` (git pre-push protocol)
/// — sharing that one stream naively between a displaced foreign hook and
/// the guard means a foreign hook that reads stdin (a real check, not only
/// a spoof) drains it before the guard ever sees a line, and the guard's
/// empty `while read` then exits 0 having refused nothing (verified with a
/// stdin-reading foreign hook: the guard saw 0 refs). `buffer_stdin` copies
/// stdin to a temp file first and feeds that file to both, so draining one
/// read cannot starve the other. `pre-commit` never gets this treatment: git
/// does not feed it anything on stdin, and reading stdin there risks hanging
/// an interactive `git commit` on the open terminal — so its wrapper, and
/// its exec of the guard, stay exactly the original two-argument-free shape
/// (byte-identical to the earlier build, which matters for `is_ours` below
/// on an already-dispatched repo).
fn hook_wrapper(guard_name: &str, foreign_name: &str, buffer_stdin: bool) -> String {
    if buffer_stdin {
        format!(
            "#!/bin/sh\n# lane commit-identity guard wrapper (#934, hardened against a foreign hook that only appears to call the guard — #1009). The ref list this hook receives arrives on stdin (#1006): buffered to a temp file first so a foreign hook that reads it cannot starve the guard of it. Never `exec`s the guard here (unlike the pre-commit branch below) — `exec` replaces the shell image, so the `trap ... EXIT` cleaning up the buffer would never fire on the success path and every push would leak one file in $TMPDIR. The buffering copy's own exit status is checked (#1006 review finding): a copy that fails partway (disk full, an I/O error) after writing one or more complete ref lines would otherwise hand both the foreign hook and the guard a truncated-but-nonempty ref list — the guard's zero-ref refusal never fires on that, and a replayed commit on the ref that got cut off pushes through unchecked. Fail closed instead.\ndir=\"$(dirname \"$0\")\"\nstdin_buf=\"$(mktemp)\" || exit 1\ntrap 'rm -f \"$stdin_buf\"' EXIT\ncat >\"$stdin_buf\" || {{ echo \"commit-identity-guard: could not buffer the pre-push ref list; refusing the push\" >&2; exit 1; }}\nif [ -e \"$dir/{foreign_name}\" ]; then\n  \"$dir/{foreign_name}\" \"$@\" <\"$stdin_buf\" || exit $?\nfi\n\"$dir/{guard_name}\" \"$@\" <\"$stdin_buf\"\n"
        )
    } else {
        format!(
            "#!/bin/sh\n# lane commit-identity guard wrapper (#934, hardened against a foreign hook that only appears to call the guard — #1009)\ndir=\"$(dirname \"$0\")\"\nif [ -e \"$dir/{foreign_name}\" ]; then\n  \"$dir/{foreign_name}\" \"$@\" || exit $?\nfi\nexec \"$dir/{guard_name}\"\n"
        )
    }
}

/// Writes `text` to `path` as an executable, via temp file + rename so a
/// commit racing the write never runs a truncated script, and never a window
/// where `path` is briefly absent: `rename` replaces it in one step,
/// whatever was there before. Verifies the bit stuck rather than assuming
/// `set_permissions` and the filesystem agree.
fn write_executable(path: &Path, text: &str) -> Result<(), String> {
    let tmp = path.with_file_name(format!("{}.lane-{}", path.file_name().and_then(|n| n.to_str()).unwrap_or("hook"), std::process::id()));
    lane::atomic::replace(path, &tmp, text.as_bytes(), Some(0o755), |_| {}).map_err(|e| format!("cannot install {}: {e}", path.display()))?;
    let mode = std::fs::metadata(path).map_err(|e| format!("cannot stat {}: {e}", path.display()))?.permissions().mode();
    if mode & 0o111 == 0 {
        return Err(format!("installed {} but it is not executable (mode {mode:o})", path.display()));
    }
    Ok(())
}

/// True when `found` is `wrapper`, or differs from it only in the wording of
/// the lane's comment on line 2: the same code, installed by a build that
/// described it otherwise. Displacing that copy to the foreign name would make
/// it run the foreign name, itself.
fn is_this_wrapper(found: &[u8], wrapper: &str) -> bool {
    let code = |text: &[u8]| text.split(|&b| b == b'\n').skip(2).map(<[u8]>::to_vec).collect::<Vec<_>>();
    is_stale_lane_wrapper(found) && code(found) == code(wrapper.as_bytes())
}

/// Installs one half of the commit-identity guard (pre-commit, pre-push)
/// into the hooks dir `dir`, which the caller has already created. The
/// guard script always goes to `<dir>/<guard_name>` (refreshed in place,
/// and verified executable). `<dir>/<slot>` becomes the lane's own wrapper
/// unconditionally: whatever is there when it is not `is_this_wrapper` of
/// `hook_wrapper(guard_name, foreign_name, buffer_stdin)` is foreign — trusted by its
/// presence, never by what it claims to be — and is copied aside
/// to `<dir>/<foreign_name>` (the original left in place until
/// `write_executable`'s atomic rename replaces it, so there is never a
/// moment with no hook at that slot at all), forced executable (git silently
/// ignores a hook without the bit, and the earlier accepted-hook path never
/// checked it), and left for the wrapper to run before it always runs the
/// guard itself. A `<foreign_name>` slot already holding a *different*
/// foreign hook refuses rather than silently overwriting whatever it held —
/// that can only mean something installed a new hook over the lane's
/// wrapper since the last dispatch, and only a human can say which one
/// should survive. Worktrees share the primary's hooks dir, so one install
/// covers them all, and the call site holds the claim lock so two
/// dispatches of the same repo can't race each other's takeover. Ownership
/// is taken once: a slot that already holds the current
/// wrapper is not displaced again, so a repeat dispatch does not
/// re-displace an already-displaced hook — but it is still rewritten through
/// `write_executable`, so a lost executable bit is repaired.
fn install_hook_slot(dir: &str, slot: &str, foreign_name: &str, guard_name: &str, guard_content: &str, buffer_stdin: bool) -> Result<(), String> {
    let path = Path::new(dir).join(slot);
    let foreign_path = Path::new(dir).join(foreign_name);
    let wrapper = hook_wrapper(guard_name, foreign_name, buffer_stdin);
    let current = std::fs::read(&path);
    let exists = match &current {
        Ok(_) => true,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => false,
        Err(e) => return Err(format!("cannot read {}: {e}", path.display())),
    };
    let is_ours = current.as_ref().is_ok_and(|b| is_this_wrapper(b, &wrapper));
    if exists && !is_ours {
        let foreign_bytes = current.as_ref().expect("exists implies Ok");
        match std::fs::read(&foreign_path) {
            Ok(already_there) if &already_there != foreign_bytes => {
                return Err(format!(
                    "{} already holds a different foreign hook than the one now at {}; something installed a new {slot} here since the last dispatch — resolve by hand (merge or remove {}) before dispatching again",
                    foreign_path.display(),
                    path.display(),
                    foreign_path.display()
                ));
            }
            Ok(_) => {}
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
            Err(e) => return Err(format!("cannot read {}: {e}", foreign_path.display())),
        }
        std::fs::write(&foreign_path, foreign_bytes).map_err(|e| format!("cannot copy {} aside to {}: {e}", path.display(), foreign_path.display()))?;
        let mut perms =
            std::fs::metadata(&foreign_path).map_err(|e| format!("cannot stat {}: {e}", foreign_path.display()))?.permissions();
        perms.set_mode(0o755);
        std::fs::set_permissions(&foreign_path, perms).map_err(|e| format!("cannot chmod {}: {e}", foreign_path.display()))?;
        safe_println!(
            "implement-dispatch: took ownership of {} — the foreign hook that was there is preserved, executable, at {}",
            path.display(),
            foreign_path.display()
        );
    }
    write_executable(&Path::new(dir).join(guard_name), guard_content)?;
    write_executable(&path, &wrapper)?;
    Ok(())
}

/// When `core.hooksPath` is set for `primary`, the sentence naming it, where
/// it came from and the command that unsets it: git resolves the hooks dir
/// to that path, so a value left over from another environment
/// (`/home/agent/.git-no-hooks`) fails as a bare permission error. `None`
/// when it is not set or the lookup fails — the refusal then stands as it
/// was.
fn hooks_path_hint(primary: &str) -> Option<String> {
    let text = quiet_stdout_bounded(
        "git",
        &["-C", primary, "config", "--show-origin", "--show-scope", "--get", "core.hooksPath"],
        git_query_timeout(),
    )
    .ok()??;
    let mut cols = text.trim_end().splitn(3, '\t');
    let (scope, origin, value) = (cols.next()?, cols.next()?, cols.next()?);
    let quoted = format!("'{}'", primary.replace('\'', "'\\''"));
    let unset = match scope {
        "local" => format!("git -C {quoted} config --unset core.hooksPath"),
        "worktree" => format!("git -C {quoted} config --worktree --unset core.hooksPath"),
        "global" => "git config --global --unset core.hooksPath".to_string(),
        "system" => "sudo git config --system --unset core.hooksPath".to_string(),
        _ => return Some(format!("core.hooksPath is set to {value} ({scope}, {origin}) and cannot be unset from a config file")),
    };
    Some(format!("core.hooksPath is set to {value} ({scope}, {origin}); if that path belongs to another environment, unset it: {unset}"))
}

fn with_hooks_path_hint(msg: String, primary: &str) -> String {
    match hooks_path_hint(primary) {
        Some(hint) => format!("{msg} — {hint}"),
        None => msg,
    }
}

/// Proves `dir` takes a new file by writing and removing one, so a hooks dir
/// that exists but is not ours to write (another user's, a read-only mount)
/// refuses here with the hint rather than later as a bare `cannot install`.
fn hooks_dir_is_writable(dir: &str) -> std::io::Result<()> {
    let probe = Path::new(dir).join(format!(".lane-probe-{}", std::process::id()));
    std::fs::write(&probe, b"")?;
    std::fs::remove_file(&probe)
}

/// The repo's own pre-commit framework config, relative to the checkout.
const PRE_COMMIT_CONFIG: &str = ".pre-commit-config.yaml";
/// The line `pre-commit install` writes into every script it owns.
const PRE_COMMIT_SCRIPT_MARK: &str = "File generated by pre-commit";
/// The phrase every wrapper this lane installed carries, so a `<slot>.legacy`
/// holding one is the lane's wrapper that `pre-commit install` moved aside.
const LANE_WRAPPER_MARK: &str = "lane commit-identity guard wrapper";

/// The foreign hook a repo with a `.pre-commit-config.yaml` gets in `slot`
/// (#1641): the guard wrapper stays the slot's owner and runs this like any
/// foreign hook, so pre-commit never owns `.git/hooks`. It hands pre-commit the
/// arguments and stdin git gave the slot through `hook-impl`, the entry point
/// pre-commit's own installed script uses, because `pre-commit run` takes
/// neither pre-push's remote arguments nor its ref list. A missing `pre-commit`
/// fails the hook, naming the tool (`hook-impl` as pre-commit 4.7.0 has it, the
/// version this was checked against), and so does a checkout with no config (no
/// `--skip-on-missing-config`): a hook that did not run never passes.
fn pre_commit_runner(slot: &str) -> String {
    format!(
        "#!/bin/sh\n# lane: runs this repo's {PRE_COMMIT_CONFIG} hooks for the {slot} slot (#1641). The lane's guard wrapper owns the slot and calls this; pre-commit never owns .git/hooks.\nif ! command -v pre-commit >/dev/null 2>&1; then\n  echo \"lane {slot} hook: the 'pre-commit' tool is not on PATH, but this repo has a {PRE_COMMIT_CONFIG}; refusing rather than pass as if its hooks had run. Install pre-commit (for example: uv tool install pre-commit).\" >&2\n  exit 1\nfi\nexec pre-commit hook-impl --config={PRE_COMMIT_CONFIG} --hook-type={slot} -- \"$@\"\n"
    )
}

/// The refusal for a hooks dir pre-commit has taken over, or `None`. Checked
/// before anything is written, only for a repo that has a config: pre-commit's
/// own script in the slot or the displaced-hook name, or the lane's wrapper
/// moved to `<slot>.legacy`, is what `pre-commit install` leaves, and running
/// on top of it loops (`bug: pre-commit's script is installed in migration
/// mode`) without the guard ever running.
fn pre_commit_takeover(dir: &str, slot: &str) -> Option<String> {
    let has = |name: &str, mark: &str| std::fs::read(Path::new(dir).join(name)).is_ok_and(|b| String::from_utf8_lossy(&b).contains(mark));
    let found = if has(slot, PRE_COMMIT_SCRIPT_MARK) {
        slot.to_string()
    } else if has(&format!("{slot}.legacy"), LANE_WRAPPER_MARK) {
        format!("{slot}.legacy")
    } else {
        return None;
    };
    Some(format!(
        "{dir}/{found} shows `pre-commit install` took over the {slot} slot, which the lane's guard owns; fix: run `pre-commit uninstall -t pre-commit -t pre-push` in this repo, then re-run the dispatch (the lane runs the repo's {PRE_COMMIT_CONFIG} hooks itself)"
    ))
}

/// True for a wrapper an earlier build of the lane installed: its text opens
/// with the lane's own two lines, which a user's hook has no reason to carry.
/// Such a file is the lane's to replace; any other hook is not.
fn is_stale_lane_wrapper(bytes: &[u8]) -> bool {
    bytes.starts_with(format!("#!/bin/sh\n# {LANE_WRAPPER_MARK}").as_bytes())
}

/// Refuses, before anything is written, when the runner's name or the slot
/// holds a hook the lane may not replace (#1641). Allowed in the foreign
/// name: the runner itself, pre-commit's own generated script (what
/// `pre-commit install` left there, which the runner supersedes and
/// `pre-commit install` regenerates), and a stale lane wrapper. Allowed in the
/// slot: the current wrapper and a stale one. Anything else is a user's hook,
/// and one foreign name cannot hold both it and the runner.
fn check_pre_commit_runner(dir: &str, slot: &str, foreign_name: &str, guard_name: &str, buffer_stdin: bool) -> Result<(), String> {
    let runner = pre_commit_runner(slot);
    let wrapper = hook_wrapper(guard_name, foreign_name, buffer_stdin);
    let replaceable = |b: &[u8]| is_stale_lane_wrapper(b);
    for (name, ours, may_be_pre_commits) in [(foreign_name, runner.as_bytes(), true), (slot, wrapper.as_bytes(), false)] {
        let p = Path::new(dir).join(name);
        match std::fs::read(&p) {
            Ok(b) if b == ours || replaceable(&b) || (may_be_pre_commits && String::from_utf8_lossy(&b).contains(PRE_COMMIT_SCRIPT_MARK)) => {}
            Ok(_) => {
                return Err(format!(
                    "{} already holds a hook of its own, so the repo's {PRE_COMMIT_CONFIG} cannot run from {slot}; resolve by hand (move it into the repo's pre-commit config, or remove it) before dispatching again",
                    p.display()
                ));
            }
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
            Err(e) => return Err(format!("cannot read {}: {e}", p.display())),
        }
    }
    Ok(())
}

/// Writes the runner over whatever `check_pre_commit_runner` allowed in the
/// foreign name, and replaces a stale lane wrapper in the slot with the
/// current one, so `install_hook_slot` does not displace it onto the runner.
fn install_pre_commit_runner(dir: &str, slot: &str, foreign_name: &str, guard_name: &str, buffer_stdin: bool) -> Result<(), String> {
    write_executable(&Path::new(dir).join(foreign_name), &pre_commit_runner(slot))?;
    let slot_path = Path::new(dir).join(slot);
    if std::fs::read(&slot_path).is_ok_and(|b| is_stale_lane_wrapper(&b)) {
        write_executable(&slot_path, &hook_wrapper(guard_name, foreign_name, buffer_stdin))?;
    }
    Ok(())
}

/// A repo that dropped its config no longer gets its runner's failure on every
/// commit: the runner this lane wrote is removed, a hook of anyone else's kept.
fn remove_stale_pre_commit_runner(dir: &str, slot: &str, foreign_name: &str) {
    let p = Path::new(dir).join(foreign_name);
    if std::fs::read(&p).is_ok_and(|b| b == pre_commit_runner(slot).as_bytes()) {
        let _ = std::fs::remove_file(p);
    }
}

/// Whether the repo has a pre-commit config: in the primary checkout, or on
/// `origin/main` / `origin/master`, which a worktree is cut from. The checkout
/// alone misses a primary left on an older branch, and then no runner is
/// installed and the repo's hooks never run.
fn has_pre_commit_config(primary: &str) -> bool {
    Path::new(primary).join(PRE_COMMIT_CONFIG).is_file()
        || ["origin/main", "origin/master"].iter().any(|r| {
            quiet_ok_bounded("git", &["-C", primary, "cat-file", "-e", &format!("{r}:{PRE_COMMIT_CONFIG}")], git_query_timeout()).unwrap_or(false)
        })
}

/// Proves the hooks git runs in the worktree `wt` are the guard (#2421). The
/// install goes to the hooks dir the primary checkout resolves; a relative
/// `core.hooksPath` or a config that differs by worktree sends the worker's
/// commits to another one, where nothing checks them.
fn check_worktree_hooks(wt: &str) -> Result<(), String> {
    let dir = quiet_stdout_bounded("git", &["-C", wt, "rev-parse", "--path-format=absolute", "--git-path", "hooks"], git_query_timeout())?
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .ok_or_else(|| with_hooks_path_hint(format!("cannot resolve the hooks dir of {wt}"), wt))?;
    let fault = |name: &str, is_it: &dyn Fn(&[u8]) -> bool| {
        let path = Path::new(&dir).join(name);
        match (std::fs::metadata(&path), std::fs::read(&path)) {
            (Ok(m), Ok(_)) if m.permissions().mode() & 0o111 == 0 => Some("is not executable".to_string()),
            (Ok(_), Ok(b)) if !is_it(&b) => Some("is not the lane's".to_string()),
            (Ok(_), Ok(_)) => None,
            (Err(e), _) | (_, Err(e)) => Some(format!("cannot be read ({e})")),
        }
    };
    for &HookSlot { slot, foreign_name, guard_name, guard_content, buffer_stdin } in &HOOK_SLOTS {
        let wrapper = hook_wrapper(guard_name, foreign_name, buffer_stdin);
        let found = fault(slot, &|b| is_this_wrapper(b, &wrapper))
            .map(|why| (slot, why))
            .or_else(|| fault(guard_name, &|b| b == guard_content.as_bytes()).map(|why| (guard_name, why)));
        if let Some((name, why)) = found {
            let msg = format!("{dir}/{name} {why}, so the commit-identity guard would not check a commit in {wt}");
            return Err(match relative_hooks_path(wt) {
                Some(value) => format!("{msg} — core.hooksPath is relative ({value}), so each worktree has its own hooks dir"),
                None => with_hooks_path_hint(msg, wt),
            });
        }
    }
    Ok(())
}

/// The `core.hooksPath` git reads in `dir` when it is relative: it then names a
/// different dir in every worktree.
fn relative_hooks_path(dir: &str) -> Option<String> {
    let value = quiet_stdout_bounded("git", &["-C", dir, "config", "--get", "core.hooksPath"], git_query_timeout()).ok()??;
    let value = value.trim();
    (!value.is_empty() && !value.starts_with('/') && !value.starts_with('~')).then(|| value.to_string())
}

/// Installs both halves of the commit-identity guard: pre-commit and
/// pre-push. The pre-commit guard alone never fires on a rebase or
/// cherry-pick that replays a commit under a different identity, and the
/// lane rebases onto the default branch before every push — so the pre-push
/// half is what actually stops a replayed foreign-email commit from ever
/// reaching `git push`, where that failure begins.
fn install_identity_guard(primary: &str) -> Result<(), String> {
    // Bounded so a timeout reports itself as one rather than folding into
    // the same "cannot resolve" message a real git failure already gets
    // from `quiet_stdout_timeout`.
    let dir = quiet_stdout_bounded("git", &["-C", primary, "rev-parse", "--path-format=absolute", "--git-path", "hooks"], git_query_timeout())?
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .ok_or_else(|| with_hooks_path_hint(format!("cannot resolve the hooks dir of {primary}"), primary))?;
    std::fs::create_dir_all(&dir)
        .and_then(|()| hooks_dir_is_writable(&dir))
        .map_err(|e| with_hooks_path_hint(format!("cannot use {dir} as the hooks dir: {e}"), primary))?;
    let with_config = has_pre_commit_config(primary);
    if with_config {
        // Every slot is checked before any is written, so a refusal on pre-push
        // does not leave pre-commit half installed.
        for &HookSlot { slot, foreign_name, guard_name, buffer_stdin, .. } in &HOOK_SLOTS {
            if let Some(refusal) = pre_commit_takeover(&dir, slot) {
                return Err(refusal);
            }
            check_pre_commit_runner(&dir, slot, foreign_name, guard_name, buffer_stdin)?;
        }
    }
    for &HookSlot { slot, foreign_name, guard_name, guard_content, buffer_stdin } in &HOOK_SLOTS {
        if with_config {
            install_pre_commit_runner(&dir, slot, foreign_name, guard_name, buffer_stdin)?;
        } else {
            remove_stale_pre_commit_runner(&dir, slot, foreign_name);
        }
        install_hook_slot(&dir, slot, foreign_name, guard_name, guard_content, buffer_stdin)?;
    }
    Ok(())
}

/// `implement-spec/runfile.py`'s run-id grammar, `[A-Za-z0-9][A-Za-z0-9._-]*`
/// with no `..`: the id names the run file, and it rides in a one-line brief
/// where a space or quote would split it.
fn valid_run_id(s: &str) -> bool {
    let mut chars = s.chars();
    chars.next().is_some_and(|c| c.is_ascii_alphanumeric())
        && chars.all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-'))
        && !s.contains("..")
}

/// Where `implement-spec/runfile.py` keeps run `id`: `$SPEC_RUN_CACHE_DIR` when
/// set and non-empty, with a leading `~` expanded, else `~/.cache/spec-run`.
fn run_file_path(id: &str) -> PathBuf {
    let home = env::var("HOME").unwrap_or_default();
    let dir = match env::var("SPEC_RUN_CACHE_DIR") {
        Ok(d) if d == "~" => home,
        Ok(d) if d.starts_with("~/") => format!("{home}{}", &d[1..]),
        Ok(d) if !d.is_empty() => d,
        _ => format!("{home}/.cache/spec-run"),
    };
    Path::new(&dir).join(format!("{id}.json"))
}

/// The reason of the run file's `open-blocker` waiver for ticket `n`, if it
/// records one (`implement-spec/runfile.py waive`). A file with no `waivers`
/// key has none. A list that cannot be read is an `Err`, never "no waiver".
fn open_blocker_waiver(run_id: &str, n: &str) -> Result<Option<String>, String> {
    let file = run_file_path(run_id);
    let bad = |why: String| format!("could not read the waivers in {}: {why}", file.display());
    let text = std::fs::read_to_string(&file).map_err(|e| bad(e.to_string()))?;
    let run: Value = serde_json::from_str(&text).map_err(|e| bad(e.to_string()))?;
    let Some(waivers) = run.get("waivers") else { return Ok(None) };
    let waivers = waivers.as_array().ok_or_else(|| bad("`waivers` is not a list".to_string()))?;
    for w in waivers {
        let (Some(ticket), Some(hold), Some(reason)) = (w["ticket"].as_u64(), w["hold"].as_str(), w["reason"].as_str()) else {
            return Err(bad(format!("not a waiver: {w}")));
        };
        // The reason rides in the one-line brief.
        if reason.contains(['\n', '\r']) {
            return Err(bad(format!("not a one-line reason: {w}")));
        }
        if hold == "open-blocker" && ticket.to_string() == n {
            return Ok(Some(reason.to_string()));
        }
    }
    Ok(None)
}

fn valid_slug(s: &str) -> bool {
    let mut parts = s.splitn(2, '/');
    let (Some(a), Some(b)) = (parts.next(), parts.next()) else { return false };
    !a.is_empty() && !b.is_empty() && !a.contains(':') && !b.contains(':') && !b.contains('/')
}

/// One ticket of the clump, as the refusal pass read it: which ready label
/// its claim swaps (a `ready-for-human` one keeps its own), and whether its
/// label makes this a docs-only build.
struct Ticket {
    n: String,
    ready: &'static str,
    chris_merges: bool,
    documentation: bool,
    /// The code path the body names on a ticket that carries `documentation`:
    /// the label is stripped at claim and the tier goes heavy.
    stripped_for: Option<String>,
    /// The body could not be read on a `documentation` ticket: heavy, but the
    /// label stays, since a failed `gh` call is no evidence it was wrong.
    body_unreadable: bool,
}

/// The `gh issue edit` that undoes one ticket's claim: in-progress off, the
/// ready label back on for a `ready-for-agent` ticket — a `ready-for-human`
/// one never lost it — and the assignee the claim added removed. Both the
/// automatic rollback of a half-made claim and the release line a failure
/// past the claim prints are this, so the two can never drift.
fn release_args<'a>(t: &'a Ticket, slug: &'a str) -> Vec<&'a str> {
    let mut args = vec!["issue", "edit", &t.n, "--repo", slug, "--remove-label", "in-progress"];
    if !t.chris_merges {
        args.extend(["--add-label", t.ready]);
    }
    args.extend(["--remove-assignee", "@me"]);
    args
}

/// Undoes the claims this run made, one `gh issue edit` per ticket, saying
/// how to re-run any release that fails. Only tickets in `claimed` — never
/// one this run did not set.
/// Whether every release succeeded.
fn release_claimed(claimed: &[&Ticket], slug: &str) -> bool {
    let mut all = true;
    for done in claimed {
        let release = release_args(done, slug);
        if !matches!(run_timeout("gh", &release, gh_mutation_timeout()), Ok(o) if o.success) {
            eprintln!("implement-dispatch: could not release #{}; re-run: gh {}", done.n, release.join(" "));
            all = false;
        }
    }
    all
}

/// The claimed clump: what a failure past the claim needs to say how to
/// release it, and where the workspace would be if it exists.
struct Claim<'a> {
    tickets: &'a [Ticket],
    slug: &'a str,
    wt: &'a Path,
}

impl Claim<'_> {
    fn fail(&self, what: &str, out: &str) -> ExitCode {
        eprintln!("implement-dispatch: {what} failed: {out}");
        if self.wt.exists() {
            eprintln!("workspace left in place at {}", self.wt.display());
        }
        // One line per ticket: the whole clump was claimed, so the whole
        // clump has to be released.
        for t in self.tickets {
            eprintln!("release the ticket: gh {}", release_args(t, self.slug).join(" "));
        }
        ExitCode::FAILURE
    }

    /// Runs one post-claim step: on success, the combined output; on
    /// failure, prints via `fail` and returns it as the process exit code.
    /// A `flock` timeout exits non-zero with nothing on either stream —
    /// bash's own subshell said so explicitly, so an empty failure here
    /// gets the same wording instead of a silent trailing colon.
    fn step(&self, what: &str, res: std::io::Result<CommandOutput>, empty_timeout: Option<&str>) -> Result<String, ExitCode> {
        match res {
            Ok(o) if o.success => Ok(o.combined),
            Ok(o) if o.combined.is_empty() => {
                Err(self.fail(what, empty_timeout.unwrap_or("(no output)")))
            }
            Ok(o) => Err(self.fail(what, &o.combined)),
            Err(e) => Err(self.fail(what, &e.to_string())),
        }
    }
}

/// Where a dispatch's workspace branches from.
enum Base {
    /// `origin/<default>`, the base of an ordinary dispatch. A spec run
    /// lands here only with one slice, which is what it prints.
    Default,
    /// A spec run with more than one slice: its workspace branch `spec-<n>`
    /// is the integration branch, `created` here off `origin/<default>` and
    /// pushed, or found on origin already and reused from there unmoved.
    Integration { created: bool },
    /// A slice of spec `#<spec>`, whose `origin/spec-<spec>` exists: it
    /// branches from there and lands there.
    Slice { spec: String },
}

/// What a slice's worker is told beyond `/implement`'s own text: the base
/// for everything it would otherwise point at the default branch.
fn slice_note(spec: &str) -> String {
    format!(
        " -- Slice of spec #{spec}: your base is spec-{spec}, never the default branch: merge origin/spec-{spec} in, \
run what python3 ~/.agents/skills/implement/selector_check.py command --root . --slice --base origin/spec-{spec} prints as your one suite run \
(it prints none in a repo that declares its CI runs the seam), as any ticket does, open the PR with gh pr create --base spec-{spec}; \
a slice runs no review wave, since the spec is reviewed once on spec-{spec}."
    )
}

/// The clump as a report names it: `#395 #396`.
fn numbered(ns: &[String]) -> String {
    ns.iter().map(|n| format!("#{n}")).collect::<Vec<_>>().join(" ")
}

/// The newest exploration summary posted on spec `#<spec>`, as (commit sha,
/// comment url): a comment by a trusted author, not minimized, holding the
/// `<!-- exploration-summary <sha> -->` line `contradictions.py --comment`
/// writes. The trusted authors are those of the ticket render in
/// `implement/SKILL.md` § The brief: a change to one is a change to both.
/// `Ok(None)` is a spec read and found without one.
fn exploration_summary(slug: &str, spec: &str) -> Result<Option<(String, String)>, String> {
    let raw = stdout_bounded("gh", &["issue", "view", spec, "--repo", slug, "--json", "comments"], gh_query_timeout())?;
    let json: Value = serde_json::from_str(&raw).map_err(|_| format!("gh answered {raw:?}, not JSON"))?;
    let comments = json.get("comments").and_then(Value::as_array).ok_or_else(|| "gh answered no comments list".to_string())?;
    Ok(comments.iter().rev().find_map(|c| {
        let trusted = matches!(json_str(c, &["authorAssociation"]), Some("OWNER" | "MEMBER" | "COLLABORATOR"));
        if !trusted || c.get("isMinimized").and_then(Value::as_bool) == Some(true) {
            return None;
        }
        let sha = json_str(c, &["body"])?.lines().find_map(|l| {
            let sha = l.trim_end().strip_prefix("<!-- exploration-summary ")?.strip_suffix(" -->")?;
            (sha.len() == 40 && sha.chars().all(|c| c.is_ascii_hexdigit())).then(|| sha.to_string())
        })?;
        Some((sha, json_str(c, &["url"])?.to_string()))
    }))
}

/// Records `spec-<spec>` as the base of the slice's `branch`, in the primary
/// checkout's config; the branch need not exist yet.
fn record_base(primary: &str, branch: &str, spec: &str) -> std::io::Result<CommandOutput> {
    run_timeout("git", &["-C", primary, "config", &format!("branch.{branch}.base"), &format!("spec-{spec}")], git_query_timeout())
}

/// A plain dispatch's one-line brief, what a pane is prompted with and what
/// `--subagent` prints. A subagent's controller is the bare word `subagent`;
/// a session name is quoted, since it can hold spaces.
/// The notes this run read, each empty or ` -- `-led, for the brief's tail.
struct Notes<'a> {
    summary: &'a str,
    waived: &'a str,
}

fn plain_brief(args: &Args, ns: &[String], tickets: &[Ticket], tier: &str, controller: &str, base: &Base, notes: &Notes) -> String {
    let controller = if args.subagent { controller.to_string() } else { format!("\"{controller}\"") };
    // The whole clump, lowest first: the worker builds every ticket in it and
    // its one PR closes them all.
    let marker = if tickets.iter().any(|t| t.chris_merges) { " --chris-merges" } else { "" };
    let run_flag = args.run.as_ref().map_or_else(String::new, |id| format!(" --run {id}"));
    let base_note = match base {
        Base::Slice { spec } => slice_note(spec),
        _ => String::new(),
    };
    // Only a clump carries the note: a lone ticket has no internal blockers,
    // no sibling shas and one report already.
    let note = if ns.len() > 1 { CLUMP_NOTE } else { "" };
    let Notes { summary, waived } = notes;
    format!("/implement {} --tier {tier} --controller {controller}{marker}{run_flag}{base_note}{summary}{note}{waived}", ns.join(" "))
}

/// How many slices spec `#<n>` has: its sub-issues, open or closed, the
/// links `/to-tickets` makes. A read that fails refuses: an unread count is
/// not "one slice".
fn slice_count(slug: &str, n: &str) -> Result<u64, String> {
    let out = quiet_stdout_bounded(
        "gh",
        &["issue", "view", n, "--repo", slug, "--json", "subIssuesSummary", "-q", ".subIssuesSummary.total"],
        gh_query_timeout(),
    )?;
    let text = out.ok_or_else(|| format!("cannot read the slices of #{n} (gh issue view --json subIssuesSummary failed)"))?;
    text.trim().parse().map_err(|_| format!("cannot read the slices of #{n}: gh answered {text:?}, not a count"))
}

/// The open slices of spec `#<n>` labelled needs-info, by number: its
/// sub-issues, and an unlinked ticket whose body parent line names it, as
/// `drain` reads them (#2335). A read that fails, a row missing a field, or a
/// sub-issue listing that is not the `total` rows the spec counts is an `Err`:
/// a slice nobody could read is not a slice that waits on nothing.
fn needs_info_slices(slug: &str, n: &str, total: u64) -> Result<Vec<u64>, String> {
    let fail = |why: String| format!("cannot read the slices' labels of #{n}: {why}");
    let spec: u64 = n.parse().map_err(|_| fail(format!("{n:?} is not an issue number")))?;
    let rows = |path: String| -> Result<Vec<Value>, String> {
        let fail_read = |why: String| fail(format!("{why}, reading {path}"));
        let out = quiet_stdout_bounded("gh", &["api", "--paginate", "--slurp", &path], gh_query_timeout())
            .map_err(fail_read)?
            .ok_or_else(|| fail_read("gh api failed".into()))?;
        let pages: Vec<Vec<Value>> = serde_json::from_str(&out).map_err(|e| fail_read(format!("gh answered something other than pages of issues ({e})")))?;
        // An empty listing is one empty page, so no page at all is no answer.
        if pages.is_empty() {
            return Err(fail_read("gh answered no page".into()));
        }
        Ok(pages.into_iter().flatten().collect())
    };
    let linked = rows(format!("repos/{slug}/issues/{n}/sub_issues"))?;
    if linked.len() as u64 != total {
        return Err(fail(format!("gh listed {} sub-issues where the spec counts {total}", linked.len())));
    }
    let mut held = Vec::new();
    let mut seen = Vec::new();
    for row in &linked {
        let (Some(number), Some(state), Some(labels)) = (row["number"].as_u64(), row["state"].as_str(), row["labels"].as_array()) else {
            return Err(fail(format!("a sub-issue with no number, state or labels: {row}")));
        };
        seen.push(number);
        if state == "open" && labels.iter().any(|l| l["name"].as_str() == Some("needs-info")) {
            held.push(number);
        }
    }
    for row in rows(format!("repos/{slug}/issues?state=open&per_page=100&labels=needs-info"))? {
        // The issues endpoint lists PRs too, and a PR is no slice.
        if !row["pull_request"].is_null() {
            continue;
        }
        // A null body is GitHub's empty one; a row with no body key is not.
        let (Some(number), Some(body)) = (row["number"].as_u64(), row.get("body").filter(|b| b.is_string() || b.is_null())) else {
            return Err(fail(format!("a needs-info issue with no number or body: {row}")));
        };
        if seen.contains(&number) || !matches!(body_parent(body.as_str().unwrap_or(""), slug), BodyParent::Here(p) if p == spec) {
            continue;
        }
        // The sub-issue link outranks the body line, as in frontier.py.
        if parent_of(slug, &number.to_string()).map_err(fail)?.is_none_or(|p| p == n) {
            held.push(number);
        }
    }
    held.sort_unstable();
    Ok(held)
}

/// Whether `origin/<branch>` exists, as of this run's fetch.
fn remote_branch_exists(primary: &str, branch: &str) -> Result<bool, String> {
    quiet_ok_bounded("git", &["-C", primary, "show-ref", "-q", "--verify", &format!("refs/remotes/origin/{branch}")], git_query_timeout())
}

/// The GitHub `owner/name` of `primary`'s origin.
fn github_slug(primary: &str) -> Result<String, ExitCode> {
    let slug = git_origin::origin_slug_timeout(Path::new(primary), git_query_timeout()).map_err(die)?.unwrap_or_default();
    if !valid_slug(&slug) {
        return Err(die(format!("origin in {primary} names no GitHub owner/name")));
    }
    Ok(slug)
}

fn fetch_origin(primary: &str) -> Result<(), ExitCode> {
    let bound = fetch_timeout();
    if !quiet_ok_timeout("git", &["-C", primary, "fetch", "-q", "--prune", "origin"], bound) {
        return Err(die(format!("git fetch failed or exceeded its {bound:?} bound in {primary}")));
    }
    Ok(())
}

/// The slice count of spec `#<n>`, never zero.
fn required_slice_count(slug: &str, n: &str) -> Result<u64, String> {
    match slice_count(slug, n)? {
        // A spec is labelled when /to-tickets slices it, so no sub-issue
        // means slices it never linked, not a spec with none.
        0 => Err(format!(
            "#{n} has no sub-issues; run /to-tickets to slice it, or link slices already filed (gh issue edit {n} --repo {slug} --add-sub-issue <slice>), and dispatch again"
        )),
        slices => Ok(slices),
    }
}

/// What a spec of `slices` slices builds on, as of this run's fetch: the
/// `branch` already on origin, a new one for more than one slice, else the
/// default branch.
fn integration_base(primary: &str, branch: &str, slices: u64) -> Result<Base, String> {
    Ok(if remote_branch_exists(primary, branch)? {
        Base::Integration { created: false }
    } else if slices > 1 {
        Base::Integration { created: true }
    } else {
        Base::Default
    })
}

/// Pushes `src` to origin as `branch`. A plain push, never forced: a branch
/// someone pushed since the fetch is refused here rather than overwritten.
fn push_integration_branch(primary: &str, src: &str, branch: &str, timeout: Duration) -> std::io::Result<CommandOutput> {
    run_timeout("git", &["-C", primary, "push", "-q", "origin", &format!("{src}:refs/heads/{branch}")], timeout)
}

/// The line that says what a spec run's integration branch is.
fn integration_line(branch: &str, base: &Base) -> Option<String> {
    match base {
        Base::Integration { created } => Some(format!("integration branch: {branch} ({})", if *created { "created" } else { "reused" })),
        Base::Default => Some("integration branch: none (1 slice)".to_string()),
        Base::Slice { .. } => None,
    }
}

/// `--spec <n> --branch-only`: leaves spec `#<n>`'s integration branch on
/// origin as a spec dispatch would, and does nothing else.
fn branch_step(repo: &str, n: &str) -> Result<(), ExitCode> {
    let listing = worktree::list_timeout(repo, git_query_timeout()).map_err(die)?;
    let primary = listing.primary().to_string();
    let slug = github_slug(&primary)?;
    let issue = match lane::issue_state::read_timeout(&slug, n, gh_query_timeout()) {
        Ok(Some(issue)) if issue.state == "OPEN" => issue,
        Ok(_) => return Err(die(format!("#{n} is not an open issue"))),
        Err(e) => return Err(die_read_failed(e)),
    };
    if !issue.has_label("spec") {
        return Err(die(format!("#{n} is not labelled spec")));
    }
    let slices = required_slice_count(&slug, n).map_err(die)?;
    fetch_origin(&primary)?;
    let branch = format!("spec-{n}");
    let base = integration_base(&primary, &branch, slices).map_err(die)?;
    if let Base::Integration { created: true } = base {
        let default = git_origin::default_branch_timeout(Path::new(&primary), git_query_timeout()).map_err(die)?;
        match push_integration_branch(&primary, &format!("refs/remotes/origin/{default}"), &branch, fetch_timeout()) {
            Ok(o) if o.success => {}
            Ok(o) => return Err(die(format!("pushing the integration branch failed: {}", o.combined))),
            Err(e) => return Err(die(format!("pushing the integration branch failed: {e}"))),
        }
    }
    if let Some(line) = integration_line(&branch, &base) {
        safe_println!("{line}");
    }
    Ok(())
}

/// The parent issue of `#<n>` by the sub-issue link, `None` for gh's own 404
/// (no parent). Any other failure refuses: a call that did not answer is not
/// an answer of "no parent".
fn parent_of(slug: &str, n: &str) -> Result<Option<String>, String> {
    let out = run_timeout("gh", &["api", &format!("repos/{slug}/issues/{n}/parent"), "--jq", ".number"], gh_query_timeout())
        .map_err(|e| format!("cannot read the parent of #{n}: {e}"))?;
    let text = out.combined.trim();
    match out.success {
        true if !text.is_empty() && text.chars().all(|c| c.is_ascii_digit()) => Ok(Some(text.to_string())),
        true => Err(format!("cannot read the parent of #{n}: gh answered {text:?}, not an issue number")),
        false if text.contains("(HTTP 404)") => Ok(None),
        false => Err(format!("cannot read the parent of #{n}: {text}")),
    }
}

/// What a ticket body's parent line says.
enum BodyParent {
    /// No issue is declared as a parent.
    Absent,
    /// An issue is declared, none this reader can place in this repo.
    Unresolved,
    /// This repo's issue of this number.
    Here(u64),
}

/// The parent issue a ticket body declares, the way `/to-tickets` writes one:
/// a `Part of #<n>` line, a `Part of` line linking this repo's issue, or a
/// `#<n>` or such link under a `Parent` heading. Quoted lines are skipped.
///
/// `Here` is the number `implement-spec/frontier.py`'s `_parent_number`
/// returns: a change to one is a change to both. The other two split
/// differently from its `None` and its raise: an empty or prose `Parent`
/// section is `Absent` here and raises there, and a prose `Part of` line
/// mentioning a `#<n>` is `Unresolved` here and `None` there.
fn body_parent(body: &str, slug: &str) -> BodyParent {
    let leading_number = |s: &str| -> Option<u64> {
        let end = s.find(|c: char| !c.is_ascii_digit()).unwrap_or(s.len());
        let word_ends = !s[end..].starts_with(|c: char| c.is_alphanumeric() || c == '_');
        s[..end].parse().ok().filter(|_| word_ends)
    };
    let link = format!("https://github.com/{slug}/issues/").to_ascii_lowercase();
    let (mut in_parent, mut unresolved) = (false, false);
    for line in visible_lines(body) {
        let t = line.trim_start_matches(' ');
        let lower = t.to_ascii_lowercase();
        let part = line.len() - t.len() <= 3
            && lower.strip_prefix("part of").is_some_and(|r| !r.starts_with(|c: char| c.is_alphanumeric() || c == '_'));
        if part {
            let rest = &t["part of".len()..];
            let spaced = rest.trim_start();
            if let Some(n) = spaced.strip_prefix('#').filter(|_| spaced.len() < rest.len()).and_then(leading_number) {
                return BodyParent::Here(n);
            }
        }
        if let Some(heading) = heading_text(line) {
            in_parent = heading.eq_ignore_ascii_case("parent");
            continue;
        }
        if !part && !in_parent {
            continue;
        }
        if let Some(n) = lower.match_indices(&link).find_map(|(i, _)| leading_number(&lower[i + link.len()..])) {
            return BodyParent::Here(n);
        }
        if in_parent {
            if let Some(n) = bare_refs(&without_links(t)).first().and_then(|r| r.parse().ok()) {
                return BodyParent::Here(n);
            }
        }
        let names_issue = |sep: &str| t.match_indices(sep).any(|(i, _)| t[i + sep.len()..].starts_with(|c: char| c.is_ascii_digit()));
        unresolved |= names_issue("#") || names_issue("/issues/");
    }
    if unresolved { BodyParent::Unresolved } else { BodyParent::Absent }
}

/// `line` less its Markdown links and bare URLs, whose `#<n>` is not a
/// reference of the line's own.
fn without_links(line: &str) -> String {
    let mut text = line.to_string();
    while let Some((open, mid)) = text.find("](").and_then(|mid| text[..mid].rfind('[').map(|open| (open, mid))) {
        let Some(close) = text[mid..].find(')') else { break };
        text.replace_range(open..=mid + close, " ");
    }
    text.split_whitespace().map(|w| w.find("http://").or_else(|| w.find("https://")).map_or(w, |i| &w[..i])).collect::<Vec<_>>().join(" ")
}

/// A plain dispatch's base: `Slice` when every ticket's spec parent has an
/// integration branch on origin, `Default` when none does, refused when the
/// clump is split between bases. No `origin/spec-*` at all means no ticket
/// can be a slice of one, so the parent is never asked for.
fn slice_base(primary: &str, slug: &str, ns: &[String]) -> Result<Base, String> {
    let refs = stdout_bounded("git", &["-C", primary, "for-each-ref", "--format=%(refname:strip=3)", "refs/remotes/origin/spec-*"], git_query_timeout())?;
    let integration: Vec<&str> = refs.lines().collect();
    if integration.is_empty() {
        return Ok(Base::Default);
    }
    let mut bases: Vec<Option<String>> = Vec::new();
    for n in ns {
        let parent = match parent_of(slug, n)? {
            Some(p) => Some(p),
            None => {
                // frontier.py reads a body's parent line as a slice too; a
                // slice declared only there would be built off the default
                // branch here, so it refuses instead of guessing.
                let body = lane::issue_state::body_timeout(slug, n, gh_query_timeout())?
                    .ok_or_else(|| format!("cannot read the body of #{n} to check it names no parent"))?;
                if !matches!(body_parent(&body, slug), BodyParent::Absent) {
                    return Err(format!(
                        "#{n} names a parent in its body but has no sub-issue link; link it (gh issue edit <parent> --repo {slug} --add-sub-issue {n}) and dispatch again"
                    ));
                }
                None
            }
        };
        bases.push(parent.filter(|p| integration.contains(&format!("spec-{p}").as_str())));
    }
    if bases.windows(2).any(|w| w[0] != w[1]) {
        let each: Vec<String> =
            ns.iter().zip(&bases).map(|(n, b)| format!("#{n} on {}", b.as_ref().map_or("the default branch".to_string(), |p| format!("spec-{p}")))).collect();
        return Err(format!("a clump builds on one base: {}", each.join(", ")));
    }
    Ok(match bases.into_iter().next().flatten() {
        Some(spec) => Base::Slice { spec },
        None => Base::Default,
    })
}

/// Fenced, indented and blockquoted lines are quotation, never a ticket's own
/// declaration. A port of `implement-spec/frontier.py`'s `visible()`: a
/// change to one is a change to both.
fn visible_lines(body: &str) -> Vec<&str> {
    let mut out = Vec::new();
    let mut fence: Option<(char, usize)> = None;
    for line in body.lines() {
        let t = line.trim_start_matches(' ');
        let indent = line.len() - t.len();
        let run = |c: char| t.chars().take_while(|x| *x == c).count();
        let marker = if indent <= 3 { ['`', '~'].into_iter().find(|c| run(*c) >= 3).map(|c| (c, run(c))) } else { None };
        match (fence, marker) {
            (None, Some(m)) => fence = Some(m),
            (None, None) => {
                let quoted = line.starts_with("    ") || line.starts_with('\t') || (indent <= 3 && t.starts_with('>'));
                if !quoted {
                    out.push(line);
                }
            }
            // A closer carries no info string and is at least as long.
            (Some((c, n)), Some((mc, mn))) if mc == c && mn >= n && t[mn..].trim().is_empty() => fence = None,
            (Some(_), _) => {}
        }
    }
    out
}

/// An ATX heading (up to three spaces of indent): its text, else `None`.
fn heading_text(line: &str) -> Option<&str> {
    let t = line.trim_start_matches(' ');
    let hashes = t.chars().take_while(|c| *c == '#').count();
    ((line.len() - t.len()) <= 3 && (1..=6).contains(&hashes) && t[hashes..].starts_with([' ', '\t']) && !t[hashes..].trim().is_empty())
        .then(|| t[hashes..].trim())
}

/// The rest of an inline `Blocked by: ...` / `**Blocked by:** ...` line.
fn inline_blocked_by(line: &str) -> Option<String> {
    let t = line.trim_start_matches(' ');
    if line.len() - t.len() > 3 || t.starts_with('\t') {
        return None;
    }
    let skip = |s: &'static str, t: &str| -> String { t.trim_start_matches(|c: char| s.contains(c)).to_string() };
    let mut rest = t.strip_prefix("**").or_else(|| t.strip_prefix("__")).or_else(|| t.strip_prefix(['*', '_'])).unwrap_or(t).trim_start_matches([' ', '\t']).to_string();
    let lower = rest.to_lowercase();
    if !lower.starts_with("blocked by") {
        return None;
    }
    rest = rest["blocked by".len()..].to_string();
    rest = skip(" \t:*_", &rest);
    Some(rest.trim().to_string())
}

/// What a ticket's body declares about its blockers.
#[derive(Debug, PartialEq)]
enum Declared {
    /// No `Blocked by` of any form: silence, not "none".
    Silent,
    /// More than one declaration: which is the ticket's own cannot be told.
    Ambiguous,
    /// The one declaration's text.
    Text(String),
}

/// `implement-spec/frontier.py`'s `blocked_by_section`, ported: the lines
/// under a `## Blocked by` heading up to the next heading, or the rest of an
/// inline `Blocked by:` line in the preamble. A change to one is a change to
/// both.
fn declared_blockers(body: &str) -> Declared {
    let lines = visible_lines(body);
    let mut answers: Vec<String> = Vec::new();
    for (i, l) in lines.iter().enumerate() {
        if heading_text(l).is_some_and(|h| h.trim_end_matches(':').trim().eq_ignore_ascii_case("blocked by")) {
            let section: Vec<&str> = lines[i + 1..].iter().copied().take_while(|r| heading_text(r).is_none()).collect();
            answers.push(section.join("\n").trim().to_string());
        }
    }
    for l in &lines {
        if heading_text(l).is_some() {
            break;
        }
        if let Some(text) = inline_blocked_by(l) {
            answers.push(text);
        }
    }
    match answers.len() {
        0 => Declared::Silent,
        1 => Declared::Text(answers.remove(0)),
        _ => Declared::Ambiguous,
    }
}

/// The bare `#<n>` references in a declaration's text: not `a/b#7`, not
/// inside a word.
fn bare_refs(text: &str) -> Vec<String> {
    let mut refs: Vec<String> = Vec::new();
    let bytes = text.as_bytes();
    for (i, b) in bytes.iter().enumerate() {
        if *b != b'#' {
            continue;
        }
        let prev_ok = i == 0 || !(bytes[i - 1].is_ascii_alphanumeric() || matches!(bytes[i - 1], b'_' | b'/' | b'#' | b'-'));
        let digits: String = text[i + 1..].chars().take_while(char::is_ascii_digit).collect();
        if prev_ok && !digits.is_empty() && !refs.contains(&digits) {
            refs.push(digits);
        }
    }
    refs
}

/// The ticket numbers whose PR merged into `spec-<p>`: each merged PR's bare
/// `Closes #<n>` body lines, as `implement-spec/frontier.py`'s `fetch_landed`
/// reads them (GitHub's closing references stay empty for a PR into a
/// non-default branch). A slice merged there stays open until the
/// integration PR closes it, so open alone would stall every dependent slice
/// of the run.
fn landed_on(slug: &str, spec: &str) -> Result<Vec<String>, String> {
    let bodies = quiet_stdout_bounded(
        "gh",
        &["pr", "list", "--repo", slug, "--base", &format!("spec-{spec}"), "--state", "merged", "--limit", "500", "--json", "body", "--jq", ".[].body"],
        gh_query_timeout(),
    )?
    .ok_or_else(|| format!("could not read the PRs merged into spec-{spec}, so landed blockers cannot be told from open ones"))?;
    let mut landed: Vec<String> = Vec::new();
    for line in bodies.lines() {
        let l = line.trim();
        if let Some(n) = l.get(..7).filter(|h| h.eq_ignore_ascii_case("closes ")).and_then(|_| l[7..].trim().strip_prefix('#')) {
            if !n.is_empty() && n.chars().all(|c| c.is_ascii_digit()) {
                landed.push(n.to_string());
            }
        }
    }
    Ok(landed)
}

/// The open issues that block `n`: GitHub's own dependency edges (open
/// blockers only, every page), and each `#<m>` its declared `Blocked by`
/// names that is open now. A blocker that is another ticket of this clump, or
/// that landed on the slice's integration branch, is met. Any read that fails
/// is an `Err`, and so is a declaration that cannot be told apart from
/// another: a blocker nobody could read is not "none". A blocker in another
/// repo is returned as `owner/name#<n>`, never matched against a bare number.
fn open_blockers(slug: &str, n: &str, body: Option<&str>, clump: &[String], landed: &[String]) -> Result<Vec<String>, Refusal> {
    let jq = format!(
        ".[] | select(.state == \"open\") | if (.repository_url | endswith(\"/repos/{slug}\")) then (.number | tostring) else ((.repository_url | sub(\".*/repos/\"; \"\")) + \"#\" + (.number | tostring)) end"
    );
    let native = quiet_stdout_bounded(
        "gh",
        &["api", "--paginate", &format!("repos/{slug}/issues/{n}/dependencies/blocked_by"), "--jq", &jq],
        gh_query_timeout(),
    )
    .map_err(Refusal::read)?
    .ok_or_else(|| Refusal::read(format!("could not read #{n}'s blockers from GitHub")))?;
    let mut open: Vec<String> = native.split_whitespace().map(str::to_string).collect();
    let refs = match body.map(declared_blockers) {
        Some(Declared::Text(t)) => bare_refs(&t),
        Some(Declared::Ambiguous) => return Err(Refusal::answer(format!("#{n} declares its blockers more than once, so which is its own cannot be told; leave one `Blocked by`"))),
        Some(Declared::Silent) | None => Vec::new(),
    };
    for r in refs {
        if open.contains(&r) || landed.contains(&r) {
            continue;
        }
        match lane::issue_state::read_timeout(slug, &r, gh_query_timeout()).map_err(Refusal::read)? {
            Some(i) if i.state == "OPEN" => open.push(r),
            Some(_) => {}
            None => return Err(Refusal::read(format!("#{n} names blocker #{r}, which could not be read"))),
        }
    }
    open.retain(|b| b != n && !clump.contains(b) && !landed.contains(b));
    Ok(open)
}

/// What a refusal on a held `in-progress` label adds for a `--spec` dispatch:
/// the spec's open integration PR, when a spec run has already got that far.
/// Empty for a plain dispatch. A failed lookup says so, never reads as "no PR".
fn claimed_pr_note(slug: &str, n: &str, mode: Mode) -> String {
    if !matches!(mode, Mode::Spec { .. }) {
        return String::new();
    }
    let branch = format!("spec-{n}");
    let listed = quiet_stdout_bounded(
        "gh",
        &["pr", "list", "--repo", slug, "--head", &branch, "--state", "open", "--json", "number,state", "--jq", r#".[] | "\(.number) \(.state)""#],
        gh_query_timeout(),
    );
    match listed {
        Ok(Some(out)) => match out.split_whitespace().next() {
            Some(pr) => format!("; a spec run has claimed it and its integration PR #{pr} is open"),
            None => "; a spec run has claimed it (no open integration PR)".to_string(),
        },
        Ok(None) => "; its integration PR could not be looked up (gh pr list failed)".to_string(),
        Err(e) => format!("; its integration PR could not be looked up ({e})"),
    }
}

/// How many spec runs the box may hold before a new `--spec` dispatch
/// refuses. Each is an opus session that fans out its own workers; 23 at once
/// took load to 59 on 32 cores (#1904).
const SPEC_RUN_CAP: usize = 8;

/// How many implement sessions, spec runs and workers of any mode alike, the
/// box may hold: the session cap `implement/SKILL.md` § The PR names (#2152).
/// `IMPLEMENT_SESSION_CAP` overrides it for tests.
const SESSION_CAP: usize = 28;

fn session_cap() -> Result<usize, String> {
    match env::var("IMPLEMENT_SESSION_CAP") {
        Err(env::VarError::NotPresent) => Ok(SESSION_CAP),
        Ok(v) => v.parse().map_err(|_| format!("IMPLEMENT_SESSION_CAP is not a number: '{v}'")),
        Err(e) => Err(format!("IMPLEMENT_SESSION_CAP cannot be read: {e}")),
    }
}

/// The exit status of a refusal that only waiting clears: the session cap, or
/// a repo's declared worker cap. sysexits.h's `EX_UNAVAILABLE`. `drain` reads
/// this status, never the message, and waits with `--await-slot`.
const AT_CAP_EXIT: u8 = 69;

fn die_at_cap(msg: impl AsRef<str>) -> ExitCode {
    eprintln!("implement-dispatch: {}", msg.as_ref());
    ExitCode::from(AT_CAP_EXIT)
}

/// What a herdr agent name says it is: an implement session is a spec run,
/// `<repo>-spec-<n>`, or a worker, `<repo>-<n>`, as this command names them.
#[derive(PartialEq)]
enum Session {
    SpecRun,
    Worker,
}

fn session_kind(name: &str) -> Option<Session> {
    let (head, n) = name.rsplit_once('-')?;
    if head.is_empty() || n.is_empty() || !n.chars().all(|c| c.is_ascii_digit()) {
        return None;
    }
    Some(if head.ends_with("-spec") { Session::SpecRun } else { Session::Worker })
}

/// The herdr agent name made of the checkout named `repo_name` and `suffix`
/// (`-<n>` or `-spec-<n>`): the repo's name is cut so the whole fits herdr's
/// 32 characters.
fn agent_name(repo_name: &str, suffix: &str) -> String {
    let cut = 32usize.saturating_sub(suffix.len());
    let repo_part: String = repo_name.chars().take(cut).collect();
    format!("{repo_part}{suffix}")
}

/// Whether `name` is an implement worker of the checkout named `repo_name`:
/// exactly the name this command gives ticket `<n>` there, so never a spec
/// run's `-spec-<n>`.
fn is_worker_of(name: &str, repo_name: &str) -> bool {
    session_kind(name).is_some() && name.rsplit_once('-').is_some_and(|(_, n)| agent_name(repo_name, &format!("-{n}")) == name)
}

/// Where a dispatch that passed the caps holds its slot until its herdr agent
/// exists: one file per agent name, `flock`ed by the dispatch, so a dispatch
/// that dies frees the slot by dying.
fn slot_dir() -> PathBuf {
    PathBuf::from(env::var("HOME").unwrap_or_default()).join(".implement-dispatch-slots")
}

/// The lock over counting the live sessions and taking a slot, box-wide: two
/// dispatches never both count the same free slot.
fn cap_lock() -> Result<ClaimLock, String> {
    let path = format!("{}/.implement-dispatch-cap.lock", env::var("HOME").unwrap_or_default());
    ClaimLock::acquire(&path, &format!("pid {} counting sessions", std::process::id()))
}

/// The agent names of the dispatches that hold a slot now. A file nobody
/// locks is a dead dispatch's, and is removed. Anything that cannot be read
/// is an `Err`, never an empty set. Call under `cap_lock`.
fn held_slots() -> Result<Vec<String>, String> {
    let dir = slot_dir();
    let cannot = |e: std::io::Error| format!("{} cannot be read, so the dispatches in flight cannot be counted: {e}", dir.display());
    let entries = match std::fs::read_dir(&dir) {
        Ok(e) => e,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(Vec::new()),
        Err(e) => return Err(cannot(e)),
    };
    let mut held = Vec::new();
    for entry in entries {
        let path = entry.map_err(cannot)?.path();
        let file = match std::fs::File::open(&path) {
            Ok(f) => f,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => continue,
            Err(e) => return Err(cannot(e)),
        };
        match file.try_lock() {
            Ok(()) => {
                let _ = std::fs::remove_file(&path);
            }
            Err(std::fs::TryLockError::WouldBlock) => held.extend(path.file_name().map(|n| n.to_string_lossy().into_owned())),
            Err(std::fs::TryLockError::Error(e)) => return Err(cannot(e)),
        }
    }
    Ok(held)
}

/// The names of the implement sessions on the box: every herdr agent of a
/// fresh `agent list` that is one and is not `done`, plus every slot held by
/// a dispatch whose agent is not up yet. An idle one still counts: it sits
/// idle while its slices or its reviewers run. A listing that fails is an
/// `Err`, never zero. The slots are read first, so a dispatch that finishes in
/// between shows in one or the other.
fn live_sessions() -> Result<Vec<String>, String> {
    let mut names = held_slots()?;
    let out = quiet_stdout_timeout("herdr", &["agent", "list"], HERDR_QUERY_TIMEOUT)
        .ok_or("herdr agent list failed or timed out, so the live implement sessions cannot be counted")?;
    let agents = herdr::parse_agents(&out).ok_or("herdr agent list gave output of an unexpected shape, so the live implement sessions cannot be counted")?;
    for a in agents.iter().filter(|a| a.status() != "done") {
        if session_kind(a.name()).is_some() && !names.iter().any(|n| n == a.name()) {
            names.push(a.name().to_string());
        }
    }
    Ok(names)
}

const DISPATCH_DOC: &str = "docs/agents/dispatch.md";

/// The worker cap `text` declares: the `at most <k> workers` of its one
/// `- **Dispatch cap**` bullet, continuation lines included. No such bullet is
/// no cap. A bullet that states no number, or a second bullet, is an `Err`: a
/// cap that cannot be read is never read as none.
fn parse_worker_cap(text: &str) -> Result<Option<usize>, String> {
    let mut bullets: Vec<String> = Vec::new();
    let mut inside = false;
    for line in text.lines() {
        if line.starts_with("- **Dispatch cap**") {
            bullets.push(line.to_string());
            inside = true;
        } else if inside && line.starts_with([' ', '\t']) {
            if let Some(b) = bullets.last_mut() {
                b.push(' ');
                b.push_str(line.trim());
            }
        } else {
            inside = false;
        }
    }
    let bullet = match bullets.as_slice() {
        [] => return Ok(None),
        [one] => one,
        _ => return Err(format!("{DISPATCH_DOC} has more than one `- **Dispatch cap**` bullet; leave one")),
    };
    let words: Vec<&str> = bullet.split_whitespace().collect();
    words
        .windows(4)
        .find(|w| w[0] == "at" && w[1] == "most" && w[3].starts_with("workers"))
        .and_then(|w| w[2].parse().ok())
        .map(Some)
        .ok_or_else(|| format!("{DISPATCH_DOC}'s `- **Dispatch cap**` bullet states no `at most <k> workers`"))
}

/// The worker cap the repo declares on `origin/<default>`, never the primary
/// checkout's tree. A file that is not there is no cap; a git call that fails
/// is an `Err`.
fn declared_worker_cap(primary: &str, default: &str) -> Result<Option<usize>, String> {
    let rev = format!("origin/{default}");
    let listed = stdout_bounded("git", &["-C", primary, "ls-tree", "--name-only", &rev, "--", DISPATCH_DOC], git_query_timeout())?;
    if listed.trim().is_empty() {
        return Ok(None);
    }
    let text = stdout_bounded("git", &["-C", primary, "show", &format!("{rev}:{DISPATCH_DOC}")], git_query_timeout())?;
    parse_worker_cap(&text)
}

/// Which cap a new session of `repo_name` would break, as the refusal to
/// print; `None` when there is room. The spec-run cap binds a spec run,
/// `worker_cap` a worker.
fn over_cap(live: &[String], mode: Mode, repo_name: &str, worker_cap: Option<usize>) -> Result<Option<String>, String> {
    let specs = live.iter().filter(|a| session_kind(a) == Some(Session::SpecRun)).count();
    if matches!(mode, Mode::Spec { .. }) && specs >= SPEC_RUN_CAP {
        return Ok(Some(format!("{specs} spec runs are live, at the cap of {SPEC_RUN_CAP}; dispatch again when one lands")));
    }
    let cap = session_cap()?;
    if live.len() >= cap {
        return Ok(Some(format!("{} implement sessions are live, at the cap of {cap}; dispatch again when one lands", live.len())));
    }
    if let (Mode::Plain, Some(cap)) = (mode, worker_cap) {
        let workers = live.iter().filter(|n| is_worker_of(n, repo_name)).count();
        if workers >= cap {
            return Ok(Some(format!(
                "{workers} {repo_name} workers are live, at the cap of {cap} that {DISPATCH_DOC} declares; dispatch again when one lands"
            )));
        }
    }
    Ok(None)
}

/// Counts the live sessions under the cap lock and says which cap a new
/// session of the checkout at `primary` would break. The lock comes back with
/// the answer, so a caller takes its slot before another dispatch counts.
fn check_caps(primary: &str, default: &str, mode: Mode) -> Result<(ClaimLock, Option<String>), String> {
    let repo_name = Path::new(primary).file_name().and_then(|f| f.to_str()).unwrap_or("");
    let worker_cap = match mode {
        Mode::Plain => declared_worker_cap(primary, default)?,
        Mode::Spec { .. } => None,
    };
    let lock = cap_lock()?;
    let why = over_cap(&live_sessions()?, mode, repo_name, worker_cap)?;
    Ok((lock, why))
}

/// A held slot file, removed when this value drops.
struct Slot {
    path: PathBuf,
    _file: std::fs::File,
}

impl Drop for Slot {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(&self.path);
    }
}

fn take_slot(agent: &str) -> Result<Slot, String> {
    let dir = slot_dir();
    std::fs::create_dir_all(&dir).map_err(|e| format!("cannot create {}: {e}", dir.display()))?;
    let path = dir.join(agent);
    let file = std::fs::OpenOptions::new()
        .create(true)
        .truncate(false)
        .write(true)
        .open(&path)
        .map_err(|e| format!("cannot open the slot file {}: {e}", path.display()))?;
    file.try_lock().map_err(|e| format!("cannot hold the slot file {}: {e}", path.display()))?;
    Ok(Slot { path, _file: file })
}

/// How often `--await-slot` counts again. `LANE_SLOT_POLL_MS` shortens it for
/// tests.
fn slot_poll() -> Duration {
    env_ms_or("LANE_SLOT_POLL_MS", 30_000)
}

/// How long one `--await-slot` waits before it gives up with `AT_CAP_EXIT`, so
/// a box that stays full is said again and again, never waited on in silence.
/// `LANE_SLOT_WAIT_MS` shortens it for tests.
fn slot_wait() -> Duration {
    env_ms_or("LANE_SLOT_WAIT_MS", 30 * 60 * 1000)
}

/// `--await-slot`: return once a dispatch of this repo would pass the caps. It
/// takes no slot, so the dispatch that follows counts again. A count that
/// cannot be taken fails at once; caps still reached after `slot_wait` exit
/// `AT_CAP_EXIT`, naming the one reached.
fn await_slot(repo: &str, mode: Mode) -> Result<(), ExitCode> {
    let primary = worktree::list_timeout(repo, git_query_timeout()).map_err(die)?.primary().to_string();
    let default = git_origin::default_branch_timeout(Path::new(&primary), git_query_timeout()).map_err(die)?;
    let (wait, started) = (slot_wait(), std::time::Instant::now());
    loop {
        let (lock, why) = check_caps(&primary, &default, mode).map_err(die)?;
        drop(lock);
        let Some(why) = why else { return Ok(()) };
        if started.elapsed() >= wait {
            return Err(die_at_cap(format!("still no room after {}s: {why}", wait.as_secs())));
        }
        std::thread::sleep(slot_poll());
    }
}

fn json_str<'a>(v: &'a Value, path: &[&str]) -> Option<&'a str> {
    let mut cur = v;
    for p in path {
        cur = cur.get(p)?;
    }
    cur.as_str()
}

/// The worker's own Claude session name. herdr's own record of which
/// sessionId is attached to the agent this run just started
/// (`agent_session.value`) is the one authoritative link — matching on cwd
/// or pid alone can be fooled by another live session sharing the
/// worktree, or by a stale registry file left behind on a reused pid;
/// sessionId can't collide that way. A short retry covers herdr's own
/// read-after-write lag before it reports the session, bounded by
/// `SESSION_POLL_DEADLINE`. `None` on a miss — the report stays total, no
/// dispatch failure over it.
fn worker_session_name(home: &str, wt: &str, agent: &str) -> Option<String> {
    poll_worker_session_name(home, wt, agent, SESSION_POLL_DEADLINE, SESSION_POLL_INTERVAL, || {
        quiet_stdout_timeout("herdr", &["agent", "list"], HERDR_POLL_CALL_TIMEOUT)
    })
}

/// Bound on how long `worker_session_name` polls for herdr's and the
/// session registry's records to appear — well inside the prompt wait's own
/// 120s timeout, so a slow session name never becomes a slow dispatch.
const SESSION_POLL_DEADLINE: std::time::Duration = std::time::Duration::from_secs(5);
/// Gap between polls. Wide enough that a genuine miss (the agent never gets
/// a session, not just late) doesn't spend the whole deadline hammering
/// `herdr agent list` — on a loaded box that spam is the exact problem this
/// poll exists to not make worse.
const SESSION_POLL_INTERVAL: std::time::Duration = std::time::Duration::from_millis(200);

/// The polling core of `worker_session_name`, with the herdr read injected
/// so a test can make it appear late without a real subprocess or a real
/// multi-second wait.
fn poll_worker_session_name(
    home: &str,
    wt: &str,
    agent: &str,
    deadline: std::time::Duration,
    interval: std::time::Duration,
    herdr_list: impl Fn() -> Option<String>,
) -> Option<String> {
    let start = std::time::Instant::now();
    loop {
        let name = herdr_list()
            .and_then(|out| herdr::parse_agents(&out))
            .and_then(|agents| agents.iter().find(|a| a.name() == agent).map(|a| a.session().to_string()).filter(|s| !s.is_empty()))
            .and_then(|session_id| sessions::live_in(Path::new(home), wt).into_iter().find(|s| s.session_id == session_id).map(|s| s.name).filter(|n| !n.is_empty()));
        if let Some(name) = name {
            return Some(name);
        }
        if start.elapsed() >= deadline {
            return None;
        }
        std::thread::sleep(interval);
    }
}

/// The report's address line: the name `SendMessage` accepts (the Claude
/// session name, never the herdr agent name), or, when the lookup still
/// missed after its bounded retry, where to find the worker meanwhile.
fn send_to_line(session: Option<&str>, prefix: &str, ticket: &str) -> String {
    match session {
        Some(name) => format!("send to (SendMessage): {name}"),
        None => format!("send to (SendMessage): not registered yet; ListAgents shows it as {prefix}-{ticket}-…"),
    }
}

/// The pid of the controller's own session record, to write its
/// `<pid>.workers.jsonl` sidecar. Three ways, cheapest first: the
/// sessionId captured while deriving the controller from this process's own
/// ancestry (set only when `--controller` was not passed); a live session
/// already named `controller` (an explicit `--controller <session name>`, or
/// a derived controller with no herdr agent); or, last, the same herdr-agent
/// hop `resolve-controller` makes — `herdr agent list` for `controller`'s
/// `agent_session.value`, then that session's own live record. `None` when
/// none of the three finds a live session: the worker is still dispatched,
/// the record is just not written, and a `/clear` on that controller session
/// restores nothing for it.
fn resolve_controller_pid(home: &Path, controller_session: &str, controller: &str) -> Option<String> {
    if let Some(s) = sessions::find_live_by_session_id(home, controller_session) {
        return Some(s.pid);
    }
    if let Some(s) = sessions::find_live_by_name(home, controller) {
        return Some(s.pid);
    }
    let listing = quiet_stdout_timeout("herdr", &["agent", "list"], HERDR_QUERY_TIMEOUT)?;
    let agents = herdr::parse_agents(&listing)?;
    let agent = agents.iter().find(|a| a.given_name() == Some(controller))?;
    sessions::find_live_by_session_id(home, agent.session()).map(|s| s.pid)
}

/// What must hold before a pane can be briefed: a herdr server, an onboarded
/// claude and a free agent name.
fn pane_preconditions(claude_json_path: &str, agent: &str) -> Result<(), ExitCode> {
    let status_out = quiet_stdout_timeout("herdr", &["status", "--json"], HERDR_QUERY_TIMEOUT).unwrap_or_default();
    let running = serde_json::from_str::<Value>(&status_out)
        .ok()
        .and_then(|v| v.get("server").and_then(|s| s.get("running")).and_then(Value::as_bool))
        .unwrap_or(false);
    if !running {
        return Err(die("no herdr server is running (herdr status)"));
    }
    let onboarded = std::fs::read_to_string(claude_json_path)
        .ok()
        .and_then(|s| serde_json::from_str::<Value>(&s).ok())
        .and_then(|v| v.get("hasCompletedOnboarding").and_then(Value::as_bool))
        .unwrap_or(false);
    if !onboarded {
        return Err(die(format!("claude onboarding is not complete in {claude_json_path}; a brief would land in its dialog")));
    }

    if quiet_ok_timeout("herdr", &["agent", "get", agent], HERDR_QUERY_TIMEOUT) {
        return Err(die(format!("herdr agent {agent} already exists")));
    }
    Ok(())
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(code) => code,
    }
}

fn run() -> Result<(), ExitCode> {
    let mut raw_args: Vec<String> = env::args().skip(1).collect();
    // Hidden critical-section entry point run under `flock`; never reached
    // through normal flag parsing.
    if raw_args.first().map(String::as_str) == Some("--seed-trust") {
        if raw_args.len() != 3 {
            eprintln!("implement-dispatch: --seed-trust needs a claude.json path and a workspace path");
            return Err(ExitCode::FAILURE);
        }
        let code = seed_trust(&raw_args[1], &raw_args[2]);
        return if code == ExitCode::SUCCESS { Ok(()) } else { Err(code) };
    }

    let args = match parse_args(std::mem::take(&mut raw_args)) {
        Parsed::Help => {
            safe_print!("{HELP}");
            return Ok(());
        }
        Parsed::Err(e) => return Err(die(e)),
        Parsed::Args(a) => a,
    };

    if args.branch_only {
        let numbered = args.spec && args.ns.len() == 1 && is_number(&args.ns[0]);
        let extra = args.model.is_some() || args.controller.is_some() || args.run.is_some() || args.slots.is_some() || args.clump || args.resume || args.subagent || args.await_slot;
        if !numbered || extra {
            return Err(die("--branch-only takes only --repo <path> and --spec <issue number>"));
        }
        let repo = args.repo.clone().unwrap_or_else(|| env::current_dir().map(|p| p.display().to_string()).unwrap_or_default());
        return branch_step(&repo, &args.ns[0]);
    }
    if args.await_slot {
        // `--spec <n>` asks about a spec run's room. Anything that only means
        // something to a dispatch is refused, never silently dropped.
        let numbered = if args.spec {
            args.ns.len() == 1 && is_number(&args.ns[0])
        } else {
            args.ns.is_empty()
        };
        let extra = args.model.is_some() || args.controller.is_some() || args.run.is_some() || args.slots.is_some() || args.clump || args.resume || args.subagent;
        if !numbered || extra {
            return Err(die("--await-slot takes only --repo <path> and --spec <issue number>"));
        }
        let mode = if args.spec { Mode::Spec { slots: DEFAULT_SPEC_SLOTS } } else { Mode::Plain };
        let repo = args.repo.clone().unwrap_or_else(|| env::current_dir().map(|p| p.display().to_string()).unwrap_or_default());
        return await_slot(&repo, mode);
    }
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
    let model = args.model.clone().unwrap_or_else(|| mode.default_model().to_string());
    if model != "sonnet" && model != "opus" {
        return Err(die(format!("--model must be sonnet or opus, not '{model}'")));
    }
    if !runner::on_path("flock") {
        return Err(die("flock is not on PATH"));
    }

    let repo = args.repo.clone().unwrap_or_else(|| env::current_dir().map(|p| p.display().to_string()).unwrap_or_default());
    // The one listing a dispatch takes: it names the primary checkout and,
    // after the fetch, answers whether the workspace path is already
    // registered. A listing that failed is an error, never "not registered".
    let listing = worktree::list_timeout(&repo, git_query_timeout()).map_err(die)?;
    let primary = listing.primary().to_string();
    let slug = github_slug(&primary)?;
    let branch = format!("{}-{n}", mode.branch_prefix());
    let wt = PathBuf::from(&primary).join(".claude/worktrees").join(&branch);
    let suffix = match mode {
        Mode::Plain => format!("-{n}"),
        Mode::Spec { .. } => format!("-spec-{n}"),
    };
    let repo_name = Path::new(&primary).file_name().and_then(|f| f.to_str()).unwrap_or("");
    let agent = agent_name(repo_name, &suffix);

    // One dispatch at a time per repository from the first read to the last
    // claim edit: without it, two runs naming one ticket both read it free
    // and both claim it, and a rollback would then remove the other run's
    // label and assignee.
    let claim_lock_path = format!("{}/.implement-dispatch-claim-{}.lock", env::var("HOME").unwrap_or_default(), slug.replace('/', "__"));
    let claim_lock = ClaimLock::acquire(
        &claim_lock_path,
        &format!("pid {} claiming {}", std::process::id(), ns.iter().map(|n| format!("#{n}")).collect::<Vec<_>>().join(" ")),
    )
    .map_err(die)?;

    // Inside the claim lock: two dispatches of the same repo can both find
    // a foreign pre-commit and both try to take ownership of it —
    // serialized here, the second sees the first's wrapper already in place
    // and does nothing, instead of renaming the first dispatch's own install
    // over the user's real hook.
    if let Err(e) = install_identity_guard(&primary) {
        return Err(die(e));
    }

    // Refusals first, so a refused run leaves nothing claimed or created —
    // and every ticket of the clump is read before any of them is claimed,
    // which is what makes the claim all-or-nothing.
    let mut tickets: Vec<Ticket> = Vec::new();
    // Each ticket's body, read once: the blocker check below reads them.
    let mut bodies: Vec<(String, Option<String>)> = Vec::new();
    for n in &ns {
        let issue = match lane::issue_state::read_timeout(&slug, n, gh_query_timeout()) {
            Ok(Some(issue)) => issue,
            Ok(None) => return Err(die(format!("#{n} is not an open issue"))),
            Err(e) => return Err(die_read_failed(e)),
        };
        if issue.state != "OPEN" {
            return Err(die(format!("#{n} is not an open issue")));
        }
        // The held label first: a ticket a run has claimed carries
        // in-progress beside (or instead of) its ready label, and "not
        // labelled ready" would hide that someone is already on it (#2142).
        if args.resume {
            // A resumed spec is the one a run already claimed: in-progress
            // is the precondition, and nothing here claims or releases it.
            if !issue.has_label("in-progress") || !issue.has_label("spec") {
                return Err(die(format!("#{n} is not a claimed spec (labels in-progress and spec); nothing to resume, dispatch it without --resume")));
            }
            if issue.has_label("needs-info") {
                return Err(die(format!("#{n} is labelled needs-info")));
            }
            tickets.push(Ticket { n: n.clone(), ready: "ready-for-agent", chris_merges: false, documentation: false, stripped_for: None, body_unreadable: false });
            continue;
        }
        if issue.has_label("in-progress") {
            return Err(die(format!("#{n} is labelled in-progress{}", claimed_pr_note(&slug, n, mode))));
        }
        // The ready label the claim swaps for in-progress. A ready-for-human
        // ticket is built the same way, but its brief says Chris merges it.
        let (ready, chris_merges) = match (issue.has_label("ready-for-agent"), issue.has_label("ready-for-human")) {
            (true, false) => ("ready-for-agent", false),
            (false, true) => ("ready-for-human", true),
            (true, true) => return Err(die(format!("#{n} is labelled both ready-for-agent and ready-for-human"))),
            (false, false) => return Err(die(format!("#{n} is not labelled ready-for-agent or ready-for-human"))),
        };
        if issue.has_label("needs-info") {
            return Err(die(format!("#{n} is labelled needs-info")));
        }
        match (mode, issue.has_label("spec")) {
            (Mode::Spec { .. }, false) => return Err(die(format!("#{n} is not labelled spec"))),
            (Mode::Plain, true) => return Err(die(format!("#{n} is labelled spec; dispatch it with --spec {n} --slots <k>"))),
            (Mode::Spec { .. }, true) if chris_merges => {
                return Err(die(format!("#{n} is labelled ready-for-human; a spec run has no Chris-merges brief")));
            }
            _ => {}
        }
        // A `documentation` label is a filer's claim; the body's targets are
        // the evidence. An unreadable body cannot show the ticket is prose, so
        // it goes heavy — but nothing shows the label wrong, so it is kept.
        let labelled = issue.has_label("documentation");
        // Read for every ticket: its `Blocked by` section is checked below.
        let (body, body_why) = match body_retrying(&slug, n) {
            Ok(b) => (Some(b), String::new()),
            Err(e) => (None, e),
        };
        // A ticket labelled documentation keeps its old reading of an
        // unreadable body (heavy, label kept); any other ticket cannot say
        // what blocks it, so it is refused, never read as unblocked. The
        // refusal says why and exits as a failed read (#2133).
        if body.is_none() && !labelled {
            return Err(die_read_failed(format!("could not read #{n}'s body to check its blockers: {body_why}")));
        }
        bodies.push((n.clone(), body.clone()));
        let body_unreadable = labelled && body.is_none();
        let stripped_for = if labelled { body.as_deref().and_then(lane::targets::first_code_target) } else { None };
        tickets.push(Ticket {
            n: n.clone(),
            ready,
            chris_merges,
            documentation: labelled && stripped_for.is_none() && !body_unreadable,
            stripped_for,
            body_unreadable,
        });
    }
    let chris_merges = tickets.iter().any(|t| t.chris_merges);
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
        pane_preconditions(&claude_json_path, &agent)?;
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
    if args.subagent && !matches!(base, Base::Slice { .. }) {
        return Err(die(format!(
            "--subagent dispatches only a slice: #{n} is not one (it has no spec parent, or its spec has no spec-<n> integration branch on origin); dispatch it without --subagent"
        )));
    }
    // Blockers, now that the base is known: on a slice, a blocker that landed
    // on the integration branch is met though its issue stays open.
    let landed = match &base {
        Base::Slice { spec } => landed_on(&slug, spec).map_err(die_read_failed)?,
        _ => Vec::new(),
    };
    // The spec run's exploration summary, linked into a slice's brief. An aid,
    // so a failed read never refuses the dispatch; the report says which of
    // the three answers it got. A one-slice spec has no integration branch to
    // name it, so a spec run's dispatch (--run) asks for the parent.
    let summary_spec = match (&base, mode) {
        (Base::Slice { spec }, _) => Ok(Some(spec.clone())),
        (_, Mode::Plain) if args.run.is_some() => parent_of(&slug, &n),
        _ => Ok(None),
    };
    let (summary_line, summary_note) = match summary_spec {
        Ok(Some(spec)) => match exploration_summary(&slug, &spec) {
            Ok(Some((sha, url))) => (
                Some(format!("exploration summary: {url} (as of commit {sha})")),
                format!(" -- Exploration summary of spec #{spec}, as of commit {sha}: {url} -- read it before you explore; the code wins over the summary."),
            ),
            Ok(None) => (Some(format!("exploration summary: none on #{spec}")), String::new()),
            Err(why) => (Some(format!("exploration summary: not read from #{spec} ({why})")), String::new()),
        },
        Ok(None) => (None, String::new()),
        Err(why) => (Some(format!("exploration summary: not read ({why})")), String::new()),
    };
    // What a waiver let past: the report's line and the brief's note.
    let (mut waived_lines, mut waived_note) = (Vec::new(), String::new());
    for (t, body) in &bodies {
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

    // Past here the clump is claimed; a failure says how to release it. A
    // ready-for-human ticket keeps its ready label through the build, so the
    // live labels stay a Chris-merges signal that outlives this session; a
    // ready-for-agent ticket still swaps its ready label for in-progress.
    // A claim is one gh call per ticket, so a call that fails after its
    // siblings succeeded rolls them back: the clump is claimed whole or not
    // at all, and a half-claimed clump is the state nobody can dispatch
    // from and nobody thinks to clear.
    let mut claimed: Vec<&Ticket> = Vec::new();
    // A resumed spec is already claimed by the run that was stopped: nothing
    // is claimed again, so nothing is rolled back or released if this fails.
    let claim_set: &[Ticket] = if args.resume { &[] } else { &tickets };
    for t in claim_set {
        // Read again right before the edit: the lock keeps other dispatches
        // out, not a hand claim or a run that predates the lock, and a
        // ticket taken since the refusal pass must not be claimed over —
        // or released by our rollback, which removes labels and an
        // assignee this run would then never have set.
        let reread = match lane::issue_state::read_timeout(&slug, &t.n, gh_query_timeout()) {
            Ok(v) => v,
            Err(e) => {
                release_claimed(&claimed, &slug);
                return Err(die_read_failed(e));
            }
        };
        let refusal = match reread {
            Some(i) if i.state != "OPEN" || i.has_label("in-progress") => {
                Some(format!("#{} is labelled in-progress or no longer open; another dispatch took it", t.n))
            }
            Some(_) => None,
            None => Some(format!("could not re-read #{} before claiming it (gh failed)", t.n)),
        };
        if let Some(refusal) = refusal {
            release_claimed(&claimed, &slug);
            return Err(die(refusal));
        }
        let mut claim_args: Vec<&str> = vec!["issue", "edit", &t.n, "--repo", &slug];
        if !t.chris_merges {
            claim_args.extend(["--remove-label", t.ready]);
        }
        if t.stripped_for.is_some() {
            claim_args.extend(["--remove-label", "documentation"]);
        }
        claim_args.extend(["--add-label", "in-progress", "--add-assignee", "@me"]);
        match run_timeout("gh", &claim_args, gh_mutation_timeout()) {
            Ok(c) if c.success => claimed.push(t),
            other => {
                // An edit that errored (a 502, a timeout) may still have
                // applied server-side: read the ticket back and release this
                // one too only when its claim is on (#1980). A read that
                // fails proves nothing, so the ticket is left as it is and
                // the message below says to check GitHub.
                let mut to_release = claimed.clone();
                let read_back = lane::issue_state::read_timeout(&slug, &t.n, gh_query_timeout());
                let applied = matches!(&read_back, Ok(Some(i)) if i.has_label("in-progress"));
                let verdict = match &read_back {
                    Ok(Some(_)) if applied => "the edit had applied and its claim was released",
                    Ok(Some(_)) => "read back: the claim is not on",
                    _ => "the read-back failed, so whether the edit applied is unknown: check GitHub before retrying",
                };
                if applied {
                    to_release.push(t);
                }
                release_claimed(&to_release, &slug);
                // Names the underlying gh output so a timeout here reads as
                // a timeout an operator should check GitHub over, not a
                // bare "could not claim" that looks like an ordinary gh
                // failure.
                let why = match other {
                    Ok(c) => c.combined,
                    Err(e) => e.to_string(),
                };
                return Err(die(format!("could not claim #{} (gh issue edit): {why} — {verdict}", t.n)));
            }
        }
    }
    drop(claim_lock);
    let claim = Claim { tickets: claim_set, slug: &slug, wt: &wt };

    // The subagent's own harness makes its workspace and branch, so the claim
    // and the base key are all there is to prepare.
    if let (true, Base::Slice { spec }) = (args.subagent, &base) {
        claim.step("recording the slice's base", record_base(&primary, &branch, spec), None)?;
        // Claude Code makes the subagent's worktree under .claude/worktrees too.
        if let Err(why) = ensure_workspaces_ignored(&primary, "agent") {
            return Err(claim.fail("ignoring the workspace path", &why));
        }
        let brief = plain_brief(&args, &ns, &tickets, tier, &controller, &base, &Notes { summary: &summary_note, waived: &waived_note });
        let notes = ticket_notes(&tickets);
        let merger = if chris_merges { ", Chris merges" } else { "" };
        safe_println!(
            "prepared {} ({model}, {tier} tier{notes}{merger}, run {}, slice of #{spec} on spec-{spec}, subagent)",
            numbered(&ns),
            args.run.as_deref().unwrap_or_default()
        );
        safe_println!("branch:   {branch} (not created; the subagent switches to it)");
        for line in &waived_lines {
            safe_println!("{line}");
        }
        if let Some(line) = &summary_line {
            safe_println!("{line}");
        }
        safe_println!("slice prompt:");
        safe_println!("{brief} -- First step, before anything else: git switch -c {branch} origin/spec-{spec}");
        return Ok(());
    }

    // A resumed spec has its workspace, fork point and integration branch.
    if !args.resume {
        let start = match &base {
            Base::Integration { created: false } => format!("origin/{branch}"),
            Base::Slice { spec } => format!("origin/spec-{spec}"),
            _ => format!("origin/{default}"),
        };
        if let Err(why) = ensure_workspaces_ignored(&primary, &branch) {
            return Err(claim.fail("ignoring the workspace path", &why));
        }
        let wa = run_in_timeout(
            None,
            "git",
            &["-C", &primary, "worktree", "add", "-q", "--no-track", "-b", &branch, wt.to_str().unwrap_or(""), &start],
            git_mutation_timeout(),
        );
        claim.step("git worktree add", wa, None)?;
        // A lockfile at the worktree's root gets its own `node_modules` before
        // anyone is handed the tree (#1624): a bare worktree fails `Cannot find
        // package` or, worse, resolves the primary checkout's by walking up and
        // misses what only this branch adds. The install is `scratch_run.py`'s,
        // the one drain's scratch worktree uses, and a failure fails the
        // dispatch with npm's tail and the re-run line, never a skip.
        if wt.join("package-lock.json").is_file() {
            let script = format!("{home}/.agents/skills/common/scratch_run.py");
            let bound = node_install_timeout();
            // The OS-level backstop outlasts the script's own bound, so a slow
            // `npm ci` is reported by the script and not as a bare timeout.
            let install = run_in_timeout(
                None,
                "python3",
                &[&script, "install", &wt.to_string_lossy(), &bound.as_secs().to_string()],
                bound + Duration::from_secs(60),
            );
            claim.step("installing Node dependencies", install, Some("timed out"))?;
        }
        // Where the branch started: merge-cleanup counts a branch as landed by
        // the ancestor test only when its tip has moved off this sha.
        let fork = claim.step("reading the fork point", run_timeout("git", &["-C", &primary, "rev-parse", "--verify", &format!("refs/heads/{branch}^{{commit}}")], git_query_timeout()), None)?;
        let fork = fork.trim().to_string();
        if fork.len() != 40 || !fork.chars().all(|c| c.is_ascii_hexdigit()) {
            return Err(claim.fail("reading the fork point", &format!("not a commit sha: {fork}")));
        }
        let set = run_timeout("git", &["-C", &primary, "config", &format!("branch.{branch}.forkpoint"), &fork], git_query_timeout());
        claim.step("recording the fork point", set, None)?;
        match &base {
            // The one recorded fact the gate, the slice merge and the spec
            // review are to read a slice's base from, never a missing file or a
            // gh call.
            Base::Slice { spec } => {
                claim.step("recording the slice's base", record_base(&primary, &branch, spec), None)?;
            }
            // A plain push, never forced: a branch someone pushed since the
            // fetch is refused here rather than overwritten.
            Base::Integration { created: true } => {
                let push = push_integration_branch(&primary, &format!("refs/heads/{branch}"), &branch, fetch_timeout());
                claim.step("pushing the integration branch", push, None)?;
            }
            _ => {}
        }
    }

    if let Err(why) = check_worktree_hooks(&wt.to_string_lossy()) {
        return Err(claim.fail("checking the workspace's git hooks", &why));
    }

    let lock = format!("{home}/.claude.json.implement-dispatch.lock");
    let self_exe = env::current_exe().map(|p| p.display().to_string()).unwrap_or_else(|_| "implement-dispatch".to_string());
    let seed = runner::run("flock", &["-w", "30", &lock, &self_exe, "--seed-trust", &claude_json_path, wt.to_str().unwrap_or("")]);
    claim.step("trust pre-seed", seed, Some(&format!("timed out waiting for {lock}")))?;

    // --cwd names the repo: without it herdr resolves the focused workspace's
    // repo and answers worktree_not_found.
    let open = run_timeout(
        "herdr",
        &["worktree", "open", "--cwd", &primary, "--path", wt.to_str().unwrap_or(""), "--label", &branch, "--no-focus", "--trust-repository"],
        HERDR_MUTATION_TIMEOUT,
    );
    let open_out = claim.step("herdr worktree open", open, None)?;
    let open_json: Option<Value> = serde_json::from_str(&open_out).ok();
    let mut pane = open_json.as_ref().and_then(|v| json_str(v, &["result", "root_pane", "pane_id"])).unwrap_or("").to_string();
    if pane.is_empty() {
        let ws = open_json.as_ref().and_then(|v| json_str(v, &["result", "workspace", "workspace_id"])).unwrap_or("").to_string();
        if ws.is_empty() {
            return Err(claim.fail("herdr worktree open", &format!("no workspace in its response: {open_out}")));
        }
        let panes = claim.step("herdr pane list", run_timeout("herdr", &["pane", "list", "--workspace", &ws], HERDR_QUERY_TIMEOUT), None)?;
        let panes_json: Option<Value> = serde_json::from_str(&panes).ok();
        pane = panes_json
            .as_ref()
            .and_then(|v| v.get("result"))
            .and_then(|v| v.get("panes"))
            .and_then(|v| v.get(0))
            .and_then(|v| v.get("pane_id"))
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        if pane.is_empty() {
            return Err(claim.fail("herdr pane list", &format!("no pane in workspace {ws}: {panes}")));
        }
    }

    // The flow's mods load in the worker. `herdr agent start` runs claude
    // in an existing pane and takes no environment, so the folder rides on
    // the agent's own command line; a folder of plugins loads each child
    // (`claude --help`, `--plugin-dir`).
    let mods = format!("{home}/.agents/skills/flow/mods");
    claim.step(
        "herdr agent start",
        run_timeout(
            "herdr",
            &["agent", "start", &agent, "--kind", "claude", "--pane", &pane, "--", "--model", &model, "--plugin-dir", &mods],
            HERDR_MUTATION_TIMEOUT,
        ),
        None,
    )?;

    drop(slot);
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
    for line in &waived_lines {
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
    Ok(())
}

#[cfg(test)]
mod tests {
    /// Each way a hook in the worktree can be there and still not be the guard
    /// (#2421).
    #[test]
    fn the_worktree_check_refuses_every_hook_that_is_not_the_guard() {
        use std::os::unix::fs::PermissionsExt;
        let repo = std::env::temp_dir().join(format!("lane-hooks-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&repo);
        let dir = repo.to_str().unwrap().to_string();
        assert!(std::process::Command::new("git").args(["init", "-q", &dir]).status().unwrap().success());
        let hooks = repo.join(".git/hooks");
        super::install_identity_guard(&dir).unwrap();
        super::check_worktree_hooks(&dir).unwrap();

        for name in ["pre-commit", "pre-push", "commit-identity-guard", "commit-identity-guard-pre-push"] {
            let path = hooks.join(name);
            let good = std::fs::read(&path).unwrap();
            std::fs::write(&path, "#!/bin/sh\nexit 0\n").unwrap();
            let why = super::check_worktree_hooks(&dir).unwrap_err();
            assert!(why.contains(&format!("{name} is not the lane's")), "{why}");
            std::fs::write(&path, good).unwrap();

            std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o644)).unwrap();
            let why = super::check_worktree_hooks(&dir).unwrap_err();
            assert!(why.contains(&format!("{name} is not executable")), "{why}");
            std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o755)).unwrap();
        }
        super::check_worktree_hooks(&dir).unwrap();
        std::fs::remove_dir_all(&repo).unwrap();
    }


    use super::*;
    use std::time::{Duration, Instant};
    use tempfile::TempDir;

    /// `valid_run_id` copies `implement-spec/runfile.py`'s grammar, and an id one
    /// accepts and the other refuses is a brief naming a run file the run
    /// cannot open, or a run id dispatch will not carry. Ask runfile.py.
    #[test]
    fn run_id_grammar_matches_runfile_py() {
        let ids = [
            "run-2026-09-27", "a", "1", "A.b_c-9", "run.x", "a.", "-a", ".a", "_a", "a..b", "..", "a/b", "a b", "a\"b", "a\n", "",
            "\u{e9}t\u{e9}", "a\u{e9}",
        ];
        let script = r#"
import json, sys
sys.path.insert(0, sys.argv[1])
import runfile
out = []
for i in json.load(sys.stdin):
    try:
        runfile.checked_run_id(i); out.append(True)
    except runfile.RunFileError:
        out.append(False)
print(json.dumps(out))
"#;
        let runfile_dir = concat!(env!("CARGO_MANIFEST_DIR"), "/../../implement-spec");
        let mut child = std::process::Command::new("python3")
            .args(["-c", script, runfile_dir])
            .stdin(std::process::Stdio::piped())
            .stdout(std::process::Stdio::piped())
            .spawn()
            .expect("python3 runs");
        std::io::Write::write_all(child.stdin.as_mut().unwrap(), serde_json::to_string(&ids).unwrap().as_bytes()).unwrap();
        drop(child.stdin.take());
        let out = child.wait_with_output().unwrap();
        assert!(out.status.success(), "runfile.py check failed: {}", String::from_utf8_lossy(&out.stderr));
        let theirs: Vec<bool> = serde_json::from_slice(&out.stdout).unwrap();
        assert_eq!(theirs.len(), ids.len());
        for (id, py) in ids.iter().zip(theirs) {
            assert_eq!(valid_run_id(id), py, "{id:?}: implement-dispatch says {}, runfile.py says {py}", valid_run_id(id));
        }
    }

    #[test]
    fn polls_past_herdrs_read_after_write_lag_past_100ms() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path();
        let wt = tmp.path().join("wt");
        std::fs::create_dir_all(&wt).unwrap();
        std::fs::create_dir_all(home.join(".claude/sessions")).unwrap();
        let pid = std::process::id();
        let proc_start = lane::proc_info::read_stat(pid as i32).unwrap().start;
        std::fs::write(
            home.join(".claude/sessions").join(format!("{pid}.json")),
            format!(
                r#"{{"pid":{pid},"cwd":"{}","sessionId":"sess-1","name":"skills-worker","procStart":"{proc_start}"}}"#,
                wt.display()
            ),
        )
        .unwrap();

        let start = Instant::now();
        let herdr_json = r#"{"result":{"agents":[{"agent":"implement-836","agent_session":{"value":"sess-1"}}]}}"#;
        let herdr_list = move || {
            if start.elapsed() < Duration::from_millis(120) {
                None
            } else {
                Some(herdr_json.to_string())
            }
        };

        let name = poll_worker_session_name(
            home.to_str().unwrap(),
            wt.to_str().unwrap(),
            "implement-836",
            Duration::from_secs(2),
            Duration::from_millis(20),
            herdr_list,
        );
        assert_eq!(name.as_deref(), Some("skills-worker"));
    }

    #[test]
    fn polls_past_the_session_registrys_own_write_lag_past_100ms() {
        let tmp = TempDir::new().unwrap();
        let home = tmp.path();
        let wt = tmp.path().join("wt");
        std::fs::create_dir_all(&wt).unwrap();
        std::fs::create_dir_all(home.join(".claude/sessions")).unwrap();
        let pid = std::process::id();
        let proc_start = lane::proc_info::read_stat(pid as i32).unwrap().start;
        // herdr answers immediately with the agent's sessionId; the
        // SessionStart hook that writes the registry file is the one that's
        // late here, not herdr.
        let herdr_json = r#"{"result":{"agents":[{"agent":"implement-836","agent_session":{"value":"sess-1"}}]}}"#;
        let herdr_list = move || Some(herdr_json.to_string());

        let start = Instant::now();
        let session_file = home.join(".claude/sessions").join(format!("{pid}.json"));
        let cwd = wt.display().to_string();
        let writer = std::thread::spawn(move || {
            while start.elapsed() < Duration::from_millis(120) {
                std::thread::sleep(Duration::from_millis(5));
            }
            std::fs::write(
                &session_file,
                format!(r#"{{"pid":{pid},"cwd":"{cwd}","sessionId":"sess-1","name":"skills-worker","procStart":"{proc_start}"}}"#),
            )
            .unwrap();
        });

        let name = poll_worker_session_name(
            home.to_str().unwrap(),
            wt.to_str().unwrap(),
            "implement-836",
            Duration::from_secs(2),
            Duration::from_millis(20),
            herdr_list,
        );
        writer.join().unwrap();
        assert_eq!(name.as_deref(), Some("skills-worker"));
    }

    #[test]
    fn a_persistent_miss_gives_up_within_its_stated_bound() {
        let tmp = TempDir::new().unwrap();
        let start = Instant::now();
        let name = poll_worker_session_name(
            tmp.path().to_str().unwrap(),
            "/nowhere",
            "implement-836",
            Duration::from_millis(300),
            Duration::from_millis(20),
            || None,
        );
        assert_eq!(name, None);
        assert!(start.elapsed() < Duration::from_millis(900), "took {:?}", start.elapsed());
        assert_eq!(SESSION_POLL_DEADLINE, Duration::from_secs(5), "the stated bound, in --help");
    }

    #[test]
    fn the_fallback_names_the_workers_own_prefix() {
        assert_eq!(
            send_to_line(None, "spec", "195"),
            "send to (SendMessage): not registered yet; ListAgents shows it as spec-195-…"
        );
        assert_eq!(send_to_line(Some("implement-9-ab"), "implement", "9"), "send to (SendMessage): implement-9-ab");
    }
}
